# 7. Integración con GitHub

Opcional: se activa con `GITHUB_TOKEN` en `.env`. Cuando una corrida pasa todo
el pipeline, su resultado se publica como **Pull Request** en el repo del
workspace. El código está en `github_publish.py`. Usa solo la librería estándar
contra la API REST de GitHub, sin `git` ni `gh` instalados.

## 7.1 Cuándo se publica

```mermaid
flowchart TD
    R{"Review gate"} -- "BLOQUEA ×2" --> B["blocked"]
    R -- "PASA" --> A{"¿REQUIRE_APPROVAL=1?"}
    A -- "no" --> P["Persistir artefactos<br/>artifacts/&lt;run_id&gt;/"]
    A -- "sí" --> H{"Persona aprueba"}
    H -- "sí" --> P
    H -- "no / timeout" --> B
    B --> P2["Persistir artefactos"]
    P2 --> SK(["github_publish<br/>skipped: no se publica"])
    P --> E{"¿GITHUB_TOKEN y<br/>GITHUB_SYNC≠off?"}
    E -- "no" --> END1(["run_complete<br/>(como siempre)"])
    E -- "sí" --> GW["Gateway.call('harness', 'publish_repo')<br/>permiso · rutas seguras · hook de secretos"]
    GW -- "veto" --> ERR(["github_publish ok=false"])
    GW -- "ok" --> GH["github_publish.publish_run()"]
    GH -- "error HTTP" --> ERR
    GH -- "ok" --> OK(["github_publish ok=true<br/>enlaces al PR y al repo"])
    ERR --> END2(["run_complete"])
    OK --> END2
```

## 7.2 Qué llamadas hace a GitHub

Un solo commit con todos los archivos, hecho con la Git Data API:

```mermaid
sequenceDiagram
    autonumber
    participant O as Orquestador
    participant G as github_publish
    participant API as api.github.com

    O->>G: publish_run(run_id, requirement, files, project_id)
    G->>G: + .github/workflows/tests.yml (si hay tests)
    G->>API: GET /user
    G->>API: GET /repos/{owner}/cix-sdlc-{project_id}
    alt 404: primera corrida del workspace
        G->>API: POST /user/repos (o /orgs/{org}/repos)<br/>private, auto_init
    end
    G->>API: GET git/ref/heads/main → sha base
    G->>API: GET git/commits/{sha} → tree base
    G->>API: POST git/trees (base_tree + archivos)
    G->>API: POST git/commits (parent = sha base)
    G->>API: POST git/refs refs/heads/run/{run_id}
    alt 422: la rama ya existe (se republica la corrida)
        G->>API: PATCH git/refs/heads/run/{run_id} (force)
    end
    G->>API: GET pulls?head=owner:run/{run_id}
    alt no hay PR abierto
        G->>API: POST pulls (base main, cuerpo = informe de QA)
    else ya existe
        G->>API: PATCH pulls/{n}
    end
    G-->>O: {repo, branch, commit, pr, ci}
```

## 7.3 Cómo queda en GitHub

```mermaid
gitGraph
    commit id: "Initial commit"
    branch run/20260924-calc-v1
    checkout run/20260924-calc-v1
    commit id: "[SDLC] corrida 1"
    checkout main
    merge run/20260924-calc-v1 id: "PR #1 mergeado"
    branch run/20260925-calc-v2
    checkout run/20260925-calc-v2
    commit id: "[SDLC] corrida 2"
    checkout main
    merge run/20260925-calc-v2 id: "PR #2 mergeado"
```

- **Repo**: uno por workspace (`cix-sdlc-<project_id>`), así varias corridas del
  mismo proyecto acumulan historial en el mismo lugar.
- **Rama y PR**: uno por corrida, contra la rama base del repo. Cada PR es la
  foto completa de lo que generó esa corrida encima de `main`. Si dos PRs del
  mismo workspace quedan abiertos a la vez pueden entrar en conflicto al mergear:
  conviene mergear o cerrar uno antes de la siguiente corrida.
- **CI**: `.github/workflows/tests.yml` corre `python -m pytest -q` (igual que el
  sandbox del harness) si hay tests de Python, y `npm test --if-present` si hay
  `package.json` en la raíz.

## 7.4 Configuración

| Variable | Default | Uso |
|---|---|---|
| `GITHUB_TOKEN` | — | Obligatoria para activar la integración |
| `GITHUB_OWNER` | usuario del token | Usuario u organización dueña de los repos |
| `GITHUB_REPO_PREFIX` | `cix-sdlc-` | Prefijo del nombre del repo |
| `GITHUB_REPO_PRIVATE` | `true` | Visibilidad de los repos nuevos |
| `GITHUB_CI_WORKFLOW` | `true` | Agregar el workflow de tests |
| `GITHUB_SYNC` | `on` | `off` apaga la integración sin borrar el token |
| `GITHUB_API_URL` | `https://api.github.com` | Solo para GitHub Enterprise Server |

Permisos del token *fine-grained*, con acceso a "All repositories" y en *Read and
write*: **Administration** (crear repos), **Contents**, **Pull requests** y
**Workflows**. Con un token clásico: scopes `repo` y `workflow`.
