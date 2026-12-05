"""Fuentes de documentos para la ingesta.

Una fuente solo tiene que devolver rutas de archivos locales (md, docx, pdf,
html); de ahí en adelante todo es igual (`ingest.ingest_doc`): conversión sin
LLM, manifest por hash, extracción LLM solo del residuo. Así, conectar Confluence
u otro origen no toca el pipeline, solo agrega una fuente.
"""

import os
from typing import Iterable, Protocol

from sdlc_agent.knowledge import model
from sdlc_agent.knowledge.convert import SUPPORTED


class Source(Protocol):
    def documents(self) -> Iterable[str]:
        """Rutas locales de los documentos a ingestar."""


class LocalDocsSource:
    """Carpeta (o archivo) local con documentos."""

    def __init__(self, path):
        self.path = path

    def documents(self):
        if os.path.isfile(self.path):
            yield self.path
            return
        vault = os.path.realpath(model.VAULT_DIR)
        for root, dirs, files in os.walk(self.path):
            # nunca re-ingestar el propio vault ni carpetas ocultas (.git, .cache…)
            dirs[:] = [d for d in sorted(dirs) if not d.startswith(".") and os.path.realpath(os.path.join(root, d)) != vault]
            for fname in sorted(files):
                if fname.lower().endswith(SUPPORTED):
                    yield os.path.join(root, fname)


class ConfluenceMCPSource:
    """Punto de conexión previsto para Confluence vía MCP (NO implementado).

    Diseño: traer las páginas del espacio con el MCP de Atlassian, guardarlas
    como markdown en `vault/raw/confluence/<pageId>.md` (el `pageId` y la versión
    en el nombre o el frontmatter, para que el manifest por hash detecte cambios)
    y devolver esas rutas. Ver 08-Integracion-Atlassian-sugerida/sugerencia.md.
    """

    def __init__(self, space_key):
        self.space_key = space_key

    def documents(self):
        raise NotImplementedError(
            "La fuente Confluence no está implementada: es un punto de conexión documentado "
            "(08-Integracion-Atlassian-sugerida). Exportá las páginas a markdown/docx y usá LocalDocsSource."
        )
