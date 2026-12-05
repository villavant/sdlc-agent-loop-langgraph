"""Importa `recordings/*.jsonl` (formato pre-migración) a SQLite, una sola
vez. Idempotente: una corrida ya importada (run_id ya presente en `runs`) se
salta. No borra ni modifica los .jsonl originales — quedan en disco como
antes.

Se corre automáticamente en el primer arranque de la app (ver
`app/main.py`), y también se puede correr a mano:

    python3 import_recordings.py
"""

import json
import os
import sys

from sdlc_agent import paths
from sdlc_agent.storage.db import DB_PATH, apply_event_to_run, connect, init_db

RECORDINGS_DIR = paths.RECORDINGS_DIR


def import_all(recordings_dir=RECORDINGS_DIR, db_path=DB_PATH):
    init_db(db_path)
    conn = connect(db_path)
    imported = 0
    try:
        if not os.path.isdir(recordings_dir):
            return imported
        for name in sorted(os.listdir(recordings_dir)):
            if not name.endswith(".jsonl"):
                continue
            run_id = name[: -len(".jsonl")]
            if conn.execute("SELECT 1 FROM runs WHERE run_id=?", (run_id,)).fetchone():
                continue

            path = os.path.join(recordings_dir, name)
            with open(path, encoding="utf-8") as f:
                events = [json.loads(line) for line in f if line.strip()]
            if not events:
                continue

            conn.execute(
                "INSERT INTO runs (run_id, created_at, mode, status) VALUES (?, ?, 'live', 'running')",
                (run_id, events[0]["ts"]),
            )
            for event in events:
                conn.execute(
                    "INSERT INTO events (run_id, seq, type, ts, phase, payload) VALUES (?,?,?,?,?,?)",
                    (
                        run_id,
                        event["seq"],
                        event["type"],
                        event["ts"],
                        event.get("phase"),
                        json.dumps(event["payload"], ensure_ascii=False),
                    ),
                )
                apply_event_to_run(conn, run_id, event["type"], event["payload"])
            conn.commit()
            imported += 1
    finally:
        conn.close()
    return imported


if __name__ == "__main__":
    count = import_all()
    print(f"[import_recordings] {count} corrida(s) importada(s) a {DB_PATH}", file=sys.stderr)
