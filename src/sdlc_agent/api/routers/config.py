"""Rutas de solo lectura compartidas por los dos dashboards: se registran
tanto sin prefijo (legacy: /config, /constitution, /graph, /health) como
bajo /api (React: /api/config, ...) — ver `app/main.py`.
"""

from fastapi import APIRouter

from sdlc_agent.api import state

router = APIRouter()


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/config")
def config():
    payload = dict(state.DEFAULTS)
    try:
        from sdlc_agent.llm.factory import provider_info, resolve_role_model
        from sdlc_agent.core.roles import ROLES

        info = provider_info()
        # Lo que de verdad usan los roles (overrides de la ruedita incluidos):
        # si todos coinciden se muestra ese, aunque no sea el global de .env.
        pairs = {resolve_role_model(r["id"]) for r in ROLES}
        info["mixed"] = len(pairs) > 1
        if len(pairs) == 1:
            info["provider"], info["model"] = next(iter(pairs))
        payload["llm"] = info
    except Exception as exc:  # noqa: BLE001 - LangChain sin instalar, etc.
        payload["llm"] = {"error": str(exc)[:200]}
    return payload


@router.get("/graph")
def graph():
    if state.graph_cache is None:
        try:
            from sdlc_agent.core.graph import mermaid_diagram

            state.graph_cache = mermaid_diagram()
        except Exception as exc:  # noqa: BLE001
            return {"error": f"no se pudo generar el diagrama: {exc}"[:300]}
    return {"mermaid": state.graph_cache}


@router.get("/constitutions")
def constitutions():
    from sdlc_agent.core.orchestrator import list_constitutions
    from sdlc_agent.core import skills

    items = list_constitutions(state.BASE_DIR)
    for c in items:
        # recetas del stack (skills/<id>/); el cuerpo permite editarlas como copia propia del workspace
        c["skills"] = [
            {"id": s["id"], "name": s["name"], "roles": s["roles"], "summary": s["summary"], "body": s["body"]}
            for s in skills.list_skills(c["id"])
        ]
    return {"constitutions": items}


@router.get("/constitution")
def constitution(constitution_id: str = "default"):
    from sdlc_agent.core.orchestrator import read_constitution

    return {"constitution": read_constitution(state.BASE_DIR, constitution_id)}
