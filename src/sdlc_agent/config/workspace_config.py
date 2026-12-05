"""Configuración propia de un workspace: lo que cada grupo decide para su
equipo de agentes sin tocar código.

    {
      "stack": "api-python",                           # perfil de constitutions/*.md, fijado en la 1.ª corrida
      "constitution": "markdown",                      # reemplaza al perfil de constitutions/*.md
      "roles": {"developer": {"objetivo", "puede", "no_puede", "listo"}},
      "loop": {"max_review_cycles", "max_validation_retries", "context_budget", "human_on_block", "require_approval"},
      "guardrails": [{"nombre", "etapa", "tipo", "patron", "accion"}],   # ver guardrails/custom.py
      "llm": {"provider", "model", "api_key"},
      "skills": {"disabled": ["stack/skill"], "custom": [{"nombre", "roles", "resumen", "cuerpo"}]},
      "cerebro": {"perfil": "p2p"},                    # perfil del Cerebro CIX (ver cerebro_mcp.py)
      "pipeline": {"custom_roles": [...]}              # roles personalizados (ver pipeline.py)
    }

Todas las secciones son opcionales: lo que falta usa el comportamiento
global de siempre. Se guarda como JSON en `projects.config` (`app/db.py`).

La API key del LLM se guarda en esa base local (`data/`, fuera de git) y
nunca se devuelve: `public()` es la única forma de exponer una config.

Sin dependencias de LangChain, para que el modo replay siga arrancando sin
esos paquetes.
"""

import re

from sdlc_agent.guardrails.custom import validate_rules
from sdlc_agent.core.roles import FICHA_FIELDS, ROLES

SECTIONS = ("stack", "constitution", "roles", "loop", "guardrails", "llm", "skills", "cerebro", "pipeline")
_PERFIL_RE = re.compile(r"^[a-z0-9_-]{1,40}$")
_STACK_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
PROVIDERS = ("openai", "anthropic", "groq", "google_genai", "ollama", "claude_code", "copilot", "azure_foundry")

# Topes pensados para el límite de tokens por minuto de los tiers gratuitos:
# todo lo que se escribe acá viaja en el contexto de cada fase.
MAX_CONSTITUTION_CHARS = 4000
MAX_FICHA_FIELD_CHARS = 400
LOOP_RANGES = {"max_review_cycles": (1, 3), "max_validation_retries": (0, 2), "context_budget": (1000, 1000000)}
LOOP_FLAGS = ("human_on_block", "require_approval")

