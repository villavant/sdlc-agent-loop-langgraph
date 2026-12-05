"""Proveedor `azure_foundry`: modelos desplegados en Microsoft Foundry.

Es un proveedor más, al lado de `openai`, `anthropic`, `groq`, `claude_code`,
`copilot`…: se elige igual (`LLM_PROVIDER`, por rol desde la ruedita o por
workspace) y convive con los demás. Habla con el endpoint compatible con
OpenAI de Foundry (despliegues de Azure OpenAI y de los modelos que Foundry
sirve con esa misma API) a través de `AzureChatOpenAI` de LangChain.

- `LLM_MODEL` es el nombre del **despliegue** en Foundry, no el del modelo base.
- `AZURE_FOUNDRY_ENDPOINT`: `https://<recurso>.openai.azure.com` o
  `https://<recurso>.services.ai.azure.com`.
- `AZURE_FOUNDRY_API_VERSION`: versión de la API (default: la GA de abajo).
- Autenticación, en este orden:
  1. API key del workspace (pestaña Workspace > LLM) o `AZURE_FOUNDRY_API_KEY`;
  2. sin key, **Entra ID** con `DefaultAzureCredential`: en Azure usa la
     identidad administrada de la Web App; en local, `az login`. Necesita
     `azure-identity` instalado.
"""

import os

DEFAULT_API_VERSION = "2024-10-21"
TOKEN_SCOPE = "https://cognitiveservices.azure.com/.default"


class FoundryConfigError(RuntimeError):
    pass


def endpoint():
    return os.environ.get("AZURE_FOUNDRY_ENDPOINT", "").strip().rstrip("/")


def missing_config():
    """Mensaje si falta algo para usar el proveedor, o `None`."""
    if not endpoint():
        return "falta AZURE_FOUNDRY_ENDPOINT en .env para usar el proveedor 'azure_foundry'"
    return None


def _token_provider():
    try:
        from azure.identity import DefaultAzureCredential, get_bearer_token_provider
    except ImportError as exc:
        raise FoundryConfigError(
            "Sin AZURE_FOUNDRY_API_KEY, azure_foundry se autentica con Entra ID: instalá "
            "`azure-identity` (pip install -r requirements.txt) y hacé `az login`."
        ) from exc
    return get_bearer_token_provider(DefaultAzureCredential(), TOKEN_SCOPE)


def build(model, max_tokens=None, api_key=None):
    """El chat model de LangChain para el despliegue `model`."""
    problem = missing_config()
    if problem:
        raise FoundryConfigError(problem)
    from langchain_openai import AzureChatOpenAI

    kwargs = {
        "azure_endpoint": endpoint(),
        "azure_deployment": model,
        "api_version": os.environ.get("AZURE_FOUNDRY_API_VERSION", "").strip() or DEFAULT_API_VERSION,
        # reintentos del cliente de OpenAI ante 429/5xx, con espera exponencial
        "max_retries": 3,
    }
    if max_tokens:
        kwargs["max_tokens"] = max_tokens
    key = api_key or os.environ.get("AZURE_FOUNDRY_API_KEY", "").strip()
    if key:
        kwargs["api_key"] = key
    else:
        kwargs["azure_ad_token_provider"] = _token_provider()
    return AzureChatOpenAI(**kwargs)
