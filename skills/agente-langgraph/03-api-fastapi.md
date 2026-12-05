---
nombre: API FastAPI con streaming y observabilidad
roles: developer, qa_security
resumen: /chat y /chat/stream (SSE) con modelos Pydantic, errores como HTTPException sin stack trace, middleware que loguea request_id y latencia en JSON, Langfuse opcional.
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


def _callbacks():
    # Langfuse solo si hay keys; sin ellas el agente corre igual
    if os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"):
        from langfuse.langchain import CallbackHandler
        return [CallbackHandler()]
    return []


@lru_cache
def get_agent():
    from agent.graph import LangGraphAgent, build_graph
    return LangGraphAgent(build_graph(), callbacks=_callbacks())


@app.post("/chat", response_model=ChatOut)
def chat(body: ChatIn, agent=Depends(get_agent)):
    try:
        return ChatOut(reply=agent.run(body.session_id, body.message))
    except Exception:
        log.exception("fallo del agente")
        raise HTTPException(status_code=502, detail="El asistente no pudo responder. Probá de nuevo.")


@app.post("/chat/stream")
def chat_stream(body: ChatIn, agent=Depends(get_agent)):
    def events():
        try:
            for token in agent.stream(body.session_id, body.message):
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
