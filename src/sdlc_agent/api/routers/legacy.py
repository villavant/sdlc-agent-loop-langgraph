"""Compatibilidad con el dashboard original (`dashboard.html`, sin tocar):
las mismas rutas sin prefijo que servía `server.py` (stdlib) antes de esta
migración, más `GET /legacy` para servir el archivo. `dashboard.html` hace
`fetch('/start')`, `fetch('/recordings')`, etc. con rutas absolutas, así que
sigue funcionando igual sin cambiarle una línea, sin importar si se abre
desde `/legacy` o se deja como página principal.
"""

import json
import os

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse

from sdlc_agent import paths
from sdlc_agent.api import state
from sdlc_agent.api.sse import event_stream_response

router = APIRouter()

DASHBOARD_PATH = paths.LEGACY_DASHBOARD
RECORDINGS_DIR = paths.RECORDINGS_DIR


@router.get("/legacy")
def legacy_dashboard():
    return FileResponse(DASHBOARD_PATH, media_type="text/html; charset=utf-8")


@router.get("/recordings")
def list_recordings():
    os.makedirs(RECORDINGS_DIR, exist_ok=True)
    items = []
    for name in sorted(os.listdir(RECORDINGS_DIR)):
        if name.endswith(".jsonl"):
            full = os.path.join(RECORDINGS_DIR, name)
            items.append({"name": name, "mtime": os.path.getmtime(full)})
    return {"recordings": items}


@router.post("/start")
async def start(request: Request):
    if state.is_active():
        return JSONResponse({"error": "ya hay una corrida activa"}, status_code=409)

    try:
        body = await request.json()
    except json.JSONDecodeError:
        return JSONResponse({"error": "JSON invalido"}, status_code=400)

    mode = body.get("mode", "live")
    requirement = (body.get("requirement") or "").strip()
    file_name = body.get("file")
    speed = float(body.get("speed") or 1.0)

    if mode == "live":
        if not requirement:
            return JSONResponse({"error": "falta 'requirement'"}, status_code=400)
        busy = state.start_live(requirement)
    elif mode == "replay":
        if not file_name:
            return JSONResponse({"error": "falta 'file'"}, status_code=400)
        file_path = os.path.join(RECORDINGS_DIR, file_name)
        real_recordings = os.path.realpath(RECORDINGS_DIR)
        real_target = os.path.realpath(file_path)
        if os.path.commonpath([real_recordings, real_target]) != real_recordings:
            return JSONResponse({"error": "archivo invalido"}, status_code=400)
        if not os.path.exists(file_path):
            return JSONResponse({"error": "grabacion no encontrada"}, status_code=404)
        busy = state.start_replay_file(file_path, speed)
    else:
        return JSONResponse({"error": "mode debe ser 'live' o 'replay'"}, status_code=400)

    if busy:
        return JSONResponse({"error": busy}, status_code=409)

    return JSONResponse({"status": "started", "mode": mode}, status_code=202)


@router.get("/events")
async def stream_events():
    return event_stream_response()
