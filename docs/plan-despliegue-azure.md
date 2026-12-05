# Despliegue en Azure: Web App con Entra ID y modelos en Foundry

Estado: etapa 0 implementada (proveedor `azure_foundry`, `Dockerfile`, `docker-compose.yml`). Infraestructura como código y script de despliegue listos (`infra/`, guía en [despliegue-azure.md](despliegue-azure.md)). Etapa 1 implementada en el backend (`api/auth.py`, `api/access.py`): cada usuario ve sus workspaces y el admin, todo en solo lectura; falta en el frontend marcar como solo lectura lo ajeno (la API ya lo rechaza). Etapa 2 implementada (`storage/postgres.py`, migración en `storage/migrate_to_postgres.py`, servidor en `infra/main.bicep`). Etapa 3, punto 1 (rutas configurables), implementado en `paths.py`. El resto, propuesta. Diagramas C4: [arquitectura-azure.md](arquitectura-azure.md).

Las rutas de módulos son relativas a `src/sdlc_agent/`.

## 1. Objetivo

Publicar el dashboard SDLC como una aplicación web corporativa:

- Ingreso con Microsoft Entra ID (cuenta corporativa).
- Cada usuario crea sus propios workspaces y ve solo su historial.
- Un rol admin ve todos los workspaces, corridas y artefactos (solo lectura).
- Los LLM se consumen desde modelos desplegados en Microsoft Foundry.
- El grafo de conocimiento sigue derivándose del vault (networkx); no se migra a una base de grafos en esta etapa.

## 2. Arquitectura objetivo

```mermaid
flowchart LR
    U[Usuario / Admin] -->|HTTPS| AFD[Front Door + WAF opcional]
    AFD --> APP[App Service Linux<br/>FastAPI + React dist<br/>Easy Auth Entra ID]
    APP -->|Managed Identity| FDY[Microsoft Foundry<br/>despliegues de modelos]
    APP -->|Managed Identity| PG[(PostgreSQL Flexible Server<br/>corridas, eventos, workspaces)]
    APP -->|mount| FILES[(Azure Files<br/>artifacts/ y vault/)]
    APP -->|Managed Identity| KV[Key Vault<br/>tokens GitHub, Jira, Langfuse]
    APP --> AI[Application Insights + Log Analytics]
    APP -->|HTTPS saliente| EXT[GitHub / Jira / Confluence]
```

Restricciones de la etapa 1:

- **Una sola instancia** del App Service. El hub de eventos (SSE) y el registro de corridas activas viven en memoria del proceso (`api/state.py`, `events.Hub`). Escalar a más instancias exige Redis o Service Bus (etapa posterior).
- Las corridas siguen ejecutándose en hilos dentro del mismo proceso. Un reinicio o despliegue corta las corridas en curso (quedan FAILED y se pueden continuar desde Historial).

## 3. Qué pedir al equipo de Azure (checklist de aprovisionamiento)

Pedir todo en una suscripción y un Resource Group dedicados (por ejemplo `rg-sdlc-agent-<ambiente>`), misma región para todo salvo que la cuota de modelos obligue a otra.

