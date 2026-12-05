"""API de workspaces/proyectos: agrupan runs relacionados (mismo vault de
conocimiento, mismo equipo de roles). Ver README/06-Referencias para el
porqué — corridas sin `project_id` siguen 100% aisladas como antes.

Cada workspace también guarda su propia configuración (Constitution, fichas
de rol, loop, guardrails y LLM — ver `workspace_config.py`). La API key del
LLM entra por acá pero nunca sale: toda respuesta pasa por `_public`."""

import json
import re
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from sdlc_agent.api import access
from sdlc_agent.config import workspace_config
from sdlc_agent.storage.db import (
    DB_PATH,
    create_project,
    get_project,
    get_project_repo,
    count_project_runs,
    suggested_project_stack,
    list_projects,
    update_project_config,
    update_project_roles,
)
from sdlc_agent.guardrails.custom import check_custom, validate_rules
from sdlc_agent.config.graph_defaults import BUILTIN_GUARDRAILS, LOOP_DEFAULTS
from sdlc_agent.core import pipeline
from sdlc_agent.core.roles import DEFAULT_FICHAS, FICHA_FIELDS, ROLE_IO, ROLES

router = APIRouter()

ALL_ROLE_IDS = {r["id"] for r in ROLES}
MANDATORY_ROLES = {"product_owner", "developer", "qa_security"}


def _normalize_roles(requested):
    """Fuerza el piso obligatorio (PM/Developer/QA) y descarta cualquier id
    que no sea un rol real; si no vino nada, el resultado es exactamente el
    piso mínimo."""
    valid = {r for r in (requested or []) if r in ALL_ROLE_IDS}
    return sorted(valid | MANDATORY_ROLES, key=lambda r: [x["id"] for x in ROLES].index(r))


def _slug(name):
    words = re.findall(r"[a-zA-Z0-9]+", name.lower())[:5]
    return ("-".join(words) or "proyecto")[:40]


def _public(project, request=None):
    user = access.current_user(request) if request is not None else None
    return {
        **project,
        # el dashboard deshabilita la edición de workspaces ajenos (admin: solo lectura)
        "can_edit": access.can_write(user, project),
        "config": workspace_config.public(project.get("config")),
        "repo": get_project_repo(project["id"], db_path=DB_PATH),
        "run_count": count_project_runs(project["id"], db_path=DB_PATH),
        # workspaces de antes de fijar el stack: el de su producto actual
        "suggested_stack": None
        if (project.get("config") or {}).get("stack")
        else suggested_project_stack(project["id"], db_path=DB_PATH),
    }


STACK_LOCKED = (
    "El stack del workspace queda fijo desde su primera corrida (1 workspace = 1 producto, "
    "con un solo repo). Para otro stack, duplicá el workspace."
)


def _bad_config(errors):
    return JSONResponse({"error": "; ".join(errors), "errors": errors}, status_code=400)


@router.post("/projects")
async def create_project_endpoint(request: Request):
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return JSONResponse({"error": "JSON invalido"}, status_code=400)

    name = (body.get("name") or "").strip()
    if not name:
        return JSONResponse({"error": "falta 'name'"}, status_code=400)

    config = {}
    if body.get("config") is not None:
        clean, errors = workspace_config.validate(body["config"])
        if errors:
            return _bad_config(errors)
        config = workspace_config.merge({}, clean)

    active_roles = _normalize_roles(body.get("active_roles"))
    project_id = f"{_slug(name)}-{uuid.uuid4().hex[:8]}"
    user = access.current_user(request)
    create_project(
        project_id, name, active_roles, config=config, db_path=DB_PATH,
        owner_id=user.id if user else None, owner_name=user.name if user else None,
    )
    return _public(get_project(project_id, db_path=DB_PATH), request)


@router.get("/projects")
def get_projects(request: Request):
    """Los workspaces del usuario (todos en local o para el admin)."""
    user = access.current_user(request)
    owner = None if user is None or user.is_admin else user.id
    return {"projects": [_public(p, request) for p in list_projects(db_path=DB_PATH, owner_id=owner)]}


@router.get("/projects/{project_id}")
def get_project_endpoint(project_id: str, request: Request):
    project = get_project(project_id, db_path=DB_PATH)
    if project is None:
        return JSONResponse({"error": "proyecto no encontrado"}, status_code=404)
    if denied := access.check_project(request, project):
        return denied
    return _public(project, request)


@router.put("/projects/{project_id}")
async def update_project_endpoint(project_id: str, request: Request):
    """`active_roles` y/o `config` (cambio parcial: solo las secciones que
    vienen se tocan; una sección en `null` vuelve al comportamiento global)."""
    project = get_project(project_id, db_path=DB_PATH)
    if project is None:
        return JSONResponse({"error": "proyecto no encontrado"}, status_code=404)
    if denied := access.check_project(request, project, write=True):
        return denied
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return JSONResponse({"error": "JSON invalido"}, status_code=400)

    if body.get("config") is not None:
        clean, errors = workspace_config.validate(body["config"])
        if errors:
            return _bad_config(errors)
        saved_stack = (project.get("config") or {}).get("stack")
        if (
            "stack" in clean
            and saved_stack
            and clean["stack"] != saved_stack
            and count_project_runs(project_id, db_path=DB_PATH)
        ):
            return JSONResponse({"error": STACK_LOCKED}, status_code=409)
        update_project_config(project_id, workspace_config.merge(project["config"], clean), db_path=DB_PATH)
    # sin `config`, un PUT siempre normaliza los roles (comportamiento de antes)
    if "active_roles" in body or body.get("config") is None:
        update_project_roles(project_id, _normalize_roles(body.get("active_roles")), db_path=DB_PATH)
    return _public(get_project(project_id, db_path=DB_PATH), request)


