"""Sincronización con Jira/Confluence contra un Atlassian falso en memoria
(sin red): parseo de REQUIREMENTS.md, formato storage válido, idempotencia,
fallos que no rompen la corrida y el enganche en el pipeline completo."""

import json
import os
import re
import sys
import xml.etree.ElementTree as ET

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.integrations import atlassian_sync  # noqa: E402
from sdlc_agent.integrations.atlassian_sync import AtlassianError  # noqa: E402
from evals.test_pipeline_e2e import IMPL_OK, FakeLLM, _run, _script, _types, env  # noqa: E402,F401

# Los dos estilos que ya produjo el Product Owner en corridas reales.
REQ_PLAIN = """Objetivo del producto
- Landing page para un odontólogo.

Historias de usuario
RF-01 — Visualizar información del odontólogo
- Como visitante, quiero ver el nombre y la foto para conocer su perfil.
  - CA-01.1: La página muestra el nombre en un `<h1>`.
  - CA-01.2: La foto tiene `alt` descriptivo.

RF-02 — Enviar consulta
- Como visitante, quiero enviar una pregunta.
  - CA-02.1: Todos los campos son obligatorios & validados.

Alcance
- React + Vite.
"""

REQ_MARKDOWN = """# Objetivo del producto
Calculadora de línea de comandos.

## Historias de usuario

RF-01 — **Suma de dos números**
Como usuario quiero sumar dos números.

- CA-01.1: Acepta `calc.py <a> + <b>`.
- CA-01.2: Operandos no numéricos dan "Operandos inválidos".

### RF-02: División
Como usuario quiero dividir.

- CA-02.1: Divisor 0 da error y código 1.

## Fuera de alcance

- RF-99 no es una historia real, solo se menciona acá.
"""

CFG = {
    "url": "https://ejemplo.atlassian.net",
    "email": "a@b.c",
    "token": "t",
    "project_key": "SCRUM",
    "issue_type": "Historia",
    "space_key": "CIX",
    "parent_page_id": None,
}


class FakeAtlassian:
    """Lo justo de Jira v3 + Confluence v2 para los flujos del módulo."""

    def __init__(self, fail_on=None):
        self.issues, self.pages, self.links, self.calls = {}, {}, {}, []
        self.fail_on = fail_on

    def request(self, method, path, body=None, params=None):
        self.calls.append((method, path))
        if self.fail_on and self.fail_on in path:
            raise AtlassianError(403, "sin permiso")
        if path == "/rest/api/3/search/jql":
            labels = re.findall(r'labels = "([^"]+)"', body["jql"])
            hits = [{"key": k} for k, f in self.issues.items() if all(lb in f["labels"] for lb in labels)]
            return {"issues": hits[:1]}
        if method == "POST" and path == "/rest/api/3/issue":
            key = f"SCRUM-{len(self.issues) + 1}"
            self.issues[key] = dict(body["fields"])
            return {"id": "1", "key": key}
        m = re.fullmatch(r"/rest/api/3/issue/([^/]+)", path)
        if method == "PUT" and m:
            self.issues[m[1]].update(body["fields"])
            return None
        m = re.fullmatch(r"/rest/api/3/issue/([^/]+)/remotelink", path)
        if method == "POST" and m:
            self.links[(m[1], body["globalId"])] = body["object"]
            return {"id": 1}
        if path == "/wiki/api/v2/spaces":
            return {"results": [{"id": "65824", "key": params["keys"], "homepageId": "65996"}]}
        if method == "GET" and path == "/wiki/api/v2/pages":
            return {
                "results": [
                    {"id": pid, "version": {"number": p["version"]}}
                    for pid, p in self.pages.items()
                    if p["title"] == params["title"]
                ]
            }
        if method == "POST" and path == "/wiki/api/v2/pages":
            pid = str(100 + len(self.pages))
            self.pages[pid] = {**body, "version": 1}
            return {"id": pid, "_links": {"webui": f"/spaces/CIX/pages/{pid}"}}
        m = re.fullmatch(r"/wiki/api/v2/pages/(\d+)", path)
        if method == "PUT" and m:
            page = self.pages[m[1]]
            assert body["version"]["number"] == page["version"] + 1
            page.update(body)
            page["version"] = body["version"]["number"]
            return {"id": m[1], "_links": {"webui": f"/spaces/CIX/pages/{m[1]}"}}
        raise AssertionError(f"llamada no esperada: {method} {path}")