| # | Recurso | Configuración pedida | Para qué |
|---|---|---|---|
| 1 | **Resource Group** | Uno por ambiente (dev, prod). Tags de costo y dueño. | Contenedor de todo |
| 2 | **Entra ID: App Registration** | Single tenant. Redirect URI `https://<app>.azurewebsites.net/.auth/login/aad/callback` (y el dominio propio si hay). ID tokens habilitados. | Login de usuarios |
| 3 | **Entra ID: App Roles o grupos** | Roles `SDLC.Admin` y `SDLC.User` (o dos grupos de seguridad). Asignar usuarios y admins. Incluir `roles` o `groups` en el token. | Autorización (admin vs usuario) |
| 4 | **App Service Plan + Web App** | Linux, Python 3.12, P1v3 (o superior), **1 instancia**, Always On = On, HTTPS only, TLS 1.2+, identidad administrada asignada por el sistema. | Hosting |
| 5 | **Autenticación de App Service (Easy Auth)** | Proveedor Microsoft, "Require authentication", acción para no autenticados = redirigir al login. | Entra ID sin código de login propio |
| 6 | **Microsoft Foundry (recurso + proyecto)** | Recurso de Foundry (Azure AI Services) y un proyecto. Ver sección 5. | Modelos |
| 7 | **Despliegues de modelos en Foundry** | Al menos 1 despliegue de un modelo de chat apto para código y razonamiento; opcional 1 más económico. Tipo Global Standard (o Data Zone Standard si hay requisito de residencia). Cuota inicial 150K-300K TPM por modelo (estimación en sección 5). | LLM de los 6 roles |
| 8 | **Azure Database for PostgreSQL Flexible Server** | PostgreSQL 16, Burstable B2s (piloto) o General Purpose D2ds_v5 (prod), 32 GB, backup 7-14 días, autenticación Entra habilitada, solo acceso privado o firewall a la Web App. Base `sdlc`. | Corridas, eventos, workspaces, configuración |
| 9 | **Storage Account (StorageV2)** | Standard ZRS (o LRS en dev). Un **Azure Files share** de 100 GB montado en la Web App (`/mnt/data`) con carpetas `artifacts/` y `vault/`. | Artefactos y vault del grafo |
| 10 | **Key Vault** | Standard, RBAC habilitado. Secretos: token de GitHub, credenciales Atlassian, claves Langfuse, cualquier API key externa. | Secretos |
| 11 | **Application Insights + Log Analytics** | Workspace-based, retención 30-90 días. | Logs, métricas y trazas |
| 12 | **Asignaciones RBAC** (a la identidad administrada de la Web App) | Ver tabla más abajo. | Acceso sin claves |
| 13 | **Red** (si la política lo exige) | VNet con integración regional del App Service y Private Endpoints para PostgreSQL, Storage, Key Vault y Foundry. Salida permitida a `api.github.com`, `*.atlassian.net`, endpoint de Langfuse. | Aislamiento |
| 14 | **Opcional** | Azure Front Door + WAF, dominio propio y certificado, Azure Container Registry (solo si se despliega en contenedor). | Endurecimiento |

### Asignaciones RBAC (identidad administrada de la Web App)

| Recurso | Rol |
|---|---|
| Foundry (recurso de AI Services) | `Cognitive Services OpenAI User` (o `Azure AI User` según el tipo de despliegue) |
| Key Vault | `Key Vault Secrets User` |
| PostgreSQL | Usuario de base de datos Entra mapeado a la identidad administrada |
| Storage (si se usa Blob en el futuro) | `Storage Blob Data Contributor` |

### Información que hay que confirmar antes de pedir

1. Tenant, suscripción y región. La cuota de modelos de Foundry varía por región.
2. Qué modelos exactos están aprobados en la organización y su cuota disponible.
3. Si hay requisito de red privada (Private Endpoints) o puede ser acceso público con autenticación.
4. Quién será admin (usuarios o grupo de Entra).
5. Número de usuarios y corridas simultáneas esperadas (define cuota y SKU).
6. Dominio propio o `azurewebsites.net`.
7. Política de retención de corridas y artefactos, y si el admin puede ver su contenido completo.

## 4. Variables de aplicación (App Settings)

| Variable | Valor |
|---|---|
| `SDLC_AUTH_MODE` | `easyauth` |
| `SDLC_ADMIN_ROLE` | `SDLC.Admin` |
| `DATABASE_URL` | Cadena de PostgreSQL con autenticación Entra |
| `SDLC_DATA_DIR`, `ARTIFACTS_DIR`, `VAULT_DIR` | Rutas bajo `/mnt/data` |
| `LLM_PROVIDER` | `azure_foundry` |
| `AZURE_FOUNDRY_ENDPOINT` | Endpoint del recurso de Foundry |
| `AZURE_FOUNDRY_API_VERSION` | Versión de API vigente del servicio |
| `LLM_MODEL` | Nombre del **despliegue** en Foundry (no del modelo base) |
| `LLM_PROVIDER_<ROL>` / `LLM_MODEL_<ROL>` | Opcional: modelo distinto por rol (ya soportado por `llm.resolve_role_model`) |
| `SHARED_ALLOW_SANDBOX` | `0` (no ejecutar código generado en el servidor) |
| `MAX_CONCURRENT_RUNS` | Según cuota de modelos (por ejemplo 4) |
| `GITHUB_*`, `JIRA_*`, `CONFLUENCE_*`, `LANGFUSE_*` | Referencias a Key Vault (`@Microsoft.KeyVault(...)`) |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | De Application Insights |

