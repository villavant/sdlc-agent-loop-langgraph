---
nombre: Tests sin red ni API key
roles: developer, qa_security
resumen: la API se prueba con app.dependency_overrides[get_agent] = FakeAgent; el grafo con GenericFakeChatModel de langchain_core. Nunca un LLM real en tests.
---
```python
# tests/test_api.py
from fastapi.testclient import TestClient
from api.main import app, get_agent


class FakeAgent:
    def run(self, session_id, message):
        return f"eco: {message}"

    def stream(self, session_id, message):
        yield from ["eco", ": ", message]


def client():
    app.dependency_overrides[get_agent] = lambda: FakeAgent()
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
```python
# tests/test_graph.py
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from agent.graph import LangGraphAgent, build_graph


def test_grafo_responde_y_recuerda_la_sesion():
    llm = GenericFakeChatModel(messages=iter([AIMessage("hola!"), AIMessage("sigo acá")]))
    agent = LangGraphAgent(build_graph(llm))
    assert agent.run("s1", "hola") == "hola!"
    assert agent.run("s1", "¿seguís?") == "sigo acá"
```
