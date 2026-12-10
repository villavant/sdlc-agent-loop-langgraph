# HOW TO USE

Guía para dejar funcionando esta demo en una carpeta nueva, partiendo del repo (o del ZIP),
usando **GitHub Copilot sin API key**: el proyecto le habla al CLI `copilot`
que ya esté logueado en tu máquina (`LLM_PROVIDER=copilot`, ver
[llm/copilot.py](src/sdlc_agent/llm/copilot.py)).

Qué es el proyecto y cómo está armado: [README.md](README.md).

## Vista general

```mermaid
flowchart TD
    A["1. Requisitos: Python, Node, cuenta con Copilot"] --> B["2. Instalar el CLI de Copilot"]
    B --> C["3. copilot login"]
    C --> D["4. Clonar el repo (o ZIP) y crear el venv"]
    D --> E["5. pip install -r requirements.txt<br/>(backend)"]
    E --> F["6. npm install + npm run build<br/>(frontend)"]
    F --> G["7. .env.example a .env"]
    G --> H{"8. copilot -p responde OK?"}
    H -- Si --> I["9. python server.py"]
    H -- No --> J["Seccion Problemas frecuentes"]
    J --> H
    I --> K["10. http://127.0.0.1:8200<br/>Workspace, Ejecutar"]
```

## 1. Requisitos

| Qué | Para qué | Cómo verificar |
|---|---|---|
| Python 3.11 o superior | Backend (FastAPI + LangGraph) | `python --version` |
| Node.js 22 o superior | Dependencias del frontend y, si eliges npm, el CLI de Copilot | `node --version` |
| Cuenta de GitHub con Copilot activo (Free sirve) | El LLM | github.com/settings/copilot |
| PowerShell 7 (solo Windows) | Lo pide el CLI de Copilot | `pwsh --version` (si falta: `winget install Microsoft.PowerShell`) |

Notas:

- Si tu Copilot viene de una **organización**, el administrador tiene que tener
  habilitado **Copilot CLI**. Si está deshabilitado, el CLI no funciona aunque
  la licencia exista.
- Git solo hace falta si clonas el repositorio en vez de usar el ZIP.
- Los comandos de abajo son de **Windows (PowerShell)**. En macOS/Linux cambian
  solo la activación del venv (`source .venv/bin/activate`), `python3` en vez de
  `python` y `cp` en vez de `Copy-Item`.

## 2. Instalar el CLI de GitHub Copilot

Elige **una** opción.

```powershell
# Opción A: WinGet (no requiere Node)
winget install GitHub.Copilot

# Opción B: npm (requiere Node 22+)
npm install -g @github/copilot
```

Cierra y vuelve a abrir la terminal, y verifica:

```powershell
copilot --version
```

Si WinGet o npm están bloqueados en tu laptop, baja el ejecutable de
<https://github.com/github/copilot-cli/releases>, descomprímelo y apunta a él
con `COPILOT_BIN` en el `.env` (paso 7).

> En macOS: `brew install --cask copilot-cli`. En Linux:
> `curl -fsSL https://gh.io/copilot-install | bash`.

## 3. Iniciar sesión en Copilot

```powershell
copilot login
```

