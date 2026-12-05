# 6. LLM y observabilidad

## 6.1 Capa agnóstica de proveedor

`llm/factory.py` es el **único** punto que decide con qué proveedor se habla. Ningún otro
módulo importa `openai`, `anthropic` ni `groq`: todos usan la interfaz estándar
de LangChain (`BaseChatModel.stream(...)`). Cambiar de proveedor es editar `.env`.

```mermaid
flowchart LR
    G["graph.py<br/>llm.stream(messages)"] --> BCM["BaseChatModel<br/>(interfaz LangChain)"]
    BCM --> ICM["init_chat_model(model,<br/>model_provider=…)"]
    ICM --> O["langchain-openai<br/>OPENAI_API_KEY"]
    ICM --> A["langchain-anthropic<br/>ANTHROPIC_API_KEY"]
    ICM --> Q["langchain-groq<br/>GROQ_API_KEY"]
    ICM --> GG["langchain-google-genai<br/>GOOGLE_API_KEY"]
    ICM --> OL["langchain-ollama<br/>sin key · localhost:11434"]
```

Por defecto: `LLM_PROVIDER=groq`, `LLM_MAX_TOKENS=4096`. Para laptops con firewall
corporativo, Ollama corre 100 % local.

## 6.2 LLM por rol

Cada uno de los 6 roles puede usar un proveedor/modelo distinto. `get_llm(role_id)`
se llama una vez por corrida y por rol, y `resolve_role_model` decide en este orden:

```mermaid
flowchart TD
    S(["get_llm(role_id)"]) --> A{"¿Override en SQLite?<br/>tabla llm_role_config<br/>(tab Configuración del dashboard)"}
    A -- sí --> R(["usar ese provider/model"])
    A -- no --> B{"¿LLM_PROVIDER_&lt;ROL&gt; y<br/>LLM_MODEL_&lt;ROL&gt; en .env?"}
    B -- sí --> R
    B -- no --> C(["LLM_PROVIDER / LLM_MODEL<br/>globales"])
    R --> K{"¿Falta la API key<br/>del proveedor?"}
    C --> K
    K -- sí --> E(["MissingApiKeyError<br/>→ run_failed antes de empezar"])
    K -- no --> OK(["init_chat_model(...)"])
```

## 6.3 Observabilidad

Tres niveles, de siempre-activo a opcional:

```mermaid
flowchart LR
    subgraph Siempre["Siempre activo (local)"]
        EV["Eventos en SQLite + SSE<br/>usage · context_quality ·<br/>tool_call · guardrail_triggered"]
        DASH["Dashboard<br/>chat, progreso SDD, panel harness"]
        EV --> DASH
    end
    subgraph Opt["Opcional (variables en .env)"]
        LS["LangSmith<br/>LANGSMITH_TRACING=true<br/>(LangChain lo detecta solo)"]
        LF["Langfuse v3<br/>LANGFUSE_PUBLIC_KEY / SECRET_KEY<br/>CallbackHandler en cada llamada"]
    end
    G["graph.py"] --> EV
    G -. "callbacks" .-> LF
    G -. "auto" .-> LS
    G -. "span phase.&lt;nodo&gt; +<br/>scores context_quality.*" .-> LF
```

- **Langfuse**: cada fase abre un span `phase.<nodo>` que envuelve todos los
  reintentos, y al final se suben los scores de calidad de contexto
  (`budget`, `redundancy`, `convergence`, `consistency`).
- **Evals**: `pytest evals/` y `python -m evals.run` (con `--langfuse` para subir
  scores) corren sin LLM ni red.
