"""Tests unitarios de `context_quality.py`: determinísticos, sin LLM ni red.

Complementa a `evals/test_pipeline_e2e.py::test_context_quality_*`, que
verifica el enganche end-to-end (evento emitido por fase, vía el pipeline
completo); acá se prueba cada sub-métrica de forma aislada con inputs
sintéticos, incluyendo un doc de tamaño realista (no el fixture de juguete
de 1-2 líneas del e2e) para que la compresión del resumen por IDs se note.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.core import context_quality  # noqa: E402


def _long_requirements_doc():
    lines = ["Objetivo del producto: un sistema de ejemplo con varios requisitos.", ""]
    for i in range(1, 9):
        lines += [
            f"RF-{i:02d} — Historia de usuario número {i}",
            (
                f"Como usuario quiero poder hacer la acción {i} para lograr el "
                f"objetivo {i}, con contexto adicional de la historia. "
            )
            * 3,
            f"CA-{i:02d}.1 — Criterio de aceptación detallado para la historia {i}. " * 2,
        ]
    return "\n".join(lines)


def test_budget_score_bounds():
    assert context_quality.budget_score(None, 8000) is None
    assert context_quality.budget_score(0, 8000) == 100.0
    assert context_quality.budget_score(8000, 8000) == 0.0
    assert context_quality.budget_score(16000, 8000) == 0.0  # se clampea, no da negativo
    assert context_quality.budget_score(4000, 8000) == 50.0


def test_redundancy_score_rewards_compressible_context():
    doc = _long_requirements_doc()
    artifacts = {"REQUIREMENTS.md": doc}
    minimal = context_quality.minimal_context_chars("", "", artifacts, keep_full=set())
    assert minimal < len(doc)  # con un doc de tamaño real, el resumen por IDs sí comprime

    full_score = context_quality.redundancy_score(len(doc), minimal)  # como si se mandara completo
    graph_score = context_quality.redundancy_score(minimal, minimal)  # como si ya se mandara resumido
    assert graph_score > full_score
    assert graph_score == 100.0  # ya está en el mínimo posible


def test_redundancy_score_handles_empty_context():
    assert context_quality.redundancy_score(0, 0) == 100.0


def test_convergence_score_none_before_loop():
    assert context_quality.convergence_score(0, 2, None, "algo") is None


def test_convergence_score_penalizes_repeated_feedback():
    feedback = "H-01 — ALTO — Falta validar el input del usuario en el endpoint X"
    fresh = context_quality.convergence_score(1, 2, "otra cosa completamente distinta", feedback)
    repeated = context_quality.convergence_score(1, 2, feedback, feedback)
    assert repeated < fresh


def test_consistency_score_flags_broken_reference_and_gap():
    artifacts = {
        "REQUIREMENTS.md": "RF-01 — Saludar por nombre",
        # no menciona RF-01 (gap de cobertura) y referencia CMP-99, que no está definido en ningún doc
        "TASKS.md": "T-01 — Otra cosa (Cubre: CMP-99)",
    }
    score, issues = context_quality.consistency_score(artifacts)
    assert score < 100
    assert any("CMP-99" in i for i in issues)
    assert any("RF-01" in i for i in issues)


def test_consistency_score_accepts_criterion_group_shorthand():
    # REQUIREMENTS.md define CA-01.1/.2/.3 (con sub-índice); ARCHITECTURE.md
    # cita "CA-01" a secas como shorthand del grupo — no debería marcarse
    # como referencia rota si existe al menos un hijo definido.
    artifacts = {
        "REQUIREMENTS.md": (
            "RF-01 — Cabecera y navegación\n"
            "CA-01.1 — El logo se muestra arriba a la izquierda.\n"
            "CA-01.2 — El menú es accesible por teclado.\n"
        ),
        "ARCHITECTURE.md": "CMP-01 — Header — Cubre: RF-01, CA-01\n",
    }
    score, issues = context_quality.consistency_score(artifacts)
    assert score == 100.0
    assert issues == []


def test_consistency_score_clean_when_covered():
    artifacts = {
        "REQUIREMENTS.md": "RF-01 — Saludar por nombre",
        "TASKS.md": "T-01 — Implementar saludo (Cubre: RF-01)",
    }
    score, issues = context_quality.consistency_score(artifacts)
    assert score == 100.0
    assert issues == []


def test_composite_score_redistributes_missing_weight():
    only_two = context_quality.composite_score(
        {"budget": 100, "redundancy": 100, "convergence": None, "consistency": None}
    )
    assert only_two == 100.0
    mixed = context_quality.composite_score(
        {"budget": 0, "redundancy": 100, "convergence": None, "consistency": None}
    )
    assert 0 < mixed < 100


def test_composite_score_empty_is_none():
    empty = context_quality.composite_score(
        {"budget": None, "redundancy": None, "convergence": None, "consistency": None}
    )
    assert empty is None
