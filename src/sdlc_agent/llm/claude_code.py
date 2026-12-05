"""Proveedor `claude_code`: un chat model de LangChain que, en vez de pegarle
a una API con API key, le habla al binario de Claude Code en modo headless
(`claude -p`). Así cada llamada consume del plan de Claude Code con el que
esté logueada la máquina — no hay `ANTHROPIC_API_KEY` ni facturación por
token de por medio.

Claude Code se usa acá como LLM puro: un solo turno, sin herramientas, sin
settings ni CLAUDE.md del repo, con el system prompt del rol reemplazando al
de Claude Code. Quien ejecuta y valida lo generado sigue siendo el harness
propio del proyecto, igual que con cualquier otro proveedor.
"""

import glob
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any, Iterator, List, Optional

from pydantic import Field
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult

# Si alguna de estas llega al subproceso, el CLI deja de usar el login del
# plan y pasa a facturar contra la API (o contra otro endpoint).
_STRIPPED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")

_VSCODE_BIN_GLOB = "~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude"


def _popen(cmd, **kwargs):
    # Punto único de lanzamiento, para que los tests lo reemplacen sin tocar
    # `subprocess` global (que también usa el tracer de LangSmith).
    return subprocess.Popen(cmd, **kwargs)


class ClaudeCodeNotFoundError(RuntimeError):
    pass


def find_claude_bin():
    """`CLAUDE_CODE_BIN` > `claude` en el PATH > el binario que trae la
    extensión de VSCode (la más nueva instalada)."""
    explicit = os.environ.get("CLAUDE_CODE_BIN", "").strip()
    if explicit:
        return os.path.expanduser(explicit)
    on_path = shutil.which("claude")
    if on_path:
        return on_path
    bundled = sorted(glob.glob(os.path.expanduser(_VSCODE_BIN_GLOB)), key=os.path.getmtime)
    if bundled:
        return bundled[-1]
    raise ClaudeCodeNotFoundError(
        "No se encontró el binario de Claude Code. Instalalo "
        "(https://claude.com/claude-code) o indicá la ruta en CLAUDE_CODE_BIN "
        "en .env."
    )


def _text(content):
    if isinstance(content, str):
        return content
    return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)


def _usage_metadata(usage):
    # El CLI separa lo cacheado de `input_tokens`; para el dashboard interesa
    # el total de entrada que vio el modelo.
    input_tokens = (
        (usage.get("input_tokens") or 0)
        + (usage.get("cache_creation_input_tokens") or 0)
        + (usage.get("cache_read_input_tokens") or 0)
    )
    output_tokens = usage.get("output_tokens") or 0
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
    }


def _env_int(name, default):
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


class ChatClaudeCode(BaseChatModel):
    model: str = "sonnet"
    max_tokens: Optional[int] = None
    # Tope total de una llamada y tope sin ninguna salida del CLI. Con
    # --include-partial-messages el CLI escribe algo a cada rato mientras el
    # modelo trabaja (texto, thinking, pings); si se queda mudo, está trabado.
    timeout: int = Field(default_factory=lambda: _env_int("CLAUDE_CODE_TIMEOUT", 1800))
    idle_timeout: int = Field(default_factory=lambda: _env_int("CLAUDE_CODE_IDLE_TIMEOUT", 300))

    @property
    def _llm_type(self) -> str:
        return "claude_code"

    def _command(self, system_prompt):
        cmd = [
            find_claude_bin(),
            "-p",
            "--output-format", "stream-json",
            "--verbose",
            "--include-partial-messages",
        ]
        # `auto` es un concepto de Copilot: el CLI de Claude no lo acepta.
        # Sin `--model`, Claude Code usa su modelo por defecto.
        if self.model and self.model.strip().lower() != "auto":
            cmd += ["--model", self.model]
        cmd += [
            "--tools", "",
            "--no-session-persistence",
            "--setting-sources", "",
            "--strict-mcp-config",
            "--disable-slash-commands",
        ]
        if system_prompt:
            cmd += ["--system-prompt", system_prompt]
        return cmd

    def _env(self):
        env = {k: v for k, v in os.environ.items() if k not in _STRIPPED_ENV}
        if self.max_tokens:
            env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(self.max_tokens)
        return env

    def _stream(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[CallbackManagerForLLMRun] = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        system_prompt = "\n\n".join(_text(m.content) for m in messages if m.type == "system")
        prompt = "\n\n".join(_text(m.content) for m in messages if m.type != "system")

        # cwd vacío: que el CLI no levante CLAUDE.md ni nada del proyecto.
        with tempfile.TemporaryDirectory(prefix="claude-code-llm-") as cwd:
            proc = _popen(
                self._command(system_prompt),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=cwd,
                env=self._env(),
                text=True,
                encoding="utf-8",
            )
            # stderr en un hilo aparte: si se llena su buffer, el CLI se bloquea.
            stderr_lines = []
            drain = threading.Thread(target=lambda: stderr_lines.extend(proc.stderr), daemon=True)
            drain.start()
            # Vigía: corta el proceso si pasa el tope total o si deja de escribir.
            started = last_output = time.monotonic()
            killed = {}
            done = threading.Event()

            def watchdog():
                while not done.wait(5):
                    now = time.monotonic()
                    if now - started > self.timeout:
                        killed["reason"] = f"superó {self.timeout} s (CLAUDE_CODE_TIMEOUT)"
                    elif now - last_output > self.idle_timeout:
                        killed["reason"] = f"{self.idle_timeout} s sin responder (CLAUDE_CODE_IDLE_TIMEOUT)"
                    if killed:
                        proc.kill()
                        return

            threading.Thread(target=watchdog, daemon=True).start()
            try:
                proc.stdin.write(prompt)
                proc.stdin.close()

                result = None
                for line in proc.stdout:
                    last_output = time.monotonic()
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    kind = event.get("type")
                    if kind == "stream_event":
                        inner = event.get("event") or {}
                        delta = inner.get("delta") or {}
                        if inner.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                            text = delta.get("text") or ""
                            if text:
                                chunk = ChatGenerationChunk(message=AIMessageChunk(content=text))
                                if run_manager:
                                    run_manager.on_llm_new_token(text, chunk=chunk)
                                yield chunk
                    elif kind == "result":
                        result = event

                returncode = proc.wait(timeout=30)
                drain.join(timeout=5)
                stderr = "".join(stderr_lines).strip()
            finally:
                done.set()
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()

        if killed:
            raise RuntimeError(f"Claude Code no terminó: {killed['reason']}. Se cortó la llamada.")
        if result is None or result.get("is_error") or returncode != 0:
            detail = (result or {}).get("result") or stderr or f"exit code {returncode}"
            raise RuntimeError(f"Claude Code falló: {str(detail)[:500]}")

        yield ChatGenerationChunk(
            message=AIMessageChunk(
                content="",
                usage_metadata=_usage_metadata(result.get("usage") or {}),
                response_metadata={"model_name": self.model, "stop_reason": result.get("stop_reason")},
            )
        )

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[CallbackManagerForLLMRun] = None,
        **kwargs: Any,
    ) -> ChatResult:
        final = None
        for chunk in self._stream(messages, stop=stop, run_manager=run_manager, **kwargs):
            final = chunk if final is None else final + chunk
        message = AIMessage(
            content=final.message.content,
            usage_metadata=final.message.usage_metadata,
            response_metadata=final.message.response_metadata,
        )
        return ChatResult(generations=[ChatGeneration(message=message)])
