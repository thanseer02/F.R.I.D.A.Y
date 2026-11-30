"""Typer CLI implementing `friday chat` with history, persona, and grounded web search."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
import sys
from typing import Optional

import typer

from friday.core.cache import SearchCache
from friday.core.config import AssistantConfig, build_system_prompt
from friday.core.conversation import ConversationManager
from friday.core.grounding import build_grounded_messages, format_sources_footer
from friday.core.lifecycle import AppLifecycle
from friday.core.query_rewriter import rewrite_query
from friday.core.router import route_message
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.interfaces.search import PageContent, SearchError, SearchProvider, SearchResult

app = typer.Typer(
    name="friday",
    help="Friday: lightweight, event-driven local AI assistant.",
    no_args_is_help=True,
)

InputReader = Callable[[str], Awaitable[str]]
OutputWriter = Callable[[str, bool], None]
PageFetcher = Callable[..., Awaitable[list[PageContent]]]


async def _default_input(prompt: str) -> str:
    return await asyncio.to_thread(input, prompt)


def _default_output(text: str, newline: bool = False) -> None:
    end = "\n" if newline else ""
    sys.stdout.write(text + end)
    sys.stdout.flush()


async def _default_page_fetcher(
    results: Sequence[SearchResult],
    *,
    timeout: float,
    max_bytes: int,
    max_chars: int,
) -> list[PageContent]:
    from friday.plugins.search.reader import fetch_all_pages

    return await fetch_all_pages(
        results,
        timeout=timeout,
        max_bytes=max_bytes,
        max_chars=max_chars,
    )


async def _stream_reply(
    backend: LLMBackend,
    messages: Sequence[ChatMessage],
    writer: OutputWriter,
    speaker_label: str,
) -> str:
    writer(f"{speaker_label}: ", False)
    chunks: list[str] = []
    async for chunk in backend.chat(messages, stream=True):
        chunks.append(chunk)
        writer(chunk, False)
    writer("", True)
    return "".join(chunks)


async def run_chat_loop(
    backend: LLMBackend,
    *,
    read_input: InputReader | None = None,
    write_output: OutputWriter | None = None,
    system_prompt: str | None = None,
    search_provider: SearchProvider | None = None,
    config: AssistantConfig | None = None,
    cache: SearchCache | None = None,
    page_fetcher: PageFetcher | None = None,
    on_activity: Callable[[], None] | None = None,
) -> list[ChatMessage]:
    """Run an interactive streaming chat loop with history and optional web search."""
    reader = read_input or _default_input
    writer = write_output or _default_output
    cfg = config or AssistantConfig()
    fetcher = page_fetcher or _default_page_fetcher

    persona_name = cfg.persona.name
    effective_system_prompt = (
        system_prompt
        if system_prompt is not None
        else build_system_prompt(persona_name)
    )

    active_llm_cfg = cfg.plugins.llm.get_backend_configs().get(cfg.plugins.llm.active)
    num_ctx = active_llm_cfg.num_ctx if active_llm_cfg is not None else 4096

    conversation = ConversationManager(
        num_ctx=num_ctx,
        system_prompt=effective_system_prompt,
    )
    search_cache = cache or SearchCache(ttl_seconds=float(cfg.search.cache_ttl))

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

            if on_activity is not None:
                on_activity()

            if search_provider is None:
                route = "CHAT"
            else:
                route = await route_message(
                    stripped,
                    keywords=cfg.router.keywords,
                    backend=backend,
                )

            if route == "SEARCH" and search_provider is not None:
                search_query = await rewrite_query(
                    stripped,
                    conversation.recent_messages(4),
                    backend,
                )
                writer(f"(searching: {search_query})", True)

                try:
                    cached = search_cache.get(search_query, cfg.search.max_results)
                    if cached is not None:
                        results = cached
                    else:
                        results = await search_provider.search(
                            search_query,
                            n=cfg.search.max_results,
                        )
                        if results:
                            search_cache.set(search_query, cfg.search.max_results, results)
                except (SearchError, Exception):
                    writer(
                        f"{persona_name}: Sorry, I couldn't complete the web search right now "
                        "(check your internet connection or try again).",
                        True,
                    )
                    continue

                if not results:
                    writer(
                        f"{persona_name}: I searched for '{search_query}' but found no results.",
                        True,
                    )
                    continue

                pages = await fetcher(
                    results,
                    timeout=cfg.search.timeout,
                    max_bytes=cfg.search.max_page_bytes,
                    max_chars=cfg.search.page_chars,
                )
                grounded_messages = build_grounded_messages(
                    stripped,
                    pages,
                    conversation.get_messages(),
                )

                try:
                    reply = await _stream_reply(
                        backend,
                        grounded_messages,
                        writer,
                        persona_name,
                    )
                except Exception:
                    writer("", True)
                    writer(
                        f"{persona_name}: Sorry, the local LLM failed to generate a response.",
                        True,
                    )
                    continue

                footer = format_sources_footer(pages)
                if footer:
                    writer(footer, True)

                # Store only plain question & answer, never the search dump.
                conversation.add_user_message(stripped)
                conversation.add_assistant_message(reply)
            else:
                conversation.add_user_message(stripped)
                try:
                    reply = await _stream_reply(
                        backend,
                        conversation.get_messages(),
                        writer,
                        persona_name,
                    )
                except Exception:
                    writer("", True)
                    writer(
                        f"{persona_name}: Sorry, the local LLM failed to respond. Is Ollama running?",
                        True,
                    )
                    continue
                conversation.add_assistant_message(reply)

            if on_activity is not None:
                on_activity()
    finally:
        await backend.unload()

    return conversation.get_messages()


async def _run_chat_session(config_path: Optional[Path]) -> None:
    lifecycle = AppLifecycle.from_config_files(user_config_path=config_path)
    await lifecycle.startup()
    try:
        backend = lifecycle.get_active_llm()
        search_provider = lifecycle.get_active_search()
        lifecycle.touch_activity()
        await run_chat_loop(
            backend,
            search_provider=search_provider,
            config=lifecycle.config,
            on_activity=lifecycle.touch_activity,
        )
    finally:
        await lifecycle.shutdown()


@app.callback()
def cli_root() -> None:
    """Friday local AI assistant CLI."""


@app.command("chat")
def chat_command(
    config: Optional[Path] = typer.Option(
        None,
        "--config",
        "-c",
        help="Optional override TOML configuration file.",
    ),
) -> None:
    """Start an interactive streaming chat session with history and web search."""
    asyncio.run(_run_chat_session(config))


def main() -> None:
    """Primary CLI entry point (`friday`)."""
    app()


def deprecated_assistant_main() -> None:
    """Temporary alias entry point (`assistant`) with deprecation warning."""
    sys.stderr.write(
        "DeprecationWarning: 'assistant' is deprecated and will be removed in a future release. "
        "Please use 'friday' instead (e.g., `friday chat`).\n"
    )
    sys.stderr.flush()
    app()


if __name__ == "__main__":
    main()
