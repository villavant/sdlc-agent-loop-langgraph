"""Consultas sobre el grafo: vecindario de un nodo e impacto de un cambio."""

from sdlc_agent.knowledge import graph_store


def resolve(g, ref):
    """Acepta el uid exacto, o un código (`RF-01`) si es único en el grafo."""
    if ref in g:
        return ref
    matches = [n for n, d in g.nodes(data=True) if d["codigo"] == ref]
    return matches[0] if len(matches) == 1 else None


def subgraph(g, ref, depth=1):
    """Nodo + vecinos hasta `depth` saltos, en ambas direcciones."""
    root = resolve(g, ref)
    if root is None:
        return None
    seen = {root}
    frontier = {root}
    for _ in range(depth):
        nxt = set()
        for n in frontier:
            nxt |= {v for _, v in g.out_edges(n)} | {u for u, _ in g.in_edges(n)}
        frontier = nxt - seen
        seen |= nxt
    return g.subgraph(seen).copy()


def impact(g, ref):
    """Todo lo que depende de `ref` (transitivo): si cambia RF-02, qué
    componentes, tareas, tests y hallazgos hay que revisar."""
    root = resolve(g, ref)
    if root is None:
        return None
    out, stack = {}, [root]
    while stack:
        n = stack.pop()
        for u, _, d in g.in_edges(n, data=True):
            if u not in out and u != root:
                out[u] = d["rel"]
                stack.append(u)
    return out


def describe(g, ref):
    """Texto compacto de un nodo y sus conexiones directas — lo que el tool
    `query_graph` le devuelve a un agente en lugar de documentos completos."""
    root = resolve(g, ref)
    if root is None:
        return f"No existe un nodo '{ref}'."
    d = g.nodes[root]
    lines = [f"{d['codigo']} ({d['tipo']}): {d['titulo']}", d["definicion"]]
    for _, v, e in g.out_edges(root, data=True):
        lines.append(f"- {e['rel']} → {g.nodes[v]['codigo']}: {g.nodes[v]['titulo']}")
    for u, _, e in g.in_edges(root, data=True):
        lines.append(f"- ← {g.nodes[u]['codigo']} ({e['rel']}): {g.nodes[u]['titulo']}")
    return "\n".join(lines)


def load(vault=None):
    return graph_store.build(vault)


_PROJECT_SUMMARY_TYPES = {"requisito", "componente", "decision"}


def last_requirement_number(g):
    """Mayor N entre los `RF-N` ya definidos en el grafo (0 si no hay)."""
    nums = [
        int(d["codigo"].split("-", 1)[1])
        for _, d in g.nodes(data=True)
        if d["tipo"] == "requisito" and d["codigo"].startswith("RF-") and d["codigo"][3:].isdigit()
    ]
    return max(nums, default=0)


def project_summary(g, max_runs=5, max_items_per_run=6):
    """Resumen compacto de las corridas previas de un workspace, para
    inyectar como contexto al arrancar una corrida nueva del mismo proyecto
    (ver `_build_context` en `graph.py`). Agrupa requisitos/componentes/
    decisiones por corrida y toma las `max_runs` más recientes — los
    run_id están prefijados con timestamp, así que ordenan cronológicamente
    como strings. Devuelve "" si el grafo todavía no tiene nodos (primera
    corrida del proyecto)."""
    by_run = {}
    for _, d in g.nodes(data=True):
        if d["tipo"] not in _PROJECT_SUMMARY_TYPES:
            continue
        by_run.setdefault(d["run"], []).append(d)
    if not by_run:
        return ""

    lines = []
    for run in sorted(by_run, reverse=True)[:max_runs]:
        items = sorted(by_run[run], key=lambda d: d["codigo"])[:max_items_per_run]
        bullets = "; ".join(f"{d['codigo']} — {d['titulo']}" for d in items)
        lines.append(f"Corrida {run}: {bullets}")
    return "\n".join(lines)
