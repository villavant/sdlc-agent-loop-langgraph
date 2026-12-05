"""Configuración de integraciones desde la ruedita: prioridad dashboard >
.env > default, los tokens nunca pasan por la API, y las pruebas de conexión
de GitHub/Jira/Confluence (contra fakes, sin red)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fastapi.testclient import TestClient  # noqa: E402

from sdlc_agent.integrations import atlassian_sync  # noqa: E402
from sdlc_agent.integrations import github_publish  # noqa: E402
from sdlc_agent.config import integration_settings as settings  # noqa: E402
from sdlc_agent.storage import db  # noqa: E402
from sdlc_agent.api.routers import integrations as integrations_router  # noqa: E402
from sdlc_agent.integrations.atlassian_sync import AtlassianError  # noqa: E402
from sdlc_agent.integrations.github_publish import GitHubError  # noqa: E402


@pytest.fixture
def db_on(tmp_path, monkeypatch):
    """Base temporal con los overrides del dashboard habilitados."""
    path = str(tmp_path / "app.db")
    db.init_db(path)
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(integrations_router, "DB_PATH", path)
    monkeypatch.setenv("INTEGRATION_OVERRIDES", "on")
    return path


def _client():
    from sdlc_agent.api.main import app

    return TestClient(app)


# --- resolución --------------------------------------------------------------


def test_dashboard_beats_env_beats_default(db_on, monkeypatch):
    monkeypatch.delenv("GITHUB_REPO_PREFIX", raising=False)
    assert settings.resolve("GITHUB_REPO_PREFIX") == ("cix-sdlc-", "default")
    monkeypatch.setenv("GITHUB_REPO_PREFIX", "env-")
    assert settings.resolve("GITHUB_REPO_PREFIX") == ("env-", "env")
    db.set_integration_overrides({"GITHUB_REPO_PREFIX": "ui-"}, db_path=db_on)
    assert settings.resolve("GITHUB_REPO_PREFIX") == ("ui-", "dashboard")
    assert github_publish.config_from_env()["repo_prefix"] == "ui-"
    db.set_integration_overrides({"GITHUB_REPO_PREFIX": None}, db_path=db_on)
    assert settings.resolve("GITHUB_REPO_PREFIX") == ("env-", "env")


def test_secrets_are_only_read_from_env(db_on, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "del-env")
    db.set_integration_overrides({"GITHUB_TOKEN": "de-la-base"}, db_path=db_on)  # aunque alguien lo meta a mano
    assert settings.value("GITHUB_TOKEN") == "del-env"


def test_overrides_off_ignores_the_table(db_on, monkeypatch):
    db.set_integration_overrides({"GITHUB_SYNC": "true"}, db_path=db_on)
    monkeypatch.setenv("GITHUB_SYNC", "off")
    monkeypatch.setenv("INTEGRATION_OVERRIDES", "off")
    assert not settings.is_on("GITHUB_SYNC")


def test_dashboard_can_turn_integrations_on_and_off(db_on, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setenv("GITHUB_SYNC", "off")
    assert not github_publish.enabled()
    db.set_integration_overrides({"GITHUB_SYNC": "true"}, db_path=db_on)
    assert github_publish.enabled()

    for k in atlassian_sync.REQUIRED_VARS:
        monkeypatch.setenv(k, "x")
    monkeypatch.setenv("ATLASSIAN_SYNC", "on")
    db.set_integration_overrides({"JIRA_SYNC": "false"}, db_path=db_on)
    cfg = atlassian_sync.config_from_env()
    assert cfg["jira"] is False and cfg["confluence"] is True


# --- API ----------------------------------------------------------------------


def test_get_reports_sections_status_and_secret_presence(db_on, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "super-secreto")
    monkeypatch.delenv("ATLASSIAN_API_TOKEN", raising=False)
    data = _client().get("/api/integrations").json()
    by_id = {s["id"]: s for s in data["sections"]}
    assert set(by_id) == {"llm", "human", "github", "atlassian", "jira", "confluence", "cerebro"}
    assert by_id["github"]["secrets"] == [
        {"key": "GITHUB_TOKEN", "label": "Token", "configured": True, "help": settings.FIELDS_BY_KEY["GITHUB_TOKEN"].help}
    ]
    assert "super-secreto" not in str(data)  # el valor nunca sale
    assert not by_id["atlassian"]["secrets"][0]["configured"]
    assert "falta ATLASSIAN_API_TOKEN en .env" in by_id["jira"]["reasons"]


def test_put_saves_normalizes_and_resets(db_on, monkeypatch):
    c = _client()
    res = c.put("/api/integrations", json={"values": {"GITHUB_REPO_PRIVATE": False, "JIRA_PROJECT_KEY": " SCRUM "}})
    assert res.status_code == 200
    fields = {f["key"]: f for s in res.json()["sections"] for f in s["fields"]}
    assert fields["GITHUB_REPO_PRIVATE"]["value"] == "false" and fields["GITHUB_REPO_PRIVATE"]["source"] == "dashboard"
    assert fields["JIRA_PROJECT_KEY"]["value"] == "SCRUM"

    res = c.put("/api/integrations", json={"values": {"GITHUB_REPO_PRIVATE": None}})
    fields = {f["key"]: f for s in res.json()["sections"] for f in s["fields"]}
    assert fields["GITHUB_REPO_PRIVATE"]["source"] != "dashboard"


def test_put_rejects_tokens_and_unknown_keys(db_on):
    c = _client()
    res = c.put("/api/integrations", json={"values": {"GITHUB_TOKEN": "ghp_x"}})
    assert res.status_code == 400 and ".env" in res.json()["error"]
    assert "GITHUB_TOKEN" not in db.get_integration_overrides(db_path=db_on)
    assert c.put("/api/integrations", json={"values": {"PATH": "/tmp"}}).status_code == 400


def test_unknown_connection_test_is_404(db_on):
    assert _client().post("/api/integrations/slack/test").status_code == 404


# --- probar conexión: GitHub -----------------------------------------------------


class ProbeGitHub:
    def __init__(self, create_status=422, users=None):
        self.create_status = create_status
        self.users = users or {}
        self.calls = []

    def request(self, method, path, body=None, params=None):
        self.calls.append((method, path))
        if path == "/user":
            return {"login": "villavant"}
        if path.startswith("/users/"):
            name = path.split("/")[2]
            if name not in self.users:
                raise GitHubError(404, "Not Found")
            return {"login": name, "type": self.users[name]}
        if method == "POST" and path.endswith("/repos"):
            assert body == {"name": ""}  # la sonda nunca crea nada
            raise GitHubError(self.create_status, "x")
        raise AssertionError(f"llamada no esperada: {method} {path}")


GH_CFG = {"api_url": "https://api.github.test", "token": "t", "owner": None}


def test_github_check_ok_when_token_can_create():
    r = github_publish.check_connection(ProbeGitHub(422), GH_CFG)
    assert r["ok"] and [c["label"] for c in r["checks"]] == ["Token", "Dueño", "Crear repos"]


def test_github_check_explains_missing_administration_permission():
    r = github_publish.check_connection(ProbeGitHub(403), GH_CFG)
    assert not r["ok"] and "Administration" in r["checks"][-1]["detail"]


def test_github_check_owner_must_be_you_or_an_org():
    other_user = github_publish.check_connection(ProbeGitHub(users={"ana": "User"}), {**GH_CFG, "owner": "ana"})
    assert not other_user["ok"] and "otro usuario" in other_user["checks"][-1]["detail"]
    org = ProbeGitHub(users={"credicorp-lab": "Organization"})
    assert github_publish.check_connection(org, {**GH_CFG, "owner": "credicorp-lab"})["ok"]
    assert ("POST", "/orgs/credicorp-lab/repos") in org.calls


def test_github_check_without_token():
    r = github_publish.check_connection(ProbeGitHub(), {**GH_CFG, "token": ""})
    assert not r["ok"] and ".env" in r["checks"][0]["detail"]


# --- probar conexión: Jira / Confluence -------------------------------------------


class ProbeAtlassian:
    def __init__(self, create=True, types=("Story", "Task"), missing=()):
        self.create, self.types, self.missing = create, types, missing

    def request(self, method, path, body=None, params=None):
        assert method == "GET"  # las pruebas de conexión solo leen
        if any(m in path for m in self.missing):
            raise AtlassianError(404, "no")
        if path == "/rest/api/3/myself":
            return {"displayName": "Ana"}
        if path.startswith("/rest/api/3/project/"):
            return {"name": "Scrum"}
        if path == "/rest/api/3/mypermissions":
            return {"permissions": {"CREATE_ISSUES": {"havePermission": self.create}}}
        if path.startswith("/rest/api/3/issue/createmeta/"):
            return {"issueTypes": [{"name": t} for t in self.types]}
        if path == "/wiki/api/v2/spaces":
            return {"results": [{"id": "1", "name": "CIX space"}]}
        if path.startswith("/wiki/api/v2/pages/"):
            return {"title": "Padre"}
        raise AssertionError(f"llamada no esperada: {path}")


AT_CFG = {
    "url": "https://x.atlassian.net", "email": "a@b.c", "token": "t", "project_key": "SCRUM",
    "issue_type": "Story", "space_key": "CIX", "parent_page_id": None,
}


def test_jira_check_ok_and_bad_issue_type():
    assert atlassian_sync.check_jira(ProbeAtlassian(), AT_CFG)["ok"]
    r = atlassian_sync.check_jira(ProbeAtlassian(types=("Historia", "Tarea")), AT_CFG)
    assert not r["ok"] and "Historia" in r["checks"][-1]["detail"]


def test_jira_check_reports_permission_and_missing_project():
    r = atlassian_sync.check_jira(ProbeAtlassian(create=False), AT_CFG)
    assert not r["ok"] and any("no puede crear" in c["detail"] for c in r["checks"])
    r = atlassian_sync.check_jira(ProbeAtlassian(missing=("/project/",)), AT_CFG)
    assert not r["ok"] and "no existe" in r["checks"][-1]["detail"]


def test_confluence_check_and_missing_config():
    assert atlassian_sync.check_confluence(ProbeAtlassian(), {**AT_CFG, "parent_page_id": "9"})["ok"]
    r = atlassian_sync.check_confluence(ProbeAtlassian(), {**AT_CFG, "token": ""})
    assert not r["ok"] and "ATLASSIAN_API_TOKEN" in r["checks"][0]["detail"]
