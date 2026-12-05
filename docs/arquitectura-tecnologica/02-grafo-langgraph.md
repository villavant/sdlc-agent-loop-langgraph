# 2. Grafo LangGraph y Agent Loop

El corazón de la demo es un `StateGraph` de **LangGraph** (`graph.py::build_graph`).
Cada nodo es una fase de Spec-Driven Development ejecutada por un rol, y el único
borde condicional es el **Review gate**.

## 2.1 El grafo completo (Agent Loop "macro")

```mermaid
flowchart LR
    S((START)) --> specify
    specify["specify<br/>Product Owner<br/>→ REQUIREMENTS.md"] --> plan
    plan["plan<br/>Arquitecto/a<br/>→ ARCHITECTURE.md"] --> tasks
    tasks["tasks<br/>Tech Lead<br/>→ TASKS.md"] --> implement
    implement["implement<br/>Developer<br/>→ código + tests"] --> review
    review{"review<br/>QA & Seguridad<br/>REVIEW_GATE"}

    review -- "PASA" --> approval
    review -- "BLOQUEA<br/>ciclos &lt; 2" --> implement
    review -- "BLOQUEA<br/>ciclos = 2" --> intervene{"intervene<br/>interrupt()<br/>humano en el loop"}
    intervene -- "reintentar con indicación<br/>(+1 ciclo, máx. 2)" --> implement
    intervene -- "aceptar el riesgo<br/>(override auditado)" --> approval
    intervene -- "cortar / timeout" --> blocked["blocked<br/>🚫 loop no convergió"]

    approval{"approval<br/>interrupt()<br/>persona aprueba"} -- "sí" --> deploy
    approval -- "no / timeout" --> rejected["rejected"]
    deploy["deploy<br/>DevOps<br/>→ DEPLOYMENT.md (simulado)"] --> E((END))
    blocked --> E
    rejected --> E

    classDef opt stroke-dasharray: 5 5
    class plan,tasks,deploy,approval,rejected,intervene opt
```

Los nodos con borde punteado son **opcionales** y el grafo se arma distinto según
la configuración de la corrida:

| Condición | Efecto en el grafo |
|---|---|
| Workspace sin Architect / Tech Lead | Se saltan `plan` / `tasks`; la cadena empalma directo a `implement` |
| `include_deploy=false` o workspace sin DevOps | No existe `deploy`; `review --PASA--> END` |
| `REQUIRE_APPROVAL=1` (y hay deploy) | Se agregan `approval` y `rejected`; el grafo se compila con `InMemorySaver` para poder pausar con `interrupt()` y reanudar con `Command(resume=...)` |
| `HUMAN_ON_BLOCK=1` (default) | Se agrega `intervene`: al agotar los ciclos, la corrida se pausa con `interrupt()` y una persona reintenta con una indicación, acepta el riesgo o corta. Sin él, `review` va directo a `blocked` |
| Siempre | `specify`, `implement`, `review` y `blocked` existen: el Review gate es obligatorio |

## 2.2 Estado compartido (`SDLCState`)

LangGraph trata cada clave del `TypedDict` como un canal propio, así un nodo
puede devolver solo lo que cambió.

```mermaid
classDiagram
    class SDLCState {
        requirement: str
        constitution: str
        constitution_id: str
        artifacts: dict  «path → contenido»
        review_gate: PASA | BLOQUEA
        review_cycles: int
        qa_feedback: str
        last_role: str
        test_report: str
        approved: bool
        context_char_history: list
        project_id: str
    }
```

## 2.3 El Agent Loop dentro de cada fase ("micro")

Cada nodo corre `_run_role_with_retries`: *gather context → take action →
verify → repeat*, acotado a `MAX_VALIDATION_RETRIES = 2` reintentos.

```mermaid
flowchart TD
    A["Gather context<br/>_build_context()<br/>Constitution + requerimiento +<br/>artefactos previos + feedback QA +<br/>resumen del workspace"] --> B
    B["Take action<br/>llm.stream() vía LangChain<br/>cada chunk → evento message_delta"] --> C
    C["extract_artifacts()<br/>bloques ARCHIVO: … ===FIN ARCHIVO==="] --> D
    D["Guardrails de salida<br/>PII · secretos · código peligroso"] --> V
    V{"Verify<br/>_validate()<br/>archivos esperados, IDs,<br/>trazabilidad, stack, REVIEW_GATE"}
    V -- "ok" --> T{"¿El rol verifica tests?<br/>(Developer)"}
    T -- "no" --> OK(["phase_end → merge de artefactos"])
    T -- "sí" --> SB["Sandbox: pytest en subproceso<br/>vía Gateway.run_tests"]
    SB -- "pasan" --> OK
    SB -- "fallan (1 reintento)" --> R
    V -- "falla" --> R["Repeat<br/>retry_note específico:<br/>truncado · guardrail · formato"]
    R --> A
    R -. "agotó reintentos" .-> F(["phase_failed → RunFailed"])
```

Detalles relevantes:

- **Streaming**: `_call_llm_streaming` reintenta la llamada al proveedor ante
  errores de red/API con esperas de 2 s y 8 s.
- **Truncamiento**: si la respuesta abrió un `ARCHIVO:` y no cerró, el reintento
  pide explícitamente "sé más conciso" en vez de "repetí el formato".
- **Modo de contexto** (`CONTEXT_MODE`): `full` pasa todos los documentos completos;
  `graph` pasa completos solo los que el rol necesita y el resto como resumen por
  IDs (`knowledge/digest.py`), para ahorrar tokens.
- **Visor de ventana de contexto**: `_context_parts()` arma el contexto como
  piezas etiquetadas (Constitution, requerimiento, inventario, workspace, cada
  artefacto completo o resumido, resultado de tests, feedback de QA, nota de
  reintento); `_build_context` solo las une, así que lo que muestra el visor
  es exactamente lo que recibió el modelo. Cada intento emite `context_window`
  y el dashboard lo dibuja como barras apiladas contra el presupuesto de tokens.
- **Calidad de contexto**: al terminar cada fase se emite `context_quality`
  (budget, redundancy, convergence, consistency) y, si hay Langfuse, se sube como score.

## 2.4 Generar el diagrama desde el código

```bash
python -m sdlc_agent.tools.export_graph      # imprime Mermaid de graph.get_graph().draw_mermaid()
```

También disponible en el dashboard ("Cómo está armado el agente") vía `GET /api/graph`.
