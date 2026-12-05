"""Guardrails propios de un workspace: reglas declarativas con la forma

    SI <patrón> aparece en la <entrada|salida> ENTONCES <bloquea|avisa|pide aprobación>

que el equipo define desde el dashboard (pestaña Workspace) y se guardan en
la config del workspace. Se suman a los rieles predefinidos de `rails.py`,
no los reemplazan.

- `entrada`: se evalúa sobre el requerimiento, antes de tocar el LLM.
- `salida`:  se evalúa sobre cada artefacto que genera un agente.
- `tipo`:    `regex` (expresión regular, sin distinguir mayúsculas) o
             `palabras` (lista separada por comas; sin tildes ni mayúsculas).

Igual que los rieles predefinidos, el `detail` del finding lleva el texto
que coincidió enmascarado, nunca completo.
"""

import re

from sdlc_agent.guardrails.rails import ASK, BLOCK, WARN, Finding, RailResult, _fold, _mask

ETAPAS = ("entrada", "salida")
TIPOS = ("regex", "palabras")
ACCIONES = {"bloquea": BLOCK, "avisa": WARN, "pide_aprobacion": ASK}

MAX_RULES = 10
MAX_PATTERN_CHARS = 200
MAX_NAME_CHARS = 60
# Tope del texto que se evalúa por regla: una regex de un usuario contra un
# artefacto enorme es el caso que puede colgar una corrida.
MAX_SCAN_CHARS = 50_000


def _compile(rule):
    if rule["tipo"] == "palabras":
        words = [_fold(w.strip()) for w in rule["patron"].split(",") if w.strip()]
        if not words:
            raise ValueError("lista de palabras vacía")
        return re.compile(r"(?<!\w)(" + "|".join(re.escape(w) for w in words) + r")(?!\w)")
    return re.compile(rule["patron"], re.IGNORECASE)


def validate_rules(rules):
    """Devuelve `(reglas_limpias, errores)`. Con errores, la lista limpia no se usa."""
    if rules is None:
        return [], []
    if not isinstance(rules, list):
        return [], ["'guardrails' debe ser una lista de reglas"]
    if len(rules) > MAX_RULES:
        return [], [f"máximo {MAX_RULES} guardrails por workspace"]
    clean, errors = [], []
    for i, raw in enumerate(rules, 1):
        if not isinstance(raw, dict):
            errors.append(f"regla {i}: formato inválido")
            continue
        rule = {
            "nombre": str(raw.get("nombre") or "").strip()[:MAX_NAME_CHARS] or f"regla-{i}",
            "etapa": str(raw.get("etapa") or "").strip().lower(),
            "tipo": str(raw.get("tipo") or "regex").strip().lower(),
            "patron": str(raw.get("patron") or "").strip(),
            "accion": str(raw.get("accion") or "").strip().lower(),
        }
        label = f"regla {i} ({rule['nombre']})"
        if rule["etapa"] not in ETAPAS:
            errors.append(f"{label}: etapa debe ser 'entrada' o 'salida'")
        if rule["tipo"] not in TIPOS:
            errors.append(f"{label}: tipo debe ser 'regex' o 'palabras'")
        if rule["accion"] not in ACCIONES:
            errors.append(f"{label}: acción debe ser 'bloquea', 'avisa' o 'pide_aprobacion'")
        if not rule["patron"]:
            errors.append(f"{label}: falta el patrón")
        elif len(rule["patron"]) > MAX_PATTERN_CHARS:
            errors.append(f"{label}: el patrón supera {MAX_PATTERN_CHARS} caracteres")
        elif rule["tipo"] in TIPOS:
            try:
                _compile(rule)
            except (re.error, ValueError) as exc:
                errors.append(f"{label}: patrón inválido ({exc})")
        clean.append(rule)
    return clean, errors


def check_custom(text, rules, etapa, path=None):
    """Evalúa las reglas de `etapa` sobre `text`. Una regla mal formada se
    ignora (ya se validó al guardarla): nunca rompe una corrida."""
    result = RailResult(text=text)
    if not rules or not text:
        return result
    scan = text[:MAX_SCAN_CHARS]
    folded = None
    for rule in rules:
        if rule.get("etapa") != etapa or rule.get("accion") not in ACCIONES:
            continue
        try:
            pattern = _compile(rule)
        except (re.error, ValueError, KeyError):
            continue
        if rule["tipo"] == "palabras":
            folded = _fold(scan) if folded is None else folded
            m = pattern.search(folded)
        else:
            m = pattern.search(scan)
        if m:
            result.add(
                Finding(
                    rail=etapa,
                    rule=f"custom.{rule['nombre']}",
                    action=ACCIONES[rule["accion"]],
                    detail=f"guardrail del workspace «{rule['nombre']}»: coincidió {_mask(m.group(0))}",
                    severity="high" if rule["accion"] == "bloquea" else "medium",
                    path=path,
                )
            )
    return result
