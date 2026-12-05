# Constitution — Genérico (Python simple)

Este archivo se lee una sola vez por corrida y se inyecta como contexto en
las 6 fases del pipeline (ver `roles.py` / `CONSTITUTION_NOTE`). Es el
perfil por defecto — si el requerimiento no calza con ningún otro perfil de
`constitutions/`, usá este. Es el equivalente a la sección "Constitution" de
`05-Practica/plantilla-spec.md`, pero a nivel de todo el proyecto en lugar
de una sola spec.

- **Stack:** Python 3.11+ para lógica de backend; si el requerimiento es de
  frontend, HTML/CSS/JS vanilla (sin frameworks pesados) salvo que se
  indique lo contrario explícitamente.
- **Calidad:** todo código con lógica no trivial debe incluir al menos una
  prueba automatizada.
- **Seguridad:** nunca incluir secretos, tokens o API keys en el código
  fuente ni en ningún artefacto entregable.
- **Trazabilidad:** cada decisión técnica relevante debe quedar registrada
  en ARCHITECTURE.md con su justificación (ADR corto).
- **Alcance:** no agregar funcionalidad fuera de lo que describe
  REQUIREMENTS.md sin pasar de nuevo por la fase Specify.
