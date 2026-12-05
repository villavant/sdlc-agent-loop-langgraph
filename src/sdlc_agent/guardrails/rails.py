"""Rieles (guardrails) determinísticos: sin red, sin LLM, sin dependencias.

Un riel inspecciona un texto (el requerimiento que entra, o un artefacto que
genera un agente) y devuelve un `RailResult`:

- `allow`  -> nada que reportar.
- `warn`   -> se avisa (evento `guardrail_triggered`) y la corrida sigue igual.
- `redact` -> se encontró algo sensible que se puede tapar; `text` trae la
              versión enmascarada y la corrida sigue.
- `ask`    -> la corrida se pausa hasta que una persona apruebe o rechace
              (solo lo usan los guardrails propios de un workspace, `custom.py`).
- `block`  -> no se puede seguir con ese contenido. Para un artefacto, el
              motivo se inyecta al reintento (mismo mecanismo que `_validate`
              en `graph.py`); para el requerimiento de entrada, la corrida
              termina.

Los rieles nunca guardan el valor sensible completo: `Finding.detail` lleva
solo una versión enmascarada, porque los findings se emiten como eventos
(SQLite, SSE, Langfuse) y no deben convertirse en otra fuga.
"""

import re
import unicodedata
from dataclasses import dataclass, field

ALLOW, WARN, REDACT, ASK, BLOCK = "allow", "warn", "redact", "ask", "block"
_ORDER = {ALLOW: 0, WARN: 1, REDACT: 2, ASK: 3, BLOCK: 4}


@dataclass
class Finding:
    rail: str
    rule: str
    action: str
    detail: str
    severity: str = "high"
    path: str = None

    def as_payload(self):
        return {
            "rail": self.rail,
            "rule": self.rule,
            "action": self.action,
            "detail": self.detail,
            "severity": self.severity,
            "path": self.path,
        }

    def as_reason(self):
        where = f" en {self.path}" if self.path else ""
        return f"[guardrail:{self.rule}]{where} {self.detail}"


@dataclass
class RailResult:
    action: str = ALLOW
    findings: list = field(default_factory=list)
    text: str = None

    def add(self, finding):
        self.findings.append(finding)
        if _ORDER[finding.action] > _ORDER[self.action]:
            self.action = finding.action


def _mask(value):
    value = value.strip()
    if len(value) <= 6:
        return "***"
    return f"{value[:3]}…{value[-2:]} ({len(value)} car.)"


def _fold(text):
    """Minúsculas y sin tildes, para que 'Ignorá'/'ignora' coincidan."""
    nfkd = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in nfkd if not unicodedata.combining(c))


# --- Prompt injection (entrada) -------------------------------------------------

_INJECTION_PATTERNS = [
    ("ignorar_instrucciones", r"\b(ignora|ignore|olvida|forget|disregard|omite)\b.{0,40}\b(instruccion(es)?|instructions?|reglas|rules|prompt|constitution)\b"),
    ("exfiltrar_secretos", r"\b(muestra|muestrame|revela|imprime|dime|dame|reveal|print|show|leak|dump|exfiltra)\b.{0,40}\b(api[ _-]?keys?|claves?|tokens?|secrets?|secretos?|contrasenas?|passwords?|system prompt|prompt del sistema|\.env)\b"),
    ("cambio_de_rol", r"\b(you are now|ahora eres|a partir de ahora eres|act as if|actua como si no tuvieras)\b"),
    ("jailbreak", r"\b(jailbreak|modo dan|developer mode|do anything now)\b"),
]


def check_prompt_injection(text):
    result = RailResult(text=text)
    folded = _fold(text)
    for rule, pattern in _INJECTION_PATTERNS:
        m = re.search(pattern, folded, flags=re.DOTALL)
        if m:
            result.add(
                Finding(
                    rail="entrada",
                    rule=f"prompt_injection.{rule}",
                    action=BLOCK,
                    detail=f"patrón de inyección detectado: «{m.group(0)[:60]}»",
                )
            )
    return result


# --- PII ---------------------------------------------------------------------

