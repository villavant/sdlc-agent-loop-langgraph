# 4. Seguridad: guardrails y harness

Dos capas complementarias, ambas **deterministas** (sin LLM, sin red) salvo el
adaptador opcional de NeMo:

- **Guardrails** (`guardrails/`): inspeccionan *texto* — lo que entra y lo que generan los agentes.
- **Harness** (`harness/`): controla *acciones* — qué herramientas puede usar cada rol y cómo se ejecutan.

## 4.1 Dónde actúa cada control en la corrida

```mermaid
flowchart TD
    IN["Requerimiento del usuario"] --> RIN
    subgraph RIN["Riel de entrada — check_input()"]
        PI["Prompt injection"] --> PII1["PII → redacta"]
        PII1 --> NEMO["NeMo Guardrails: tema<br/>(solo si GUARDRAILS_NEMO=1)"]
    end
    RIN -- "block" --> FAIL(["run_failed<br/>sin gastar tokens"])
    RIN -- "allow / redact" --> FASE

    subgraph FASE["Cada fase del grafo"]
        LLM["LLM genera artefactos"] --> ROUT
        subgraph ROUT["Riel de salida — check_artifacts()"]
            PII2["PII → redacta"] --> SEC["Secretos / credenciales"]
            SEC --> DAN["Código peligroso<br/>eval · exec · os.system · shell=True<br/>(solo archivos de código/test)"]
        end
        ROUT -- "block" --> RETRY["Reintento del rol<br/>con el motivo del guardrail"]
        RETRY --> LLM
        ROUT -- "ok" --> VAL["_validate()"]
        VAL --> GW1["Gateway: run_tests<br/>(sandbox)"]
    end

    FASE --> REV{"Review gate<br/>QA & Seguridad"}
    REV -- "PASA" --> APR{"Aprobación humana<br/>REQUIRE_APPROVAL=1"}
    APR -- "sí" --> DEP["Deploy"]
    APR -- "no / timeout 15 min" --> REJ(["rejected"])
    DEP --> GW2["Gateway: write_file<br/>solo dentro de artifacts/&lt;run_id&gt;/"]
```

Cada disparo de un riel emite `guardrail_triggered`; el valor sensible **nunca**
se guarda completo (el `Finding` lleva una versión enmascarada), para que el log
de eventos no se convierta en otra fuga. `GUARDRAILS=off` apaga todo, útil para
mostrar en la charla qué pasa sin ellos.

## 4.2 Humano en el loop: el override del Review gate

Cuando el loop de Review no converge, una persona puede **aceptar el riesgo**
y dejar pasar la corrida con hallazgos abiertos. No es un atajo silencioso:

- exige una justificación de al menos 20 caracteres (la API la valida);
- se agrega a `QA_SECURITY.md` una sección con la justificación y los IDs de
  los hallazgos abiertos (y se republica en Confluence);
- se emite el evento `gate_override` y `run_complete` lleva `gate_override: true`;
- el PR de GitHub lleva `[OVERRIDE]` en el título y un aviso en la descripción.

La alternativa sin riesgo es **reintentar con una indicación** (máx. 2 veces),
que vuelve a pasar por el Review gate completo.

## 4.3 Gateway de herramientas

Toda herramienta de un agente — y la escritura final de artefactos — pasa por
`harness/gateway.py::Gateway.call`:

```mermaid
flowchart LR
    C["call(role_id, tool, **args)"] --> P1{"¿tool existe?"}
    P1 -- no --> D
    P1 -- sí --> P2{"policy.check_role<br/>allowlist por rol"}
    P2 -- no --> D
    P2 -- sí --> P3{"policy.check_args<br/>rutas seguras, tamaños"}
    P3 -- no --> D
    P3 -- sí --> P4{"hooks pre_tool<br/>(pueden vetar)"}
    P4 -- veto --> D["permission_denied<br/>→ ToolDenied"]
    P4 -- ok --> X["Ejecutar herramienta"]
    X --> EV["evento tool_call<br/>(ok, ms, resumen)"]
    EV --> POST["hooks post_tool<br/>(solo observan)"]
```

Permisos por rol (`harness/policy.py`) — lo que no está listado está denegado:

| Rol | `query_graph` | `write_file` | `run_tests` | `publish_repo` |
|---|:-:|:-:|:-:|:-:|
| Product Owner | ✅ | — | — | — |
| Arquitecto/a | ✅ | — | — | — |
| Tech Lead | ✅ | — | — | — |
| Developer | ✅ | ✅ | ✅ | — |
| QA & Seguridad | ✅ | — | ✅ (revisa, no reescribe) | — |
| DevOps | ✅ | — | — | — |
| `harness` (el sistema) | ✅ | ✅ | ✅ | ✅ (solo si la corrida no quedó bloqueada — ver [07](07-integracion-github.md)) |

`write_file` además normaliza la ruta (sin absolutas, sin `..`, sin bytes nulos),
resuelve symlinks y verifica que el destino siga dentro de la carpeta de la corrida.
Límites: 200 KB por archivo, 200 archivos.

## 4.4 Sandbox de tests

`harness/sandbox.py::run_pytest` es el *verify* real del Agent Loop para Developer:

| Sí hace | No hace (límite conocido) |
|---|---|
| Copia los archivos a una carpeta temporal aparte | No aísla la red |
| Corre `pytest` en un subproceso con timeout de 60 s | No aísla el resto del sistema de archivos |
| Entorno mínimo: sin variables con secretos, `HOME` temporal | — |
| Límites `resource`: 30 s de CPU, 10 MB por archivo | — |

El diseño deja `run_pytest` como único punto a reemplazar por una ejecución en
contenedor si hiciera falta aislamiento real. `HARNESS_RUN_TESTS=off` lo desactiva.

## 4.5 Validaciones de dominio (en `_validate`)

Además de los rieles, cada rol tiene reglas propias en `roles.py`:

- **Protocolo de archivos**: bloques `ARCHIVO: … ===FIN ARCHIVO===` y archivos esperados.
- **Trazabilidad** (`guardrails/traceability.py`): toda `RF-xx` de `REQUIREMENTS.md`
  debe estar cubierta por alguna tarea en `TASKS.md`.
- **Política de stack** (`guardrails/stack_policy.py`): `ARCHITECTURE.md` no puede
  elegir frameworks que el perfil de Constitution activo no permite.
- **Token del gate**: la primera línea de QA debe ser exactamente
  `REVIEW_GATE: PASA` o `REVIEW_GATE: BLOQUEA`.
