"""Separación de datos por usuario con Easy Auth (etapa 1 del plan de Azure):
cada usuario ve y cambia solo sus workspaces y lo que cuelga de ellos; el
admin ve todo en solo lectura; en local no se filtra nada."""

import base64
import json
import os

import pytest
from fastapi.testclient import TestClient

from sdlc_agent.api.routers import knowledge as knowledge_router
from sdlc_agent.api.routers import projects as projects_router
from sdlc_agent.api.routers import runs as runs_router
from sdlc_agent.knowledge import model as kg_model
from sdlc_agent.storage import db as app_db


def _headers(user_id, name, roles=()):
    principal = {"claims": [{"typ": "roles", "val": r} for r in roles]}
    return {
        "X-MS-CLIENT-PRINCIPAL-ID": user_id,
        "X-MS-CLIENT-PRINCIPAL-NAME": name,
        "X-MS-CLIENT-PRINCIPAL": base64.b64encode(json.dumps(principal).encode()).decode(),
    }


ANA = _headers("id-ana", "ana@contoso.com")
BETO = _headers("id-beto", "beto@contoso.com")
ADMIN = _headers("id-admin", "admin@contoso.com", roles=("SDLC.Admin",))


@pytest.fixture
def setup(tmp_path, monkeypatch):
    db = str(tmp_path / "app.db")
    app_db.init_db(db)
    for module in (projects_router, runs_router, knowledge_router):
        monkeypatch.setattr(module, "DB_PATH", db)
    artifacts = tmp_path / "artifacts"
    monkeypatch.setattr(runs_router, "ARTIFACTS_DIR", str(artifacts))
    monkeypatch.setattr(kg_model, "VAULT_DIR", str(tmp_path / "vault"))
    monkeypatch.setenv("SDLC_AUTH_MODE", "easyauth")
    monkeypatch.delenv("SHARED_MODE", raising=False)
    monkeypatch.delenv("SDLC_ADMIN_ROLE", raising=False)
    from sdlc_agent.api.main import app

    client = TestClient(app)

    def add_run(run_id, project_id):
        conn = app_db.connect(db)
        conn.execute(
            "INSERT INTO runs (run_id, created_at, mode, status, project_id) VALUES (?, '2026-12-05', 'live', 'complete', ?)",
            (run_id, project_id),
        )
        conn.execute(
            "INSERT INTO events (run_id, seq, type, ts, phase, payload) VALUES (?, 1, 'run_start', '2026-12-05', NULL, '{}')",
            (run_id,),
        )
        conn.commit()
        conn.close()
        (artifacts / run_id).mkdir(parents=True)
        (artifacts / run_id / "REQUIREMENTS.md").write_text("# RF-01")

    return client, db, add_run


def _create(client, headers, name):
    response = client.post("/api/projects", json={"name": name}, headers=headers)
    assert response.status_code == 200
    return response.json()


def test_workspaces_are_private_to_their_owner(setup):
    c, _, _ = setup
    ws_ana = _create(c, ANA, "Equipo Ana")
    assert ws_ana["owner_name"] == "ana@contoso.com" and ws_ana["can_edit"] is True
    _create(c, BETO, "Equipo Beto")

    names = lambda h: [p["name"] for p in c.get("/api/projects", headers=h).json()["projects"]]  # noqa: E731
    assert names(ANA) == ["Equipo Ana"]
    assert names(BETO) == ["Equipo Beto"]
    assert sorted(names(ADMIN)) == ["Equipo Ana", "Equipo Beto"]

    pid = ws_ana["id"]
    # lo ajeno no existe para Beto: ni leer, ni cambiar, ni probar el LLM
    assert c.get(f"/api/projects/{pid}", headers=BETO).status_code == 404
    assert c.put(f"/api/projects/{pid}", json={"active_roles": []}, headers=BETO).status_code == 404
    assert c.post(f"/api/projects/{pid}/llm/test", headers=BETO).status_code == 404
    assert c.post(f"/api/projects/{pid}/duplicate", json={}, headers=BETO).status_code == 404


def test_admin_reads_everything_but_changes_only_their_own(setup):
    c, _, _ = setup
    pid = _create(c, ANA, "Equipo Ana")["id"]
    seen = c.get(f"/api/projects/{pid}", headers=ADMIN).json()
    assert seen["name"] == "Equipo Ana" and seen["can_edit"] is False
    denied = c.put(f"/api/projects/{pid}", json={"active_roles": []}, headers=ADMIN)
    assert denied.status_code == 403 and "ana@contoso.com" in denied.json()["error"]
    # duplicar sí: la copia es del admin
    copy = c.post(f"/api/projects/{pid}/duplicate", json={}, headers=ADMIN).json()
    assert copy["owner_name"] == "admin@contoso.com" and copy["can_edit"] is True