Se abre el navegador (o muestra un código de dispositivo para
<https://github.com/login/device>). Si tu organización usa SSO, pulsa
**Authorize** en la organización. La sesión queda guardada en el Administrador
de credenciales de Windows; no hay que repetirlo.

También puedes entrar desde dentro del CLI: ejecuta `copilot` y escribe
`/login`, y sal con `/exit`.

**Alternativa sin navegador** (laptops restrictivas): crea un token
fine-grained en <https://github.com/settings/personal-access-tokens/new>, con
**Resource owner = tu cuenta personal** (no una organización) y el permiso de
cuenta **Copilot Requests**, y ponlo en el `.env` como `COPILOT_GITHUB_TOKEN`
(paso 7). Un token clásico (`ghp_...`) no sirve.

## 4. Obtener el proyecto y crear el entorno de Python

```powershell
# Opción A: clonar (repo privado: necesitas acceso y `gh auth login` o credenciales de git)
git clone https://github.com/villavant/sdlc-agent-loop-langgraph.git
# Opción B: ZIP
Expand-Archive .\sdlc-agent-loop-langgraph.zip -DestinationPath .

cd .\sdlc-agent-loop-langgraph

python -m venv .venv
.venv\Scripts\Activate.ps1
```

Si `Activate.ps1` da un error de política de ejecución:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

El prompt debe mostrar `(.venv)`. Todos los comandos de Python de esta guía se
ejecutan con el venv activado.

## 5. Dependencias del backend

```powershell
pip install -r requirements.txt
pip install -e .     # el paquete src/sdlc_agent, para las CLIs python -m sdlc_agent…
```

Instala FastAPI, LangChain/LangGraph, los conectores de cada proveedor de LLM,
networkx, pypdf y pytest. Tarda unos minutos la primera vez.

## 6. Dependencias del frontend

```powershell
cd frontend
npm install
npm run build
cd ..
```

`npm run build` genera `frontend/dist/`, que es lo que sirve el servidor. **El
repo (y el ZIP) ya trae `frontend/dist/` compilado**: si no tienes Node o `npm` está
bloqueado por el proxy, puedes saltarte este paso y el dashboard funciona igual.
Solo lo necesitas si vas a modificar `frontend/src/`.

Si PowerShell dice que la ejecución de scripts está deshabilitada (`npm.ps1`),
usa `npm.cmd install` y `npm.cmd run build`, o aplica el
`Set-ExecutionPolicy` del paso 4.

## 7. Configurar el `.env`

```powershell
Copy-Item .env.example .env
```

El `.env.example` ya viene con Copilot como proveedor:

```ini
LLM_PROVIDER=copilot
LLM_MODEL=auto
```

- `auto` es el único modelo que acepta Copilot Free. Con un plan pago puedes
  poner un modelo concreto (los disponibles se ven con `/model` dentro del CLI).
- No hace falta ninguna API key: `GROQ_API_KEY`, etc. pueden quedar vacías.
- Solo si el CLI no está en el PATH: `COPILOT_BIN=C:\ruta\al\copilot.exe`.
- Solo si no usaste `copilot login`: `COPILOT_GITHUB_TOKEN=<token del paso 3>`.
- Si tu red usa proxy: `HTTPS_PROXY`, `HTTP_PROXY` y, con inspección TLS,
  `NODE_EXTRA_CA_CERTS` (ver Problemas frecuentes).

El proyecto le quita `GH_TOKEN` y `GITHUB_TOKEN` al subproceso de Copilot, para
que el token que se usa para publicar en GitHub no le gane al login de Copilot.
**Nunca compartas tu `.env`**: tiene tus claves.

## 8. Probar que Copilot responde

Antes de levantar la demo, verifica el CLI aislado:

```powershell
copilot -p "Responde solo: OK" --model auto --available-tools ""
```

Debe imprimir `OK`. Cada llamada del pipeline lanza el CLI como subproceso, de
un solo turno y sin herramientas:

```mermaid
sequenceDiagram
    participant G as Grafo LangGraph (por fase)
    participant C as ChatCopilot (llm/copilot.py)
    participant CLI as copilot (subproceso)
    participant GH as GitHub Copilot
    G->>C: mensajes (system + contexto)
    C->>C: quita GH_TOKEN y GITHUB_TOKEN del entorno
    C->>CLI: prompt por stdin, carpeta temporal vacia
    CLI->>GH: sesion de login o COPILOT_GITHUB_TOKEN
    GH-->>CLI: respuesta en streaming
    CLI-->>C: eventos JSON
    C-->>G: tokens al dashboard por SSE
```

## 9. Levantar el servidor

```powershell
python server.py
```

Abre <http://127.0.0.1:8200>. Otras opciones: `--port 8080`, `--host 0.0.0.0`
(para que otros equipos de la red entren; ver "Taller en grupo" en el
[README](README.md)).

La primera vez el proyecto arranca **sin corridas ni conocimiento previo**: el
historial y el grafo de conocimiento están vacíos, y la base `data/app.db` y las
carpetas `artifacts/` y `vault/` se llenan solas con lo que corras.

## 10. Tu primera corrida

El dashboard tiene cuatro pestañas: **Workspace**, **Ejecutar**, **Historial** y
**Conocimiento**.

1. **Workspace, paso 1.** Elige **Crear uno nuevo**, ponle nombre (por ejemplo
   `Grupo A · Alerta de consumo`) y pulsa **Crear**. Un workspace es el espacio
   de tu equipo: 1 workspace = 1 producto.
2. **Workspace, paso 2.** Elige **Usar la preestablecida y correr** para empezar
   rápido, o **Personalizar a partir de ella** para recorrer, paso a paso:
   Constitution, Agentes, Skills, Guardrails, Intentos, Aprobaciones humanas y
   LLM. Lo que cambies se guarda con **Guardar workspace** y aplica desde la
   próxima corrida.
3. **Ejecutar.** Escribe un requerimiento corto, por ejemplo:
   *"Un endpoint que reciba un CSV de transacciones y devuelva un resumen por
   categoría"*. Elige el stack la primera vez (queda fijo para ese workspace),
   deja el modo en **Live** y pulsa **Iniciar**.
4. Las 6 fases (Specify, Plan, Tasks, Implement, Review, Deploy) corren en
   secuencia, con el loop del Review gate si QA bloquea. Los archivos quedan en
   `artifacts/<corrida>/`.
5. **Historial** y **Conocimiento** muestran las corridas pasadas y el grafo de
   requisitos, tareas y hallazgos.

## Problemas frecuentes

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| `No se encontró el CLI de GitHub Copilot` | `copilot` no está en el PATH | Reabre la terminal o define `COPILOT_BIN` en `.env` |
| `GitHub Copilot falló: ...` | Sin sesión, sin licencia o CLI deshabilitado por la organización | Repite `copilot login`; revisa con el administrador de GitHub |
| `model "..." is not accessible` o `Model "..." is not available` | El modelo que eligió `auto` o el que pusiste no está disponible en tu plan | Reintenta; o fija otro `LLM_MODEL` de los que lista `/model` |
| Una fase falla por formato (`REVIEW_GATE`, `ARCHIVO:`) | El modelo no respetó el protocolo | El pipeline reintenta solo; si insiste, vuelve a correr |
| `Activate.ps1` o `npm.ps1` no se pueden ejecutar | Política de ejecución de PowerShell | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, o `npm.cmd` |
| `pip install` falla o se cuelga | Proxy bloquea PyPI | `pip install --proxy http://usuario@proxy:puerto -r requirements.txt` o `--index-url` interno |
| `npm install` falla | Proxy bloquea npm | Salta el paso 6: el ZIP ya trae `frontend/dist/` |
| `SSL` / `CERTIFICATE_VERIFY_FAILED` | Proxy con inspección TLS | Exporta la CA corporativa en PEM y define `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE` y `NODE_EXTRA_CA_CERTS` |
| El CLI no conecta | Proxy para Node | Define `HTTPS_PROXY` y `HTTP_PROXY` en la terminal (o en `.env`) antes de correr |
| `Address already in use` | El puerto 8200 está ocupado | `python server.py --port 8080` |
| El dashboard dice que no hay build | Falta `frontend/dist/` | Ejecuta el paso 6 |

Las variables de proxy y CA se pueden poner en `.env` o en la terminal:

```powershell
$env:HTTPS_PROXY = "http://proxy.empresa:8080"
$env:NODE_EXTRA_CA_CERTS = "C:\certs\ca-corporativa.pem"
```

## Otros proveedores de LLM

Si Copilot no está disponible, cambia solo `LLM_PROVIDER` y `LLM_MODEL` en `.env`:

- **Ollama** (100 % local, sin internet tras descargar el modelo): instala
  <https://ollama.com>, `ollama pull llama3.1`, `LLM_PROVIDER=ollama`,
  `LLM_MODEL=llama3.1`.
- **Claude Code** (plan de Claude): `LLM_PROVIDER=claude_code`, `LLM_MODEL=sonnet`.
- **Groq / OpenAI / Anthropic / Gemini**: elige proveedor y modelo, y completa su API key.

También se puede elegir un LLM distinto por rol (ruedita del dashboard) o por
workspace (pestaña Workspace, paso LLM).

## Red de seguridad: modo replay

Sin LLM ni conexión se puede volver a ver una corrida ya guardada: pestaña
**Historial** del dashboard, o por consola:

```powershell
python server.py --mode replay --file recordings\<corrida>.jsonl
```

## Verificar la instalación (opcional)

```powershell
pytest evals/
```

Los evals corren sin LLM ni red; todos deben pasar.

## Checklist rápido

- [ ] `python --version` (3.11+) y `node --version` (22+)
- [ ] `copilot --version` responde y `copilot login` hecho
- [ ] Repo clonado (o ZIP descomprimido) y venv activo `(.venv)`
- [ ] `pip install -r requirements.txt` sin errores
- [ ] `npm install` y `npm run build` en `frontend/` (o saltados: el ZIP trae `dist/`)
- [ ] `.env` creado desde `.env.example` con `LLM_PROVIDER=copilot` y `LLM_MODEL=auto`
- [ ] `copilot -p "Responde solo: OK" --model auto --available-tools ""` imprime `OK`
- [ ] `python server.py` abre <http://127.0.0.1:8200> y una corrida **Live** completa
