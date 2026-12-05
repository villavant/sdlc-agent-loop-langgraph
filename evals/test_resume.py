"""Continuar una corrida fallida: arranca en la fase que no terminó, con lo que
las anteriores ya entregaron y más reintentos (con FakeLLM, sin red)."""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fastapi.testclient import TestClient  # noqa: E402

from sdlc_agent.core import orchestrator  # noqa: E402
from sdlc_agent.core import resume  # noqa: E402
from sdlc_agent.core.events import Hub  # noqa: E402
from sdlc_agent.storage import db as _storage_db  # noqa: E402
from evals.test_pipeline_e2e import IMPL_OK, FakeLLM, _script, env  # noqa: E402,F401

NO_FILES = "Perdón, no pude armar los archivos."


def _fail_in_implement(env):
    llm = FakeLLM(_script([NO_FILES]))
    env.patch.setattr(orchestrator, "get_llm", lambda role_id=None: llm)
    return orchestrator.run_live("Un saludador por nombre", Hub(), base_dir=str(env.tmp))


def _events(env, run_id):
    conn = _storage_db.connect(env.db)
    rows = conn.execute("SELECT type, phase, payload FROM events WHERE run_id=? ORDER BY id", (run_id,)).fetchall()
    conn.close()
    return [(t, p, json.loads(j)) for t, p, j in rows]


def test_plan_finds_the_phase_that_gave_up_and_what_was_delivered(env):  # noqa: F811
    run_id = _fail_in_implement(env)
    found = resume.plan(run_id, env.db)
    assert found["resumable"] and found["start_node"] == "implement"
    assert set(found["artifacts"]) == {"REQUIREMENTS.md", "ARCHITECTURE.md", "TASKS.md"}
    assert found["requirement"] == "Un saludador por nombre"


def test_continue_skips_finished_phases_and_completes(env):  # noqa: F811
    failed_id = _fail_in_implement(env)
    plan = {**resume.plan(failed_id, env.db), "from_run_id": failed_id, "extra_attempts": 1}

    llm = FakeLLM(_script([IMPL_OK]))
    env.patch.setattr(orchestrator, "get_llm", lambda role_id=None: llm)
    run_id = orchestrator.run_live("ignorado", Hub(), base_dir=str(env.tmp), resume=plan)

    assert run_id != failed_id
    roles_called = [role for role, _ in llm.seen]
    assert roles_called[0] == "Implement" and "Specify" not in roles_called and "Plan" not in roles_called
    # el Developer recibe lo que ya existía
    assert "RF-01" in llm.seen[0][1]
    events = _events(env, run_id)
    types_ = [t for t, _, _ in events]
    assert types_[:2] == ["run_start", "run_resumed"] and "run_complete" in types_
    assert events[0][2]["resumed_from"] == failed_id and events[0][2]["requirement"] == "Un saludador por nombre"
    # el producto completo (documentos viejos + código nuevo) quedó en la carpeta de la corrida nueva
    root = env.tmp / "artifacts" / run_id
    assert (root / "REQUIREMENTS.md").is_file() and (root / "hello" / "greeter.py").is_file()


def test_a_continued_run_that_fails_again_can_be_continued_again(env):  # noqa: F811
    failed_id = _fail_in_implement(env)
    plan = {**resume.plan(failed_id, env.db), "from_run_id": failed_id, "extra_attempts": 1}
    llm = FakeLLM(_script([NO_FILES]))
    env.patch.setattr(orchestrator, "get_llm", lambda role_id=None: llm)
    second_id = orchestrator.run_live("ignorado", Hub(), base_dir=str(env.tmp), resume=plan)

    again = resume.plan(second_id, env.db)
    assert again["resumable"] and again["start_node"] == "implement"
    assert set(again["artifacts"]) == {"REQUIREMENTS.md", "ARCHITECTURE.md", "TASKS.md"}


def test_only_failed_runs_with_a_started_phase_are_resumable(env):  # noqa: F811
    llm = FakeLLM(_script([IMPL_OK]))
    env.patch.setattr(orchestrator, "get_llm", lambda role_id=None: llm)
    ok_id = orchestrator.run_live("Un saludador", Hub(), base_dir=str(env.tmp))
    assert resume.plan(ok_id, env.db)["resumable"] is False
    assert resume.plan("no-existe", env.db) is None


def test_continue_api_validates_and_reports(env):  # noqa: F811
    from sdlc_agent.api import state
    from sdlc_agent.api.main import app
    import sdlc_agent.api.routers.runs as runs_router

    env.patch.setattr(runs_router, "DB_PATH", env.db)
    failed_id = _fail_in_implement(env)
    started = []
    env.patch.setattr(state, "start_live", lambda *a, **kw: started.append((a, kw)) or None)
    client = TestClient(app)

    info = client.get(f"/api/runs/{failed_id}/resume").json()
    assert info["resumable"] and info["phase"] == "implement" and info["artifact_count"] == 3
    assert client.get("/api/runs/no-existe/resume").status_code == 404
    assert client.post("/api/runs/no-existe/continue", json={}).status_code == 404
    for bad in (0, 99, "dos", True):
        assert client.post(f"/api/runs/{failed_id}/continue", json={"extra_attempts": bad}).status_code == 400
    assert not started

    res = client.post(f"/api/runs/{failed_id}/continue", json={"extra_attempts": 3})
    assert res.status_code == 202
    (_, kwargs), = started
    assert kwargs["resume"]["from_run_id"] == failed_id and kwargs["resume"]["extra_attempts"] == 3

    env.patch.setattr(state, "start_live", lambda *a, **kw: "este workspace ya tiene una corrida activa")
    assert client.post(f"/api/runs/{failed_id}/continue", json={}).status_code == 409
