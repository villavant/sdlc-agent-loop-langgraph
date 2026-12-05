"""Visor de ventana de contexto: el evento `context_window` describe
exactamente lo que recibió el modelo, pieza por pieza (sin LLM ni red)."""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.core import graph  # noqa: E402
from evals.test_pipeline_e2e import IMPL_OK, IMPL_SECRET, FakeLLM, _run, _script, env  # noqa: E402,F401
from sdlc_agent.llm import factory as llm_module  # noqa: E402
from sdlc_agent.core.roles import ROLES, ROLES_BY_ID  # noqa: E402


def _windows(rows):
    return [(r[1], json.loads(r[2])) for r in rows if r[0] == "context_window"]


def _joined(window):
    return "\n\n".join(p["text"] for p in window["parts"])


def test_parts_join_to_exactly_what_the_llm_received(env):  # noqa: F811
    llm = FakeLLM(_script([IMPL_OK]))
    _, rows = _run(env, llm)
    windows = _windows(rows)
    # una ventana por llamada al LLM, en el mismo orden
    assert len(windows) == len(llm.seen)
    for (phase, window), (_, human) in zip(windows, llm.seen):
        assert _joined(window) == human
        # el presupuesto es el resuelto para el proveedor del rol (ver llm.context_budget)
        role_id = next(r["id"] for r in ROLES if r["node_id"] == phase)
        expected = llm_module.context_budget(llm_module.resolve_role_model(role_id)[0])
        assert window["context_mode"] == "full" and window["budget"] == expected
        assert window["system_prompt"]["chars"] > 0


def test_context_grows_through_the_pipeline(env):  # noqa: F811
    _, rows = _run(env, FakeLLM(_script([IMPL_OK])))
    windows = dict((phase, w) for phase, w in _windows(rows))
    kinds = [p["kind"] for p in windows["specify"]["parts"]]
    assert kinds == ["constitution", "requirement", "inventory"]  # Specify arranca sin artefactos
    review_labels = [p["label"] for p in windows["review"]["parts"]]
    assert "REQUIREMENTS.md" in review_labels and "hello/greeter.py" in review_labels
    assert "test_report" in [p["kind"] for p in windows["review"]["parts"]]
    total = lambda w: sum(p["tokens_est"] for p in w["parts"])  # noqa: E731
    # los skills del stack agrandan unas fases más que otras: lo que se garantiza es que Specify es la más chica
    assert total(windows["specify"]) < min(total(windows["plan"]), total(windows["review"]))


def test_retry_attempt_carries_the_retry_note(env):  # noqa: F811
    _, rows = _run(env, FakeLLM(_script([IMPL_SECRET, IMPL_OK])))
    implement = [w for phase, w in _windows(rows) if phase == "implement"]
    assert [w["attempt"] for w in implement] == [1, 2]
    assert implement[0]["parts"][0]["kind"] != "retry_note"
    first = implement[1]["parts"][0]
    assert first["kind"] == "retry_note" and first["text"].startswith("Tu respuesta anterior")


def test_graph_mode_marks_digested_documents(env):  # noqa: F811
    env.patch.setenv("CONTEXT_MODE", "graph")
    _, rows = _run(env, FakeLLM(_script([IMPL_OK])))
    windows = dict((phase, w) for phase, w in _windows(rows))
    modes = {p["label"]: p["mode"] for p in windows["implement"]["parts"] if p["kind"] == "artifact"}
    # Developer necesita ARCHITECTURE y TASKS completos; REQUIREMENTS le llega resumido
    assert modes["ARCHITECTURE.md"] == "full" and modes["TASKS.md"] == "full"
    assert modes["REQUIREMENTS.md"] == "digest"


def test_long_parts_are_truncated_for_the_viewer():
    role = ROLES_BY_ID["developer"]
    big = "x" * (graph.CONTEXT_PART_TEXT_LIMIT + 500)
    payload = graph._context_window_payload(role, [graph._part("artifact", "big.py", big)], 1)
    (part,) = payload["parts"]
    assert part["truncated"] and part["chars"] == len(big)
    assert len(part["text"]) < len(big) and part["tokens_est"] == -(-len(big) // 4)
