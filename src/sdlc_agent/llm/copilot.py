"""Proveedor `copilot`: un chat model de LangChain que, en vez de pegarle a
una API con API key, le habla al CLI de GitHub Copilot en modo headless
(`copilot -p`). Así cada llamada consume de la suscripción de Copilot con la
que esté logueada la máquina (incluido Copilot Free) — no hay API key ni
facturación por token de por medio.

Copilot se usa acá como LLM puro: un solo turno, sin herramientas, sin MCP
ni AGENTS.md del repo. El CLI no tiene `--system-prompt`, así que el system
prompt del rol va al principio del prompt. Quien ejecuta y valida lo generado
sigue siendo el harness propio del proyecto, igual que con cualquier otro
proveedor.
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

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult

# Si alguna de estas llega al subproceso, el CLI deja de usar el login de
# Copilot de la máquina: las `GH_TOKEN`/`GITHUB_TOKEN` le ganan al login
# guardado (y la del .env es la de publicar repos, no tiene por qué tener
# Copilot), y las `COPILOT_PROVIDER_*` lo desvían a un proveedor BYOK.
# `COPILOT_GITHUB_TOKEN` sí pasa: es la forma explícita de darle un token.
_STRIPPED_ENV = ("GH_TOKEN", "GITHUB_TOKEN", "COPILOT_OFFLINE")
_STRIPPED_ENV_PREFIX = "COPILOT_PROVIDER_"

# VSCode trae el CLI embebido (lo usa el chat de Copilot), así que no hace
# falta instalarlo aparte si VSCode está.
_VSCODE_CLI_GLOBS = (
    "/Applications/Visual Studio Code*.app/Contents/Resources/app/node_modules.asar.unpacked/@github/copilot-*/index.js",
    "~/Applications/Visual Studio Code*.app/Contents/Resources/app/node_modules.asar.unpacked/@github/copilot-*/index.js",
)


def _popen(cmd, **kwargs):
    # Punto único de lanzamiento, para que los tests lo reemplacen sin tocar
    # `subprocess` global (que también usa el tracer de LangSmith).
    return subprocess.Popen(cmd, **kwargs)


class CopilotNotFoundError(RuntimeError):
    pass


def _as_command(path):
    """Un `.js` se lanza con `node`; cualquier otra cosa, directo."""
    if not path.endswith(".js"):
        return [path]
    node = shutil.which("node")
    if not node:
        raise CopilotNotFoundError(
            f"Se encontró el CLI de Copilot en {path} pero no `node` en el PATH "
            "para ejecutarlo. Instalá Node.js o indicá otro binario en COPILOT_BIN."
        )
    return [node, path]


def find_copilot_cmd():
    """`COPILOT_BIN` > `copilot` en el PATH > el CLI que trae VSCode (el más
    nuevo instalado). Devuelve el comando como lista para `Popen`."""
    explicit = os.environ.get("COPILOT_BIN", "").strip()
    if explicit:
        return _as_command(os.path.expanduser(explicit))
    on_path = shutil.which("copilot")
    if on_path:
        return [on_path]
    bundled = sorted(
        (p for pattern in _VSCODE_CLI_GLOBS for p in glob.glob(os.path.expanduser(pattern))),
        key=os.path.getmtime,
    )
    if bundled:
        return _as_command(bundled[-1])
    raise CopilotNotFoundError(
        "No se encontró el CLI de GitHub Copilot. Instalalo "
        "(`npm install -g @github/copilot`), o instalá VSCode (lo trae "
        "embebido), o indicá la ruta en COPILOT_BIN en .env."
    )


def _text(content):
    if isinstance(content, str):
        return content
    return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)


class ChatCopilot(BaseChatModel):
    model: str = "auto"
    # El CLI no expone un límite de salida para los modelos de Copilot; se
    # acepta por compatibilidad con `get_llm`, pero no se usa.
    max_tokens: Optional[int] = None
    timeout: int = 600
    # Segundos sin ninguna salida del CLI antes de matarlo (el timeout de arriba solo corre tras cerrar stdout).
    idle_timeout: int = 300

    @property
    def _llm_type(self) -> str:
        return "copilot"

    def _command(self):
        # El prompt va por stdin: como argumento, en Windows supera el límite de ~32K de la línea de comandos.
        return find_copilot_cmd() + [
            "--output-format", "json",
            "--stream", "on",
            "--model", self.model,
            "--available-tools", "",
            "--no-custom-instructions",
            "--disable-builtin-mcps",
            "--no-ask-user",
            "--no-auto-update",
            "--log-level", "none",
        ]

    def _env(self):
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in _STRIPPED_ENV and not k.startswith(_STRIPPED_ENV_PREFIX)
        }
        env["COPILOT_AUTO_UPDATE"] = "false"
        env["NO_COLOR"] = "1"
        return env

    @staticmethod
    def _prompt(messages):
        system_prompt = "\n\n".join(_text(m.content) for m in messages if m.type == "system")
        prompt = "\n\n".join(_text(m.content) for m in messages if m.type != "system")
        if not system_prompt:
            return prompt
        return f"<instrucciones_del_sistema>\n{system_prompt}\n</instrucciones_del_sistema>\n\n{prompt}"

    def _stream(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[CallbackManagerForLLMRun] = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        # cwd vacío: que el CLI no levante AGENTS.md ni nada del proyecto.
        with tempfile.TemporaryDirectory(prefix="copilot-llm-") as cwd:
            proc = _popen(
                self._command(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=cwd,
                env=self._env(),
                text=True,
                encoding="utf-8",
            )
            last_output = [time.monotonic()]
            stalled = threading.Event()
            done = threading.Event()

            def _watchdog():
                while not done.wait(5):
                    if time.monotonic() - last_output[0] > self.idle_timeout:
                        stalled.set()
                        proc.kill()
                        return

            threading.Thread(target=_watchdog, daemon=True).start()
            try:
                proc.stdin.write(self._prompt(messages))
                proc.stdin.close()
                result = None
                error = None
                streamed = False
                final_text = ""
                # Con `--model auto` el CLI informa qué modelo eligió.
                served_model = self.model
                for line in proc.stdout:
                    last_output[0] = time.monotonic()
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    kind = event.get("type") or ""
                    data = event.get("data") or {}
                    if kind == "assistant.message_delta":
                        text = data.get("deltaContent") or ""
                        if text:
                            streamed = True
                            chunk = ChatGenerationChunk(message=AIMessageChunk(content=text))
                            if run_manager:
                                run_manager.on_llm_new_token(text, chunk=chunk)
                            yield chunk
                    elif kind == "assistant.message":
                        final_text += data.get("content") or ""
                        served_model = data.get("model") or served_model
                    elif kind == "session.auto_mode_resolved":
                        served_model = data.get("chosenModel") or served_model
                    elif kind.endswith("error"):
                        error = data.get("message") or data.get("error") or json.dumps(data)[:500]
                    elif kind == "result":
                        result = event

                returncode = proc.wait(timeout=self.timeout)
                stderr = (proc.stderr.read() or "").strip()
            finally:
                done.set()
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()

        if stalled.is_set():
            raise RuntimeError(f"GitHub Copilot no emitió salida en {self.idle_timeout}s; se canceló la llamada")
        if result is None or returncode != 0 or result.get("exitCode"):
            detail = error or stderr or f"exit code {returncode}"
            raise RuntimeError(f"GitHub Copilot falló: {str(detail)[:500]}")

        # Con `--stream on` el texto llega por deltas; si el CLI no los
        # mandó (stream apagado), se usa el mensaje completo.
        if not streamed and final_text:
            chunk = ChatGenerationChunk(message=AIMessageChunk(content=final_text))
            if run_manager:
                run_manager.on_llm_new_token(final_text, chunk=chunk)
            yield chunk

        # El CLI no informa tokens, solo premium requests: sin
        # `usage_metadata`, el dashboard muestra tokens como desconocidos.
        usage = result.get("usage") or {}
        yield ChatGenerationChunk(
            message=AIMessageChunk(
                content="",
                response_metadata={
                    "model_name": served_model,
                    "premium_requests": usage.get("premiumRequests"),
                },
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
            response_metadata=final.message.response_metadata,
        )
        return ChatResult(generations=[ChatGeneration(message=message)])
