"""Acceso a datos: corridas, eventos, workspaces y configuración.

Dos motores, misma API:
- **SQLite** (default, local y tests): `SDLC_DB_PATH`, o `data/app.db`.
- **PostgreSQL** (Azure): si existe `DATABASE_URL`; ver `storage/postgres.py`.
  En ese caso el argumento `db_path` de las funciones se ignora.

Todo el SQL del proyecto pasa por `connect()` y se escribe en el dialecto común
(placeholders `?`, `ON CONFLICT ... DO UPDATE`), que los dos motores aceptan.

Reemplaza el `recordings/<run_id>.jsonl` como backend de persistencia del
log de eventos (los archivos .jsonl existentes no se borran — quedan como
archivo histórico y se importan una vez a esta base, ver import_recordings.py).
Los artefactos generados (código, markdown) siguen escribiéndose directo a
disco en artifacts/<run_id>/ — esta base solo guarda metadata de la corrida
y su log de eventos, no el contenido de los archivos generados.
"""

import json
import os
import sqlite3
from datetime import datetime, timezone

from sdlc_agent import paths
from sdlc_agent.storage import postgres

# SDLC_DB_PATH permite apuntar a otra base (tests, demos en scratch) sin tocar el historial real
DB_PATH = paths.DB_PATH

# WAL (default) necesita memoria compartida entre procesos: no funciona bien sobre
# un sistema de archivos de red (Azure Files/SMB). En Azure se usa DELETE.
_JOURNAL_MODES = {"WAL", "DELETE", "TRUNCATE", "PERSIST"}


def journal_mode():
    mode = os.environ.get("SDLC_SQLITE_JOURNAL_MODE", "").strip().upper() or "WAL"
    if mode not in _JOURNAL_MODES:
        raise ValueError(f"SDLC_SQLITE_JOURNAL_MODE debe ser uno de: {', '.join(sorted(_JOURNAL_MODES))}")
    return mode

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id          TEXT PRIMARY KEY,
    created_at      TEXT NOT NULL,
    mode            TEXT NOT NULL DEFAULT 'live',
    requirement     TEXT,
    provider        TEXT,
    model           TEXT,
    status          TEXT NOT NULL DEFAULT 'running',
    blocked         INTEGER,
    artifact_count  INTEGER,
    elapsed_seconds REAL,
    artifacts_dir   TEXT,
    project_id      TEXT
);

CREATE TABLE IF NOT EXISTS events (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id  TEXT NOT NULL REFERENCES runs(run_id),
    seq     INTEGER NOT NULL,
    type    TEXT NOT NULL,
    ts      TEXT NOT NULL,
    phase   TEXT,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_run_seq ON events(run_id, seq);

-- owner_id/owner_name: usuario de Entra ID dueño del workspace (NULL en
-- local o en workspaces de antes de Easy Auth; ver api/access.py)
CREATE TABLE IF NOT EXISTS projects (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    active_roles TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    config       TEXT,
    owner_id     TEXT,
    owner_name   TEXT
);

CREATE TABLE IF NOT EXISTS llm_role_config (
    role_id    TEXT PRIMARY KEY,
    provider   TEXT,
    model      TEXT,
    updated_at TEXT
);

-- Configuración NO secreta de integraciones (GitHub, Jira, Confluence)
-- editada desde el dashboard; gana sobre .env. Los tokens nunca van acá.
CREATE TABLE IF NOT EXISTS integration_config (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT
);
"""


def _ensure_column(conn, table, column, coldef):
    """Agrega `column` a `table` si falta — migración aditiva y segura para
    una base ya existente con datos (no toca ninguna fila)."""
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {coldef}")


def backend():
    """`"postgres"` si hay `DATABASE_URL`; si no, `"sqlite"`."""
    return "postgres" if postgres.enabled() else "sqlite"


def init_db(db_path=DB_PATH):
    if postgres.enabled():
        postgres.init_db()
        return
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(f"PRAGMA journal_mode={journal_mode()}")
        conn.executescript(SCHEMA)
        _ensure_column(conn, "runs", "project_id", "TEXT")
        _ensure_column(conn, "projects", "config", "TEXT")
        _ensure_column(conn, "projects", "owner_id", "TEXT")
        _ensure_column(conn, "projects", "owner_name", "TEXT")
        conn.commit()
    finally:
        conn.close()


def has_any_run(db_path=DB_PATH):
    conn = connect(db_path)
    try:
        row = conn.execute("SELECT 1 FROM runs LIMIT 1").fetchone()
        return row is not None
    finally:
        conn.close()


def connect(db_path=DB_PATH):
    """Una conexión (con PostgreSQL, prestada por el pool: `close()` la devuelve)."""
    if postgres.enabled():
        return postgres.connect()
    # timeout alto: con varias corridas en paralelo hay varios escritores sobre la misma base
    conn = sqlite3.connect(db_path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


STATUS_BY_EVENT = {
    "run_complete": "complete",
    "run_blocked": "blocked",
    "run_failed": "failed",
}


def apply_event_to_run(conn, run_id, event_type, payload):
    """Actualiza la fila de `runs` con lo que cada tipo de evento implica.

    Misma lógica la usan `events.Recorder` (corridas en vivo) e
    `import_recordings.py` (migración de grabaciones .jsonl viejas), para no
    duplicar el mapeo evento -> columnas en dos lugares.
    """
    if event_type == "run_start":
        conn.execute(
            "UPDATE runs SET requirement=?, provider=?, model=?, project_id=? WHERE run_id=?",
            (
                payload.get("requirement"),
                payload.get("provider"),
                payload.get("model"),
                payload.get("project_id"),
                run_id,
            ),
        )
    elif event_type in STATUS_BY_EVENT:
        conn.execute(
            "UPDATE runs SET status=?, blocked=?, artifact_count=?, elapsed_seconds=?, artifacts_dir=? WHERE run_id=?",
            (
                STATUS_BY_EVENT[event_type],
                payload.get("blocked"),
                payload.get("artifact_count"),
                payload.get("elapsed_seconds"),
                payload.get("artifacts_dir"),
                run_id,
            ),
        )


def _now():
    return datetime.now(timezone.utc).isoformat()


def _row_to_project(row):
    """`config` es la configuración propia del workspace (Constitution, fichas
    de rol, loop, guardrails, LLM — ver `workspace_config.py`). Incluye la API
    key del LLM tal cual: quien la devuelva por la API tiene que sanearla."""
    keys = row.keys()
    raw_config = row["config"] if "config" in keys else None
    return {
        "id": row["id"],
        "name": row["name"],
        "active_roles": json.loads(row["active_roles"]),
        "created_at": row["created_at"],
        "config": json.loads(raw_config) if raw_config else {},
        "owner_id": row["owner_id"] if "owner_id" in keys else None,
        "owner_name": row["owner_name"] if "owner_name" in keys else None,
    }


def create_project(project_id, name, active_roles, config=None, db_path=DB_PATH, owner_id=None, owner_name=None):
    conn = connect(db_path)
    try:
        conn.execute(
            "INSERT INTO projects (id, name, active_roles, created_at, config, owner_id, owner_name) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                project_id,
                name,
                json.dumps(list(active_roles)),
                _now(),
                json.dumps(config or {}, ensure_ascii=False),
                owner_id,
                owner_name,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def update_project_config(project_id, config, db_path=DB_PATH):
    """Reemplaza la config completa del workspace (el merge parcial lo hace
    `workspace_config.merge` antes de llamar acá)."""
    conn = connect(db_path)
    try:
        conn.execute(
            "UPDATE projects SET config=? WHERE id=?",
            (json.dumps(config or {}, ensure_ascii=False), project_id),
        )
        conn.commit()
    finally:
        conn.close()


def list_projects(db_path=DB_PATH, owner_id=None):
    """Todos los workspaces, o solo los de `owner_id`."""
    conn = connect(db_path)
    try:
        if owner_id is None:
            rows = conn.execute("SELECT * FROM projects ORDER BY created_at DESC").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM projects WHERE owner_id=? ORDER BY created_at DESC", (owner_id,)
            ).fetchall()
        return [_row_to_project(r) for r in rows]
    finally:
        conn.close()


def get_project(project_id, db_path=DB_PATH):
    conn = connect(db_path)
    try:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        return _row_to_project(row) if row else None
    finally:
        conn.close()


def get_run_project(run_id, db_path=DB_PATH):
    """`(existe, project_id)` de una corrida: a quién pertenece (ver api/access.py)."""
    conn = connect(db_path)
    try:
        row = conn.execute("SELECT project_id FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return (False, None) if row is None else (True, row["project_id"])
    finally:
        conn.close()


def update_project_roles(project_id, active_roles, db_path=DB_PATH):
    conn = connect(db_path)
    try:
        conn.execute(
            "UPDATE projects SET active_roles=? WHERE id=?",
            (json.dumps(list(active_roles)), project_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_llm_overrides(db_path=DB_PATH):
    """`{role_id: (provider, model)}` para cada override guardado."""
    conn = connect(db_path)
    try:
        rows = conn.execute("SELECT role_id, provider, model FROM llm_role_config").fetchall()
        return {r["role_id"]: (r["provider"], r["model"]) for r in rows}
    finally:
        conn.close()


def set_llm_override(role_id, provider, model, db_path=DB_PATH):
    conn = connect(db_path)
    try:
        conn.execute(
            "INSERT INTO llm_role_config (role_id, provider, model, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(role_id) DO UPDATE SET provider=excluded.provider, model=excluded.model, updated_at=excluded.updated_at",
            (role_id, provider, model, _now()),
        )
        conn.commit()
    finally:
        conn.close()


def clear_llm_override(role_id, db_path=DB_PATH):
    conn = connect(db_path)
    try:
        conn.execute("DELETE FROM llm_role_config WHERE role_id=?", (role_id,))
        conn.commit()
    finally:
        conn.close()


def get_integration_overrides(db_path=DB_PATH):
    """`{VARIABLE: valor}` guardados desde el dashboard."""
    conn = connect(db_path)
    try:
        rows = conn.execute("SELECT key, value FROM integration_config").fetchall()
        return {r["key"]: r["value"] for r in rows}
    finally:
        conn.close()


def set_integration_overrides(values, db_path=DB_PATH):
    """`values`: `{VARIABLE: valor}`; `None` borra el override (vuelve a .env)."""
    conn = connect(db_path)
    try:
        for key, value in values.items():
            if value is None:
                conn.execute("DELETE FROM integration_config WHERE key=?", (key,))
            else:
                conn.execute(
                    "INSERT INTO integration_config (key, value, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                    (key, value, _now()),
                )
        conn.commit()
    finally:
        conn.close()


def get_project_repo(project_id, db_path=DB_PATH):
    """El repo de GitHub del workspace (uno por workspace, un PR por corrida),
    sacado de los eventos `github_publish` exitosos: `{url, full_name,
    private, prs, last_pr_url}` o `None` si nunca se publicó."""
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT e.payload FROM events e JOIN runs r ON r.run_id = e.run_id "
            "WHERE r.project_id = ? AND e.type = 'github_publish' ORDER BY e.id",
            (project_id,),
        ).fetchall()
    finally:
        conn.close()
    repo, prs, last_pr = None, set(), None
    for (raw,) in rows:
        try:
            payload = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        if not payload.get("ok") or not (payload.get("repo") or {}).get("url"):
            continue
        repo = payload["repo"]
        pr_url = (payload.get("pr") or {}).get("url")
        if pr_url:
            prs.add(pr_url)
            last_pr = pr_url
    if repo is None:
        return None
    return {
        "url": repo["url"],
        "full_name": repo.get("full_name"),
        "private": repo.get("private"),
        "prs": len(prs),
        "last_pr_url": last_pr,
    }


def count_project_runs(project_id, db_path=DB_PATH):
    """Corridas live del workspace (cualquier estado): desde la primera, el
    stack del workspace queda fijo."""
    conn = connect(db_path)
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM runs WHERE project_id=? AND mode='live'", (project_id,)
        ).fetchone()[0]
    finally:
        conn.close()


def suggested_project_stack(project_id, db_path=DB_PATH):
    """Para un workspace con corridas de antes de fijar el stack: el perfil
    de su última corrida completa (la que es su producto actual), o el de la
    última corrida si ninguna terminó. `None` si no hay corridas."""
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT r.status, e.payload FROM events e JOIN runs r ON r.run_id = e.run_id "
            "WHERE r.project_id = ? AND r.mode = 'live' AND e.type = 'run_start' ORDER BY r.created_at DESC",
            (project_id,),
        ).fetchall()
    finally:
        conn.close()
    fallback = None
    for status, raw in rows:
        try:
            cid = json.loads(raw).get("constitution_id")
        except (TypeError, json.JSONDecodeError):
            continue
        if not cid or cid == "custom":
            continue
        if status == "complete":
            return cid
        fallback = fallback or cid
    return fallback
