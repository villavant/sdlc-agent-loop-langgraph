"""Roles personalizados por workspace: una cadena lineal con roles insertables
(ver docs/plan-roles-personalizados.md).

    "pipeline": {"custom_roles": [
      {"id": "ux_designer", "nombre": "UX Designer", "tipo": "productor",
       "despues_de": "specify", "recibe": ["REQUIREMENTS.md"], "entrega": "UX.md",
       "instrucciones": "…", "ficha": {"objetivo", "puede", "no_puede", "listo"}},
      {"id": "compliance", "nombre": "Compliance", "tipo": "gate",
       "despues_de": "implement", "recibe": ["*"], "entrega": "COMPLIANCE.md",
       "si_bloquea_vuelve_a": "implement", "max_ciclos": 2}
    ]}

- **Productor:** recibe artefactos y entrega su propio archivo. No frena el flujo.
- **Gate:** además emite `REVIEW_GATE: PASA / BLOQUEA`. Si bloquea, la cadena
  vuelve a un rol anterior (`si_bloquea_vuelve_a`) hasta `max_ciclos` veces;
  agotados, la corrida termina bloqueada.

No es un grafo libre: los validadores, la trazabilidad y el grafo de
conocimiento dependen de los 6 roles fijos, que siguen en su orden. Los roles
personalizados se intercalan, y sus documentos llegan a todas las fases
siguientes como un artefacto más.

Sin dependencias de LangChain (lo importa `workspace_config`).
"""

import re

from sdlc_agent.core.roles import ARCHIVE_PROTOCOL, CONSTITUTION_NOTE, FICHA_FIELDS, ROLES, _ficha_block

BUILTIN_NODES = tuple(r["node_id"] for r in ROLES)  # specify … deploy
# Después de Deploy no hay nada que insertar: la corrida termina ahí.
INSERTABLE_AFTER = tuple(n for n in BUILTIN_NODES if n != "deploy")
BUILTIN_DOCS = {"REQUIREMENTS.md", "ARCHITECTURE.md", "TASKS.md", "QA_SECURITY.md", "DEPLOYMENT.md"}
RESERVED_IDS = set(BUILTIN_NODES) | {r["id"] for r in ROLES} | {"blocked", "gate_blocked", "approval", "rejected", "intervene", "harness"}
TIPOS = ("productor", "gate")

MAX_CUSTOM_ROLES = 4
MAX_NOMBRE_CHARS = 40
MAX_INSTRUCCIONES_CHARS = 1500
MAX_FICHA_FIELD_CHARS = 400
MAX_RECIBE = 10
CICLOS_RANGE = (1, 3)
DEFAULT_CICLOS = 2

_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,30}$")
_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-/]{0,79}$")
_DOC_EXT = (".md", ".txt", ".json", ".yaml", ".yml")


# ------------------------------------------------------------------ orden


def order(custom_roles, active_nodes=BUILTIN_NODES):
    """Ids de nodo en el orden en que corren: los fijos activos y, después de
    cada uno, los personalizados que van detrás (en el orden de la lista; uno
    puede ir detrás de otro personalizado). Si el rol detrás del que va un
    personalizado no está activo en el workspace, se engancha al anterior
    activo."""
    customs = list(custom_roles or [])
    active = [n for n in BUILTIN_NODES if n in set(active_nodes)]
    custom_ids = {c["id"] for c in customs}

    def anchor(c):
        target = c["despues_de"]
        if target in custom_ids or target in active:
            return target
        idx = BUILTIN_NODES.index(target)
        previous = [n for n in BUILTIN_NODES[:idx] if n in active]
        return previous[-1] if previous else active[0]

    out = []

    def place(after):
        for c in customs:
            if anchor(c) == after and c["id"] not in out:
                out.append(c["id"])
                place(c["id"])

    for node in active:
        if node == "deploy":
            # lo insertado detrás de Review va antes de Deploy (ver graph.build_graph)
            out.append(node)
            continue
        out.append(node)
        place(node)
    return out


def _crossing(arcs):
    """`True` si dos flechas de retorno (desde, hasta) se cruzan: a < c < b < d."""
    for a, b in arcs:
        for c, d in arcs:
            if a < c < b < d:
                return True
    return False


# ------------------------------------------------------------------ validación


def _file(value):
    return isinstance(value, str) and bool(_FILE_RE.match(value.strip())) and ".." not in value