## 5. Modelos en Foundry

### Cambio de código necesario

`llm/factory.py` hoy soporta `openai`, `anthropic`, `groq`, `google_genai`, `ollama`, `claude_code` y `copilot`. No existe un proveedor de Azure. Hay que agregar `azure_foundry`:

- Cliente de chat de LangChain para Azure/Foundry (por ejemplo `AzureChatOpenAI` o el cliente OpenAI-compatible del endpoint de Foundry).
- Autenticación con `DefaultAzureCredential` y un proveedor de tokens para el ámbito de Cognitive Services, en vez de API key. En Azure usa la identidad administrada; en local usa `az login`.
- Registrarlo en `_KEY_ENV_BY_PROVIDER` (sin key requerida), en `workspace_config.PROVIDERS`, en `CONTEXT_BUDGET_BY_PROVIDER` y en la ruedita de configuración de LLM del dashboard.
- Nueva dependencia: `azure-identity` (y el paquete de LangChain que corresponda) en `requirements.txt`.
- Pruebas con `FakeLLM` y una prueba de `get_llm` con el proveedor nuevo (sin red).

### Estimación de cuota

Cada corrida ejecuta 5 o 6 fases. Cada fase puede reintentar hasta 3 veces (más los intentos extra al continuar una corrida fallida) y hay hasta 2 ciclos del Review gate que repiten Implement y Review. El contexto de entrada crece con los documentos previos (4K-30K tokens por llamada, según el presupuesto del rol).

Orden de magnitud: 100K-500K tokens por corrida. Con 4 corridas simultáneas y llamadas distribuidas en unos minutos, 150K-300K TPM por despliegue es un punto de partida razonable. Es una estimación: hay que medirla con el evento `usage` de las primeras corridas reales y ajustar.

Pedir además una cuota de solicitudes por minuto (RPM) coherente con ese TPM y confirmar el comportamiento ante 429 (el código reintenta la llamada 2 veces con espera de 2 s y 8 s).

## 6. Cambios de código por etapa

### Etapa 0: proveedor Foundry (independiente del resto)

1. Proveedor `azure_foundry` en `llm/factory.py`, `workspace_config.py` y `requirements.txt` (ver sección 5).
2. Prueba local contra un despliegue real con `az login`.

### Etapa 1: autenticación y propiedad de los datos

1. Nuevo `api/auth.py`: lee la identidad que inyecta Easy Auth (`X-MS-CLIENT-PRINCIPAL`, `X-MS-CLIENT-PRINCIPAL-ID`) y la expone como dependencia de FastAPI con `user_id`, `name` y `is_admin`.
   - Solo confiar en esas cabeceras si `SDLC_AUTH_MODE=easyauth`; la Web App no debe ser accesible por otra ruta que salte Easy Auth.
   - En local, modo de desarrollo con un usuario fijo.
2. `storage/db.py`: columna `owner_id` en `projects` (y `owner_id` en `runs` para consultas directas). Migración aditiva como el resto (`_ensure_column`).
3. Autorización en todas las rutas que tocan datos, filtrando por dueño salvo admin:
   - `api/routers/projects.py`: listar, crear, editar, duplicar, probar LLM.
   - `api/routers/runs.py`: iniciar corrida, listar, detalle, eventos, artefactos, vista previa, tests, continuar, aprobación, intervención.
   - `api/routers/knowledge.py`: vault global y de cada workspace.
   - `api/sse.py`: el stream de eventos solo entrega corridas del usuario (admin: todas, solo lectura).
   - `api/routers/integrations.py`, `llm_config.py`: configuración global solo para admin.
4. Sustituir `shared_mode.py` y el login por código de acceso; `AccessGate` en el frontend pasa a depender de la sesión de Easy Auth.
5. Frontend: mostrar el usuario, y quitar el selector de workspace de otros usuarios.
6. Pruebas: un usuario no puede leer eventos, artefactos, vista previa ni workspace de otro (404 o 403); el admin sí, pero no puede modificar.

