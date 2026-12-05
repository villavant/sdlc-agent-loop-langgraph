"""1 workspace = 1 producto: la segunda corrida de un workspace itera sobre el
código de la primera (lo recibe el Developer, los tests corren sobre todo,
la carpeta de la corrida tiene el producto completo) y el grafo enlaza la
iteración con su versión anterior."""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sdlc_agent.core import orchestrator  # noqa: E402
from sdlc_agent.storage.db import create_project, init_db  # noqa: E402
from sdlc_agent.core.events import Hub  # noqa: E402
from evals.test_pipeline_e2e import IMPL_OK, FakeLLM, _script, env  # noqa: E402,F401
from sdlc_agent.knowledge import graph_store  # noqa: E402
from sdlc_agent.knowledge import model as kg_model  # noqa: E402
from sdlc_agent.storage import db as _storage_db  # noqa: E402

IMPL_V2 = (
    "ARCHIVO: hello/farewell.py\ndef bye(name):\n    return f'chau {name}'\n===FIN ARCHIVO===\n"
    "ARCHIVO: hello/test_farewell.py\nfrom hello.farewell import bye\nfrom hello.greeter import greet\n\n"
    "# Verifica: RF-01, T-01\ndef test_both():\n    assert bye('a') == 'chau a' and greet('a') == 'hola a'\n===FIN ARCHIVO===\nListo, QA."
)


def _run(env, llm, pid, requirement):
    env.patch.setattr(orchestrator, "get_llm", lambda role_id=None, workspace_llm=None: llm)
    run_id = orchestrator.run_live(requirement, Hub(), base_dir=str(env.tmp), project_id=pid)
    conn = _storage_db.connect(env.db)
    rows = conn.execute("SELECT type, payload FROM events WHERE run_id=? ORDER BY seq", (run_id,)).fetchall()
    conn.close()
    return run_id, rows


def test_second_run_iterates_on_the_first(env):  # noqa: F811
    env.patch.setattr(kg_model, "VAULT_DIR", env.vault)
    init_db(env.db)
    create_project("grupo-x", "Grupo X", ["product_owner", "architect", "tech_lead", "developer", "qa_security"], db_path=env.db)

    first, rows1 = _run(env, FakeLLM(_script([IMPL_OK])), "grupo-x", "Un saludador")
    assert "iteration_base" not in [t for t, _ in rows1]

    llm = FakeLLM(_script([IMPL_V2]))
    second, rows2 = _run(env, llm, "grupo-x", "Agregá una despedida")
    types_ = [t for t, _ in rows2]
    assert "run_complete" in types_
    base = json.loads(next(p for t, p in rows2 if t == "iteration_base"))
    assert base["base_run_id"] == first and "hello/greeter.py" in base["files"]

    # el Developer vio el código heredado y entregó solo lo nuevo
    dev_context = next(h for role, h in llm.seen if role == "Implement")
    assert "Código actual del producto" in dev_context and "def greet" in dev_context
    # los tests del sandbox corrieron sobre el producto completo (importan greeter)
    tools = [json.loads(p) for t, p in rows2 if t == "tool_call"]
    assert any(t["tool"] == "run_tests" and t["passed"] is True for t in tools)
    # la carpeta de la corrida tiene el producto completo
    out = env.tmp / "artifacts" / second
    assert (out / "hello" / "greeter.py").is_file() and (out / "hello" / "farewell.py").is_file()

    # el grafo enlaza la iteración con la corrida anterior
    g = graph_store.build(kg_model.project_vault_dir("grupo-x"))
    rels = {(d["rel"], v) for u, v, d in g.edges(data=True) if u.startswith(second[:15])}
    assert ("itera_sobre", f"{first[:15]}-RUN") in rels
    assert ("evoluciona_de", f"{first[:15]}-RF-01") in rels
