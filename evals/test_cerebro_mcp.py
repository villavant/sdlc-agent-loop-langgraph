"""Cerebro CIX por MCP (cerebro_mcp.py) contra un cerebro falso por stdio
(evals/fixtures/fake_cerebro): lectura de la Solución y su vecindario, la pieza
de contexto por rol, la devolución del Entregable, continuar una corrida y los
fallos (ID inválido, inyección en una página del cerebro)."""

import json
import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.integrations import cerebro_mcp  # noqa: E402
from sdlc_agent.core import graph  # noqa: E402
from sdlc_agent.core import orchestrator  # noqa: E402
from sdlc_agent.core import resume  # noqa: E402
from sdlc_agent.config import workspace_config  # noqa: E402
from sdlc_agent.core.events import Hub  # noqa: E402
from sdlc_agent.storage import db as _storage_db  # noqa: E402
from evals.test_pipeline_e2e import FakeLLM, _script, IMPL_OK, env  # noqa: E402,F401

_FAKE = os.path.join(os.path.dirname(__file__), "fixtures", "fake_cerebro")


@pytest.fixture
def brain(tmp_path, monkeypatch):
    folder = tmp_path / "cerebro"
    shutil.copytree(_FAKE, folder)
    monkeypatch.setenv("CEREBRO_SYNC", "on")
    monkeypatch.setenv("CEREBRO_MCP_DIR", str(folder))
    monkeypatch.setenv("CEREBRO_MCP_PYTHON", sys.executable)
    monkeypatch.setenv("CEREBRO_PERFIL", "p2p")
    monkeypatch.delenv("CEREBRO_MCP_URL", raising=False)
    monkeypatch.delenv("CEREBRO_BACKEND", raising=False)
    monkeypatch.delenv("CEREBRO_DEVOLVER", raising=False)
    return folder


def _deliveries(folder):
    path = folder / "entregas.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_status_without_folder(monkeypatch):
    monkeypatch.delenv("CEREBRO_MCP_DIR", raising=False)
    monkeypatch.delenv("CEREBRO_MCP_URL", raising=False)
    active, reasons = cerebro_mcp.status()
    assert not active and "falta la carpeta del cerebro o la URL del MCP" in reasons


def test_solution_context_reads_neighborhood(brain):
    ctx = cerebro_mcp.solution_context("p2p:sol-001")
    assert ctx["ref"] == "P2P:SOL-001" and ctx["nombre"] == "Etiqueta de contactos habilitados"
    assert ctx["decisiones"] == ["P2P:DEC-002"]
    ids = [e["id"] for e in ctx["entidades"]]
    # la Decisión va primero; el Experimento llega por el segundo salto (DEC aplica_a EXP)
    assert ids[0] == "P2P:DEC-002" and "P2P:REQ-001" in ids and "P2P:EXP-101" in ids
    assert "## Requisitos de salida" in ctx["text"] and "GUI-504" in ctx["text"]
    assert "id: P2P:SOL-001" not in ctx["text"]  # sin el frontmatter de la página
    assert any(w.startswith("P2P:SOL-001: curado") for w in ctx["warnings"])


def test_solution_context_rejects_bad_id(brain):
    with pytest.raises(cerebro_mcp.CerebroError):
        cerebro_mcp.solution_context("no es un id")
    with pytest.raises(cerebro_mcp.CerebroError, match="no existe"):
        cerebro_mcp.solution_context("P2P:SOL-999")


def test_check_connection(brain):
    result = cerebro_mcp.check_connection()
    assert result["ok"], result


def test_brain_part_only_for_some_roles():
    state = {"requirement": "x", "brain_ref": "P2P:SOL-001", "brain_context": "contexto del cerebro"}
    kinds = lambda role: [p["kind"] for p in graph._context_parts(state, role)]  # noqa: E731
    assert "brain" in kinds("product_owner") and "brain" in kinds("qa_security")
    assert "brain" not in kinds("developer") and "brain" not in kinds("tech_lead")


