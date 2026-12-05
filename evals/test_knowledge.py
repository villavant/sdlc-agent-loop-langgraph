"""Grafo de conocimiento: parsing determinístico, ingesta idempotente,
lint, impacto y extracción LLM cacheada (con un LLM falso, sin red)."""

import os
import sys
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.knowledge import extract_llm, graph_store, ingest, lint, query  # noqa: E402
from sdlc_agent.knowledge.parse import parse_run  # noqa: E402

FIXTURE_ID = "20260920-100000-regresion-con-ids"
FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", FIXTURE_ID)
LEGACY_ID = "20260917-225140-una-regresion-lineal"

_LEGACY_REQUIREMENTS = (
    "# Requisitos\n\nHistorias de usuario\n"
    "1. Como analista quiero ajustar una regresión lineal.\n"
    "   Criterios de aceptación:\n   - Devuelve pendiente e intercepto.\n"
    "2. Como analista quiero predecir un valor.\n"
    "   Criterios de aceptación:\n   - Devuelve el valor estimado.\n\nAlcance\nSolo Python.\n"
)
_LEGACY_TASKS = "# Tareas\n1. Implementar el ajuste.\n2. Implementar la predicción.\n"


def _uid(code):
    return f"20260920-100000-{code}"


def test_parse_builds_edges_from_ids():
    ents = parse_run(FIXTURE_ID, FIXTURE)
    assert ents[_uid("T-01")].edges.count(("cubre", _uid("RF-01"))) == 1
    assert ("implementa", _uid("CMP-01")) in ents[_uid("T-01")].edges
    assert ("afecta", _uid("T-03")) in ents[_uid("H-01")].edges
    assert ("criterio_de", _uid("RF-02")) in ents[_uid("CA-02.1")].edges
    test_fit = ents[_uid("test-test_regression-test_fit_known_line")]
    assert ("verifica", _uid("T-01")) in test_fit.edges


def test_ingest_is_idempotent(tmp_path):
    vault = str(tmp_path / "vault")
    first = ingest.ingest_run(FIXTURE_ID, FIXTURE, vault=vault)
    second = ingest.ingest_run(FIXTURE_ID, FIXTURE, vault=vault)
    assert not first["skipped"] and first["entities"] == 17
    assert second["skipped"]  # 0 procesadas: el manifest por hash evita el trabajo


def test_lint_reports_coverage_gaps(tmp_path):
    vault = str(tmp_path / "vault")
    ingest.ingest_run(FIXTURE_ID, FIXTURE, vault=vault)
    g, report = lint.lint(vault)
    assert report["broken_links"] == [] and report["duplicate_ids"] == []
    assert report["gaps"][_uid("RF-03")] == ["sin test que lo verifique"]
    assert _uid("RF-01") not in report["gaps"]  # RF-01 sí tiene tarea y test


def test_impact_of_a_requirement(tmp_path):
    vault = str(tmp_path / "vault")
    ingest.ingest_run(FIXTURE_ID, FIXTURE, vault=vault)
    g = graph_store.build(vault)
    affected = query.impact(g, _uid("RF-02"))
    codes = {g.nodes[n]["codigo"] for n in affected}
    assert {"T-01", "T-03", "CMP-01", "H-01", "CA-02.1"} <= codes
    assert "T-02" in codes  # transitivo: T-02 implementa CMP-02, que cubre RF-02
    # RF-03 no lo cubre CMP-01, así que T-01 y CMP-01 quedan fuera de su impacto
    codes3 = {g.nodes[n]["codigo"] for n in query.impact(g, _uid("RF-03"))}
    assert {"T-02", "T-03", "CMP-02"} <= codes3 and not {"T-01", "CMP-01"} & codes3
    assert query.resolve(g, "CMP-99") is None


def test_legacy_run_is_structured_but_not_flagged(tmp_path):
    # corrida de antes de los IDs (RF-xx): documentos con listas numeradas
    legacy = tmp_path / "artifacts" / LEGACY_ID
    legacy.mkdir(parents=True)
    (legacy / "REQUIREMENTS.md").write_text(_LEGACY_REQUIREMENTS, encoding="utf-8")
    (legacy / "TASKS.md").write_text(_LEGACY_TASKS, encoding="utf-8")
    vault = str(tmp_path / "vault")
    r = ingest.ingest_run(LEGACY_ID, str(legacy), vault=vault)
    assert r["estado"] == "legado"
    g, report = lint.lint(vault)
    assert report["gaps"] == {}  # sin IDs no se acusan huecos falsos
    assert report["legacy_nodes"] > 0


