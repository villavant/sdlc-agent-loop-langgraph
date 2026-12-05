"""Humano en el loop cuando el Review gate bloquea sin converger: la corrida se
pausa y una persona reintenta con una indicación, acepta el riesgo o corta
(con FakeLLM, sin red)."""

import json
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fastapi.testclient import TestClient  # noqa: E402

from sdlc_agent.core import graph  # noqa: E402
from sdlc_agent.core import orchestrator  # noqa: E402
from sdlc_agent.core.events import Hub  # noqa: E402
from sdlc_agent.harness import approval  # noqa: E402
from sdlc_agent.storage import db as _storage_db  # noqa: E402
from evals.test_pipeline_e2e import IMPL_OK, QA, FakeLLM, _script, env  # noqa: E402,F401

QA_BLOCK = (
    "REVIEW_GATE: BLOQUEA\nARCHIVO: QA_SECURITY.md\nH-01 — ALTO — Falta validar el nombre\n"
    "Afecta: RF-01, T-01\n===FIN ARCHIVO===\nListo, Developer."
)
GUIDANCE = "Validá que el nombre no esté vacío y devolvé un error claro."
JUSTIFICATION = "Demo interna sin datos reales; el riesgo H-01 se acepta hasta el próximo sprint."


def _run_paused(env, review_script, responder, timeout="20"):
    """Corre el pipeline con QA según `review_script` y responde cada pausa de
    intervención con `responder(payload) -> dict | None` (None = no responder)."""
    env.patch.setenv("HUMAN_ON_BLOCK", "on")
    env.patch.setenv("APPROVAL_TIMEOUT_SECONDS", timeout)
    script = _script([IMPL_OK])
    script["Review"] = review_script
    llm = FakeLLM(script)
    env.patch.setattr(orchestrator, "get_llm", lambda role_id=None: llm)
    hub = Hub()
    q = hub.subscribe()
    out = {}
    t = threading.Thread(target=lambda: out.update(run_id=orchestrator.run_live("Un saludador", hub, base_dir=str(env.tmp))))
    t.start()
    pauses = []
    while True:
        ev = q.get(timeout=60)
        if ev["type"] == "intervention_required":
            pauses.append(ev["payload"])
            decision = responder(ev["payload"], ev["run_id"])
            if decision is not None:
                assert approval.REGISTRY.resolve(ev["run_id"], decision, kind="intervention")
        if ev["type"] in ("run_complete", "run_failed"):
            break
    t.join(timeout=30)
    conn = _storage_db.connect(env.db)
    rows = conn.execute("SELECT type, phase, payload FROM events WHERE run_id=? ORDER BY seq", (out["run_id"],)).fetchall()
    conn.close()
    return out["run_id"], rows, pauses, llm


def _types(rows):
    return [r[0] for r in rows]


def _payloads(rows, type_):
    return [json.loads(r[2]) for r in rows if r[0] == type_]


def test_retry_with_guidance_reaches_developer_and_qa(env):  # noqa: F811
    # QA bloquea 2 veces, la persona da una indicación, y en el ciclo extra QA aprueba
    run_id, rows, pauses, llm = _run_paused(
        env, [QA_BLOCK, QA_BLOCK, QA], lambda p, rid: {"action": "retry", "text": GUIDANCE}
    )
    assert len(pauses) == 1 and pauses[0]["can_retry"] and "H-01 — ALTO — Falta validar el nombre" in pauses[0]["findings"]
    assert _payloads(rows, "intervention_result")[0]["action"] == "retry"
    complete = _payloads(rows, "run_complete")[0]
    assert complete["blocked"] is False and complete["gate_override"] is False

    windows = [(r[1], json.loads(r[2])) for r in rows if r[0] == "context_window"]
    implement_after = [w for phase, w in windows if phase == "implement"][-1]
    review_after = [w for phase, w in windows if phase == "review"][-1]
    for w in (implement_after, review_after):
        (part,) = [p for p in w["parts"] if p["kind"] == "human_guidance"]
        assert GUIDANCE in part["text"]
    # antes de intervenir, nadie veía la indicación
    first_implement = [w for phase, w in windows if phase == "implement"][0]
    assert not any(p["kind"] == "human_guidance" for p in first_implement["parts"])


