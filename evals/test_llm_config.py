"""Selector de LLM por rol: cadena de resolución (override > env por rol >
global), CRUD de `/api/llm-config` y degradación cuando `llm`/LangChain no
está disponible (equivalente a modo replay)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fastapi.testclient import TestClient  # noqa: E402

from sdlc_agent.storage.db import init_db, set_llm_override  # noqa: E402
from sdlc_agent.api.routers import llm_config as llm_config_router  # noqa: E402
from sdlc_agent.llm import factory as llm  # noqa: E402


def _client(tmp_path, monkeypatch):
    db = str(tmp_path / "app.db")
    init_db(db)
    monkeypatch.setattr(llm_config_router, "DB_PATH", db)
    monkeypatch.setattr("sdlc_agent.storage.db.DB_PATH", db)
    from sdlc_agent.api.main import app

    return TestClient(app), db


def test_resolve_role_model_fallback_chain(tmp_path, monkeypatch):
    db = str(tmp_path / "app.db")
    init_db(db)
    monkeypatch.setattr("sdlc_agent.storage.db.DB_PATH", db)
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("LLM_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.delenv("LLM_PROVIDER_ARCHITECT", raising=False)
    monkeypatch.delenv("LLM_MODEL_ARCHITECT", raising=False)

    # 3. Sin nada configurado: cae al global.
    assert llm.resolve_role_model("architect") == ("groq", "llama-3.3-70b-versatile")

    # 2. Env var por rol gana sobre el global.
    monkeypatch.setenv("LLM_PROVIDER_ARCHITECT", "anthropic")
    monkeypatch.setenv("LLM_MODEL_ARCHITECT", "claude-sonnet-4-5")
    assert llm.resolve_role_model("architect") == ("anthropic", "claude-sonnet-4-5")

    # 1. Override en DB gana sobre todo lo demás.
    set_llm_override("architect", "openai", "gpt-4.1", db_path=db)
    assert llm.resolve_role_model("architect") == ("openai", "gpt-4.1")

    # Sin role_id: se ignora la cadena por rol, va directo al global.
    assert llm.resolve_role_model(None) == ("groq", "llama-3.3-70b-versatile")


def test_llm_config_get_and_put(tmp_path, monkeypatch):
    c, db = _client(tmp_path, monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")

    listed = c.get("/api/llm-config").json()
    assert {r["role_id"] for r in listed["roles"]} == {
        "product_owner", "architect", "tech_lead", "developer", "qa_security", "devops"
    }
    assert all(r["source"] == "default" for r in listed["roles"])

    ok = c.put("/api/llm-config/architect", json={"provider": "anthropic", "model": "claude-sonnet-4-5"})
    assert ok.status_code == 200
    assert ok.json()["source"] == "override"

    bad_provider = c.put("/api/llm-config/architect", json={"provider": "bogus", "model": "x"})
    assert bad_provider.status_code == 400

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    bad_key = c.put("/api/llm-config/developer", json={"provider": "openai", "model": "gpt-4.1"})
    assert bad_key.status_code == 400

    reset = c.put("/api/llm-config/architect", json={"provider": None, "model": None})
    assert reset.json()["source"] == "default"

    assert c.put("/api/llm-config/no-existe", json={"provider": "openai", "model": "x"}).status_code == 404


def test_llm_config_degrades_without_langchain(tmp_path, monkeypatch):
    c, _ = _client(tmp_path, monkeypatch)
    # simula LangChain/llm no disponible: sin el módulo en sys.modules ni como
    # atributo del paquete (si no, `from sdlc_agent.llm import factory` lo encuentra igual)
    import sdlc_agent.llm

    monkeypatch.setitem(sys.modules, "sdlc_agent.llm.factory", None)
    monkeypatch.delattr(sdlc_agent.llm, "factory", raising=False)
    resp = c.get("/api/llm-config")
    assert resp.status_code == 503


def test_header_shows_what_the_roles_really_use(tmp_path, monkeypatch):
    # Caso real: .env en groq y los 6 roles cambiados a claude_code desde la
    # ruedita. El header decía "groq" (o "mixto"); tiene que decir claude_code.
    c, _ = _client(tmp_path, monkeypatch)
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("LLM_MODEL", "openai/gpt-oss-120b")
    # el PUT valida la key del proveedor: sin esto el test depende del .env local
    monkeypatch.setenv("GROQ_API_KEY", "test")
    from sdlc_agent.core.roles import ROLES

    for r in ROLES:
        assert c.put(f"/api/llm-config/{r['id']}", json={"provider": "claude_code", "model": "sonnet"}).status_code == 200
    llm = c.get("/api/config").json()["llm"]
    assert (llm["provider"], llm["model"], llm["mixed"]) == ("claude_code", "sonnet", False)

    c.put("/api/llm-config/architect", json={"provider": "groq", "model": "openai/gpt-oss-120b"})
    assert c.get("/api/config").json()["llm"]["mixed"] is True
