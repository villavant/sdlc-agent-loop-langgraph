"""Publicación en GitHub contra un GitHub falso en memoria (sin red): repo por
workspace, rama + PR por corrida, idempotencia, workflow de CI, permisos del
harness y el enganche en el pipeline completo (solo si no quedó bloqueado)."""

import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.integrations import github_publish  # noqa: E402
from sdlc_agent.integrations.github_publish import GitHubError  # noqa: E402
from sdlc_agent.harness.gateway import Gateway, ToolDenied  # noqa: E402
from evals.test_pipeline_e2e import IMPL_OK, QA, FakeLLM, _run, _script, _types, env  # noqa: E402,F401

CFG = {
    "api_url": "https://api.github.test",
    "token": "t",
    "owner": None,
    "repo_prefix": "cix-sdlc-",
    "private": True,
    "ci": True,
}

FILES = {
    "REQUIREMENTS.md": "RF-01 — Saludar",
    "QA_SECURITY.md": "H-01 — BAJO — Nada grave",
    "hello/greeter.py": "def greet(n):\n    return n\n",
    "hello/test_greeter.py": "def test_x():\n    assert True\n",
}


class FakeGitHub:
    """Lo justo de la API REST de GitHub para los flujos del módulo."""

    def __init__(self, login="ana", fail_on=None):
        self.login = login
        self.repos, self.refs, self.trees, self.commits, self.pulls = {}, {}, {}, {}, {}
        self.calls = []
        self.fail_on = fail_on

    def _repo(self, full_name):
        owner, name = full_name.split("/")
        return {
            "full_name": full_name,
            "html_url": f"https://github.test/{full_name}",
            "owner": {"login": owner},
            "default_branch": "main",
            "private": self.repos[full_name]["private"],
        }

    def request(self, method, path, body=None, params=None):
        self.calls.append((method, path))
        if self.fail_on and self.fail_on in path:
            raise GitHubError(403, "Resource not accessible by personal access token")
        if path == "/user":
            return {"login": self.login}
        if method == "POST" and (path == "/user/repos" or re.fullmatch(r"/orgs/[^/]+/repos", path)):
            owner = self.login if path == "/user/repos" else path.split("/")[2]
            full = f"{owner}/{body['name']}"
            self.repos[full] = {"private": body["private"], "auto_init": body["auto_init"]}
            self.commits[f"init-{full}"] = {"tree": {"sha": "tree0"}, "parents": []}
            self.refs[(full, "main")] = f"init-{full}"
            return self._repo(full)
        m = re.fullmatch(r"/repos/([^/]+/[^/]+)", path)
        if method == "GET" and m:
            if m[1] not in self.repos:
                raise GitHubError(404, "Not Found")
            return self._repo(m[1])
        m = re.fullmatch(r"/repos/([^/]+/[^/]+)/git/ref/heads/(.+)", path)
        if method == "GET" and m:
            return {"object": {"sha": self.refs[(m[1], m[2])]}}
        m = re.fullmatch(r"/repos/([^/]+/[^/]+)/git/commits/(.+)", path)
        if method == "GET" and m:
            return self.commits[m[2]]
        m = re.fullmatch(r"/repos/([^/]+/[^/]+)/git/trees", path)
        if method == "POST" and m:
            sha = f"tree{len(self.trees) + 1}"
            self.trees[sha] = body
            return {"sha": sha}
        m = re.fullmatch(r"/repos/([^/]+/[^/]+)/git/commits", path)
        if method == "POST" and m:
            sha = f"c{len(self.commits) + 1}"
            self.commits[sha] = {"tree": {"sha": body["tree"]}, "parents": body["parents"], "message": body["message"]}
            return {"sha": sha}
        m = re.fullmatch(r"/repos/([^/]+/[^/]+)/git/refs", path)
        if method == "POST" and m:
            branch = body["ref"][len("refs/heads/"):]
            if (m[1], branch) in self.refs:
                raise GitHubError(422, "Reference already exists")
            self.refs[(m[1], branch)] = body["sha"]
            return {}
        m = re.fullmatch(r"/repos/([^/]+/[^/]+)/git/refs/heads/(.+)", path)
        if method == "PATCH" and m:
            assert body["force"] is True
            self.refs[(m[1], m[2])] = body["sha"]
            return {}
        m = re.fullmatch(r"/repos/([^/]+/[^/]+)/pulls", path)
        if method == "GET" and m:
            branch = params["head"].split(":", 1)[1]
            return [p for p in self.pulls.values() if p["repo"] == m[1] and p["head"] == branch]
        if method == "POST" and m:
            n = len(self.pulls) + 1
            self.pulls[n] = {**body, "repo": m[1], "number": n, "html_url": f"https://github.test/{m[1]}/pull/{n}"}
            return self.pulls[n]
        m = re.fullmatch(r"/repos/([^/]+/[^/]+)/pulls/(\d+)", path)
        if method == "PATCH" and m:
            self.pulls[int(m[2])].update(body)
            return self.pulls[int(m[2])]
        raise AssertionError(f"llamada no esperada: {method} {path}")

    def tree_paths(self, full_name, branch):
        commit = self.commits[self.refs[(full_name, branch)]]
        return [e["path"] for e in self.trees[commit["tree"]["sha"]]["tree"]]


