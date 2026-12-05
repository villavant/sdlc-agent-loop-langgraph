"""Lectura y escritura de páginas del vault (markdown + frontmatter plano).

El vault es la fuente de verdad: el grafo (`graph_store.py`) y el diccionario
del dashboard se derivan de leer estas páginas, no de una base aparte.
"""

import os
import re

from sdlc_agent.knowledge.model import DIR_BY_TYPE, VAULT_DIR

_WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:\|([^\]]*))?\]\]")
_REL_LINE_RE = re.compile(r"^-\s+\*\*(?P<rel>[\w_]+)\*\*:\s*(?P<links>.*)$")

REL_LABEL = {
    "criterio_de": "criterio de",
    "cubre": "cubre",
    "implementa": "implementa",
    "decide_sobre": "decide sobre",
    "afecta": "afecta",
    "verifica": "verifica",
    "requiere": "requiere",
    "relacionado": "relacionado con",
    "implementado_en": "implementado en",
    "define": "define",
    "itera_sobre": "itera sobre",
    "evoluciona_de": "evoluciona de",
}


def wiki_dir(vault=None):
    return os.path.join(vault or VAULT_DIR, "wiki")


def page_path(entity, vault=None):
    return os.path.join(wiki_dir(vault), DIR_BY_TYPE[entity.type], f"{entity.uid}.md")


def _fm(entity):
    fields = [
        ("id", entity.uid),
        ("codigo", entity.code),
        ("tipo", entity.type),
        ("titulo", entity.title.replace("\n", " ")),
        ("run", entity.run),
        ("estado", entity.estado),
        ("fuente", entity.source),
    ]
    return "---\n" + "\n".join(f"{k}: {v}" for k, v in fields) + "\n---\n"


def render(entity, labels):
    """`labels`: uid -> código corto, para el alias de cada wikilink."""
    lines = [_fm(entity), f"# {entity.code} — {entity.title}", "", entity.definition, ""]
    by_rel = {}
    for rel, dst in entity.edges:
        by_rel.setdefault(rel, []).append(dst)
    if by_rel:
        lines.append("## Relaciones")
        for rel, dsts in by_rel.items():
            links = ", ".join(f"[[{d}|{labels.get(d, d)}]]" for d in dsts)
            lines.append(f"- **{rel}**: {links}")
        lines.append("")
    return "\n".join(lines)


def write_entities(entities, vault=None):
    """Escribe/pisa las páginas de `entities` (dict uid -> Entity). Devuelve
    la lista de rutas escritas."""
    labels = {uid: e.code for uid, e in entities.items()}
    written = []
    for e in entities.values():
        path = page_path(e, vault)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(render(e, labels))
        written.append(path)
    return written


def parse_frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.DOTALL)
    if not m:
        return {}, text
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm, m.group(2)


def read_page(path):
    """Devuelve un dict con id, codigo, tipo, titulo, definicion, relaciones
    ([(rel, uid)]) y el cuerpo, o None si la página no tiene frontmatter."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    fm, body = parse_frontmatter(text)
    if not fm.get("id"):
        return None
    definition = ""
    relations = []
    in_rel = False
    for line in body.splitlines():
        if line.startswith("# "):
            continue
        if line.startswith("## "):
            in_rel = line.strip().lower() in ("## relaciones",)
            continue
        if in_rel:
            m = _REL_LINE_RE.match(line.strip())
            if m:
                for lm in _WIKILINK_RE.finditer(m.group("links")):
                    relations.append((m.group("rel"), lm.group(1).strip()))
            continue
        if not definition and line.strip() and not line.startswith(("- ", "> ")):
            definition = line.strip()
    return {
        "id": fm["id"],
        "codigo": fm.get("codigo", fm["id"]),
        "tipo": fm.get("tipo", "concepto"),
        "titulo": fm.get("titulo", fm.get("codigo", fm["id"])),
        "run": fm.get("run", ""),
        "estado": fm.get("estado", ""),
        "fuente": fm.get("fuente", ""),
        "definicion": definition,
        "relaciones": relations,
        "cuerpo": body,
        "path": path,
    }


def iter_pages(vault=None):
    root = wiki_dir(vault)
    for dirpath, _, files in os.walk(root):
        for fname in sorted(files):
            if fname.endswith(".md"):
                page = read_page(os.path.join(dirpath, fname))
                if page:
                    yield page
