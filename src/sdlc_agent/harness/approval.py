"""Pausas humanas del pipeline: aprobación antes de Deploy e intervención
cuando el Review gate bloquea sin converger.

La corrida (un hilo del servidor) queda esperando en `Entry.wait`; el
dashboard responde vía `POST /api/runs/{run_id}/approval` o
`/intervention`, que llaman a `REGISTRY.resolve`. Sin respuesta en el tiempo
de espera: el Deploy se rechaza y la intervención corta la corrida (ante la
duda, no se avanza).

La configuración sale de `integration_settings` (panel "Humano en el loop" de
la ruedita > .env > default).
"""

import threading

from sdlc_agent.config import integration_settings as settings


def timeout_seconds():
    try:
        return max(1, int(float(settings.value("APPROVAL_TIMEOUT_SECONDS") or 900)))
    except ValueError:
        return 900


def enabled():
    """Aprobación humana antes de Deploy."""
    return settings.value("REQUIRE_APPROVAL").lower() in ("1", "true", "on", "yes")


def intervention_enabled():
    """Pausa para intervenir cuando el Review gate bloquea sin converger."""
    return settings.is_on("HUMAN_ON_BLOCK")


class Entry:
    def __init__(self, kind="approval", meta=None):
        self._event = threading.Event()
        self.kind = kind  # "approval" (Deploy) | "intervention" (Review gate)
        self.meta = meta or {}
        self.value = None

    def wait(self, timeout=None):
        """Devuelve lo que respondió la persona, o `None` si venció el tiempo."""
        self._event.wait(timeout_seconds() if timeout is None else timeout)
        return self.value

    @property
    def approved(self):
        return bool(self.value)


class Registry:
    def __init__(self):
        self._lock = threading.Lock()
        self._entries = {}

    def open(self, run_id, kind="approval", meta=None):
        with self._lock:
            self._entries[run_id] = Entry(kind, meta)
            return self._entries[run_id]

    def get(self, run_id):
        with self._lock:
            entry = self._entries.get(run_id)
        return None if entry is None or entry._event.is_set() else entry

    def resolve(self, run_id, value, kind="approval"):
        """`value`: `bool` para la aprobación de Deploy, `dict` para la intervención."""
        entry = self.get(run_id)
        if entry is None or entry.kind != kind:
            return False
        entry.value = value
        entry._event.set()
        return True

    def pending(self):
        with self._lock:
            return [rid for rid, e in self._entries.items() if not e._event.is_set()]

    def close(self, run_id):
        with self._lock:
            self._entries.pop(run_id, None)


REGISTRY = Registry()


def ask(recorder, phase, reason, **extra):
    """Pausa la corrida de `recorder` hasta que una persona apruebe o rechace
    (o venza el tiempo: cuenta como rechazo). Emite `approval_required` /
    `approval_result`, que es lo que el dashboard ya sabe mostrar y responder
    con `POST /api/runs/{run_id}/approval`."""
    entry = REGISTRY.open(recorder.run_id, "approval")
    recorder.emit("approval_required", phase, {"reason": reason, "timeout_seconds": timeout_seconds(), **extra})
    approved = bool(entry.wait())
    REGISTRY.close(recorder.run_id)
    recorder.emit("approval_result", phase, {"approved": approved, **extra})
    return approved
