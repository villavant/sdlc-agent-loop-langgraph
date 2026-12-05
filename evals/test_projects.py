"""Workspaces/proyectos: CRUD de `/api/projects`, validación de `project_id`
en `/api/runs`, aislamiento del vault por proyecto y el grafo con el piso
mínimo de roles (sin Plan/Tasks)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fastapi.testclient import TestClient  # noqa: E402

from sdlc_agent.storage.db import init_db  # noqa: E402
from sdlc_agent.api.routers import projects as projects_router  # noqa: E402
from sdlc_agent.api.routers import runs as runs_router  # noqa: E402
from sdlc_agent.core.graph import build_graph  # noqa: E402
from sdlc_agent.knowledge import graph_store, ingest  # noqa: E402


def _client(tmp_path, monkeypatch):
    db = str(tmp_path / "app.db")
    init_db(db)
    monkeypatch.setattr(projects_router, "DB_PATH", db)
    monkeypatch.setattr(runs_router, "DB_PATH", db)
    from sdlc_agent.api.main import app

    return TestClient(app), db


def test_project_crud_forces_mandatory_roles(tmp_path, monkeypatch):
    c, _ = _client(tmp_path, monkeypatch)

    created = c.post("/api/projects", json={"name": "Demo Workshop"}).json()
    assert set(created["active_roles"]) == {"product_owner", "developer", "qa_security"}

    listed = c.get("/api/projects").json()["projects"]
    assert [p["id"] for p in listed] == [created["id"]]

    updated = c.put(f"/api/projects/{created['id']}", json={"active_roles": ["architect"]}).json()
    assert set(updated["active_roles"]) == {"product_owner", "architect", "developer", "qa_security"}

    assert c.put("/api/projects/no-existe", json={"active_roles": []}).status_code == 404


def test_run_rejects_unknown_project(tmp_path, monkeypatch):
    c, _ = _client(tmp_path, monkeypatch)
    resp = c.post("/api/runs", json={"mode": "live", "requirement": "algo", "project_id": "no-existe"})
    assert resp.status_code == 400


def test_vault_is_isolated_per_project(tmp_path):
    # Aislamiento vía subdirectorio por proyecto, sin depender del
    # `KG_VAULT_DIR`/BASE_DIR reales del proceso — dos paths cualquiera bajo
    # tmp_path alcanzan para probar que `ingest_run`/`graph_store.build` no
    # se filtran entre sí.
    fixture = os.path.join(os.path.dirname(__file__), "fixtures", "20260920-100000-regresion-con-ids")
    vault_a = str(tmp_path / "vault" / "projects" / "proyecto-a")
    vault_b = str(tmp_path / "vault" / "projects" / "proyecto-b")

    ingest.ingest_run("20260920-100000-regresion-con-ids", fixture, vault=vault_a)

    ga = graph_store.build(vault_a)
    gb = graph_store.build(vault_b)
    assert ga.number_of_nodes() > 0
    assert gb.number_of_nodes() == 0


def test_build_graph_with_minimum_roles_skips_plan_and_tasks():
    dummy = {"value": None}
    g = build_graph(dummy, dummy, dummy, active_roles=["product_owner", "developer", "qa_security"])
    node_ids = set(g.get_graph().nodes)
    assert "plan" not in node_ids
    assert "tasks" not in node_ids
    assert {"specify", "implement", "review"} <= node_ids


def test_build_graph_default_keeps_all_six_roles():
    dummy = {"value": None}
    g = build_graph(dummy, dummy, dummy)
    node_ids = set(g.get_graph().nodes)
    assert {"specify", "plan", "tasks", "implement", "review", "deploy"} <= node_ids


def test_stack_is_fixed_on_first_workspace_run(tmp_path, monkeypatch):
    # La primera corrida del workspace guarda su stack; las siguientes lo usan
    # aunque el formulario mande otro (antes se pedía en cada corrida).
    c, db = _client(tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr(runs_router.state, "start_live", lambda req, **kw: calls.append(kw) or None)
    pid = c.post("/api/projects", json={"name": "Grupo X"}).json()["id"]

    c.post("/api/runs", json={"mode": "live", "requirement": "r1", "constitution_id": "agente-langgraph", "project_id": pid})
    assert c.get(f"/api/projects/{pid}").json()["config"]["stack"] == "agente-langgraph"
    c.post("/api/runs", json={"mode": "live", "requirement": "r2", "constitution_id": "default", "project_id": pid})
    assert [k["constitution_id"] for k in calls] == ["agente-langgraph", "agente-langgraph"]

    # cambiarlo explícitamente desde el formulario
    c.put(f"/api/projects/{pid}", json={"config": {"stack": "api-python"}})
    c.post("/api/runs", json={"mode": "live", "requirement": "r3", "project_id": pid})
    assert calls[-1]["constitution_id"] == "api-python"
    assert c.put(f"/api/projects/{pid}", json={"config": {"stack": "../etc"}}).status_code == 400


def test_workspace_exposes_its_github_repo(tmp_path, monkeypatch):
    import json as _json

    from sdlc_agent.storage.db import connect

    c, db = _client(tmp_path, monkeypatch)
    pid = c.post("/api/projects", json={"name": "Grupo X"}).json()["id"]
    assert c.get(f"/api/projects/{pid}").json()["repo"] is None
    conn = connect(db)
    for i in (1, 2):
        conn.execute("INSERT INTO runs (run_id, created_at, mode, status, project_id) VALUES (?, '2026', 'live', 'complete', ?)", (f"r{i}", pid))
        payload = {"ok": True, "repo": {"url": "https://github.com/o/cix-sdlc-x", "full_name": "o/cix-sdlc-x", "private": True}, "pr": {"url": f"https://github.com/o/cix-sdlc-x/pull/{i}"}}
        conn.execute("INSERT INTO events (run_id, seq, type, payload, ts) VALUES (?, 1, 'github_publish', ?, '2026')", (f"r{i}", _json.dumps(payload)))
    conn.commit()
    conn.close()
    repo = c.get(f"/api/projects/{pid}").json()["repo"]
    assert (repo["url"], repo["prs"], repo["last_pr_url"]) == ("https://github.com/o/cix-sdlc-x", 2, "https://github.com/o/cix-sdlc-x/pull/2")


def test_stack_locks_after_first_run_and_duplicate_starts_clean(tmp_path, monkeypatch):
    from sdlc_agent.storage.db import connect

    c, db = _client(tmp_path, monkeypatch)
    pid = c.post("/api/projects", json={"name": "Grupo X", "active_roles": ["architect"]}).json()["id"]
    c.put(f"/api/projects/{pid}", json={"config": {"stack": "agente-langgraph", "constitution": "Reglas del equipo"}})
    # sin corridas todavía se puede cambiar
    assert c.put(f"/api/projects/{pid}", json={"config": {"stack": "agente-maf"}}).status_code == 200
    conn = connect(db)
    conn.execute("INSERT INTO runs (run_id, created_at, mode, status, project_id) VALUES ('r1', '2026', 'live', 'complete', ?)", (pid,))
    conn.commit()
    conn.close()
    assert c.put(f"/api/projects/{pid}", json={"config": {"stack": "api-python"}}).status_code == 409
    assert c.get(f"/api/projects/{pid}").json()["run_count"] == 1

    dup = c.post(f"/api/projects/{pid}/duplicate", json={"name": "Grupo X · API"}).json()
    assert dup["name"] == "Grupo X · API" and dup["run_count"] == 0 and dup["repo"] is None
    assert "stack" not in dup["config"] and dup["config"]["constitution"] == "Reglas del equipo"
    assert "architect" in dup["active_roles"]
