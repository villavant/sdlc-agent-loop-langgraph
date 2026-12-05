"""Pipeline completo con un LLM falso (sin red ni API key): guardrails de
salida con reintento, verificación de tests en el sandbox, aprobación humana,
path traversal e ingesta al grafo de conocimiento."""

import os
import shutil
import sys
import threading
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.core import orchestrator  # noqa: E402
from sdlc_agent.core.events import Hub  # noqa: E402
from sdlc_agent.harness import approval  # noqa: E402
from sdlc_agent.knowledge import graph_store, ingest, lint  # noqa: E402
from sdlc_agent.storage import db as _storage_db  # noqa: E402

_ROOT = os.path.join(os.path.dirname(__file__), "..")

REQ = "ARCHIVO: REQUIREMENTS.md\nObjetivo\nRF-01 — Saludar por nombre\nCA-01.1 — Devuelve 'hola <nombre>'\n===FIN ARCHIVO===\nListo, Arquitecto."
ARCH = "ARCHIVO: ARCHITECTURE.md\nCMP-01 — Módulo greeter\nCubre: RF-01\n===FIN ARCHIVO===\nListo, Tech Lead."
TASKS = "ARCHIVO: TASKS.md\nT-01 — Implementar greet (Cubre: RF-01, CMP-01)\n===FIN ARCHIVO===\nListo, Developer."
IMPL_OK = (
    "ARCHIVO: hello/greeter.py\ndef greet(name):\n    return f'hola {name}'\n===FIN ARCHIVO===\n"
    "ARCHIVO: hello/test_greeter.py\nfrom hello.greeter import greet\n\n# Verifica: RF-01, T-01\n"
    "def test_greet():\n    assert greet('a') == 'hola a'\n===FIN ARCHIVO===\nListo, QA."
)
IMPL_SECRET = IMPL_OK.replace("def greet", "API_KEY = 'sk-abcdefghijklmnopqrstuvwxyz123456'\n\ndef greet")
IMPL_BAD_TEST = IMPL_OK.replace("== 'hola a'", "== 'chau a'")
IMPL_TRAVERSAL = IMPL_OK + "\nARCHIVO: ../escapado.txt\nfuera\n===FIN ARCHIVO==="
QA = "REVIEW_GATE: PASA\nARCHIVO: QA_SECURITY.md\nH-01 — BAJO — Nada grave\nAfecta: RF-01, T-01\n===FIN ARCHIVO===\nListo, DevOps."
DEPLOY = "ARCHIVO: DEPLOYMENT.md\nPasos de despliegue.\n===FIN ARCHIVO===\nFin del flujo."


