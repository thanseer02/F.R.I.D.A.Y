"""Typer CLI implementing `assistant chat` via the plugin registry."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
import sys
from typing import Optional

import typer

from assistant.core.lifecycle import AppLifecycle
from assistant.interfaces.llm import ChatMessage, LLMBackend

app = typer.Typer(
    name="assistant",
    help="Lightweight, event-driven local AI assistant.",
    no_args_is_help=True,
)

InputReader = Callable[[str], Awaitable[str]]
OutputWriter = Callable[[str, bool], None]


async def _default_input(prompt: str) -> str:
    return await asyncio.to_thread(input, prompt)


def _default_output(text: str, newline: bool = False) -> None:
    end = "\n" if newline else ""
    sys.stdout.write(text + end)
    sys.stdout.flush()


async def run_chat_loop(
    backend: LLMBackend,
    *,
    read_input: InputReader | None = None,
    write_output: OutputWriter | None = None,
    system_prompt: str | None = None,
) -> list[ChatMessage]:
    """Run an interactive streaming chat loop against any LLMBackend."""
    reader = read_input or _default_input
    writer = write_output or _default_output

    history: list[ChatMessage] = []
    if system_prompt:
        history.append(ChatMessage(role="system", content=system_prompt))

    writer("Type 'exit' or 'quit' to end the session.", True)

    try:
        while True:
            try:
                user_text = await reader("You: ")
            except (EOFError, KeyboardInterrupt):
                writer("", True)
                break

            stripped = user_text.strip()
            if not stripped:
                continue
            if stripped.lower() in {"exit", "quit", "/exit", "/quit"}:
                break

            history.append(ChatMessage(role="user", content=stripped))
            writer("Assistant: ", False)

            chunks: list[str] = []
            async for chunk in backend.chat(history, stream=True):
                chunks.append(chunk)
                writer(chunk, False)
            writer("", True)

            history.append(ChatMessage(role="assistant", content="".join(chunks)))
    finally:
        await backend.unload()

    return history


async def _run_chat_session(config_path: Optional[Path]) -> None:
    lifecycle = AppLifecycle.from_config_files(user_config_path=config_path)
    await lifecycle.startup()
    try:
        backend = lifecycle.get_active_llm()
        await run_chat_loop(backend)
    finally:
        await lifecycle.shutdown()


@app.callback()
def cli_root() -> None:
    """Local AI assistant CLI."""


@app.command("chat")
def chat_command(
    config: Optional[Path] = typer.Option(
        None,
        "--config",
        "-c",
        help="Optional override TOML configuration file.",
    ),
) -> None:
    """Start an interactive streaming chat session with the configured LLM backend."""
    asyncio.run(_run_chat_session(config))


def main() -> None:
    """CLI entry point declared in pyproject.toml."""
    app()


if __name__ == "__main__":
    main()
