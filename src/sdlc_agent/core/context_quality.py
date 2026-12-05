"""Señales de calidad del contexto que viaja por el grafo SDLC.

Determinístico y sin LLM (mismo espíritu que `knowledge/lint.py` y
`guardrails/traceability.py`, que reusa acá): no reemplazan juicio humano,
son heurísticas para detectar de un vistazo si una fase mandó/recibió un
contexto sano — inflado de contenido compresible, cerca del límite de
tokens del proveedor, en un loop de Review que no converge, o con
referencias cruzadas rotas entre artefactos.
"""

import difflib

from sdlc_agent.guardrails.traceability import rf_not_covered_by_tasks
from sdlc_agent.knowledge.digest import digest_doc
from sdlc_agent.knowledge.model import HOME_DOC
from sdlc_agent.knowledge.parse import ID_RE, _blocks

# Pesos del score compuesto; si una dimensión no aplica (p. ej. `convergence`
# antes de que arranque el loop de Review) se ignora y se redistribuye su peso.
_WEIGHTS = {"budget": 0.3, "redundancy": 0.3, "convergence": 0.2, "consistency": 0.2}


def budget_score(input_tokens, budget):
    """Qué tan cerca está `input_tokens` del presupuesto configurado — 100 =
    lejos del límite, 0 = en el límite o pasado (riesgo de truncar/romper
    con proveedores de rate limit bajo, como el caso Groq 8K TPM)."""
    if not budget or input_tokens is None:
        return None
    ratio = max(0.0, min(1.0, input_tokens / budget))
    return round(100 * (1 - ratio), 1)


def _digestible_len(path, content):
    summary = digest_doc(path, content)
    return len(summary) if summary else len(content)


def minimal_context_chars(constitution, requirement, artifacts, keep_full):
    """Tamaño hipotético del contexto si cada artefacto que no necesita ir
    completo (`keep_full`, igual criterio que `_FULL_DOCS_BY_ROLE` en
    graph.py) se mandara resumido por IDs vía `digest_doc` — la misma
    compresión que ya existe para `CONTEXT_MODE=graph`. Se usa como piso de
    comparación contra lo que realmente se mandó, sin importar qué modo
    esté activo en esta corrida."""
    total = len(constitution or "") + len(requirement or "")
    for path, content in (artifacts or {}).items():
        total += len(content) if path in keep_full else _digestible_len(path, content)
    return total


def redundancy_score(actual_context_chars, minimal_chars):
    """100 = lo que se mandó ya es ~tan chico como el mínimo comprimible; se
    acerca a 0 cuanto más bulto compresible (artefactos viejos repetidos
    completos) se está cargando en cada llamada."""
    if not actual_context_chars:
        return 100.0
    ratio = 1 - (minimal_chars / actual_context_chars)
    ratio = max(0.0, min(1.0, ratio))
    return round(100 * (1 - ratio), 1)


def convergence_score(review_cycles, max_cycles, prev_feedback, new_feedback):
    """None hasta que arranca el loop de Review. Baja con cada ciclo, y se
    castiga más si el feedback de QA se repite casi igual entre ciclos —
    señal de que el contexto (el feedback previo) no le está alcanzando al
    Developer para corregir lo que hace falta."""
    if not review_cycles:
        return None
    base = 100 * (1 - review_cycles / max_cycles)
    if prev_feedback and new_feedback:
        similarity = difflib.SequenceMatcher(None, prev_feedback, new_feedback).ratio()
        if similarity > 0.6:
            base *= 0.5
    return round(max(0.0, base), 1)


def consistency_score(artifacts):
    """Referencias cruzadas rotas (un ID mencionado que no está definido en
    ningún artefacto de la corrida) + huecos de cobertura RF -> tarea, mismo
    criterio que `knowledge/lint.py::find_gaps` pero aplicado en memoria al
    set de artefactos de esta corrida en vez de al vault persistido."""
    artifacts = artifacts or {}
    defined = set()
    for doc_name, text in artifacts.items():
        prefixes = {p for p, home in HOME_DOC.items() if home == doc_name}
        defs, _refs = _blocks(text, prefixes, doc_name)
        defined.update(defs.keys())

    def _covered_by_a_child(code):
        # "CA-01" referenciado sin sub-índice es un shorthand válido para
        # "todos los criterios de esa historia" cuando sí existen CA-01.1,
        # CA-01.2… — no es una referencia rota, es el mismo patrón que ya
        # usan los propios roles (ej. "Cubre: RF-01, CA-01" en vez de listar
        # cada CA-01.y suelto).
        prefix = code + "."
        return any(d.startswith(prefix) for d in defined)

    issues = []
    for doc_name, text in artifacts.items():
        mentioned = {f"{m.group(1)}-{m.group(2)}" for m in ID_RE.finditer(text)}
        for code in sorted(mentioned - defined):
            if _covered_by_a_child(code):
                continue
            issues.append(f"{doc_name} referencia {code}, no definido en ningún artefacto de la corrida")

    # antes de que exista TASKS.md (fases Specify/Plan) el chequeo de
    # cobertura no aplica todavía — Tasks ni corrió.
    if "TASKS.md" in artifacts:
        missing = rf_not_covered_by_tasks(artifacts.get("REQUIREMENTS.md", ""), artifacts["TASKS.md"])
        for rf in missing:
            issues.append(f"{rf} no está cubierto por ninguna tarea de TASKS.md")

    score = 100.0 if not issues else max(0.0, 100.0 - 20 * len(issues))
    return score, issues


def composite_score(components):
    available = {k: v for k, v in components.items() if v is not None}
    if not available:
        return None
    weight_sum = sum(_WEIGHTS[k] for k in available)
    return round(sum(_WEIGHTS[k] * v for k, v in available.items()) / weight_sum, 1)
