"""Extracción de artefactos desde el texto completo de la respuesta de un rol.

Se hace en una sola pasada de regex sobre el texto acumulado, no de forma
incremental durante el streaming: el streaming ya provee el efecto "en vivo"
en el chat, y esto evita escribir un parser de estado a través de chunks
parciales para un beneficio que la demo no necesita.
"""

import re

# Encabezado de un bloque al principio de una línea. El contenido de un
# bloque no puede contener otro encabezado: si el modelo corta un archivo a
# la mitad y lo vuelve a empezar ("Retomo desde X, que quedó cortado...
# ARCHIVO: X"), el bloque cortado se descarta y vale el nuevo, en vez de
# fusionar los dos en un archivo con texto suelto adentro.
_HEADER = r"\nARCHIVO:[ \t]*\S+[ \t]*\r?\n"
# El contenido es opcional: un archivo vacío (`__init__.py`) llega como
# encabezado seguido directo del cierre.
_ARTIFACT_RE = re.compile(
    r"ARCHIVO:\s*(?P<path>\S+)\r?\n(?:(?P<content>(?:(?!" + _HEADER + r").)*?)\r?\n)?===FIN ARCHIVO===",
    re.DOTALL,
)
_OPENED_RE = re.compile(r"(?:^|\n)ARCHIVO:[ \t]*(?P<path>\S+)[ \t]*\r?\n")

# Incluye las extensiones de frontend (.jsx/.tsx/.vue/...): sin ellas, el
# perfil "Frontend en React" entregaba solo .jsx, todo se clasificaba como
# "doc" y Implement fallaba la validación ("faltó un archivo de tipo code")
# aunque el código estuviera completo.
_CODE_EXTENSIONS = (
    ".py", ".go", ".java", ".rb", ".sh",
    ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts",
    ".vue", ".svelte", ".html", ".css",
)
_TEST_MARKERS = ("test_", "_test", "spec")


def _kind_for(path):
    lower = path.lower()
    if any(marker in lower for marker in _TEST_MARKERS):
        return "test"
    if lower.endswith(_CODE_EXTENSIONS):
        return "code"
    return "doc"


def unclosed_paths(full_text, extracted):
    """Archivos que se abrieron con ARCHIVO: pero nunca llegaron completos
    (ningún bloque de ese nombre cerró con ===FIN ARCHIVO===)."""
    delivered = {path for path, _, _ in extracted}
    opened = [m.group("path").strip() for m in _OPENED_RE.finditer(full_text)]
    return [p for p in dict.fromkeys(opened) if p not in delivered]


def extract_artifacts(full_text):
    """Devuelve una lista de (path, content, kind) por cada bloque ARCHIVO."""
    artifacts = []
    for match in _ARTIFACT_RE.finditer(full_text):
        path = match.group("path").strip()
        content = match.group("content") or ""
        artifacts.append((path, content, _kind_for(path)))
    return artifacts
