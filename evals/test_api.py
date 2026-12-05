"""Endpoints nuevos (conocimiento y aprobación) con TestClient."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fastapi.testclient import TestClient  # noqa: E402

from sdlc_agent.harness.approval import REGISTRY  # noqa: E402
from sdlc_agent.knowledge import ingest, pages  # noqa: E402

FIXTURE_ID = "20260920-100000-regresion-con-ids"
FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", FIXTURE_ID)


def _client(tmp_path, monkeypatch):
    vault = str(tmp_path / "vault")
    ingest.ingest_run(FIXTURE_ID, FIXTURE, vault=vault)
    monkeypatch.setattr(pages, "VAULT_DIR", vault)
    monkeypatch.setattr("sdlc_agent.knowledge.graph_store.VAULT_DIR", vault, raising=False)
    from sdlc_agent.api.main import app

    return TestClient(app)


def test_dictionary_graph_and_page(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    d = c.get("/api/knowledge/dictionary").json()
    assert d["totals"]["gaps"] == 2  # RF-02 y RF-03 sin test
    req = next(s for s in d["sections"] if s["tipo"] == "requisito")["terminos"]
    assert {t["codigo"] for t in req} == {"RF-01", "RF-02", "RF-03"}
    graph = c.get("/api/knowledge/graph").json()
    assert graph["edges"] and any(n["gaps"] for n in graph["nodes"])
    page = c.get("/api/knowledge/page/20260920-100000-RF-01").json()
    assert page["markdown"].startswith("---")
    assert c.get("/api/knowledge/page/..%2F..%2Fetc%2Fpasswd").status_code == 404


def test_approval_endpoint(monkeypatch, tmp_path):
    c = _client(tmp_path, monkeypatch)
    assert c.post("/api/runs/r1/approval", json={"approved": True}).status_code == 404
    assert c.post("/api/runs/r1/approval", json={"approved": "si"}).status_code == 400
    entry = REGISTRY.open("r1")
    assert c.post("/api/runs/r1/approval", json={"approved": False}).json()["approved"] is False
    assert entry.wait(1) is False