def test_workspace_perfil():
    assert workspace_config.validate({"cerebro": {"perfil": "P2P"}}) == ({"cerebro": {"perfil": "p2p"}}, [])
    assert workspace_config.validate({"cerebro": {"perfil": "no vale"}})[1]
    assert cerebro_mcp.workspace_perfil({"cerebro": {"perfil": "ahorro"}}) == "ahorro"


def _run(env, brain_ref):
    llm = FakeLLM(_script([IMPL_OK]))
    env.patch.setattr(orchestrator, "get_llm", lambda role_id=None: llm)
    run_id = orchestrator.run_live("Construir la etiqueta", Hub(), base_dir=str(env.tmp), brain_ref=brain_ref)
    conn = _storage_db.connect(env.db)
    rows = conn.execute("SELECT type, payload FROM events WHERE run_id=? ORDER BY seq", (run_id,)).fetchall()
    conn.close()
    return run_id, llm, [(t, json.loads(p)) for t, p in rows]


def test_run_with_solution_reads_and_delivers(env, brain):
    run_id, llm, events = _run(env, "P2P:SOL-001")
    by_type = {t: p for t, p in events}
    assert by_type["run_start"]["brain_ref"] == "P2P:SOL-001"
    assert by_type["brain_context"]["ok"] and by_type["brain_context"]["ref"] == "P2P:SOL-001"
    assert "run_complete" in by_type, [t for t, _ in events]

    seen = dict(llm.seen)
    assert "P2P:REQ-001" in seen["Specify"] and "P2P:REQ-001" in seen["Review"]
    assert "P2P:REQ-001" not in seen["Implement"]

    delivered = by_type["brain_delivered"]
    assert delivered["ok"] and delivered["codigos"] == {"CIX-101": "P2P:CIX-101"}
    (sent,) = _deliveries(brain)
    assert sent["cerebro"] == "p2p"
    assert {"origen": "CIX-101", "relacion": "construye", "destino": "P2P:SOL-001"} in sent["relaciones"]
    assert {"origen": "CIX-101", "relacion": "implementa", "destino": "P2P:DEC-002"} in sent["relaciones"]
    (entregable,) = sent["entidades"]
    assert entregable["creado_por"] == "SDLC Agent Loop" and run_id in entregable["texto"]
    assert "RF-01" in entregable["texto"]


def test_run_without_deliver(env, brain, monkeypatch):
    monkeypatch.setenv("CEREBRO_DEVOLVER", "off")
    _, _, events = _run(env, "P2P:SOL-001")
    assert "brain_delivered" not in [t for t, _ in events]
    assert _deliveries(brain) == []


def test_unknown_solution_fails_before_llm(env, brain):
    _, llm, events = _run(env, "P2P:SOL-999")
    types_ = [t for t, _ in events]
    assert "run_failed" in types_ and "phase_start" not in types_
    assert llm.seen == []


def test_injection_in_brain_is_blocked(env, brain, monkeypatch):
    monkeypatch.setenv("CEREBRO_BACKEND", "inyeccion")
    _, llm, events = _run(env, "P2P:SOL-001")
    failed = dict(events)["run_failed"]["reason"]
    assert "contexto del cerebro" in failed and llm.seen == []


def test_resume_reuses_brain_context(env, brain):
    llm = FakeLLM({**_script([IMPL_OK]), "Plan": ["sin archivo"]})  # Plan nunca entrega: la corrida falla ahí
    env.patch.setattr(orchestrator, "get_llm", lambda role_id=None: llm)
    run_id = orchestrator.run_live("Construir la etiqueta", Hub(), base_dir=str(env.tmp), brain_ref="P2P:SOL-001")
    plan = resume.plan(run_id, db_path=env.db)
    assert plan["resumable"] and plan["brain"]["ref"] == "P2P:SOL-001"
    assert "P2P:REQ-001" in plan["brain"]["text"]
