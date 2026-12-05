"""Capa de abstracción del LLM: único punto del proyecto que decide con qué
proveedor y modelo se habla, a partir de variables de entorno que define
quien corre la demo. Ningún otro módulo importa un SDK de proveedor
específico (ni `openai`, ni `anthropic`, ni `groq`) — todos pasan por acá y
por la interfaz estándar de LangChain (`BaseChatModel.stream(...)`).

Esto es lo que permite que la demo "no dependa de Claude": cambiar de
proveedor es cambiar `LLM_PROVIDER`/`LLM_MODEL` en `.env` (o por rol /
workspace desde el dashboard), no tocar código.
`init_chat_model` (LangChain) ya sabe mapear un `model_provider` a la
integración correcta y a la variable de entorno de API key que le
corresponde (OPENAI_API_KEY, ANTHROPIC_API_KEY, GROQ_API_KEY,
GOOGLE_API_KEY...); Ollama no necesita key porque corre localmente.

Dos proveedores más no pasan por `init_chat_model` sino por un CLI ya
logueado en la máquina, sin API key:
- `claude_code` (`claude_code_llm.ChatClaudeCode`): Claude Code headless,
  consume del plan de Claude (Pro/Max) con el que esté logueada la máquina.
- `copilot` (`copilot_llm.ChatCopilot`): CLI de GitHub Copilot headless,
  consume de la suscripción de Copilot (sirve Copilot Free).

Y uno por API propio de Azure: `azure_foundry` (`azure_foundry_llm.py`),
despliegues de modelos en Microsoft Foundry con API key o Entra ID.
"""

import os

from langchain.chat_models import init_chat_model

from sdlc_agent.config import env  # noqa: F401 - carga .env al importarse

DEFAULT_PROVIDER = "groq"
DEFAULT_MODEL = "llama-3.3-70b-versatile"

# Nombre de la variable de entorno de API key que espera cada proveedor,
# solo para poder dar un mensaje de error útil si falta.
_KEY_ENV_BY_PROVIDER = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "groq": "GROQ_API_KEY",
    "google_genai": "GOOGLE_API_KEY",
    "ollama": None,  # local, sin API key
    "claude_code": None,  # usa el login de Claude Code, sin API key
    "copilot": None,  # usa el login de GitHub Copilot, sin API key
    "azure_foundry": None,  # API key opcional: sin ella, Entra ID (identidad administrada / az login)
}

# Proveedores que hablan con un CLI logueado en vez de con una API.
CLI_PROVIDERS = ("claude_code", "copilot")

# Presupuesto de contexto (tokens de entrada por fase) por defecto según el
# proveedor. Groq queda en 8K por su límite de TPM del tier gratuito (el caso
# que rompe la demo con contexto completo); el resto, por la ventana usable
# de sus modelos habituales. Es una referencia para el visor de contexto y
# `context_quality`, no un corte.
DEFAULT_CONTEXT_BUDGET = 8000
CONTEXT_BUDGET_BY_PROVIDER = {
    "groq": 8000,
    "ollama": 8000,
    "copilot": 64000,
    "openai": 128000,
    "google_genai": 128000,
    "anthropic": 200000,
    "claude_code": 200000,
    "azure_foundry": 128000,
}


def context_budget(provider=None, workspace_budget=None):
    """Presupuesto de contexto para un rol, en orden de prioridad: el del
    workspace (`loop.context_budget`) > `CONTEXT_TOKEN_BUDGET` (ruedita del
    dashboard o `.env`) > el default del proveedor."""
    if workspace_budget:
        return int(workspace_budget)
    from sdlc_agent.config import integration_settings

    configured = integration_settings.value("CONTEXT_TOKEN_BUDGET")
    if configured.isdigit() and int(configured) > 0:
        return int(configured)
    return CONTEXT_BUDGET_BY_PROVIDER.get((provider or current_provider()).lower(), DEFAULT_CONTEXT_BUDGET)


def current_provider():
    return os.environ.get("LLM_PROVIDER", DEFAULT_PROVIDER).strip().lower()


def current_model():
    return os.environ.get("LLM_MODEL", DEFAULT_MODEL).strip()


def provider_info(workspace_llm=None):
    """Info para mostrar en el dashboard/README: qué proveedor y modelo está
    activo, y si observabilidad (LangSmith/Langfuse) está prendida. Con
    `workspace_llm` (la sección `llm` de un workspace) informa el de ese
    workspace en vez del global."""
    if workspace_llm:
        provider, model = workspace_llm["provider"], workspace_llm["model"]
    else:
        provider, model = current_provider(), current_model()
    return {
        "provider": provider,
        "model": model,
        "langsmith_enabled": _truthy(os.environ.get("LANGSMITH_TRACING"))
        or _truthy(os.environ.get("LANGCHAIN_TRACING_V2")),
        "langfuse_enabled": bool(os.environ.get("LANGFUSE_PUBLIC_KEY"))
        and bool(os.environ.get("LANGFUSE_SECRET_KEY")),
    }


def _truthy(value):
    return str(value or "").strip().lower() in ("1", "true", "yes")


class MissingApiKeyError(RuntimeError):
    pass


