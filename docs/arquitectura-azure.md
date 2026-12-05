# Arquitectura en Azure (modelo C4)

Complementa [plan-despliegue-azure.md](plan-despliegue-azure.md): este documento muestra **qué piezas hay y cómo se hablan**; el plan dice **en qué orden se construyen**.

Tres niveles del modelo C4:

1. **Contexto:** quién usa el sistema y con qué sistemas externos habla.
2. **Contenedores:** cada pieza que se despliega y el servicio de Azure donde corre.
3. **Componentes:** los módulos dentro de la aplicación web.

## Decisiones

| Tema | Decisión | Por qué |
|---|---|---|
| Hosting | **Web App for Containers** (App Service Linux), 1 instancia, imagen desde **Azure Container Registry** | Una sola imagen (FastAPI + React, ver `Dockerfile`). La misma imagen corre en local con `docker compose`; en Azure no se usa compose. |
| LLM | **Microsoft Foundry** (proveedor `azure_foundry`) con identidad administrada | Ya implementado (etapa 0). Los demás proveedores siguen disponibles por rol y por workspace: OpenAI, Anthropic, Groq, Gemini, y Claude Code y Copilot si la imagen se construye con `AGENT_CLIS=1`. |
| Base de datos | **PostgreSQL Flexible Server** (recomendado) o MySQL Flexible Server | Las dos admiten autenticación con Entra ID y el cambio de código es parecido (hoy es SQLite). PostgreSQL se recomienda porque la arquitectura A del Cerebro CIX equivale a Postgres + pgvector: un mismo servidor podría atender a los dos proyectos. **Decisión abierta.** |
| Archivos | **Azure Files** montado en la Web App | `artifacts/` y `vault/` son carpetas de archivos que se leen y escriben como disco. |
| Secretos | **Key Vault** con referencias en App Settings | Tokens de GitHub, Atlassian, Cerebro CIX y Langfuse. |
| Observabilidad | **Application Insights + Log Analytics** | Un mismo App Insights recibe la telemetría de la Web App y las trazas del proyecto de Foundry, si se conecta desde Foundry. |
| Redis | **No hace falta en la etapa 1** | Los eventos en vivo (SSE) y las corridas activas viven en memoria de una sola instancia. Redis o Service Bus entran solo al escalar a varias instancias (etapa 5). |
| Login | **Entra ID** con Easy Auth de App Service | Sin código de login propio. Roles `SDLC.Admin` y `SDLC.User`. |

## Nivel 1: contexto

```mermaid
C4Context
  title SDLC Agent Loop: contexto
  Person(user, "Equipo del laboratorio", "Lanza corridas, revisa artefactos e interviene cuando el Review gate bloquea")
  Person(admin, "Administrador", "Ve todos los workspaces y corridas, solo lectura")
  System(sdlc, "SDLC Agent Loop", "Equipo de agentes que va de un requerimiento a código revisado: Specify, Plan, Tasks, Implement, Review y Deploy")
  System_Ext(entra, "Microsoft Entra ID", "Identidad corporativa")
  System_Ext(foundry, "Microsoft Foundry", "Modelos desplegados")
  System_Ext(cerebro, "Cerebro CIX", "Capa de conocimiento por MCP: Soluciones, Decisiones y requisitos de salida")
  System_Ext(github, "GitHub", "Repos y Pull Requests")
  System_Ext(atlassian, "Jira y Confluence", "Historias y documentación")

  Rel(user, sdlc, "Usa", "HTTPS")
  Rel(admin, sdlc, "Audita", "HTTPS")
  Rel(sdlc, entra, "Autentica con")
  Rel(sdlc, foundry, "Pide completions", "HTTPS")
  Rel(sdlc, cerebro, "Lee la Solución y devuelve el Entregable", "MCP")
  Rel(sdlc, github, "Publica el PR", "HTTPS")
  Rel(sdlc, atlassian, "Crea historias y páginas", "HTTPS")
```

## Nivel 2: contenedores y servicios de Azure

```mermaid
C4Container
  title SDLC Agent Loop en Azure: contenedores
  Person(user, "Usuario o admin")

  Enterprise_Boundary(az, "Suscripción de Azure · rg-sdlc-agent-<ambiente>") {
    Container(web, "Web App for Containers", "App Service Linux · Python 3.12 · FastAPI + React", "Dashboard, API, orquestador LangGraph y eventos en vivo (SSE). Easy Auth con Entra ID. Identidad administrada")
    Container(acr, "Azure Container Registry", "Registro de imágenes", "Imagen del Dockerfile")
    ContainerDb(db, "PostgreSQL Flexible Server", "o MySQL Flexible Server", "Workspaces, corridas, eventos y configuración")
    ContainerDb(files, "Azure Files", "Storage Account", "artifacts/ y vault/ montados en /app")
    Container(kv, "Key Vault", "Secretos", "Tokens de GitHub, Atlassian, Cerebro CIX y Langfuse")
    Container(foundry, "Microsoft Foundry", "Recurso de AI Services + proyecto", "Despliegues de modelos de chat")
    Container(ai, "Application Insights", "Log Analytics", "Logs, métricas, trazas y alertas")
    Container(cerebro, "Cerebro CIX (MCP)", "Container Apps · Python", "Servidor MCP por Streamable HTTP con token por perfil")
  }
  System_Ext(github, "GitHub")
  System_Ext(atlassian, "Jira y Confluence")

  Rel(user, web, "Usa", "HTTPS · Entra ID")
  Rel(acr, web, "Imagen")
  Rel(web, foundry, "Completions", "HTTPS · identidad administrada")
  Rel(web, db, "Lee y escribe", "TLS · Entra ID")
  Rel(web, files, "Monta", "SMB")
  Rel(web, kv, "Lee secretos", "identidad administrada")
  Rel(web, ai, "Telemetría")
  Rel(foundry, ai, "Trazas del modelo")
  Rel(web, cerebro, "MCP", "HTTPS · Bearer")
  Rel(web, github, "PR", "HTTPS")
  Rel(web, atlassian, "Historias y páginas", "HTTPS")
```

