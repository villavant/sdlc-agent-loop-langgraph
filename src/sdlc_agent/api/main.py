"""FastAPI app: reemplaza el `http.server` stdlib de `server.py`.

Sirve, en este orden (Starlette matchea rutas explícitas antes que el mount
catch-all, así que el orden de registro importa):
1. Rutas legacy sin prefijo (`api/routers/legacy.py`) — el dashboard.html
   original sigue funcionando exactamente igual, servido en `/legacy`.
2. Rutas compartidas de solo lectura (`api/routers/config.py`), registradas
   dos veces: sin prefijo (legacy) y bajo `/api` (React) — mismo handler.
3. Rutas nuevas bajo `/api` (`api/routers/runs.py`) — historial de corridas
   backed por SQLite, que el dashboard legacy no tiene.
4. La build de React (`frontend/dist/`) montada en `/`, si existe.

Con `SHARED_MODE=1` (ver `shared_mode.py`), un middleware pide el código de
acceso antes de cualquier ruta de datos; los archivos estáticos del
dashboard se sirven igual, para poder mostrar la pantalla del código.

Con `SDLC_AUTH_MODE=easyauth` (Azure, ver `api/auth.py`), Entra ID autentica
antes de llegar a la app; el middleware exige esa identidad en las rutas de
datos, reserva la configuración global al rol de admin y apaga el dashboard
legacy; qué datos ve cada usuario lo decide `api/access.py`.
"""

import json
import os

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, PlainTextResponse

from sdlc_agent import paths
from sdlc_agent.config import env  # noqa: F401 - carga .env (SHARED_MODE / ACCESS_CODE) antes del primer request
from sdlc_agent.api import auth, telemetry
from sdlc_agent.config import shared_mode
from sdlc_agent.storage.db import DB_PATH, has_any_run, init_db
from sdlc_agent.api.routers import config, integrations, knowledge, legacy, llm_config, projects, runs

FRONTEND_DIST = paths.FRONTEND_DIST

telemetry.configure()  # Application Insights en Azure; no-op en local
app = FastAPI(title="SDLC Agent Loop")


@app.middleware("http")
async def _easyauth_gate(request: Request, call_next):
    if auth.easyauth_enabled():
        path = request.url.path
        if auth.needs_identity(path):
            user = auth.user_from_headers(request.headers)
            if user is None:
                return JSONResponse({"error": "hace falta iniciar sesión con Entra ID"}, status_code=401)
            # el dashboard legacy no conoce workspaces ni dueños: no se expone
            if auth.is_legacy(path):
                return JSONResponse({"error": "el dashboard clásico no está disponible con Entra ID"}, status_code=404)
            if auth.is_admin_only(request.method, path) and not user.is_admin:
                return JSONResponse(
                    {"error": f"la configuración global solo la cambia el rol {auth.admin_role()}: usá la de tu workspace"},
                    status_code=403,
                )
    return await call_next(request)


@app.middleware("http")
async def _shared_mode_gate(request: Request, call_next):
    if shared_mode.enabled():
        path = request.url.path
        if shared_mode.needs_auth(path) and not shared_mode.cookie_ok(request.cookies.get(shared_mode.COOKIE)):
            return JSONResponse({"error": "hace falta el código de acceso", "login_required": True}, status_code=401)
        if shared_mode.is_readonly(request.method, path):
            return JSONResponse(
                {"error": "en modo compartido la configuración global no se cambia desde el dashboard: usá la de tu workspace"},
                status_code=403,
            )
    return await call_next(request)


@app.get("/api/access")
def access(request: Request):
    """Qué necesita el dashboard para entrar: si la instancia es compartida y
    si este navegador ya presentó el código."""
    shared = shared_mode.enabled()
    body = {
        "shared": shared,
        "authenticated": (not shared) or shared_mode.cookie_ok(request.cookies.get(shared_mode.COOKIE)),
    }
    if auth.easyauth_enabled():
        user = auth.user_from_headers(request.headers)
        body["user"] = {"name": user.name, "is_admin": user.is_admin} if user else None
    return body


@app.post("/api/login")
async def login(request: Request):
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return JSONResponse({"error": "JSON invalido"}, status_code=400)
    if not shared_mode.enabled():
        return {"ok": True}
    if not shared_mode.code_ok(body.get("code")):
        return JSONResponse({"error": "código incorrecto"}, status_code=401)
    response = JSONResponse({"ok": True})
    response.set_cookie(shared_mode.COOKIE, shared_mode.token(), httponly=True, samesite="lax", max_age=12 * 3600)
    return response


@app.on_event("startup")
def _startup():
    error = shared_mode.startup_error()
    if error:
        raise RuntimeError(error)
    init_db(DB_PATH)
    if not has_any_run(DB_PATH):
        from sdlc_agent.storage.import_recordings import import_all

        import_all(paths.RECORDINGS_DIR, DB_PATH)


app.include_router(legacy.router)
app.include_router(config.router)
app.include_router(config.router, prefix="/api")
app.include_router(runs.router, prefix="/api")
app.include_router(knowledge.router, prefix="/api")
app.include_router(projects.router, prefix="/api")
app.include_router(llm_config.router, prefix="/api")
app.include_router(integrations.router, prefix="/api")

if os.path.isdir(FRONTEND_DIST):
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
else:

    @app.get("/")
    def _no_frontend_build():
        return PlainTextResponse(
            "frontend/dist no existe todavia — corre 'cd frontend && npm install && npm run build', "
            "o abri /legacy para el dashboard clasico (no necesita build).",
            status_code=200,
        )
