"""Configuración de integraciones (GitHub, Jira, Confluence) desde la ruedita.

- `GET  /api/integrations`             secciones, campos con su valor y origen, estado de cada secreto
- `PUT  /api/integrations`             `{"values": {VARIABLE: valor | null}}`; null vuelve a .env
- `POST /api/integrations/{id}/test`   prueba la conexión sin crear nada

Los tokens nunca pasan por acá: solo se informa si están en .env. Los cambios
aplican desde la próxima corrida, sin reiniciar el servidor.
"""

import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from sdlc_agent.config import integration_settings as settings
from sdlc_agent.storage.db import DB_PATH, set_integration_overrides

router = APIRouter()


def _status(section_id, ov):
    """`(activo, motivos)` de una sección, con la misma regla que usa el pipeline."""
    from sdlc_agent.integrations import atlassian_sync
    from sdlc_agent.integrations import github_publish

    reasons = []
    if section_id == "llm":
        # siempre "activa": el motivo dice de dónde sale el presupuesto
        configured = settings.value("CONTEXT_TOKEN_BUDGET", ov)
        if configured.isdigit() and int(configured) > 0:
            return True, [f"{int(configured):,} tokens para todos los roles".replace(",", ".")]
        return True, ["según el proveedor de cada rol"]
    if section_id == "human":
        # siempre "activa": sus motivos describen qué pausas hay, no qué falta
        pauses = []
        if settings.is_on("HUMAN_ON_BLOCK", ov):
            pauses.append("intervención si el Review gate bloquea")
        if settings.value("REQUIRE_APPROVAL", ov).lower() in ("1", "true", "on", "yes"):
            pauses.append("aprobación antes de Deploy")
        return True, pauses or ["sin pausas: el pipeline no espera a nadie"]
    if section_id == "cerebro":
        from sdlc_agent.integrations import cerebro_mcp

        return cerebro_mcp.status(ov)
    if section_id == "github":
        if not settings.is_on("GITHUB_SYNC", ov):
            reasons.append("desactivado")
        if not settings.value("GITHUB_TOKEN", ov):
            reasons.append("falta GITHUB_TOKEN en .env")
        return not reasons and github_publish.enabled(), reasons

    if not settings.is_on("ATLASSIAN_SYNC", ov):
        reasons.append("ATLASSIAN_SYNC=off en .env")
    for key in atlassian_sync.COMMON_VARS:
        if not settings.value(key, ov):
            field = settings.FIELDS_BY_KEY[key]
            reasons.append(f"falta {key} en .env" if field.secret else f"falta {field.label.lower()} (Cuenta de Atlassian)")
    if section_id == "atlassian":
        return not reasons, reasons
    switch, key_var, check = {
        "jira": ("JIRA_SYNC", "JIRA_PROJECT_KEY", atlassian_sync.jira_enabled),
        "confluence": ("CONFLUENCE_SYNC", "CONFLUENCE_SPACE_KEY", atlassian_sync.confluence_enabled),
    }[section_id]
    if not settings.is_on(switch, ov):
        reasons.insert(0, "desactivado")
    if not settings.value(key_var, ov):
        reasons.append(f"falta {settings.FIELDS_BY_KEY[key_var].label.lower()}")
    return check(ov), reasons


def _payload():
    ov = settings.overrides()
    sections = []
    for section in settings.SECTIONS:
        fields, secrets = [], []
        for f in settings.FIELDS:
            if f.section != section["id"]:
                continue
            value, source = settings.resolve(f.key, ov)
            if f.secret:
                secrets.append({"key": f.key, "label": f.label, "configured": bool(value.strip()), "help": f.help})
            else:
                fields.append(
                    {"key": f.key, "label": f.label, "type": f.type, "value": value, "source": source, "help": f.help}
                )
        active, reasons = _status(section["id"], ov)
        sections.append({**section, "active": active, "reasons": reasons, "fields": fields, "secrets": secrets})
    return {"sections": sections}


@router.get("/integrations")
def get_integrations():
    return _payload()


@router.put("/integrations")
async def put_integrations(request: Request):
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return JSONResponse({"error": "JSON invalido"}, status_code=400)
    values = body.get("values")
    if not isinstance(values, dict):
        return JSONResponse({"error": "falta 'values'"}, status_code=400)
    unknown = [k for k in values if k not in settings.FIELDS_BY_KEY]
    secret = [k for k in values if k in settings.FIELDS_BY_KEY and settings.FIELDS_BY_KEY[k].secret]
    if unknown:
        return JSONResponse({"error": f"campos desconocidos: {', '.join(unknown)}"}, status_code=400)
    if secret:
        return JSONResponse(
            {"error": f"{', '.join(secret)} solo se configura en .env (no se guarda desde el dashboard)"},
            status_code=400,
        )
    set_integration_overrides({k: settings.normalize(k, v) for k, v in values.items()}, db_path=DB_PATH)
    return _payload()


@router.post("/integrations/{section_id}/test")
def test_integration(section_id: str):
    from sdlc_agent.integrations import atlassian_sync
    from sdlc_agent.integrations import cerebro_mcp
    from sdlc_agent.integrations import github_publish

    checks = {
        "github": lambda: github_publish.check_connection(),
        "jira": lambda: atlassian_sync.check_jira(),
        "confluence": lambda: atlassian_sync.check_confluence(),
        "cerebro": lambda: cerebro_mcp.check_connection(),
    }
    if section_id not in checks:
        return JSONResponse({"error": f"no hay prueba de conexión para '{section_id}'"}, status_code=404)
    try:
        return checks[section_id]()
    except Exception as exc:  # noqa: BLE001 - nunca un 500 por una prueba de conexión
        return {"ok": False, "checks": [{"label": "Conexión", "ok": False, "detail": str(exc)[:200]}]}


@router.get("/cerebro/solutions")
def cerebro_solutions(request: Request, project_id: str | None = None):
    """Soluciones del Cerebro CIX que el perfil (global o del workspace) puede
    usar como requerimiento. `enabled: false` si la integración está apagada."""
    from sdlc_agent.integrations import cerebro_mcp
    from sdlc_agent.storage.db import get_project

    from sdlc_agent.api import access

    if project_id and (denied := access.check_project_id(request, project_id, DB_PATH)):
        return denied
    active, reasons = cerebro_mcp.status()
    if not active:
        return {"enabled": False, "reasons": reasons, "solutions": []}
    project = get_project(project_id, db_path=DB_PATH) if project_id else None
    perfil = cerebro_mcp.workspace_perfil((project or {}).get("config"))
    try:
        cfg = cerebro_mcp.config(perfil=perfil)
        # por HTTP el perfil sale del token, no de la configuración
        return {"enabled": True, "perfil": "del token" if cfg["url"] else cfg["perfil"],
                "solutions": cerebro_mcp.list_solutions(perfil)}
    except cerebro_mcp.CerebroError as exc:
        return {"enabled": True, "error": str(exc), "solutions": []}