class FakeLLM:
    def __init__(self, script):
        self.script = {k: list(v) for k, v in script.items()}
        self.seen = []

    def stream(self, messages, config=None):
        system, human = messages[0].content, messages[1].content
        role = next(r for r in ("Specify", "Plan", "Tasks", "Implement", "Review", "Deploy") if f"Fase SDD: {r}" in system)
        queue = self.script[role]
        text = queue.pop(0) if len(queue) > 1 else queue[0]
        self.seen.append((role, human))
        for i in range(0, len(text), 400):
            yield types.SimpleNamespace(content=text[i : i + 400], usage_metadata=None)
        yield types.SimpleNamespace(content="", usage_metadata={"input_tokens": len(human) // 4, "output_tokens": len(text) // 4, "total_tokens": 0})


def _script(impl):
    return {"Specify": [REQ], "Plan": [ARCH], "Tasks": [TASKS], "Implement": impl, "Review": [QA], "Deploy": [DEPLOY]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    shutil.copytree(os.path.join(_ROOT, "constitutions"), tmp_path / "constitutions")
    db = str(tmp_path / "app.db")
    vault = str(tmp_path / "vault")
    monkeypatch.setattr(orchestrator, "DB_PATH", db)
    monkeypatch.setattr(ingest, "VAULT_DIR", vault)
    monkeypatch.setattr(orchestrator, "get_callbacks", lambda: [])
    monkeypatch.delenv("REQUIRE_APPROVAL", raising=False)
    monkeypatch.delenv("CONTEXT_MODE", raising=False)
    return types.SimpleNamespace(tmp=tmp_path, db=db, vault=vault, patch=monkeypatch)


def _run(env, llm, requirement="Un saludador por nombre"):
    env.patch.setattr(orchestrator, "get_llm", lambda role_id=None: llm)
    run_id = orchestrator.run_live(requirement, Hub(), base_dir=str(env.tmp))
    conn = _storage_db.connect(env.db)
    rows = conn.execute("SELECT type, phase, payload FROM events WHERE run_id=? ORDER BY seq", (run_id,)).fetchall()
    conn.close()
    return run_id, rows


def _types(rows):
    return [r[0] for r in rows]


def test_happy_path_with_guardrail_retry_tests_and_kg(env):
    llm = FakeLLM(_script([IMPL_SECRET, IMPL_OK]))
    run_id, rows = _run(env, llm)
    types_ = _types(rows)
    # el secreto del primer intento de Implement fue bloqueado y reintentado
    assert "guardrail_triggered" in types_ and "validation_failed" in types_
    assert "run_complete" in types_ and "run_failed" not in types_
    # el harness ejecutó los tests en el sandbox y pasaron
    import json

    tool_calls = [json.loads(r[2]) for r in rows if r[0] == "tool_call"]
    assert any(t["tool"] == "run_tests" and t["passed"] is True for t in tool_calls)
    # métricas de uso emitidas por fase
    assert types_.count("usage") >= 6
    # el secreto nunca llegó a disco
    greeter = env.tmp / "artifacts" / run_id / "hello" / "greeter.py"
    assert greeter.is_file() and "sk-abc" not in greeter.read_text()
    # la corrida alimentó el grafo, con trazabilidad completa y sin huecos
    assert "kg_updated" in types_
    g, report = lint.lint(env.vault)
    assert report["gaps"] == {} and report["broken_links"] == []
    codes = {d["codigo"] for _, d in g.nodes(data=True)}
    assert {"RF-01", "CMP-01", "T-01", "H-01"} <= codes
    assert any(d["tipo"] == "test" for _, d in g.nodes(data=True))


def test_failing_tests_trigger_one_retry_and_reach_qa(env):
    llm = FakeLLM(_script([IMPL_BAD_TEST]))  # siempre entrega el test roto
    run_id, rows = _run(env, llm)
    assert "run_complete" in _types(rows)
    implement_calls = [h for role, h in llm.seen if role == "Implement"]
    assert len(implement_calls) == 2  # intento inicial + 1 reintento por tests fallidos
    assert "FALLAN" in implement_calls[1]
    qa_context = next(h for role, h in llm.seen if role == "Review")
    assert "Tests FALLARON" in qa_context  # QA recibe evidencia objetiva


def test_path_traversal_is_denied_at_persist(env):
    llm = FakeLLM(_script([IMPL_TRAVERSAL]))
    run_id, rows = _run(env, llm)
    assert "permission_denied" in _types(rows)
    assert not (env.tmp / "artifacts" / "escapado.txt").exists()
    assert not (env.tmp / "escapado.txt").exists()
    assert (env.tmp / "artifacts" / run_id / "hello" / "greeter.py").is_file()  # el resto sí se guardó


def test_graph_mode_uses_summaries_for_later_phases(env):
    env.patch.setenv("CONTEXT_MODE", "graph")
    llm = FakeLLM(_script([IMPL_OK]))
    _run(env, llm)
    qa_context = next(h for role, h in llm.seen if role == "Review")
    assert "(resumen)" in qa_context and "hello/greeter.py" in qa_context  # código completo, docs en resumen


def test_context_quality_emitted_per_phase(env):
    import json

    llm = FakeLLM(_script([IMPL_OK]))
    run_id, rows = _run(env, llm)
    payloads = {r[1]: json.loads(r[2]) for r in rows if r[0] == "context_quality"}
    assert set(payloads) == {"specify", "plan", "tasks", "implement", "review", "deploy"}
    for phase, payload in payloads.items():
        assert 0 <= payload["score"] <= 100
        assert 0 <= payload["budget"] <= 100
        assert 0 <= payload["redundancy"] <= 100
        assert payload["consistency"] == 100  # el fixture happy-path no tiene referencias rotas
        assert payload["issues"] == []
    # la convergencia solo aplica desde que arranca el loop de Review (acá nunca bloquea)
    assert payloads["review"]["convergence"] is None


def test_context_quality_flags_broken_reference(env):
    import json

    tasks_with_broken_ref = TASKS.replace("Cubre: RF-01, CMP-01", "Cubre: RF-01, CMP-99")
    script = _script([IMPL_OK])
    script["Tasks"] = [tasks_with_broken_ref]
    llm = FakeLLM(script)
    _, rows = _run(env, llm)
    payload = next(json.loads(r[2]) for r in rows if r[0] == "context_quality" and r[1] == "tasks")
    assert any("CMP-99" in issue for issue in payload["issues"])
    assert payload["consistency"] < 100


@pytest.mark.parametrize("decision,expected_type", [(True, "run_complete"), (False, "run_blocked")])
def test_human_approval_gates_deploy(env, decision, expected_type):
    env.patch.setenv("REQUIRE_APPROVAL", "1")
    env.patch.setenv("APPROVAL_TIMEOUT_SECONDS", "20")
    llm = FakeLLM(_script([IMPL_OK]))
    env.patch.setattr(orchestrator, "get_llm", lambda role_id=None: llm)
    hub = Hub()
    q = hub.subscribe()
    out = {}

    def target():
        out["run_id"] = orchestrator.run_live("Un saludador", hub, base_dir=str(env.tmp))

    t = threading.Thread(target=target)
    t.start()
    run_id = None
    while True:
        ev = q.get(timeout=30)
        if ev["type"] == "approval_required":
            run_id = ev["run_id"]
            break
    assert approval.REGISTRY.resolve(run_id, decision)
    t.join(timeout=30)
    conn = _storage_db.connect(env.db)
    types_ = [r[0] for r in conn.execute("SELECT type FROM events WHERE run_id=? ORDER BY seq", (run_id,))]
    phases = [r[0] for r in conn.execute("SELECT phase FROM events WHERE run_id=? AND type='phase_start'", (run_id,))]
    conn.close()
    assert expected_type in types_ and "approval_result" in types_
    assert ("deploy" in phases) == decision
