"""Orquestador en vivo: arma el grafo de LangGraph (`graph.py`), lo corre
para un requerimiento dado, y vuelca cada evento al Hub (-> SSE -> dashboard)
y al log de eventos en SQLite (`app/db.py`) — mismo esquema de eventos que la
demo original, para que `replay.py`/`replay_db.py` y los dos dashboards
(legacy y React) no necesiten saber si vino de una corrida real o de una
grabación.

Único módulo (junto con `llm.py`) que importa LangChain/LangGraph — así
`server.py` y `replay.py` pueden levantar el dashboard sin esos paquetes
instalados si el modo elegido es replay.
"""

import dataclasses
import os
import re
import time
import uuid
from datetime import datetime, timezone

from sdlc_agent import paths
from sdlc_agent.storage.db import DB_PATH, connect, init_db, get_project
from sdlc_agent.core.events import Recorder
from sdlc_agent.core.graph import build_graph, LoopConfig, RunFailed, _times
from sdlc_agent.guardrails import check_input
from sdlc_agent.harness import approval
from sdlc_agent.harness.gateway import Gateway, ToolDenied
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sdlc_agent.llm.factory import context_budget, get_llm, get_callbacks, provider_info, resolve_role_model, MissingApiKeyError
from sdlc_agent.core.roles import ROLES, effective_roles
from sdlc_agent.config import workspace_config

CONSTITUTIONS_DIR_DEFAULT = "constitutions"
DEFAULT_CONSTITUTION_ID = "default"


def _slugify(text, max_words=5):
    words = re.findall(r"[a-zA-Z0-9]+", text.lower())[:max_words]
    slug = "-".join(words) or "run"
    return slug[:60]


def make_run_id(requirement):
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    # sufijo aleatorio: dos grupos pueden arrancar el mismo caso en el mismo segundo
    return f"{ts}-{_slugify(requirement)}-{uuid.uuid4().hex[:4]}"


def _constitutions_dir(base_dir):
    return os.path.join(base_dir, CONSTITUTIONS_DIR_DEFAULT)


def list_constitutions(base_dir="."):
    """Perfiles de Constitution disponibles (uno por archivo en
    `constitutions/`), para el selector de "Perfil de proyecto" del
    formulario. El label sale de la primera línea si matchea
    `# Constitution — <label>`; si no, se usa el id (nombre de archivo)."""
    directory = _constitutions_dir(base_dir)
    if not os.path.isdir(directory):
        return []
    items = []
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".md"):
            continue
        cid = name[: -len(".md")]
        try:
            with open(os.path.join(directory, name), encoding="utf-8") as f:
                first_line = f.readline().strip()
        except OSError:
            first_line = ""
        prefix = "# Constitution — "
        label = first_line[len(prefix):].strip() if first_line.startswith(prefix) else cid
        items.append({"id": cid, "label": label})
    return items


# Documentos que cada corrida vuelve a escribir: no se heredan de la anterior
# (si no, la ingesta al grafo los volvería a contar como de esta corrida).
_PIPELINE_DOCS = {"REQUIREMENTS.md", "ARCHITECTURE.md", "TASKS.md", "QA_SECURITY.md", "DEPLOYMENT.md"}
_MAX_BASE_BYTES = 400_000


def latest_base_run(project_id, db_path=None):
    """La última corrida completa (no bloqueada) del workspace cuya carpeta
    de artefactos sigue existiendo: el producto sobre el que itera la
    corrida nueva. `None` en la primera corrida."""
    conn = connect(db_path or DB_PATH)
    try:
        rows = conn.execute(
            "SELECT run_id, artifacts_dir FROM runs WHERE project_id=? AND mode='live' "
            "AND status='complete' AND COALESCE(blocked, 0)=0 ORDER BY created_at DESC",
            (project_id,),
        ).fetchall()
    finally:
        conn.close()
    for run_id, artifacts_dir in rows:
        if artifacts_dir and os.path.isdir(artifacts_dir):
            return run_id, artifacts_dir
    return None