def validate(value, errors):
    """Valida la sección `pipeline` de un workspace. Devuelve la versión
    limpia (o `None` si no queda ningún rol) y agrega los problemas a `errors`."""
    if not isinstance(value, dict):
        errors.append("'pipeline' debe ser un objeto {\"custom_roles\": [...]}")
        return None
    raw = value.get("custom_roles") or []
    if not isinstance(raw, list):
        errors.append("'pipeline.custom_roles' debe ser una lista")
        return None
    if len(raw) > MAX_CUSTOM_ROLES:
        errors.append(f"como máximo {MAX_CUSTOM_ROLES} roles personalizados")
        return None

    clean, seen_ids, seen_files = [], set(), set()
    for i, item in enumerate(raw, 1):
        where = f"rol personalizado {i}"
        if not isinstance(item, dict):
            errors.append(f"{where}: debe ser un objeto")
            continue
        rid = str(item.get("id") or "").strip().lower()
        nombre = str(item.get("nombre") or "").strip()
        where = f"rol '{nombre or rid or i}'"
        if not _ID_RE.match(rid):
            errors.append(f"{where}: el id debe tener 2 a 31 caracteres: minúsculas, números o _, empezando por letra")
        elif rid in RESERVED_IDS:
            errors.append(f"{where}: el id '{rid}' es de un rol del pipeline")
        elif rid in seen_ids:
            errors.append(f"{where}: el id '{rid}' está repetido")
        if not nombre or len(nombre) > MAX_NOMBRE_CHARS:
            errors.append(f"{where}: el nombre debe tener entre 1 y {MAX_NOMBRE_CHARS} caracteres")
        tipo = str(item.get("tipo") or "productor").strip().lower()
        if tipo not in TIPOS:
            errors.append(f"{where}: el tipo debe ser 'productor' o 'gate'")
        despues = str(item.get("despues_de") or "").strip().lower()
        if despues not in INSERTABLE_AFTER and despues not in seen_ids:
            errors.append(
                f"{where}: 'despues_de' debe ser una fase ({', '.join(INSERTABLE_AFTER)}) "
                "o un rol personalizado anterior en la lista"
            )
        entrega = str(item.get("entrega") or "").strip()
        if not _file(entrega) or not entrega.endswith(_DOC_EXT):
            errors.append(f"{where}: 'entrega' debe ser un nombre de documento (.md, .txt, .json o .yaml)")
        elif entrega in BUILTIN_DOCS or entrega in seen_files:
            errors.append(f"{where}: el archivo '{entrega}' ya lo entrega otro rol")
        recibe = item.get("recibe") or ["*"]
        if isinstance(recibe, str):
            recibe = [r.strip() for r in recibe.split(",") if r.strip()]
        if not isinstance(recibe, list) or len(recibe) > MAX_RECIBE or not all(r == "*" or _file(r) for r in recibe):
            errors.append(f"{where}: 'recibe' debe ser '*' o hasta {MAX_RECIBE} nombres de archivo")
            recibe = ["*"]
        recibe = ["*"] if "*" in recibe else [r.strip() for r in recibe]
        instrucciones = str(item.get("instrucciones") or "").strip()
        if len(instrucciones) > MAX_INSTRUCCIONES_CHARS:
            errors.append(f"{where}: las instrucciones superan {MAX_INSTRUCCIONES_CHARS} caracteres")
        ficha = {}
        for key, label in FICHA_FIELDS:
            text = str((item.get("ficha") or {}).get(key) or "").strip()
            if len(text) > MAX_FICHA_FIELD_CHARS:
                errors.append(f"{where}: '{label}' supera {MAX_FICHA_FIELD_CHARS} caracteres")
            if text:
                ficha[key] = text
        role = {
            "id": rid,
            "nombre": nombre,
            "tipo": tipo,
            "despues_de": despues,
            "recibe": recibe,
            "entrega": entrega,
            "instrucciones": instrucciones,
            "ficha": ficha,
        }
        if tipo == "gate":
            try:
                ciclos = int(item.get("max_ciclos") or DEFAULT_CICLOS)
            except (TypeError, ValueError):
                ciclos = 0
            if not CICLOS_RANGE[0] <= ciclos <= CICLOS_RANGE[1]:
                errors.append(f"{where}: 'max_ciclos' debe estar entre {CICLOS_RANGE[0]} y {CICLOS_RANGE[1]}")
            role["max_ciclos"] = ciclos
            role["si_bloquea_vuelve_a"] = str(item.get("si_bloquea_vuelve_a") or "implement").strip().lower()
        clean.append(role)
        seen_ids.add(rid)
        seen_files.add(entrega)

    if errors:
        return None
    # Flechas de retorno: siempre hacia atrás y sin cruzarse (incluido el loop Review -> Implement).
    seq = order(clean)
    pos = {n: i for i, n in enumerate(seq)}
    arcs = [(pos["implement"], pos["review"])]
    for role in clean:
        if role["tipo"] != "gate":
            continue
        target = role["si_bloquea_vuelve_a"]
        if target not in pos or target == "deploy" or pos[target] >= pos[role["id"]]:
            errors.append(f"rol '{role['nombre']}': si bloquea, solo puede volver a un rol anterior a él")
            continue
        arcs.append((pos[target], pos[role["id"]]))
    if not errors and _crossing(arcs):
        errors.append(
            "dos flechas de retorno se cruzan (contando la de Review a Implement): "
            "un gate tiene que volver a un rol dentro del tramo del otro, o fuera de él"
        )
    return {"custom_roles": clean} if clean and not errors else None


