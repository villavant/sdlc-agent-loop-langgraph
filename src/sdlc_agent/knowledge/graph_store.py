"""Grafo derivado del vault (networkx) + exportación a graph.json.

El grafo nunca se edita a mano: se reconstruye leyendo las páginas del vault.
Es barato (parsing de archivos locales), así que se recalcula completo en
lugar de mantenerlo incrementalmente.
"""

import json
import os

import networkx as nx

from sdlc_agent.knowledge.model import SECTIONS, VAULT_DIR
from sdlc_agent.knowledge.pages import iter_pages


def build(vault=None):
    g = nx.MultiDiGraph()
    pages = list(iter_pages(vault))
    known = {p["id"] for p in pages}
    for p in pages:
        g.add_node(
            p["id"],
            codigo=p["codigo"],
            tipo=p["tipo"],
            titulo=p["titulo"],
            definicion=p["definicion"],
            run=p["run"],
            estado=p["estado"],
            fuente=p["fuente"],
            path=p["path"],
        )
    for p in pages:
        for rel, dst in p["relaciones"]:
            if dst in known:
                g.add_edge(p["id"], dst, rel=rel)
    return g


def build_all(vault=None):
    """El vault global más el de cada workspace (`vault/projects/<id>/`), en
    un solo grafo. Los ids de nodo llevan el run_id, así que no chocan entre
    vaults; los conceptos hechos a mano que se repitan se funden en uno."""
    root = vault or VAULT_DIR
    graphs = [build(root)]
    projects = os.path.join(root, "projects")
    if os.path.isdir(projects):
        for name in sorted(os.listdir(projects)):
            path = os.path.join(projects, name)
            if os.path.isdir(path):
                graphs.append(build(path))
    return nx.compose_all(graphs)


def build_projects(project_ids):
    """Solo los vaults de esos workspaces, en un grafo (lo que ve un usuario
    que no es admin cuando pide el grafo sin elegir workspace)."""
    from sdlc_agent.knowledge.model import project_vault_dir

    graphs = [build(project_vault_dir(pid)) for pid in sorted(project_ids)]
    return nx.compose_all(graphs) if graphs else nx.MultiDiGraph()


def to_json(g, gaps=None):
    gaps = gaps or {}
    nodes = []
    for nid, d in g.nodes(data=True):
        nodes.append(
            {
                "id": nid,
                "codigo": d["codigo"],
                "tipo": d["tipo"],
                "titulo": d["titulo"],
                "definicion": d["definicion"],
                "run": d["run"],
                "estado": d["estado"],
                "gaps": gaps.get(nid, []),
            }
        )
    edges = [{"source": u, "target": v, "rel": d["rel"]} for u, v, d in g.edges(data=True)]
    return {"nodes": nodes, "edges": edges}


def dictionary(g, gaps=None):
    """Estructura para la vista Diccionario: secciones -> términos, cada uno
    con sus conexiones (salientes y entrantes) ya resueltas."""
    gaps = gaps or {}
    sections = []
    for type_, label in SECTIONS:
        terms = []
        for nid, d in g.nodes(data=True):
            if d["tipo"] != type_:
                continue
            outgoing = [
                {"id": v, "codigo": g.nodes[v]["codigo"], "rel": e["rel"]}
                for _, v, e in g.out_edges(nid, data=True)
            ]
            incoming = [
                {"id": u, "codigo": g.nodes[u]["codigo"], "rel": e["rel"]}
                for u, _, e in g.in_edges(nid, data=True)
            ]
            terms.append(
                {
                    "id": nid,
                    "codigo": d["codigo"],
                    "titulo": d["titulo"],
                    "definicion": d["definicion"],
                    "run": d["run"],
                    "estado": d["estado"],
                    "salientes": outgoing,
                    "entrantes": incoming,
                    "gaps": gaps.get(nid, []),
                }
            )
        terms.sort(key=lambda t: (t["run"], t["codigo"]))
        if terms:
            sections.append({"tipo": type_, "titulo": label, "terminos": terms})
    return sections


def write_graph_json(vault=None):
    from sdlc_agent.knowledge.lint import find_gaps

    g = build(vault)
    path = os.path.join(vault or VAULT_DIR, "graph.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(to_json(g, find_gaps(g)), f, ensure_ascii=False, indent=1)
    return path
