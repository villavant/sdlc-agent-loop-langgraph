"""Ejecución acotada de tests generados por un agente.

Qué SÍ hace: copia los archivos a una carpeta temporal aparte, corre pytest
en un subproceso con timeout, entorno mínimo (sin variables con secretos,
HOME temporal) y límites de CPU y de tamaño de archivo.

Qué NO hace (límite conocido): no aísla la red ni el resto del sistema de
archivos. Para eso hace falta un contenedor; el diseño deja `run_pytest`
como el único punto a reemplazar por una ejecución en Docker.
"""

import os
import shutil
import subprocess
import sys
import tempfile

TIMEOUT_SECONDS = 60
_OUTPUT_LIMIT = 4000


def _limits():  # pragma: no cover - corre en el hijo, tras el fork
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
        resource.setrlimit(resource.RLIMIT_FSIZE, (10 * 1024 * 1024, 10 * 1024 * 1024))
    except (ImportError, ValueError, OSError):
        pass


def _has_tests(files):
    return any(
        os.path.basename(p).startswith("test_") or os.path.basename(p).endswith("_test.py")
        for p in files
        if p.endswith(".py")
    )


def run_pytest(files, timeout=TIMEOUT_SECONDS):
    """`files`: {ruta_relativa: contenido}. Devuelve un dict con `ran`,
    `passed`, `exit_code`, `timed_out` y `output` (truncado)."""
    if not _has_tests(files):
        return {"ran": False, "passed": None, "exit_code": None, "timed_out": False, "output": "sin archivos de test"}
    work = tempfile.mkdtemp(prefix="sdlc-sandbox-")
    try:
        for rel, content in files.items():
            dest = os.path.join(work, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w", encoding="utf-8") as f:
                f.write(content)
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": work,
            "PYTHONPATH": work,
            "PYTHONDONTWRITEBYTECODE": "1",
            "LANG": "C.UTF-8",
        }
        # En Windows, sin SYSTEMROOT no cargan los sockets (asyncio) y pytest ni arranca.
        for key in ("SYSTEMROOT", "SYSTEMDRIVE", "TEMP", "TMP"):
            if os.environ.get(key):
                env[key] = os.environ[key]
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-x", "--tb=short", "-p", "no:cacheprovider"],
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
                preexec_fn=_limits if os.name == "posix" else None,
            )
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or b"")
            out = out.decode("utf-8", "replace") if isinstance(out, bytes) else out
            return {"ran": True, "passed": False, "exit_code": None, "timed_out": True, "output": (out or "")[-_OUTPUT_LIMIT:] + f"\n[timeout de {timeout}s]"}
        output = (proc.stdout + proc.stderr)[-_OUTPUT_LIMIT:]
        # exit 5 = pytest no recolectó ningún test: no es un fallo del código
        return {"ran": proc.returncode != 5, "passed": proc.returncode in (0, 5), "exit_code": proc.returncode, "timed_out": False, "output": output}
    finally:
        shutil.rmtree(work, ignore_errors=True)