# ------------------------------------------------------------------ rol efectivo


def build_role(cfg):
    """El rol que corre el grafo a partir de su configuración."""
    is_gate = cfg["tipo"] == "gate"
    recibe = cfg.get("recibe") or ["*"]
    recibe_text = "todos los artefactos anteriores" if "*" in recibe else ", ".join(recibe)
    gate_text = (
        "\n\nSos un GATE: tu primera línea tiene que ser exactamente 'REVIEW_GATE: PASA' o "
        "'REVIEW_GATE: BLOQUEA'. Bloqueá solo si lo que recibiste no cumple lo que te toca revisar, y "
        "explicá en tu documento qué hay que corregir y quién lo corrige: la cadena vuelve a ese rol "
        "con tu documento como indicación."
        if is_gate
        else ""
    )
    prompt = (
        f"Sos {cfg['nombre']}, un rol que este equipo agregó a su pipeline de software. Fase SDD: {cfg['nombre']}.\n"
        + CONSTITUTION_NOTE
        + f"\n\nRecibís: {recibe_text}. Tu entrega es el archivo {cfg['entrega']}."
        + (f"\n\nInstrucciones del equipo:\n{cfg['instrucciones']}" if cfg.get("instrucciones") else "")
        + gate_text
        + "\n\nNo reescribas los documentos ni el código de otros roles: tu trabajo es tu propio archivo. "
        "Si citás requisitos, componentes o tareas, usá sus IDs (RF-xx, CMP-xx, T-xx) sin inventar nuevos.\n\n"
        + ARCHIVE_PROTOCOL
        + "\n\nCerrá tu respuesta con una línea para el rol que sigue: qué le entregás."
        + _ficha_block(cfg.get("ficha") or {})
    )
    validate_spec = {"min_files": 1, "required_files": [cfg["entrega"]]}
    if is_gate:
        validate_spec["gate_line"] = True
    return {
        "id": cfg["id"],
        "node_id": cfg["id"],
        "name": cfg["nombre"],
        "sdd_phase": cfg["nombre"],
        "phase_label": f"{cfg['nombre']} — {'gate' if is_gate else 'rol'} del workspace",
        "validate": validate_spec,
        "system_prompt": prompt,
        "custom": True,
        "tipo": cfg["tipo"],
        "recibe": recibe,
        "entrega": cfg["entrega"],
        "despues_de": cfg["despues_de"],
        "max_ciclos": cfg.get("max_ciclos"),
        "si_bloquea_vuelve_a": cfg.get("si_bloquea_vuelve_a"),
    }


def custom_roles(ws_config):
    """Los roles personalizados de un workspace, ya construidos."""
    return [build_role(c) for c in (((ws_config or {}).get("pipeline") or {}).get("custom_roles") or [])]


def describe(custom, active_nodes=BUILTIN_NODES, include_deploy=True):
    """Las fases de la corrida en orden, para el dashboard (`run_start.pipeline`)."""
    by_id = {r["node_id"]: r for r in ROLES}
    by_id.update({c["node_id"]: c for c in custom})
    return [
        {"id": n, "name": by_id[n]["name"], "sdd": by_id[n]["sdd_phase"],
         "custom": bool(by_id[n].get("custom")), "tipo": by_id[n].get("tipo")}
        for n in run_order(custom, active_nodes, include_deploy)
    ]


def run_order(custom, active_nodes=BUILTIN_NODES, include_deploy=True):
    """`order` a partir de los roles ya construidos (`build_role`)."""
    nodes = order([{"id": c["id"], "despues_de": c["despues_de"]} for c in custom], active_nodes)
    return [n for n in nodes if include_deploy or n != "deploy"]
