"""Proveedor `copilot`: parseo del JSONL del CLI, entorno del subproceso
(sin GH_TOKEN/GITHUB_TOKEN ni BYOK, para que consuma de la suscripción de
Copilot) y manejo de errores. Determinístico: `subprocess.Popen` se
reemplaza por un doble (`copilot_llm._popen`), no se llama al CLI real."""

import io
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from langchain_core.messages import HumanMessage, SystemMessage  # noqa: E402

from sdlc_agent.llm import copilot as copilot_llm  # noqa: E402
from sdlc_agent.llm import factory as llm  # noqa: E402


def _delta(text):
    return {"type": "assistant.message_delta", "data": {"messageId": "m1", "deltaContent": text}}


def _message(text):
    return {"type": "assistant.message", "data": {"messageId": "m1", "model": "gpt-5-mini", "content": text}}


_OK_RESULT = {"type": "result", "exitCode": 0, "usage": {"premiumRequests": 0}}


class _Stdin(io.StringIO):
    def close(self):
        self.sent = self.getvalue()
        super().close()


class _FakePopen:
    calls = []

    def __init__(self, events, returncode=0, stderr=""):
        self._events, self._returncode, self._stderr = events, returncode, stderr

    def __call__(self, cmd, **kwargs):
        _FakePopen.calls.append({"cmd": cmd, **kwargs})
        self.stdin = _Stdin()
        _FakePopen.calls[-1]["stdin_obj"] = self.stdin
        self.stdout = io.StringIO("".join(json.dumps(e) + "\n" for e in self._events))
        self.stderr = io.StringIO(self._stderr)
        return self

    def wait(self, timeout=None):
        return self._returncode

    def poll(self):
        return self._returncode

    def kill(self):
        pass


def _patch(monkeypatch, events, **kwargs):
    _FakePopen.calls = []
    fake = _FakePopen(events, **kwargs)
    monkeypatch.setattr(copilot_llm, "_popen", fake)
    monkeypatch.setenv("COPILOT_BIN", "/fake/copilot")
    return fake


_MESSAGES = [SystemMessage(content="Sos el Product Owner."), HumanMessage(content="una calculadora")]


def test_stream_yields_text_and_metadata(monkeypatch):
    events = [{"type": "session.mcp_servers_loaded", "data": {}}, _delta("Hola"), _delta(" mundo"), _message("Hola mundo"), _OK_RESULT]
    _patch(monkeypatch, events)

    chunks = list(copilot_llm.ChatCopilot(model="auto").stream(_MESSAGES))

    # El mensaje completo no se duplica si ya llegó por deltas.
    assert "".join(c.content for c in chunks) == "Hola mundo"
    # LangChain cierra el stream con un chunk vacío propio: la metadata está
    # en el penúltimo, el que arma el proveedor con el `result` del CLI.
    meta = [c.response_metadata for c in chunks if c.response_metadata]
    assert [(m["model_name"], m["premium_requests"]) for m in meta] == [("gpt-5-mini", 0)]

    cmd = _FakePopen.calls[0]["cmd"]
    assert cmd[0] == "/fake/copilot"
    assert cmd[cmd.index("--model") + 1] == "auto"
    assert cmd[cmd.index("--available-tools") + 1] == ""  # LLM puro, sin herramientas
    assert "-p" not in cmd  # el prompt va por stdin (límite de línea de comandos en Windows)
    prompt = _FakePopen.calls[0]["stdin_obj"].sent
    assert prompt.startswith("<instrucciones_del_sistema>\nSos el Product Owner.")
    assert prompt.endswith("una calculadora")


def test_js_bin_runs_with_node(monkeypatch):
    _patch(monkeypatch, [_delta("ok"), _OK_RESULT])
    monkeypatch.setenv("COPILOT_BIN", "/fake/copilot/index.js")
    monkeypatch.setattr(copilot_llm.shutil, "which", lambda name: "/fake/node" if name == "node" else None)

    copilot_llm.ChatCopilot().invoke(_MESSAGES)

    assert _FakePopen.calls[0]["cmd"][:2] == ["/fake/node", "/fake/copilot/index.js"]


def test_subprocess_env_drops_github_tokens_and_byok(monkeypatch):
    _patch(monkeypatch, [_delta("ok"), _OK_RESULT])
    monkeypatch.setenv("GITHUB_TOKEN", "ghp-de-publicar-repos")
    monkeypatch.setenv("GH_TOKEN", "gho-no-deberia-llegar")
    monkeypatch.setenv("COPILOT_PROVIDER_BASE_URL", "https://otro.example")
    monkeypatch.setenv("COPILOT_GITHUB_TOKEN", "token-explicito")

    copilot_llm.ChatCopilot().invoke(_MESSAGES)

    env = _FakePopen.calls[0]["env"]
    assert "GITHUB_TOKEN" not in env
    assert "GH_TOKEN" not in env
    assert "COPILOT_PROVIDER_BASE_URL" not in env
    assert env["COPILOT_GITHUB_TOKEN"] == "token-explicito"
    assert env["COPILOT_AUTO_UPDATE"] == "false"


def test_invoke_returns_full_message(monkeypatch):
    _patch(monkeypatch, [_delta("a"), _delta("b"), _OK_RESULT])
    message = copilot_llm.ChatCopilot().invoke(_MESSAGES)
    assert message.content == "ab"


def test_falls_back_to_full_message_without_deltas(monkeypatch):
    _patch(monkeypatch, [_message("completo"), _OK_RESULT])
    assert copilot_llm.ChatCopilot().invoke(_MESSAGES).content == "completo"


def test_error_event_raises(monkeypatch):
    _patch(monkeypatch, [{"type": "session.error", "data": {"message": "Not authorized"}}], returncode=1)
    with pytest.raises(RuntimeError, match="Not authorized"):
        list(copilot_llm.ChatCopilot().stream(_MESSAGES))


def test_missing_result_raises_with_stderr(monkeypatch):
    _patch(monkeypatch, [], returncode=1, stderr='Error: Model "x" from --model flag is not available.')
    with pytest.raises(RuntimeError, match="not available"):
        list(copilot_llm.ChatCopilot().stream(_MESSAGES))


def test_get_llm_builds_copilot_without_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "copilot")
    monkeypatch.setenv("LLM_MODEL", "auto")
    model = llm.get_llm()
    assert isinstance(model, copilot_llm.ChatCopilot)
    assert model.model == "auto"