def resolve_role_model(role_id=None, workspace_llm=None):
    """Resuelve `(provider, model)` para un rol, en orden de prioridad:

    0. El LLM propio del workspace (`workspace_llm`, ver `workspace_config.py`):
       cada grupo trae su proveedor, modelo y API key, y aplica a sus 6 roles.
    1. Override guardado desde el dashboard (`llm_role_config`, tabla de
       `app/db.py`) — lo que el presentador configuró en "Configuración".
    2. Variables de entorno específicas del rol, `LLM_PROVIDER_<ROLE_ID>` /
       `LLM_MODEL_<ROLE_ID>` (ej. `LLM_PROVIDER_ARCHITECT`) — mismo patrón
       que `knowledge/extract_llm.py` usa para su propio modelo de extracción.
    3. El global `LLM_PROVIDER`/`LLM_MODEL` de siempre.

    Sin `role_id`, salta directo al paso 3 (comportamiento de antes)."""
    if workspace_llm:
        return workspace_llm["provider"].strip().lower(), workspace_llm["model"].strip()
    if role_id:
        from sdlc_agent.storage import db as _db

        # `db_path=_db.DB_PATH` explícito (no el default del helper): así
        # un test que monkeypatchea `app.db.DB_PATH` después de importar
        # este módulo lo sigue viendo — el default de una función se fija
        # en el momento en que se define, no en cada llamada.
        override = _db.get_llm_overrides(db_path=_db.DB_PATH).get(role_id)
        if override and override[0] and override[1]:
            return override[0].strip().lower(), override[1].strip()

        env_key = role_id.upper()
        provider = os.environ.get(f"LLM_PROVIDER_{env_key}")
        model = os.environ.get(f"LLM_MODEL_{env_key}")
        if provider and model:
            return provider.strip().lower(), model.strip()

    return current_provider(), current_model()


def get_llm(role_id=None, workspace_llm=None):
    """Construye el chat model activo para `role_id` (ver
    `resolve_role_model` para el orden de resolución) — o el global si no se
    pasa rol. Con `workspace_llm`, usa el proveedor, modelo y API key del
    workspace (la key va directo al cliente, no pasa por el entorno: así dos
    workspaces con keys distintas corren en paralelo sin pisarse).

    Se llama una vez por corrida (no una vez por fase): el mismo objeto se
    reutiliza en cada fase para las llamadas al LLM de ese rol.
    """
    provider, model = resolve_role_model(role_id, workspace_llm)
    workspace_key = (workspace_llm or {}).get("api_key")
    if not model:
        raise RuntimeError(
            "Falta LLM_MODEL en .env — indicá el nombre del modelo a usar "
            f"con el proveedor '{provider}'."
        )

    key_env = _KEY_ENV_BY_PROVIDER.get(provider)
    if key_env and workspace_llm and not workspace_key and not os.environ.get(key_env):
        raise MissingApiKeyError(
            f"Este workspace usa el proveedor '{provider}' pero no tiene API key: "
            "cargala en la pestaña Workspace > LLM."
        )
    if key_env and not workspace_key and not os.environ.get(key_env):
        role_note = f" (rol '{role_id}')" if role_id else ""
        raise MissingApiKeyError(
            f"Falta {key_env} en .env para usar LLM_PROVIDER={provider}{role_note}. "
            "Completala con tu propia API key de ese proveedor (o cambiá "
            "LLM_PROVIDER=ollama para correr un modelo local sin key)."
        )

    max_tokens = int(os.environ.get("LLM_MAX_TOKENS", "4096"))
    if provider in CLI_PROVIDERS:
        # LLM_MAX_TOKENS (4096) está pensado para el TPM de Groq. Con ese tope,
        # Claude Code corta un archivo largo y lo retoma en otro turno, y los
        # dos turnos llegan pegados: estos proveedores tienen su propio tope.
        max_tokens = int(os.environ.get("LLM_MAX_TOKENS_CLI", "32000"))
    if provider == "claude_code":
        from sdlc_agent.llm.claude_code import ChatClaudeCode

        return ChatClaudeCode(model=model, max_tokens=max_tokens)
    if provider == "copilot":
        from sdlc_agent.llm.copilot import ChatCopilot

        return ChatCopilot(model=model, max_tokens=max_tokens)
    if provider == "azure_foundry":
        from sdlc_agent.llm import azure_foundry as azure_foundry_llm

        try:
            return azure_foundry_llm.build(
                model, int(os.environ.get("LLM_MAX_TOKENS_FOUNDRY", "16000")), api_key=workspace_key
            )
        except azure_foundry_llm.FoundryConfigError as exc:
            raise MissingApiKeyError(str(exc)) from exc

    kwargs = {"max_tokens": max_tokens}
    if workspace_key and key_env:
        kwargs["api_key"] = workspace_key
    if provider == "ollama":
        kwargs["base_url"] = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")

    return init_chat_model(model, model_provider=provider, **kwargs)


def get_callbacks():
    """Callbacks de observabilidad opcionales para pasar en cada llamada al
    LLM. LangSmith no necesita nada acá (se activa solo con las variables de
    entorno LANGSMITH_*); Langfuse sí necesita un CallbackHandler explícito
    porque no está integrado por defecto en LangChain.

    Langfuse SDK v3: `CallbackHandler()` no recibe key/host por parámetro —
    lee LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY/LANGFUSE_BASE_URL del entorno
    solo (vía el cliente singleton `get_client()`). Acá solo se chequea que
    las keys estén para decidir si conviene intentar el import; el resto lo
    resuelve la propia librería. `LANGFUSE_BASE_URL` reemplazó a la variable
    `LANGFUSE_HOST` de v2 — con v3 instalado (ver requirements.txt), la vieja
    variable se ignora silenciosamente."""
    callbacks = []
    public_key = os.environ.get("LANGFUSE_PUBLIC_KEY")
    secret_key = os.environ.get("LANGFUSE_SECRET_KEY")
    if public_key and secret_key:
        try:
            from langfuse.langchain import CallbackHandler

            callbacks.append(CallbackHandler())
        except ImportError:
            pass  # langfuse no instalado: se ignora, no es requisito duro
    return callbacks
