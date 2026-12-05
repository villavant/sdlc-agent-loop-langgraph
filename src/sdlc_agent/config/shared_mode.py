"""Modo compartido: una sola instancia a la que varios grupos entran por URL
(`SHARED_MODE=1`, ver README > "Taller en grupo").

Con el modo prendido:
- todo `/api/*` (y las rutas legacy) piden un código de acceso (`ACCESS_CODE`),
  que se canjea por una cookie en `POST /api/login`;
- el sandbox de tests queda apagado salvo `SHARED_ALLOW_SANDBOX=1`: ejecuta en
  este equipo código generado por un LLM a pedido de cualquiera con la URL, y
  no aísla red ni sistema de archivos (`harness/sandbox.py`);
- la configuración global (integraciones y LLM por rol) no se puede cambiar
  desde el dashboard: la deja lista quien levanta el servidor. Cada grupo
  configura lo suyo en su workspace.

Sin `SHARED_MODE`, nada de esto aplica y la demo se comporta como siempre.
"""

import hashlib
import hmac
import os

_ON = ("1", "true", "on", "yes")
COOKIE = "sdlc_access"

# Rutas que no piden cookie: saber si hay que loguearse, y loguearse.
OPEN_PATHS = {"/api/access", "/api/login", "/api/health", "/health"}
# Rutas legacy (sin prefijo /api) que también exponen o arrancan corridas.
LEGACY_PATHS = {"/legacy", "/config", "/constitution", "/constitutions", "/graph", "/recordings", "/start", "/events"}
# Config global: solo lectura en modo compartido.
READONLY_PREFIXES = ("/api/integrations", "/api/llm-config")


def enabled():
    return os.environ.get("SHARED_MODE", "").strip().lower() in _ON


def access_code():
    return os.environ.get("ACCESS_CODE", "").strip()


def _multiuser():
    """Instancia a la que entra más de una persona: modo compartido o Easy Auth (Azure)."""
    return enabled() or os.environ.get("SDLC_AUTH_MODE", "").strip().lower() == "easyauth"


def sandbox_allowed():
    """En local, siempre; en una instancia multiusuario, solo con opt-in explícito."""
    return not _multiuser() or os.environ.get("SHARED_ALLOW_SANDBOX", "").strip().lower() in _ON


def token():
    """Valor de la cookie: un hash del código, para no guardar el código tal cual."""
    return hashlib.sha256(("sdlc-access:" + access_code()).encode("utf-8")).hexdigest()


def code_ok(code):
    expected = access_code()
    return bool(expected) and hmac.compare_digest(str(code or "").strip(), expected)


def cookie_ok(value):
    return bool(access_code()) and hmac.compare_digest(str(value or ""), token())


def needs_auth(path):
    if path in OPEN_PATHS:
        return False
    return path.startswith("/api/") or path in LEGACY_PATHS


def is_readonly(method, path):
    return method in ("PUT", "POST", "DELETE", "PATCH") and path.startswith(READONLY_PREFIXES)


def startup_error():
    """Motivo por el que no se puede levantar en modo compartido, o `None`."""
    if enabled() and os.environ.get("SDLC_AUTH_MODE", "").strip().lower() == "easyauth":
        return "SHARED_MODE y SDLC_AUTH_MODE=easyauth son alternativas: con Entra ID no hace falta código de acceso (sacá SHARED_MODE)."
    if enabled() and len(access_code()) < 6:
        return "SHARED_MODE=1 necesita ACCESS_CODE (6 caracteres o más) en .env: sin código, cualquiera con la URL entra."
    return None
