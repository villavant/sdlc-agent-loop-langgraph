---
nombre: Estructura del proyecto
roles: architect, tech_lead, developer
resumen: carpetas agent/ api/ ui/ tests/ con __init__.py; la API recibe el agente por Depends(get_agent) y lo importa recién ahí.
---
```
agent/__init__.py
agent/graph.py        # StateGraph + adaptador LangGraphAgent (run / stream)
agent/tools.py        # herramientas: funciones puras con docstring
api/__init__.py
api/main.py           # FastAPI: /chat, /chat/stream, /health y la UI en /
ui/index.html         # chat visual, un solo archivo
tests/test_api.py     # API con un agente falso
tests/test_graph.py   # grafo con un LLM falso
requirements.txt  .env.example  README.md
```
- `api/main.py` importa `agent` **dentro** de `get_agent()`: los tests de la API
  reemplazan esa dependencia y no necesitan LLM ni red.
- Entregá `__init__.py` (vacío) en cada paquete: los tests importan
  `api.main` y `agent.graph` desde la raíz.
