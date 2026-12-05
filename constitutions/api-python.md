# Constitution — API REST en Python (FastAPI)

Perfil para requerimientos que son claramente un servicio/API backend (ej.
"un endpoint que reciba X y devuelva Y"). Elegilo desde el selector de
"Perfil de proyecto" del formulario antes de correr el pipeline.

- **Stack:** Python 3.11+, FastAPI para el framework HTTP, Pydantic para
  validación de entrada/salida. Nada de frameworks adicionales (Flask,
  Django) salvo que el requerimiento lo pida explícitamente.
- **Dependencias:** solo la librería estándar más `fastapi`, `pydantic`,
  `python-multipart`, `httpx` y `pytest`: son las que tiene el sandbox que
  ejecuta los tests. Nada de `simplejson`, `orjson`, `pandas`, `requests` ni
  otras de terceros; si algo falta, resolvelo con la librería estándar.
- **Contrato de API:** cada endpoint documentado con sus modelos Pydantic de
  request/response — eso ya genera OpenAPI/Swagger gratis, no hace falta
  escribir la documentación a mano por separado.
- **Errores:** nunca devolver un stack trace crudo al cliente; usar
  `HTTPException` con un mensaje claro y el status code HTTP correcto
  (400 para input inválido, 404 para recurso inexistente, 500 solo para
  fallas realmente inesperadas).
- **Calidad:** todo endpoint con lógica no trivial debe incluir al menos un
  test con `TestClient` (o `httpx.AsyncClient`) cubriendo el camino feliz y
  al menos un caso de error.
- **Seguridad:** nunca incluir secretos, tokens o API keys en el código
  fuente; validar y sanitizar todo input externo antes de usarlo (paths,
  queries SQL, comandos de shell).
- **Trazabilidad:** cada decisión técnica relevante (elección de librería,
  estructura de rutas, manejo de auth si aplica) queda registrada en
  ARCHITECTURE.md con su justificación (ADR corto).
- **Alcance:** no agregar endpoints ni parámetros fuera de lo que describe
  REQUIREMENTS.md sin pasar de nuevo por la fase Specify.