def _page(fake, title):
    """(id, página) del FakeAtlassian por título."""
    (hit,) = [(pid, p) for pid, p in fake.pages.items() if p["title"] == title]
    return hit


# --- parseo ----------------------------------------------------------------


def test_parse_plain_style():
    stories = atlassian_sync.parse_stories(REQ_PLAIN)
    assert [s["id"] for s in stories] == ["RF-01", "RF-02"]
    assert stories[0]["title"] == "Visualizar información del odontólogo"
    assert stories[0]["narrative"].startswith("Como visitante")
    assert [c[0] for c in stories[0]["criteria"]] == ["CA-01.1", "CA-01.2"]
    # "Alcance" cierra la última historia
    assert "React" not in stories[1]["narrative"]


def test_parse_markdown_style_ignores_out_of_scope_mentions():
    stories = atlassian_sync.parse_stories(REQ_MARKDOWN)
    assert [(s["id"], s["title"]) for s in stories] == [
        ("RF-01", "Suma de dos números"),
        ("RF-02", "División"),
    ]
    assert stories[1]["criteria"] == [("CA-02.1", "Divisor 0 da error y código 1.")]


@pytest.mark.parametrize("markdown", [REQ_PLAIN, REQ_MARKDOWN])
def test_storage_is_well_formed_xml(markdown):
    storage = atlassian_sync.markdown_to_storage(markdown + "\n```python\nx = '<a> & ]]>'\n```\n")
    ET.fromstring(f'<root xmlns:ac="urn:ac" xmlns:ri="urn:ri">{storage}</root>')
    assert "<code>&lt;h1&gt;</code>" in storage or "<code>calc.py &lt;a&gt; + &lt;b&gt;</code>" in storage
    assert '<ac:structured-macro ac:name="code">' in storage


def test_nested_lists_render_nested():
    storage = atlassian_sync.markdown_to_storage("- a\n  - b\n  - c\n- d\n")
    assert storage == "<ul>\n<li>a\n<ul>\n<li>b\n</li>\n<li>c\n</li></ul>\n</li>\n<li>d\n</li></ul>"
    ET.fromstring(f"<root>{storage}</root>")


# La tabla de componentes de una corrida real (antes salía como un párrafo de pipes).
ARCH_TABLE = """## 3. Componentes

| ID | Componente | Descripción breve | Cubre |
|----|------------|-------------------|-------|
| CMP-01 | App | Root de la aplicación; monta Header y Main. | RF-01 |
| CMP-02 | Header | Logo del cine y título “Cartelera”. | RF-01 |
| CMP-03 | MovieGrid | Contenedor responsivo de tarjetas de películas. | RF-02 |
| CMP-04 | MovieCard | Tarjeta con poster, título, clasificación, duración; botón “Ver horarios”. | RF-02 |
| CMP-05 | ScheduleList | Lista desplegable de horarios bajo la tarjeta; botones “Seleccionar”. | RF-03 |
| CMP-06 | TicketSelector | Input number (1‑10) con label “Cantidad de tickets”. | RF-03 |
| CMP-07 | PurchaseModal | Modal (Radix Dialog) con formulario (Nombre, Email). | RF-04 |
| CMP-08 | Toast | Mensaje emergente de éxito con `role="alert"`. | RF-04 |
| CMP-09 | Button (primitivo) | Botón con **aria-label**; valores a \\| b | RF‑01‑04 |

Después de la tabla.
"""


