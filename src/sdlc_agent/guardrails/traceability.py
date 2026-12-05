"""Riel de trazabilidad: consistencia de IDs entre fases.

A diferencia de los rieles de `rails.py`, este no mira un texto aislado sino
la relación entre artefactos (todo RF de REQUIREMENTS.md aparece en alguna
tarea de TASKS.md). Es lo que hace que el grafo de conocimiento tenga
aristas confiables sin necesitar un LLM para inferirlas.
"""

import re

RF_RE = re.compile(r"\bRF-\d+\b")


def ids(pattern, text):
    return sorted(set(pattern.findall(text or "")))


def rf_not_covered_by_tasks(requirements_md, tasks_md):
    """RFs definidos en REQUIREMENTS.md que ninguna tarea menciona."""
    defined = set(RF_RE.findall(requirements_md or ""))
    covered = set(RF_RE.findall(tasks_md or ""))
    return sorted(defined - covered)
