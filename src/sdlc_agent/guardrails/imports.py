"""Verificación determinística de imports locales: un import relativo que apunta
a un archivo que nadie entregó rompe la app entera, y hasta ahora solo lo
descubría QA (gastando un ciclo de Review). Solo JS/TS: las rutas relativas
de Python dependen del paquete y no se resuelven bien sin ejecutarlo.
"""

import posixpath
import re

_SCRIPT_EXTS = (".js", ".jsx", ".ts", ".tsx", ".mjs")
_RESOLVE_EXTS = ("", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".json", ".css")
# Recursos binarios: no los entrega el LLM, no se pueden comprobar.
_ASSET_EXTS = (".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".woff", ".woff2", ".ttf", ".mp4")
_IMPORT_RE = re.compile(
    r"""\bfrom\s*['"](\.[^'"]*)['"]"""
    r"""|\bimport\s*['"](\.[^'"]*)['"]"""
    r"""|\b(?:import|require)\(\s*['"](\.[^'"]*)['"]\s*\)"""
)


def _exists(path, known):
    for ext in _RESOLVE_EXTS:
        if path + ext in known:
            return True
    return any(path + "/index" + ext in known for ext in _RESOLVE_EXTS[1:])


def unresolved_local_imports(files, known):
    """`files`: `{ruta: contenido}` a revisar. `known`: todas las rutas que
    existen (lo entregado ahora, lo de fases previas y el producto heredado).
    Devuelve `["ruta -> ./import", ...]` sin duplicados."""
    out = []
    for path, content in files.items():
        if not path.endswith(_SCRIPT_EXTS) or "node_modules/" in path:
            continue
        for m in _IMPORT_RE.finditer(content):
            spec = next(g for g in m.groups() if g is not None)
            if spec.endswith(_ASSET_EXTS):
                continue
            target = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
            if not _exists(target, known):
                entry = f"{path} -> {spec}"
                if entry not in out:
                    out.append(entry)
    return out
