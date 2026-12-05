"""Parsing determinístico de los artefactos de una corrida a entidades.

Cero LLM: todo sale de los IDs estables que los agentes emiten (RF-01, CA-01.1,
CMP-01, ADR-001, T-01, H-01) y de los comentarios `# Verifica:` de los tests.
Para corridas anteriores a los IDs (`estado: legado`) hay un fallback que
numera las historias y tareas por posición; ahí solo se recupera estructura,
no relaciones entre fases (eso es trabajo del extractor LLM opcional).
"""

import os
import re

from sdlc_agent.knowledge.model import (
    HOME_DOC,
    TYPE_BY_PREFIX,
    Entity,
    relation_for,
    run_key,
)

ID_RE = re.compile(r"\b(RF|CA|CMP|ADR|T|H)-(\d+(?:\.\d+)?)\b")
DEF_RE = re.compile(
    r"^[\s>|*#\-\d.)]*\**\s*(?P<id>(?:RF|CA|CMP|ADR|T|H)-\d+(?:\.\d+)?)\**\s*(?:[—–:\-|]\s*)?(?P<title>.*)$"
)
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s")
_VERIFICA_RE = re.compile(r"#\s*Verifica:\s*(.*)")
_TEST_DEF_RE = re.compile(r"^\s*def\s+(test_\w+)\s*\(")
_CLEAN_RE = re.compile(r"[*`]+")


def _clean(text):
    return _CLEAN_RE.sub("", text).strip(" |-—–:·_")


def _trim(text, n=220):
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _prefix(code):
    return code.split("-", 1)[0]


def _norm(match):
    return f"{match.group(1)}-{match.group(2)}"


def _blocks(text, home_prefixes, doc_name):
    """Recorre un documento y devuelve (definiciones, referencias_por_linea).

    definiciones: {code: {"title": str, "block": str}} para IDs cuyo hogar es
    este documento. Un bloque va desde la línea de definición hasta la
    siguiente definición o encabezado.
    referencias: lista de (código_cabeza, [otros códigos]) para líneas que
    empiezan con un ID cuyo hogar es OTRO documento (p. ej. filas de la tabla
    de trazabilidad de QA_SECURITY.md).
    """
    defs, refs = {}, []
    current = None
    for line in text.splitlines():
        m = DEF_RE.match(line)
        if m:
            code = m.group("id")
            if _prefix(code) in home_prefixes:
                if code not in defs:
                    defs[code] = {"title": _clean(m.group("title")), "lines": [line]}
                current = code
                continue
            others = [_norm(x) for x in ID_RE.finditer(line)]
            head = others[0] if others else None
            if head:
                refs.append((head, [c for c in others[1:] if c != head]))
            current = None
            continue
        if _HEADING_RE.match(line):
            current = None
            continue
        if current:
            defs[current]["lines"].append(line)
    for code, d in defs.items():
        block = "\n".join(d["lines"])
        d["block"] = block
        if not d["title"]:
            for extra in d["lines"][1:]:
                if extra.strip():
                    d["title"] = _clean(extra)
                    break
    return defs, refs


def _legacy_requirements(text):
    """Fallback sin IDs: historias numeradas bajo 'Historias de usuario'."""
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if re.search(r"historias de usuario", l, re.I)), None)
    if start is None:
        return {}, {}
    stories, criteria = {}, {}
    n = 0
    in_criteria = False
    crit_indent = None
    for line in lines[start + 1 :]:
        if line.strip() and not line.startswith((" ", "\t")) and not re.match(r"^\d+\.\s", line) and not line.lstrip().startswith(("-", "*")):
            break  # empezó otra sección (Alcance…)
        m = re.match(r"^\s*(\d+)\.\s+(.*)", line)
        if m:
            n += 1
            stories[f"RF-{n:02d}"] = _clean(m.group(2))
            in_criteria, crit_indent, k = False, None, 0
            continue
        if n == 0:
            continue
        if re.search(r"criterios de aceptaci", line, re.I):
            in_criteria, crit_indent, k = True, None, 0
            continue
        b = re.match(r"^(\s*)[-*]\s+(.*)", line)
        if in_criteria and b:
            indent = len(b.group(1))
            if crit_indent is None:
                crit_indent = indent
            if indent == crit_indent:
                k += 1
                criteria[f"CA-{n:02d}.{k}"] = _clean(b.group(2))
    return stories, criteria


