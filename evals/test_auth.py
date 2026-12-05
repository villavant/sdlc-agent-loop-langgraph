"""Easy Auth de App Service (`SDLC_AUTH_MODE=easyauth`): identidad de Entra ID
obligatoria en las rutas de datos, configuración global solo para admin y
sandbox apagado."""

import base64
import json
import os

from fastapi.testclient import TestClient

from sdlc_agent.api import auth
from sdlc_agent.api.routers import projects as projects_router
from sdlc_agent.config import shared_mode
from sdlc_agent.storage import db as app_db


def _client(tmp_path, monkeypatch):
    db = str(tmp_path / "app.db")
    app_db.init_db(db)
    monkeypatch.setattr(projects_router, "DB_PATH", db)
    monkeypatch.setenv("SDLC_AUTH_MODE", "easyauth")
    monkeypatch.delenv("SHARED_MODE", raising=False)
    monkeypatch.delenv("SHARED_ALLOW_SANDBOX", raising=False)
    monkeypatch.delenv("SDLC_ADMIN_ROLE", raising=False)
    from sdlc_agent.api.main import app

    return TestClient(app)


def _headers(name="ana@contoso.com", roles=()):
    principal = {
        "auth_typ": "aad",
        "name_typ": "name",
        "role_typ": "roles",
        "claims": [{"typ": "name", "val": name}] + [{"typ": "roles", "val": r} for r in roles],
    }
    return {
        "X-MS-CLIENT-PRINCIPAL-ID": "00000000-0000-0000-0000-000000000001",
        "X-MS-CLIENT-PRINCIPAL-NAME": name,
        "X-MS-CLIENT-PRINCIPAL": base64.b64encode(json.dumps(principal).encode()).decode(),
    }


def test_without_identity_no_data(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    for method, path in (("get", "/api/projects"), ("get", "/api/runs"), ("post", "/api/runs"), ("get", "/config"), ("post", "/start")):
        assert getattr(c, method)(path).status_code == 401
    # la sonda de salud de App Service no pasa por Easy Auth
    assert c.get("/api/health").status_code == 200


def test_authenticated_user_gets_in_and_sees_who_they_are(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    assert c.get("/api/projects", headers=_headers()).status_code == 200
    access = c.get("/api/access", headers=_headers()).json()
    assert access["authenticated"] is True and access["shared"] is False
    assert access["user"] == {"name": "ana@contoso.com", "is_admin": False}


def test_global_config_only_for_admin(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    user, admin = _headers(), _headers("admin@contoso.com", roles=("SDLC.Admin",))
    assert c.put("/api/integrations", json={"values": {"JIRA_SYNC": True}}, headers=user).status_code == 403
    assert c.put("/api/llm-config/developer", json={"provider": "groq", "model": "m"}, headers=user).status_code == 403
    assert c.put("/api/llm-config/developer", json={"provider": "groq", "model": "m"}, headers=admin).status_code != 403
    assert c.get("/api/access", headers=admin).json()["user"]["is_admin"] is True


def test_admin_role_is_configurable(monkeypatch):
    monkeypatch.setenv("SDLC_ADMIN_ROLE", "Grupo.Admins")
    assert auth.user_from_headers(_headers(roles=("Grupo.Admins",))).is_admin
    assert not auth.user_from_headers(_headers(roles=("SDLC.Admin",))).is_admin


def test_bad_principal_header_means_no_roles():
    headers = dict(_headers(), **{"X-MS-CLIENT-PRINCIPAL": "no-es-base64!!"})
    user = auth.user_from_headers(headers)
    assert user is not None and user.roles == set() and not user.is_admin


def test_sandbox_off_and_not_combined_with_shared_mode(monkeypatch):
    monkeypatch.setenv("SDLC_AUTH_MODE", "easyauth")
    monkeypatch.delenv("SHARED_MODE", raising=False)
    monkeypatch.delenv("SHARED_ALLOW_SANDBOX", raising=False)
    assert not shared_mode.sandbox_allowed()
    monkeypatch.setenv("SHARED_ALLOW_SANDBOX", "1")
    assert shared_mode.sandbox_allowed()
    monkeypatch.setenv("SHARED_MODE", "1")
    monkeypatch.setenv("ACCESS_CODE", "codigo-largo")
    assert "alternativas" in shared_mode.startup_error()


def test_sqlite_journal_mode_is_configurable(tmp_path, monkeypatch):
    import sqlite3

    import pytest

    if os.environ.get("DATABASE_URL"):
        pytest.skip("propio de SQLite")

    monkeypatch.setenv("SDLC_SQLITE_JOURNAL_MODE", "delete")
    db = str(tmp_path / "azure.db")
    app_db.init_db(db)
    assert sqlite3.connect(db).execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    monkeypatch.setenv("SDLC_SQLITE_JOURNAL_MODE", "memoria")
    with pytest.raises(ValueError):
        app_db.journal_mode()