def test_override_passes_the_gate_and_leaves_an_audit_trail(env):  # noqa: F811
    run_id, rows, pauses, _ = _run_paused(
        env, [QA_BLOCK], lambda p, rid: {"action": "override", "text": JUSTIFICATION}
    )
    types_ = _types(rows)
    assert "gate_override" in types_ and "run_blocked" not in types_
    override = _payloads(rows, "gate_override")[0]
    assert override["justification"] == JUSTIFICATION and override["open_findings"] == ["H-01"]
    complete = _payloads(rows, "run_complete")[0]
    assert complete["blocked"] is False and complete["gate_override"] is True
    # con override sigue a Deploy
    assert "deploy" in [r[1] for r in rows if r[0] == "phase_start"]
    qa = (env.tmp / "artifacts" / run_id / "QA_SECURITY.md").read_text(encoding="utf-8")
    assert "## Override humano del Review gate" in qa and JUSTIFICATION in qa and "H-01" in qa


def test_abort_ends_blocked_like_before(env):  # noqa: F811
    _, rows, _, _ = _run_paused(env, [QA_BLOCK], lambda p, rid: {"action": "abort", "text": ""})
    types_ = _types(rows)
    assert "run_blocked" in types_ and "deploy" not in [r[1] for r in rows if r[0] == "phase_start"]
    assert _payloads(rows, "run_complete")[0]["blocked"] is True


def test_no_answer_times_out_and_cuts_the_run(env):  # noqa: F811
    _, rows, _, _ = _run_paused(env, [QA_BLOCK], lambda p, rid: None, timeout="1")
    result = _payloads(rows, "intervention_result")[0]
    assert result["action"] == "abort" and result["timed_out"] is True
    assert "run_blocked" in _types(rows)


def test_human_retries_are_capped_and_the_api_enforces_it(env):  # noqa: F811
    from sdlc_agent.api.main import app

    client = TestClient(app)
    seen = []

    def responder(payload, run_id):
        seen.append(payload["can_retry"])
        if payload["can_retry"]:
            return {"action": "retry", "text": GUIDANCE}
        # sin reintentos disponibles, la API rechaza `retry` y acepta `abort`
        assert client.post(f"/api/runs/{run_id}/intervention", json={"action": "retry", "text": GUIDANCE}).status_code == 409
        assert client.post(f"/api/runs/{run_id}/intervention", json={"action": "abort"}).status_code == 200
        return None

    _, rows, _, _ = _run_paused(env, [QA_BLOCK], responder)
    assert seen == [True] * graph.MAX_HUMAN_INTERVENTIONS + [False]
    assert "run_blocked" in _types(rows)


def test_intervention_api_validates_input(tmp_path):
    from sdlc_agent.api.main import app

    c = TestClient(app)
    url = "/api/runs/r-int/intervention"
    assert c.post(url, json={"action": "retry", "text": GUIDANCE}).status_code == 404  # nada pendiente
    approval.REGISTRY.open("r-int", "intervention", {"can_retry": True})
    try:
        assert c.post(url, json={"action": "saltar"}).status_code == 400
        assert c.post(url, json={"action": "retry", "text": "ok"}).status_code == 400  # indicación muy corta
        assert c.post(url, json={"action": "override", "text": "porque sí"}).status_code == 400  # justificación corta
        # la aprobación de Deploy no puede responder una intervención (ni al revés)
        assert c.post("/api/runs/r-int/approval", json={"approved": True}).status_code == 404
        assert c.post(url, json={"action": "override", "text": JUSTIFICATION}).status_code == 200
        assert approval.REGISTRY.get("r-int") is None  # ya resuelta
    finally:
        approval.REGISTRY.close("r-int")


def test_intervention_off_keeps_the_old_behavior(env):  # noqa: F811
    env.patch.setenv("HUMAN_ON_BLOCK", "off")
    script = _script([IMPL_OK])
    script["Review"] = [QA_BLOCK]
    llm = FakeLLM(script)
    env.patch.setattr(orchestrator, "get_llm", lambda role_id=None: llm)
    run_id = orchestrator.run_live("Un saludador", Hub(), base_dir=str(env.tmp))
    conn = _storage_db.connect(env.db)
    types_ = [r[0] for r in conn.execute("SELECT type FROM events WHERE run_id=?", (run_id,))]
    conn.close()
    assert "intervention_required" not in types_ and "run_blocked" in types_
