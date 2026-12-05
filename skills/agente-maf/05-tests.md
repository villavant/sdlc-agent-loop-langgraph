---
nombre: Tests sin red ni framework
roles: developer, qa_security
resumen: la API se prueba con app.dependency_overrides[get_runner] = FakeRunner (async); las herramientas como funciones puras. Ningún test importa agent_framework ni llama a un LLM.
---
```python
# tests/test_api.py
from fastapi.testclient import TestClient
from api.main import app, get_runner


class FakeRunner:
    async def run(self, session_id, message):
        return f"eco: {message}"

    async def stream(self, session_id, message):
        for token in ["eco", ": ", message]:
            yield token


def client():
    app.dependency_overrides[get_runner] = lambda: FakeRunner()
    return TestClient(app)


def test_chat_responde():
    r = client().post("/chat", json={"session_id": "s1", "message": "hola"})
    assert r.status_code == 200 and r.json()["reply"] == "eco: hola"


def test_chat_rechaza_mensaje_vacio():
    assert client().post("/chat", json={"session_id": "s1", "message": ""}).status_code == 422


def test_stream_entrega_tokens():
    r = client().post("/chat/stream", json={"session_id": "s1", "message": "hola"})
    assert '"token": "eco"' in r.text and '"done": true' in r.text
```
- `tests/test_tools.py`: cada herramienta de `agent/tools.py` llamada directo
  (camino feliz y un caso inválido); no hace falta el agente para eso.