@router.post("/projects/{project_id}/duplicate")
async def duplicate_project(project_id: str, request: Request):
    """Un workspace nuevo con la misma configuración de equipo (Constitution,
    fichas, loop, guardrails, LLM y roles) pero sin stack, corridas, repo ni
    grafo: el camino para que el mismo equipo arranque otro tipo de producto."""
    project = get_project(project_id, db_path=DB_PATH)
    if project is None:
        return JSONResponse({"error": "proyecto no encontrado"}, status_code=404)
    # basta con poder verlo: la copia es de quien la pide
    if denied := access.check_project(request, project):
        return denied
    try:
        body = await request.json()
    except json.JSONDecodeError:
        body = {}
    name = (body.get("name") or "").strip() or f"{project['name']} (copia)"
    config = {k: v for k, v in (project.get("config") or {}).items() if k != "stack"}
    new_id = f"{_slug(name)}-{uuid.uuid4().hex[:8]}"
    user = access.current_user(request)
    create_project(
        new_id, name, project["active_roles"], config=config, db_path=DB_PATH,
        owner_id=user.id if user else None, owner_name=user.name if user else None,
    )
    return _public(get_project(new_id, db_path=DB_PATH), request)


@router.post("/projects/{project_id}/llm/test")
def test_project_llm(project_id: str, request: Request):
    """Una llamada mínima al LLM del workspace, para que el equipo confirme
    su proveedor, modelo y key antes de correr (gasta unos pocos tokens)."""
    project = get_project(project_id, db_path=DB_PATH)
    if project is None:
        return JSONResponse({"error": "proyecto no encontrado"}, status_code=404)
    if denied := access.check_project(request, project, write=True):
        return denied
    ws_llm = workspace_config.workspace_llm(project["config"])
    if not ws_llm:
        return {"ok": False, "detail": "este workspace no tiene un LLM propio: usa el del servidor"}
    try:
        from sdlc_agent.llm.factory import get_llm

        reply = get_llm(workspace_llm=ws_llm).invoke("Respondé solo: ok")
        return {"ok": True, "detail": f"{ws_llm['provider']} · {ws_llm['model']} respondió: {str(reply.content)[:60]}"}
    except Exception as exc:  # noqa: BLE001 - key inválida, modelo inexistente, sin red...
        return {"ok": False, "detail": str(exc)[:300]}


@router.post("/guardrails/test")
async def test_guardrails(request: Request):
    """Prueba reglas contra un texto de ejemplo sin guardar nada ni llamar a
    ningún LLM: `{"rules": [...], "text": "...", "etapa": "entrada"|"salida"}`."""
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return JSONResponse({"error": "JSON invalido"}, status_code=400)
    rules, errors = validate_rules(body.get("rules"))
    if errors:
        return _bad_config(errors)
    etapa = body.get("etapa") or "entrada"
    result = check_custom(str(body.get("text") or ""), rules, etapa)
    return {"action": result.action, "findings": [f.as_payload() for f in result.findings]}


@router.get("/roles")
def get_roles():
    """Los 6 roles con lo que el pipeline fija de cada uno (fase, qué recibe,
    qué entrega), los campos de la ficha que un workspace puede definir y la
    configuración preestablecida (ficha por rol, guardrails que ya trae la
    plataforma y límites del loop) de la que parte un equipo."""
    return {
        "roles": [
            {
                "id": r["id"],
                "name": r["name"],
                "sdd_phase": r["sdd_phase"],
                "mandatory": r["id"] in MANDATORY_ROLES,
                "ficha_default": DEFAULT_FICHAS[r["id"]],
                **ROLE_IO[r["id"]],
            }
            for r in ROLES
        ],
        "ficha_fields": [{"key": key, "label": label} for key, label in FICHA_FIELDS],
        "limits": {
            "constitution_chars": workspace_config.MAX_CONSTITUTION_CHARS,
            "ficha_field_chars": workspace_config.MAX_FICHA_FIELD_CHARS,
            "loop": workspace_config.LOOP_RANGES,
            "skills": {
                "max": workspace_config.MAX_SKILLS,
                "name_chars": workspace_config.MAX_SKILL_NAME_CHARS,
                "summary_chars": workspace_config.MAX_SKILL_SUMMARY_CHARS,
                "body_chars": workspace_config.MAX_SKILL_BODY_CHARS,
            },
        },
        "providers": list(workspace_config.PROVIDERS),
        "pipeline_limits": {
            "max_roles": pipeline.MAX_CUSTOM_ROLES,
            "nombre_chars": pipeline.MAX_NOMBRE_CHARS,
            "instrucciones_chars": pipeline.MAX_INSTRUCCIONES_CHARS,
            "ciclos": pipeline.CICLOS_RANGE,
            "insertable_after": list(pipeline.INSERTABLE_AFTER),
            "builtin_docs": sorted(pipeline.BUILTIN_DOCS),
        },
        "builtin_guardrails": BUILTIN_GUARDRAILS,
        "loop_default": LOOP_DEFAULTS,
    }
