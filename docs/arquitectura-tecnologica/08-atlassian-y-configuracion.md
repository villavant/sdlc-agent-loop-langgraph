# 8. Jira, Confluence y el panel de integraciones

Opcional. `atlassian_sync.py` publica la documentación de cada corrida en Jira y
Confluence, agrupada por workspace. `integration_settings.py` decide la
configuración de las tres integraciones (GitHub, Jira, Confluence). Se edita
desde el dashboard, en **ruedita > Integraciones**.

## 8.1 Qué se publica y cuándo

Todo sale de un *listener* del `Recorder`: reacciona a los eventos
`artifact_created` sin tocar el grafo de LangGraph.

```mermaid
flowchart LR
    SP["Specify<br/>REQUIREMENTS.md"] --> J["Jira<br/>1 Historia por RF-xx"]
    SP --> CR["Confluence<br/>página de requisitos"]
    J -. "enlace remoto" .- CR
    PL["Plan<br/>ARCHITECTURE.md"] --> C1["subpágina Arquitectura"]
    TK["Tasks<br/>TASKS.md"] --> C2["subpágina Tareas"]
    RV["Review<br/>QA_SECURITY.md<br/>(cada ciclo)"] --> C3["subpágina QA & Seguridad<br/>nueva versión por ciclo"]
    DP["Deploy<br/>DEPLOYMENT.md"] --> C4["subpágina Deployment"]
    C1 & C2 & C3 & C4 --- CR
```

| Evento del dashboard | Cuándo | Contenido |
|---|---|---|
| `atlassian_sync` | Al terminar Specify | Historias creadas/actualizadas, filtro del workspace en Jira, página de requisitos |
| `confluence_page` | Cada vez que Plan, Tasks, Review o Deploy entregan su documento | Subpágina publicada o actualizada |

Un error de Atlassian nunca corta la corrida: se muestra en el chat y el pipeline sigue.

## 8.2 Estructura en Confluence: un agrupador por workspace

```mermaid
flowchart TD
    P["Página padre configurada<br/>(o home del espacio)"]
    P --> W1["📁 Workspace — demo5 (demo5-b539c57b)<br/>macro 'children': lista sus corridas"]
    P --> W2["📁 Workspace — portal (portal-1a2b3c4d)"]
    P --> W0["📁 Corridas sin workspace"]
    W1 --> R1["20260924-225824-calculadora — Requisitos<br/>+ tabla de Historias de Jira"]
    W1 --> R2["20260925-101500-login — Requisitos"]
    R1 --> A["… — Arquitectura"]
    R1 --> T["… — Tareas"]
    R1 --> Q["… — QA & Seguridad"]
    R1 --> D["… — Deployment"]
```

- El agrupador se crea la primera vez y **nunca se reescribe**. Si lo editás a
  mano en Confluence, se respetan tus cambios.
- Su título lleva el id del workspace porque Confluence exige títulos únicos por
  espacio y dos workspaces pueden llamarse igual.
- Volver a publicar una corrida actualiza sus páginas (nueva versión), no las duplica.

## 8.3 Jira: un solo proyecto, filtrado por etiquetas

Como no siempre se pueden crear proyectos de Jira, todo va al proyecto
configurado y se separa por etiquetas:

| Etiqueta | Para qué |
|---|---|
| `sdlc-agent` | Todo lo que generó el pipeline |
| `ws-<project_id>` | Todas las Historias de un workspace (todas sus corridas) |
| `run-<run_id>` | Las Historias de una corrida (también sirve para no duplicarlas al resincronizar) |
| `RF-xx` | El requisito de origen |

El chat del dashboard trae el enlace "Historias del workspace", que abre el filtro
`project = SCRUM AND labels = "ws-<project_id>"`.

## 8.4 Configuración: dashboard > .env > default

```mermaid
flowchart LR
    UI["Ruedita > Integraciones<br/>PUT /api/integrations"] --> DB[("SQLite<br/>integration_config")]
    ENV[/".env"/]
    DB --> R{"integration_settings.resolve(key)"}
    ENV --> R
    DEF["default del campo"] --> R
    R --> GH["github_publish"]
    R --> AT["atlassian_sync"]
    ENV -- "tokens: solo de acá" --> GH & AT
```

| Sección | Se edita en el panel | Solo en `.env` |
|---|---|---|
| GitHub | Activado, dueño, prefijo del repo, privado, GitHub Actions | `GITHUB_TOKEN` |
| Cuenta de Atlassian | URL, correo | `ATLASSIAN_API_TOKEN` |
| Jira | Activado, clave del proyecto, tipo de issue | — |
| Confluence | Activado, clave del espacio, página padre, subpáginas | — |

- Los cambios aplican **desde la próxima corrida**, sin reiniciar.
- "Volver a .env" borra lo guardado en el panel para esa sección.
- La API rechaza cualquier intento de guardar un token. `GET /api/integrations`
  solo informa si el token está configurado, nunca su valor.
- `ATLASSIAN_SYNC=off` en `.env` apaga Jira y Confluence juntos, más allá de lo que diga el panel.

## 8.5 Probar conexión (sin crear nada)

`POST /api/integrations/{github|jira|confluence}/test`:

| Integración | Qué verifica |
|---|---|
| GitHub | Token válido (`GET /user`) · el dueño es tu usuario o una organización · **permiso para crear repos**: pide crear uno con nombre vacío; GitHub responde 422 si hay permiso y 403 si no |
| Jira | Cuenta (`/myself`) · el proyecto existe · permiso `CREATE_ISSUES` · el tipo de issue existe en el proyecto |
| Confluence | El espacio existe · la página padre existe (si hay una configurada). El permiso de escritura se confirma al publicar la primera página |
