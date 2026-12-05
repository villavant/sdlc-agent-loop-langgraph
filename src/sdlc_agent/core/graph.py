"""El grafo de LangGraph: la capa de orquestación de la demo.

Modela el pipeline SDD completo como una máquina de estados:

    START -> specify -> plan -> tasks -> implement -> review --PASA--> deploy -> END
                                              ^                 |
                                              |--BLOQUEA (loop)-|
                                                                |
                                                     --BLOQUEA, sin ciclos--> blocked -> END

`specify`/`plan`/`tasks`/`implement`/`review`/`deploy` son los nombres de
nodo (= fase SDD); cada uno ejecuta el rol de `roles.py` que le corresponde.
El único borde condicional (`route_after_review`) es, literalmente, el
"Review gate" y el "Agent Loop" de la agenda del taller dibujados como grafo:
si QA bloquea, se vuelve a `implement` con el feedback como contexto en vez
de seguir para adelante — eso es "gather context -> take action -> verify ->
repeat" a nivel de todo el SDLC, no solo dentro de una fase.

Este módulo no llama al LLM directamente: usa el `llm` y el `recorder` que le
pasa `orchestrator.py` para poder tanto correr una demo en vivo como, con un
`recorder`/`llm` dummy, generar solo el diagrama (`export_graph.py`,
`/graph` en `server.py`) sin gastar ninguna llamada real.
"""

import contextlib
import os
import re
import time
from dataclasses import dataclass, field
from typing import Optional, TypedDict

from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.messages.ai import add_usage

from sdlc_agent.core.artifact_extract import extract_artifacts, unclosed_paths
from sdlc_agent.guardrails import check_artifacts
from sdlc_agent.guardrails import imports as local_imports
from sdlc_agent.guardrails import stack_policy
from sdlc_agent.guardrails import traceability
from sdlc_agent.harness import approval
from sdlc_agent.harness.gateway import ToolDenied
from sdlc_agent.knowledge.digest import digest_doc
from sdlc_agent.core.roles import ROLES, ROLES_BY_ID
from sdlc_agent.core import context_quality
from sdlc_agent.core import skills
from sdlc_agent.config import shared_mode

MAX_VALIDATION_RETRIES = 2
MAX_REVIEW_CYCLES = 2
# Reintentos que una persona puede pedir cuando el loop no converge; después
# solo quedan aceptar el riesgo o cortar.
MAX_HUMAN_INTERVENTIONS = 2
MAX_TEST_RETRIES = 1
_CALL_RETRY_DELAYS = (2, 8)
# Presupuesto de referencia para `context_quality`'s budget_score cuando la
# corrida no trae uno por rol (`LoopConfig.budgets`, lo arma el orquestador
# con `llm.context_budget`: workspace > ruedita/.env > proveedor). 8000 es el
# límite de TPM de Groq que el README documenta como el caso que rompe la
# demo con contexto completo.
CONTEXT_TOKEN_BUDGET = int(os.environ.get("CONTEXT_TOKEN_BUDGET") or "8000")


@dataclass(frozen=True)
class LoopConfig:
    """Límites del Agent Loop para una corrida. Por defecto, las constantes de
    arriba; un workspace puede traer los suyos (`workspace_config.py`)."""

    max_review_cycles: int = MAX_REVIEW_CYCLES
    max_validation_retries: int = MAX_VALIDATION_RETRIES
    max_human_interventions: int = MAX_HUMAN_INTERVENTIONS
    # Presupuesto fijado por el workspace (None = el global/del proveedor) y
    # el ya resuelto para cada rol de la corrida.
    context_budget: Optional[int] = None
    budgets: dict = field(default_factory=dict)

    def budget_for(self, role_id):
        return self.budgets.get(role_id) or self.context_budget or CONTEXT_TOKEN_BUDGET

    @classmethod
    def from_config(cls, loop):
        loop = loop or {}
        return cls(
            max_review_cycles=int(loop.get("max_review_cycles") or MAX_REVIEW_CYCLES),
            max_validation_retries=int(
                loop["max_validation_retries"] if loop.get("max_validation_retries") is not None else MAX_VALIDATION_RETRIES
            ),
            context_budget=loop.get("context_budget") or None,
        )


class RunFailed(RuntimeError):
    """Señala que una fase no pudo entregar artefactos válidos incluso tras
    reintentar — el orquestador la atrapa y cierra la corrida como fallida."""


class SDLCState(TypedDict, total=False):
    """Cada clave es su propio canal en LangGraph (`LastValue` por
    defecto): un nodo que devuelve `{"artifacts": {...}}` solo pisa esa
    clave, el resto del estado queda como estaba. Un `dict` a secas en vez
    de un TypedDict rompe esto (LangGraph lo trata como un único canal
    "__root__" y no permite escrituras parciales)."""

    requirement: str
    constitution: str
    constitution_id: Optional[str]
    artifacts: dict
    review_gate: Optional[str]
    review_cycles: int
    qa_feedback: Optional[str]
    last_role: Optional[str]
    test_report: Optional[str]
    approved: Optional[bool]
    context_char_history: list
    project_id: Optional[str]
    # 1 workspace = 1 producto: código de la última corrida completa del
    # workspace, sobre el que itera esta (ver `orchestrator.latest_base_run`).
    base_files: dict
    base_run_id: Optional[str]
    # perfil de constitutions/ del workspace (aunque traiga Constitution propia)
    stack_id: Optional[str]
    # skills del workspace: {disabled, custom} (ver `workspace_config._validate_skills`)
    skills: Optional[dict]
    human_guidance: Optional[str]
    interventions: int
    human_decision: Optional[str]
    gate_override: Optional[str]
    # Cerebro CIX (ver cerebro_mcp.py): la Solución de origen y su vecindario
    brain_ref: Optional[str]
    brain_context: Optional[str]
    # Roles personalizados de tipo gate (ver pipeline.py): {id: {result, cycles, feedback, name}}
    gates: dict
    # id del gate personalizado que agotó sus ciclos (la corrida termina bloqueada)
    blocked_by: Optional[str]


def _sdlc_state_schema():
    return SDLCState