# --- nombres y workflow ------------------------------------------------------


def test_repo_name_per_workspace_and_sanitized():
    assert github_publish.repo_name_for("calc-3b860844") == "cix-sdlc-calc-3b860844"
    assert github_publish.repo_name_for(None) == "cix-sdlc-sin-workspace"
    assert github_publish.repo_name_for("a b/c") == "cix-sdlc-a-b-c"
    assert len(github_publish.repo_name_for("x" * 300)) == 100


def test_workflow_matches_what_the_run_contains():
    assert github_publish.workflow_for({"README.md": ""}) is None
    py = github_publish.workflow_for(FILES)
    assert "python -m pytest" in py and "npm" not in py
    both = github_publish.workflow_for({**FILES, "package.json": "{}", "requirements.txt": ""})
    assert "npm test --if-present" in both and "pip install -r requirements.txt" in both


# --- publicación -------------------------------------------------------------


def test_first_publish_creates_repo_branch_and_pr():
    fake = FakeGitHub()
    result = github_publish.publish_run("r1", "Un saludador", FILES, "ws-1", fake, CFG)

    assert result["ok"] and result["repo"]["created"] and result["pr"]["created"]
    assert result["repo"]["full_name"] == "ana/cix-sdlc-ws-1" and fake.repos["ana/cix-sdlc-ws-1"]["private"]
    assert result["branch"] == "run/r1" and result["ci"] is True
    assert sorted(fake.tree_paths("ana/cix-sdlc-ws-1", "run/r1")) == sorted([*FILES, ".github/workflows/tests.yml"])
    # la rama base no se toca: el cambio entra por PR
    assert fake.refs[("ana/cix-sdlc-ws-1", "main")] == "init-ana/cix-sdlc-ws-1"
    pr = fake.pulls[1]
    assert pr["base"] == "main" and pr["head"] == "run/r1"
    assert "H-01 — BAJO" in pr["body"] and "Un saludador" in pr["body"]


def test_republish_same_run_updates_branch_and_pr():
    fake = FakeGitHub()
    github_publish.publish_run("r1", "req", FILES, "ws-1", fake, CFG)
    result = github_publish.publish_run("r1", "req", {**FILES, "extra.md": "x"}, "ws-1", fake, CFG)
    assert not result["repo"]["created"] and not result["pr"]["created"]
    assert len(fake.pulls) == 1 and "extra.md" in fake.tree_paths("ana/cix-sdlc-ws-1", "run/r1")


def test_second_run_same_workspace_reuses_repo_with_new_pr():
    fake = FakeGitHub()
    github_publish.publish_run("r1", "req", FILES, "ws-1", fake, CFG)
    result = github_publish.publish_run("r2", "req", FILES, "ws-1", fake, CFG)
    assert not result["repo"]["created"] and result["pr"]["number"] == 2
    assert len(fake.repos) == 1


def test_org_owner_creates_repo_in_org_and_ci_can_be_disabled():
    fake = FakeGitHub()
    result = github_publish.publish_run("r1", "req", FILES, None, fake, {**CFG, "owner": "credicorp-lab", "ci": False})
    assert ("POST", "/orgs/credicorp-lab/repos") in fake.calls
    assert result["repo"]["full_name"] == "credicorp-lab/cix-sdlc-sin-workspace" and result["ci"] is False
    assert ".github/workflows/tests.yml" not in fake.tree_paths("credicorp-lab/cix-sdlc-sin-workspace", "run/r1")


def test_permission_error_propagates_with_actionable_message():
    with pytest.raises(GitHubError, match="403.*Administration: Read and write"):
        github_publish.publish_run("r1", "req", FILES, "ws", FakeGitHub(fail_on="/user/repos"), CFG)


def test_client_retries_timeouts_but_not_client_errors(monkeypatch):
    monkeypatch.setattr(github_publish.time, "sleep", lambda s: None)
    client = github_publish.Client("https://api.github.test", "t")
    outcomes = [GitHubError(0, "timeout"), GitHubError(502, "bad gateway"), {"login": "ana"}]

    def once(*a, **k):
        out = outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out

    monkeypatch.setattr(client, "_request_once", once)
    assert client.request("GET", "/user") == {"login": "ana"}

    monkeypatch.setattr(client, "_request_once", lambda *a, **k: (_ for _ in ()).throw(GitHubError(403, "no")))
    with pytest.raises(GitHubError, match="403"):
        client.request("GET", "/user")


