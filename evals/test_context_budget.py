"""Presupuesto de contexto configurable: workspace > ruedita/.env > default
del proveedor, resuelto por rol (cada rol puede tener su propio proveedor)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.core import graph  # noqa: E402
from sdlc_agent.llm import factory as llm  # noqa: E402
from sdlc_agent.config import workspace_config  # noqa: E402


def _no_global(monkeypatch):
    monkeypatch.setenv("INTEGRATION_OVERRIDES", "off")
    monkeypatch.delenv("CONTEXT_TOKEN_BUDGET", raising=False)


def test_default_depends_on_provider(monkeypatch):
    _no_global(monkeypatch)
    assert llm.context_budget("groq") == 8000
    assert llm.context_budget("claude_code") == 200000
    assert llm.context_budget("copilot") == 64000
    assert llm.context_budget("desconocido") == llm.DEFAULT_CONTEXT_BUDGET


def test_global_setting_beats_provider_and_workspace_beats_global(monkeypatch):
    _no_global(monkeypatch)
    monkeypatch.setenv("CONTEXT_TOKEN_BUDGET", "32000")
    assert llm.context_budget("groq") == 32000
    assert llm.context_budget("groq", workspace_budget=16000) == 16000


def test_loop_config_uses_resolved_budget_per_role():
    loop = graph.LoopConfig.from_config({"context_budget": 16000})
    assert loop.context_budget == 16000
    loop = graph.LoopConfig(budgets={"developer": 200000})
    assert loop.budget_for("developer") == 200000
    assert loop.budget_for("architect") == graph.CONTEXT_TOKEN_BUDGET


def test_workspace_validates_budget_range():
    clean, errors = workspace_config.validate({"loop": {"context_budget": 64000}})
    assert not errors and clean["loop"]["context_budget"] == 64000
    _, errors = workspace_config.validate({"loop": {"context_budget": 10}})
    assert errors
