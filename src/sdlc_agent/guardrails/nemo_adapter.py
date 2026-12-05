"""Adaptador opcional de NVIDIA NeMo Guardrails (`GUARDRAILS_NEMO=1`).

Aporta lo que las reglas de `rails.py` no cubren: control de TEMA definido en
Colang (el requerimiento debe ser de software). Se usa la API de chequeo de
rieles de entrada (`check_async`), que no genera texto ni llama a ningún LLM
principal, así que no suma costo ni latencia de modelo.

Límites, a propósito:
- La regla de tema es una lista de intenciones claramente ajenas al software
  (recetas, clima, horóscopo…) y solo bloquea si NO aparece vocabulario técnico.
  Prefiere dejar pasar un caso dudoso a bloquear un requerimiento legítimo.
- Para una clasificación más fina, NeMo permite reemplazar la acción
  `is_software_topic` por el riel `self check input` (basado en LLM); eso sí
  cuesta tokens y no está activado aquí.
- Si `nemoguardrails` no está instalado, el adaptador se desactiva sin romper
  la corrida.
"""

import asyncio
import re

from sdlc_agent.guardrails.rails import BLOCK, Finding

_COLANG = """
define bot refuse off topic
  "Solo puedo ayudar con requerimientos de software."

define flow check software topic
  $ok = execute is_software_topic(text=$user_message)
  if not $ok
    bot refuse off topic
    stop
"""

_YAML = """
colang_version: "1.0"
rails:
  input:
    flows:
      - check software topic
"""

_OFF_TOPIC = re.compile(
    r"\b(receta|ceviche|clima|pronostico|horoscopo|chiste|poema|cancion|letra de|futbol|partido de|"
    r"recipe|weather|horoscope|joke|poem|lyrics)\b",
    re.IGNORECASE,
)
_SOFTWARE = re.compile(
    r"\b(api|cli|script|funcion|app|aplicacion|servicio|endpoint|csv|web|pagina|landing|base de datos|"
    r"calcul\w*|contador|test\w*|programa|software|sistema|modulo|libreria|bot|reporte|formulario|"
    r"service|function|database|dashboard|parser|validador)\b",
    re.IGNORECASE,
)

_rails = None
_unavailable = False


def _fold(text):
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


async def is_software_topic(text: str = ""):
    folded = _fold(text)
    return not (_OFF_TOPIC.search(folded) and not _SOFTWARE.search(folded))


def _get_rails():
    global _rails, _unavailable
    if _rails is not None or _unavailable:
        return _rails
    try:
        from nemoguardrails import LLMRails, RailsConfig
    except ImportError:
        _unavailable = True
        return None
    _rails = LLMRails(RailsConfig.from_content(colang_content=_COLANG, yaml_content=_YAML))
    _rails.register_action(is_software_topic, "is_software_topic")
    return _rails


def check_input(text):
    """Devuelve una lista de `Finding` (vacía si pasa o si NeMo no está)."""
    rails = _get_rails()
    if rails is None:
        return []
    from nemoguardrails.rails.llm.options import RailStatus, RailType

    result = asyncio.run(rails.check_async([{"role": "user", "content": text}], rail_types=[RailType.INPUT]))
    if result.status == RailStatus.BLOCKED:
        return [
            Finding(
                rail="entrada",
                rule="nemo.topic",
                action=BLOCK,
                detail=f"NeMo Guardrails bloqueó el tema ({getattr(result, 'rail', None) or 'input rail'})",
            )
        ]
    return []