def test_dictionary_and_graph_json(tmp_path):
    vault = str(tmp_path / "vault")
    ingest.ingest_run(FIXTURE_ID, FIXTURE, vault=vault)
    g = graph_store.build(vault)
    sections = {s["tipo"]: s for s in graph_store.dictionary(g)}
    rf = next(t for t in sections["requisito"]["terminos"] if t["codigo"] == "RF-01")
    assert rf["definicion"] and any(c["codigo"] == "T-01" for c in rf["entrantes"])
    assert os.path.isfile(os.path.join(vault, "graph.json"))


class _FakeStructured:
    def __init__(self, counter):
        self.counter = counter

    def invoke(self, prompt):
        self.counter["calls"] += 1
        return extract_llm.Extraction(
            entities=[
                extract_llm.ExtEntity(code="RF-01", type="requisito", title="Consultar saldo", definition="El cliente consulta su saldo."),
                extract_llm.ExtEntity(code="CMP-01", type="componente", title="API de saldos", definition="Expone el saldo."),
            ],
            relations=[extract_llm.ExtRelation(src="CMP-01", dst="RF-01", rel="cubre")],
        )


class _FakeLLM:
    def __init__(self):
        self.counter = {"calls": 0}

    def with_structured_output(self, schema):
        return _FakeStructured(self.counter)


def _make_docx(path, paragraphs):
    body = "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in paragraphs)
    xml = f'<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)


def test_docx_extraction_is_cached_by_hash(tmp_path):
    vault = str(tmp_path / "vault")
    doc = tmp_path / "negocio.docx"
    _make_docx(str(doc), ["Requerimiento de negocio", "El cliente debe poder consultar su saldo."])
    llm = _FakeLLM()
    first = ingest.ingest_doc(str(doc), vault=vault, llm=llm, model_name="fake-small")
    assert first["llm_calls"] == 1 and first["entities"] == 3  # fuente + RF + CMP
    # mismo documento: el manifest lo salta, 0 llamadas
    again = ingest.ingest_doc(str(doc), vault=vault, llm=llm, model_name="fake-small")
    assert again["skipped"] and llm.counter["calls"] == 1
    # forzar la reingesta: el caché por chunk evita la llamada al LLM
    forced = ingest.ingest_doc(str(doc), vault=vault, llm=llm, model_name="fake-small", force=True)
    assert forced["llm_calls"] == 0 and forced["cache_hits"] == 1 and llm.counter["calls"] == 1
    g = graph_store.build(vault)
    assert any(d["rel"] == "cubre" for _, _, d in g.edges(data=True))


def test_doc_without_llm_still_enters_as_source(tmp_path):
    vault = str(tmp_path / "vault")
    doc = tmp_path / "nota.md"
    doc.write_text("# Nota\n\nUn documento sin IDs.\n", encoding="utf-8")
    r = ingest.ingest_doc(str(doc), vault=vault, llm=None, model_name="")
    assert r["entities"] == 1 and r["llm_calls"] == 0


def test_sources_local_docs_and_confluence_stub(tmp_path):
    from sdlc_agent.knowledge.sources import ConfluenceMCPSource, LocalDocsSource

    (tmp_path / "a.md").write_text("# A", encoding="utf-8")
    (tmp_path / "ignorar.bin").write_text("x", encoding="utf-8")
    assert [os.path.basename(p) for p in LocalDocsSource(str(tmp_path)).documents()] == ["a.md"]
    import pytest

    with pytest.raises(NotImplementedError):
        list(ConfluenceMCPSource("SPACE").documents())


def test_local_docs_source_skips_the_vault(tmp_path, monkeypatch):
    from sdlc_agent.knowledge import model
    from sdlc_agent.knowledge.sources import LocalDocsSource

    vault = tmp_path / "vault"
    (vault / "wiki").mkdir(parents=True)
    (vault / "wiki" / "x.md").write_text("# x", encoding="utf-8")
    (tmp_path / "doc.md").write_text("# doc", encoding="utf-8")
    monkeypatch.setattr(model, "VAULT_DIR", str(vault))
    assert [os.path.basename(p) for p in LocalDocsSource(str(tmp_path)).documents()] == ["doc.md"]


def test_global_view_includes_every_workspace_vault(tmp_path):
    # Antes "Vault global (todos los proyectos)" leía solo el vault raíz: las
    # corridas de un workspace (vault/projects/<id>/) nunca aparecían ahí.
    vault = str(tmp_path / "vault")
    ingest.ingest_run(FIXTURE_ID, FIXTURE, vault=vault)
    ingest.ingest_run("20990101-000000-otra", FIXTURE, vault=os.path.join(vault, "projects", "grupo-x"))
    runs = {d["run"] for _, d in graph_store.build_all(vault).nodes(data=True)}
    assert {FIXTURE_ID, "20990101-000000-otra"} <= runs
    assert "20990101-000000-otra" not in {d["run"] for _, d in graph_store.build(vault).nodes(data=True)}
