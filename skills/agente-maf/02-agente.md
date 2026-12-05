---
nombre: Agente con Microsoft Agent Framework 1.x
roles: developer
resumen: Agent(client=OpenAIChatCompletionClient(model, api_key, base_url), instructions, tools=[...]); una sesión por session_id con create_session; run() y run(stream=True) (async).
---
API verificada contra `agent-framework-core` 1.22 / `agent-framework-openai` 1.17
(la clase es `Agent`, no `ChatAgent`; la memoria es `session`, no `thread`).
```python
# agent/runner.py
import os
from typing import AsyncIterator, Protocol

INSTRUCTIONS = "Sos el asistente de <dominio>. Solo respondés sobre <alcance>; si te piden otra cosa, decilo con amabilidad."


class AgentRunner(Protocol):
    async def run(self, session_id: str, message: str) -> str: ...
    def stream(self, session_id: str, message: str) -> AsyncIterator[str]: ...


class MafRunner:
    def __init__(self, tools=()):
        from agent_framework import Agent
        from agent_framework.openai import OpenAIChatCompletionClient  # Chat Completions: Groq / Ollama / Azure

        client = OpenAIChatCompletionClient(
            model=os.environ.get("LLM_MODEL", "openai/gpt-oss-120b"),
            api_key=os.environ.get("LLM_API_KEY") or "sin-key",  # Ollama no la usa
            base_url=os.environ.get("LLM_BASE_URL", "https://api.groq.com/openai/v1"),
        )
        self.agent = Agent(client=client, instructions=INSTRUCTIONS, tools=list(tools))
        self.sessions = {}

    def _session(self, session_id):
        if session_id not in self.sessions:
            self.sessions[session_id] = self.agent.create_session(session_id=session_id)
        return self.sessions[session_id]

    async def run(self, session_id, message):
        response = await self.agent.run(message, session=self._session(session_id))
        return response.text

    async def stream(self, session_id, message):
        async for update in self.agent.run(message, stream=True, session=self._session(session_id)):
            if update.text:
                yield update.text
```
- Herramientas: funciones normales con type hints y docstring, pasadas en
  `tools=[...]`; el framework arma el esquema a partir de la firma.
- Ollama: `LLM_BASE_URL=http://localhost:11434/v1`, `LLM_MODEL=llama3.1`.
