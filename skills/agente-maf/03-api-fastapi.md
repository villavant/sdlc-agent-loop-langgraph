---
nombre: API FastAPI async con streaming y OpenTelemetry
roles: developer, qa_security
resumen: endpoints async /chat y /chat/stream (SSE) sobre el AgentRunner inyectado, middleware con request_id y latencia en JSON, configure_otel_providers() solo si hay OTEL_EXPORTER_OTLP_ENDPOINT.
---
```python
# api/main.py
import json, logging, os, time, uuid
from functools import lru_cache
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("agente")
app = FastAPI(title="Agente conversacional")

if os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
    # trazas nativas del framework (agente, LLM, herramientas) por OTLP
    from agent_framework.observability import configure_otel_providers
    configure_otel_providers(service_name="agente-conversacional")


class ChatIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=2000)


class ChatOut(BaseModel):
    reply: str


@app.middleware("http")
async def request_log(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    start = time.perf_counter()
    response = await call_next(request)
    log.info(json.dumps({"request_id": rid, "path": request.url.path, "status": response.status_code,
                         "ms": round((time.perf_counter() - start) * 1000), "model": os.environ.get("LLM_MODEL")}))
    response.headers["x-request-id"] = rid
    return response


@lru_cache
def get_runner():
    from agent.runner import MafRunner
    from agent.tools import TOOLS
    return MafRunner(tools=TOOLS)


@app.post("/chat", response_model=ChatOut)
async def chat(body: ChatIn, runner=Depends(get_runner)):
    try:
        return ChatOut(reply=await runner.run(body.session_id, body.message))
    except Exception:
        log.exception("fallo del agente")
        raise HTTPException(status_code=502, detail="El asistente no pudo responder. Probá de nuevo.")


@app.post("/chat/stream")
async def chat_stream(body: ChatIn, runner=Depends(get_runner)):
    async def events():
        try:
            async for token in runner.stream(body.session_id, body.message):
                yield f"data: {json.dumps({'token': token})}\n\n"
            yield 'data: {"done": true}\n\n'
        except Exception:
            log.exception("fallo del agente (stream)")
            yield f"data: {json.dumps({'error': 'El asistente no pudo responder.'})}\n\n"
    return StreamingResponse(events(), media_type="text/event-stream")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def ui():
    return FileResponse(Path(__file__).resolve().parent.parent / "ui" / "index.html")
```
