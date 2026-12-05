"""Backend PostgreSQL (etapa 2 del plan de Azure).

Las pruebas de lógica pura corren siempre. Las que necesitan un servidor
corren solo con `SDLC_TEST_POSTGRES` (ver conftest.py); con esa variable,
además, toda la suite corre contra PostgreSQL.
"""

import io
import json
import os
import sqlite3

import pytest

from sdlc_agent.storage import postgres

needs_pg = pytest.mark.skipif(not os.environ.get("SDLC_TEST_POSTGRES"), reason="sin SDLC_TEST_POSTGRES")


# ---------------- lógica pura ----------------
def test_placeholders_and_literal_percent_are_translated():
    assert postgres.translate("SELECT * FROM runs WHERE run_id=? AND x=?") == "SELECT * FROM runs WHERE run_id=%s AND x=%s"
    assert postgres.translate("SELECT '100%' WHERE a=?") == "SELECT '100%%' WHERE a=%s"


def test_bools_are_stored_as_integers():
    assert postgres._adapt((True, False, 3, "x", None)) == (1, 0, 3, "x", None)


def test_rows_behave_like_sqlite_rows():
    names = ["run_id", "status"]
    row = postgres.Row(names, {n: i for i, n in enumerate(names)}, ("r1", "complete"))
    assert row[0] == "r1" and row["status"] == "complete"
    assert dict(row) == {"run_id": "r1", "status": "complete"}
    run_id, status = row
    assert (run_id, status) == ("r1", "complete") and row.keys() == names
    assert row == ("r1", "complete")


def test_entra_auth_only_without_password_on_azure_hosts(monkeypatch):
    monkeypatch.delenv("SDLC_PG_ENTRA_AUTH", raising=False)
    assert postgres.uses_entra("postgresql://app-x@psql-x.postgres.database.azure.com:5432/sdlc?sslmode=require")
    assert not postgres.uses_entra("postgresql://u:secreto@psql-x.postgres.database.azure.com/sdlc")
    assert not postgres.uses_entra("postgresql://postgres@localhost/sdlc")
    monkeypatch.setenv("SDLC_PG_ENTRA_AUTH", "1")
    assert postgres.uses_entra("postgresql://u@db.interno/sdlc")


def test_backend_follows_database_url(monkeypatch):
    from sdlc_agent.storage import db

    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert db.backend() == "sqlite"
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/d")
    assert db.backend() == "postgres"


# ---------------- contra un servidor ----------------
def _sqlite_source(path):
    """Una base SQLite como la de un equipo local: con historial, eventos
    huérfanos y un workspace sin dueño."""
    from sdlc_agent.storage import db

    saved = os.environ.pop("DATABASE_URL", None)
    try:
        db.init_db(path)  # SQLite, aunque la suite corra contra PostgreSQL
    finally:
        if saved is not None:
            os.environ["DATABASE_URL"] = saved
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO projects (id, name, active_roles, created_at, config) VALUES ('ws-1', 'Equipo', '[]', '2026-11-01', '{}')"
    )
    conn.execute(
        "INSERT INTO runs (run_id, created_at, mode, status, blocked, elapsed_seconds, project_id) "
        "VALUES ('r-1', '2026-11-01', 'live', 'complete', 0, 12.5, 'ws-1')"
    )
    for seq in (1, 2):
        conn.execute(
            "INSERT INTO events (run_id, seq, type, ts, phase, payload) VALUES ('r-1', ?, 'phase_end', '2026-11-01', 'specify', ?)",
            (seq, json.dumps({"ok": True, "pct": "100%"})),
        )
    conn.execute(
        "INSERT INTO events (run_id, seq, type, ts, phase, payload) VALUES ('no-existe', 1, 'run_start', '2026-11-01', NULL, '{}')"
    )
    conn.execute("INSERT INTO llm_role_config (role_id, provider, model) VALUES ('developer', 'azure_foundry', 'gpt-4.1')")
    conn.commit()
    conn.close()


@needs_pg
def test_migration_copies_history_and_is_idempotent(tmp_path):
    from sdlc_agent.storage import db
    from sdlc_agent.storage.migrate_to_postgres import migrate

    source = str(tmp_path / "local.db")
    _sqlite_source(source)
    out = io.StringIO()
    report = migrate(source, assign_owner="id-ana", assign_owner_name="ana@contoso.com", out=out)
    assert report["events"] == (2, 1) and report["runs"] == (1, 0)
    assert "1 workspace(s) sin dueño asignados" in out.getvalue()

    project = db.get_project("ws-1")
    assert project["owner_id"] == "id-ana" and project["owner_name"] == "ana@contoso.com"
    assert db.get_llm_overrides() == {"developer": ("azure_foundry", "gpt-4.1")}
    conn = db.connect()
    try:
        run = conn.execute("SELECT * FROM runs WHERE run_id=?", ("r-1",)).fetchone()
        assert dict(run)["elapsed_seconds"] == 12.5
        payloads = [json.loads(r["payload"]) for r in conn.execute("SELECT payload FROM events ORDER BY id")]
        assert payloads == [{"ok": True, "pct": "100%"}] * 2
    finally:
        conn.close()

    # de nuevo: no duplica, y los eventos nuevos siguen numerándose después
    migrate(source, out=io.StringIO())
    conn = db.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 2
        conn.execute(
            "INSERT INTO events (run_id, seq, type, ts, phase, payload) VALUES (?, 3, 'run_complete', 'x', NULL, '{}')",
            ("r-1",),
        )
        conn.commit()
        assert conn.execute("SELECT MAX(id) FROM events").fetchone()[0] == 3
    finally:
        conn.close()


@needs_pg
def test_recorder_and_api_round_trip_on_postgres(tmp_path, monkeypatch):
    """Una corrida grabada por el Recorder, leída por la API."""
    from fastapi.testclient import TestClient

    from sdlc_agent.core.events import Hub, Recorder
    from sdlc_agent.storage import db

    db.create_project("ws-pg", "PG", ["developer"])
    recorder = Recorder(Hub(), "run-pg", project_id="ws-pg")
    recorder.emit("run_start", None, {"requirement": "API", "provider": "azure_foundry", "model": "m", "project_id": "ws-pg"})
    recorder.emit("phase_start", "specify", {})
    recorder.emit("run_complete", None, {"blocked": False, "artifact_count": 3, "elapsed_seconds": 1.5})
    recorder.close()

    from sdlc_agent.api.main import app

    client = TestClient(app)
    runs = client.get("/api/runs?project_id=ws-pg").json()["runs"]
    assert [(r["run_id"], r["status"], r["blocked"]) for r in runs] == [("run-pg", "complete", 0)]
    assert runs[0]["phases"] == [{"id": "specify", "state": "active"}]
    events = client.get("/api/runs/run-pg/events").json()["events"]
    assert [e["type"] for e in events] == ["run_start", "phase_start", "run_complete"]
    assert db.count_project_runs("ws-pg") == 1


@needs_pg
def test_concurrent_init_db_does_not_deadlock():
    """Dos corridas que arrancan juntas llaman a init_db a la vez."""
    import threading

    from sdlc_agent.storage import db

    postgres._schema_ready.clear()
    errors = []

    def init():
        try:
            db.init_db()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=init) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == []
