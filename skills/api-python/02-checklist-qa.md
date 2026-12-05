---
nombre: Checklist de QA para APIs
roles: qa_security
resumen: response_model y status correctos, errores sin traceback, paginación topada, validación de entrada, sin secretos, CORS no abierto con credenciales, endpoints = los de REQUIREMENTS.md, tests de camino feliz y de error.
---
Reportá cada punto que falle como hallazgo H-xx (lo primero es **bloqueante**):
- [ ] El código importa y arranca: cada import apunta a un archivo entregado; `app/main.py` incluye todos los routers.
- [ ] Los endpoints coinciden con REQUIREMENTS.md y ARCHITECTURE.md: ninguno de más ni de menos.
- [ ] Cada endpoint declara `response_model` y `status_code`; los modelos de entrada y salida están separados.
- [ ] Un solo formato de error; ningún traceback ni detalle interno llega al cliente.
- [ ] Listados con `limit` topado y `offset`; sin devolver colecciones sin límite.
- [ ] Toda entrada validada por Pydantic con restricciones; sin SQL, rutas ni comandos armados con texto del usuario.
- [ ] Sin secretos ni credenciales en el código; configuración por entorno.
- [ ] CORS con orígenes explícitos; autenticación aplicada a los routers que el requerimiento protege.
- [ ] Hay `GET /health`.
- [ ] Tests con `TestClient` de camino feliz, 422, 404 y paginación; cada test indica qué RF verifica.
