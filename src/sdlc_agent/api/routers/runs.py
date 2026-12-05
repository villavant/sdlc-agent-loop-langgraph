"""API nueva para el dashboard React: además de iniciar corridas, expone el
historial (backed por SQLite) que el dashboard legacy nunca tuvo — listar y
volver a ver una corrida pasada, algo que un log de solo-append en archivos
no daba gratis.
"""

import json
import os

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from sdlc_agent import paths
from sdlc_agent.api import access, state
from sdlc_agent.storage.db import DB_PATH, connect, get_project, update_project_config
from sdlc_agent.api.sse import event_stream_response
from sdlc_agent.config import workspace_config
from sdlc_agent.core import resume

router = APIRouter()

ARTIFACTS_DIR = paths.ARTIFACTS_DIR


@router.post("/runs")
async def start_run(request: Request):
    """Arranca una corrida. Hay una activa por workspace como mucho: varios
    grupos corren en paralelo, cada uno en el suyo (ver `app/state.py`)."""
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return JSONResponse({"error": "JSON invalido"}, status_code=400)

    mode = body.get("mode", "live")
    speed = float(body.get("speed") or 1.0)
    project_id = body.get("project_id") or None
    if project_id and get_project(project_id, db_path=DB_PATH) is None:
        return JSONResponse({"error": f"no existe el proyecto '{project_id}'"}, status_code=400)
    # con Easy Auth toda corrida va a un workspace propio (es lo que define de quién es)
    if denied := access.check_project_id(request, project_id, DB_PATH, write=True):
        return denied

    if mode == "live":
        requirement = (body.get("requirement") or "").strip()
        if not requirement:
            return JSONResponse({"error": "falta 'requirement'"}, status_code=400)
        constitution_id = body.get("constitution_id") or None
        if project_id:
            # El stack es del workspace: se fija en su primera corrida y las
            # siguientes lo usan sin volver a preguntar (se cambia desde el
            # formulario, que guarda `config.stack`).
            project = get_project(project_id, db_path=DB_PATH)
            saved = (project.get("config") or {}).get("stack")
            if saved:
                constitution_id = saved
            elif constitution_id:
                clean, errors = workspace_config.validate({"stack": constitution_id})
                if not errors:
                    update_project_config(
                        project_id, workspace_config.merge(project.get("config"), clean), db_path=DB_PATH
                    )
        include_deploy = bool(body.get("include_deploy", True))
        brain_ref = (body.get("brain_ref") or "").strip() or None
        busy = state.start_live(
            requirement,
            constitution_id=constitution_id,
            include_deploy=include_deploy,
            project_id=project_id,
            brain_ref=brain_ref,
        )
    elif mode == "replay":
        source_run_id = body.get("source_run_id")
        if not source_run_id:
            return JSONResponse({"error": "falta 'source_run_id'"}, status_code=400)
        if denied := access.check_run(request, source_run_id, DB_PATH):
            return denied
        busy = state.start_replay_db(source_run_id, speed, project_id=project_id)
    else:
        return JSONResponse({"error": "mode debe ser 'live' o 'replay'"}, status_code=400)

    if busy:
        return JSONResponse({"error": busy}, status_code=409)
    return JSONResponse({"status": "started", "mode": mode}, status_code=202)


@router.get("/runs/active")
def active_run(request: Request, project_id: str | None = None):
    """La corrida en curso del workspace (o del "sin workspace"), para que
    quien abre el dashboard a mitad de una corrida pueda engancharse."""
    if denied := access.check_project_id(request, project_id or None, DB_PATH):
        return denied
    return {"active": state.active_run(project_id or None)}


