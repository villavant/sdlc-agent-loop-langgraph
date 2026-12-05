# 3. Flujo de una corrida

## 3.1 Secuencia completa (modo Live)

```mermaid
sequenceDiagram
    autonumber
    actor U as Usuario
    participant FE as Dashboard React
    participant API as FastAPI
    participant ST as api/state.py
    participant OR as Orquestador (hilo)
    participant LG as LangGraph
    participant LLM as Proveedor LLM
    participant REC as Recorder
    participant DB as SQLite
    participant HUB as Hub

    FE->>API: GET /api/events (EventSource, queda abierto)
    API->>HUB: subscribe()

    U->>FE: escribe requerimiento + "Iniciar"
    FE->>API: POST /api/runs {mode:"live", requirement, constitution_id, project_id}
    API->>ST: ¿hay corrida activa?
    alt ya hay una
        API-->>FE: 409
    else libre
        ST->>OR: start_live() en un hilo nuevo
        API-->>FE: 202 Accepted
    end

    OR->>OR: guardrail de entrada (inyección, PII)
    OR->>OR: get_llm(rol) ×6, constitution, workspace
    OR->>REC: emit("run_start")
    REC->>DB: INSERT events + UPDATE runs
    REC->>HUB: broadcast
    HUB-->>FE: data: {...} (SSE)

    OR->>LG: graph.invoke(initial_state)
    loop cada fase (specify → … → review ↺ implement)
        LG->>REC: phase_start
        LG->>LLM: stream(system_prompt, contexto)
        LLM-->>LG: chunks
        LG->>REC: message_delta (por chunk)
        REC-->>FE: SSE en vivo
        LG->>REC: artifact_created · review_gate · context_quality …
    end

    opt REQUIRE_APPROVAL=1
        LG-->>OR: __interrupt__
        OR->>REC: approval_required
        U->>FE: Aprobar / Rechazar
        FE->>API: POST /api/runs/{id}/approval
        API->>OR: REGISTRY.resolve()
        OR->>LG: invoke(Command(resume=approved))
    end

    OR->>OR: Gateway.write_file → artifacts/<run_id>/
    OR->>OR: knowledge.ingest_run → vault/
    OR->>REC: kg_updated · run_complete
    REC-->>FE: SSE
```

## 3.2 Un evento, dos destinos

Todo lo que pasa en la corrida sale por `Recorder.emit()`. Grabar no es un modo
aparte: es un subproducto automático de correr en vivo.

```mermaid
flowchart LR
    G["graph.py / orchestrator.py /<br/>harness Gateway"] -- "emit(type, phase, payload)" --> R["Recorder"]
    R -- "INSERT + apply_event_to_run" --> DB[("SQLite<br/>runs · events")]
    R -- "broadcast" --> H["Hub<br/>(queue por suscriptor)"]
    H --> S1["/api/events → React"]
    H --> S2["/events → legacy"]

    DB -- "replay_db.py<br/>(sin LangChain)" --> H
    J[/"recordings/*.jsonl<br/>(formato viejo)"/] -- "replay.py" --> H
    J -- "import_recordings.py<br/>(1 vez al arrancar)" --> DB
```

Formato de cada evento:

```json
{ "type": "message_delta", "run_id": "20260923-031853-una-calculadora",
  "seq": 42, "ts": "2026-09-23T03:19:02Z", "phase": "implement",
  "payload": { "text": "def suma(a, b):" } }
```

Tipos de evento principales: `run_start`, `phase_start`, `message_delta`,
`context_window`, `usage`, `validation_failed`, `retry`, `guardrail_triggered`, `tool_call`,
`permission_denied`, `artifact_created`, `review_gate`, `loop_back`,
`context_quality`, `approval_required`, `approval_result`, `run_blocked`,
`phase_failed`, `kg_updated`, `run_complete`, `run_failed`, `error`, y los
de integraciones (`github_publish`, `atlassian_sync`, `confluence_page`).

`context_window` se emite **antes de cada llamada al LLM** (una por intento) con
las piezas del contexto: `{kind, label, mode (full|digest), chars, tokens_est,
text}`, más el tamaño del system prompt, el presupuesto y el límite de salida.
El texto de cada pieza se recorta a 20.000 caracteres para no inflar el log.

## 3.3 Modelo de datos (SQLite)

```mermaid
erDiagram
    runs ||--o{ events : "tiene"
    projects ||--o{ runs : "agrupa"
    runs {
        TEXT run_id PK
        TEXT created_at
        TEXT mode "live | replay"
        TEXT requirement
        TEXT provider
        TEXT model
        TEXT status "running | complete | blocked | failed"
        INTEGER blocked
        INTEGER artifact_count
        REAL elapsed_seconds
        TEXT artifacts_dir
        TEXT project_id FK
    }
    events {
        INTEGER id PK
        TEXT run_id FK
        INTEGER seq
        TEXT type
        TEXT ts
        TEXT phase
        TEXT payload "JSON"
    }
    projects {
        TEXT id PK
        TEXT name
        TEXT active_roles "JSON"
        TEXT created_at
    }
    llm_role_config {
        TEXT role_id PK
        TEXT provider
        TEXT model
        TEXT updated_at
    }
```

## 3.4 API REST

| Método | Ruta | Uso |
|---|---|---|
| `POST` | `/api/runs` | Inicia corrida `live` o `replay` (202; 409 si ya hay una) |
| `GET` | `/api/runs` · `/api/runs/{id}` · `/api/runs/{id}/events` | Historial y detalle |
| `GET` | `/api/runs/{id}/artifacts[/{path}]` | Artefactos generados |
| `POST` | `/api/runs/{id}/approval` | Aprobación humana de Deploy |
| `GET` | `/api/events` | Stream SSE |
| `GET/POST/PUT` | `/api/projects[/{id}]` | Workspaces y roles activos |
| `GET/PUT` | `/api/llm-config[/{role_id}]` | LLM por rol |
| `GET` | `/api/knowledge/graph` · `/dictionary` · `/page/{id}` | Grafo de conocimiento |
| `GET` | `/api/config` · `/api/graph` · `/api/constitutions` · `/api/health` | Config, Mermaid del grafo, perfiles |

Las rutas sin prefijo (`/start`, `/events`, `/config`, …) son las del dashboard legacy.

## 3.5 Frontend: cómo consume los eventos

```mermaid
flowchart LR
    ES["EventSource<br/>api.js"] --> H["useLiveRun()"]
    H --> RD["runReducer<br/>(state/runReducer.js)"]
    RD --> C1["ChatPane<br/>texto en streaming"]
    RD --> C2["SddProgressTrack<br/>fase actual"]
    RD --> C3["AgentLoopDiagram<br/>+ LoopBanner / BlockedBanner"]
    RD --> C4["HarnessPanel<br/>tools, guardrails, aprobación"]
    RD --> C5["ArtifactsList"]
```