# En modo `graph`, cada fase recibe completos solo los documentos SDD que
# necesita para actuar; del resto recibe un resumen por IDs (knowledge/digest.py).
# El código y los tests siempre van completos. Por defecto `CONTEXT_MODE=full`:
# el comportamiento original, para poder medir la diferencia con `usage`.
_FULL_DOCS_BY_ROLE = {
    "architect": {"REQUIREMENTS.md"},
    "tech_lead": {"ARCHITECTURE.md"},
    "developer": {"ARCHITECTURE.md", "TASKS.md"},
    "qa_security": set(),
    "devops": {"QA_SECURITY.md"},
}


def _keep_full_docs(state, role_id):
    """Documentos que el rol recibe completos. Si el equipo no tiene el rol que
    escribe el documento que este normalmente lee (Arquitecto/a o Tech Lead
    fuera del workspace), necesita los requisitos completos, no su resumen."""
    keep = set(_FULL_DOCS_BY_ROLE.get(role_id, set()))
    have = state.get("artifacts", {})
    if role_id in ("developer", "qa_security") and not {"ARCHITECTURE.md", "TASKS.md"} <= set(have):
        keep.add("REQUIREMENTS.md")
    if role_id == "tech_lead" and "ARCHITECTURE.md" not in have:
        keep.add("REQUIREMENTS.md")
    return keep


def _team_note(state, role_id):
    """Aviso para Developer y QA cuando faltan ARCHITECTURE.md / TASKS.md porque
    el workspace no tiene esos roles (equipo reducido); `None` si no aplica."""
    have = state.get("artifacts", {})
    missing = [d for d in ("ARCHITECTURE.md", "TASKS.md") if d not in have]
    if not missing:
        return None
    names = " ni ".join(missing)
    if role_id == "developer":
        return (
            f"--- Equipo reducido ---\nEn este workspace no hay {names}: ningún rol los escribe. "
            "Vos definís la estructura de archivos y el desglose. Recorré REQUIREMENTS.md y asegurate de que "
            "CADA RF y cada criterio CA tenga código y al menos un test que lo verifique; lo que no entre, "
            "decilo explícito en 'Notas de revisión'. Todo archivo que otro archivo importe tiene que "
            "entregarse en esta respuesta (los tests incluidos)."
        )
    if role_id == "qa_security":
        return (
            f"--- Equipo reducido ---\nEn este workspace no hay {names}: no es un hallazgo ni un faltante "
            "del Developer. Verificá el código contra los criterios de REQUIREMENTS.md; en 'Afecta:' usá "
            "solo RF-xx y CA-xx (no inventes IDs de tareas)."
        )
    return None


def context_mode():
    return "graph" if os.environ.get("CONTEXT_MODE", "full").strip().lower() == "graph" else "full"


def _part(kind, label, text, mode="full"):
    return {"kind": kind, "label": label, "text": text, "mode": mode}


# Quién recibe el código heredado completo; el resto, solo la lista. QA revisa
# lo que entregó esta corrida (ya va completo como artefacto), no lo que no cambió.
_CODEBASE_FULL_ROLES = {"developer"}


def _codebase_part(state, role_id):
    """El producto actual del workspace (corrida anterior), para iterar sobre
    él en vez de reescribirlo. Lo que esta corrida ya entregó gana."""
    base = state.get("base_files") or {}
    if not base:
        return None
    current = state.get("artifacts", {})
    files = {p: c for p, c in base.items() if p not in current}
    header = (
        f"--- Código actual del producto (corrida {state.get('base_run_id')}) ---\n"
        "Este workspace ya tiene un producto: este requerimiento es una ITERACIÓN "
        "sobre él, no un proyecto nuevo. Respetá su stack y su estructura.\n"
    )
    if role_id in _CODEBASE_FULL_ROLES:
        if role_id == "developer":
            header += (
                "Entregá SOLO los archivos que agregás o cambiás, cada uno completo; "
                "los que no entregues quedan como están.\n"
            )
        body = "\n\n".join(f"--- {p} ---\n{c}" for p, c in sorted(files.items()))
    else:
        body = "Archivos existentes sin cambios (su contenido no se reenvía): " + ", ".join(sorted(files))
    return _part("codebase", "Código actual del producto", header + "\n" + body)


# Fases que reciben el contexto del Cerebro CIX (el resto lo recibe a través
# de REQUIREMENTS.md y ARCHITECTURE.md, que ya citan sus IDs).
_BRAIN_ROLES = {"product_owner", "architect", "qa_security", "devops"}


