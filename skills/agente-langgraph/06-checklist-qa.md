---
nombre: Checklist de QA para agentes
roles: qa_security
resumen: alcance del system prompt, validación de entrada, sin stack traces ni keys, memoria por sesión, observabilidad opcional, tests sin red, UI con manejo de errores.
---
Revisá y reportá cada punto que falle como hallazgo H-xx:
- [ ] El system prompt acota el alcance y dice qué NO responder (riesgo de prompt injection).
- [ ] `message` y `session_id` con largo máximo validado por Pydantic.
- [ ] Ningún endpoint devuelve stack traces; los errores del LLM salen como 502 con mensaje claro.
- [ ] Sin API keys en el código; `.env.example` con las variables vacías.
- [ ] La memoria es por `session_id` (no hay estado global compartido entre usuarios).
- [ ] Logs con `request_id` y latencia; Langfuse/LangSmith solo si hay variables, sin romper si faltan.
- [ ] Los tests no llaman a ningún LLM real ni a la red (agente/LLM falso).
- [ ] Cada import local apunta a un archivo entregado (`agent/__init__.py`, `api/__init__.py`).
- [ ] La UI muestra "pensando" y un error legible si el backend falla.
