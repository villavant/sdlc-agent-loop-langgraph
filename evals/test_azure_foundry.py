"""Proveedor `azure_foundry` (azure_foundry_llm.py), sin red: arma el cliente
con API key o con Entra ID, falla claro sin endpoint y convive con el resto
de proveedores (por rol y por workspace)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.llm import azure_foundry as azure_foundry_llm  # noqa: E402
from sdlc_agent.llm import factory as llm  # noqa: E402
from sdlc_agent.config import workspace_config  # noqa: E402

ENDPOINT = "https://mi-recurso.openai.azure.com/"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for k in ("AZURE_FOUNDRY_ENDPOINT", "AZURE_FOUNDRY_API_KEY", "AZURE_FOUNDRY_API_VERSION", "LLM_MAX_TOKENS_FOUNDRY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "azure_foundry")
    monkeypatch.setenv("LLM_MODEL", "gpt-4o-sdlc")


def test_without_endpoint_is_a_clear_error():
    with pytest.raises(llm.MissingApiKeyError, match="AZURE_FOUNDRY_ENDPOINT"):
        llm.get_llm()


def test_with_api_key(monkeypatch):
    monkeypatch.setenv("AZURE_FOUNDRY_ENDPOINT", ENDPOINT)
    monkeypatch.setenv("AZURE_FOUNDRY_API_KEY", "clave-de-prueba")
    chat = llm.get_llm()
    assert type(chat).__name__ == "AzureChatOpenAI"
    assert chat.deployment_name == "gpt-4o-sdlc"
    assert chat.azure_endpoint == ENDPOINT.rstrip("/")
    assert chat.openai_api_version == azure_foundry_llm.DEFAULT_API_VERSION
    assert chat.max_tokens == 16000
    assert chat.azure_ad_token_provider is None


def test_without_key_uses_entra_id(monkeypatch):
    monkeypatch.setenv("AZURE_FOUNDRY_ENDPOINT", ENDPOINT)
    calls = []
    monkeypatch.setattr(azure_foundry_llm, "_token_provider", lambda: calls.append(1) or (lambda: "token-entra"))
    chat = llm.get_llm()
    assert calls == [1] and chat.azure_ad_token_provider() == "token-entra"


def test_workspace_key_wins(monkeypatch):
    monkeypatch.setenv("AZURE_FOUNDRY_ENDPOINT", ENDPOINT)
    monkeypatch.setenv("AZURE_FOUNDRY_API_KEY", "la-del-env")
    chat = llm.get_llm(workspace_llm={"provider": "azure_foundry", "model": "otro-despliegue", "api_key": "la-del-grupo"})
    assert chat.openai_api_key.get_secret_value() == "la-del-grupo"
    assert chat.deployment_name == "otro-despliegue"


def test_registered_like_the_other_providers():
    assert "azure_foundry" in workspace_config.PROVIDERS
    assert llm.CONTEXT_BUDGET_BY_PROVIDER["azure_foundry"] == 128000
    clean, errors = workspace_config.validate({"llm": {"provider": "azure_foundry", "model": "gpt-4o-sdlc"}})
    assert not errors and clean["llm"]["provider"] == "azure_foundry"
    # los demás siguen disponibles: Foundry es una opción más, no reemplaza a nadie
    assert {"claude_code", "copilot", "openai", "anthropic", "groq", "ollama"} <= set(workspace_config.PROVIDERS)
