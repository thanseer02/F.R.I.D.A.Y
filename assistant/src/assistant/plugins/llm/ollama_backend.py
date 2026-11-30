"""Ollama LLM backend plugin with lazy client import and configurable keep_alive."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any

from assistant.interfaces.llm import ChatMessage, LLMBackend


class OllamaBackend(LLMBackend):
    """LLMBackend implementation backed by a local Ollama server."""

    def __init__(
        self,
        model: str = "llama3.2:3b",
        host: str = "http://localhost:11434",
        keep_alive: str | int = "2m",
        temperature: float = 0.7,
        num_ctx: int = 4096,
    ) -> None:
        self._model = model
        self._host = host
        self._keep_alive = keep_alive
        self._temperature = temperature
        self._num_ctx = num_ctx
        self._client: Any | None = None

    def _get_client(self) -> Any:
        """Lazily import `ollama` and instantiate AsyncClient on first use."""
        if self._client is None:
            import ollama

            self._client = ollama.AsyncClient(host=self._host)
        return self._client

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        stream: bool = True,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        num_ctx: int | None = None,
    ) -> AsyncIterator[str]:
        """Stream or return chat completions from Ollama with configured keep_alive."""
        client = self._get_client()
        payload = [{"role": msg.role, "content": msg.content} for msg in messages]
        options: dict[str, Any] = {
            "temperature": self._temperature if temperature is None else temperature,
            "num_ctx": self._num_ctx if num_ctx is None else num_ctx,
        }
        if num_predict is not None:
            options["num_predict"] = num_predict

        if stream:
            response_stream = await client.chat(
                model=self._model,
                messages=payload,
                stream=True,
                keep_alive=self._keep_alive,
                options=options,
            )
            async for chunk in response_stream:
                content = _extract_message_content(chunk)
                if content:
                    yield content
            return

        response = await client.chat(
            model=self._model,
            messages=payload,
            stream=False,
            keep_alive=self._keep_alive,
            options=options,
        )
        content = _extract_message_content(response)
        if content:
            yield content

    async def unload(self) -> None:
        """Ask Ollama to unload the model immediately (keep_alive=0) and drop client."""
        if self._client is None:
            return
        client = self._client
        self._client = None
        try:
            await client.chat(
                model=self._model,
                messages=[],
                stream=False,
                keep_alive=0,
            )
        except Exception:
            # Server may already be stopped; teardown should stay non-fatal.
            pass


def _extract_message_content(response: Any) -> str:
    """Support both dict and pydantic/object responses from ollama-python."""
    if isinstance(response, dict):
        message = response.get("message") or {}
        return str(message.get("content") or "")
    message = getattr(response, "message", None)
    if message is None:
        return ""
    return str(getattr(message, "content", "") or "")


def create_ollama_backend(**kwargs: Any) -> OllamaBackend:
    """Factory entry point referenced by TOML plugin configuration."""
    return OllamaBackend(**kwargs)
