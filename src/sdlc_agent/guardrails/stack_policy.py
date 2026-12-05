"""Riel de stack: evita que Plan elija un framework que la Constitution
activa no permite, salvo que el propio requerimiento lo haya pedido
explícitamente (la excusa que cada perfil ya se reserva por escrito).

Determinístico, sin LLM: un mapa fijo por perfil de `constitutions/<id>.md`
más un match de palabras contra ARCHITECTURE.md y el requerimiento original.
No intenta parsear la Constitution en sí — sería frágil contra markdown
libre — así que si se agrega un perfil nuevo con sus propias restricciones,
hay que sumarlo acá a mano.
"""

import re

# Por perfil: keywords que esa Constitution prohíbe salvo pedido explícito.
# `default` y `api-python` dicen "vanilla"/"nada de frameworks adicionales
# salvo que se pida"; `frontend-react` ya elige React+Tailwind+Radix como
# stack propio, así que no restringe nada.
FORBIDDEN_BY_CONSTITUTION = {
    "default": ["react", "vue", "angular", "svelte", "next.js"],
    "api-python": ["flask", "django"],
    "frontend-react": [],
    # Los perfiles de agente fijan su framework; el otro no entra salvo pedido.
    "agente-langgraph": ["flask", "django", "crewai", "autogen"],
    "agente-maf": ["flask", "django", "crewai", "langgraph"],
}

_WORD_RE_CACHE = {}


def _word_re(keyword):
    if keyword not in _WORD_RE_CACHE:
        pattern = re.escape(keyword).replace(r"\.", r"\.?")
        _WORD_RE_CACHE[keyword] = re.compile(r"\b" + pattern + r"\b", re.IGNORECASE)
    return _WORD_RE_CACHE[keyword]


def forbidden_frameworks_used(constitution_id, architecture_md, requirement):
    """Keywords prohibidas por `constitution_id` que aparecen en
    `architecture_md` pero que `requirement` no pidió explícitamente (en
    cuyo caso están permitidas — la Constitution dice "salvo que se indique
    lo contrario explícitamente")."""
    forbidden = FORBIDDEN_BY_CONSTITUTION.get(constitution_id, [])
    return [
        kw
        for kw in forbidden
        if _word_re(kw).search(architecture_md or "") and not _word_re(kw).search(requirement or "")
    ]
