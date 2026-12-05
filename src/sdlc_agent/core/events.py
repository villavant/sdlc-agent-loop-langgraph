"""Esquema de eventos y hub pub/sub para el demo multi-agente de SDLC.

El log de eventos de una corrida se persiste en SQLite (`app/db.py`), no en
un archivo JSONL — así se puede listar/consultar corridas pasadas desde la
API sin tener que releer y parsear archivos. Las grabaciones .jsonl viejas
(anteriores a esta migración) siguen en `recordings/` sin tocar y se
importan una única vez a la base (ver `import_recordings.py`).
"""

import json
import queue
import threading
from datetime import datetime, timezone

from sdlc_agent.storage.db import DB_PATH, apply_event_to_run, backend, connect


class Hub:
    """Pub/sub thread-safe: reparte cada evento a todos los suscriptores activos."""

    def __init__(self):
        self._lock = threading.Lock()
        self._subscribers = []
        self._seq = 0

    def subscribe(self):
        q = queue.Queue()
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def next_seq(self):
        with self._lock:
            self._seq += 1
            return self._seq

    def broadcast(self, event):
        with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            q.put_nowait(event)


def make_event(event_type, run_id, seq, phase, payload):
    return {
        "type": event_type,
        "run_id": run_id,
        "seq": seq,
        "ts": datetime.now(timezone.utc).isoformat(),
        "phase": phase,
        "payload": payload,
    }


class Recorder:
    """Emite un evento al Hub y lo agrega al log de eventos en SQLite.

    Grabar es un subproducto automático de correr en vivo: no existe un "modo
    grabación" separado. `replay.py`/`replay_db.py` nunca instancian esta clase.
    """

    def __init__(self, hub, run_id, db_path=DB_PATH, project_id=None):
        self.hub = hub
        self.run_id = run_id
        # workspace de la corrida: viaja en cada evento al Hub para que el SSE
        # le mande a cada grupo solo lo suyo (no se guarda en la tabla events).
        self.project_id = project_id
        self._conn = connect(db_path)
        if backend() == "sqlite":
            # varias corridas en paralelo escriben sobre la misma base
            self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute(
            "INSERT INTO runs (run_id, created_at, mode, status, project_id) VALUES (?, ?, 'live', 'running', ?)",
            (run_id, datetime.now(timezone.utc).isoformat(), project_id),
        )
        self._conn.commit()
        self._listeners = []

    def add_listener(self, fn):
        """Registra `fn(event)`, que se llama después de emitir cada evento
        (p. ej. `atlassian_sync` reacciona a REQUIREMENTS.md sin tocar el grafo).
        Un listener que falla no interrumpe la corrida."""
        self._listeners.append(fn)

    def emit(self, event_type, phase, payload):
        seq = self.hub.next_seq()
        event = make_event(event_type, self.run_id, seq, phase, payload)
        self._conn.execute(
            "INSERT INTO events (run_id, seq, type, ts, phase, payload) VALUES (?, ?, ?, ?, ?, ?)",
            (self.run_id, seq, event_type, event["ts"], phase, json.dumps(payload, ensure_ascii=False)),
        )
        apply_event_to_run(self._conn, self.run_id, event_type, payload)
        self._conn.commit()
        self.hub.broadcast({**event, "project_id": self.project_id})
        for listener in list(self._listeners):
            try:
                listener(event)
            except Exception:  # noqa: BLE001
                pass
        return event

    def close(self):
        self._conn.close()
