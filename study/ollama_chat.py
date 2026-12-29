"""A small LangChain chat model over Ollama's /api/chat, with tool calling.

Written here so the study needs no package beyond what the project already installs.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import Field


def _to_ollama(message: BaseMessage) -> dict[str, Any]:
    if isinstance(message, SystemMessage):
        return {"role": "system", "content": message.content}
    if isinstance(message, ToolMessage):
        return {"role": "tool", "content": message.content, "tool_name": message.name or ""}
    if isinstance(message, AIMessage):
        out: dict[str, Any] = {"role": "assistant", "content": message.content}
        if message.tool_calls:
            out["tool_calls"] = [
                {"function": {"name": c["name"], "arguments": c["args"]}}
                for c in message.tool_calls
            ]
        return out
    return {"role": "user", "content": message.content}


class OllamaChat(BaseChatModel):
    model: str
    base_url: str = "http://127.0.0.1:11434"
    options: dict[str, Any] = Field(default_factory=dict)
    think: bool | None = None

    @property
    def _llm_type(self) -> str:
        return "ollama-http"

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        kwargs.pop("tool_choice", None)
        return self.bind(tools=[convert_to_openai_tool(t) for t in tools], **kwargs)

    def _payload(self, messages: list[BaseMessage], kwargs: dict[str, Any]) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [_to_ollama(m) for m in messages],
            "stream": False,
            "options": self.options,
        }
        if kwargs.get("tools"):
            payload["tools"] = kwargs["tools"]
        if self.think is not None:
            payload["think"] = self.think
        return payload

    @staticmethod
    def _result(data: dict[str, Any]) -> ChatResult:
        message = data["message"]
        calls = [
            {
                "name": c["function"]["name"],
                "args": c["function"].get("arguments") or {},
                "id": f"call_{uuid.uuid4().hex[:8]}",
            }
            for c in message.get("tool_calls") or []
        ]
        reply = AIMessage(content=message.get("content") or "", tool_calls=calls)
        return ChatResult(generations=[ChatGeneration(message=reply)])

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kw: Any) -> Any:
        response = httpx.post(
            f"{self.base_url}/api/chat", json=self._payload(messages, kw), timeout=600
        )
        response.raise_for_status()
        return self._result(response.json())

    async def _agenerate(
        self, messages: Any, stop: Any = None, run_manager: Any = None, **kw: Any
    ) -> Any:
        async with httpx.AsyncClient(timeout=600) as client:
            response = await client.post(
                f"{self.base_url}/api/chat", json=self._payload(messages, kw)
            )
        response.raise_for_status()
        return self._result(response.json())