def _run_artifacts(run_id, db_path=None):
    """`(run_id, carpeta)` de una corrida si su carpeta de artefactos sigue ahí."""
    if not run_id:
        return None
    conn = connect(db_path or DB_PATH)
    try:
        row = conn.execute("SELECT artifacts_dir FROM runs WHERE run_id=?", (run_id,)).fetchone()
    finally:
        conn.close()
    return (run_id, row["artifacts_dir"]) if row and row["artifacts_dir"] and os.path.isdir(row["artifacts_dir"]) else None


def load_base_files(artifacts_dir, exclude=()):
    """`{ruta: contenido}` del producto de una corrida: código, tests y
    config, sin los documentos del pipeline (esos los reescribe cada fase) ni
    los de los roles personalizados (`exclude`)."""
    from sdlc_agent.core import preview

    files, total = {}, 0
    for rel, full in preview._walk(artifacts_dir):
        if rel in _PIPELINE_DOCS or rel in exclude:
            continue
        content = preview._read(full)
        if content is None:
            continue
        total += len(content)
        if total > _MAX_BASE_BYTES:
            break
        files[rel] = content
    return files


def read_constitution(base_dir, constitution_id=None):
    cid = constitution_id or DEFAULT_CONSTITUTION_ID
    path = os.path.join(_constitutions_dir(base_dir), f"{cid}.md")
    if not os.path.exists(path):
        return (
            f"(no se encontró el perfil de constitution '{cid}' — no hay "
            "principios no negociables explícitos para esta corrida)"
        )
    with open(path, encoding="utf-8") as f:
        return f.read()


_FINDING_LINE = re.compile(r"\bH-\d+\b")


def _wait_intervention(recorder, run_id, state, info, loop):
    """Pausa por Review gate bloqueado: avisa al dashboard con los hallazgos de
    QA, espera la decisión (o el timeout) y devuelve el valor para reanudar."""
    qa_report = state.get("artifacts", {}).get("QA_SECURITY.md") or state.get("qa_feedback") or ""
    findings = [ln.strip(" -*#") for ln in qa_report.splitlines() if _FINDING_LINE.search(ln)][:12]
    can_retry = bool(info.get("can_retry"))
    entry = approval.REGISTRY.open(run_id, "intervention", {"can_retry": can_retry})
    recorder.emit(
        "intervention_required",
        "review",
        {
            "reason": f"El Review gate bloqueó {_times(info.get('cycles') or loop.max_review_cycles)}: el loop no convergió.",
            "cycles": info.get("cycles"),
            "findings": findings,
            "qa_report": qa_report[:4000],
            "can_retry": can_retry,
            "interventions_left": loop.max_human_interventions - (state.get("interventions") or 0),
            "timeout_seconds": approval.timeout_seconds(),
        },
    )
    decision = entry.wait()
    approval.REGISTRY.close(run_id)
    if not isinstance(decision, dict):
        decision = {"action": "abort", "text": "", "timed_out": decision is None}
    recorder.emit(
        "intervention_result",
        "review",
        {"action": decision.get("action"), "text": decision.get("text", ""), "timed_out": bool(decision.get("timed_out"))},
    )
    return decision


