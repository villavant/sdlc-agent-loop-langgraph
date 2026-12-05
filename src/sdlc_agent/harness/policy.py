"""Permisos: allowlist de herramientas por rol + validación de argumentos.

Lo que no está listado está denegado. El rol especial `harness` es el propio
sistema (persistir artefactos al terminar la corrida); también pasa por la
validación de argumentos, que es la parte que importa: ningún camino escribe
fuera de la carpeta de la corrida.
"""

import os

TOOLS_BY_ROLE = {
    "product_owner": {"query_graph"},
    "architect": {"query_graph"},
    "tech_lead": {"query_graph"},
    "developer": {"query_graph", "write_file", "run_tests"},
    "qa_security": {"query_graph", "run_tests"},   # QA revisa, no reescribe
    "devops": {"query_graph"},
    # publish_repo es solo del sistema: se llama al final, si la corrida no
    # quedó bloqueada — ningún agente publica por su cuenta.
    "harness": {"write_file", "run_tests", "query_graph", "publish_repo"},
}

MAX_FILE_BYTES = 200_000
MAX_FILES = 200


class PolicyError(Exception):
    """La llamada viola la política; el mensaje es el motivo mostrable."""


def check_role(role_id, tool):
    if tool not in TOOLS_BY_ROLE.get(role_id, set()):
        raise PolicyError(f"el rol '{role_id}' no tiene permiso para usar '{tool}'")


def safe_relpath(path):
    """Ruta relativa dentro de la carpeta de destino: sin absolutas, sin `..`,
    sin bytes nulos ni rutas vacías. Devuelve la ruta normalizada."""
    if not isinstance(path, str) or not path.strip() or "\x00" in path:
        raise PolicyError("ruta vacía o inválida")
    norm = os.path.normpath(path.replace("\\", "/"))
    if os.path.isabs(norm) or norm.startswith("..") or f"..{os.sep}" in norm or norm == ".":
        raise PolicyError(f"ruta fuera de la carpeta permitida: {path!r}")
    return norm


def check_args(tool, args):
    if tool == "write_file":
        safe_relpath(args.get("path"))
        content = args.get("content", "")
        if not isinstance(content, str) or len(content.encode("utf-8")) > MAX_FILE_BYTES:
            raise PolicyError(f"contenido demasiado grande (máx. {MAX_FILE_BYTES} bytes)")
    elif tool in ("run_tests", "publish_repo"):
        files = args.get("files") or {}
        if len(files) > MAX_FILES:
            raise PolicyError(f"demasiados archivos ({len(files)} > {MAX_FILES})")
        for path in files:
            safe_relpath(path)
