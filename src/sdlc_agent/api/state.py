"""Estado compartido entre la vía legacy (dashboard.html, rutas sin prefijo)
y la vía nueva (React, rutas /api/*): un único Hub de eventos y el registro
de corridas activas.

Hay como mucho UNA corrida activa por workspace (`project_id`; `None` es el
"sin workspace" que usa el dashboard legacy), y `MAX_CONCURRENT_RUNS` en
total — así varios grupos corren en paralelo sin pisarse, y cada evento
viaja etiquetado con su workspace (ver `events.Recorder` y `app/sse.py`).
"""

import os
import threading

from sdlc_agent import paths
from sdlc_agent.core.events import Hub

BASE_DIR = paths.PROJECT_ROOT

hub = Hub()
_run_lock = threading.Lock()
# project_id (None = sin workspace) -> {"mode": "live"|"replay", "run_id": str|None}
_active = {}
graph_cache = None
DEFAULTS = {"mode": None, "file": None, "speed": 1.0}


def max_concurrent_runs():
    try:
        return max(1, int(os.environ.get("MAX_CONCURRENT_RUNS", "6")))
    except ValueError:
        return 6


def is_active(project_id=None):
    with _run_lock:
        return project_id in _active


def active_run(project_id=None):
    """`{"mode", "run_id"}` de la corrida activa del workspace, o `None`."""
    with _run_lock:
        entry = _active.get(project_id)
        return dict(entry) if entry else None


def _reserve(project_id, mode, run_id=None):
    """Devuelve `None` si reservó el lugar, o el motivo por el que no."""
    with _run_lock:
        if project_id in _active:
            return "este workspace ya tiene una corrida activa" if project_id else "ya hay una corrida activa"
        if len(_active) >= max_concurrent_runs():
            return f"hay {len(_active)} corridas en curso (el máximo simultáneo): esperá a que termine alguna"
        _active[project_id] = {"mode": mode, "run_id": run_id}
        return None


def _set_run_id(project_id, run_id):
    with _run_lock:
        if project_id in _active:
            _active[project_id]["run_id"] = run_id


def _release(project_id):
    with _run_lock:
        _active.pop(project_id, None)


def _emit_error(exc, project_id=None):
    hub.broadcast(
        {
            "type": "error",
            "run_id": None,
            "seq": hub.next_seq(),
            "ts": None,
            "phase": None,
            "payload": {"role_name": None, "message": str(exc)[:300]},
            "project_id": project_id,
        }
    )


def _start(project_id, mode, fn, run_id=None):
    """Reserva el lugar del workspace y corre `fn` en un hilo. Devuelve el
    motivo del rechazo (str) o `None` si arrancó."""
    error = _reserve(project_id, mode, run_id)
    if error:
        return error

    def target():
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - surface any failure to both dashboards
            _emit_error(exc, project_id)
        finally:
            _release(project_id)

    threading.Thread(target=target, daemon=True).start()
    return None


def start_live(requirement, constitution_id=None, include_deploy=True, project_id=None, resume=None, brain_ref=None):
    def fn():
        from sdlc_agent.core.orchestrator import run_live

        run_live(
            requirement,
            hub,
            base_dir=BASE_DIR,
            constitution_id=constitution_id,
            include_deploy=include_deploy,
            project_id=project_id,
            on_run_id=lambda run_id: _set_run_id(project_id, run_id),
            resume=resume,
            brain_ref=brain_ref,
        )

    return _start(project_id, "live", fn)


def start_replay_file(file_path, speed):
    """Camino legacy: replay por ruta de archivo .jsonl (usa replay.py, sin tocar)."""

    def fn():
        from sdlc_agent.core.replay import run_replay

        run_replay(file_path, hub, speed=speed)

    return _start(None, "replay", fn)


def start_replay_db(run_id, speed, project_id=None):
    """Camino nuevo: replay por run_id desde SQLite (usa replay_db.py). Los
    eventos se reemiten al workspace de quien lo pidió."""

    def fn():
        from sdlc_agent.core.replay_db import run_replay_from_db

        run_replay_from_db(run_id, hub, speed=speed, project_id=project_id)

    return _start(project_id, "replay", fn, run_id=run_id)
