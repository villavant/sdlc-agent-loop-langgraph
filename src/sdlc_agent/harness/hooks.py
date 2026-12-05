"""Hooks: funciones que corren antes (`pre_tool`) o después (`post_tool`) de
cada llamada a una herramienta.

Un `pre_tool` puede vetar la llamada lanzando `HookVeto`. Los `post_tool`
solo observan (no pueden cambiar el resultado), pensados para métricas y
auditoría.
"""

from sdlc_agent.guardrails import check_artifacts


class HookVeto(Exception):
    pass


class HookRegistry:
    def __init__(self):
        self.pre_tool = []
        self.post_tool = []

    def on_pre_tool(self, fn):
        self.pre_tool.append(fn)
        return fn

    def on_post_tool(self, fn):
        self.post_tool.append(fn)
        return fn


def secrets_guard(role_id, tool, args):
    """Defensa en profundidad: aunque el riel de salida ya revisó el
    artefacto en la fase, se vuelve a revisar justo antes de escribirlo (o
    de publicarlo en GitHub)."""
    if tool == "write_file":
        docs = [(args["path"], args.get("content", ""), "doc")]
    elif tool == "publish_repo":
        docs = [(path, content, "doc") for path, content in (args.get("files") or {}).items()]
    else:
        return
    _, findings = check_artifacts(docs)
    blocking = [f for f in findings if f.action == "block"]
    if blocking:
        raise HookVeto("; ".join(f.as_reason() for f in blocking))


def default_hooks():
    reg = HookRegistry()
    reg.on_pre_tool(secrets_guard)
    return reg
