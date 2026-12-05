"""Identidad del usuario detrás de Easy Auth de App Service (Entra ID).

Con `SDLC_AUTH_MODE=easyauth`, App Service autentica a cada usuario con
Microsoft Entra ID antes de que el request llegue a la app, y le agrega las
cabeceras `X-MS-CLIENT-PRINCIPAL-ID`, `X-MS-CLIENT-PRINCIPAL-NAME` y
`X-MS-CLIENT-PRINCIPAL` (JSON en base64 con los claims). App Service descarta
esas cabeceras si vienen del cliente, así que solo se confía en ellas en este
modo y solo si la Web App no es accesible por otra ruta.

Qué hace la app en este modo (etapa 1 del plan):
- toda ruta de datos exige la identidad (defensa en profundidad si Easy Auth
  quedara mal configurado);
- la configuración global (integraciones y LLM por rol) solo la cambia quien
  tiene el rol de admin (`SDLC_ADMIN_ROLE`, default `SDLC.Admin`);
- el sandbox de tests queda apagado salvo `SHARED_ALLOW_SANDBOX=1`.

Qué datos ve y cambia cada usuario (sus workspaces y corridas; el admin, todo
en solo lectura) lo decide `api/access.py`.

Sin `SDLC_AUTH_MODE` (local), nada de esto aplica.
"""

import base64
import binascii
import json
import os
from dataclasses import dataclass, field

HEADER_ID = "x-ms-client-principal-id"
HEADER_NAME = "x-ms-client-principal-name"
HEADER_PRINCIPAL = "x-ms-client-principal"

# Rutas que responden sin identidad: la sonda de salud de App Service no pasa por Easy Auth.
OPEN_PATHS = {"/api/health", "/health"}


@dataclass
class User:
    id: str
    name: str
    roles: set = field(default_factory=set)

    @property
    def is_admin(self):
        return admin_role() in self.roles


def easyauth_enabled():
    return os.environ.get("SDLC_AUTH_MODE", "").strip().lower() == "easyauth"


def admin_role():
    return os.environ.get("SDLC_ADMIN_ROLE", "").strip() or "SDLC.Admin"


def _roles(principal_b64):
    """Roles de la cabecera X-MS-CLIENT-PRINCIPAL (claims `roles`, o el tipo largo de ASP.NET)."""
    if not principal_b64:
        return set()
    try:
        data = json.loads(base64.b64decode(principal_b64))
    except (binascii.Error, ValueError):
        return set()
    role_typ = data.get("role_typ") or "roles"
    return {
        c.get("val")
        for c in data.get("claims") or []
        if c.get("typ") in (role_typ, "roles", "http://schemas.microsoft.com/ws/2008/06/identity/claims/role")
        and c.get("val")
    }


def user_from_headers(headers):
    """El usuario autenticado por Easy Auth, o `None` si el request no trae identidad.
    `headers`: los del request de Starlette o cualquier mapping (nombres sin distinguir mayúsculas)."""
    headers = {k.lower(): v for k, v in headers.items()}
    user_id = (headers.get(HEADER_ID) or "").strip()
    if not user_id:
        return None
    return User(
        id=user_id,
        name=(headers.get(HEADER_NAME) or "").strip() or user_id,
        roles=_roles(headers.get(HEADER_PRINCIPAL)),
    )


def needs_identity(path):
    if path in OPEN_PATHS:
        return False
    # mismas rutas de datos que protege el modo compartido
    from sdlc_agent.config import shared_mode

    return path.startswith("/api/") or path in shared_mode.LEGACY_PATHS


def is_legacy(path):
    from sdlc_agent.config import shared_mode

    return path in shared_mode.LEGACY_PATHS


def is_admin_only(method, path):
    """Cambios a la configuración global: solo admin."""
    from sdlc_agent.config import shared_mode

    return shared_mode.is_readonly(method, path)
