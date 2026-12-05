"""Reproduce una corrida grabada en SQLite (`app/db.py`) por `run_id`.

Camino nuevo usado por `/api/runs` (React) — no reemplaza `replay.py`, que
sigue leyendo un archivo `.jsonl` por nombre y es lo que usa el dashboard
legacy (`/legacy`, `/start`) y el flag `--mode replay --file ...` de la CLI.
Ambos módulos son intencionalmente independientes y solo importan stdlib
(`storage.db`/`json`/`time`), para no depender de LangChain/LangGraph ni de red
— la misma garantía de "red de seguridad" que ya tenía `replay.py`.
"""

import json
import time
from datetime import datetime, timezone

from sdlc_agent.storage.db import DB_PATH, connect

MAX_GAP_SECONDS = 5.0


def run_replay_from_db(run_id, hub, speed=1.0, db_path=DB_PATH, project_id=None):
    """Lee los eventos de `run_id` desde SQLite y los reemite al Hub,
    respetando (aproximadamente) el ritmo original — mismo comportamiento
    que `replay.run_replay`, pero leyendo de la base en vez de un archivo.

    `project_id` es el workspace de quien pidió el replay (no el de la corrida
    original): los eventos se le reemiten solo a ese workspace.
    """
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT seq, type, ts, phase, payload FROM events WHERE run_id=? ORDER BY seq",
            (run_id,),
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        raise ValueError(f"no hay eventos grabados para run_id={run_id}")

    prev_ts = None
    for seq, type_, ts, phase, payload_json in rows:
        ts_dt = datetime.fromisoformat(ts)
        if prev_ts is not None:
            delta = (ts_dt - prev_ts).total_seconds() / max(speed, 0.01)
            if delta > 0:
                time.sleep(min(delta, MAX_GAP_SECONDS))
        prev_ts = ts_dt

        hub.broadcast(
            {
                "type": type_,
                "run_id": run_id,
                "seq": seq,
                "ts": datetime.now(timezone.utc).isoformat(),
                "phase": phase,
                "payload": json.loads(payload_json),
                "project_id": project_id,
            }
        )