def _legacy_tasks(text):
    tasks = {}
    for line in text.splitlines():
        m = re.match(r"^(\d+)\.\s+(.*)", line)
        if m:
            tasks[f"T-{int(m.group(1)):02d}"] = _clean(m.group(2))
    return tasks


def _tests(path, text, scope):
    """Devuelve [(func, [códigos verificados])] para un archivo de tests."""
    lines = text.splitlines()
    defs = [(i, _TEST_DEF_RE.match(l).group(1)) for i, l in enumerate(lines) if _TEST_DEF_RE.match(l)]
    verifies = {name: set() for _, name in defs}
    for i, line in enumerate(lines):
        m = _VERIFICA_RE.search(line)
        if not m or not defs:
            continue
        codes = {_norm(x) for x in ID_RE.finditer(m.group(1))}
        # ¿el comentario está justo antes de un def test_ (solo líneas en blanco,
        # comentarios o decoradores en el medio)? entonces es de ese test.
        target = None
        for j, name in defs:
            if j > i and all(
                (not lines[k].strip()) or lines[k].lstrip().startswith(("#", "@"))
                for k in range(i + 1, j)
            ):
                target = name
                break
        if target is None:
            before = [name for j, name in defs if j < i]
            target = before[-1] if before else None
        if target:
            verifies[target] |= codes
    return [(name, sorted(verifies[name])) for _, name in defs]


