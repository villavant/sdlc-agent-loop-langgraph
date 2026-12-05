"""Loader del .env de la raíz del proyecto (ver `sdlc_agent.paths.ENV_FILE`).

Se importa por su efecto: carga .env en `os.environ` antes de que otros
módulos lean su configuración. Sin dependencias, para poder cargarse primero.
"""

import os


def load_dotenv(path=None):
    """Carga variables desde .env al entorno del proceso, si el archivo existe.

    No reemplaza variables que ya estén exportadas en la shell (mismo criterio
    que python-dotenv por defecto).
    """
    if path is None:
        from sdlc_agent.paths import ENV_FILE as path
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            os.environ.setdefault(key, value)


load_dotenv()