### Etapa 2: PostgreSQL

El acceso a datos usa `sqlite3` directo en varios módulos (`storage/db.py`, `events.Recorder`, `resume.py`, `orchestrator.py`, `replay_db.py`, `import_recordings.py`, `integration_settings.py`) y `PRAGMA journal_mode=WAL`.

1. Capa de acceso a datos con driver `psycopg` y una conexión por solicitud o por corrida.
2. Traducir el esquema (`SCHEMA` en `storage/db.py`) y las consultas (placeholders `%s`, tipos, `AUTOINCREMENT`).
3. Migrar los datos existentes con un script de una sola vez (corridas, eventos, workspaces).
4. Pruebas existentes: parametrizar para correr contra SQLite local y PostgreSQL.

SQLite sobre un Azure Files montado no es una buena opción, porque WAL no funciona bien sobre sistemas de archivos de red y hay varios escritores. Por eso PostgreSQL va en la etapa 2 y no se deja SQLite como solución de piloto prolongado.

### Etapa 3: almacenamiento y admin

1. Rutas configurables: `ARTIFACTS_DIR`, `VAULT_DIR` y `SDLC_DATA_DIR` apuntando al share montado (hoy son rutas relativas a la carpeta del proyecto).
2. Vista de admin: `GET /api/admin/projects` y `GET /api/admin/runs` con dueño, estado y fechas, y una pestaña "Administración" en el frontend visible solo para `SDLC.Admin`.
3. Registro de auditoría de accesos del admin a corridas ajenas.

### Etapa 4: endurecimiento

1. Heartbeat periódico en el SSE para evitar el cierre por inactividad del front end de App Service (alrededor de 230 s).
2. Límites por usuario: corridas por día, corridas simultáneas, tamaño del requerimiento.
3. Retención configurable de corridas y artefactos.
4. Cabeceras de seguridad, CORS cerrado, y revisión de `/api/health`.
5. Sandbox de tests apagado (`SHARED_ALLOW_SANDBOX=0`) o movido a un contenedor aislado.
6. Alertas en Application Insights: errores 5xx, 429 del modelo, corridas FAILED.

### Etapa 5 (cuando haya más de una instancia o más carga)

1. Redis o Service Bus para eventos en tiempo real y registro de corridas activas.
2. Worker separado (Container Apps job o cola) para ejecutar las corridas fuera del proceso web.
3. Evaluar Cosmos DB for Apache Gremlin solo si hace falta consultar el grafo entre workspaces.

## 7. Orden recomendado y criterios de aceptación

| Orden | Entrega | Criterio de aceptación |
|---|---|---|
| 1 | Aprovisionamiento (sección 3) y proveedor Foundry (etapa 0) | Una corrida completa en local contra Foundry con `az login` |
| 2 | Etapa 1 (auth y propiedad) | Dos usuarios no ven datos del otro; el admin ve todo en solo lectura |
| 3 | Etapa 2 (PostgreSQL) | La suite de pruebas pasa contra PostgreSQL; el historial migrado se ve igual |
| 4 | Etapa 3 (storage y admin) | Reinicio de la Web App sin pérdida de artefactos ni vault; pestaña de admin funcional |
| 5 | Etapa 4 (endurecimiento) | SSE estable por más de 10 minutos; límites y alertas verificados |

Verificación en el ambiente desplegado:

1. Iniciar sesión con un usuario normal y con un admin.
2. Crear un workspace, lanzar una corrida y ver el historial.
3. Con otro usuario, intentar abrir el `run_id` del primero por URL directa: debe fallar.
4. Provocar un FAILED y continuarlo desde Historial.
5. Reiniciar la Web App y comprobar que historial, artefactos y vault siguen.
6. Revisar en Application Insights los eventos de `usage` y el consumo de TPM del despliegue en Foundry.

## 8. Fuera de alcance de este plan

- Migración del grafo a una base de grafos.
- Escala horizontal (varias instancias) y ejecución de corridas en workers.
- Ejecución de código generado en el servidor.
- Roles personalizados por workspace (ver `docs/plan-roles-personalizados.md`).