def parse_run(run_id, artifacts_dir, requirement=None, source_prefix=None, base_run_id=None):
    """Lee `artifacts_dir` y devuelve `{uid: Entity}` para toda la corrida.
    Con `base_run_id` (iteración sobre otra corrida del workspace), la
    corrida y cada requisito se enlazan con su versión anterior: así el
    grafo muestra cómo evoluciona el producto en vez de islas sueltas."""
    scope = run_key(run_id)
    source_prefix = source_prefix or f"artifacts/{run_id}"
    ents = {}

    def uid_of(code):
        return f"{scope}-{code}"

    def make(code, type_, title, source, definition=None, estado="con-ids"):
        e = Entity(
            uid=uid_of(code),
            code=code,
            type=type_,
            title=_trim(title or code, 140),
            definition=_trim(definition or title or code),
            scope=scope,
            run=run_id,
            source=f"{source_prefix}/{source}",
            estado=estado,
        )
        ents[e.uid] = e
        return e

    docs = {}
    for name in ("REQUIREMENTS.md", "ARCHITECTURE.md", "TASKS.md", "QA_SECURITY.md"):
        p = os.path.join(artifacts_dir, name)
        if os.path.isfile(p):
            with open(p, encoding="utf-8", errors="replace") as f:
                docs[name] = f.read()

    has_ids = bool(ID_RE.search(docs.get("REQUIREMENTS.md", "")))
    estado = "con-ids" if has_ids else "legado"

    # -- corrida
    if requirement is None:
        m = re.search(r"objetivo[^\n]*\n+[-*\s]*(.+)", docs.get("REQUIREMENTS.md", ""), re.I)
        requirement = m.group(1) if m else run_id
    run_ent = make("RUN", "corrida", requirement, "", definition=requirement, estado=estado)
    run_ent.code = scope
    run_ent.source = source_prefix

    pending_refs = []  # (uid_origen_code, [codes], doc)

    for doc_name, text in docs.items():
        prefixes = {p for p, home in HOME_DOC.items() if home == doc_name}
        defs, refs = _blocks(text, prefixes, doc_name)
        for code, d in defs.items():
            type_ = TYPE_BY_PREFIX[_prefix(code)]
            make(code, type_, d["title"], doc_name, estado=estado)
            others = [_norm(x) for x in ID_RE.finditer(d["block"])]
            pending_refs.append((code, [c for c in others if c != code]))
        for head, others in refs:
            pending_refs.append((head, others))

    # -- fallback legado
    if not has_ids and docs.get("REQUIREMENTS.md"):
        stories, criteria = _legacy_requirements(docs["REQUIREMENTS.md"])
        for code, title in stories.items():
            make(code, "requisito", title, "REQUIREMENTS.md", estado="legado")
        for code, title in criteria.items():
            make(code, "criterio", title, "REQUIREMENTS.md", estado="legado")
    if not ID_RE.search(docs.get("TASKS.md", "")) and docs.get("TASKS.md"):
        for code, title in _legacy_tasks(docs["TASKS.md"]).items():
            make(code, "tarea", title, "TASKS.md", estado="legado")

    # -- ADR-xxx.md sueltos
    for fname in sorted(os.listdir(artifacts_dir)) if os.path.isdir(artifacts_dir) else []:
        m = re.match(r"^(ADR-\d+)\.md$", fname)
        if m and uid_of(m.group(1)) not in ents:
            with open(os.path.join(artifacts_dir, fname), encoding="utf-8", errors="replace") as f:
                body = f.read()
            first = next((l for l in body.splitlines() if l.strip()), m.group(1))
            make(m.group(1), "decision", _clean(re.sub(r"^#+\s*", "", first)), fname, estado=estado)
            others = [_norm(x) for x in ID_RE.finditer(body)]
            pending_refs.append((m.group(1), [c for c in others if c != m.group(1)]))

    # -- tests
    for root, _, files in os.walk(artifacts_dir):
        for fname in sorted(files):
            if not (fname.startswith("test_") or fname.endswith("_test.py")) or not fname.endswith(".py"):
                continue
            rel = os.path.relpath(os.path.join(root, fname), artifacts_dir)
            with open(os.path.join(root, fname), encoding="utf-8", errors="replace") as f:
                body = f.read()
            stem = os.path.splitext(fname)[0]
            for func, codes in _tests(rel, body, scope):
                code = f"test-{stem}-{func}"
                t = make(
                    code,
                    "test",
                    f"{func} ({rel})",
                    rel,
                    definition=f"Test automatizado `{func}` en `{rel}`.",
                    estado=estado,
                )
                pending_refs.append((code, codes))

    # -- resolver referencias a aristas
    def resolve(code):
        return ents.get(uid_of(code))

    for head_code, others in pending_refs:
        head = resolve(head_code)
        if head is None:
            continue
        for oc in others:
            other = resolve(oc)
            if other is None:
                continue
            rel = relation_for(head.type, other.type)
            if rel is None:
                continue
            head_is_src, name = rel
            (head if head_is_src else other).add_edge(name, (other if head_is_src else head).uid)

    # -- CA-xx.y siempre pertenece a RF-xx (convención numérica)
    for e in list(ents.values()):
        if e.type == "criterio":
            rf = resolve("RF-" + e.code.split("-", 1)[1].split(".")[0])
            if rf:
                e.add_edge("criterio_de", rf.uid)

    # -- la corrida requiere sus RF
    for e in ents.values():
        if e.type == "requisito":
            run_ent.add_edge("requiere", e.uid)

    # -- iteración: enlace con la versión anterior (el grafo lo resuelve si
    # el nodo existe en el mismo vault; si no, el borde se descarta)
    if base_run_id:
        base_scope = run_key(base_run_id)
        run_ent.add_edge("itera_sobre", f"{base_scope}-RUN")
        for e in list(ents.values()):
            if e.type in ("requisito", "componente"):
                e.add_edge("evoluciona_de", f"{base_scope}-{e.code}")

    return ents
