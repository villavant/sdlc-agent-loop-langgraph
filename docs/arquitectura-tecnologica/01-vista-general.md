# 1. Vista general

La demo es **un solo proceso Python** (FastAPI + Uvicorn) que sirve el dashboard,
expone la API y corre el pipeline de agentes en un hilo aparte. No hay
contenedores, colas ni bases externas: todo lo persistente es SQLite y archivos
locales. Lo único que sale a la red es la llamada al proveedor de LLM (y
Langfuse/LangSmith si se activan); con Ollama, ni eso.

## Diagrama de capas

```mermaid
flowchart TB
    subgraph Navegador["🖥️ Navegador"]
        React["Dashboard React<br/>React 18 · Vite · Tailwind · Radix<br/>three.js (grafo 3D)"]
        Legacy["Dashboard legacy<br/>dashboard.html (sin build)"]
    end

    subgraph Proceso["🐍 Proceso Python — python3 server.py"]
        direction TB
        API["FastAPI + Uvicorn<br/>api/main.py · api/routers/*"]
        SSE["Bridge SSE<br/>api/sse.py"]
        Hub["Hub pub/sub en memoria<br/>events.py"]

        subgraph Hilo["Hilo de la corrida"]
            Orq["Orquestador<br/>orchestrator.py"]
            LG["LangGraph StateGraph<br/>graph.py"]
            Roles["6 roles / system prompts<br/>roles.py"]
            GR["Guardrails<br/>guardrails/"]
            HN["Harness: gateway, sandbox,<br/>aprobación — harness/"]
            LLMmod["Capa LLM — LangChain<br/>llm/factory.py"]
        end

        KG["Grafo de conocimiento<br/>knowledge/ · networkx"]
    end

    subgraph Almacen["💾 Almacenamiento local"]
        DB[("SQLite<br/>data/app.db")]
        ART[/"artifacts/&lt;run_id&gt;/"/]
        VAULT[/"vault/ (markdown)"/]
        CONST[/"constitutions/*.md"/]
    end

    subgraph Externos["☁️ Servicios externos (opcionales según config)"]
        Prov["Proveedor LLM<br/>Groq · OpenAI · Anthropic · Gemini"]
        Oll["Ollama local<br/>localhost:11434"]
        Obs["Langfuse / LangSmith"]
    end

    React -- "REST /api/*" --> API
    Legacy -- "REST sin prefijo" --> API
    React -. "EventSource /api/events" .-> SSE
    Legacy -. "EventSource /events" .-> SSE
    API -- "inicia hilo" --> Orq
    Orq --> LG
    LG --> Roles
    LG --> GR
    LG --> HN
    LG --> LLMmod
    LG -- "contexto de workspace" --> KG
    Orq -- "Recorder.emit()" --> Hub
    Orq -- "Recorder.emit()" --> DB
    Hub --> SSE
    HN -- "write_file" --> ART
    Orq -- "ingest_run" --> KG
    KG <--> VAULT
    Orq -- "lee perfil" --> CONST
    API -- "historial, proyectos,<br/>LLM por rol" --> DB
    API -- "grafo / diccionario" --> KG
    LLMmod --> Prov
    LLMmod --> Oll
    LLMmod -. "callbacks" .-> Obs
```

## Responsabilidad de cada pieza

| Pieza | Tecnología | Responsabilidad |
|---|---|---|
| `server.py` | Uvicorn | Único comando para levantar todo (`python3 server.py`) |
| `api/main.py` | FastAPI | Registra routers y monta `frontend/dist/` en `/` |
| `api/routers/` | FastAPI `APIRouter` | `runs`, `projects`, `llm_config`, `knowledge`, `config`, `legacy` |
| `api/state.py` | `threading` | Hub único + candado "una corrida activa a la vez" |
| `api/sse.py` | `StreamingResponse` | Convierte la cola del Hub en `text/event-stream` con keep-alive |
| `orchestrator.py` | LangGraph | Arma el grafo por corrida, riel de entrada, aprobación, persistencia final, ingesta |
| `graph.py` | LangGraph | Nodos = fases SDD, borde condicional = Review gate, Agent Loop por fase |
| `roles.py` | — | System prompts y reglas de validación de los 6 roles |
| `llm/factory.py` | LangChain | Resolver proveedor/modelo por rol y construir el chat model |
| `events.py` | `queue`, `sqlite3` | `Hub` (pub/sub) y `Recorder` (emite + persiste cada evento) |
| `guardrails/` | regex, NeMo (opcional) | Rieles de entrada y salida |
| `harness/` | `subprocess`, `resource` | Gateway de herramientas, permisos, sandbox de pytest, aprobación humana |
| `knowledge/` | networkx, pypdf | Vault de markdown ↔ grafo de trazabilidad |

## Decisiones de diseño que explican el stack

- **Sin Node para quien asiste al taller.** El frontend se compila antes y
  `frontend/dist/` se commitea; los asistentes solo necesitan Python (los proxies
  corporativos suelen bloquear `registry.npmjs.org`).
- **LangChain/LangGraph se importan de forma diferida**, solo dentro del hilo de
  una corrida en vivo. El modo *replay* (`replay.py`, `replay_db.py`) no los
  necesita: sirve de red de seguridad sin red ni API key.
- **SQLite de la stdlib** en vez de una base externa: cero instalación, y alcanza
  para una corrida a la vez.
- **Agnóstico de proveedor**: ningún módulo importa un SDK de proveedor
  directamente; todo pasa por `init_chat_model` (ver [06](06-llm-y-observabilidad.md)).
