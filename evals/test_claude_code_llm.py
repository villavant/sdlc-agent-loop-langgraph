"""Proveedor `claude_code`: parseo del stream-json del CLI, entorno del
subproceso (sin API key, para que consuma del plan) y manejo de errores.
Determinístico: `claude_code_llm._popen` se reemplaza por un doble, no se llama
al binario real."""

import io
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from langchain_core.messages import HumanMessage, SystemMessage  # noqa: E402

from sdlc_agent.llm import claude_code as claude_code_llm  # noqa: E402
from sdlc_agent.llm import factory as llm  # noqa: E402


def _delta(text):
    return {
        "type": "stream_event",
        "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
    }


_OK_RESULT = {
    "type": "result",
    "is_error": False,
    "stop_reason": "end_turn",
    "usage": {"input_tokens": 2, "cache_creation_input_tokens": 800, "cache_read_input_tokens": 50, "output_tokens": 16},
}


class _FakePopen:
    calls = []

    def __init__(self, events, returncode=0, stderr=""):
        self._events, self._returncode, self._stderr = events, returncode, stderr

    def __call__(self, cmd, **kwargs):
        _FakePopen.calls.append({"cmd": cmd, **kwargs})
        self.stdin = io.StringIO()
        self.stdin.close = lambda: None  # conservar lo escrito para inspeccionarlo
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
    monkeypatch.setattr(claude_code_llm, "_popen", fake)
    monkeypatch.setenv("CLAUDE_CODE_BIN", "/fake/claude")
    return fake


_MESSAGES = [SystemMessage(content="Sos el Product Owner."), HumanMessage(content="una calculadora")]


def test_stream_yields_text_and_usage(monkeypatch):
    events = [{"type": "system", "subtype": "init"}, _delta("Hola"), _delta(" mundo"), _OK_RESULT]
    fake = _patch(monkeypatch, events)

    chunks = list(claude_code_llm.ChatClaudeCode(model="haiku").stream(_MESSAGES))

    assert "".join(c.content for c in chunks) == "Hola mundo"
    usage = [c.usage_metadata for c in chunks if c.usage_metadata]
    assert usage == [{"input_tokens": 852, "output_tokens": 16, "total_tokens": 868}]

    call = _FakePopen.calls[0]
    cmd = call["cmd"]
    assert cmd[0] == "/fake/claude"
    assert cmd[cmd.index("--model") + 1] == "haiku"
    assert cmd[cmd.index("--system-prompt") + 1] == "Sos el Product Owner."
    assert cmd[cmd.index("--tools") + 1] == ""  # LLM puro, sin herramientas
    assert fake.stdin.getvalue() == "una calculadora"


def test_subprocess_env_drops_api_key(monkeypatch):
    _patch(monkeypatch, [_delta("ok"), _OK_RESULT])
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-no-deberia-llegar")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://otro.example")

    claude_code_llm.ChatClaudeCode(model="sonnet", max_tokens=4096).invoke(_MESSAGES)

    env = _FakePopen.calls[0]["env"]
    assert "ANTHROPIC_API_KEY" not in env
    assert "ANTHROPIC_BASE_URL" not in env
    assert env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "4096"


def test_invoke_returns_full_message(monkeypatch):
    _patch(monkeypatch, [_delta("a"), _delta("b"), _OK_RESULT])
    message = claude_code_llm.ChatClaudeCode().invoke(_MESSAGES)
    assert message.content == "ab"
    assert message.usage_metadata["output_tokens"] == 16


def test_error_result_raises(monkeypatch):
    _patch(monkeypatch, [{"type": "result", "is_error": True, "result": "Not logged in"}], returncode=1)
    with pytest.raises(RuntimeError, match="Not logged in"):
        list(claude_code_llm.ChatClaudeCode().stream(_MESSAGES))


def test_missing_result_raises_with_stderr(monkeypatch):
    _patch(monkeypatch, [], returncode=1, stderr="boom")
    with pytest.raises(RuntimeError, match="boom"):
        list(claude_code_llm.ChatClaudeCode().stream(_MESSAGES))


def test_get_llm_builds_claude_code_without_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "claude_code")
    monkeypatch.setenv("LLM_MODEL", "sonnet")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    model = llm.get_llm()
    assert isinstance(model, claude_code_llm.ChatClaudeCode)
    assert model.model == "sonnet"


def test_mute_cli_is_killed_by_idle_watchdog():
    """Un CLI que no escribe nada no debe colgar la corrida para siempre."""
    import sys

    import pytest
    from langchain_core.messages import HumanMessage

    from sdlc_agent.llm import claude_code as claude_code_llm

    model = claude_code_llm.ChatClaudeCode(model="auto", idle_timeout=1)
    model.__dict__["_command"] = lambda system_prompt: [sys.executable, "-c", "import time; time.sleep(60)"]
    with pytest.raises(RuntimeError, match="sin responder"):
        list(model._stream([HumanMessage("hola")]))