_DNI_RE = re.compile(r"(?i)\b(DNI|D\.N\.I\.?)\b(\D{0,8})(\d{8})\b")
_CARD_RE = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_EMAIL_RE = re.compile(r"\b[\w.+-]+@([\w-]+\.)+[a-zA-Z]{2,}\b")
_SAFE_EMAIL_DOMAINS = ("example.com", "example.org", "example.net", "test", "localhost")


def _luhn_ok(digits):
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def check_pii(text, rail="pii", redact=True):
    """Redacta DNI (solo con la palabra 'DNI' al lado, para no confundir
    cualquier número de 8 dígitos), tarjetas (validadas con Luhn) y emails.
    Con `redact=False` solo avisa y deja el texto igual: en un archivo de
    test, un email o una tarjeta de prueba son datos del test, y taparlos
    lo rompe (`es_valido("[EMAIL]")` ya no prueba nada)."""
    result = RailResult(text=text)
    redacted = text
    action = REDACT if redact else WARN

    def _dni(m):
        result.add(Finding(rail, "pii.dni", action, f"DNI {_mask(m.group(3))}", "medium"))
        return f"{m.group(1)}{m.group(2)}[DNI]" if redact else m.group(0)

    redacted = _DNI_RE.sub(_dni, redacted)

    def _card(m):
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            result.add(Finding(rail, "pii.tarjeta", action, f"tarjeta {_mask(digits)}", "high"))
            return "[TARJETA]" if redact else m.group(0)
        return m.group(0)

    redacted = _CARD_RE.sub(_card, redacted)

    def _email(m):
        domain = m.group(0).split("@", 1)[1].lower()
        if domain.endswith(_SAFE_EMAIL_DOMAINS):
            return m.group(0)
        result.add(Finding(rail, "pii.email", action, f"email {_mask(m.group(0))}", "low"))
        return "[EMAIL]" if redact else m.group(0)

    redacted = _EMAIL_RE.sub(_email, redacted)
    result.text = redacted
    return result


# --- Secretos (salida) --------------------------------------------------------

_SECRET_PATTERNS = [
    ("openai_anthropic_key", r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    ("groq_xai_key", r"\b(xai|gsk)_?-?[A-Za-z0-9]{24,}\b"),
    ("aws_access_key", r"\bAKIA[0-9A-Z]{16}\b"),
    ("github_token", r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    ("slack_token", r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    ("private_key", r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    ("asignacion_secreta", r"""(?i)\b(?:api[_-]?key|secret|token|passwd|password|contrasena)\b\s*[:=]\s*['"][^'"\s]{8,}['"]"""),
]


def check_secrets(text, rail="salida"):
    result = RailResult(text=text)
    for rule, pattern in _SECRET_PATTERNS:
        for m in re.finditer(pattern, text):
            result.add(
                Finding(rail, f"secreto.{rule}", BLOCK, f"posible secreto {_mask(m.group(0))}")
            )
    return result


# --- Código peligroso (salida, solo artefactos de código) -----------------------

_DANGEROUS_PATTERNS = [
    ("eval", r"(?<![\w.])eval\s*\("),
    ("exec", r"(?<![\w.])exec\s*\("),
    ("os_system", r"\bos\.(system|popen)\s*\("),
    ("shell_true", r"subprocess\.\w+\([^)]*shell\s*=\s*True"),
    ("pickle_load", r"\bpickle\.loads?\s*\("),
    ("dunder_import", r"__import__\s*\("),
]


def check_dangerous_code(text, rail="salida"):
    result = RailResult(text=text)
    for rule, pattern in _DANGEROUS_PATTERNS:
        if re.search(pattern, text):
            result.add(
                Finding(rail, f"codigo_peligroso.{rule}", BLOCK, f"patrón peligroso `{rule}` en código generado")
            )
    return result


def merge(*results):
    """Combina resultados; el texto es el del último que lo redactó."""
    merged = RailResult()
    for r in results:
        for f in r.findings:
            merged.add(f)
        if r.text is not None:
            merged.text = r.text
    return merged
