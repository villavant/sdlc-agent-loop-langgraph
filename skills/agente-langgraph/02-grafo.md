---
nombre: Grafo LangGraph con memoria por sesión
roles: developer
resumen: StateGraph con add_messages, LLM por init_chat_model desde .env (Groq por defecto), InMemorySaver con thread_id = session_id y un adaptador run/stream.
---
```python
# agent/graph.py
import os
from typing import Annotated, TypedDict

from langchain.chat_models import init_chat_model
from langchain_core.messages import SystemMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

SYSTEM = "Sos el asistente de <dominio>. Solo respondés sobre <alcance>; si te piden otra cosa, decilo con amabilidad."


class State(TypedDict):
    messages: Annotated[list, add_messages]


def build_graph(llm=None):
    llm = llm or init_chat_model(
        os.environ.get("LLM_MODEL", "openai/gpt-oss-120b"),
        model_provider=os.environ.get("LLM_PROVIDER", "groq"),
    )

    def responder(state: State):
        return {"messages": [llm.invoke([SystemMessage(SYSTEM), *state["messages"]])]}

    g = StateGraph(State)
    g.add_node("responder", responder)
    g.add_edge(START, "responder")
    g.add_edge("responder", END)
    return g.compile(checkpointer=InMemorySaver())


class LangGraphAgent:
    def __init__(self, graph, callbacks=None):
        self.graph, self.callbacks = graph, callbacks or []

    def _config(self, session_id):
        return {"configurable": {"thread_id": session_id}, "callbacks": self.callbacks}

    def run(self, session_id, message):
        out = self.graph.invoke({"messages": [("user", message)]}, self._config(session_id))
        return out["messages"][-1].content

    def stream(self, session_id, message):
        for chunk, _meta in self.graph.stream(
            {"messages": [("user", message)]}, self._config(session_id), stream_mode="messages"
        ):
            if chunk.content:
                yield chunk.content
```
- Con herramientas: `llm.bind_tools(TOOLS)`, un nodo `ToolNode(TOOLS)` y el borde
  `tools_condition` (de `langgraph.prebuilt`); cada nodo con nombre propio.
