# Guía de despliegue en Azure

Cómo publicar el SDLC Agent Loop en Azure con lo que hay en `infra/`. El porqué de cada decisión está en [arquitectura-azure.md](arquitectura-azure.md); las etapas pendientes, en [plan-despliegue-azure.md](plan-despliegue-azure.md).

## Qué se publica

Una **Web App for Containers** (App Service Linux, 1 instancia) con la imagen del `Dockerfile`, que incluye FastAPI y el build de React en un mismo origen. Los usuarios entran con **Entra ID** (Easy Auth) y cada uno ve solo sus workspaces. Los datos van a **PostgreSQL** y los modelos se consumen desde **Microsoft Foundry**; a los dos se entra con la identidad administrada de la Web App, sin contraseñas ni API keys.

| Recurso | Lo crea `infra/main.bicep` | Notas |
|---|---|---|
| Log Analytics + Application Insights | Sí | Logs del contenedor y HTTP, y telemetría de la app (OpenTelemetry) |
| Container Registry (Basic) | Sí | La Web App baja la imagen con su identidad (`AcrPull`) |
| Storage Account + 3 shares de Azure Files | Sí | `artifacts`, `vault` y `data`, montados en `/app/...` |
| Key Vault (RBAC) | Sí | Secreto del App Registration y tokens de integraciones |
| PostgreSQL Flexible Server 16 + base `sdlc` | Sí (`POSTGRES=1`) | Solo autenticación Entra ID. Admins: la Web App y quien despliega |
| App Service Plan P1v3 + Web App | Sí | Always On, HTTPS only, TLS 1.2, health check `/api/health` |
| Easy Auth (Entra ID) | Sí | Requiere iniciar sesión; `/api/health` lo usa la plataforma |
| Rol en Foundry para la Web App | Si se indica `FOUNDRY_ACCOUNT_NAME` | `Cognitive Services OpenAI User` |
| Recurso de Foundry y despliegue del modelo | **No** | Se usan los existentes |
| App Registration de Entra ID | **No** (opcional: `deploy.sh entra-app`) | Con los roles `SDLC.Admin` y `SDLC.User` |

## Requisitos

- [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) con `az login`. No hace falta Docker local: la imagen se construye en Azure con `az acr build`.
- En el resource group: rol **Owner**, o **Contributor** + **User Access Administrator**, porque el template asigna roles a la identidad de la Web App.
- Un despliegue de modelo en Foundry y su endpoint.
- Para `entra-app` y `ENTRA_MANAGE_APP=1`: permiso para crear App Registrations o ser owner del existente. Si no lo tenés, lo hace el equipo de identidad (ver paso 2).

## Paso a paso

### 1. Configurar

```bash
cp infra/azure.env.example infra/azure.env     # no se versiona; no lleva secretos
```

Completá suscripción, resource group, región, `FOUNDRY_ENDPOINT`, `FOUNDRY_DEPLOYMENT` y, si querés que el rol de Foundry se asigne solo, `FOUNDRY_ACCOUNT_NAME` (y `FOUNDRY_RESOURCE_GROUP` si está en otro grupo).

### 2. App Registration de Entra ID

Si no existe y tenés permiso:

```bash
./infra/deploy.sh entra-app
```

Crea una app single tenant con los roles `SDLC.Admin` y `SDLC.User`, y exige asignación: solo entran los usuarios o grupos asignados. Copiá el Client ID que imprime a `ENTRA_CLIENT_ID`.

Si lo crea el equipo de identidad, pedí: single tenant, ID tokens habilitados, los dos App Roles, *Assignment required* = Sí y la Redirect URI que imprime `provision` (`https://<app>.azurewebsites.net/.auth/login/aad/callback`). En ese caso poné `ENTRA_MANAGE_APP=0`.

### 3. Crear la infraestructura

```bash
./infra/deploy.sh check       # herramientas, sesión, variables y compila el Bicep
./infra/deploy.sh what-if     # qué va a crear, sin aplicar
./infra/deploy.sh provision   # crea todo (5 a 10 minutos)
```

Con `ENTRA_MANAGE_APP=1`, `provision` además agrega la Redirect URI al App Registration y genera el client secret directo al Key Vault, sin mostrarlo. Con `0`, cargalo vos:

```bash
./infra/deploy.sh secret entra-client-secret
```

### 4. Publicar la aplicación

```bash
./infra/deploy.sh deploy
```

Construye la imagen en el ACR con un tag de fecha y hora, la asigna a la Web App y la reinicia. Cada `deploy` posterior publica una versión nueva. Para volver a una anterior: `az webapp config container set ... --container-image-name <acr>/sdlc-agent:<tag-anterior>`.

### 5. Migrar el historial local (opcional)

Si querés llevar a Azure las corridas y workspaces de un equipo local:

```bash
pip install -r requirements-azure.txt                 # psycopg, en el entorno local
./infra/deploy.sh migrate-db data/app.db --assign-owner-me
```

Abre el firewall de PostgreSQL solo para tu IP mientras dura, copia todo conservando los ids y vuelve a cerrar el firewall. Es idempotente: se puede repetir. `--assign-owner-me` te deja como dueño de los workspaces que no tenían dueño. Si no, solo los ve el admin. Al final imprime cómo subir `artifacts/` y `vault/` a Azure Files.

