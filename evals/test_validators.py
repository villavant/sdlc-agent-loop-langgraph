"""Regresión de `graph._validate` y de la trazabilidad de IDs entre fases."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.core.graph import _validate  # noqa: E402
from sdlc_agent.core.roles import ROLES_BY_ID  # noqa: E402

REQ = "RF-01 — Calcular\nCA-01.1 x\nRF-02 — Predecir\n"


def test_specify_requires_rf_ids():
    role = ROLES_BY_ID["product_owner"]
    ok = [("REQUIREMENTS.md", REQ, "doc")]
    bad = [("REQUIREMENTS.md", "Historia 1: calcular", "doc")]
    assert _validate(role, ok, "") == []
    assert any("RF-01" in r for r in _validate(role, bad, ""))


def test_tasks_must_cover_every_rf():
    role = ROLES_BY_ID["tech_lead"]
    state = {"artifacts": {"REQUIREMENTS.md": REQ}}
    partial = [("TASKS.md", "T-01 — hacer algo (Cubre: RF-01)", "doc")]
    full = [("TASKS.md", "T-01 (Cubre: RF-01)\nT-02 (Cubre: RF-02)", "doc")]
    assert any("RF-02" in r for r in _validate(role, partial, "", state))
    assert _validate(role, full, "", state) == []


def test_review_gate_token_still_required():
    role = ROLES_BY_ID["qa_security"]
    extracted = [("QA_SECURITY.md", "H-01", "doc")]
    assert _validate(role, extracted, "REVIEW_GATE: PASA\nok") == []
    assert _validate(role, extracted, "sin token")


def test_review_gate_verdict_inside_a_sentence_is_accepted():
    role = ROLES_BY_ID["qa_security"]
    extracted = [("QA_SECURITY.md", "H-01", "doc")]
    text = "Necesito el código para continuar.REVIEW_GATE: BLOQUEA\nEntrego el informe.\nARCHIVO: QA_SECURITY.md\n"
    assert _validate(role, extracted, text) == []
    assert _validate(role, extracted, "ARCHIVO: QA_SECURITY.md\nREVIEW_GATE: PASA")


def test_plan_blocks_heavy_framework_not_allowed_by_constitution():
    role = ROLES_BY_ID["architect"]
    arch_react = [("ARCHITECTURE.md", "CMP-01 — Stack: React + Vite\nCubre: RF-01", "doc")]
    arch_vanilla = [("ARCHITECTURE.md", "CMP-01 — Stack: HTML/CSS/JS vanilla\nCubre: RF-01", "doc")]

    # perfil "default" (Genérico Python simple): React no está permitido si
    # el requerimiento no lo pidió explícitamente
    state = {"constitution_id": "default", "requirement": "una landing page para mi empresa"}
    assert any("react" in r.lower() for r in _validate(role, arch_react, "", state))
    assert _validate(role, arch_vanilla, "", state) == []

    # el mismo React sí se permite si el requerimiento lo pidió explícito
    state_explicit = {"constitution_id": "default", "requirement": "una landing page en React para mi empresa"}
    assert _validate(role, arch_react, "", state_explicit) == []

    # perfil "frontend-react": React es el stack propio del perfil, nunca se bloquea
    state_react_profile = {"constitution_id": "frontend-react", "requirement": "una landing page"}
    assert _validate(role, arch_react, "", state_react_profile) == []


def test_developer_must_deliver_the_local_files_it_imports():
    role = ROLES_BY_ID["developer"]
    app = "import { estado } from './lib/estados';\nimport Form from './components/Form';\nexport default () => null;"
    test = "import { describe } from 'vitest';\nimport { x } from '../lib/formato';"
    extracted = [("src/App.jsx", app, "code"), ("src/components/Form.jsx", "export default () => null;", "code"),
                 ("src/lib/api.test.js", test, "code")]
    reasons = _validate(role, extracted, "", {"artifacts": {}, "base_files": {}})
    assert any("src/App.jsx -> ./lib/estados" in r and "src/lib/api.test.js -> ../lib/formato" in r for r in reasons)
    assert not any("components/Form" in r for r in reasons)  # entregado: resuelve

    # lo que ya existe en el producto heredado o en fases previas cuenta como entregado
    extracted += [("src/lib/estados.js", "export const estado = 1;", "code")]
    state = {"artifacts": {}, "base_files": {"src/lib/formato.js": "export const x = 1;"}}
    assert _validate(role, extracted, "", state) == []


def test_reduced_team_gives_developer_and_qa_the_full_requirements(monkeypatch):
    from sdlc_agent.core import graph

    monkeypatch.setenv("CONTEXT_MODE", "graph")  # en `full` no hay resumen que evitar
    state = {"requirement": "x", "constitution": "C", "artifacts": {"REQUIREMENTS.md": REQ + "CA-01.1 detalle completo " * 5}}
    for role_id in ("developer", "qa_security"):
        parts = graph._context_parts(state, role_id, budget=200000)
        req = next(p for p in parts if p["label"] == "REQUIREMENTS.md")
        assert "detalle completo" in req["text"], role_id
        assert any(p["kind"] == "team_note" for p in parts), role_id

    # con el equipo completo cada rol conserva su contexto de siempre: requisitos resumidos, sin nota
    full = {**state, "artifacts": {**state["artifacts"], "ARCHITECTURE.md": "CMP-01", "TASKS.md": "T-01"}}
    parts = graph._context_parts(full, "developer", budget=200000)
    assert not any(p["kind"] == "team_note" for p in parts)
    req = next(p for p in parts if p["label"] == "REQUIREMENTS.md")
    assert "detalle completo" not in req["text"]
