"""Continuar una corrida fallida donde se quedó.

Una corrida `failed` (una fase agotó sus reintentos, o el LLM/la red falló)
conserva en su log de eventos todo lo que las fases anteriores ya entregaron.
`plan()` reconstruye de ahí el estado del grafo y la fase que no terminó, para
que una corrida nueva arranque en esa fase en vez de repetir todo el pipeline.
Sin dependencias de LangGraph: solo lee SQLite.
"""

import json

from sdlc_agent.storage.db import DB_PATH, connect

# Intentos de validación extra que se le dan a la corrida que continúa
# (se suman a `loop.max_validation_retries` del workspace).
DEFAULT_EXTRA_ATTEMPTS = 2
MAX_EXTRA_ATTEMPTS = 5


def plan(run_id, db_path=None):
    """`{"resumable": True, ...}` con lo necesario para continuar la corrida, o
    `{"resumable": False, "reason": ...}`. `None` si la corrida no existe."""
    conn = connect(db_path or DB_PATH)
    try:
        run = conn.execute("SELECT status FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if run is None:
            return None
        rows = conn.execute("SELECT type, phase, payload FROM events WHERE run_id=? ORDER BY id", (run_id,)).fetchall()
    finally:
        conn.close()

    if run["status"] != "failed":
        return {"resumable": False, "reason": "solo se puede continuar una corrida que falló"}

    start = {}
    artifacts = {}
    review_cycles, review_gate = 0, None
    guidance, interventions = [], 0
    base_run_id = None
    brain = None  # contexto del Cerebro CIX ya leído (ver cerebro_mcp.py)
    current = failed = None  # fase en curso / fase que se rindió
    for type_, phase, raw in rows:
        p = json.loads(raw)
        if type_ == "run_start":
            start = p
        elif type_ == "run_resumed":
            artifacts = dict(p.get("artifacts") or {})
            review_cycles, review_gate = p.get("review_cycles", 0), p.get("review_gate")
            guidance = [g for g in [p.get("human_guidance")] if g]
            interventions = p.get("interventions", 0)
            base_run_id = p.get("base_run_id")
            current, failed = p.get("start_node"), None
        elif type_ == "brain_context" and p.get("ok"):
            brain = {k: v for k, v in p.items() if k != "ok"}
        elif type_ == "iteration_base":
            base_run_id = p.get("base_run_id")
        elif type_ == "artifact_created":
            artifacts[p["path"]] = p["content"]
        elif type_ == "phase_start":
            current, failed = phase, None
        elif type_ == "phase_end" and phase == current:
            current = None
        elif type_ == "phase_failed":
            failed = phase
        elif type_ == "review_gate":
            review_gate, review_cycles = p.get("result"), p.get("cycle", review_cycles)
        elif type_ == "intervention_result" and p.get("action") == "retry":
            interventions += 1
            guidance.append(f"[Indicación {interventions}] {p.get('text', '')}")

    start_node = failed or current
    if not start.get("requirement") or not start_node:
        return {
            "resumable": False,
            "reason": "la corrida falló antes de que empezara ninguna fase: lanzala de nuevo desde Ejecutar",
        }
    return {
        "resumable": True,
        "start_node": start_node,
        "requirement": start["requirement"],
        "constitution_id": None if start.get("constitution_id") == "custom" else start.get("constitution_id"),
        "project_id": start.get("project_id"),
        "artifacts": artifacts,
        "review_cycles": review_cycles,
        "review_gate": review_gate,
        "qa_feedback": artifacts.get("QA_SECURITY.md") if review_gate == "BLOQUEA" else None,
        "human_guidance": "\n\n".join(guidance) or None,
        "interventions": interventions,
        "base_run_id": base_run_id,
        "brain": brain,
    }