def test_tables_render_as_confluence_tables():
    storage = atlassian_sync.markdown_to_storage(ARCH_TABLE)
    root = ET.fromstring(f"<root>{storage}</root>")
    (table,) = root.iter("table")
    rows = list(table.iter("tr"))
    assert [th.text for th in rows[0].iter("th")] == ["ID", "Componente", "Descripción breve", "Cubre"]
    assert len(rows) == 10  # encabezado + CMP-01…CMP-09
    assert "|----|" not in storage and "<p>| ID" not in storage
    last = rows[-1]
    assert "<strong>aria-label</strong>" in ET.tostring(last, encoding="unicode")
    assert "valores a | b" in ET.tostring(last, encoding="unicode")  # pipe escapado dentro de la celda
    assert "<code>role=\"alert\"</code>" in storage
    assert storage.endswith("<p>Después de la tabla.</p>")


def test_ragged_rows_are_padded_and_pipes_without_separator_stay_text():
    storage = atlassian_sync.markdown_to_storage("| a | b | c |\n|---|:-:|--:|\n| 1 |\n\nx | y sin separadora\n")
    root = ET.fromstring(f"<root>{storage}</root>")
    assert [len(list(tr)) for tr in root.iter("tr")] == [3, 3]
    assert "<p>x | y sin separadora</p>" in storage


# --- sincronización --------------------------------------------------------


def test_sync_creates_stories_page_and_links():
    fake = FakeAtlassian()
    result = atlassian_sync.sync_requirements("20260101-000000-demo", "Una calculadora", REQ_MARKDOWN, fake, CFG)

    assert result["ok"] and [i["key"] for i in result["issues"]] == ["SCRUM-1", "SCRUM-2"]
    issue = fake.issues["SCRUM-1"]
    assert issue["issuetype"] == {"name": "Historia"} and issue["project"] == {"key": "SCRUM"}
    assert issue["summary"] == "RF-01 — Suma de dos números"
    assert set(issue["labels"]) == {"sdlc-agent", "run-20260101-000000-demo", "RF-01"}
    assert "CA-01.1: " in json.dumps(issue["description"], ensure_ascii=False)

    group_id, group = _page(fake, "Corridas sin workspace")
    assert group["parentId"] == "65996"  # sin página padre configurada: la home del espacio
    assert 'ac:name="children"' in group["body"]["value"]
    _, page = _page(fake, "20260101-000000-demo — Requisitos")
    assert page["parentId"] == group_id  # la corrida cuelga del agrupador
    assert "https://ejemplo.atlassian.net/browse/SCRUM-2" in page["body"]["value"]
    assert result["page"]["url"] == "https://ejemplo.atlassian.net/wiki/spaces/CIX/pages/101"  # 100 = agrupador
    assert set(fake.links) == {(k, result["page"]["url"]) for k in ("SCRUM-1", "SCRUM-2")}


def test_second_sync_updates_instead_of_duplicating():
    fake = FakeAtlassian()
    atlassian_sync.sync_requirements("r1", "", REQ_MARKDOWN, fake, CFG)
    result = atlassian_sync.sync_requirements("r1", "", REQ_MARKDOWN.replace("División", "Cociente"), fake, CFG)

    # agrupador + página de la corrida; el agrupador no se reescribe
    assert len(fake.issues) == 2 and len(fake.pages) == 2 and len(fake.links) == 2
    assert not any(i["created"] for i in result["issues"]) and not result["page"]["created"]
    assert fake.issues["SCRUM-2"]["summary"] == "RF-02 — Cociente"
    assert _page(fake, "r1 — Requisitos")[1]["version"] == 2
    assert _page(fake, "Corridas sin workspace")[1]["version"] == 1
    # otra corrida sí crea historias propias, en el mismo agrupador
    atlassian_sync.sync_requirements("r2", "", REQ_MARKDOWN, fake, CFG)
    assert len(fake.issues) == 4 and len(fake.pages) == 3


def test_configured_parent_page_wins():
    fake = FakeAtlassian()
    atlassian_sync.sync_requirements("r1", "", REQ_PLAIN, fake, {**CFG, "parent_page_id": "777"})
    assert _page(fake, "Corridas sin workspace")[1]["parentId"] == "777"


WS = {"id": "demo5-b539c57b", "name": "demo5"}


