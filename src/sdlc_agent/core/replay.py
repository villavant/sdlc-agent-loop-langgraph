"""Reproduce una grabación .jsonl respetando (aproximadamente) el ritmo original,
sin importar `anthropic` — funciona sin red ni API key, como red de seguridad
para la charla si falla la conexión en vivo.
"""

import json
import time
from datetime import datetime, timezone

MAX_GAP_SECONDS = 5.0


def run_replay(file_path, hub, speed=1.0):
    """Lee `file_path` (jsonl) y reemite cada evento al Hub, con el `ts`
    reescrito al momento actual. El resto del evento queda byte-idéntico a lo
    grabado — es lo que hace que el dashboard no necesite saber si el evento
    vino de una llamada real o de una grabación.
    """
    with open(file_path, "r", encoding="utf-8") as f:
        events = [json.loads(line) for line in f if line.strip()]

    prev_ts = None
    for event in events:
        ts = datetime.fromisoformat(event["ts"])
        if prev_ts is not None:
            delta = (ts - prev_ts).total_seconds() / max(speed, 0.01)
            if delta > 0:
                time.sleep(min(delta, MAX_GAP_SECONDS))
        prev_ts = ts

        event = dict(event, ts=datetime.now(timezone.utc).isoformat())
        hub.broadcast(event)