@router.post("/runs/{run_id}/approval")
async def approve_deploy(run_id: str, request: Request):
    """Decisión humana antes de Deploy (`REQUIRE_APPROVAL=1`). El orquestador
    tiene la corrida pausada esperando esta respuesta."""
    from sdlc_agent.harness.approval import REGISTRY

    if denied := access.check_run(request, run_id, DB_PATH, write=True):
        return denied
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return JSONResponse({"error": "JSON invalido"}, status_code=400)
    if not isinstance(body.get("approved"), bool):
        return JSONResponse({"error": "falta 'approved' (true/false)"}, status_code=400)
    if not REGISTRY.resolve(run_id, body["approved"], kind="approval"):
        return JSONResponse({"error": "no hay una aprobación pendiente para esa corrida"}, status_code=404)
    return {"status": "recorded", "approved": body["approved"]}


# Largo mínimo del texto: una indicación o una justificación de una palabra
# no le sirve ni al Developer ni a la auditoría.
MIN_TEXT = {"retry": 10, "override": 20, "abort": 0}


@router.post("/runs/{run_id}/intervention")
async def intervene(run_id: str, request: Request):
    """Decisión humana cuando el Review gate bloqueó sin converger
    (`HUMAN_ON_BLOCK`). El orquestador tiene la corrida pausada esperando esto.
    `action`: `retry` (con indicación), `override` (con justificación) o `abort`."""
    from sdlc_agent.harness.approval import REGISTRY

    if denied := access.check_run(request, run_id, DB_PATH, write=True):
        return denied
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return JSONResponse({"error": "JSON invalido"}, status_code=400)
    action = body.get("action")
    text = (body.get("text") or "").strip()
    if action not in MIN_TEXT:
        return JSONResponse({"error": "action debe ser 'retry', 'override' o 'abort'"}, status_code=400)
    if len(text) < MIN_TEXT[action]:
        what = "una indicación" if action == "retry" else "una justificación"
        return JSONResponse({"error": f"hace falta {what} de al menos {MIN_TEXT[action]} caracteres"}, status_code=400)
    entry = REGISTRY.get(run_id)
    if entry is None or entry.kind != "intervention":
        return JSONResponse({"error": "no hay una intervención pendiente para esa corrida"}, status_code=404)
    if action == "retry" and not entry.meta.get("can_retry"):
        return JSONResponse(
            {"error": "ya se usaron los reintentos humanos: solo queda aceptar el riesgo o cortar"}, status_code=409
        )
    REGISTRY.resolve(run_id, {"action": action, "text": text}, kind="intervention")
    return {"status": "recorded", "action": action}


@router.get("/runs/{run_id}/resume")
def resume_info(run_id: str, request: Request):
    """Si una corrida fallida se puede continuar, y desde qué fase."""
    if denied := access.check_run(request, run_id, DB_PATH):
        return denied
    found = resume.plan(run_id, DB_PATH)
    if found is None:
        return JSONResponse({"error": "corrida no encontrada"}, status_code=404)
    if not found["resumable"]:
        return {"resumable": False, "reason": found["reason"]}
    return {
        "resumable": True,
        "phase": found["start_node"],
        "artifact_count": len(found["artifacts"]),
        "default_extra_attempts": resume.DEFAULT_EXTRA_ATTEMPTS,
        "max_extra_attempts": resume.MAX_EXTRA_ATTEMPTS,
    }


