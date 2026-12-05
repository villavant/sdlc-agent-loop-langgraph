"""Skills por stack: cada rol recibe solo los suyos, resumidos con un
presupuesto de contexto chico, y llegan al contexto de la fase."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.core import graph  # noqa: E402
from sdlc_agent.core import skills  # noqa: E402
from sdlc_agent.core.roles import ROLES  # noqa: E402

ROLE_IDS = {r["id"] for r in ROLES}


def test_every_shipped_skill_is_well_formed():
    stacks = [d for d in os.listdir(skills.SKILLS_DIR) if os.path.isdir(os.path.join(skills.SKILLS_DIR, d))]
    assert {"agente-langgraph", "agente-maf", "frontend-react"} <= set(stacks)
    constitutions = os.path.join(os.path.dirname(skills.SKILLS_DIR), "constitutions")
    for stack in stacks:
        assert os.path.isfile(os.path.join(constitutions, f"{stack}.md")), f"skills/{stack} sin Constitution"
        for s in skills.list_skills(stack):
            assert s["summary"] and s["body"], f"{stack}/{s['id']} sin resumen o cuerpo"
            assert set(s["roles"]) <= ROLE_IDS, f"{stack}/{s['id']} con roles desconocidos: {s['roles']}"


def test_each_role_gets_only_its_skills_and_briefly_on_small_budgets():
    dev = skills.for_role("agente-langgraph", "developer", budget=200000)
    qa = skills.for_role("agente-langgraph", "qa_security", budget=200000)
    assert "def build_graph" in dev and "Checklist de QA" not in dev
    assert "Checklist de QA para agentes" in qa and "def build_graph" not in qa
    brief = skills.for_role("agente-langgraph", "developer", budget=8000)
    assert "def build_graph" not in brief and "- Grafo LangGraph con memoria por sesión:" in brief
    assert skills.for_role("sin-skills", "developer") == ""
    assert skills.for_role("../constitutions", "developer") == ""  # nunca arma rutas con un id raro


def test_skills_reach_the_phase_context():
    state = {"requirement": "un asistente", "constitution": "C", "stack_id": "agente-maf", "artifacts": {}}
    kinds = [p["kind"] for p in graph._context_parts(state, "developer", budget=200000)]
    assert kinds[:2] == ["constitution", "skill"]
    assert "skill" not in [p["kind"] for p in graph._context_parts(state, "product_owner", budget=200000)]


def test_workspace_can_disable_platform_skills_and_add_its_own():
    from sdlc_agent.config import workspace_config

    stack = "frontend-react"
    off = f"{stack}/01-estructura-e-imports"
    clean, errors = workspace_config.validate(
        {"skills": {"disabled": [off], "custom": [{"nombre": "Convenciones del equipo", "roles": ["developer"], "cuerpo": "Usar nuestro Button de src/ui."}]}}
    )
    assert not errors
    cfg = clean["skills"]
    assert cfg["disabled"] == [off] and cfg["custom"][0]["id"] == "propio-convenciones-del-equipo"
    assert cfg["custom"][0]["resumen"]  # sin resumen propio se arma uno del cuerpo

    base = skills.for_role(stack, "developer", budget=200000)
    mine = skills.for_role(stack, "developer", budget=200000, skills_config=cfg)
    assert "Estructura e imports que existen" in base and "Estructura e imports que existen" not in mine
    assert "Convenciones del equipo" in mine and "Usar nuestro Button" in mine
    # solo llega a los roles que eligió el equipo
    assert "Convenciones del equipo" not in skills.for_role(stack, "qa_security", budget=200000, skills_config=cfg)


def test_custom_skills_apply_even_if_the_stack_has_none_and_reach_the_context():
    cfg = {"custom": [{"id": "propio-x", "nombre": "Regla X", "roles": ["developer"], "resumen": "r", "cuerpo": "cuerpo de la regla X"}]}
    state = {"requirement": "algo", "constitution": "C", "stack_id": "sin-skills", "artifacts": {}, "skills": cfg}
    parts = graph._context_parts(state, "developer", budget=200000)
    assert any(p["kind"] == "skill" and "cuerpo de la regla X" in p["text"] for p in parts)


def test_skill_validation_rejects_bad_input():
    from sdlc_agent.config import workspace_config

    def errs(value):
        return workspace_config.validate({"skills": value})[1]

    assert errs({"disabled": ["../etc/passwd"]})
    assert errs({"custom": [{"nombre": "", "cuerpo": "x"}]})
    assert errs({"custom": [{"nombre": "A", "cuerpo": ""}]})
    assert errs({"custom": [{"nombre": "A", "cuerpo": "x", "roles": []}]})
    assert errs({"custom": [{"nombre": "A", "cuerpo": "x", "roles": ["hacker"]}]})
    assert errs({"custom": [{"nombre": "A", "cuerpo": "x" * (workspace_config.MAX_SKILL_BODY_CHARS + 1)}]})
    assert errs({"custom": [{"nombre": str(i), "cuerpo": "x"} for i in range(workspace_config.MAX_SKILLS + 1)]})
    assert not errs({"custom": [{"nombre": "A", "cuerpo": "x"}, {"nombre": "A", "cuerpo": "y"}]})