**Red (si la política lo exige):** VNet con integración regional de la Web App y Private Endpoints para PostgreSQL, Storage, Key Vault, Foundry y Cerebro CIX. Solo se permite salida a GitHub, Atlassian y Langfuse.

## Nivel 3: componentes de la Web App

```mermaid
C4Component
  title Web App del SDLC Agent Loop: componentes
  Person(user, "Usuario")
  Container_Boundary(web, "Web App for Containers") {
    Component(spa, "Dashboard React", "frontend/", "Ejecutar, Workspace, Historial, Grafo y configuración")
    Component(api, "API FastAPI", "api/routers/", "runs, projects, integrations, knowledge, llm-config")
    Component(auth, "Auth", "api/auth.py · etapa 1", "Lee la identidad de Easy Auth y filtra por dueño")
    Component(sse, "Eventos en vivo", "events.Hub · api/sse.py", "Stream SSE por workspace")
    Component(orch, "Orquestador", "orchestrator.py", "Una corrida: guardrails de entrada, contexto del cerebro, grafo, persistencia e integraciones")
    Component(graph, "Pipeline LangGraph", "graph.py · roles.py", "Specify, Plan, Tasks, Implement, Review con loop, Deploy. Roles personalizados: plan aparte")
    Component(llm, "Capa de LLM", "llm/factory.py", "azure_foundry, openai, anthropic, groq, google_genai, ollama, claude_code y copilot, por rol o por workspace")
    Component(guard, "Guardrails y harness", "guardrails/ · harness/", "Rieles de entrada y salida, permisos de herramientas y sandbox de tests")
    Component(kg, "Grafo de conocimiento", "knowledge/", "Vault en markdown y networkx en memoria")
    Component(integ, "Integraciones", "github_publish · atlassian_sync · cerebro_mcp", "PR, Jira, Confluence y Cerebro CIX")
    Component(data, "Acceso a datos", "storage/db.py · events.Recorder", "Hoy SQLite; PostgreSQL en la etapa 2")
  }
  ContainerDb(db, "PostgreSQL")
  ContainerDb(files, "Azure Files")
  Container(foundry, "Microsoft Foundry")
  Container(cerebro, "Cerebro CIX (MCP)")

  Rel(user, spa, "Usa")
  Rel(spa, api, "JSON", "HTTPS")
  Rel(spa, sse, "Escucha", "SSE")
  Rel(api, auth, "Pide la identidad")
  Rel(api, orch, "Inicia corridas")
  Rel(orch, graph, "Invoca")
  Rel(graph, llm, "Llama")
  Rel(graph, guard, "Valida")
  Rel(orch, integ, "Publica")
  Rel(orch, kg, "Ingesta")
  Rel(orch, data, "Eventos")
  Rel(data, sse, "Reemite")
  Rel(data, db, "SQL")
  Rel(kg, files, "vault/")
  Rel(orch, files, "artifacts/")
  Rel(llm, foundry, "HTTPS")
  Rel(integ, cerebro, "MCP")
```

## Cómo se despliega

Con `infra/main.bicep` (infraestructura) e `infra/deploy.sh` (aprovisionar, cargar secretos y publicar la imagen). Paso a paso en [despliegue-azure.md](despliegue-azure.md).

1. **Infraestructura:** `deploy.sh provision` crea los recursos de la tabla de decisiones (salvo Foundry y PostgreSQL), los montajes de Azure Files en `/app/artifacts`, `/app/vault` y `/app/data`, Easy Auth y los roles RBAC de la identidad administrada.
2. **Imagen:** `deploy.sh deploy` la construye en el ACR (`az acr build`, sin Docker local) y la asigna a la Web App, que la baja con su identidad (`AcrPull`). `AGENT_CLIS=1` solo si se usarán Claude Code o Copilot dentro del servidor.
3. **Secretos:** en Key Vault, como referencias en las App Settings (`deploy.sh secret <nombre>`).
4. **Salud:** App Service consulta `/api/health`, con Always On para que no se corten las corridas largas.
5. **Mientras no llegue PostgreSQL:** SQLite en el share `data` con `SDLC_SQLITE_JOURNAL_MODE=DELETE` (WAL no funciona sobre SMB).

## Local

```bash
docker compose up --build          # http://localhost:8200, con los datos en las carpetas del repo
```

El contenedor llega al Cerebro CIX y a Ollama del equipo anfitrión por `host.docker.internal`. Dentro del contenedor no hay `az login`, así que en local Foundry se usa con `AZURE_FOUNDRY_API_KEY`.
