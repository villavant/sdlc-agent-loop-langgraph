"""Configuración propia de un workspace: Constitution, fichas de rol, loop,
guardrails y LLM — validación, API (la key nunca sale) y efecto real sobre
una corrida (con FakeLLM, sin red)."""

import json
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fastapi.testclient import TestClient  # noqa: E402

from sdlc_agent.core import orchestrator  # noqa: E402
from sdlc_agent.config import workspace_config  # noqa: E402
from sdlc_agent.storage import db as app_db  # noqa: E402
from sdlc_agent.api.routers import projects as projects_router  # noqa: E402
from sdlc_agent.core.events import Hub  # noqa: E402
from evals.test_intervention import QA_BLOCK  # noqa: E402
from evals.test_pipeline_e2e import IMPL_OK, FakeLLM, _script, env  # noqa: E402,F401
from sdlc_agent.harness import approval  # noqa: E402
from sdlc_agent.knowledge import model as kg_model  # noqa: E402
from sdlc_agent.core.roles import ROLES_BY_ID, effective_roles  # noqa: E402
from sdlc_agent.storage import db as _storage_db  # noqa: E402

ROLES_MIN = ["product_owner", "developer", "qa_security"]
KEY = "gsk_clave-del-grupo-1234567890"


class RecordingLLM(FakeLLM):
    """FakeLLM que además guarda el system prompt de cada llamada."""

    def stream(self, messages, config=None):
        self.systems = getattr(self, "systems", []) + [messages[0].content]
        yield from super().stream(messages, config)


def _run(env, config, llm=None, requirement="Un saludador por nombre", get_llm=None):  # noqa: F811
    env.patch.setattr(kg_model, "VAULT_DIR", env.vault)
    app_db.init_db(env.db)
    app_db.create_project("grupo-a", "Grupo A", ROLES_MIN, config=config, db_path=env.db)
    llm = llm or RecordingLLM(_script([IMPL_OK]))
    env.patch.setattr(orchestrator, "get_llm", get_llm or (lambda role_id=None: llm))
    run_id = orchestrator.run_live(requirement, Hub(), base_dir=str(env.tmp), project_id="grupo-a")
    conn = _storage_db.connect(env.db)
    rows = conn.execute("SELECT type, phase, payload FROM events WHERE run_id=? ORDER BY seq", (run_id,)).fetchall()
    conn.close()
    return run_id, rows, llm


def _payloads(rows, type_):
    return [json.loads(r[2]) for r in rows if r[0] == type_]


# --- validación y saneo --------------------------------------------------------

def test_validate_rejects_out_of_range_and_unknown_values():
    _, errors = workspace_config.validate(
        {
            "constitution": "x" * (workspace_config.MAX_CONSTITUTION_CHARS + 1),
            "roles": {"inventado": {"objetivo": "x"}, "developer": {"puede": "y" * 500}},
            "loop": {"max_review_cycles": 9, "human_on_block": "si"},
            "llm": {"provider": "mi-proveedor", "model": ""},
            "otra": 1,
        }
    )
    text = " | ".join(errors)
    for expected in ("Constitution supera", "rol desconocido", "'puede' supera", "max_review_cycles", "human_on_block", "llm.provider", "llm.model", "sección desconocida"):
        assert expected in text


def test_merge_keeps_the_key_unless_replaced_and_null_clears_a_section():
    clean, errors = workspace_config.validate({"llm": {"provider": "groq", "model": "m1", "api_key": KEY}, "constitution": "Regla 1"})
    assert not errors
    config = workspace_config.merge({}, clean)
    # cambiar solo el modelo conserva la key; cambiar de proveedor la descarta
    same = workspace_config.merge(config, workspace_config.validate({"llm": {"provider": "groq", "model": "m2"}})[0])
    assert same["llm"] == {"provider": "groq", "model": "m2", "api_key": KEY}
    other = workspace_config.merge(config, workspace_config.validate({"llm": {"provider": "openai", "model": "gpt"}})[0])
    assert "api_key" not in other["llm"]
    cleared = workspace_config.merge(config, workspace_config.validate({"constitution": None, "llm": None})[0])
    assert cleared == {}


def test_api_never_returns_the_llm_key(tmp_path, monkeypatch):
    db = str(tmp_path / "app.db")
    app_db.init_db(db)
    monkeypatch.setattr(projects_router, "DB_PATH", db)
    from sdlc_agent.api.main import app

    c = TestClient(app)
    created = c.post("/api/projects", json={"name": "Grupo A", "config": {"llm": {"provider": "groq", "model": "m", "api_key": KEY}}})
    pid = created.json()["id"]
    updated = c.put(f"/api/projects/{pid}", json={"config": {"constitution": "Regla 1: sin datos reales"}})
    for response in (created, updated, c.get(f"/api/projects/{pid}"), c.get("/api/projects")):
        assert response.status_code == 200 and KEY not in response.text
    llm = updated.json()["config"]["llm"]
    assert llm == {"provider": "groq", "model": "m", "key_present": True, "key_hint": KEY[-4:]}
    # un cambio de config no toca los roles activos, y la key sigue guardada
    assert updated.json()["active_roles"] == ROLES_MIN
    assert app_db.get_project(pid, db_path=db)["config"]["llm"]["api_key"] == KEY
    bad = c.put(f"/api/projects/{pid}", json={"config": {"loop": {"max_review_cycles": 7}}})
    assert bad.status_code == 400 and "max_review_cycles" in bad.json()["error"]
    assert c.get("/api/roles").json()["roles"][0]["entrega"].startswith("REQUIREMENTS.md")


def test_guardrail_tester_endpoint(tmp_path):
    from sdlc_agent.api.main import app

    c = TestClient(app)
    rules = [{"nombre": "tarjeta", "etapa": "entrada", "tipo": "regex", "patron": r"\b\d{16}\b", "accion": "bloquea"}]
    hit = c.post("/api/guardrails/test", json={"rules": rules, "text": "cobrar a 4111111111111111", "etapa": "entrada"}).json()
    assert hit["action"] == "block" and "4111111111111111" not in json.dumps(hit)  # el valor va enmascarado
    assert c.post("/api/guardrails/test", json={"rules": rules, "text": "sin datos", "etapa": "entrada"}).json()["action"] == "allow"
    assert c.post("/api/guardrails/test", json={"rules": [{"etapa": "entrada", "patron": "(", "accion": "bloquea"}], "text": "x"}).status_code == 400


# --- efecto sobre una corrida --------------------------------------------------------

def test_effective_roles_appends_the_ficha_and_keeps_the_protocol():
    assert effective_roles(None) is ROLES_BY_ID
    roles = effective_roles({"developer": {"objetivo": "Código mínimo", "no_puede": "Usar librerías externas"}})
    prompt = roles["developer"]["system_prompt"]
    assert prompt.startswith(ROLES_BY_ID["developer"]["system_prompt"])
    assert "Objetivo: Código mínimo" in prompt and "No puede: Usar librerías externas" in prompt and "gana el protocolo" in prompt
    assert roles["qa_security"] is ROLES_BY_ID["qa_security"]  # sin ficha, el rol queda intacto


def test_constitution_and_ficha_of_the_workspace_reach_the_agents(env):  # noqa: F811
    config = {
        "constitution": "Regla 1: nunca registrar el número de tarjeta completo.",
        "roles": {"developer": {"no_puede": "Guardar datos en archivos de texto"}},
    }
    _, rows, llm = _run(env, config)
    start = _payloads(rows, "run_start")[0]
    assert start["constitution_id"] == "custom" and start["constitution_label"] == "Constitution del workspace"
    assert all("nunca registrar el número de tarjeta completo" in human for _, human in llm.seen)
    developer = next(s for s in llm.systems if "Fase SDD: Implement" in s)
    owner = next(s for s in llm.systems if "Fase SDD: Specify" in s)
    assert "No puede: Guardar datos en archivos de texto" in developer
    assert "Ficha definida por el equipo" not in owner
    assert "run_complete" in [r[0] for r in rows]


def test_loop_config_of_the_workspace_bounds_the_review_loop(env):  # noqa: F811
    script = _script([IMPL_OK])
    script["Review"] = [QA_BLOCK]
    # 1 ciclo y sin pausa humana: el primer BLOQUEA corta la corrida (el global es 2)
    _, rows, llm = _run(env, {"loop": {"max_review_cycles": 1, "human_on_block": False}}, llm=RecordingLLM(script))
    assert [role for role, _ in llm.seen].count("Review") == 1
    blocked = _payloads(rows, "run_blocked")[0]
    assert blocked["cycles"] == 1 and "1 vez" in blocked["reason"]
    assert _payloads(rows, "run_complete")[0]["blocked"] is True


