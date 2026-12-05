"""Bridge SSE compartido por la ruta legacy (`/events`) y la nueva (`/api/events`)
— ambas transmiten el mismo Hub en memoria (`app/state.py`), así que un run
en curso se ve igual desde cualquiera de los dos dashboards.
"""

import asyncio
import json
import queue

from fastapi.responses import StreamingResponse

from sdlc_agent.api import state


def event_stream_response(project_id=None):
    """`project_id` filtra el stream a un workspace. Sin él llegan solo los
    eventos de corridas sin workspace (lo que ve el dashboard legacy)."""
    q = state.hub.subscribe()

    async def gen():
        try:
            while True:
                try:
                    event = await asyncio.to_thread(q.get, True, 15)
                    if event.get("project_id") != project_id:
                        continue
                    yield f"data: {json.dumps(event)}\n\n"
                except queue.Empty:
                    yield ": keep-alive\n\n"
        finally:
            state.hub.unsubscribe(q)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        # X-Accel-Buffering: que un túnel/proxy no retenga el stream
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )
