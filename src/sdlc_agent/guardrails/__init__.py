"""Punto de entrada de los guardrails: `check_input` para el requerimiento
que entra y `check_artifacts` para lo que generan los agentes.

Los rieles determinísticos (`rails.py`) siempre corren. Un adaptador opcional
(`nemo_adapter.py`, NeMo Guardrails) suma control de tema y se activa con
`GUARDRAILS_NEMO=1` — si no está instalado, se ignora sin romper la corrida.

`GUARDRAILS=off` apaga todo (útil para mostrar en la demo qué pasa sin ellos).

`rules` son los guardrails propios del workspace (`custom.py`): se evalúan
sobre el texto original, antes de la redacción de PII, para que una regla
del equipo (por ejemplo, una regex de número de tarjeta) vea lo que llegó.
"""

import os

from sdlc_agent.guardrails import custom, rails
from sdlc_agent.guardrails.rails import ALLOW, ASK, BLOCK, REDACT, WARN, Finding, RailResult  # noqa: F401

_CODE_KINDS = ("code", "test")


def enabled():
    return os.environ.get("GUARDRAILS", "on").strip().lower() not in ("off", "0", "false", "no")


def check_input(requirement, rules=None):
    """Devuelve un `RailResult`; `.text` es el requerimiento ya redactado."""
    if not enabled():
        return RailResult(text=requirement)
    result = RailResult(text=requirement)
    for f in rails.check_prompt_injection(requirement).findings:
        result.add(f)
    for f in custom.check_custom(requirement, rules, "entrada").findings:
        result.add(f)
    pii = rails.check_pii(requirement, rail="entrada")
    for f in pii.findings:
        result.add(f)
    result.text = pii.text

    if os.environ.get("GUARDRAILS_NEMO", "").strip() in ("1", "true", "on"):
        from sdlc_agent.guardrails import nemo_adapter

        for f in nemo_adapter.check_input(result.text):
            result.add(f)
    return result


def check_artifacts(extracted, rules=None):
    """`extracted` = lista de (path, content, kind). Devuelve
    `(extracted_redactado, findings)`; los findings con `action == "block"`
    son los que deben forzar un reintento del rol, y los `"ask"` los que
    piden una aprobación humana antes de seguir."""
    if not enabled():
        return extracted, []
    out, findings = [], []
    for path, content, kind in extracted:
        own = custom.check_custom(content, rules, "salida")
        # en los tests el PII son datos de prueba: se avisa, no se tapa
        pii = rails.check_pii(content, rail="salida", redact=kind != "test")
        content = pii.text
        checks = [own, pii, rails.check_secrets(content)]
        if kind in _CODE_KINDS:
            checks.append(rails.check_dangerous_code(content))
        for r in checks:
            for f in r.findings:
                f.path = path
                findings.append(f)
        out.append((path, content, kind))
    return out, findings
