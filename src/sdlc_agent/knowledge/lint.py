"""Lint del grafo (estilo Karpathy): huecos de cobertura, huérfanos, enlaces rotos.

Determinístico y sin LLM. `find_gaps` devuelve {uid: [motivos]} para pintar
en rojo en la UI; `lint` arma el reporte legible del CLI.
"""

import sys

from sdlc_agent.knowledge import graph_store
from sdlc_agent.knowledge.model import VAULT_DIR
from sdlc_agent.knowledge.pages import iter_pages


def _preds(g, node, rel, tipo=None):
    return [
        u
        for u, _, d in g.in_edges(node, data=True)
        if d["rel"] == rel and (tipo is None or g.nodes[u]["tipo"] == tipo)
    ]


def find_gaps(g):
    gaps = {}

    def add(node, msg):
        gaps.setdefault(node, []).append(msg)

    for nid, d in g.nodes(data=True):
        # Sin IDs (corridas legado) no hay relaciones que auditar: marcar
        # "sin test" para todo sería ruido, no un hallazgo.
        traceable = d["estado"] == "con-ids"
        if d["tipo"] == "requisito" and traceable:
            if not _preds(g, nid, "cubre", "tarea"):
                add(nid, "sin tarea que lo cubra")
            if not _preds(g, nid, "verifica", "test") and not any(
                _preds(g, c, "verifica", "test") for c in _preds(g, nid, "criterio_de", "criterio")
            ):
                add(nid, "sin test que lo verifique")
        if d["tipo"] == "tarea" and traceable:
            if not any(g.nodes[v]["tipo"] == "requisito" for _, v, e in g.out_edges(nid, data=True) if e["rel"] == "cubre"):
                add(nid, "no cubre ningún requisito")
        if d["tipo"] == "hallazgo" and traceable:
            if g.out_degree(nid) == 0:
                add(nid, "no indica qué afecta")
    return gaps


def lint(vault=None):
    vault = vault or VAULT_DIR
    g = graph_store.build(vault)
    gaps = find_gaps(g)
    report = {"gaps": gaps, "broken_links": [], "duplicate_ids": [], "orphans": []}

    known = set(g.nodes)
    seen = {}
    for p in iter_pages(vault):
        if p["id"] in seen:
            report["duplicate_ids"].append((p["id"], p["path"], seen[p["id"]]))
        seen[p["id"]] = p["path"]
        for rel, dst in p["relaciones"]:
            if dst not in known:
                report["broken_links"].append((p["id"], rel, dst))
    report["orphans"] = [
        n
        for n in g.nodes
        if g.degree(n) == 0
        and g.nodes[n]["tipo"] not in ("concepto", "modulo")
        # en corridas legado (sin IDs) no hay enlaces que esperar
        and g.nodes[n]["estado"] not in ("legado", "sin-extraccion")
    ]
    report["legacy_nodes"] = sum(1 for _, d in g.nodes(data=True) if d["estado"] == "legado")
    return g, report


def main(argv=None):
    g, r = lint()
    print(f"nodos: {g.number_of_nodes()}  aristas: {g.number_of_edges()}")
    print(f"huecos de cobertura: {sum(len(v) for v in r['gaps'].values())} en {len(r['gaps'])} nodos")
    for nid, msgs in sorted(r["gaps"].items()):
        for m in msgs:
            print(f"  ! {g.nodes[nid]['codigo']:<10} {nid}: {m}")
    for item in r["broken_links"]:
        print(f"  ✗ enlace roto: {item}")
    for item in r["duplicate_ids"]:
        print(f"  ✗ ID duplicado: {item}")
    for n in r["orphans"]:
        print(f"  ? huérfano: {n}")
    if r.get("legacy_nodes"):
        print(f"  i {r['legacy_nodes']} nodos de corridas sin IDs (legado): estructura sin relaciones entre fases")
    problems = len(r["broken_links"]) + len(r["duplicate_ids"])
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
