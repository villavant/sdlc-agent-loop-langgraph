# Constitution — Agente conversacional (LangGraph)

Perfil para requerimientos que son un agente/asistente con el que se
conversa (ej. "un asistente que responda dudas de tarjetas", "un agente que
consulte el estado de una solicitud"). Elegilo en "¿Con qué stack?".

- **Stack:** Python 3.11+, LangGraph para el agente (un `StateGraph`
  explícito: nodos y bordes con nombre, nada de cadenas opacas), FastAPI
  para la API y Pydantic para los modelos. Nada de Flask/Django ni otros
  frameworks de agentes salvo que el requerimiento lo pida.
- **LLM configurable, sin costo por defecto:** el modelo se elige con
  variables de entorno (`LLM_PROVIDER`, `LLM_MODEL`) vía
  `langchain.chat_models.init_chat_model`; por defecto un proveedor gratuito
  (Groq) o local (Ollama). Nunca hardcodear API keys: `.env.example` con las
  variables vacías.
- **Arquitectura en capas (puertos y adaptadores):**
  - `agent/` — el grafo LangGraph y sus herramientas (tools como funciones
    puras con docstring).
  - `api/` — FastAPI: `POST /chat` (`{session_id, message}` → respuesta) y
    `POST /chat/stream` (SSE, token a token), más `GET /health`.
  - `ui/index.html` — interfaz visual de chat en HTML/CSS/JS vanilla (un solo
    archivo, sin build), servida por FastAPI en `/`: historial de mensajes,
    caja de texto, indicador de "pensando" y manejo visible de errores.
  - La API recibe el agente por inyección (`get_agent()` como dependencia):
    así los tests usan un agente falso.
- **Memoria de conversación:** por `session_id` con el checkpointer de
  LangGraph (`InMemorySaver`); nada de estado global mutable.
- **Observabilidad (obligatoria, opcional de activar):** cada request con
  un `request_id` en logs estructurados (JSON) con latencia y modelo usado.
  Trazas LLM con Langfuse (`CallbackHandler`) si están `LANGFUSE_*`, o
  LangSmith si `LANGSMITH_TRACING=true`; sin esas variables el agente
  corre igual. Documentar en ARCHITECTURE.md qué se traza.
- **Guardrails del agente:** un system prompt con el alcance del agente y
  qué NO debe responder; validar el largo del mensaje de entrada; nunca
  devolver un stack trace al cliente (`HTTPException` con mensaje claro).
- **Calidad:** tests con `TestClient` y un LLM falso (sin red ni API key):
  camino feliz de `/chat`, error de entrada inválida y al menos un test del
  grafo (que un nodo/herramienta haga lo esperado).
- **Cómo correrlo:** README corto con `pip install -r requirements.txt` y
  `uvicorn api.main:app --reload`, y la URL del chat visual.
- **Trazabilidad:** decisiones (nodos del grafo, herramientas, memoria,
  observabilidad) como ADRs cortos en ARCHITECTURE.md.
