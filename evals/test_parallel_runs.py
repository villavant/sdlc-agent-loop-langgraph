"""Corridas en paralelo: una activa por workspace, eventos etiquetados con su
workspace y el SSE filtrado — lo que permite que varios grupos usen la misma
instancia a la vez (con FakeLLM, sin red)."""

import json
import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fastapi.testclient import TestClient  # noqa: E402

from sdlc_agent.core import orchestrator  # noqa: E402
from sdlc_agent.storage import db as app_db  # noqa: E402
from sdlc_agent.api import state  # noqa: E402
from sdlc_agent.api.routers import projects as projects_router  # noqa: E402
from sdlc_agent.api.routers import runs as runs_router  # noqa: E402
from sdlc_agent.core.events import Hub  # noqa: E402
from evals.test_pipeline_e2e import IMPL_OK, FakeLLM, _script, env  # noqa: E402,F401
from sdlc_agent.knowledge import model as kg_model  # noqa: E402
from sdlc_agent.storage import db as _storage_db  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_registry():
    state._active.clear()
    yield
    state._active.clear()


def test_one_active_run_per_workspace_and_a_global_cap(monkeypatch):
    release = threading.Event()
    started = threading.Barrier(3, timeout=10)

    def blocking():
        started.wait()
        release.wait(10)

    assert state._start("grupo-a", "live", blocking) is None
    # mismo workspace: rechazado; otro workspace: corre en paralelo
    assert "ya tiene una corrida activa" in state._start("grupo-a", "live", blocking)
    assert state._start("grupo-b", "live", blocking, run_id="r-b") is None
    started.wait()
    assert state.is_active("grupo-a") and state.is_active("grupo-b") and not state.is_active("grupo-c")
    assert state.active_run("grupo-b") == {"mode": "live", "run_id": "r-b"}
    assert state.active_run("grupo-c") is None

    monkeypatch.setenv("MAX_CONCURRENT_RUNS", "2")
    assert "máximo simultáneo" in state._start("grupo-c", "live", lambda: None)

    release.set()
    for _ in range(100):
        if not state._active:
            break
        threading.Event().wait(0.05)
    assert not state._active  # al terminar, cada workspace libera su lugar


def test_api_runs_in_parallel_and_rejects_a_second_run_in_the_same_workspace(tmp_path, monkeypatch):
    db = str(tmp_path / "app.db")
    app_db.init_db(db)
    monkeypatch.setattr(projects_router, "DB_PATH", db)
    monkeypatch.setattr(runs_router, "DB_PATH", db)
    release = threading.Event()
    seen = []

    def fake_run_live(requirement, hub, on_run_id=None, project_id=None, **_kwargs):
        on_run_id(f"run-de-{project_id}")
        seen.append(project_id)
        release.wait(10)

    monkeypatch.setattr(orchestrator, "run_live", fake_run_live)
    from sdlc_agent.api.main import app

    c = TestClient(app)
    a = c.post("/api/projects", json={"name": "Grupo A"}).json()["id"]
    b = c.post("/api/projects", json={"name": "Grupo B"}).json()["id"]
    try:
        assert c.post("/api/runs", json={"mode": "live", "requirement": "caso A", "project_id": a}).status_code == 202
        assert c.post("/api/runs", json={"mode": "live", "requirement": "caso B", "project_id": b}).status_code == 202
        again = c.post("/api/runs", json={"mode": "live", "requirement": "otra", "project_id": a})
        assert again.status_code == 409 and "workspace" in again.json()["error"]
        for _ in range(100):
            if len(seen) == 2:
                break
            threading.Event().wait(0.05)
        assert c.get(f"/api/runs/active?project_id={a}").json()["active"] == {"mode": "live", "run_id": f"run-de-{a}"}
        assert c.get("/api/runs/active").json()["active"] is None  # el "sin workspace" está libre
    finally:
        release.set()


def test_two_workspaces_run_at_once_and_each_event_carries_its_workspace(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(kg_model, "VAULT_DIR", env.vault)
    app_db.init_db(env.db)
    app_db.create_project("grupo-a", "Grupo A", ["product_owner", "developer", "qa_security"], db_path=env.db)
    app_db.create_project("grupo-b", "Grupo B", ["product_owner", "developer", "qa_security"], db_path=env.db)
    monkeypatch.setattr(orchestrator, "get_llm", lambda role_id=None: FakeLLM(_script([IMPL_OK])))
    hub = Hub()
    q = hub.subscribe()
    out = {}

    def run(pid):
        out[pid] = orchestrator.run_live(f"Un saludador para {pid}", hub, base_dir=str(env.tmp), project_id=pid)

    threads = [threading.Thread(target=run, args=(pid,)) for pid in ("grupo-a", "grupo-b")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)

    assert out["grupo-a"] != out["grupo-b"]
    events = []
    while not q.empty():
        events.append(q.get_nowait())
    by_run = {out["grupo-a"]: "grupo-a", out["grupo-b"]: "grupo-b"}
    assert events and all(e["project_id"] == by_run[e["run_id"]] for e in events)
    # lo que ve cada grupo por SSE (mismo filtro que app/sse.py): solo lo suyo, y completo
    for pid in ("grupo-a", "grupo-b"):
        mine = [e["type"] for e in events if e["project_id"] == pid]
        assert mine[0] == "run_start" and mine[-1] == "run_complete"
    conn = _storage_db.connect(env.db)
    rows = conn.execute("SELECT run_id, status, project_id FROM runs ORDER BY project_id").fetchall()
    assert [(r[1], r[2]) for r in rows] == [("complete", "grupo-a"), ("complete", "grupo-b")]
    # `project_id` va en el evento al Hub, no en el payload que se persiste
    payload = json.loads(conn.execute("SELECT payload FROM events WHERE type='phase_start' LIMIT 1").fetchone()[0])
    conn.close()
    assert "project_id" not in payload


def test_run_ids_do_not_collide_for_the_same_requirement():
    assert orchestrator.make_run_id("mismo caso") != orchestrator.make_run_id("mismo caso")