def test_workspace_can_require_approval_before_deploy(env):  # noqa: F811
    env.patch.setenv("APPROVAL_TIMEOUT_SECONDS", "20")
    env.patch.setattr(kg_model, "VAULT_DIR", env.vault)
    app_db.init_db(env.db)
    config = {"loop": {"require_approval": True}}
    app_db.create_project("grupo-a", "Grupo A", ROLES_MIN + ["devops"], config=config, db_path=env.db)
    env.patch.setattr(orchestrator, "get_llm", lambda role_id=None: FakeLLM(_script([IMPL_OK])))
    hub = Hub()
    q = hub.subscribe()
    t = threading.Thread(target=lambda: orchestrator.run_live("Un saludador", hub, base_dir=str(env.tmp), project_id="grupo-a"))
    t.start()
    while True:
        ev = q.get(timeout=30)
        if ev["type"] == "approval_required":
            assert ev["phase"] == "deploy" and approval.REGISTRY.resolve(ev["run_id"], True)
        if ev["type"] in ("run_complete", "run_failed"):
            break
    t.join(timeout=30)
    assert ev["type"] == "run_complete"


def test_workspace_llm_is_used_for_every_role_and_reported(env):  # noqa: F811
    calls = []
    fake = FakeLLM(_script([IMPL_OK]))

    def get_llm(role_id=None, workspace_llm=None):
        calls.append((role_id, workspace_llm))
        return fake

    config = {"llm": {"provider": "openai", "model": "gpt-del-grupo", "api_key": KEY}}
    _, rows, _ = _run(env, config, get_llm=get_llm)
    assert len(calls) == 6 and all(ws == config["llm"] for _, ws in calls)
    start = _payloads(rows, "run_start")[0]
    assert (start["provider"], start["model"]) == ("openai", "gpt-del-grupo")
    assert KEY not in json.dumps([r[2] for r in rows])  # la key no aparece en ningún evento


def test_get_llm_passes_the_workspace_key_to_the_client(monkeypatch):
    from sdlc_agent.llm import factory as llm_module

    captured = {}
    monkeypatch.setattr(llm_module, "init_chat_model", lambda model, **kw: captured.update(model=model, **kw) or "cliente")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert llm_module.get_llm("developer", workspace_llm={"provider": "groq", "model": "m", "api_key": KEY}) == "cliente"
    assert captured["model"] == "m" and captured["model_provider"] == "groq" and captured["api_key"] == KEY
    try:
        llm_module.get_llm("developer", workspace_llm={"provider": "groq", "model": "m"})
        raise AssertionError("debía fallar sin key")
    except llm_module.MissingApiKeyError as exc:
        assert "Workspace" in str(exc)


def test_preset_shown_in_the_dashboard_matches_the_real_defaults(monkeypatch):
    from sdlc_agent.core import graph
    from sdlc_agent.config import graph_defaults
    from sdlc_agent.config import integration_settings
    from sdlc_agent.core.roles import DEFAULT_FICHAS, ROLES

    monkeypatch.delenv("HUMAN_ON_BLOCK", raising=False)
    monkeypatch.delenv("REQUIRE_APPROVAL", raising=False)
    assert graph_defaults.LOOP_DEFAULTS == {
        "max_review_cycles": graph.MAX_REVIEW_CYCLES,
        "max_validation_retries": graph.MAX_VALIDATION_RETRIES,
        "human_on_block": integration_settings.is_on("HUMAN_ON_BLOCK"),
        "require_approval": approval.enabled(),
        "context_budget": graph.LoopConfig().context_budget,
    }
    # toda ficha preestablecida es válida como ficha de workspace (largo y campos)
    assert set(DEFAULT_FICHAS) == {r["id"] for r in ROLES}
    clean, errors = workspace_config.validate({"roles": DEFAULT_FICHAS})
    assert not errors and clean["roles"] == DEFAULT_FICHAS

    from sdlc_agent.api.main import app

    meta = TestClient(app).get("/api/roles").json()
    assert meta["loop_default"] == graph_defaults.LOOP_DEFAULTS and len(meta["builtin_guardrails"]) == 5
    assert all(r["ficha_default"]["objetivo"] for r in meta["roles"])