def test_workspace_groups_pages_and_labels_stories():
    fake = FakeAtlassian()
    result = atlassian_sync.sync_requirements("r1", "", REQ_MARKDOWN, fake, CFG, workspace=WS)
    atlassian_sync.sync_requirements("r2", "", REQ_MARKDOWN, fake, CFG, workspace=WS)
    atlassian_sync.sync_requirements("r3", "", REQ_MARKDOWN, fake, CFG, workspace={"id": "otro-1", "name": "otro"})

    group_id, _ = _page(fake, "Workspace — demo5 (demo5-b539c57b)")
    assert _page(fake, "r1 — Requisitos")[1]["parentId"] == group_id
    assert _page(fake, "r2 — Requisitos")[1]["parentId"] == group_id
    assert _page(fake, "r3 — Requisitos")[1]["parentId"] != group_id  # otro workspace, otro agrupador
    assert len(fake.pages) == 5  # 2 agrupadores + 3 corridas

    assert "ws-demo5-b539c57b" in fake.issues["SCRUM-1"]["labels"]
    assert "ws-otro-1" in fake.issues["SCRUM-5"]["labels"]
    assert "labels%20%3D%20%22ws-demo5-b539c57b%22" in result["workspace_issues_url"]


def test_child_documents_hang_from_the_run_page():
    fake = FakeAtlassian()
    sync = atlassian_sync.sync_requirements("r1", "", REQ_MARKDOWN, fake, CFG, workspace=WS)
    qa = atlassian_sync.publish_document("r1", "QA_SECURITY.md", "## H-01\n- BAJO", sync["page"]["id"], fake, CFG)
    assert qa["title"] == "r1 — QA & Seguridad" and qa["created"]
    assert fake.pages[qa["id"]]["parentId"] == sync["page"]["id"]
    # un nuevo ciclo de Review actualiza la misma subpágina (nueva versión)
    again = atlassian_sync.publish_document("r1", "QA_SECURITY.md", "## H-01\n- ALTO", sync["page"]["id"], fake, CFG)
    assert again["id"] == qa["id"] and not again["created"] and fake.pages[qa["id"]]["version"] == 2
    # publicado a mano sin id: encuentra la página de la corrida por título
    arch = atlassian_sync.publish_document("r1", "ARCHITECTURE.md", "CMP-01", None, fake, CFG)
    assert fake.pages[arch["id"]]["parentId"] == sync["page"]["id"]


def test_jira_and_confluence_can_run_separately():
    only_jira = FakeAtlassian()
    r = atlassian_sync.sync_requirements("r1", "", REQ_MARKDOWN, only_jira, {**CFG, "confluence": False})
    assert r["page"] is None and len(only_jira.issues) == 2 and not only_jira.pages and not only_jira.links

    only_conf = FakeAtlassian()
    r = atlassian_sync.sync_requirements("r1", "", REQ_MARKDOWN, only_conf, {**CFG, "jira": False})
    assert r["issues"] == [] and r["page"] and not only_conf.issues


# --- activación y listener --------------------------------------------------


def test_enabled_per_product(monkeypatch):
    for k in atlassian_sync.REQUIRED_VARS:
        monkeypatch.setenv(k, "x")
    monkeypatch.setenv("ATLASSIAN_SYNC", "on")
    assert atlassian_sync.jira_enabled() and atlassian_sync.confluence_enabled()
    monkeypatch.setenv("ATLASSIAN_SYNC", "off")  # apaga las dos
    assert not atlassian_sync.enabled()
    monkeypatch.setenv("ATLASSIAN_SYNC", "on")
    # sin proyecto de Jira, Confluence sigue solo
    monkeypatch.setenv("JIRA_PROJECT_KEY", "")
    assert not atlassian_sync.jira_enabled() and atlassian_sync.confluence_enabled() and atlassian_sync.enabled()
    monkeypatch.setenv("CONFLUENCE_SYNC", "false")
    assert not atlassian_sync.enabled()
    # sin la cuenta (token), nada
    monkeypatch.setenv("JIRA_PROJECT_KEY", "x")
    monkeypatch.setenv("CONFLUENCE_SYNC", "true")
    monkeypatch.setenv("ATLASSIAN_API_TOKEN", "")
    assert not atlassian_sync.enabled()


