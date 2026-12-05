import os

import pytest

collect_ignore_glob = ["fixtures/*"]

# env.py carga el .env real al importarse: sin esto, un test que corre el
# pipeline con las credenciales de Atlassian configuradas escribiría en el
# Jira/Confluence de verdad. Se fija antes de importar cualquier módulo.
os.environ["ATLASSIAN_SYNC"] = "off"
# Mismo motivo con GitHub: con GITHUB_TOKEN en .env, un test crearía repos y PRs reales.
os.environ["GITHUB_SYNC"] = "off"
# Y la configuración guardada desde la ruedita (SQLite) tampoco debe prender nada en un test.
os.environ["INTEGRATION_OVERRIDES"] = "off"
# La pausa humana cuando el Review gate bloquea está activa por defecto: en los
# tests se apaga (si no, una corrida bloqueada esperaría la decisión 900 s).
# Los tests de intervención la prenden explícitamente.
os.environ["HUMAN_ON_BLOCK"] = "off"


@pytest.fixture(autouse=True)
def _atlassian_sync_off(monkeypatch):
    monkeypatch.setenv("ATLASSIAN_SYNC", "off")
    monkeypatch.setenv("INTEGRATION_OVERRIDES", "off")
    monkeypatch.setenv("HUMAN_ON_BLOCK", "off")
    for k in ("JIRA_SYNC", "CONFLUENCE_SYNC", "CONFLUENCE_CHILD_PAGES", "CONFLUENCE_PARENT_PAGE_ID", "JIRA_STORY_ISSUE_TYPE"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture(autouse=True)
def _cerebro_off(monkeypatch):
    # el .env real apunta al cerebro de verdad: ningún test debe leerlo ni escribirle
    for k in ("CEREBRO_MCP_DIR", "CEREBRO_MCP_URL", "CEREBRO_MCP_PYTHON", "CEREBRO_PERFIL", "CEREBRO_USER",
              "CEREBRO_BACKEND", "CEREBRO_DEVOLVER", "CEREBRO_SYNC"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture(autouse=True)
def _github_sync_off(monkeypatch):
    monkeypatch.setenv("GITHUB_SYNC", "off")
    # la config real de .env (dueño, prefijo...) no debe cambiar lo que ven los tests
    for k in ("GITHUB_TOKEN", "GITHUB_OWNER", "GITHUB_REPO_PREFIX", "GITHUB_REPO_PRIVATE", "GITHUB_CI_WORKFLOW", "GITHUB_API_URL"):
        monkeypatch.delenv(k, raising=False)


# --- Toda la suite contra PostgreSQL (opcional) ---------------------------------
# SDLC_TEST_POSTGRES=1             levanta un PostgreSQL local con `pgserver` (pip install pgserver)
# SDLC_TEST_POSTGRES=postgresql://...  usa ese servidor (¡se vacían sus tablas!)
# Sin la variable, los tests usan SQLite como siempre.
_PG = os.environ.get("SDLC_TEST_POSTGRES", "").strip()
# el .env real no debe mandar los tests a una base de verdad
if not _PG:
    os.environ.pop("DATABASE_URL", None)


def postgres_mode():
    return bool(_PG)


@pytest.fixture(scope="session", autouse=True)
def _postgres_server(tmp_path_factory):
    if not _PG:
        yield None
        return
    server = None
    if _PG in ("1", "true", "local"):
        pgserver = pytest.importorskip("pgserver")
        server = pgserver.get_server(str(tmp_path_factory.mktemp("pgdata")), cleanup_mode="stop")
        url = server.get_uri()
    else:
        url = _PG
    os.environ["DATABASE_URL"] = url
    from sdlc_agent.storage import db, postgres

    db.init_db()
    yield url
    postgres.close_pools()
    if server is not None:
        server.cleanup()


@pytest.fixture(autouse=True)
def _postgres_clean():
    """Cada test arranca con la base vacía, como con un SQLite nuevo en tmp_path."""
    if _PG:
        from sdlc_agent.storage import db, postgres

        conn = db.connect()
        try:
            # si algo quedó con una transacción abierta, fallar en vez de esperar para siempre
            conn.execute("SET lock_timeout = '10s'")
            conn.execute(f"TRUNCATE {', '.join(postgres.TABLES)} RESTART IDENTITY CASCADE")
            conn.commit()
        finally:
            conn.close()
    yield