def _context_parts(state, role_id=None, budget=None, recibe=None):
    """Las piezas del contexto de una fase, en orden y etiquetadas — lo que
    muestra el visor de ventana de contexto. `_build_context` las une; el
    texto que recibe el LLM es exactamente esa unión.

    `recibe` (roles personalizados, ver pipeline.py): los artefactos que la
    fase recibe; `None` o `["*"]`, todos."""
    mode = context_mode()
    keep_full = _keep_full_docs(state, role_id)
    only = None if not recibe or "*" in recibe else set(recibe)
    if only:
        keep_full = keep_full | only
    parts = [
        _part("constitution", "Constitution", f"Constitution (principios no negociables):\n{state.get('constitution', '')}"),
        _part("requirement", "Requerimiento", f"Requerimiento original (del stakeholder):\n{state['requirement']}"),
    ]
    # Skills del stack (ver skills.py): solo los del rol, resumidos si el
    # presupuesto de contexto es chico.
    stack_skills = skills.for_role(
        state.get("stack_id") or state.get("constitution_id"), role_id, budget, skills_config=state.get("skills")
    )
    if stack_skills:
        parts.insert(1, _part("skill", "Skills del stack", stack_skills))
    if state.get("brain_context") and role_id in _BRAIN_ROLES:
        parts.append(_part("brain", f"Cerebro CIX · {state.get('brain_ref')}", state["brain_context"]))

    existing = list(state.get("artifacts", {}).keys())
    parts.append(
        _part(
            "inventory",
            "Inventario de artefactos",
            "Artefactos previos disponibles en este pipeline: "
            + (", ".join(existing) if existing else "ninguno todavía — sos la primera fase en escribir algo"),
        )
    )

    team_note = _team_note(state, role_id)
    if team_note:
        parts.append(_part("team_note", "Equipo reducido", team_note))

    project_id = state.get("project_id")
    if project_id:
        try:
            from sdlc_agent.knowledge.model import project_vault_dir
            from sdlc_agent.knowledge import graph_store, query

            g = graph_store.build(project_vault_dir(project_id))
            summary = query.project_summary(g)
            if summary:
                if role_id == "product_owner":
                    last = query.last_requirement_number(g)
                    if last:
                        summary += (
                            f"\nNumeración: el workspace ya define hasta RF-{last:02d}. Los requisitos de este "
                            f"requerimiento son NUEVOS: numeralos desde RF-{last + 1:02d} (y sus criterios "
                            f"CA-{last + 1:02d}.1…). Reutilizá un ID existente solo si este requerimiento "
                            "modifica ese requisito."
                        )
                parts.append(
                    _part(
                        "workspace",
                        "Corridas previas del workspace",
                        "--- Contexto de corridas previas en este proyecto (workspace) ---\n" + summary,
                    )
                )
        except Exception:
            pass  # nunca romper una corrida por un problema del grafo de conocimiento

    base_part = _codebase_part(state, role_id)
    if base_part:
        parts.append(base_part)

    for path, content in state.get("artifacts", {}).items():
        if only and path not in only:
            continue
        if mode == "graph" and path not in keep_full:
            summary = digest_doc(path, content)
            if summary:
                parts.append(_part("artifact", path, f"--- {path} (resumen) ---\n{summary}", "digest"))
                continue
        parts.append(_part("artifact", path, f"--- {path} ---\n{content}"))
    if role_id == "qa_security" and state.get("test_report"):
        parts.append(
            _part(
                "test_report",
                "Resultado de los tests (sandbox)",
                "--- Resultado de ejecutar los tests en el sandbox del harness "
                "(evidencia objetiva, no una opinión) ---\n" + state["test_report"],
            )
        )
    if state.get("review_gate") == "BLOQUEA" and state.get("qa_feedback"):
        parts.append(
            _part(
                "qa_feedback",
                "Feedback de QA (bloqueo anterior)",
                "--- Feedback de QA & Seguridad (bloqueó una revisión anterior) ---\n" + state["qa_feedback"],
            )
        )
    for gate_id, gate in (state.get("gates") or {}).items():
        if gate.get("result") == "BLOQUEA" and gate_id != role_id and gate.get("feedback"):
            parts.append(
                _part(
                    "gate_feedback",
                    f"Feedback de {gate.get('name', gate_id)} (bloqueó)",
                    f"--- {gate.get('name', gate_id)} bloqueó el pase (ciclo {gate.get('cycles', 0)}). "
                    "Corregí lo que te toca de esto ---\n" + gate["feedback"],
                )
            )
    if role_id in ("developer", "qa_security") and state.get("human_guidance"):
        parts.append(
            _part(
                "human_guidance",
                "Indicación humana",
                "--- Indicación de una persona (humano en el loop, tras bloqueos repetidos del Review gate). "
                "Tiene prioridad sobre el feedback anterior de QA: Developer la aplica; QA evalúa el trabajo "
                "según este alcance ---\n" + state["human_guidance"],
            )
        )
    return parts


def _build_context(state, role_id=None):
    return "\n\n".join(p["text"] for p in _context_parts(state, role_id))


# El texto de cada pieza viaja en el evento `context_window` (SQLite + SSE);
# se recorta para que un artefacto enorme no infle el log de eventos.
CONTEXT_PART_TEXT_LIMIT = 20_000


def _tokens_est(chars):
    """Estimación simple (≈4 caracteres por token), igual para todos los
    proveedores; la cifra real llega después en el evento `usage`."""
    return -(-chars // 4)


def _context_window_payload(role, parts, attempt, budget=CONTEXT_TOKEN_BUDGET):
    out = []
    for p in parts:
        text = p["text"]
        truncated = len(text) > CONTEXT_PART_TEXT_LIMIT
        out.append(
            {
                "kind": p["kind"],
                "label": p["label"],
                "mode": p["mode"],
                "chars": len(text),
                "tokens_est": _tokens_est(len(text)),
                "text": text[:CONTEXT_PART_TEXT_LIMIT] + ("\n…[recortado para el visor]" if truncated else ""),
                "truncated": truncated,
            }
        )
    system_chars = len(role["system_prompt"])
    return {
        "role_name": role["name"],
        "attempt": attempt,
        "context_mode": context_mode(),
        "system_prompt": {"chars": system_chars, "tokens_est": _tokens_est(system_chars)},
        "parts": out,
        "budget": budget,
        "max_output": int(os.environ.get("LLM_MAX_TOKENS", "4096")),
    }


def _call_llm_streaming(llm, callbacks, role, user_message, recorder):
    """Streamea la respuesta de un rol al Recorder (-> Hub -> dashboard) y
    devuelve el texto completo. Reintenta un par de veces ante cualquier
    error de red/API — a propósito no se distingue error transitorio vs.
    fatal por proveedor (cada SDK normaliza distinto); en una demo, agotar
    2 reintentos y fallar visiblemente es preferible a un manejo fino que
    no se alcanza a probar contra los 4+ proveedores soportados."""
    last_exc = None
    for attempt, delay in enumerate((0,) + _CALL_RETRY_DELAYS):
        if delay:
            time.sleep(delay)
        full_text = ""
        try:
            messages = [
                SystemMessage(content=role["system_prompt"]),
                HumanMessage(content=user_message),
            ]
            usage = None
            for chunk in llm.stream(messages, config={"callbacks": callbacks}):
                text = chunk.content or ""
                if text:
                    full_text += text
                    recorder.emit("message_delta", role["node_id"], {"text": text})
                chunk_usage = getattr(chunk, "usage_metadata", None)
                if chunk_usage:
                    usage = add_usage(usage, chunk_usage)
            recorder.emit(
                "usage",
                role["node_id"],
                {
                    "role_name": role["name"],
                    "context_mode": context_mode(),
                    # medida propia (siempre disponible) además de los tokens
                    # que reporte el proveedor, que pueden faltar en streaming
                    "context_chars": len(user_message),
                    "input_tokens": (usage or {}).get("input_tokens"),
                    "output_tokens": (usage or {}).get("output_tokens"),
                    "total_tokens": (usage or {}).get("total_tokens"),
                },
            )
            return full_text, usage
        except Exception as exc:  # noqa: BLE001 - ver docstring
            last_exc = exc
            recorder.emit(
                "retry",
                role["node_id"],
                {"reason": "llm_call", "attempt": attempt + 1, "message": str(exc)[:200]},
            )
    raise last_exc


def _looks_truncated(full_text):
    """Heurística: la respuesta abrió un bloque ARCHIVO pero el texto no
    termina en el cierre exacto que exige `artifact_extract` — el caso más
    común es que el modelo pegó contra `max_tokens` a mitad de un archivo
    largo, no que haya ignorado el protocolo. Distinguirlo importa porque el
    remedio es distinto: pedir "sé más conciso", no "repetí el formato"."""
    text = full_text.rstrip()
    return "ARCHIVO:" in text and not text.endswith("===FIN ARCHIVO===")


_GATE_LINE = re.compile(r"^[\s*_`#>\-]*REVIEW_GATE\s*:\s*(PASA|BLOQUEA)[\s*_`.]*$", re.IGNORECASE)
_GATE_INLINE = re.compile(r"REVIEW_GATE\s*:\s*[*_`]*\s*(PASA|BLOQUEA)\b", re.IGNORECASE)


def _gate_verdict(full_text):
    """'PASA'/'BLOQUEA' si hay un veredicto antes del primer bloque ARCHIVO:
    en su propia línea (tolera markdown y preámbulo) o, si el modelo lo pegó
    dentro de una frase, la primera mención; si no, `None`."""
    head = []
    for line in full_text.splitlines():
        if line.strip().startswith("ARCHIVO:"):
            break
        match = _GATE_LINE.match(line)
        if match:
            return match.group(1).upper()
        head.append(line)
    inline = _GATE_INLINE.search("\n".join(head))
    return inline.group(1).upper() if inline else None


def _validate(role, extracted, full_text, state=None):
    spec = role.get("validate") or {}
    reasons = []
    if len(extracted) < spec.get("min_files", 0):
        reasons.append(f"se esperaban al menos {spec['min_files']} archivo(s) y llegaron {len(extracted)}")
    required_kinds = spec.get("required_kinds")
    if required_kinds:
        kinds_present = {kind for _, _, kind in extracted}
        missing = [k for k in required_kinds if k not in kinds_present]
        if missing:
            reasons.append(f"faltó al menos un archivo de tipo {missing}")
    required_files = spec.get("required_files")
    if required_files:
        names_present = {path for path, _, _ in extracted}
        missing = [f for f in required_files if f not in names_present]
        if missing:
            reasons.append(f"faltó el archivo esperado {missing}")
    if spec.get("gate_line") and _gate_verdict(full_text) is None:
        reasons.append("faltó la línea 'REVIEW_GATE: PASA' o 'REVIEW_GATE: BLOQUEA' al principio de tu respuesta")
    unclosed = unclosed_paths(full_text, extracted)
    if unclosed:
        reasons.append(
            f"el bloque ARCHIVO de {', '.join(unclosed)} quedó cortado (nunca cerró con ===FIN ARCHIVO===)"
        )
    contents = {path: content for path, content, _ in extracted}
    for fname, (pattern, description) in (spec.get("required_patterns") or {}).items():
        if fname in contents and not re.search(pattern, contents[fname]):
            reasons.append(f"{fname} debía incluir {description}")
    if spec.get("imports_resolve"):
        known = {**((state or {}).get("base_files") or {}), **((state or {}).get("artifacts") or {}), **contents}
        broken = local_imports.unresolved_local_imports(contents, known)
        if broken:
            reasons.append(
                "hay imports locales a archivos que no entregaste ni existen: "
                + "; ".join(broken[:8])
                + " — entregá esos archivos (con su código completo) o corregí el import"
            )
    if spec.get("traceability") == "rf_covered_by_tasks" and state and "TASKS.md" in contents:
        requirements_md = state.get("artifacts", {}).get("REQUIREMENTS.md", "")
        missing = traceability.rf_not_covered_by_tasks(requirements_md, contents["TASKS.md"])
        if missing:
            reasons.append(f"ninguna tarea cubre {', '.join(missing)} (usá '(Cubre: RF-xx)')")
    if spec.get("stack_constraint") and state and "ARCHITECTURE.md" in contents:
        forbidden = stack_policy.forbidden_frameworks_used(
            state.get("constitution_id"), contents["ARCHITECTURE.md"], state.get("requirement", "")
        )
        if forbidden:
            reasons.append(
                f"ARCHITECTURE.md elige {', '.join(forbidden)}, que el perfil de Constitution activo no "
                "permite salvo que el requerimiento lo pida explícitamente — usá el stack por defecto de "
                "la Constitution (o cambiá de perfil de proyecto si de verdad hace falta)"
            )
    if spec.get("requires_gate_token"):
        if _gate_verdict(full_text) is None:
            reasons.append(
                "la primera línea debía ser exactamente 'REVIEW_GATE: PASA' o "
                "'REVIEW_GATE: BLOQUEA'"
            )
    return reasons


def _verify_tests(role, state, extracted, gateway):
    """Verify real del Agent Loop: ejecuta en el sandbox los tests que el rol
    acaba de entregar. Devuelve el resultado de `run_pytest` o `None` si el
    rol no verifica tests, está desactivado (`HARNESS_RUN_TESTS=off`, o modo
    compartido sin `SHARED_ALLOW_SANDBOX=1`) o el
    gateway deniega la llamada — nunca rompe la corrida por sí solo."""
    if not role.get("verify_tests") or gateway is None:
        return None
    if os.environ.get("HARNESS_RUN_TESTS", "on").strip().lower() in ("off", "0", "false", "no"):
        return None
    if not shared_mode.sandbox_allowed():
        return None  # instancia compartida: no se ejecuta código generado en el host
    # el producto completo: lo heredado de la iteración anterior + lo nuevo
    files = dict(state.get("base_files") or {})
    files.update(state.get("artifacts", {}))
    files.update({path: content for path, content, _ in extracted})
    try:
        return gateway.call(role["id"], "run_tests", phase=role["node_id"], files=files)
    except ToolDenied:
        return None


def _format_test_report(report):
    if not report or not report.get("ran"):
        return None
    verdict = "PASARON" if report["passed"] else ("TIMEOUT" if report.get("timed_out") else "FALLARON")
    return f"Tests {verdict} (exit={report.get('exit_code')}):\n{report['output']}"


def _run_role_with_retries(role, state, llm, callbacks, recorder, gateway=None, loop=None, rules=None):
    """El Agent Loop 'micro': gather context (_build_context) -> take action
    (_call_llm_streaming) -> verify (_validate) -> repeat si falla, acotado a
    `loop.max_validation_retries`. `rules` son los guardrails propios del
    workspace, que se suman a los rieles de salida predefinidos."""
    loop = loop or LoopConfig()
    node_id = role["node_id"]
    recorder.emit(
        "phase_start",
        node_id,
        {"role_name": role["name"], "phase_label": role["phase_label"], "sdd_phase": role["sdd_phase"]},
    )

    retry_note = None
    test_retries = 0
    carried = {}  # archivos válidos de intentos que solo fallaron en tests
    for validation_attempt in range(1 + loop.max_validation_retries):
        parts = _context_parts(state, role["id"], loop.budget_for(role["id"]), recibe=role.get("recibe"))
        if retry_note:
            parts = [_part("retry_note", "Nota de reintento", retry_note)] + parts
        context = "\n\n".join(p["text"] for p in parts)
        recorder.emit("context_window", node_id, _context_window_payload(role, parts, validation_attempt + 1, loop.budget_for(role["id"])))
        full_text, usage = _call_llm_streaming(llm, callbacks, role, context, recorder)

        extracted = extract_artifacts(full_text)
        # Rieles de salida: redactan PII y bloquean secretos / código
        # peligroso. Los bloqueos se suman a `reasons` para reusar el mismo
        # reintento que la validación de formato.
        extracted, findings = check_artifacts(extracted, rules)
        if carried:
            # el reintento puede entregar solo lo corregido: lo anterior se conserva
            merged = dict(carried)
            merged.update({path: (path, content, kind) for path, content, kind in extracted})
            extracted = list(merged.values())
        for finding in findings:
            recorder.emit(
                "guardrail_triggered",
                node_id,
                {**finding.as_payload(), "role_name": role["name"], "attempt": validation_attempt + 1},
            )
        guard_reasons = [f.as_reason() for f in findings if f.action == "block"]
        format_reasons = _validate(role, extracted, full_text, state)
        # Guardrail "pide aprobación": la corrida se pausa y una persona decide.
        # Solo se pregunta si la entrega no va a reintentarse igual por otro
        # motivo; un rechazo (o el timeout) cuenta como bloqueo.
        asks = [f for f in findings if f.action == "ask"]
        if asks and not guard_reasons and not format_reasons:
            reason = "Un guardrail del workspace pide aprobación para seguir: " + "; ".join(f.as_reason() for f in asks)
            if not approval.ask(recorder, node_id, reason, kind="guardrail"):
                guard_reasons = [f.as_reason() + " (una persona no lo aprobó)" for f in asks]
        reasons = format_reasons + guard_reasons
        if not reasons:
            report = _verify_tests(role, state, extracted, gateway)
            can_retry = test_retries < MAX_TEST_RETRIES and validation_attempt < loop.max_validation_retries
            if report and report["passed"] is False and can_retry:
                test_retries += 1
                carried = {path: (path, content, kind) for path, content, kind in extracted}
                recorder.emit(
                    "validation_failed",
                    node_id,
                    {"role_name": role["name"], "reasons": ["los tests generados fallan al ejecutarse en el sandbox"], "attempt": validation_attempt + 1},
                )
                retry_note = (
                    "Los tests que entregaste FALLAN al ejecutarse en un sandbox "
                    "(verificación del harness, no una opinión). Corregí el código "
                    "o los tests. Salida de pytest:\n" + report["output"]
                )
                continue
            recorder.emit("phase_end", node_id, {"role_name": role["name"]})
            return full_text, extracted, report, len(context), usage

        recorder.emit(
            "validation_failed",
            node_id,
            {"role_name": role["name"], "reasons": reasons, "attempt": validation_attempt + 1},
        )
        if _looks_truncated(full_text):
            retry_note = (
                "Tu respuesta anterior se cortó antes de terminar (llegaste al "
                "límite de tokens de salida) — el bloque ARCHIVO nunca cerró con "
                "===FIN ARCHIVO===. Repetí tu tarea pero MUCHO más concisa: menos "
                "texto explicativo, sin tablas markdown largas, viñetas cortas en "
                "vez de párrafos. Tiene que entrar completa dentro del límite de "
                "tokens, con el o los bloques ARCHIVO cerrados."
            )
        elif guard_reasons:
            retry_note = (
                "Tu respuesta anterior fue rechazada por un guardrail de "
                f"seguridad: {'; '.join(guard_reasons)}. Repetí tu tarea sin "
                "incluir ese contenido: nada de secretos ni credenciales "
                "(usá variables de entorno), y sin eval/exec/os.system/"
                "shell=True."
            )
        else:
            retry_note = (
                "Tu respuesta anterior no cumplió el protocolo esperado "
                f"({'; '.join(reasons)}). Repetí tu tarea completa respetando el "
                "formato."
            )

    recorder.emit("phase_failed", node_id, {"role_name": role["name"], "reason": "un guardrail bloqueó la salida tras los reintentos" if guard_reasons else "validación agotó los reintentos"})
    raise RunFailed(f"fase {node_id} no entregó artefactos válidos tras reintentos")


def _merge_artifacts(state, extracted, recorder, node_id):
    artifacts = dict(state.get("artifacts", {}))
    for path, content, kind in extracted:
        artifacts[path] = content
        recorder.emit("artifact_created", node_id, {"path": path, "content": content, "kind": kind})
    return artifacts


def _phase_span(node_id, callbacks):
    """Contexto de Langfuse para toda la fase (todos los reintentos +
    `_emit_context_quality`), no solo la llamada al LLM — así
    `score_current_trace` (llamado después de que `_call_llm_streaming` ya
    devolvió) todavía encuentra un span activo al que engancharse, en vez de
    loguear 'no active span' porque el span del CallbackHandler ya cerró."""
    if not callbacks:
        return contextlib.nullcontext()
    try:
        from langfuse import get_client
    except ImportError:
        return contextlib.nullcontext()
    return get_client().start_as_current_observation(name=f"phase.{node_id}", as_type="span")


def _push_langfuse_scores(payload):
    """Best-effort, mismo patrón que `evals/run.py::push_langfuse` pero en
    vivo: importa langfuse recién acá (no a nivel de módulo) para no sumarle
    una dependencia dura a graph.py, que a propósito se mantiene liviano
    (ver docstring del archivo) para poder armar el diagrama sin red."""
    try:
        from langfuse import get_client
    except ImportError:
        return
    client = get_client()
    for key in ("score", "budget", "redundancy", "convergence", "consistency"):
        value = payload.get(key)
        if value is not None:
            client.score_current_trace(name=f"context_quality.{key}", value=value / 100)


def _emit_context_quality(state, role, result, context_chars, usage, callbacks, recorder, loop=None):
    """Calcula y emite la señal de calidad de contexto de esta fase — ver
    `context_quality.py` para el detalle de cada sub-métrica."""
    keep_full = _keep_full_docs(state, role["id"])
    minimal_chars = context_quality.minimal_context_chars(
        state.get("constitution", ""), state.get("requirement", ""), state.get("artifacts", {}), keep_full
    )
    # El código heredado que la fase recibe es contexto necesario, no compresible por digest.
    base_part = _codebase_part(state, role["id"])
    if base_part:
        minimal_chars += len(base_part["text"])
    team_note = _team_note(state, role["id"])
    if team_note:
        minimal_chars += len(team_note)
    budget = context_quality.budget_score(
        (usage or {}).get("input_tokens"), (loop or LoopConfig()).budget_for(role["id"])
    )
    redundancy = context_quality.redundancy_score(context_chars, minimal_chars)
    convergence = None
    if role["id"] == "qa_security":
        convergence = context_quality.convergence_score(
            state.get("review_cycles", 0),
            (loop or LoopConfig()).max_review_cycles,
            state.get("qa_feedback"),
            result.get("qa_feedback"),
        )
    consistency, issues = context_quality.consistency_score(result["artifacts"])
    composite = context_quality.composite_score(
        {"budget": budget, "redundancy": redundancy, "convergence": convergence, "consistency": consistency}
    )
    payload = {
        "role_name": role["name"],
        "budget": budget,
        "redundancy": redundancy,
        "convergence": convergence,
        "consistency": consistency,
        "issues": issues,
        "score": composite,
    }
    recorder.emit("context_quality", role["node_id"], payload)
    # solo empuja el score si esta corrida realmente tiene un callback de
    # Langfuse activo (mismo criterio que ya decide si hay trace al que
    # engancharse) — si no, `score_current_trace` no tiene span activo y
    # solo loguea un warning al pedo.
    if callbacks:
        _push_langfuse_scores(payload)


def make_role_node(role_id, llm_ref, callbacks_ref, recorder_ref, gateway_ref=None, role=None, loop=None, rules=None):
    """`callbacks_ref`/`recorder_ref` son dicts mutables de una sola clave
    (`{"value": ...}`); `llm_ref["value"]` es un dict `role_id -> llm` (un
    LLM por rol, ver `llm.get_llm(role_id)` — pueden ser todos la misma
    instancia si nadie configuró overrides). Cada corrida en vivo arma los
    suyos — así los nodos leen siempre lo último sin tener que recompilar
    el grafo en cada request.

    `role` es el rol efectivo de la corrida (con la ficha del workspace, ver
    `roles.effective_roles`); `loop` y `rules`, sus límites y guardrails."""
    role = role or ROLES_BY_ID[role_id]

    def node(state):
        with _phase_span(role["node_id"], callbacks_ref["value"]):
            full_text, extracted, report, context_chars, usage = _run_role_with_retries(
                role,
                state,
                llm_ref["value"][role_id],
                callbacks_ref["value"],
                recorder_ref["value"],
                gateway=(gateway_ref or {}).get("value"),
                loop=loop,
                rules=rules,
            )
            result = {
                "artifacts": _merge_artifacts(state, extracted, recorder_ref["value"], role["node_id"]),
                "last_role": role["id"],
            }
            if report is not None:
                result["test_report"] = _format_test_report(report)
            if role["id"] == "qa_security":
                gate = _gate_verdict(full_text) or "PASA"
                result["review_gate"] = gate
                result["qa_feedback"] = full_text
                if gate == "BLOQUEA":
                    result["review_cycles"] = state.get("review_cycles", 0) + 1
                recorder_ref["value"].emit("review_gate", "review", {"result": gate, "cycle": result.get("review_cycles", state.get("review_cycles", 0))})
            if role.get("custom") and role.get("tipo") == "gate":
                result.update(_custom_gate_update(state, role, full_text, recorder_ref["value"]))
            _emit_context_quality(state, role, result, context_chars, usage, callbacks_ref["value"], recorder_ref["value"], loop)
            result["context_char_history"] = state.get("context_char_history", []) + [context_chars]
            return result

    return node


def _times(n):
    return "1 vez" if n == 1 else f"{n} veces seguidas"


def _blocked_node(recorder_ref):
    def node(state):
        recorder_ref["value"].emit(
            "run_blocked",
            "review",
            {
                "reason": f"El Review gate bloqueó el pase {_times(state.get('review_cycles', 0))}: el loop no convergió.",
                "cycles": state.get("review_cycles", 0),
                "qa_feedback": state.get("qa_feedback", ""),
            },
        )
        return {}

    return node


_FINDING_ID = re.compile(r"\bH-\d+\b")


def _override_section(justification, qa_report, cycles):
    open_ids = sorted(set(_FINDING_ID.findall(qa_report or "")), key=lambda x: int(x[2:]))
    return (
        "\n\n## Override humano del Review gate\n\n"
        f"- Decisión: una persona aceptó el riesgo y autorizó el pase tras {cycles} bloqueo(s) de QA.\n"
        f"- Justificación: {justification}\n"
        f"- Hallazgos que quedaron abiertos: {', '.join(open_ids) if open_ids else 'ver informe arriba'}\n"
    )


def _intervene_node(recorder_ref, loop=None):
    """Humano en el loop cuando el Review gate bloquea sin converger: la
    corrida se pausa (`interrupt`) y una persona decide. Los eventos
    `intervention_required`/`intervention_result` los emite el orquestador
    (este nodo se re-ejecuta entero al reanudar)."""
    loop = loop or LoopConfig()

    def node(state):
        interventions = state.get("interventions", 0)
        can_retry = interventions < loop.max_human_interventions
        decision = interrupt(
            {"type": "review_blocked", "cycles": state.get("review_cycles", 0), "can_retry": can_retry}
        ) or {}
        action = decision.get("action")
        text = (decision.get("text") or "").strip()

        if action == "retry" and can_retry and text:
            n = interventions + 1
            previous = state.get("human_guidance") or ""
            recorder_ref["value"].emit("loop_back", "implement", {"from": "human", "cycle": state.get("review_cycles", 0)})
            return {
                "human_decision": "retry",
                "human_guidance": (previous + f"\n\n[Indicación {n}] {text}").strip(),
                "interventions": n,
                # un ciclo más: si QA vuelve a bloquear, se pausa de nuevo
                "review_cycles": loop.max_review_cycles - 1,
            }

        if action == "override" and text:
            artifacts = dict(state.get("artifacts", {}))
            qa_report = artifacts.get("QA_SECURITY.md", "")
            artifacts["QA_SECURITY.md"] = qa_report + _override_section(text, qa_report, state.get("review_cycles", 0))
            recorder = recorder_ref["value"]
            recorder.emit(
                "artifact_created", "review", {"path": "QA_SECURITY.md", "content": artifacts["QA_SECURITY.md"], "kind": "doc"}
            )
            recorder.emit(
                "gate_override",
                "review",
                {"justification": text, "cycles": state.get("review_cycles", 0), "open_findings": sorted(set(_FINDING_ID.findall(qa_report)))},
            )
            return {"human_decision": "override", "gate_override": text, "review_gate": "PASA", "artifacts": artifacts}

        return {"human_decision": "abort"}

    return node


def route_after_intervention(state):
    decision = state.get("human_decision")
    if decision == "retry":
        return "implement"
    if decision == "override":
        return "deploy"
    return "blocked"


def _approval_node():
    """Pausa la corrida hasta que una persona apruebe o rechace el Deploy.
    Los eventos `approval_required`/`approval_result` los emite el
    orquestador (este nodo se re-ejecuta entero al reanudar, y emitirlos
    acá los duplicaría)."""

    def node(state):
        return {"approved": bool(interrupt({"type": "deploy_approval"}))}

    return node


def _rejected_node(recorder_ref):
    def node(state):
        recorder_ref["value"].emit(
            "run_blocked",
            "deploy",
            {
                "reason": "El Deploy no fue aprobado por una persona (o venció el tiempo de espera).",
                "cycles": state.get("review_cycles", 0),
                "qa_feedback": state.get("qa_feedback", ""),
            },
        )
        return {}

    return node


def route_after_approval(state):
    return "deploy" if state.get("approved") else "rejected"


def route_after_review(recorder_ref, intervene=False, loop=None):
    loop = loop or LoopConfig()

    def route(state):
        if state.get("review_gate") == "BLOQUEA":
            if state.get("review_cycles", 0) < loop.max_review_cycles:
                recorder_ref["value"].emit(
                    "loop_back",
                    "implement",
                    {"from": "review", "cycle": state.get("review_cycles", 0)},
                )
                return "implement"
            return "intervene" if intervene else "blocked"
        return "deploy"

    return route


def _custom_gate_update(state, role, full_text, recorder):
    """Estado de un gate personalizado tras su fase: veredicto, ciclos y el
    feedback que reciben los roles a los que vuelve la cadena."""
    verdict = _gate_verdict(full_text) or "PASA"
    gates = dict(state.get("gates") or {})
    cycles = (gates.get(role["id"]) or {}).get("cycles", 0) + (1 if verdict == "BLOQUEA" else 0)
    gates[role["id"]] = {
        "result": verdict,
        "cycles": cycles,
        "feedback": full_text if verdict == "BLOQUEA" else "",
        "name": role["name"],
    }
    recorder.emit(
        "custom_gate",
        role["node_id"],
        {"gate": role["id"], "name": role["name"], "result": verdict, "cycle": cycles,
         "max_cycles": role["max_ciclos"], "target": role["si_bloquea_vuelve_a"]},
    )
    out = {"gates": gates}
    if verdict == "BLOQUEA" and cycles >= role["max_ciclos"]:
        out["blocked_by"] = role["id"]
    return out


def route_after_custom_gate(role, recorder_ref):
    def route(state):
        gate = (state.get("gates") or {}).get(role["id"]) or {}
        if gate.get("result") != "BLOQUEA":
            return "next"
        if gate.get("cycles", 0) < role["max_ciclos"]:
            recorder_ref["value"].emit(
                "loop_back", role["si_bloquea_vuelve_a"], {"from": role["id"], "cycle": gate.get("cycles", 0)}
            )
            return "back"
        return "gate_blocked"

    return route


def _gate_blocked_node(recorder_ref):
    def node(state):
        gate_id = state.get("blocked_by")
        gate = (state.get("gates") or {}).get(gate_id) or {}
        recorder_ref["value"].emit(
            "run_blocked",
            gate_id,
            {
                "reason": f"{gate.get('name', gate_id)} bloqueó el pase {_times(gate.get('cycles', 0))}: el loop no convergió.",
                "cycles": gate.get("cycles", 0),
                "qa_feedback": gate.get("feedback", ""),
                "gate": gate_id,
            },
        )
        return {}

    return node


def build_graph(
    llm_ref,
    callbacks_ref,
    recorder_ref,
    include_deploy=True,
    gateway_ref=None,
    require_approval=False,
    checkpointer=None,
    active_roles=None,
    human_intervention=False,
    roles_by_id=None,
    loop=None,
    guardrail_rules=None,
    start_at=None,
    custom_roles=None,
):
    """Arma y compila el StateGraph. `llm_ref`/`callbacks_ref`/`recorder_ref`
    pueden apuntar a `None` si solo se va a usar `.get_graph().draw_mermaid()`
    (el diagrama no ejecuta ningún nodo).

    `active_roles` (lista de ids de `roles.ROLES`, ej. `["product_owner",
    "developer", "qa_security"]`) es el set de roles que participan en esta
    corrida — piso mínimo asumido: `product_owner`/`developer`/`qa_security`
    siempre están (lo garantiza quien arma `active_roles`, ver
    `app/routers/projects.py`). Por defecto (`None`) participan los 6 roles,
    igual que antes de que existiera esta opción. `plan` (architect) y
    `tasks` (tech_lead) se saltean empalmando la cadena directo a
    `implement` si no están en `active_roles` — el resto del grafo (review,
    el loop de vuelta a implement, blocked) no cambia.

    `include_deploy=False` (o `devops` fuera de `active_roles`) corre
    Specify -> Review (Review sigue siendo obligatorio: acá está el Review
    gate real, el argumento del bloque 4 de la agenda) y corta ahí en vez de
    seguir a Deploy — útil para una corrida rápida donde no interesa el
    checklist simulado de DevOps. El nodo `deploy` ni se agrega al grafo; el
    borde condicional rutea directo a `END` en su lugar.

    `human_intervention=True` agrega el nodo `intervene`: cuando el Review gate
    bloquea `MAX_REVIEW_CYCLES` veces, en vez de terminar en `blocked` la
    corrida se pausa y una persona decide (reintentar con una indicación,
    aceptar el riesgo o cortar). Como `approval`, necesita `checkpointer`.

    `roles_by_id`, `loop` y `guardrail_rules` son lo que un workspace define
    para sí (fichas de rol, límites del loop y guardrails propios); sin
    ellos, el comportamiento global de siempre.

    `start_at` (id de nodo) hace que la corrida arranque en esa fase en vez de
    en la primera: así se continúa una corrida fallida con el estado que ya
    tenía (ver `resume.py`).

    `custom_roles` (roles personalizados del workspace ya construidos, ver
    `pipeline.build_role`) se intercalan en la cadena según `despues_de`. Un
    gate personalizado vuelve a `si_bloquea_vuelve_a` hasta `max_ciclos`
    veces y, agotados, termina en `gate_blocked`."""
    from sdlc_agent.core import pipeline

    roles_by_id = roles_by_id or ROLES_BY_ID
    custom_roles = list(custom_roles or [])
    loop = loop or LoopConfig()
    if active_roles is None:
        active_roles = [r["id"] for r in ROLES]
    active_node_ids = {r["node_id"] for r in ROLES if r["id"] in active_roles}
    if not include_deploy:
        active_node_ids.discard("deploy")

    g = StateGraph(_sdlc_state_schema())

    for role in ROLES:
        if role["node_id"] not in active_node_ids:
            continue
        g.add_node(
            role["node_id"],
            make_role_node(
                role["id"],
                llm_ref,
                callbacks_ref,
                recorder_ref,
                gateway_ref,
                role=roles_by_id.get(role["id"]),
                loop=loop,
                rules=guardrail_rules,
            ),
        )
    g.add_node("blocked", _blocked_node(recorder_ref))
    deploy_active = "deploy" in active_node_ids
    approval = deploy_active and require_approval
    if approval:
        g.add_node("approval", _approval_node())
        g.add_node("rejected", _rejected_node(recorder_ref))

    if human_intervention:
        g.add_node("intervene", _intervene_node(recorder_ref, loop))
    for c in custom_roles:
        g.add_node(
            c["node_id"],
            make_role_node(c["id"], llm_ref, callbacks_ref, recorder_ref, gateway_ref, role=c, loop=loop, rules=guardrail_rules),
        )
    gates = {c["node_id"]: c for c in custom_roles if c.get("tipo") == "gate"}
    if gates:
        g.add_node("gate_blocked", _gate_blocked_node(recorder_ref))
        g.add_edge("gate_blocked", END)

    seq = pipeline.run_order(custom_roles, active_node_ids, include_deploy=deploy_active)
    deploy_target = "approval" if approval else ("deploy" if deploy_active else END)

    def after(node):
        i = seq.index(node)
        if i + 1 >= len(seq):
            return END
        return deploy_target if seq[i + 1] == "deploy" else seq[i + 1]

    entry = start_at or seq[0]
    if entry not in seq:
        raise ValueError(f"la fase '{entry}' no está activa en este workspace")
    g.add_edge(START, "approval" if (entry == "deploy" and approval) else entry)
    for node in seq:
        if node == "deploy":
            g.add_edge("deploy", END)
        elif node == "review":
            review_targets = {"implement": "implement", "deploy": after("review"), "blocked": "blocked"}
            if human_intervention:
                review_targets["intervene"] = "intervene"
                g.add_conditional_edges(
                    "intervene",
                    route_after_intervention,
                    {"implement": "implement", "deploy": after("review"), "blocked": "blocked"},
                )
            g.add_conditional_edges("review", route_after_review(recorder_ref, human_intervention, loop), review_targets)
        elif node in gates:
            gate = gates[node]
            g.add_conditional_edges(
                node,
                route_after_custom_gate(gate, recorder_ref),
                {"back": gate["si_bloquea_vuelve_a"], "next": after(node), "gate_blocked": "gate_blocked"},
            )
        else:
            g.add_edge(node, after(node))
    if approval:
        g.add_conditional_edges("approval", route_after_approval, {"deploy": "deploy", "rejected": "rejected"})
        g.add_edge("rejected", END)
    g.add_edge("blocked", END)

    return g.compile(checkpointer=checkpointer) if (approval or human_intervention) else g.compile()


def mermaid_diagram():
    """Genera el diagrama Mermaid de la estructura del grafo (sin ejecutar
    nada) — el "así está armado el agente" que menciona
    02-Materiales-Revisar/glosario-frameworks.md sobre `draw_mermaid()`."""
    dummy = {"value": None}
    graph = build_graph(dummy, dummy, dummy)
    return graph.get_graph().draw_mermaid()


if __name__ == "__main__":
    print(mermaid_diagram())
