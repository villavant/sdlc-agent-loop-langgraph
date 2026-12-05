# Plan: roles personalizados por workspace

Estado: fases 1 y 2 implementadas (`pipeline.py`, `graph.build_graph`, pestaña Workspace > Roles extra; pruebas en `evals/test_custom_roles.py`). Diferencias con esta propuesta:
- Al agotar sus ciclos, un gate personalizado corta la corrida como bloqueada (`gate_blocked`); todavía no abre la pausa humana de `intervene`, que sigue siendo solo del Review gate.
- El orden se edita con botones subir/bajar, no arrastrando.
- Los roles personalizados usan el LLM del workspace o el global (o `LLM_PROVIDER_<ID>`); no tienen fila propia en la ruedita.
- Fase 3 (canvas visual): pendiente.

## Punto de partida

- Hay 6 roles fijos en `roles.py` (`ROLES`). El orden está fijo en `graph.build_graph`:
  `specify -> plan -> tasks -> implement -> review (loop a implement | intervene | blocked) -> deploy`.
- Un workspace solo puede activar o desactivar roles (`active_roles`) y editar la ficha de cada uno
  (`workspace_config._validate_roles`, `roles.effective_roles`).
- El frontend tiene las fases escritas a mano (`PHASES` en `frontend/src/state/runReducer.js`).
- El orquestador crea un LLM por rol recorriendo `ROLES` (`get_llm(r["id"])`), y la configuración
  de LLM por rol (`llm_role_config`) está indexada por id de rol.

## Decisión de diseño

No se hace un grafo libre de arrastrar y conectar. Los validadores, la trazabilidad (RF -> CMP -> T -> H),
el grafo de conocimiento y `context_quality` dependen de roles y documentos concretos, y un grafo libre
trae ciclos sin tope, uniones que esperan algo que nunca llega y costos impredecibles.

Se hace una **cadena lineal con roles insertables**, de dos tipos:

| Tipo | Qué hace | Ejemplo |
|---|---|---|
| Productor | Recibe artefactos y entrega un archivo propio. No frena el flujo. | UX Designer después de Specify |
| Gate | Emite `REVIEW_GATE: PASA / BLOQUEA`. Si bloquea, vuelve a un rol anterior elegido. | Revisión de cumplimiento después de Implement |

## Modelo de datos (config del workspace)

```json
"pipeline": {
  "custom_roles": [
    {
      "id": "ux_designer",
      "nombre": "UX Designer",
      "tipo": "productor",
      "despues_de": "specify",
      "recibe": ["REQUIREMENTS.md"],
      "entrega": "UX.md",
      "ficha": {"objetivo": "", "puede": "", "no_puede": "", "listo": ""}
    },
    {
      "id": "compliance",
      "nombre": "Compliance",
      "tipo": "gate",
      "despues_de": "implement",
      "recibe": ["*"],
      "entrega": "COMPLIANCE.md",
      "si_bloquea_vuelve_a": "implement",
      "max_ciclos": 2
    }
  ]
}
```

## Reglas de validación

- Máximo 4 roles personalizados; ids únicos, `[a-z0-9_]`, que no choquen con los 6 built-in.
- Tope de caracteres en ficha y prompt (todo viaja en el contexto de cada fase).
- `despues_de` debe ser una fase activa. `entrega` debe ser un nombre de archivo válido y único.
- Solo un gate puede tener `si_bloquea_vuelve_a`, y solo hacia un rol anterior (nunca a sí mismo).
- v1: sin flechas de retorno que se crucen.
- Cada gate tiene `max_ciclos`; además hay un tope global de llamadas al LLM por corrida.
- `recursion_limit` de LangGraph calculado a partir de esos topes.
- Al agotar los ciclos de un gate se usa la pausa humana existente (reintentar con indicación,
  aceptar riesgo o cortar).

## Fases de implementación

### Fase 1: roles productores
1. `workspace_config.py`: sección `pipeline` con su validación y `public()`.
2. `roles.py`: construir el rol efectivo de un rol personalizado (system prompt genérico con
   `ARCHIVE_PROTOCOL` + `CONSTITUTION_NOTE` + ficha; `validate` con `required_files = [entrega]`).
3. `graph.py`: `build_graph` arma la cadena desde la definición del workspace (built-in + insertados);
   `_context_parts` incluye los artefactos de `recibe`.
4. `orchestrator.py` y `llm/factory.py`: crear el LLM de cada rol personalizado y resolver su proveedor/modelo
   (ruedita por rol incluida); dejar de recorrer solo `ROLES`.
5. `api/routers/projects.py`: aceptar y devolver `pipeline`.
6. Frontend: `run_start` incluye la definición del pipeline; `runReducer.js` y `SddProgressTrack`
   leen las fases de ahí en vez de `PHASES`.
7. `WorkspaceStudio`: lista de tarjetas reordenable con arrastrar y soltar (vertical), formulario
   "Agregar rol", y vista del orden resultante.
8. Tests: validación de config, grafo con rol insertado (FakeLLM), contexto con `recibe`, API.

### Fase 2: roles gate
1. Nodo gate genérico (reusa `_gate_verdict` y el token `REVIEW_GATE`).
2. Ruteo condicional con back-edge a `si_bloquea_vuelve_a` y ciclos propios.
3. Pausa humana al agotar ciclos (reusar `intervene`).
4. UI: campo "si bloquea, vuelve a" y flecha de retorno en la lista.
5. Tests: loop, tope de ciclos, tope global, validación de back-edges.

### Fase 3 (opcional): canvas visual
Editor tipo React Flow que lee y escribe el mismo modelo, con las mismas restricciones.

## Fuera de alcance y riesgos

- Los roles personalizados no entran en la trazabilidad por IDs ni en el grafo de conocimiento:
  sus documentos se ingieren como texto plano.
- Sin ramas paralelas (fan-out) en v1.
- Continuar una corrida fallida (`resume.py`) debe entender los nodos personalizados: el id de nodo
  de un rol personalizado tiene que ser estable y `start_at` ya lo soporta.
- Los prompts de roles personalizados los escribe el equipo: los guardrails de salida siguen aplicando.

## Decisiones abiertas

1. Alcance inicial: recomendado fases 1 y 2; canvas después.
2. Gate: volver a cualquier rol anterior (recomendado) o solo a Implement, como hoy.