### 6. Asignar usuarios

En Entra ID > Enterprise applications > `sdlc-agent-<ambiente>` > Users and groups: asigná el rol `SDLC.Admin` a quienes administran y `SDLC.User` al resto (mejor por grupos).

### 7. Integraciones (opcional)

Los tokens van al Key Vault; el resto de la configuración, a `EXTRA_APP_SETTINGS_JSON`:

```bash
./infra/deploy.sh secret github-token
# en infra/azure.env:
#   KEYVAULT_SECRETS=GITHUB_TOKEN=github-token
#   EXTRA_APP_SETTINGS_JSON='{"GITHUB_OWNER":"mi-org"}'
./infra/deploy.sh provision
```

`provision` solo expone los secretos que ya existen en el Key Vault, para que una referencia rota no quede como valor de la variable.

## Verificación

1. Abrir la URL: debe pedir el login corporativo. Sin un rol asignado, Entra ID no deja entrar.
2. Lanzar una corrida corta y verla llegar en vivo (SSE).
3. Como usuario sin rol de admin, cambiar el LLM por rol desde la ruedita: debe responder 403. Como admin: funciona.
4. Con un segundo usuario: no ve los workspaces del primero, y abrir `/api/runs/<run_id>` de una corrida ajena da 404. El admin ve todo, pero si intenta cambiar un workspace ajeno recibe 403.
5. Reiniciar la Web App (`az webapp restart`): historial, artefactos y vault siguen ahí (PostgreSQL y Azure Files).
6. En Application Insights: requests, dependencias hacia Foundry y excepciones. En Log Analytics, `AppServiceConsoleLogs` tiene la salida del contenedor.
7. Logs en vivo: `./infra/deploy.sh logs`.

## Configuración que pone la infraestructura

| Variable | Valor | Por qué |
|---|---|---|
| `SDLC_AUTH_MODE` | `easyauth` | Exige la identidad de Entra ID en las rutas de datos ([api/auth.py](../src/sdlc_agent/api/auth.py)) |
| `SDLC_ADMIN_ROLE` | `SDLC.Admin` | Rol que puede cambiar la configuración global |
| `DATABASE_URL` | `postgresql://<web-app>@<servidor>:5432/sdlc?sslmode=require` | Sin contraseña: token de la identidad administrada ([storage/postgres.py](../src/sdlc_agent/storage/postgres.py)) |
| `SDLC_SQLITE_JOURNAL_MODE`, `SDLC_DB_PATH` | `DELETE`, `/app/data/app.db` | Solo con `POSTGRES=0`: SQLite sobre Azure Files, sin WAL |
| `KG_VAULT_DIR` | `/app/vault` | Sobre el share montado |
| `LLM_PROVIDER`, `LLM_MODEL` | `azure_foundry`, el despliegue | Sin API key: identidad administrada |
| `SHARED_ALLOW_SANDBOX` | `0` | No ejecutar en el servidor código generado por el LLM |
| `MAX_CONCURRENT_RUNS` | `4` | Ajustar según la cuota (TPM) del despliegue |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | del recurso | Activa la telemetría ([api/telemetry.py](../src/sdlc_agent/api/telemetry.py)) |

## Quién ve qué

La unidad de propiedad es el **workspace**: es de quien lo crea, y sus corridas, eventos, artefactos, vista previa y grafo de conocimiento también ([api/access.py](../src/sdlc_agent/api/access.py)).

| | Sus workspaces | Workspaces ajenos | Sin dueño (migrados) |
|---|---|---|---|
| Usuario (`SDLC.User`) | Ve y cambia | No existen (404) | No existen (404) |
| Admin (`SDLC.Admin`) | Ve y cambia | Ve; cambiar da 403 | Ve; cambiar da 403 |

El admin además cambia la configuración global (integraciones y LLM por rol). Toda corrida nueva tiene que ir a un workspace propio. El dashboard clásico (`/legacy`) no está disponible con Entra ID.

## Límites de esta versión

- **Una sola instancia.** Los eventos en vivo y las corridas activas viven en memoria. No subas la cantidad de instancias: escalar necesita Redis o Service Bus (etapa 5).
- **Un despliegue o reinicio corta las corridas en curso.** Quedan FAILED y se pueden continuar desde Historial. Conviene publicar fuera del horario de uso.
- **Red pública.** La Web App y los recursos aceptan tráfico público, con autenticación. PostgreSQL acepta conexiones desde servicios de Azure (regla `AllowAzureServices`), siempre con un token de Entra ID de un admin. Si la política exige red privada, hay que agregar VNet y Private Endpoints (plan, sección 3, punto 13).
- **La Web App es admin de PostgreSQL.** Es lo más simple para un piloto. Para producción, conviene un rol con permisos solo sobre la base `sdlc`.

## Probar la imagen en local

```bash
docker compose up --build        # http://localhost:8200
```

Dentro del contenedor no hay `az login`: para Foundry, usá `AZURE_FOUNDRY_API_KEY` en `.env`.

Para correr los tests contra PostgreSQL (además de SQLite):

```bash
pip install -r requirements-azure.txt pgserver
SDLC_TEST_POSTGRES=1 pytest evals/        # levanta un PostgreSQL local temporal
```
