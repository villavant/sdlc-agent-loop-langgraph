# 5. Grafo de conocimiento

Patrón "LLM wiki": lo que producen las corridas (y documentos sueltos) se
convierte en páginas de markdown enlazadas en `vault/`, abribles en Obsidian.
El grafo **nunca se edita a mano**: se reconstruye con **networkx** leyendo el vault.

## 5.1 Pipeline de ingesta (de barato a caro)

```mermaid
flowchart LR
    subgraph Fuentes
        RUN[/"artifacts/&lt;run_id&gt;/<br/>REQUIREMENTS · ARCHITECTURE ·<br/>TASKS · código · tests · QA"/]
        DOC[/"Documentos sueltos<br/>.docx · .pdf · .md · .html · .txt"/]
    end

    RUN --> CONV
    DOC --> CONV
    CONV["1 · convert.py<br/>a markdown, sin LLM<br/>markitdown / zip+XML / pypdf"] --> HASH
    HASH{"2 · manifest<br/>¿hash cambió?"} -- "no" --> SKIP(["se salta"])
    HASH -- "sí" --> PARSE
    PARSE["3 · parse.py<br/>IDs estables por regex<br/>RF · CA · CMP · ADR · T · H<br/># Verifica: en tests"] --> HAS{"¿tiene IDs?"}
    HAS -- "sí" --> PAGES
    HAS -- "no" --> LLMX["4 · extract_llm.py<br/>LLM chico por chunk<br/>salida Pydantic, cacheada<br/>(solo si KG_EXTRACT_MODEL)"]
    LLMX --> PAGES
    PAGES["pages.py<br/>páginas markdown<br/>vault/wiki/&lt;tipo&gt;/"] --> VAULT[("vault/")]
    VAULT --> GS["graph_store.build()<br/>networkx MultiDiGraph"]
    GS --> JSON[/"graph.json"/]
```

La ingesta corre sola al final de cada corrida (`KG_AUTO_INGEST=on`) o a mano:

```bash
python -m sdlc_agent.knowledge.ingest --all-runs
python -m sdlc_agent.knowledge.ingest docs/negocio.docx
python -m sdlc_agent.knowledge.lint        # RF sin tarea o sin test, huérfanos, enlaces rotos
```

## 5.2 Modelo del grafo (trazabilidad)

Relaciones definidas en `knowledge/model.py::RELATIONS`. La flecha va siempre
del que depende hacia aquello de lo que depende (la tarea *cubre* el requisito).

```mermaid
flowchart LR
    RUN["Corrida<br/>RUN"] -- "requiere" --> RF["Requisito<br/>RF-01<br/>(REQUIREMENTS.md)"]
    CA["Criterio<br/>CA-01.1<br/>(REQUIREMENTS.md)"] -- "criterio_de" --> RF
    CMP["Componente<br/>CMP-01<br/>(ARCHITECTURE.md)"] -- "cubre" --> RF
    ADR["Decisión<br/>ADR-001<br/>(ARCHITECTURE.md)"] -- "decide_sobre" --> CMP
    ADR -- "decide_sobre" --> RF
    T["Tarea<br/>T-01<br/>(TASKS.md)"] -- "cubre" --> RF
    T -- "implementa" --> CMP
    TEST["Test<br/>test_suma"] -- "verifica" --> CA
    TEST -- "verifica" --> RF
    TEST -- "verifica" --> T
    H["Hallazgo<br/>H-01<br/>(QA_SECURITY.md)"] -- "afecta" --> CMP
    H -- "afecta" --> T
```

(`Hallazgo` también puede *afectar* a un requisito o a un criterio; se omiten
flechas para que el diagrama se lea.)

Cada tipo vive en su carpeta del vault (`requisitos/`, `criterios/`,
`componentes/`, `adrs/`, `tareas/`, `tests/`, `hallazgos/`, `corridas/`).
Los agentes emiten estos IDs porque `roles.py` se lo exige, así que las
relaciones se obtienen **sin LLM**.

## 5.3 Cómo se usa el grafo

```mermaid
flowchart TD
    VAULT[("vault/ global<br/>o vault/projects/&lt;id&gt;/")] --> G["networkx"]
    G --> A["Contexto de workspace<br/>graph._build_context → query.project_summary<br/>(el pipeline 'conversa' con corridas previas)"]
    G --> B["Modo CONTEXT_MODE=graph<br/>digest.py: resumen por IDs en vez del doc completo"]
    G --> C["Herramienta query_graph<br/>vía Gateway"]
    G --> D["API /api/knowledge/*<br/>→ vista Diccionario y Grafo 3D<br/>(react-force-graph-3d + three.js)"]
    G --> E["lint.py<br/>huecos de cobertura"]
```

Con **workspaces**, cada proyecto tiene su propio vault particionado en
`vault/projects/<project_id>/`; sin workspace, se usa el vault global.
