"""Clasificación de artefactos por tipo (code/test/doc). Un error acá hace
fallar Implement aunque el Developer haya entregado el código completo."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.core.artifact_extract import extract_artifacts, _kind_for  # noqa: E402


@pytest.mark.parametrize(
    "path",
    [
        "calc.py",
        "src/App.jsx",
        "src/pages/LandingPage.jsx",
        "src/main.tsx",
        "src/utils.ts",
        "vite.config.mjs",
        "src/App.vue",
        "src/Card.svelte",
        "index.html",
        "src/index.css",
    ],
)
def test_code_files(path):
    assert _kind_for(path) == "code"


@pytest.mark.parametrize(
    "path",
    [
        "tests/test_calc.py",
        "src/components/__tests__/Header.test.jsx",
        "src/App.spec.tsx",
        "greeter_test.go",
    ],
)
def test_test_files(path):
    assert _kind_for(path) == "test"


@pytest.mark.parametrize("path", ["REQUIREMENTS.md", "README.md", "package.json", "notes.txt"])
def test_doc_files(path):
    assert _kind_for(path) == "doc"


def test_react_only_delivery_counts_as_code():
    """Regresión: la corrida del perfil React que falló 3 veces en Implement."""
    text = (
        "ARCHIVO: src/components/Header.jsx\nexport default function Header() { return null; }\n===FIN ARCHIVO===\n"
        "ARCHIVO: src/components/__tests__/Header.test.jsx\ntest('x', () => {});\n===FIN ARCHIVO===\n"
    )
    kinds = [kind for _, _, kind in extract_artifacts(text)]
    assert kinds == ["code", "test"]


def test_restarted_block_replaces_the_cut_one():
    # Caso real (GRUPO X, 2026-10-15): el modelo cortó un archivo a la mitad y
    # lo volvió a empezar; antes se fusionaban en un .jsx con texto suelto.
    from sdlc_agent.core.artifact_extract import extract_artifacts, unclosed_paths

    text = (
        "ARCHIVO: src/A.jsx\nexport default () => 1;\n===FIN ARCHIVO===\n\n"
        "ARCHIVO: src/B.jsx\nexport default function B({ a, bRetomo desde B.jsx, que quedó cortado.\n\n"
        "ARCHIVO: src/B.jsx\nexport default function B({ a, b }) { return a + b; }\n===FIN ARCHIVO===\n"
    )
    files = {p: c for p, c, _ in extract_artifacts(text)}
    assert files == {"src/A.jsx": "export default () => 1;", "src/B.jsx": "export default function B({ a, b }) { return a + b; }"}
    assert unclosed_paths(text, extract_artifacts(text)) == []


def test_cut_block_never_redelivered_is_reported():
    from sdlc_agent.core.artifact_extract import extract_artifacts, unclosed_paths

    text = "ARCHIVO: src/C.jsx\nexport default function C({ a\n\nARCHIVO: src/D.js\nexport const d = 1;\n===FIN ARCHIVO===\n"
    extracted = extract_artifacts(text)
    assert [p for p, _, _ in extracted] == ["src/D.js"]
    assert unclosed_paths(text, extracted) == ["src/C.jsx"]


def test_empty_files_are_valid_blocks():
    # Caso real (agente LangGraph, 2026-10-16): los __init__.py vacíos se
    # marcaban como "cortados" y la fase fallaba en todos los reintentos.
    from sdlc_agent.core.artifact_extract import extract_artifacts, unclosed_paths

    text = (
        "ARCHIVO: agent/__init__.py\n===FIN ARCHIVO===\n\n"
        "ARCHIVO: api/__init__.py\n===FIN ARCHIVO===\n\n"
        "ARCHIVO: agent/tools.py\nLEVELS = ['p']\n===FIN ARCHIVO===\n"
    )
    extracted = extract_artifacts(text)
    assert {p: c for p, c, _ in extracted} == {"agent/__init__.py": "", "api/__init__.py": "", "agent/tools.py": "LEVELS = ['p']"}
    assert unclosed_paths(text, extracted) == []