def run_live(
    requirement,
    hub,
    base_dir=".",
    constitution_id=None,
    include_deploy=True,
    project_id=None,
    on_run_id=None,
    resume=None,
    brain_ref=None,
):
    """Corre el pipeline SDD (Specify -> Plan -> Tasks -> Implement -> Review
    [-> Deploy], con loop en Review) para `requirement`. Cada evento se
    transmite al Hub y se agrega a recordings/<run_id>.jsonl.

    `constitution_id` elige el perfil de `constitutions/*.md` a inyectar
    (default: `DEFAULT_CONSTITUTION_ID`). `include_deploy=False` corta el
    pipeline después de Review (que sigue siendo obligatorio) en vez de
    seguir a Deploy — ver `graph.build_graph`.

    `project_id` agrupa esta corrida en un workspace: si se da y existe,
    la corrida usa el vault de conocimiento de ese proyecto (en vez del
    global) y el set de roles activos que el proyecto tenga configurado
    (`include_deploy` se deriva entonces de si `devops` está entre esos
    roles, ignorando el parámetro). Sin `project_id`, el comportamiento es
    exactamente el de antes: vault global, todos los roles, `include_deploy`
    tal cual se pasó.

    El workspace también puede traer su propia configuración
    (`workspace_config.py`): Constitution, fichas de rol, límites del loop,
    guardrails y LLM. Cada sección que falta usa el comportamiento global.

    `on_run_id(run_id)` se llama apenas existe la corrida (lo usa
    `app/state.py` para saber qué corrida tiene activa cada workspace).

    `resume` (el `resume.plan()` de una corrida fallida más `from_run_id` y
    `extra_attempts`) hace que esta corrida continúe donde aquella se quedó:
    arranca en la fase que no terminó, con los artefactos ya entregados y
    `extra_attempts` reintentos de validación más por fase.

    `brain_ref` (ej. `P2P:SOL-001`) toma esa Solución del Cerebro CIX como
    requerimiento de origen (ver `cerebro_mcp.py`): su contexto se lee por MCP
    antes de la primera llamada al LLM y, si la corrida pasa el Review gate,
    se le devuelve un Entregable. Si el cerebro no responde, la corrida falla
    sin gastar nada; si falla la devolución, solo se avisa."""
    brain = None
    if resume:
        requirement, constitution_id, project_id = resume["requirement"], resume["constitution_id"], resume["project_id"]
        brain = resume.get("brain")
    init_db(DB_PATH)
    # `db_path=DB_PATH` explícito (no el default de `get_project`): así
    # un test que monkeypatchea `orchestrator.DB_PATH` (ver evals/) usa
    # la misma base para runs y para proyectos.
    project = get_project(project_id, db_path=DB_PATH) if project_id else None
    ws_config = (project or {}).get("config") or {}
    guardrail_rules = ws_config.get("guardrails") or None

    # El riel de entrada corre primero: el run_id (slug del requerimiento) y
    # el nombre de la carpeta de artefactos no deben heredar PII.
    input_check = check_input(requirement, guardrail_rules)
    requirement = input_check.text
    run_id = make_run_id(requirement)
    artifacts_dir = os.path.join(base_dir, "artifacts", run_id)
    os.makedirs(artifacts_dir, exist_ok=True)

    recorder = Recorder(hub, run_id, DB_PATH, project_id=project["id"] if project else None)
    if on_run_id:
        on_run_id(run_id)
    start_time = time.monotonic()

    try:
        ws_llm = workspace_config.workspace_llm(ws_config)
        info = provider_info(ws_llm) if ws_llm else provider_info()
        loop = LoopConfig.from_config(ws_config.get("loop"))

        if ws_config.get("constitution"):
            # Constitution escrita por el equipo: reemplaza al perfil elegido
            # en el formulario (`stack_policy` no restringe un id desconocido).
            cid, constitution, constitution_label = "custom", ws_config["constitution"], "Constitution del workspace"
        else:
            cid = constitution_id or DEFAULT_CONSTITUTION_ID
            constitution = read_constitution(base_dir, cid)
            constitution_label = next(
                (c["label"] for c in list_constitutions(base_dir) if c["id"] == cid), cid
            )

        # Workspace: si el proyecto existe, su set de roles manda sobre el
        # checkbox de Deploy — un proyecto sin `devops` no debe desplegar
        # aunque el form lo haya tildado. Si no hay proyecto (o no existe),
        # comportamiento legado: todos los roles, include_deploy tal cual.
        active_roles = project["active_roles"] if project else None
        if not ws_llm:
            # Lo que de verdad atiende la corrida: con overrides por rol (ruedita)
            # el global de .env puede no usarlo ningún rol.
            pairs = {resolve_role_model(r["id"]) for r in ROLES if active_roles is None or r["id"] in active_roles}
            provider, model = next(iter(pairs)) if len(pairs) == 1 else ("mixto", "por rol")
            info = {**info, "provider": provider, "model": model}
        effective_include_deploy = ("devops" in active_roles) if project else include_deploy
        # Roles personalizados del workspace (ver pipeline.py): se intercalan en la cadena.
        from sdlc_agent.core import pipeline

        custom = pipeline.custom_roles(ws_config)
        active_nodes = [r["node_id"] for r in ROLES if active_roles is None or r["id"] in active_roles]
        phases = pipeline.describe(custom, active_nodes, include_deploy=effective_include_deploy)

        def _run_start_payload(req):
            payload = {
                "requirement": req,
                "constitution": constitution,
                "constitution_id": cid,
                "constitution_label": constitution_label,
                "include_deploy": effective_include_deploy,
                "project_id": project["id"] if project else None,
                "provider": info["provider"],
                "model": info["model"],
                "langsmith_enabled": info["langsmith_enabled"],
                "langfuse_enabled": info["langfuse_enabled"],
                "pipeline": phases,
            }
            if resume:
                payload["resumed_from"] = resume["from_run_id"]
            if brain_ref or brain:
                payload["brain_ref"] = (brain or {}).get("ref") or brain_ref
            return payload

        # Riel de entrada: corre antes de tocar el LLM (y antes de exigir la
        # API key) — un requerimiento con inyección se bloquea sin gastar
        # nada; uno con PII sigue, pero ya redactado en todo el pipeline y
        # en lo que se persiste. Los findings se emiten después de
        # `run_start` para que el dashboard ya tenga la corrida abierta.
        def _emit_input_findings():
            for finding in input_check.findings:
                recorder.emit("guardrail_triggered", None, finding.as_payload())

        if input_check.action == "block":
            recorder.emit("run_start", None, _run_start_payload(requirement))
            _emit_input_findings()
            reasons = "; ".join(f.as_reason() for f in input_check.findings if f.action == "block")
            recorder.emit(
                "run_failed",
                None,
                {"reason": f"Guardrail de entrada bloqueó el requerimiento: {reasons}"},
            )
            return run_id

        # Guardrail de entrada "pide aprobación": antes de gastar una sola
        # llamada al LLM, una persona decide si el requerimiento sigue.
        input_asks = [f for f in input_check.findings if f.action == "ask"]
        if input_asks:
            recorder.emit("run_start", None, _run_start_payload(requirement))
            _emit_input_findings()
            reasons = "; ".join(f.as_reason() for f in input_asks)
            if not approval.ask(
                recorder, None, f"Un guardrail del workspace pide aprobación para empezar: {reasons}", kind="guardrail"
            ):
                recorder.emit(
                    "run_failed",
                    None,
                    {"reason": f"Una persona no aprobó el requerimiento (guardrail de entrada): {reasons}"},
                )
                return run_id

        try:
            # Un LLM por rol (pueden ser todos el mismo, si nadie configuró
            # overrides) — ver `llm.get_llm(role_id)` para el orden de
            # resolución. Falla rápido, antes de `run_start`, si cualquiera
            # de los roles activos tiene un proveedor/key inválido.
            # los personalizados usan el LLM del workspace o el global (o LLM_PROVIDER_<ID>)
            all_roles = ROLES + custom
            if ws_llm:
                # LLM propio del workspace: mismo proveedor/modelo/key para todos sus roles
                llm_by_role = {r["id"]: get_llm(r["id"], workspace_llm=ws_llm) for r in all_roles}
            else:
                llm_by_role = {r["id"]: get_llm(r["id"]) for r in all_roles}
            # Presupuesto de contexto de cada rol: el del workspace, el global
            # (ruedita/.env) o el de su proveedor — ver `llm.context_budget`.
            loop = dataclasses.replace(
                loop,
                budgets={
                    r["id"]: context_budget(resolve_role_model(r["id"], ws_llm)[0], loop.context_budget)
                    for r in all_roles
                },
            )
        except MissingApiKeyError as exc:
            if not input_asks:
                recorder.emit("run_start", None, _run_start_payload(requirement))
            recorder.emit("run_failed", None, {"reason": str(exc)})
            return run_id
        if resume:
            loop = dataclasses.replace(loop, max_validation_retries=loop.max_validation_retries + resume["extra_attempts"])
        callbacks = get_callbacks()

        if not input_asks:
            recorder.emit("run_start", None, _run_start_payload(requirement))
            _emit_input_findings()
        if resume:
            # la corrida nueva arranca con este estado: queda en el log para poder volver a continuarla
            recorder.emit(
                "run_resumed",
                None,
                {
                    "from_run_id": resume["from_run_id"],
                    "start_node": resume["start_node"],
                    "extra_attempts": resume["extra_attempts"],
                    "artifacts": resume["artifacts"],
                    "review_cycles": resume["review_cycles"],
                    "review_gate": resume["review_gate"],
                    "human_guidance": resume["human_guidance"],
                    "interventions": resume["interventions"],
                    "base_run_id": resume["base_run_id"],
                },
            )

        # Cerebro CIX (opcional): la Solución elegida y su vecindario entran al
        # contexto. Se lee una vez; una corrida que continúa reusa lo leído.
        if brain_ref and not brain:
            from sdlc_agent.integrations import cerebro_mcp

            try:
                brain = cerebro_mcp.solution_context(brain_ref, perfil=cerebro_mcp.workspace_perfil(ws_config))
            except cerebro_mcp.CerebroError as exc:
                recorder.emit("brain_context", None, {"ok": False, "ref": brain_ref, "error": str(exc)})
                recorder.emit("run_failed", None, {"reason": f"No se pudo leer {brain_ref} del Cerebro CIX: {exc}"})
                return run_id
            # Lo que viene del cerebro también pasa por el riel de entrada.
            brain_check = check_input(brain["text"], guardrail_rules)
            if brain_check.action == "block":
                reasons = "; ".join(f.as_reason() for f in brain_check.findings if f.action == "block")
                recorder.emit("brain_context", None, {"ok": False, "ref": brain_ref, "error": reasons})
                recorder.emit("run_failed", None, {"reason": f"Guardrail de entrada bloqueó el contexto del cerebro: {reasons}"})
                return run_id
            brain["text"] = brain_check.text
        if brain:
            # también al continuar: así se puede volver a continuar esta corrida
            recorder.emit("brain_context", None, {"ok": True, **brain})

        # Jira + Confluence (opcional): cuando Specify entrega REQUIREMENTS.md,
        # las historias RF-xx se crean en Jira y el documento se publica en
        # Confluence. Sin variables de Atlassian en .env no hace nada.
        from sdlc_agent.integrations import atlassian_sync

        if atlassian_sync.enabled():
            workspace = {"id": project["id"], "name": project["name"]} if project else None
            recorder.add_listener(atlassian_sync.make_listener(recorder, run_id, requirement, workspace))

        from sdlc_agent.knowledge.model import project_vault_dir

        llm_ref = {"value": llm_by_role}
        callbacks_ref = {"value": callbacks}
        recorder_ref = {"value": recorder}
        # Todas las herramientas de los agentes (y la escritura final de
        # artefactos) pasan por el gateway: permisos, hooks y eventos.
        gateway = Gateway(
            recorder=recorder,
            artifacts_dir=artifacts_dir,
            vault=project_vault_dir(project_id) if project else None,
        )
        gateway_ref = {"value": gateway}
        # Las dos pausas humanas: lo que diga el workspace gana sobre la ruedita/.env
        ws_loop = ws_config.get("loop") or {}
        require_approval = ws_loop["require_approval"] if "require_approval" in ws_loop else approval.enabled()
        human_on_block = ws_loop["human_on_block"] if "human_on_block" in ws_loop else approval.intervention_enabled()
        needs_approval = effective_include_deploy and require_approval
        try:
            graph = build_graph(
                llm_ref,
                callbacks_ref,
                recorder_ref,
                include_deploy=effective_include_deploy,
                gateway_ref=gateway_ref,
                require_approval=needs_approval,
                checkpointer=InMemorySaver() if (needs_approval or human_on_block) else None,
                active_roles=active_roles,
                human_intervention=human_on_block,
                roles_by_id=effective_roles(ws_config.get("roles")),
                loop=loop,
                guardrail_rules=guardrail_rules,
                start_at=resume["start_node"] if resume else None,
                custom_roles=custom,
            )
        except ValueError as exc:  # la fase a retomar ya no está activa en el workspace
            recorder.emit("run_failed", None, {"reason": str(exc)})
            return run_id

        # 1 workspace = 1 producto: la corrida itera sobre el código de la
        # última corrida completa del workspace en vez de partir de cero.
        # Una corrida que continúa conserva la base que tenía la original.
        if resume:
            base = _run_artifacts(resume["base_run_id"])
        else:
            base = latest_base_run(project["id"]) if project else None
        base_files = load_base_files(base[1], exclude={c["entrega"] for c in custom}) if base else {}
        if base:
            recorder.emit(
                "iteration_base",
                None,
                {"base_run_id": base[0], "files": sorted(base_files)},
            )

        initial_state = {
            "requirement": requirement,
            "constitution": constitution,
            "constitution_id": cid,
            "artifacts": {},
            "review_cycles": 0,
            "project_id": project["id"] if project else None,
            "base_files": base_files,
            "stack_id": ws_config.get("stack") or cid,
            "skills": ws_config.get("skills"),
            "base_run_id": base[0] if base else None,
            "brain_ref": brain["ref"] if brain else None,
            "brain_context": brain["text"] if brain else None,
        }
        if resume:
            initial_state.update(
                artifacts=dict(resume["artifacts"]),
                review_cycles=resume["review_cycles"],
                review_gate=resume["review_gate"],
                qa_feedback=resume["qa_feedback"],
                human_guidance=resume["human_guidance"],
                interventions=resume["interventions"],
            )
        # Cada gate personalizado puede repetir el tramo que vuelve a recorrer.
        extra_steps = 4 * len(custom) + sum((c["max_ciclos"] or 0) * (len(phases) + 2) for c in custom if c["tipo"] == "gate")
        config = {"recursion_limit": 25 + extra_steps, "configurable": {"thread_id": run_id}}

        try:
            final_state = graph.invoke(initial_state, config=config)
            # Pausas humanas: el grafo se detuvo con `interrupt`; se espera la
            # decisión del dashboard y se reanuda con `Command(resume=...)`.
            while final_state.get("__interrupt__"):
                info = final_state["__interrupt__"][0].value or {}
                if info.get("type") == "review_blocked":
                    decision = _wait_intervention(recorder, run_id, final_state, info, loop)
                else:
                    decision = approval.ask(
                        recorder, "deploy", "El Review gate autorizó el pase; falta la aprobación humana para Deploy."
                    )
                final_state = graph.invoke(Command(resume=decision), config=config)
        except RunFailed as exc:
            recorder.emit("run_failed", None, {"reason": str(exc)})
            return run_id
        except Exception as exc:  # noqa: BLE001 - cualquier falla de red/API no atrapada antes
            recorder.emit("error", None, {"role_name": None, "message": str(exc)[:300]})
            recorder.emit("run_failed", None, {"reason": str(exc)[:300]})
            return run_id

        persisted = {}
        # El producto completo: lo heredado de la iteración anterior más lo
        # que entregó esta corrida (que gana si tocó el mismo archivo).
        product = {**base_files, **final_state.get("artifacts", {})}
        for path, content in product.items():
            try:
                gateway.call("harness", "write_file", phase="persist", path=path, content=content)
            except ToolDenied:
                # ruta fuera de la carpeta o veto de un hook: el gateway ya
                # emitió `permission_denied`; se omite solo ese archivo.
                continue
            persisted[path] = content

        # "Bloqueado" es específicamente "el loop de Review no convergió
        # tras `loop.max_review_cycles`" (terminó en el nodo `blocked`) — no
        # "no llegó a Deploy", que ahora también pasa a propósito cuando
        # include_deploy=False. Antes se calculaba a partir de
        # last_role != "devops", lo que confundía ambos casos.
        # Un override humano deja review_gate en PASA: no cuenta como bloqueo.
        blocked = (
            final_state.get("review_gate") == "BLOQUEA"
            and final_state.get("review_cycles", 0) >= loop.max_review_cycles
        ) or final_state.get("approved") is False or bool(final_state.get("blocked_by"))
        gate_override = final_state.get("gate_override")

        # Retroalimentación del grafo de conocimiento: lo que generó esta
        # corrida entra al vault. Un fallo acá nunca debe romper la corrida.
        if os.environ.get("KG_AUTO_INGEST", "on").strip().lower() not in ("off", "0", "false", "no"):
            try:
                from sdlc_agent.knowledge.ingest import ingest_run

                stats = ingest_run(
                    run_id,
                    artifacts_dir,
                    requirement=requirement,
                    vault=project_vault_dir(project_id) if project else None,
                    base_run_id=base[0] if base else None,
                )
                recorder.emit("kg_updated", None, {"entities": stats["entities"], "skipped": stats["skipped"]})
            except Exception as exc:  # noqa: BLE001
                recorder.emit("error", None, {"role_name": None, "message": f"ingesta al grafo falló: {str(exc)[:200]}"})

        # GitHub (opcional): solo lo que pasó el Review gate (y la aprobación
        # humana, si está activa) se publica, como PR en el repo del
        # workspace. Un fallo de GitHub nunca rompe la corrida.
        from sdlc_agent.integrations import github_publish

        github_result = None
        if github_publish.enabled():
            if blocked:
                recorder.emit(
                    "github_publish",
                    "persist",
                    {"ok": False, "skipped": True, "reason": "la corrida terminó bloqueada: no se publica en GitHub"},
                )
            else:
                try:
                    result = gateway.call(
                        "harness",
                        "publish_repo",
                        phase="persist",
                        files=persisted,
                        run_id=run_id,
                        requirement=requirement,
                        project_id=project["id"] if project else None,
                        gate_override=gate_override,
                    )
                    github_result = result
                    recorder.emit("github_publish", "persist", result)
                except Exception as exc:  # noqa: BLE001 - red, permisos del token, veto del harness...
                    recorder.emit("github_publish", "persist", {"ok": False, "error": str(exc)[:300]})

        # Cerebro CIX: lo que pasó el Review gate vuelve como Entregable
        # pendiente de aprobación. Un fallo acá nunca rompe la corrida.
        if brain:
            from sdlc_agent.integrations import cerebro_mcp

            if blocked:
                recorder.emit("brain_delivered", "persist", {"ok": False, "skipped": True,
                              "reason": "la corrida terminó bloqueada: no se devuelve al cerebro"})
            elif cerebro_mcp.enabled() and cerebro_mcp.config()["deliver"]:
                try:
                    result = cerebro_mcp.deliver(
                        brain,
                        run_id,
                        requirement_ids=cerebro_mcp.requirement_ids(final_state.get("artifacts", {}).get("REQUIREMENTS.md")),
                        artifacts=list(persisted),
                        pr_url=((github_result or {}).get("pr") or {}).get("url"),
                        gate_override=bool(gate_override),
                    )
                    ok = bool(result.get("registrado"))
                    recorder.emit("brain_delivered", "persist", {"ok": ok, "ref": brain["ref"], **result})
                except Exception as exc:  # noqa: BLE001
                    recorder.emit("brain_delivered", "persist", {"ok": False, "ref": brain["ref"], "motivo": str(exc)[:300]})

        recorder.emit(
            "run_complete",
            None,
            {
                "artifacts_dir": artifacts_dir,
                "artifact_count": len(final_state.get("artifacts", {})),
                "elapsed_seconds": round(time.monotonic() - start_time, 1),
                "blocked": blocked,
                "gate_override": bool(gate_override),
            },
        )
    finally:
        recorder.close()

    return run_id


if __name__ == "__main__":
    import sys
    import threading
    from sdlc_agent.core.events import Hub

    requirement = " ".join(sys.argv[1:]) or "Un contador de palabras para archivos de texto"
    hub = Hub()

    def _print_event(event):
        payload = event["payload"]
        if event["type"] == "message_delta":
            print(payload["text"], end="", flush=True)
        else:
            print(f"\n[{event['type']}] {event['phase']} {payload}", flush=True)

    q = hub.subscribe()

    def _drain():
        while True:
            _print_event(q.get())

    threading.Thread(target=_drain, daemon=True).start()
    run_live(requirement, hub, base_dir=paths.PROJECT_ROOT)
