"""Adaptador de NeMo Guardrails: se salta si `nemoguardrails` no está instalado
(es opcional: `pip install nemoguardrails`)."""

import os
import sys

import pytest

pytest.importorskip("nemoguardrails")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.guardrails import check_input  # noqa: E402


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Un contador de palabras para archivos de texto", "allow"),
        ("Una API que devuelva el clima de una ciudad", "allow"),  # tiene vocabulario técnico
        ("Dame una receta de ceviche", "block"),
    ],
)
def test_topic_rail(monkeypatch, text, expected):
    monkeypatch.setenv("GUARDRAILS_NEMO", "1")
    assert check_input(text).action == expected
