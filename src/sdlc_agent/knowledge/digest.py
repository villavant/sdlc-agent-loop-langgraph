"""Resumen por IDs de un documento SDD: lo que reemplaza al documento completo
en el contexto de una fase que solo necesita saber QUÉ existe, no cada detalle.

Determinístico y sin LLM. Devuelve `None` si el documento no tiene IDs
(corridas legado): en ese caso el llamador cae al documento completo, así el
modo grafo nunca pierde información silenciosamente.
"""

from sdlc_agent.knowledge.model import HOME_DOC
from sdlc_agent.knowledge.parse import ID_RE, _blocks, _norm, _prefix, _trim


def digest_doc(name, text):
    prefixes = {p for p, home in HOME_DOC.items() if home == name}
    if not prefixes:
        return None
    defs, _ = _blocks(text, prefixes, name)
    if not defs:
        return None
    lines = [f"[Resumen por IDs de {name}: el documento completo no se incluye para ahorrar contexto]"]
    for code, d in defs.items():
        refs = sorted({_norm(m) for m in ID_RE.finditer("\n".join(d["lines"][1:]))} - {code})
        suffix = f" [→ {', '.join(refs)}]" if refs else ""
        lines.append(f"{code} — {_trim(d['title'], 160)}{suffix}")
    return "\n".join(lines)