class _Recorder:
    def __init__(self):
        self.events = []

    def emit(self, event_type, phase, payload):
        self.events.append((event_type, phase, payload))


def _artifact_event(path, content=REQ_PLAIN):
    return {"type": "artifact_created", "phase": "specify", "payload": {"path": path, "content": content}}


def _use_fake(monkeypatch, fake):
    for k in atlassian_sync.REQUIRED_VARS:
        monkeypatch.setenv(k, "x")
    monkeypatch.setenv("ATLASSIAN_SYNC", "on")
    monkeypatch.setattr(atlassian_sync, "Client", lambda *a, **k: fake)


def test_listener_ignores_code_and_other_events(monkeypatch):
    fake = FakeAtlassian()
    _use_fake(monkeypatch, fake)
    rec = _Recorder()
    listener = atlassian_sync.make_listener(rec, "r1", "req")
    listener(_artifact_event("calc.py"))
    listener({"type": "phase_end", "phase": "specify", "payload": {}})
    assert rec.events == [] and fake.calls == []
    listener(_artifact_event("REQUIREMENTS.md"))
    assert rec.events[0][0] == "atlassian_sync" and rec.events[0][2]["ok"] is True


def test_listener_publishes_child_pages_under_the_run(monkeypatch):
    fake = FakeAtlassian()
    _use_fake(monkeypatch, fake)
    rec = _Recorder()
    listener = atlassian_sync.make_listener(rec, "r1", "req", WS)
    listener(_artifact_event("REQUIREMENTS.md"))
    run_page_id = rec.events[0][2]["page"]["id"]
    listener(_artifact_event("ARCHITECTURE.md", "CMP-01 — Módulo"))
    event_type, _, payload = rec.events[1]
    assert event_type == "confluence_page" and payload["ok"] and payload["document"] == "ARCHITECTURE.md"
    assert fake.pages[payload["page"]["id"]]["parentId"] == run_page_id

    monkeypatch.setenv("CONFLUENCE_CHILD_PAGES", "false")
    listener(_artifact_event("TASKS.md", "T-01"))
    assert len(rec.events) == 2  # subpáginas apagadas: nada nuevo


def test_listener_reports_failure_without_raising(monkeypatch):
    _use_fake(monkeypatch, FakeAtlassian(fail_on="/rest/api/3/issue"))
    rec = _Recorder()
    atlassian_sync.make_listener(rec, "r1", "req")(_artifact_event("REQUIREMENTS.md"))
    (event,) = rec.events
    assert event[2]["ok"] is False and "403" in event[2]["error"]


# --- pipeline completo -----------------------------------------------------


def test_pipeline_syncs_right_after_specify(env, monkeypatch):  # noqa: F811
    fake = FakeAtlassian()
    _use_fake(monkeypatch, fake)
    monkeypatch.setenv("ATLASSIAN_SYNC", "on")

    run_id, rows = _run(env, FakeLLM(_script([IMPL_OK])))
    types_ = _types(rows)
    assert "run_complete" in types_ and types_.count("atlassian_sync") == 1

    # ocurre al terminar Specify, antes de que arranque Plan
    sync_at = types_.index("atlassian_sync")
    plan_start = next(i for i, r in enumerate(rows) if r[0] == "phase_start" and r[1] == "plan")
    assert sync_at < plan_start

    payload = json.loads(rows[sync_at][2])
    assert payload["ok"] and [i["rf"] for i in payload["issues"]] == ["RF-01"]
    assert fake.issues["SCRUM-1"]["labels"] == ["sdlc-agent", f"run-{run_id}", "RF-01"]


def test_pipeline_without_atlassian_emits_nothing(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(atlassian_sync, "Client", lambda *a, **k: pytest.fail("no debería conectarse"))
    _, rows = _run(env, FakeLLM(_script([IMPL_OK])))
    assert "atlassian_sync" not in _types(rows)
