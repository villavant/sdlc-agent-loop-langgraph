---
nombre: API FastAPI de producto
roles: architect, developer
resumen: capas routers/schemas/services; modelos Pydantic separados (Create/Update/Read) con restricciones; response_model y status explícitos; listados con paginación topada, filtros y orden; errores con formato único sin traceback; /health; configuración por entorno; tests con TestClient.
---
Una API de producto no es un archivo con tres funciones. Estructura y reglas:

```
app/main.py            # crea FastAPI(title, version), incluye routers, registra el manejador de errores
app/config.py          # Settings desde variables de entorno (sin secretos en el código)
app/errors.py          # AppError(code, message, status) + handlers -> {"error": {"code","message","details"}}
app/schemas/<recurso>.py    # Pydantic v2: <Recurso>Create, <Recurso>Update, <Recurso> (lectura)
app/services/<recurso>.py   # lógica de negocio pura, sin FastAPI (fácil de testear)
app/repositories/<recurso>.py  # acceso a datos detrás de una clase; en memoria con datos de ejemplo
app/routers/<recurso>.py    # solo HTTP: valida, llama al servicio, devuelve el modelo
tests/test_<recurso>.py
```

**Contrato**
- Modelos de entrada y salida separados; restricciones con `Field` (`min_length`, `ge`, `pattern`); estados como `Enum`, no strings sueltos.
- Todo endpoint con `response_model`, `status_code` explícito (201 en POST, 204 en DELETE), `tags` y `summary`.
- Un recurso completo expone CRUD coherente (`GET lista`, `GET id`, `POST`, `PUT/PATCH`, `DELETE`) solo si el requerimiento lo pide; no inventes endpoints.

**Listados**
- `limit` (tope 100, defecto 20) y `offset`, filtros por query params y `sort`; responden `{"items": [...], "total": N, "limit": L, "offset": O}`.

**Errores**
- Un solo formato de error. 404 si no existe, 409 si choca con el estado actual, 422 lo da Pydantic. Nunca un traceback al cliente; los inesperados devuelven 500 con mensaje genérico y se registran en el log.

**Operación y seguridad**
- `GET /health` devuelve `{"status": "ok"}`.
- Configuración por variables de entorno; CORS con orígenes explícitos (nunca `*` con credenciales).
- Si el requerimiento pide autenticación: dependencia `Depends` que valide una API key o token leído de la configuración, aplicada al router; nunca credenciales fijas.
- Entradas siempre validadas por el modelo; nada de armar SQL, rutas o comandos concatenando texto del usuario.
- Logs sin datos personales.

**Datos y tests**
- Repositorio en memoria con 8-15 registros de ejemplo realistas (variedad de estados, un caso borde); correos `@example.com`.
- Tests con `TestClient`: camino feliz, validación (422), no encontrado (404), paginación y un caso de conflicto si existe. Comentario `# Verifica: RF-xx, T-xx` en cada test.
