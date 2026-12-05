"""Skills por stack: recetas cortas (plantillas, patrones, checklists) que
acompañan a cada perfil de `constitutions/` para que los agentes no
reinventen lo de siempre — y se equivoquen menos.

    skills/<stack_id>/<nombre>.md

    ---
    nombre: API FastAPI con streaming
    roles: developer, qa_security
    resumen: una línea con lo esencial
    ---
    <la receta: reglas y código de ejemplo>

La Constitution dice QUÉ es obligatorio; un skill dice CÓMO hacerlo bien. Cada
skill se le da solo a los roles de su `roles:` (el Developer recibe las
plantillas, QA su checklist), así no se gasta contexto en quien no lo usa.
Con un presupuesto de contexto chico (Groq, 8K) va solo el `resumen`.

Sin dependencias de LangChain, para que el modo replay siga arrancando sin
esos paquetes.
"""

import os
import re

from sdlc_agent import paths

SKILLS_DIR = paths.SKILLS_DIR
# Hasta este presupuesto de contexto, cada skill va resumido (una línea).
SUMMARY_ONLY_BUDGET = 16000

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_STACK_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


def _parse(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    meta, body = {}, text
    m = _FRONTMATTER_RE.match(text)
    if m:
        body = text[m.end():]
        for line in m.group(1).splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                meta[key.strip().lower()] = value.strip()
    sid = os.path.splitext(os.path.basename(path))[0]
    return {
        "id": sid,
        "name": meta.get("nombre") or sid,
        "roles": [r.strip() for r in meta.get("roles", "developer").split(",") if r.strip()],
        "summary": meta.get("resumen", ""),
        "body": body.strip(),
    }


def list_skills(stack_id, skills_dir=None):
    """Skills de un stack, ordenados por nombre de archivo. `[]` si el stack
    no tiene (o el id no es válido: nunca se arma una ruta con él)."""
    if not stack_id or not _STACK_RE.match(stack_id):
        return []
    directory = os.path.join(skills_dir or SKILLS_DIR, stack_id)
    if not os.path.isdir(directory):
        return []
    return [_parse(os.path.join(directory, n)) for n in sorted(os.listdir(directory)) if n.endswith(".md")]


def effective_skills(stack_id, skills_config=None, skills_dir=None):
    """Skills que aplican a un workspace: los de su stack menos los que desactivó
    (`disabled`: ids `stack/skill`) más los propios (`custom`, ya validados por
    `workspace_config`). Los propios valen aunque el stack no tenga skills."""
    cfg = skills_config or {}
    disabled = set(cfg.get("disabled") or [])
    out = [s for s in list_skills(stack_id, skills_dir) if f"{stack_id}/{s['id']}" not in disabled]
    for c in cfg.get("custom") or []:
        out.append(
            {"id": c["id"], "name": c["nombre"], "roles": c["roles"], "summary": c["resumen"], "body": c["cuerpo"]}
        )
    return out


def for_role(stack_id, role_id, budget=None, skills_dir=None, skills_config=None):
    """Texto de los skills que le tocan a `role_id`, o "" si no hay. Con un
    presupuesto de contexto chico va solo el resumen de cada uno."""
    mine = [s for s in effective_skills(stack_id, skills_config, skills_dir) if role_id in s["roles"]]
    if not mine:
        return ""
    brief = budget is not None and budget <= SUMMARY_ONLY_BUDGET
    blocks = []
    for s in mine:
        if brief:
            blocks.append(f"- {s['name']}: {s['summary']}")
        else:
            blocks.append(f"### Skill: {s['name']}\n{s['body']}")
    head = (
        "--- Skills del stack (recetas probadas: seguílas salvo que la Constitution o el "
        "requerimiento digan otra cosa) ---\n"
    )
    return head + ("\n".join(blocks) if brief else "\n\n".join(blocks))