@router.post("/runs/{run_id}/continue")
async def continue_run(run_id: str, request: Request):
    """Continúa una corrida fallida: una corrida nueva arranca en la fase que
    no terminó, con lo ya entregado y `extra_attempts` reintentos más por fase."""
    if denied := access.check_run(request, run_id, DB_PATH, write=True):
        return denied
    try:
        body = await request.json()
    except json.JSONDecodeError:
        body = {}
    extra = body.get("extra_attempts", resume.DEFAULT_EXTRA_ATTEMPTS) if isinstance(body, dict) else None
    if isinstance(extra, bool) or not isinstance(extra, int) or not 1 <= extra <= resume.MAX_EXTRA_ATTEMPTS:
        return JSONResponse(
            {"error": f"'extra_attempts' debe ser un entero entre 1 y {resume.MAX_EXTRA_ATTEMPTS}"}, status_code=400
        )
    found = resume.plan(run_id, DB_PATH)
    if found is None:
        return JSONResponse({"error": "corrida no encontrada"}, status_code=404)
    if not found["resumable"]:
        return JSONResponse({"error": found["reason"]}, status_code=409)
    project_id = found["project_id"]
    if project_id and get_project(project_id, db_path=DB_PATH) is None:
        return JSONResponse({"error": f"ya no existe el workspace '{project_id}'"}, status_code=409)
    busy = state.start_live(
        found["requirement"],
        constitution_id=found["constitution_id"],
        project_id=project_id,
        resume={**found, "from_run_id": run_id, "extra_attempts": extra},
    )
    if busy:
        return JSONResponse({"error": busy}, status_code=409)
    return JSONResponse({"status": "started", "project_id": project_id}, status_code=202)


@router.get("/runs")
def list_runs(request: Request, project_id: str | None = None):
    if project_id and (denied := access.check_project_id(request, project_id, DB_PATH)):
        return denied
    # sin filtro de workspace: con Easy Auth, solo las corridas de los workspaces propios
    visible = None if project_id else access.visible_project_ids(request, DB_PATH)
    if visible is not None and not visible:
        return {"runs": []}
    conn = connect(DB_PATH)
    try:
        query = (
            "SELECT run_id, created_at, mode, requirement, provider, model, status, "
            "blocked, artifact_count, elapsed_seconds, project_id FROM runs"
        )
        params = ()
        if project_id:
            query += " WHERE project_id=?"
            params = (project_id,)
        elif visible is not None:
            ids = sorted(visible)
            query += f" WHERE project_id IN ({','.join('?' * len(ids))})"
            params = tuple(ids)
        query += " ORDER BY created_at DESC"
        rows = [dict(r) for r in conn.execute(query, params).fetchall()]
        phases = _phase_summary(conn, [r["run_id"] for r in rows])
        for r in rows:
            r["phases"] = phases.get(r["run_id"], [])
        return {"runs": rows}
    finally:
        conn.close()


def _phase_summary(conn, run_ids):
    """`{run_id: [{"id", "state"}]}`: cada fase que corrió, en orden de primera
    aparición, con su último estado (done | failed | blocked | active). Es lo
    que el Historial muestra como fichas, sin bajar todos los eventos."""
    if not run_ids:
        return {}
    out = {}
    marks = ",".join("?" * len(run_ids))
    rows = conn.execute(
        f"SELECT run_id, type, phase FROM events WHERE run_id IN ({marks}) "
        "AND type IN ('phase_start', 'phase_end', 'phase_failed', 'run_blocked') AND phase IS NOT NULL ORDER BY id",
        run_ids,
    ).fetchall()
    state_by = {"phase_start": "active", "phase_end": "done", "phase_failed": "failed", "run_blocked": "blocked"}
    for run_id, type_, phase in rows:
        phases = out.setdefault(run_id, {})
        phases[phase] = state_by[type_]
    return {rid: [{"id": k, "state": v} for k, v in p.items()] for rid, p in out.items()}


@router.get("/runs/{run_id}")
def get_run(run_id: str, request: Request):
    if denied := access.check_run(request, run_id, DB_PATH):
        return denied
    conn = connect(DB_PATH)
    try:
        row = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if row is None:
            return JSONResponse({"error": "corrida no encontrada"}, status_code=404)
        return dict(row)
    finally:
        conn.close()


@router.get("/runs/{run_id}/events")
def get_run_events(run_id: str, request: Request):
    if denied := access.check_run(request, run_id, DB_PATH):
        return denied
    conn = connect(DB_PATH)
    try:
        rows = conn.execute(
            "SELECT seq, type, ts, phase, payload FROM events WHERE run_id=? ORDER BY seq",
            (run_id,),
        ).fetchall()
        events = [
            {
                "type": r["type"],
                "run_id": run_id,
                "seq": r["seq"],
                "ts": r["ts"],
                "phase": r["phase"],
                "payload": json.loads(r["payload"]),
            }
            for r in rows
        ]
        return {"events": events}
    finally:
        conn.close()


