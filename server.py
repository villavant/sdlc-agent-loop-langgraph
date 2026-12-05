"""Punto de entrada: `python server.py`. La app real vive en
`src/sdlc_agent/api/main.py` (FastAPI); este wrapper solo agrega `src/` al path
(para no exigir `pip install -e .`) y arranca uvicorn.

Este wrapper (y `api/main.py`/`api/routers/legacy.py`) no importan
LangChain/LangGraph directamente — solo `core/orchestrator.py`,
`llm/factory.py` y `core/graph.py` lo hacen, importados de forma diferida dentro de los threads que arrancan
una corrida — así el modo replay sigue funcionando sin esos paquetes
instalados ni red, como red de seguridad para el taller.
"""

import argparse
import os
import sys

import uvicorn

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from sdlc_agent.api.state import DEFAULTS  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="Dashboard SDD + Agent Loop (FastAPI)")
    parser.add_argument("--port", type=int, default=8200)
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="0.0.0.0 para que otros equipos de la red (o un túnel) lleguen al dashboard; usar con SHARED_MODE=1",
    )
    parser.add_argument(
        "--mode",
        choices=["live", "replay"],
        default=None,
        help="Preselecciona el modo en el dashboard legacy (no lo fuerza)",
    )
    parser.add_argument("--file", default=None, help="Archivo de grabacion para --mode replay (dashboard legacy)")
    parser.add_argument("--speed", type=float, default=1.0)
    args = parser.parse_args()

    DEFAULTS["mode"] = args.mode
    DEFAULTS["file"] = args.file
    DEFAULTS["speed"] = args.speed

    from sdlc_agent.config import env  # noqa: F401 - carga .env antes de leer SHARED_MODE
    from sdlc_agent.config import shared_mode

    error = shared_mode.startup_error()
    if error:
        raise SystemExit(f"[sdlc-agent-loop] {error}")
    if args.host != "127.0.0.1" and not shared_mode.enabled():
        print(
            "[sdlc-agent-loop] AVISO: --host abre el dashboard a la red SIN código de acceso y con el "
            "sandbox de tests activo. Para un taller en grupo, poné SHARED_MODE=1 y ACCESS_CODE en .env."
        )
    if shared_mode.enabled():
        print("[sdlc-agent-loop] modo compartido: pide código de acceso; sandbox de tests "
              + ("activo" if shared_mode.sandbox_allowed() else "apagado"))

    print(f"[sdlc-agent-loop] dashboard en http://{args.host}:{args.port}  (backup clasico en /legacy)")
    if args.mode:
        print(f"[sdlc-agent-loop] modo preseleccionado: {args.mode}" + (f" ({args.file})" if args.file else ""))

    uvicorn.run("sdlc_agent.api.main:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
