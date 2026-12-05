---
nombre: Estructura del proyecto
roles: architect, tech_lead, developer
resumen: carpetas agent/ api/ ui/ tests/ con __init__.py; la API depende de un protocolo AgentRunner y agent_framework solo se importa en agent/.
---
```
agent/__init__.py
agent/runner.py       # protocolo AgentRunner + MafRunner (el único que importa agent_framework)
agent/tools.py        # herramientas: funciones con type hints y docstring
api/__init__.py
api/main.py           # FastAPI: /chat, /chat/stream, /health y la UI en /
ui/index.html         # chat visual, un solo archivo
tests/test_api.py     # API con un runner falso (sin agent_framework)
tests/test_tools.py   # herramientas como funciones puras
requirements.txt      # agent-framework-core, agent-framework-openai, fastapi, uvicorn
.env.example  README.md
```
- `api/main.py` importa `agent.runner` **dentro** de `get_runner()`: los tests
  reemplazan esa dependencia y no necesitan el framework instalado ni red.
- Entregá `__init__.py` (vacío) en cada paquete.
