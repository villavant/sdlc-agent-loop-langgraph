"""API del grafo de conocimiento: diccionario, grafo y páginas del vault.

Todo se deriva de leer el vault en cada request (unas pocas decenas de
archivos markdown): no hay caché que invalidar ni base aparte que mantener.
"""

import os

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from sdlc_agent.api import access
from sdlc_agent.knowledge.model import SECTIONS
from sdlc_agent.storage.db import DB_PATH

router = APIRouter()

# `networkx` se importa recién al pedir el grafo: el servidor (y el modo
# replay) tienen que arrancar aunque esa dependencia no esté instalada.
_MISSING = JSONResponse(
    {"error": "falta la dependencia 'networkx' (pip install -r requirements.txt)"}, status_code=503
)


class _Denied(Exception):
    def __init__(self, response):
        self.response = response


def _load(request, project_id=None):
    from sdlc_agent.knowledge import graph_store, lint
    from sdlc_agent.knowledge.model import project_vault_dir

    if project_id:
        if denied := access.check_project_id(request, project_id, DB_PATH):
            raise _Denied(denied)
        g = graph_store.build(project_vault_dir(project_id))
    else:
        # Sin workspace: el vault global y el de todos los workspaces juntos;
        # con Easy Auth, si no es admin, solo sus workspaces.
        visible = access.visible_project_ids(request, DB_PATH)
        g = graph_store.build_all() if visible is None else graph_store.build_projects(visible)
    return g, lint.find_gaps(g)


@router.get("/knowledge/dictionary")
def dictionary(request: Request, project_id: str | None = None):
    try:
        g, gaps = _load(request, project_id)
    except ImportError:
        return _MISSING
    except _Denied as denied:
        return denied.response
    from sdlc_agent.knowledge import graph_store

    runs = sorted({d["run"] for _, d in g.nodes(data=True) if d["tipo"] == "corrida"}, reverse=True)
    return {
        "sections": graph_store.dictionary(g, gaps),
        "runs": runs,
        "totals": {"nodes": g.number_of_nodes(), "edges": g.number_of_edges(), "gaps": sum(len(v) for v in gaps.values())},
        "type_labels": {t: label for t, label in SECTIONS},
    }


@router.get("/knowledge/graph")
def graph(request: Request, project_id: str | None = None):
    try:
        g, gaps = _load(request, project_id)
    except ImportError:
        return _MISSING
    except _Denied as denied:
        return denied.response
    from sdlc_agent.knowledge import graph_store

    return graph_store.to_json(g, gaps)


@router.get("/knowledge/page/{node_id}")
def page(node_id: str, request: Request, project_id: str | None = None):
    try:
        g, _ = _load(request, project_id)
    except ImportError:
        return _MISSING
    except _Denied as denied:
        return denied.response
    if node_id not in g:
        return JSONResponse({"error": "nodo no encontrado"}, status_code=404)
    path = g.nodes[node_id]["path"]  # ruta conocida del vault, nunca derivada del request
    with open(path, encoding="utf-8") as f:
        return {"id": node_id, "markdown": f.read(), "file": os.path.relpath(path, os.path.dirname(os.path.dirname(path)))}
