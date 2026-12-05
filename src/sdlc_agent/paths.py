"""Rutas del proyecto, en un solo lugar.

El código vive en `src/sdlc_agent/`, pero los datos y el contenido siguen en la
raíz del proyecto (`constitutions/`, `skills/`, `artifacts/`, `vault/`,
`data/`, `recordings/`, `frontend/dist/`). Todo módulo que necesite una de esas
carpetas la toma de acá en vez de calcularla con `__file__`.

Variables de entorno (opcionales; sin ellas todo queda bajo la raíz, como en
local):

- `SDLC_HOME`: raíz del proyecto (default: dos niveles arriba de `src/sdlc_agent`).
- `SDLC_DATA_DIR`: carpeta de la base SQLite (default: `<raíz>/data`).
- `SDLC_DB_PATH`: archivo de la base (default: `<SDLC_DATA_DIR>/app.db`).
- `KG_VAULT_DIR`: vault del grafo de conocimiento (default: `<raíz>/vault`).

En Azure (Web App for Containers) la raíz es `/app` y `artifacts/`, `vault/` y
`data/` son puntos de montaje de Azure Files: ver `docs/despliegue-azure.md`.
"""

import os

PROJECT_ROOT = os.path.abspath(
    os.environ.get("SDLC_HOME") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
)

# contenido versionado con el proyecto (solo lectura)
CONSTITUTIONS_DIR = os.path.join(PROJECT_ROOT, "constitutions")
SKILLS_DIR = os.path.join(PROJECT_ROOT, "skills")
RECORDINGS_DIR = os.path.join(PROJECT_ROOT, "recordings")
FRONTEND_DIST = os.path.join(PROJECT_ROOT, "frontend", "dist")
LEGACY_DASHBOARD = os.path.join(PROJECT_ROOT, "dashboard.html")
ENV_FILE = os.path.join(PROJECT_ROOT, ".env")

# .env antes de leer las variables de abajo (env.py solo usa ENV_FILE, ya definido)
from sdlc_agent.config import env  # noqa: E402,F401

# datos que escribe la aplicación (persistentes)
DATA_DIR = os.environ.get("SDLC_DATA_DIR") or os.path.join(PROJECT_ROOT, "data")
DB_PATH = os.environ.get("SDLC_DB_PATH") or os.path.join(DATA_DIR, "app.db")
ARTIFACTS_DIR = os.path.join(PROJECT_ROOT, "artifacts")
VAULT_DIR = os.environ.get("KG_VAULT_DIR") or os.path.join(PROJECT_ROOT, "vault")
