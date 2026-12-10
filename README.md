# sdlc-agent-loop-langgraph

Demo multi-agente del ciclo de vida del software (SDLC) con **Spec-Driven
Development** y un **Agent Loop** explícito, construida sobre
[LangGraph](https://langchain-ai.github.io/langgraph/). Seis agentes
(Product Owner, Arquitecto/a, Tech Lead, Developer, QA & Seguridad y DevOps)
convierten un requerimiento en documentos, código, tests y un veredicto de
revisión, y todo se ve en vivo en un dashboard web.

- **No depende de ningún proveedor de LLM.** El modelo se conecta con
  [LangChain](https://python.langchain.com/) (`init_chat_model`): OpenAI,
  Anthropic, Groq, Gemini, Ollama (local) o, **sin API key**, **GitHub Copilot**
  y **Claude Code** usando la sesión que ya tenga la máquina.
- **El pipeline es un grafo, no un bucle.** Los nodos son las fases SDD y el
  borde condicional es el Review gate.
- **Un workspace por producto.** Cada equipo define su Constitution, sus
  agentes, skills, guardrails, límites del loop y LLM sin tocar código.

> **Para instalarlo y correrlo desde cero: [HOW_TO_USE.md](HOW_TO_USE.md).**
> Documentación técnica con diagramas (stack, grafo, eventos, seguridad,
> conocimiento, LLM): [docs/arquitectura-tecnologica/](docs/arquitectura-tecnologica/README.md).
> Diagramas C4 (contexto, contenedores, componentes, flujo y despliegue en Azure):
> [docs/diagramas/c4/](docs/diagramas/c4/README.md).

## Inicio rápido

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt            # backend
pip install -e .                           # el paquete src/sdlc_agent (para las CLIs python -m sdlc_agent…)
cd frontend; npm install; npm run build; cd ..   # frontend (el ZIP ya trae dist/)
Copy-Item .env.example .env                 # LLM_PROVIDER=copilot, LLM_MODEL=auto
copilot login                               # una vez, con el CLI de Copilot instalado
python server.py                            # http://127.0.0.1:8200
```

El detalle de cada paso (CLI de Copilot, proxy, problemas frecuentes) está en
[HOW_TO_USE.md](HOW_TO_USE.md).

## Cómo mapea a SDD + Agent Loop

Marco: Constitution → Specify → Plan → Tasks → Implement → Review. Concepto
transversal: Agent Loop = gather context → take action → verify → repeat.

| Fase SDD | Nodo del grafo | Rol (`roles.py`) | Qué produce |
|---|---|---|---|
| Constitution | *(no es un nodo)* | — | Un perfil de `constitutions/*.md` (o texto propio del workspace), inyectado como contexto en todas las fases |
| Specify | `specify` | Product Owner | `REQUIREMENTS.md` (RF-xx y CA-xx.y) |
| Plan | `plan` | Arquitecto/a | `ARCHITECTURE.md` (CMP-xx y ADR) |
| Tasks | `tasks` | Tech Lead | `TASKS.md` (T-xx) |
| Implement | `implement` | Developer | Código y tests |
| Review | `review` | QA & Seguridad | `QA_SECURITY.md` y `REVIEW_GATE: PASA/BLOQUEA`; obligatorio |
| Deploy | `deploy` | DevOps | `DEPLOYMENT.md` (simulado, no publica infraestructura); opcional |

El Agent Loop aparece en dos niveles:

- **Micro (dentro de cada fase):** `_run_role_with_retries` en `graph.py` arma
  el contexto, llama al LLM en streaming, valida la entrega (`_validate`:
  protocolo `ARCHIVO:`, archivos esperados, IDs, tests en el sandbox) y repite
  si falla, hasta el máximo de reintentos del workspace.
- **Macro (todo el SDLC):** si QA responde `REVIEW_GATE: BLOQUEA`, el grafo
  vuelve a `implement` con el feedback de QA. Si bloquea demasiadas veces
  seguidas, decide una persona (ver "Humano en el loop") o la corrida se corta.

El diagrama real del grafo se ve en el dashboard ("Cómo está armado el agente")
o con `python -m sdlc_agent.tools.export_graph` (pégalo en [mermaid.live](https://mermaid.live)).

### Constitution y skills por stack

- `constitutions/<id>.md` son perfiles de proyecto: `default`, `api-python`,
  `frontend-react`, `agente-langgraph` y `agente-maf`. El selector de stack los
  lista solo; para sumar uno, agrega un `.md` cuya primera línea sea
  `# Constitution — <Etiqueta>`.
- `skills/<stack>/*.md` son recetas cortas que dicen **cómo** hacer bien lo que la
  Constitution exige. Cada una declara `roles:` en su frontmatter y solo la
  recibe ese rol; con un presupuesto de contexto de 16K o menos va solo su
  `resumen:`. Cada workspace puede quitarlas, editarlas o sumar las propias.

### 1 workspace = 1 producto

- El **stack se fija en la primera corrida** y no se puede cambiar después (para
  otro stack, **Duplicar para otro stack** copia la configuración sin corridas,
  repo ni grafo).
- Cada corrida **itera sobre la anterior**: el Developer y QA reciben el código
  actual del producto; el Developer entrega solo lo que agrega o cambia.
- **Un repo por workspace, un PR por corrida** (si GitHub está configurado).
- Cada workspace decide **qué roles participan**: Product Owner, Developer y QA
  son obligatorios; Arquitecto/a, Tech Lead y DevOps son opcionales.

## Dashboard

`python server.py` sirve el dashboard (React) en <http://127.0.0.1:8200>:

| Pestaña | Para qué |
|---|---|
| **Workspace** | Elegir o crear el workspace; ver el equipo, elegir el stack y correr con la configuración preestablecida o personalizarla en 5 pasos (Equipo, Reglas, Guardrails, Loop, LLM) |
| **Ejecutar** | Escribir un requerimiento y correrlo; chat por agente, barra SDD y tres pestañas: Resultado (vista previa y archivos), Harness y Técnico (contexto y Agent Loop) |
| **Historial** | Corridas pasadas de todos los workspaces; se pueden ver, repetir o reproducir (replay) |
| **Conocimiento** | Diccionario y grafo 3D de requisitos, componentes, tareas y hallazgos |

El dashboard original sigue disponible en `/legacy` (`dashboard.html`) como
respaldo.

### Qué define cada workspace (pestaña Workspace)

Todo se guarda en el workspace y aplica desde su próxima corrida, sin tocar código:

| Paso | Qué es | Dónde se aplica |
|---|---|---|
| Constitution | Texto propio (hasta 4000 caracteres) que reemplaza al perfil de `constitutions/` | `orchestrator.run_live` |
| Agentes | Activar roles y ficha por rol: objetivo, puede, no puede, listo cuando | `roles.effective_roles` |
| Skills | Quitar, editar o agregar skills; los propios llegan solo a los roles elegidos | `skills.py` |
| Guardrails | `SI <regex o palabras> en la <entrada o salida> ENTONCES bloquea / avisa / pide aprobación`, con probador | `guardrails/custom.py` |
| Intentos | Ciclos de Review (1–3), reintentos de validación (0–2) y límite de contexto | `graph.LoopConfig` |
| Aprobaciones | Qué pasa si el Review gate no converge y si se aprueba antes de Deploy | `graph.LoopConfig` |
| LLM | Proveedor, modelo y API key propios del grupo, con "Probar conexión" | `llm.get_llm` |

Un workspace nuevo arranca con la configuración preestablecida y puede correr
tal cual; al personalizarla solo se guarda lo que cambió. La API key de un
workspace se guarda en `data/app.db` (local) y nunca vuelve por la API.

No se pueden crear agentes nuevos ni cambiar el orden del pipeline: los 6 roles y
el grafo son fijos (`roles.py`, `graph.py`).

### Proveedores de LLM

Se elige con `LLM_PROVIDER` y `LLM_MODEL` en `.env`, por rol (ruedita) o por
workspace.

| Proveedor | Consume de | Requiere |
|---|---|---|
| `copilot` | Suscripción de GitHub Copilot (sirve Free) | CLI `copilot` instalado y `copilot login`; modelo `auto` |
| `claude_code` | Plan de Claude (Pro/Max) | CLI `claude` logueado; modelos `sonnet`, `opus`, `haiku` |
| `ollama` | Modelo local, sin internet | <https://ollama.com> y `ollama pull <modelo>` |
| `groq`, `openai`, `anthropic`, `google_genai` | API de pago o gratuita | API key del proveedor |

`copilot` y `claude_code` usan el CLI como LLM puro: un turno por llamada, sin
herramientas, sin MCP ni archivos de instrucciones del repo, desde una carpeta
temporal vacía. Al subproceso de Copilot se le quitan `GH_TOKEN` y
`GITHUB_TOKEN` (el token de publicar repos le ganaría al login) y al de Claude
Code las variables `ANTHROPIC_*` (si no, facturaría por API). Ejecutar y validar
lo generado es trabajo del harness, no del CLI. Los CLI no cubren la extracción
opcional del grafo (`KG_EXTRACT_MODEL`): ahí usa otro proveedor con
`KG_EXTRACT_PROVIDER`.

### Humano en el loop

Dos pausas configurables desde el paso **Aprobaciones** del workspace (o `.env`):

- **Review gate que no converge** (`HUMAN_ON_BLOCK`): si QA bloquea el máximo de
  veces, la corrida se pausa y se elige entre **reintentar con una indicación**
  (llega al contexto del Developer y de QA), **aceptar el riesgo** (override con
  justificación obligatoria, auditado en `QA_SECURITY.md` y en el PR) o
  **cortar**. Sin respuesta en `APPROVAL_TIMEOUT_SECONDS` se corta.
- **Aprobación antes de Deploy** (`REQUIRE_APPROVAL`): una persona aprueba en el
  dashboard.

### Ventana de contexto y vista previa

- **Visor de ventana de contexto:** una fila por llamada al LLM, con lo que
  recibió el modelo pieza por pieza (system prompt, Constitution, skills,
  requerimiento, artefactos, feedback de QA) contra el presupuesto de contexto.
  `CONTEXT_MODE=graph` envía resúmenes de los documentos que la fase no necesita.
- **Vista previa:** lo que construyeron los agentes, funcionando. React (sin npm:
  Babel en el navegador y paquetes desde esm.sh), HTML estático, o Python con
  botón para correr los tests en el sandbox. El código generado corre aislado
  con `Content-Security-Policy: sandbox`.

## Conocimiento, guardrails y harness

**Grafo de conocimiento** (`knowledge/`, `vault/`). Las corridas y los
documentos se convierten en páginas de markdown enlazadas (`vault/wiki/`), y de
ahí salen el Diccionario, el grafo 3D y un vault abrible en Obsidian. Los
agentes emiten IDs estables (`RF-01`, `CMP-01`, `T-01`, `H-01`…), así que las
relaciones se parsean sin LLM. El vault arranca vacío y se llena al terminar cada
corrida (`KG_AUTO_INGEST=on`).

```powershell
python -m sdlc_agent.knowledge.ingest --all-runs            # todas las corridas de artifacts/
python -m sdlc_agent.knowledge.ingest docs\negocio.docx     # documento suelto (docx, pdf, md, html)
python -m sdlc_agent.knowledge.lint                         # huecos: RF sin tarea o sin test, huérfanos
```

**Guardrails** (`guardrails/`). Rieles determinísticos: de entrada (inyección,
PII) antes de tocar el LLM, y de salida (secretos, código peligroso,
trazabilidad) que reusan el reintento de `_validate`. Acciones: **bloquea**
(la entrega se rehace), **redacta** (tapa el dato y sigue), **avisa** (solo
registra) y **pide aprobación** (pausa hasta que decida una persona). NeMo
Guardrails es opcional (`GUARDRAILS_NEMO=1`).

**Harness** (`harness/`). Toda herramienta de los agentes pasa por `Gateway`:
permisos por rol, hooks, sandbox (`run_tests` ejecuta los tests del Developer en
un subproceso acotado) y aprobación humana. El sandbox **no** aísla red ni
sistema de archivos; para eso haría falta un contenedor. El sandbox usa las
librerías del venv del servidor, por eso la Constitution `api-python` limita el
código generado a la librería estándar más `fastapi`, `pydantic`,
`python-multipart`, `httpx` y `pytest`.

## Taller en grupo: varios equipos a la vez

Cada grupo trabaja en su propio workspace y todos corren en paralelo sobre la
misma instancia. Hay como mucho **una corrida activa por workspace** y
`MAX_CONCURRENT_RUNS` (6) en total. El enlace
`http://<host>:8200/?ws=<id-del-workspace>` abre el dashboard ya parado en ese
workspace.

En `.env`:

```ini
SHARED_MODE=1
ACCESS_CODE=un-codigo-de-6-o-mas   # se lo das a los grupos
```

```powershell
python server.py --host 0.0.0.0
```

Con `SHARED_MODE=1`:

- el dashboard pide el código de acceso antes de mostrar nada;
- el sandbox de tests queda **apagado** (ejecuta código de un LLM en este
  equipo); `SHARED_ALLOW_SANDBOX=1` lo vuelve a prender bajo tu responsabilidad;
- la configuración global (ruedita: integraciones y LLM por rol) queda de solo
  lectura: déjala lista antes de prender el modo compartido.

Los grupos llegan por la misma red (`http://<ip-de-tu-laptop>:8200`) o con un
túnel (`cloudflared tunnel --url http://localhost:8200`). Prueba el camino
elegido desde la red donde se va a usar: una red corporativa puede bloquear el
túnel o el tráfico entre laptops.

**Camino IDE** (un grupo que prefiere editar el código en su copia):

| Decisión | Archivo |
|---|---|
| Constitution | `constitutions/<id>.md` |
| Ficha de cada agente | `roles.py` (`ROLES`, campo `system_prompt`) |
| Permisos de herramientas por rol | `harness/policy.py` (`TOOLS_BY_ROLE`) |
| Guardrails | `guardrails/rails.py` y `guardrails/__init__.py` |
| Límites del loop | `graph.py` (`MAX_REVIEW_CYCLES`, `MAX_VALIDATION_RETRIES`) |

## Integraciones opcionales

Ninguna es requisito: sin credenciales quedan apagadas. Todo lo que no es token
se configura en el dashboard (ruedita > Integraciones, con **Probar conexión**);
los tokens solo se leen de `.env`.

- **GitHub** (`github_publish.py`): una corrida que **pasa el Review gate** se
  publica como Pull Request en un repo por workspace (`cix-sdlc-<id>`, privado),
  con una rama `run/<id>` por corrida y GitHub Actions para los tests. Solo
  requiere `GITHUB_TOKEN`. A mano: `python github_publish.py <run_id> --dry-run`.
- **Jira y Confluence** (`atlassian_sync.py`): una Historia por `RF-xx` y páginas
  de Requisitos, Arquitectura, Tareas, QA y Deployment agrupadas por workspace.
  A mano: `python atlassian_sync.py <run_id> --dry-run`.
- **Cerebro CIX por MCP** (`cerebro_mcp.py`): en Ejecutar se elige una
  **Solución** (`SOL-xxx`) del cerebro como requerimiento. Antes de la primera
  llamada al LLM se leen por MCP la Solución, la Decisión que la autoriza, sus
  requisitos de salida (REQ), los sistemas que usa (SIS), el Lanzamiento, el
  Experimento y el Resultado de origen, y las guías del CIX. Specify, Plan,
  Review y Deploy reciben eso con su certificación y confianza, y los
  documentos conservan los IDs del cerebro para la trazabilidad. Si la corrida
  pasa el Review gate, se devuelve un **Entregable** (`CIX-xxx`) que
  `construye` la Solución, y en el cerebro queda pendiente de aprobación. Se
  configura con `CEREBRO_MCP_URL` + `CEREBRO_MCP_TOKEN` (MCP central por HTTP,
  con `Authorization: Bearer`; el perfil sale del token, que se crea en
  Cerebros > Conexiones MCP del cerebro). Por stdio se usan `CEREBRO_MCP_DIR`
  (la carpeta del cerebro) y `CEREBRO_PERFIL`, y cada workspace puede fijar su
  propio perfil.
- **Observabilidad:** LangSmith (`LANGSMITH_*`) o Langfuse (`LANGFUSE_*`); basta
  con completar sus claves en `.env`.

Detalle y diagramas en
[docs/arquitectura-tecnologica/](docs/arquitectura-tecnologica/README.md).

## Modo replay (sin LLM ni conexión)

Pestaña **Historial**: "Ver" abre una corrida y "Reproducir" la retransmite en
Ejecutar, sin API key. Por consola, con una grabación `.jsonl`:

```powershell
python server.py --mode replay --file recordings\<corrida>.jsonl
```

El replay no importa LangChain ni LangGraph, así que funciona aunque falten esos
paquetes.

## Tests

```powershell
pytest evals/            # evals determinísticos, sin LLM ni red
python -m evals.run      # reporte por categoría (--langfuse para subir scores)
```

## Estructura

El código del backend vive en el paquete `src/sdlc_agent/`, separado por capas.
Las dependencias van en un solo sentido: `api → core → llm / integrations /
guardrails / harness / knowledge → storage / config`. Contenido y datos
(constituciones, skills, corridas, vault) quedan en la raíz.

```
server.py                punto de entrada: python server.py (agrega src/ al path y arranca uvicorn)
src/sdlc_agent/
  paths.py               todas las rutas del proyecto (raíz, data/, artifacts/, vault/…) en un solo lugar
  api/                   capa HTTP (FastAPI): main.py, state.py (Hub y corridas activas), sse.py,
                         auth.py (Entra ID), access.py (quién ve qué), telemetry.py
    routers/             legacy, config, runs, projects, llm_config, integrations, knowledge
  core/                  dominio: el pipeline SDD
    orchestrator.py      arma y corre el grafo, emite eventos al Hub y a SQLite
    graph.py             StateGraph: nodos = fases SDD, borde condicional = Review gate
    roles.py             los 6 system prompts, su validación y las reglas de IDs de trazabilidad
    pipeline.py          roles personalizados por workspace
    events.py            Hub pub/sub, formato de evento y Recorder (escribe a SQLite)
    resume.py            continuar una corrida fallida
    skills.py            skills por stack: recetas por rol
    preview.py           vista previa de lo implementado
    artifact_extract.py  parseo de bloques ARCHIVO: ... ===FIN ARCHIVO===
    context_quality.py   métricas de calidad del contexto por fase
    replay.py, replay_db.py  reproducen una grabación .jsonl o una corrida de SQLite
  llm/                   proveedores de LLM (patrón factory)
    factory.py           elige proveedor/modelo por rol, observabilidad y presupuesto de contexto
    azure_foundry.py     proveedor azure_foundry (Microsoft Foundry, Entra ID o API key)
    copilot.py           proveedor copilot (CLI `copilot`, sin API key)
    claude_code.py       proveedor claude_code (CLI `claude`, sin API key)
  integrations/          sistemas externos: github_publish, atlassian_sync, cerebro_mcp
  guardrails/            rieles de entrada y salida (+ NeMo opcional)
  harness/               gateway de herramientas: permisos, hooks, sandbox, aprobación
  knowledge/             ingesta, vault de markdown, grafo (networkx), lint y consulta
  storage/               acceso a datos: db.py (SQLite o PostgreSQL con DATABASE_URL), postgres.py, migrate_to_postgres.py
  config/                env.py (.env), workspace_config, integration_settings, shared_mode, graph_defaults
  tools/                 CLIs sueltas (export_graph)
constitutions/           perfiles de Constitution
skills/                  recetas por stack
vault/                   wiki de conocimiento (CLAUDE.md define el esquema; se llena con las corridas)
evals/                   tests determinísticos y fixtures (pytest evals/)
docs/                    documentación técnica con diagramas
frontend/                dashboard React + Vite (dist/ ya compilado)
dashboard.html           dashboard original, respaldo en /legacy
data/app.db              SQLite con corridas, eventos y workspaces (local, se crea solo)
artifacts/<corrida>/     archivos generados por cada corrida
recordings/              grabaciones .jsonl anteriores a SQLite
infra/                   infraestructura de Azure (Bicep) y script de despliegue
.env.example             plantilla de configuración (copiar a .env; nunca compartir .env)
```

Las CLIs del paquete se corren como módulos (`python -m sdlc_agent.knowledge.ingest …`).
Para eso, instalá el paquete una vez en modo editable: `pip install -e .`.

## Seguridad al compartir el proyecto

No incluyas `.env` (claves y tokens), `data/` (corridas y API keys de los
workspaces), `artifacts/`, `vault/projects/` ni `.venv/`: [.gitignore](.gitignore)
ya los excluye. Comparte `.env.example`, que no contiene secretos.
