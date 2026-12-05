"""Gateway de herramientas: TODA herramienta de un agente pasa por aquí.

Aplica, en orden: permiso del rol -> validación de argumentos -> hooks
`pre_tool` -> ejecución -> hooks `post_tool`, y emite eventos para que el
dashboard y las trazas muestren qué se hizo y qué se denegó:
  - `tool_call`          (ok o con error)
  - `permission_denied`  (política o veto de un hook)
"""

import os
import time

from sdlc_agent.harness import hooks as hooks_mod
from sdlc_agent.harness import policy, sandbox


class ToolDenied(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class Gateway:
    def __init__(self, recorder=None, artifacts_dir=None, hooks=None, vault=None):
        self.recorder = recorder
        self.artifacts_dir = artifacts_dir
        self.hooks = hooks or hooks_mod.default_hooks()
        self.vault = vault
        self._tools = {
            "write_file": self._write_file,
            "run_tests": self._run_tests,
            "query_graph": self._query_graph,
            "publish_repo": self._publish_repo,
        }

    def _emit(self, type_, phase, payload):
        if self.recorder is not None:
            self.recorder.emit(type_, phase, payload)

    # -- API pública ---------------------------------------------------------
    def call(self, role_id, tool, phase=None, **args):
        """Ejecuta `tool` como `role_id`. Lanza `ToolDenied` si se deniega."""
        try:
            if tool not in self._tools:
                raise policy.PolicyError(f"herramienta desconocida '{tool}'")
            policy.check_role(role_id, tool)
            policy.check_args(tool, args)
            for hook in self.hooks.pre_tool:
                try:
                    hook(role_id, tool, args)
                except hooks_mod.HookVeto as veto:
                    raise policy.PolicyError(f"vetado por hook: {veto}") from veto
        except policy.PolicyError as exc:
            self._emit("permission_denied", phase, {"role": role_id, "tool": tool, "reason": str(exc)})
            raise ToolDenied(str(exc)) from exc

        started = time.monotonic()
        try:
            result = self._tools[tool](**args)
            ok = True
        except Exception as exc:  # noqa: BLE001 - se reporta y se propaga
            self._emit("tool_call", phase, {"role": role_id, "tool": tool, "ok": False, "error": str(exc)[:200]})
            raise
        elapsed = round((time.monotonic() - started) * 1000)
        self._emit("tool_call", phase, {"role": role_id, "tool": tool, "ok": ok, "ms": elapsed, **self._summary(tool, args, result)})
        for hook in self.hooks.post_tool:
            hook(role_id, tool, args, result)
        return result

    @staticmethod
    def _summary(tool, args, result):
        if tool == "write_file":
            return {"path": args.get("path")}
        if tool == "run_tests":
            return {"files": len(args.get("files") or {}), "passed": result.get("passed"), "timed_out": result.get("timed_out")}
        if tool == "publish_repo":
            return {"files": result.get("files"), "repo": result["repo"]["full_name"], "pr": result["pr"]["url"]}
        return {"ref": args.get("ref")}

    # -- herramientas ----------------------------------------------------------
    def _write_file(self, path, content):
        if not self.artifacts_dir:
            raise RuntimeError("Gateway sin artifacts_dir")
        rel = policy.safe_relpath(path)
        dest = os.path.join(self.artifacts_dir, rel)
        # cinturón y tirantes: tras resolver symlinks, sigue dentro de la carpeta
        root = os.path.realpath(self.artifacts_dir)
        if not os.path.realpath(dest).startswith(root + os.sep):
            raise policy.PolicyError("la ruta resuelta sale de la carpeta de la corrida")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)
        return dest

    def _run_tests(self, files):
        return sandbox.run_pytest(files)

    def _publish_repo(self, files, run_id, requirement="", project_id=None, gate_override=None):
        from sdlc_agent.integrations import github_publish

        return github_publish.publish_run(run_id, requirement, files, project_id=project_id, gate_override=gate_override)

    def _query_graph(self, ref, depth=1):
        from sdlc_agent.knowledge import graph_store, query

        g = graph_store.build(self.vault)
        return query.describe(g, ref)
