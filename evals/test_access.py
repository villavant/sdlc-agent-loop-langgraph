"""Modo compartido (`SHARED_MODE=1`): código de acceso, configuración global
de solo lectura y sandbox apagado."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fastapi.testclient import TestClient  # noqa: E402

from sdlc_agent.core import graph  # noqa: E402
from sdlc_agent.config import shared_mode  # noqa: E402
from sdlc_agent.storage import db as app_db  # noqa: E402
from sdlc_agent.api.routers import projects as projects_router  # noqa: E402
from sdlc_agent.core.roles import ROLES_BY_ID  # noqa: E402

CODE = "taller-cix-2026"


def _client(tmp_path, monkeypatch, shared=True):
    db = str(tmp_path / "app.db")
    app_db.init_db(db)
    monkeypatch.setattr(projects_router, "DB_PATH", db)
    if shared:
        monkeypatch.setenv("SHARED_MODE", "1")
        monkeypatch.setenv("ACCESS_CODE", CODE)
    else:
        monkeypatch.delenv("SHARED_MODE", raising=False)
    from sdlc_agent.api.main import app

    return TestClient(app)


def test_without_shared_mode_nothing_changes(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch, shared=False)
    assert c.get("/api/access").json() == {"shared": False, "authenticated": True}
    assert c.get("/api/projects").status_code == 200
    assert shared_mode.sandbox_allowed() and shared_mode.startup_error() is None


def test_shared_mode_asks_for_the_code_before_any_data(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    assert c.get("/api/access").json() == {"shared": True, "authenticated": False}
    for method, path in (("get", "/api/projects"), ("get", "/api/runs"), ("post", "/api/runs"), ("get", "/config"), ("post", "/start")):
        response = getattr(c, method)(path)
        assert response.status_code == 401 and response.json()["login_required"] is True
    assert c.post("/api/login", json={"code": "otro"}).status_code == 401
    assert c.post("/api/login", json={"code": CODE}).status_code == 200
    assert c.get("/api/access").json()["authenticated"] is True
    assert c.get("/api/projects").status_code == 200
    # una cookie de otro código no sirve
    monkeypatch.setenv("ACCESS_CODE", "codigo-nuevo")
    assert c.get("/api/projects").status_code == 401


def test_shared_mode_makes_global_config_read_only(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    c.post("/api/login", json={"code": CODE})
    assert c.put("/api/integrations", json={"values": {"JIRA_SYNC": True}}).status_code == 403
    assert c.put("/api/llm-config/developer", json={"provider": "groq", "model": "m"}).status_code == 403
    assert c.get("/api/integrations").status_code == 200
    # lo propio del workspace sí se puede cambiar
    pid = c.post("/api/projects", json={"name": "Grupo A"}).json()["id"]
    assert c.put(f"/api/projects/{pid}", json={"config": {"constitution": "Regla 1"}}).status_code == 200


def test_shared_mode_needs_a_real_code_and_turns_the_sandbox_off(monkeypatch):
    monkeypatch.setenv("SHARED_MODE", "1")
    monkeypatch.setenv("ACCESS_CODE", "123")
    assert "ACCESS_CODE" in shared_mode.startup_error()
    monkeypatch.setenv("ACCESS_CODE", CODE)
    assert shared_mode.startup_error() is None

    class Gateway:
        calls = 0

        def call(self, *args, **kwargs):
            Gateway.calls += 1
            return {"ran": True, "passed": True}

    role = ROLES_BY_ID["developer"]
    assert graph._verify_tests(role, {"artifacts": {}}, [], Gateway()) is None and Gateway.calls == 0
    monkeypatch.setenv("SHARED_ALLOW_SANDBOX", "1")
    assert graph._verify_tests(role, {"artifacts": {}}, [], Gateway())["passed"] is True