def test_runs_events_and_artifacts_follow_the_workspace(setup):
    c, _, add_run = setup
    pid_ana = _create(c, ANA, "Equipo Ana")["id"]
    pid_beto = _create(c, BETO, "Equipo Beto")["id"]
    add_run("run-ana", pid_ana)
    add_run("run-beto", pid_beto)

    ids = lambda h, q="": [r["run_id"] for r in c.get(f"/api/runs{q}", headers=h).json()["runs"]]  # noqa: E731
    assert ids(ANA) == ["run-ana"]
    assert sorted(ids(ADMIN)) == ["run-ana", "run-beto"]
    assert c.get(f"/api/runs?project_id={pid_ana}", headers=BETO).status_code == 404

    for path in (
        "/api/runs/run-ana",
        "/api/runs/run-ana/events",
        "/api/runs/run-ana/artifacts",
        "/api/runs/run-ana/artifacts/REQUIREMENTS.md",
        "/api/runs/run-ana/preview",
        "/api/runs/run-ana/preview/page",
        "/api/runs/run-ana/resume",
    ):
        assert c.get(path, headers=ANA).status_code == 200, path
        assert c.get(path, headers=BETO).status_code == 404, path
        assert c.get(path, headers=ADMIN).status_code == 200, path

    # acciones sobre la corrida: solo la dueña (el admin, solo lectura)
    for path, body in (
        ("/api/runs/run-ana/continue", {}),
        ("/api/runs/run-ana/approval", {"approved": True}),
        ("/api/runs/run-ana/intervention", {"action": "abort"}),
    ):
        assert c.post(path, json=body, headers=BETO).status_code == 404, path
        assert c.post(path, json=body, headers=ADMIN).status_code == 403, path


def test_live_view_and_new_runs_need_an_own_workspace(setup):
    c, _, add_run = setup
    pid = _create(c, ANA, "Equipo Ana")["id"]
    add_run("run-ana", pid)
    # eventos en vivo y corrida activa: del workspace propio
    assert c.get(f"/api/runs/active?project_id={pid}", headers=ANA).status_code == 200
    assert c.get(f"/api/runs/active?project_id={pid}", headers=BETO).status_code == 404
    assert c.get(f"/api/events?project_id={pid}", headers=BETO).status_code == 404
    assert c.get("/api/events", headers=BETO).status_code == 400  # sin workspace
    # correr en un workspace ajeno, o sin workspace: no
    body = {"mode": "live", "requirement": "Una API de tareas", "project_id": pid}
    assert c.post("/api/runs", json=body, headers=BETO).status_code == 404
    assert c.post("/api/runs", json={**body, "project_id": None}, headers=BETO).status_code == 400
    assert c.post("/api/runs", json=body, headers=ADMIN).status_code == 403
    # reproducir una corrida ajena tampoco
    replay = {"mode": "replay", "source_run_id": "run-ana", "project_id": None}
    pid_beto = _create(c, BETO, "Equipo Beto")["id"]
    assert c.post("/api/runs", json={**replay, "project_id": pid_beto}, headers=BETO).status_code == 404


def test_runs_without_workspace_or_unknown_are_admin_only(setup):
    c, db, add_run = setup
    add_run("run-suelta", None)
    os.makedirs(os.path.join(runs_router.ARTIFACTS_DIR, "carpeta-sin-corrida"))
    assert c.get("/api/runs/run-suelta", headers=ANA).status_code == 404
    assert c.get("/api/runs/run-suelta", headers=ADMIN).status_code == 200
    assert c.get("/api/runs/carpeta-sin-corrida/artifacts", headers=ANA).status_code == 404
    assert "run-suelta" not in [r["run_id"] for r in c.get("/api/runs", headers=ANA).json()["runs"]]


def test_knowledge_graph_only_from_own_workspaces(setup, monkeypatch):
    c, _, _ = setup
    pid_ana = _create(c, ANA, "Equipo Ana")["id"]
    pid_beto = _create(c, BETO, "Equipo Beto")["id"]
    pytest.importorskip("networkx")
    from sdlc_agent.knowledge import graph_store

    seen = []
    original = graph_store.build_projects

    def spy(project_ids):
        seen.append(set(project_ids))
        return original(project_ids)

    monkeypatch.setattr(graph_store, "build_projects", spy)
    assert c.get("/api/knowledge/graph", headers=ANA).status_code == 200
    assert seen == [{pid_ana}]
    assert c.get(f"/api/knowledge/graph?project_id={pid_beto}", headers=ANA).status_code == 404
    assert c.get(f"/api/knowledge/graph?project_id={pid_beto}", headers=ADMIN).status_code == 200


def test_legacy_dashboard_is_off_with_entra_id(setup):
    c, _, _ = setup
    for method, path in (("get", "/legacy"), ("get", "/recordings"), ("post", "/start"), ("get", "/events")):
        assert getattr(c, method)(path, headers=ANA).status_code == 404, path


def test_local_mode_keeps_seeing_everything(setup, monkeypatch):
    c, _, add_run = setup
    pid = _create(c, ANA, "Equipo Ana")["id"]
    add_run("run-ana", pid)
    monkeypatch.delenv("SDLC_AUTH_MODE")
    assert [p["id"] for p in c.get("/api/projects").json()["projects"]] == [pid]
    assert c.get("/api/runs/run-ana").status_code == 200
    assert c.put(f"/api/projects/{pid}", json={"active_roles": []}).status_code == 200
    assert c.get("/api/projects").json()["projects"][0]["can_edit"] is True