# Skills propios: viajan en el contexto de las fases de sus roles.
MAX_SKILLS = 8
MAX_SKILL_NAME_CHARS = 80
MAX_SKILL_SUMMARY_CHARS = 300
MAX_SKILL_BODY_CHARS = 4000
_DISABLED_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}/[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")

_ROLE_IDS = {r["id"] for r in ROLES}
_FICHA_KEYS = {key for key, _ in FICHA_FIELDS}


def _validate_roles(value, errors):
    if not isinstance(value, dict):
        errors.append("'roles' debe ser un objeto {rol: ficha}")
        return {}
    out = {}
    for role_id, ficha in value.items():
        if role_id not in _ROLE_IDS:
            errors.append(f"rol desconocido: '{role_id}'")
            continue
        if not isinstance(ficha, dict):
            errors.append(f"la ficha de '{role_id}' debe ser un objeto")
            continue
        clean = {}
        for key in _FICHA_KEYS:
            text = str(ficha.get(key) or "").strip()
            if len(text) > MAX_FICHA_FIELD_CHARS:
                errors.append(f"ficha de '{role_id}': '{key}' supera {MAX_FICHA_FIELD_CHARS} caracteres")
            elif text:
                clean[key] = text
        if clean:
            out[role_id] = clean
    return out


def _validate_loop(value, errors):
    if not isinstance(value, dict):
        errors.append("'loop' debe ser un objeto")
        return {}
    out = {}
    for key, (low, high) in LOOP_RANGES.items():
        if value.get(key) is None:
            continue
        try:
            number = int(value[key])
        except (TypeError, ValueError):
            errors.append(f"loop.{key} debe ser un número entre {low} y {high}")
            continue
        if not low <= number <= high:
            errors.append(f"loop.{key} debe estar entre {low} y {high}")
            continue
        out[key] = number
    for key in LOOP_FLAGS:
        if value.get(key) is not None:
            if not isinstance(value[key], bool):
                errors.append(f"loop.{key} debe ser true o false")
                continue
            out[key] = value[key]
    return out


def _validate_llm(value, errors):
    if not isinstance(value, dict):
        errors.append("'llm' debe ser un objeto")
        return {}
    provider = str(value.get("provider") or "").strip().lower()
    model = str(value.get("model") or "").strip()
    if provider not in PROVIDERS:
        errors.append(f"llm.provider debe ser uno de: {', '.join(PROVIDERS)}")
    if not model:
        errors.append("falta llm.model")
    out = {"provider": provider, "model": model}
    api_key = str(value.get("api_key") or "").strip()
    if api_key:
        out["api_key"] = api_key
    return out


def _validate_skills(value, errors):
    """`{"disabled": ["stack/skill"], "custom": [{nombre, roles, resumen, cuerpo}]}`;
    a cada skill propio se le asigna un id estable `propio-<nombre>`."""
    if not isinstance(value, dict):
        errors.append("'skills' debe ser un objeto {disabled, custom}")
        return {}
    out = {}
    disabled = value.get("disabled") or []
    if not isinstance(disabled, list) or any(not isinstance(d, str) or not _DISABLED_RE.match(d) for d in disabled):
        errors.append("skills.disabled debe ser una lista de ids con formato 'stack/skill'")
    elif disabled:
        out["disabled"] = sorted(set(disabled))

    custom = value.get("custom") or []
    if not isinstance(custom, list):
        errors.append("skills.custom debe ser una lista")
        return out
    if len(custom) > MAX_SKILLS:
        errors.append(f"un workspace admite hasta {MAX_SKILLS} skills propios")
        return out
    clean, seen = [], set()
    for i, item in enumerate(custom, 1):
        if not isinstance(item, dict):
            errors.append(f"skill propio {i}: debe ser un objeto")
            continue
        name = str(item.get("nombre") or "").strip()
        body = str(item.get("cuerpo") or "").strip()
        summary = str(item.get("resumen") or "").strip()
        roles = item["roles"] if "roles" in item else ["developer"]
        label = f"skill propio {i}"
        if not name:
            errors.append(f"{label}: falta el nombre")
        elif len(name) > MAX_SKILL_NAME_CHARS:
            errors.append(f"{label}: el nombre supera {MAX_SKILL_NAME_CHARS} caracteres")
        elif not body:
            errors.append(f"{label} ('{name}'): falta el contenido")
        elif len(body) > MAX_SKILL_BODY_CHARS:
            errors.append(f"{label} ('{name}'): el contenido supera {MAX_SKILL_BODY_CHARS} caracteres")
        elif len(summary) > MAX_SKILL_SUMMARY_CHARS:
            errors.append(f"{label} ('{name}'): el resumen supera {MAX_SKILL_SUMMARY_CHARS} caracteres")
        elif not isinstance(roles, list) or not roles or any(r not in _ROLE_IDS for r in roles):
            errors.append(f"{label} ('{name}'): 'roles' debe ser una lista de roles válidos")
        else:
            base = "propio-" + (re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "skill")
            sid, n = base, 2
            while sid in seen:
                sid, n = f"{base}-{n}", n + 1
            seen.add(sid)
            clean.append(
                {
                    "id": sid,
                    "nombre": name,
                    "roles": list(dict.fromkeys(roles)),
                    "resumen": summary or " ".join(body.split())[:150],
                    "cuerpo": body,
                }
            )
    if clean:
        out["custom"] = clean
    return out


def validate(patch):
    """Valida un cambio parcial de config. Devuelve `(limpio, errores)`; en
    `limpio`, una sección en `None` significa "volver al comportamiento global"."""
    if not isinstance(patch, dict):
        return {}, ["'config' debe ser un objeto"]
    clean, errors = {}, []
    for key in patch:
        if key not in SECTIONS:
            errors.append(f"sección desconocida: '{key}'")
    for key in SECTIONS:
        if key not in patch:
            continue
        value = patch[key]
        if value is None or value == "" or value == {} or value == []:
            clean[key] = None
        elif key == "stack":
            if not isinstance(value, str) or not _STACK_RE.match(value):
                errors.append("'stack' debe ser el id de un perfil de constitutions/ (ej. 'api-python')")
            else:
                clean[key] = value
        elif key == "constitution":
            text = str(value).strip()
            if len(text) > MAX_CONSTITUTION_CHARS:
                errors.append(f"la Constitution supera {MAX_CONSTITUTION_CHARS} caracteres")
            clean[key] = text or None
        elif key == "roles":
            clean[key] = _validate_roles(value, errors) or None
        elif key == "loop":
            clean[key] = _validate_loop(value, errors) or None
        elif key == "guardrails":
            rules, rule_errors = validate_rules(value)
            errors.extend(rule_errors)
            clean[key] = rules or None
        elif key == "llm":
            clean[key] = _validate_llm(value, errors)
        elif key == "skills":
            clean[key] = _validate_skills(value, errors) or None
        elif key == "pipeline":
            from sdlc_agent.core import pipeline

            clean[key] = pipeline.validate(value, errors)
        elif key == "cerebro":
            perfil = str((value or {}).get("perfil") or "").strip().lower() if isinstance(value, dict) else ""
            if not isinstance(value, dict) or (perfil and not _PERFIL_RE.match(perfil)):
                errors.append("'cerebro' debe ser {\"perfil\": \"p2p\"} (minúsculas, números, - o _)")
            else:
                clean[key] = {"perfil": perfil} if perfil else None
    return clean, errors


def merge(current, clean_patch):
    """Aplica un cambio ya validado sobre la config actual. Cada sección se
    reemplaza entera; la API key se conserva si el cambio no trae una nueva
    y el proveedor no cambió."""
    out = dict(current or {})
    for key, value in clean_patch.items():
        if value is None:
            out.pop(key, None)
            continue
        if key == "llm" and "api_key" not in value:
            previous = out.get("llm") or {}
            if previous.get("api_key") and previous.get("provider") == value.get("provider"):
                value = {**value, "api_key": previous["api_key"]}
        out[key] = value
    return out


def public(config):
    """La config tal como puede salir por la API: sin la API key."""
    out = {k: v for k, v in (config or {}).items() if k in SECTIONS}
    llm = out.get("llm")
    if llm:
        key = llm.get("api_key") or ""
        out["llm"] = {
            "provider": llm.get("provider"),
            "model": llm.get("model"),
            "key_present": bool(key),
            "key_hint": key[-4:] if len(key) >= 12 else "",
        }
    return out


def workspace_llm(config):
    """La sección `llm` si está completa (proveedor y modelo), o `None`."""
    llm = (config or {}).get("llm") or {}
    return llm if llm.get("provider") and llm.get("model") else None
