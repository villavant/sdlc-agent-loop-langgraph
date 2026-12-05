"""Configuración editable desde la ruedita: integraciones (GitHub, Jira,
Confluence) y los puntos de control humano del pipeline.

Cada valor se resuelve en este orden:
  1. override guardado desde el dashboard (tabla `integration_config` de
     `app/db.py`, panel "Integraciones" de la ruedita);
  2. variable de entorno / `.env`;
  3. default del campo.

Los secretos (tokens) solo se leen de `.env`: el dashboard muestra si están
configurados, pero nunca los recibe, guarda ni devuelve.

`INTEGRATION_OVERRIDES=off` ignora la tabla (lo usan los evals, para que una
integración prendida desde el dashboard no publique nada real en un test).
"""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Field:
    key: str
    section: str
    label: str
    type: str = "text"  # text | bool
    default: str = ""
    secret: bool = False
    help: str = ""


SECTIONS = [
    {"id": "llm", "title": "Contexto del LLM", "description": "Presupuesto de tokens de entrada por fase: la línea de referencia del visor de contexto y del puntaje de Presupuesto."},
    {"id": "human", "title": "Humano en el loop", "description": "Puntos donde el pipeline se pausa para que una persona decida."},
    {"id": "github", "title": "GitHub", "description": "Publica cada corrida aprobada como Pull Request en el repo del workspace."},
    {"id": "atlassian", "title": "Cuenta de Atlassian", "description": "Credenciales compartidas por Jira y Confluence."},
    {"id": "jira", "title": "Jira", "description": "Crea una Historia por cada requisito RF-xx al terminar Specify."},
    {"id": "confluence", "title": "Confluence", "description": "Publica los documentos de la corrida: requisitos como página principal y el resto como subpáginas."},
    {"id": "cerebro", "title": "Cerebro CIX (MCP)", "description": "Usa una Solución del cerebro como requerimiento (con su Decisión, requisitos de salida, sistemas y guías) y, al terminar, le devuelve un Entregable pendiente de aprobación."},
]

FIELDS = [
    Field("CONTEXT_TOKEN_BUDGET", "llm", "Presupuesto de contexto (tokens)",
          help="Vacío = según el proveedor de cada rol (Groq y Ollama 8K, Copilot 64K, OpenAI/Gemini 128K, Anthropic y Claude Code 200K). Un workspace puede fijar el suyo."),
    Field("HUMAN_ON_BLOCK", "human", "Intervenir cuando el Review gate bloquea", "bool", "true",
          help="Tras 2 bloqueos seguidos de QA, la corrida se pausa: dar indicaciones y reintentar, aceptar el riesgo o cortar."),
    Field("REQUIRE_APPROVAL", "human", "Aprobar antes de Deploy", "bool", "false",
          help="Si el Review gate autoriza, una persona aprueba o rechaza el Deploy."),
    Field("APPROVAL_TIMEOUT_SECONDS", "human", "Tiempo de espera (segundos)", default="900",
          help="Sin respuesta en ese tiempo: la intervención corta la corrida y el Deploy se rechaza."),
    Field("GITHUB_SYNC", "github", "Activado", "bool", "true"),
    Field("GITHUB_TOKEN", "github", "Token", secret=True, help="Permisos: Administration, Contents, Pull requests y Workflows (Read and write)."),
    Field("GITHUB_OWNER", "github", "Dueño (usuario u organización)", help="Vacío = el usuario del token."),
    Field("GITHUB_REPO_PREFIX", "github", "Prefijo del repo", default="cix-sdlc-"),
    Field("GITHUB_REPO_PRIVATE", "github", "Repos privados", "bool", "true"),
    Field("GITHUB_CI_WORKFLOW", "github", "Agregar GitHub Actions con los tests", "bool", "true"),
    Field("ATLASSIAN_URL", "atlassian", "URL del sitio", help="Ej. https://tu-sitio.atlassian.net"),
    Field("ATLASSIAN_EMAIL", "atlassian", "Correo de la cuenta"),
    Field("ATLASSIAN_API_TOKEN", "atlassian", "Token de API", secret=True, help="id.atlassian.com/manage-profile/security/api-tokens"),
    Field("JIRA_SYNC", "jira", "Activado", "bool", "true"),
    Field("JIRA_PROJECT_KEY", "jira", "Clave del proyecto", help="Ej. SCRUM"),
    Field("JIRA_STORY_ISSUE_TYPE", "jira", "Tipo de issue", default="Story", help="Tal como aparece en Jira (Story, Historia…)."),
    Field("CONFLUENCE_SYNC", "confluence", "Activado", "bool", "true"),
    Field("CONFLUENCE_SPACE_KEY", "confluence", "Clave del espacio", help="Ej. CIX"),
    Field("CONFLUENCE_PARENT_PAGE_ID", "confluence", "Página padre (ID)", help="Vacío = la home del espacio."),
    Field("CONFLUENCE_CHILD_PAGES", "confluence", "Publicar también Arquitectura, Tareas, QA y Deployment como subpáginas", "bool", "true"),
    Field("CEREBRO_SYNC", "cerebro", "Activado", "bool", "true"),
    Field("CEREBRO_MCP_DIR", "cerebro", "Carpeta del cerebro",
          help="Ej. /Users/tu-usuario/Desktop/cerebro-cix-prototipo (se lanza su MCP por stdio con su .venv)."),
    Field("CEREBRO_MCP_URL", "cerebro", "URL del MCP (opcional)",
          help="En vez de la carpeta: Streamable HTTP, ej. http://127.0.0.1:8765/mcp"),
    Field("CEREBRO_MCP_TOKEN", "cerebro", "Token del MCP", secret=True,
          help="Authorization: Bearer … del MCP por HTTP. Define el perfil. Se crea en el back office del cerebro: Cerebros > Conexiones MCP."),
    Field("CEREBRO_MCP_PYTHON", "cerebro", "Python del cerebro (opcional)", help="Vacío = <carpeta>/.venv/bin/python"),
    Field("CEREBRO_PERFIL", "cerebro", "Perfil",
          help="Solo por carpeta (stdio): p2p, ahorro, admin… Vacío = solo lo transversal. Por URL, el perfil lo define el token."),
    Field("CEREBRO_USER", "cerebro", "Usuario (opcional)", help="BRAIN_USER del cerebro, para su registro de accesos."),
    Field("CEREBRO_BACKEND", "cerebro", "Arquitectura (opcional)", help="A, B o C. Vacío = la del .env del cerebro."),
    Field("CEREBRO_DEVOLVER", "cerebro", "Devolver un Entregable al cerebro al terminar", "bool", "true",
          help="Solo si la corrida pasó el Review gate. Queda pendiente de aprobación en el cerebro."),
]

FIELDS_BY_KEY = {f.key: f for f in FIELDS}
EDITABLE_KEYS = {f.key for f in FIELDS if not f.secret}
_OFF = ("off", "0", "false", "no")


def overrides():
    if os.environ.get("INTEGRATION_OVERRIDES", "on").strip().lower() in _OFF:
        return {}
    try:
        from sdlc_agent.storage import db as _db

        # `db_path` explícito: respeta un DB_PATH monkeypatcheado en tests (ver llm.py)
        return _db.get_integration_overrides(db_path=_db.DB_PATH)
    except Exception:  # noqa: BLE001 - base sin crear, etc.: se usa solo .env
        return {}


def resolve(key, ov=None):
    """`(valor, origen)` con origen `dashboard` | `env` | `default`."""
    field = FIELDS_BY_KEY.get(key)
    if field is not None and not field.secret:
        ov = overrides() if ov is None else ov
        if key in ov:
            return ov[key], "dashboard"
    env_value = os.environ.get(key, "").strip()
    if env_value:
        return env_value, "env"
    return (field.default if field else ""), "default"


def value(key, ov=None):
    return resolve(key, ov)[0].strip()


def is_on(key, ov=None):
    return value(key, ov).lower() not in _OFF


def normalize(key, raw):
    """Valor a guardar para `key` desde el dashboard (`None` = volver a .env)."""
    if raw is None:
        return None
    field = FIELDS_BY_KEY[key]
    if field.type == "bool":
        if isinstance(raw, str):
            raw = raw.strip().lower() not in _OFF + ("",)
        return "true" if raw else "false"
    return str(raw).strip()
