"""Quién puede ver y cambiar qué (etapa 1 del plan de Azure).

La unidad de propiedad es el **workspace**: lo crea un usuario y es suyo; sus
corridas, artefactos, eventos, vista previa y grafo de conocimiento también.

Reglas, solo con `SDLC_AUTH_MODE=easyauth` (en local no se filtra nada):

- un usuario ve y cambia solo sus workspaces y lo que cuelga de ellos;
- el admin (`SDLC_ADMIN_ROLE`) ve todo, pero solo cambia lo propio;
- lo ajeno responde **404** (no se revela que existe); al admin, lo ajeno
  le responde **403** si intenta cambiarlo;
- los workspaces y corridas sin dueño (de antes de Easy Auth, o sin
  workspace) solo los ve el admin.

Los routers cargan el workspace o la corrida como siempre (y responden su
propio 404 si no existe) y después preguntan acá. Cada función devuelve la
respuesta de rechazo, o `None` si el acceso está permitido.
"""

from fastapi.responses import JSONResponse

from sdlc_agent.api import auth
from sdlc_agent.storage import db

PROJECT_NOT_FOUND = "proyecto no encontrado"
RUN_NOT_FOUND = "corrida no encontrada"
NEEDS_WORKSPACE = "elegí uno de tus workspaces"


def current_user(request):
    """El usuario de Entra ID, o `None` sin Easy Auth (local: acceso total)."""
    if not auth.easyauth_enabled():
        return None
    return auth.user_from_headers(request.headers)


def can_read(user, project):
    return user is None or user.is_admin or (project.get("owner_id") is not None and project["owner_id"] == user.id)


def can_write(user, project):
    return user is None or (project.get("owner_id") is not None and project["owner_id"] == user.id)


def _read_only(project):
    owner = project.get("owner_name") or "otro usuario"
    return JSONResponse({"error": f"solo lectura: el workspace es de {owner}"}, status_code=403)


def check_project(request, project, write=False):
    """`project`: el dict de `db.get_project` (no `None`)."""
    user = current_user(request)
    if not can_read(user, project):
        return JSONResponse({"error": PROJECT_NOT_FOUND}, status_code=404)
    if write and not can_write(user, project):
        return _read_only(project)
    return None


def check_project_id(request, project_id, db_path, write=False):
    """Para rutas con `?project_id=` opcional (eventos en vivo, corrida activa,
    grafo). Sin workspace solo pasa el admin, y solo para leer."""
    user = current_user(request)
    if user is None:
        return None
    if not project_id:
        if user.is_admin and not write:
            return None
        return JSONResponse({"error": NEEDS_WORKSPACE}, status_code=400)
    project = db.get_project(project_id, db_path=db_path)
    if project is None:
        return JSONResponse({"error": PROJECT_NOT_FOUND}, status_code=404)
    return check_project(request, project, write=write)


def check_run(request, run_id, db_path, write=False):
    """Permiso según el workspace de la corrida. Una corrida que no está en
    la base (p. ej. una carpeta de artefactos suelta) solo la ve el admin."""
    user = current_user(request)
    if user is None:
        return None
    exists, project_id = db.get_run_project(run_id, db_path=db_path)
    if not exists:
        return None if user.is_admin and not write else JSONResponse({"error": RUN_NOT_FOUND}, status_code=404)
    project = db.get_project(project_id, db_path=db_path) if project_id else None
    if project is None:
        # corrida sin workspace (o de uno que ya no existe): solo el admin, solo lectura
        if not user.is_admin:
            return JSONResponse({"error": RUN_NOT_FOUND}, status_code=404)
        return JSONResponse({"error": "solo lectura: la corrida no tiene workspace"}, status_code=403) if write else None
    if not can_read(user, project):
        return JSONResponse({"error": RUN_NOT_FOUND}, status_code=404)
    if write and not can_write(user, project):
        return _read_only(project)
    return None


def visible_project_ids(request, db_path):
    """`None` si ve todo (local o admin); si no, el set de sus workspaces."""
    user = current_user(request)
    if user is None or user.is_admin:
        return None
    return {p["id"] for p in db.list_projects(db_path=db_path, owner_id=user.id)}
