"""Selector de LLM por rol: qué proveedor/modelo usa cada uno de los 6 roles
del pipeline. Import perezoso de `llm`/LangChain (mismo criterio que
`app/routers/config.py`) para que el modo replay siga arrancando sin esas
dependencias instaladas — acá simplemente no se puede editar nada."""

import json
import os

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from sdlc_agent.storage.db import DB_PATH, clear_llm_override, get_llm_overrides, set_llm_override
from sdlc_agent.core.roles import ROLES

router = APIRouter()

ALL_ROLE_IDS = {r["id"] for r in ROLES}

_MISSING = JSONResponse(
    {"error": "falta la dependencia de LangChain (pip install -r requirements.txt) — no disponible en modo replay"},
    status_code=503,
)


@router.get("/llm-config")
def get_llm_config():
    try:
        from sdlc_agent.llm import factory as llm_module
    except Exception:  # noqa: BLE001
        return _MISSING

    overrides = get_llm_overrides(db_path=DB_PATH)
    roles_payload = []
    for role in ROLES:
        role_id = role["id"]
        override = overrides.get(role_id)
        if override and override[0] and override[1]:
            provider, model, source = override[0], override[1], "override"
        else:
            env_provider = os.environ.get(f"LLM_PROVIDER_{role_id.upper()}")
            env_model = os.environ.get(f"LLM_MODEL_{role_id.upper()}")
            if env_provider and env_model:
                provider, model, source = env_provider, env_model, "env"
            else:
                provider, model, source = llm_module.current_provider(), llm_module.current_model(), "default"
        key_env = llm_module._KEY_ENV_BY_PROVIDER.get(provider.strip().lower())
        roles_payload.append(
            {
                "role_id": role_id,
                "name": role["name"],
                "provider": provider,
                "model": model,
                "source": source,
                "key_present": (key_env is None) or bool(os.environ.get(key_env)),
            }
        )
    return {"roles": roles_payload, "providers": sorted(llm_module._KEY_ENV_BY_PROVIDER)}


@router.put("/llm-config/{role_id}")
async def set_llm_config(role_id: str, request: Request):
    if role_id not in ALL_ROLE_IDS:
        return JSONResponse({"error": f"rol desconocido: '{role_id}'"}, status_code=404)
    try:
        from sdlc_agent.llm import factory as llm_module
    except Exception:  # noqa: BLE001
        return _MISSING

    try:
        body = await request.json()
    except json.JSONDecodeError:
        return JSONResponse({"error": "JSON invalido"}, status_code=400)

    provider = body.get("provider")
    model = body.get("model")

    if provider is None and model is None:
        clear_llm_override(role_id, db_path=DB_PATH)
        return {"role_id": role_id, "provider": None, "model": None, "source": "default"}

    if not provider or not model:
        return JSONResponse({"error": "hacen falta 'provider' y 'model' (o ambos null para resetear)"}, status_code=400)

    provider = provider.strip().lower()
    if provider not in llm_module._KEY_ENV_BY_PROVIDER:
        return JSONResponse(
            {"error": f"proveedor desconocido: '{provider}' (opciones: {sorted(llm_module._KEY_ENV_BY_PROVIDER)})"},
            status_code=400,
        )
    key_env = llm_module._KEY_ENV_BY_PROVIDER.get(provider)
    if key_env and not os.environ.get(key_env):
        return JSONResponse(
            {"error": f"falta {key_env} en el entorno para usar el proveedor '{provider}'"}, status_code=400
        )

    if provider == "azure_foundry":
        from sdlc_agent.llm import azure_foundry as azure_foundry_llm

        problem = azure_foundry_llm.missing_config()
        if problem:
            return JSONResponse({"error": problem}, status_code=400)

    set_llm_override(role_id, provider, model.strip(), db_path=DB_PATH)
    return {"role_id": role_id, "provider": provider, "model": model.strip(), "source": "override"}
