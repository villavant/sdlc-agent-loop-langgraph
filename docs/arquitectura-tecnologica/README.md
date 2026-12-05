# Arquitectura tecnológica — sdlc-agent-loop-langgraph

Documento técnico de **qué tecnologías usa la demo y cómo encajan entre sí**.
El [README principal](../../README.md) explica cómo correrla y la relación con
la agenda del taller; acá el foco es la arquitectura, con diagramas.

Las rutas de módulos Python (`core/graph.py`, `api/sse.py`, `llm/factory.py`…)
son relativas al paquete `src/sdlc_agent/`.

## Índice

| # | Documento | Qué muestra |
|---|---|---|
| 1 | [Vista general](01-vista-general.md) | Capas del sistema y qué tecnología vive en cada una |
| 2 | [Grafo LangGraph y Agent Loop](02-grafo-langgraph.md) | El pipeline SDD como `StateGraph`, el Review gate y el loop dentro de cada fase |
| 3 | [Flujo de una corrida](03-flujo-de-una-corrida.md) | Del click en "Iniciar" al dashboard: HTTP, hilos, eventos, SSE, SQLite y replay |
| 4 | [Seguridad: guardrails y harness](04-seguridad-guardrails-harness.md) | Rieles de entrada/salida, gateway de herramientas, sandbox y aprobación humana |
| 5 | [Grafo de conocimiento](05-grafo-de-conocimiento.md) | Ingesta al vault de markdown, grafo networkx y uso como contexto |
| 6 | [LLM y observabilidad](06-llm-y-observabilidad.md) | Capa agnóstica de proveedor, LLM por rol, Langfuse/LangSmith |
| 7 | [Integración con GitHub](07-integracion-github.md) | Publicar una corrida aprobada como PR en el repo del workspace, con CI |
| 8 | [Jira, Confluence y el panel de integraciones](08-atlassian-y-configuracion.md) | Historias y páginas agrupadas por workspace; configuración desde la ruedita |

## Stack en una tabla

| Capa | Tecnología | Para qué se usa | Dónde |
|---|---|---|---|
| Frontend | **React 18** + **Vite 5** | Dashboard principal (SPA), compilado a `frontend/dist/` | `frontend/src/` |
| Frontend | **Tailwind CSS 4** + **Radix UI** (estilo shadcn/ui) | Componentes y estilos | `frontend/src/components/ui/` |
| Frontend | **three.js** + **react-force-graph-3d** + **d3-force** | Vista 3D/2D del grafo de conocimiento | `KnowledgeGraph3D.jsx`, `KnowledgeGraph.jsx` |
| Frontend | **motion**, **lucide-react**, **prism-react-renderer** | Animaciones, íconos, resaltado de código | componentes varios |
| Frontend (respaldo) | HTML + JS vanilla | Dashboard legacy sin build | `dashboard.html` → `/legacy` |
| Transporte | **Server-Sent Events** (`EventSource`) | Streaming de eventos del backend al navegador | `api/sse.py`, `frontend/src/api.js` |
| Backend | **FastAPI** + **Uvicorn** | API REST (`/api/*`), SSE y servir el build de React | `src/sdlc_agent/api/`, `server.py` |
| Orquestación | **LangGraph** (`StateGraph`, `interrupt`, `InMemorySaver`) | El pipeline SDD como máquina de estados con loop | `graph.py`, `orchestrator.py` |
| LLM | **LangChain** (`init_chat_model`) | Una sola interfaz para cualquier proveedor | `llm/factory.py` |
| Proveedores LLM | Groq · OpenAI · Anthropic · Google Gemini · **Ollama** (local) | Modelo que ejecuta cada rol | `langchain-*` en `requirements.txt` |
| Persistencia | **SQLite** (stdlib `sqlite3`) | Corridas, log de eventos, workspaces, LLM por rol | `storage/db.py` → `data/app.db` |
| Persistencia | Sistema de archivos | Artefactos generados por corrida | `artifacts/<run_id>/` |
| Conocimiento | Markdown (vault estilo Obsidian) + **networkx** | Grafo de trazabilidad RF → tareas → código → tests | `knowledge/`, `vault/` |
| Conocimiento | **pypdf**, `markitdown` (opcional), Pydantic | Convertir documentos y extracción estructurada con LLM | `knowledge/convert.py`, `extract_llm.py` |
| Seguridad | Reglas deterministas (regex) + **NeMo Guardrails** (opcional) | Inyección, PII, secretos, código peligroso, tema | `guardrails/` |
| Seguridad | Gateway propio + `subprocess` con `resource` limits | Permisos por rol, hooks, sandbox de tests, aprobación humana | `harness/` |
| Observabilidad | **Langfuse v3** / **LangSmith** (opcionales) | Trazas por fase y scores de calidad de contexto | `llm/factory.py`, `graph.py` |
| Integraciones | **API REST de GitHub** (`urllib`) + **GitHub Actions** (opcional) | Repo por workspace, PR por corrida aprobada, CI de los tests | `github_publish.py` |
| Integraciones | **API REST de Jira / Confluence** (`urllib`, opcional) | Historias por RF y página de requisitos | `atlassian_sync.py` |
| Calidad | **pytest** | Evals deterministas (sin LLM ni red) y ejecución de tests generados | `evals/`, `harness/sandbox.py` |

## Cómo ver los diagramas

Todos los diagramas están en [Mermaid](https://mermaid.js.org/) dentro de los `.md`:

- **GitHub / GitLab**: se renderizan solos.
- **VS Code**: vista previa de Markdown (`Cmd+Shift+V`) con la extensión
  *Markdown Preview Mermaid Support*.
- **Cualquier otro lado**: copiar el bloque ` ```mermaid ` a
  [mermaid.live](https://mermaid.live) y exportar como PNG/SVG.

El diagrama del grafo de LangGraph también se puede generar desde el código real
(no a mano) con `python -m sdlc_agent.tools.export_graph`.