class SlowGitHub(FakeGitHub):
    """El POST de creación (repo o PR) se aplicó pero la respuesta no llegó:
    el reintento del cliente recibe 422 "ya existe"."""

    def __init__(self):
        super().__init__()
        self.lost = set()

    def request(self, method, path, body=None, params=None):
        key = (method, path)
        is_create = method == "POST" and (path == "/user/repos" or path.endswith("/pulls"))
        if is_create and key in self.lost:
            raise GitHubError(422, "already exists")
        result = super().request(method, path, body, params)
        if is_create:
            self.lost.add(key)
            raise GitHubError(0, "timeout")  # ...y el cliente reintenta
        return result


class RetryingSlowGitHub(SlowGitHub):
    def request(self, method, path, body=None, params=None):
        try:
            return super().request(method, path, body, params)
        except GitHubError as exc:
            if exc.status != 0:
                raise
            return super().request(method, path, body, params)


def test_publish_survives_create_calls_that_time_out_after_applying():
    fake = RetryingSlowGitHub()
    result = github_publish.publish_run("r1", "req", FILES, "ws-1", fake, CFG)
    assert result["ok"] and len(fake.repos) == 1 and len(fake.pulls) == 1
    assert result["pr"]["url"].endswith("/pull/1")
    assert "hello/greeter.py" in fake.tree_paths("ana/cix-sdlc-ws-1", "run/r1")


def test_enabled_needs_token_and_respects_off(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_SYNC", "on")
    assert not github_publish.enabled()
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    assert github_publish.enabled()
    monkeypatch.setenv("GITHUB_SYNC", "off")
    assert not github_publish.enabled()


# --- harness -----------------------------------------------------------------


def test_only_harness_can_publish():
    with pytest.raises(ToolDenied, match="no tiene permiso"):
        Gateway().call("devops", "publish_repo", files=FILES, run_id="r1")


def test_harness_vetoes_publishing_a_secret(monkeypatch):
    monkeypatch.setattr(github_publish, "Client", lambda *a, **k: pytest.fail("no debería conectarse"))
    leaked = {**FILES, "config.py": "API_KEY = 'sk-abcdefghijklmnopqrstuvwxyz123456'\n"}
    with pytest.raises(ToolDenied, match="vetado"):
        Gateway().call("harness", "publish_repo", files=leaked, run_id="r1")


def test_harness_rejects_path_traversal():
    with pytest.raises(ToolDenied):
        Gateway().call("harness", "publish_repo", files={"../fuera.txt": "x"}, run_id="r1")


# --- pipeline completo -------------------------------------------------------


def _use_fake(monkeypatch, fake):
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.setenv("GITHUB_SYNC", "on")
    monkeypatch.setattr(github_publish, "Client", lambda *a, **k: fake)


def test_pipeline_publishes_after_review_passes(env, monkeypatch):  # noqa: F811
    fake = FakeGitHub()
    _use_fake(monkeypatch, fake)
    run_id, rows = _run(env, FakeLLM(_script([IMPL_OK])))
    types_ = _types(rows)
    assert types_.count("github_publish") == 1
    assert types_.index("github_publish") < types_.index("run_complete")

    payload = json.loads(rows[types_.index("github_publish")][2])
    assert payload["ok"] and payload["branch"] == f"run/{run_id}"
    paths = fake.tree_paths(payload["repo"]["full_name"], payload["branch"])
    assert "hello/greeter.py" in paths and "QA_SECURITY.md" in paths
    # pasó por el gateway: queda el tool_call del harness
    tool_calls = [json.loads(r[2]) for r in rows if r[0] == "tool_call"]
    assert any(t["tool"] == "publish_repo" and t["ok"] for t in tool_calls)


def test_pipeline_blocked_by_review_does_not_publish(env, monkeypatch):  # noqa: F811
    _use_fake(monkeypatch, FakeGitHub())
    monkeypatch.setattr(github_publish, "Client", lambda *a, **k: pytest.fail("no debería conectarse"))
    script = _script([IMPL_OK])
    script["Review"] = [QA.replace("REVIEW_GATE: PASA", "REVIEW_GATE: BLOQUEA")]
    _, rows = _run(env, FakeLLM(script))
    payload = json.loads(rows[_types(rows).index("github_publish")][2])
    assert payload["ok"] is False and payload["skipped"] is True


def test_pipeline_github_failure_does_not_break_the_run(env, monkeypatch):  # noqa: F811
    _use_fake(monkeypatch, FakeGitHub(fail_on="/user/repos"))
    _, rows = _run(env, FakeLLM(_script([IMPL_OK])))
    types_ = _types(rows)
    payload = json.loads(rows[types_.index("github_publish")][2])
    assert payload["ok"] is False and "403" in payload["error"] and "run_complete" in types_


def test_pipeline_without_github_emits_nothing(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(github_publish, "Client", lambda *a, **k: pytest.fail("no debería conectarse"))
    _, rows = _run(env, FakeLLM(_script([IMPL_OK])))
    assert "github_publish" not in _types(rows)