def _artifacts_root(run_id):
    root = os.path.realpath(os.path.join(ARTIFACTS_DIR, run_id))
    if os.path.commonpath([os.path.realpath(ARTIFACTS_DIR), root]) != os.path.realpath(ARTIFACTS_DIR):
        return None
    return root


@router.get("/runs/{run_id}/artifacts")
def list_run_artifacts(run_id: str, request: Request):
    if denied := access.check_run(request, run_id, DB_PATH):
        return denied
    root = _artifacts_root(run_id)
    if root is None or not os.path.isdir(root):
        return {"artifacts": []}
    items = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root)
            items.append({"path": rel, "kind": os.path.splitext(name)[1].lstrip(".") or "txt"})
    return {"artifacts": sorted(items, key=lambda i: i["path"])}


@router.get("/runs/{run_id}/artifacts/{path:path}")
def get_run_artifact(run_id: str, path: str, request: Request):
    if denied := access.check_run(request, run_id, DB_PATH):
        return denied
    root = _artifacts_root(run_id)
    if root is None:
        return JSONResponse({"error": "run_id invalido"}, status_code=400)
    full = os.path.realpath(os.path.join(root, path))
    if os.path.commonpath([root, full]) != root or not os.path.isfile(full):
        return JSONResponse({"error": "archivo no encontrado"}, status_code=404)
    return FileResponse(full)


@router.get("/runs/{run_id}/preview")
def get_run_preview(run_id: str, request: Request):
    """Qué se puede previsualizar de la corrida (ver `preview.py`)."""
    if denied := access.check_run(request, run_id, DB_PATH):
        return denied
    from sdlc_agent.core import preview
    from sdlc_agent.config import shared_mode

    root = _artifacts_root(run_id)
    if root is None:
        return JSONResponse({"error": "run_id invalido"}, status_code=400)
    info = preview.detect(root)
    info["can_run_tests"] = shared_mode.sandbox_allowed() and bool(info["tests"])
    return info


@router.get("/runs/{run_id}/preview/page")
def get_run_preview_page(run_id: str, request: Request):
    """La app generada, autocontenida y con CSP `sandbox`: el código del LLM
    corre en un origen opaco, sin acceso a esta API."""
    if denied := access.check_run(request, run_id, DB_PATH):
        return denied
    from sdlc_agent.core import preview

    root = _artifacts_root(run_id)
    if root is None:
        return JSONResponse({"error": "run_id invalido"}, status_code=400)
    return HTMLResponse(
        preview.render_page(root),
        headers={"Content-Security-Policy": preview.CSP, "Cache-Control": "no-store"},
    )


@router.post("/runs/{run_id}/preview/tests")
def run_preview_tests(run_id: str, request: Request):
    """Corre los tests de la corrida en el sandbox del harness."""
    if denied := access.check_run(request, run_id, DB_PATH, write=True):
        return denied
    from sdlc_agent.config import shared_mode
    from sdlc_agent.harness import sandbox

    if not shared_mode.sandbox_allowed():
        return JSONResponse(
            {"error": "el sandbox de tests está apagado en modo compartido (SHARED_ALLOW_SANDBOX=0)"}, status_code=403
        )
    root = _artifacts_root(run_id)
    if root is None or not os.path.isdir(root):
        return JSONResponse({"error": "la corrida no tiene artefactos"}, status_code=404)
    from sdlc_agent.core import preview

    return sandbox.run_pytest(preview.test_files(root))


@router.get("/events")
async def stream_events(request: Request, project_id: str | None = None):
    if denied := access.check_project_id(request, project_id or None, DB_PATH):
        return denied
    return event_stream_response(project_id or None)
