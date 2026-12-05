"""Roles personalizados por workspace (pipeline.py): validación, orden de la
cadena y corridas reales con un LLM falso (productor, gate que vuelve atrás y
gate que agota sus ciclos)."""

import json
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.core import orchestrator  # noqa: E402
from sdlc_agent.core import pipeline  # noqa: E402
from sdlc_agent.core import resume  # noqa: E402
from sdlc_agent.config import workspace_config  # noqa: E402
from sdlc_agent.storage import db as app_db  # noqa: E402
from sdlc_agent.core.events import Hub  # noqa: E402
from evals.test_pipeline_e2e import ARCH, DEPLOY, IMPL_OK, QA, REQ, TASKS, env  # noqa: E402,F401
from sdlc_agent.knowledge import model as kg_model  # noqa: E402
from sdlc_agent.storage import db as _storage_db  # noqa: E402

UX = {"id": "ux_designer", "nombre": "UX Designer", "despues_de": "specify", "recibe": ["REQUIREMENTS.md"], "entrega": "UX.md"}
GATE = {"id": "compliance", "nombre": "Compliance", "tipo": "gate", "despues_de": "implement", "entrega": "COMPLIANCE.md",
        "si_bloquea_vuelve_a": "implement", "max_ciclos": 2}
UX_OUT = "ARCHIVO: UX.md\nPantalla única con un campo nombre.\n===FIN ARCHIVO===\nListo, Arquitecto/a."
PASS = "REVIEW_GATE: PASA\nARCHIVO: COMPLIANCE.md\nCumple.\n===FIN ARCHIVO===\nListo, QA."
BLOCK = "REVIEW_GATE: BLOQUEA\nARCHIVO: COMPLIANCE.md\nFalta el aviso legal en greeter.py.\n===FIN ARCHIVO===\nDeveloper, corregí."


class ScriptLLM:
    """Responde según la 'Fase SDD: <nombre>' del system prompt; guarda lo que vio cada fase."""

    def __init__(self, script):
        self.script = {k: list(v) for k, v in script.items()}
        self.seen = []

    def stream(self, messages, config=None):
        system, human = messages[0].content, messages[1].content
        role = next(name for name in self.script if f"Fase SDD: {name}" in system)
        queue = self.script[role]
        text = queue.pop(0) if len(queue) > 1 else queue[0]
        self.seen.append((role, human))
        yield types.SimpleNamespace(content=text, usage_metadata=None)
        yield types.SimpleNamespace(content="", usage_metadata={"input_tokens": 10, "output_tokens": 10, "total_tokens": 20})


def _script(**extra):
    base = {"Specify": [REQ], "Plan": [ARCH], "Tasks": [TASKS], "Implement": [IMPL_OK], "Review": [QA], "Deploy": [DEPLOY]}
    return {**base, **extra}


def _run(env, custom_roles, llm, roles=("product_owner", "architect", "tech_lead", "developer", "qa_security", "devops")):  # noqa: F811
    config, errors = workspace_config.validate({"pipeline": {"custom_roles": custom_roles}})
    assert not errors, errors
    env.patch.setattr(kg_model, "VAULT_DIR", env.vault)
    app_db.init_db(env.db)
    app_db.create_project("grupo-a", "Grupo A", list(roles), config=config, db_path=env.db)
    env.patch.setattr(orchestrator, "get_llm", lambda role_id=None: llm)
    run_id = orchestrator.run_live("Un saludador por nombre", Hub(), base_dir=str(env.tmp), project_id="grupo-a")
    conn = _storage_db.connect(env.db)
    rows = conn.execute("SELECT type, phase, payload FROM events WHERE run_id=? ORDER BY seq", (run_id,)).fetchall()
    conn.close()
    return run_id, [(t, p, json.loads(x)) for t, p, x in rows]


def _phases(events):
    return [p for t, p, _ in events if t == "phase_start"]


# --- validación ------------------------------------------------------------------


def test_validation_rules():
    errors = []
    assert pipeline.validate({"custom_roles": [UX, GATE]}, errors) and not errors
    bad = [
        ({**UX, "id": "plan"}, "es de un rol del pipeline"),
        ({**UX, "entrega": "REQUIREMENTS.md"}, "ya lo entrega otro rol"),
        ({**UX, "despues_de": "deploy"}, "'despues_de' debe ser una fase"),
        ({**GATE, "si_bloquea_vuelve_a": "review"}, "solo puede volver a un rol anterior"),
        ({**GATE, "si_bloquea_vuelve_a": "specify"}, "se cruzan"),
        ({**GATE, "max_ciclos": 9}, "'max_ciclos'"),
    ]
    for role, message in bad:
        errors = []
        assert pipeline.validate({"custom_roles": [role]}, errors) is None
        assert any(message in e for e in errors), (role, errors)
    errors = []
    pipeline.validate({"custom_roles": [{**UX, "id": f"r{i}x", "entrega": f"R{i}.md"} for i in range(5)]}, errors)
    assert errors == [f"como máximo {pipeline.MAX_CUSTOM_ROLES} roles personalizados"]


def test_order_and_inactive_anchor():
    roles = [UX, {**UX, "id": "copy", "nombre": "Copy", "despues_de": "ux_designer", "entrega": "COPY.md"},
             {**UX, "id": "arq_extra", "nombre": "Extra", "despues_de": "plan", "entrega": "EXTRA.md"}, GATE]
    assert pipeline.order(roles) == ["specify", "ux_designer", "copy", "plan", "arq_extra", "tasks", "implement", "compliance", "review", "deploy"]
    # sin Arquitecto/a, lo que iba detrás de Plan se engancha detrás de la fase activa anterior
    assert pipeline.order(roles, ["specify", "implement", "review"]) == [
        "specify", "ux_designer", "copy", "arq_extra", "implement", "compliance", "review"]


# --- corridas ----------------------------------------------------------------------


def test_producer_runs_in_place_and_feeds_next_phases(env):
    llm = ScriptLLM(_script(**{"UX Designer": [UX_OUT]}))
    _, events = _run(env, [UX], llm)
    assert _phases(events) == ["specify", "ux_designer", "plan", "tasks", "implement", "review", "deploy"]
    start = next(p for t, _, p in events if t == "run_start")
    assert [ph["id"] for ph in start["pipeline"]][:3] == ["specify", "ux_designer", "plan"]
    assert start["pipeline"][1] == {"id": "ux_designer", "name": "UX Designer", "sdd": "UX Designer", "custom": True, "tipo": "productor"}
    seen = dict(llm.seen)
    assert "REQUIREMENTS.md" in seen["UX Designer"] and "Un saludador por nombre" in seen["UX Designer"]
    assert "--- UX.md ---" in seen["Plan"]  # lo que entrega llega a las fases siguientes
    assert any(t == "run_complete" for t, _, _ in events)


def test_recibe_limits_artifacts(env):
    llm = ScriptLLM(_script(**{"UX Designer": [UX_OUT], "Extra": ["ARCHIVO: EXTRA.md\nok\n===FIN ARCHIVO==="]}))
    extra = {**UX, "id": "extra", "nombre": "Extra", "despues_de": "plan", "entrega": "EXTRA.md", "recibe": ["UX.md"]}
    _run(env, [UX, extra], llm)
    seen = dict(llm.seen)["Extra"]
    assert "--- UX.md ---" in seen and "--- ARCHITECTURE.md ---" not in seen and "--- REQUIREMENTS.md ---" not in seen


def test_gate_blocks_then_passes(env):
    llm = ScriptLLM(_script(Compliance=[BLOCK, PASS], Implement=[IMPL_OK, IMPL_OK]))
    _, events = _run(env, [GATE], llm)
    assert _phases(events) == ["specify", "plan", "tasks", "implement", "compliance", "implement", "compliance", "review", "deploy"]
    gates = [p for t, _, p in events if t == "custom_gate"]
    assert [(g["result"], g["cycle"]) for g in gates] == [("BLOQUEA", 1), ("PASA", 1)]
    # el Developer recibe el feedback del gate en su segundo intento
    implement_contexts = [h for r, h in llm.seen if r == "Implement"]
    assert "Falta el aviso legal" not in implement_contexts[0] and "Falta el aviso legal" in implement_contexts[1]
    done = next(p for t, _, p in events if t == "run_complete")
    assert done["blocked"] is False


def test_gate_exhausts_cycles_and_blocks(env):
    llm = ScriptLLM(_script(Compliance=[BLOCK]))
    _, events = _run(env, [GATE], llm)
    assert _phases(events).count("compliance") == 2
    blocked = next((p, pl) for t, p, pl in events if t == "run_blocked")
    assert blocked[0] == "compliance" and "Compliance bloqueó el pase 2 veces" in blocked[1]["reason"]
    assert "review" not in _phases(events)
    assert next(p for t, _, p in events if t == "run_complete")["blocked"] is True


def test_gate_without_verdict_line_is_retried(env):
    no_line = "ARCHIVO: COMPLIANCE.md\nCumple.\n===FIN ARCHIVO==="
    llm = ScriptLLM(_script(Compliance=[no_line, PASS]))
    _, events = _run(env, [GATE], llm)
    failed = [p for t, _, p in events if t == "validation_failed"]
    assert any("REVIEW_GATE" in " ".join(f["reasons"]) for f in failed)
    assert any(t == "run_complete" for t, _, _ in events)


def test_resume_at_custom_phase(env):
    llm = ScriptLLM(_script(**{"UX Designer": ["sin archivo"]}))
    run_id, events = _run(env, [UX], llm)
    assert any(t == "run_failed" for t, _, _ in events)
    plan = resume.plan(run_id, db_path=env.db)
    assert plan["resumable"] and plan["start_node"] == "ux_designer"
