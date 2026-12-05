# Constitution — Agente conversacional (Microsoft Agent Framework)

Perfil para requerimientos que son un agente/asistente con el que se
conversa, construido con Microsoft Agent Framework (paquetes
`agent-framework-core` y `agent-framework-openai` 1.x, sucesor de Semantic
Kernel y AutoGen). Elegilo en "¿Con qué stack?".

- **Stack:** Python 3.11+, Microsoft Agent Framework para el agente
  (`Agent` con instrucciones y herramientas; workflows solo si el
  requerimiento pide varios pasos o varios agentes), FastAPI para la API y
  Pydantic para los modelos. Nada de LangChain/LangGraph, Flask ni Django
  salvo que el requerimiento lo pida.
- **LLM configurable, sin costo por defecto:** el cliente de chat se arma
  desde variables de entorno (`LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`)
  con `OpenAIChatCompletionClient` (Chat Completions, compatible con Groq y
  Ollama): por defecto un
  endpoint gratuito (Groq) o local (Ollama); Azure OpenAI solo cambiando
  variables. Nunca hardcodear API keys: `.env.example` con las variables
  vacías.
- **Arquitectura en capas (puertos y adaptadores):**
  - `agent/` — el agente y sus herramientas (funciones con type hints y
    docstring). El import de `agent_framework` vive solo acá.
  - `api/` — FastAPI: `POST /chat` (`{session_id, message}` → respuesta) y
    `POST /chat/stream` (SSE, token a token), más `GET /health`.
  - `ui/index.html` — interfaz visual de chat en HTML/CSS/JS vanilla (un solo
    archivo, sin build), servida por FastAPI en `/`: historial de mensajes,
    caja de texto, indicador de "pensando" y manejo visible de errores.
  - La API depende de un protocolo `AgentRunner` (`run(session_id,
    message)` / `stream(...)`) inyectado con `Depends`: los tests usan un
    runner falso y no necesitan el framework instalado.
- **Memoria de conversación:** una sesión (`agent.create_session(...)`) por
  `session_id`, guardada en un repositorio en memoria detrás de una interfaz.
- **Observabilidad (obligatoria, opcional de activar):** cada request con
  un `request_id` en logs estructurados (JSON) con latencia y modelo usado.
  Trazas con OpenTelemetry (el framework las emite de forma nativa,
  `agent_framework.observability.configure_otel_providers()`): exportar por
  OTLP si está `OTEL_EXPORTER_OTLP_ENDPOINT` (ej. Langfuse, Jaeger, Azure
  Monitor); sin esa variable el agente corre igual.
  Documentar en ARCHITECTURE.md qué se traza.
- **Guardrails del agente:** instrucciones con el alcance del agente y qué
  NO debe responder; validar el largo del mensaje de entrada; nunca
  devolver un stack trace al cliente (`HTTPException` con mensaje claro).
- **Calidad:** tests con `TestClient` y el runner falso (sin red, sin API
  key y sin importar `agent_framework`): camino feliz de `/chat`, error de
  entrada inválida y al menos un test de una herramienta del agente.
- **Cómo correrlo:** README corto con `pip install -r requirements.txt` y
  `uvicorn api.main:app --reload`, y la URL del chat visual.
- **Trazabilidad:** decisiones (herramientas, memoria, cliente de LLM,
  observabilidad) como ADRs cortos en ARCHITECTURE.md.
