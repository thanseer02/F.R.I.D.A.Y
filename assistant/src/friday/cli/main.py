"""Typer CLI implementing `friday chat` and `friday stats`."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
import logging
from pathlib import Path
import sys
import time
from typing import Optional

import typer

from friday.core.cache import SearchCache
from friday.core.config import AssistantConfig, build_system_prompt, load_config
from friday.core.conversation import ConversationManager
from friday.core.grounding import build_grounded_messages, format_sources_footer
from friday.core.lifecycle import AppLifecycle
from friday.core.query_rewriter import rewrite_query
from friday.core.router import route_message
from friday.core.stats import ResourceStats, collect_stats, format_stats, get_process_ram_mb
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
StatsCollector = Callable[[str], Awaitable[ResourceStats]]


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
    *,
    debug: bool = False,
) -> str:
    writer(f"{speaker_label}: ", False)
    started = time.perf_counter()
    chunks: list[str] = []
    async for chunk in backend.chat(messages, stream=True):
        chunks.append(chunk)
        writer(chunk, False)
    writer("", True)

    reply = "".join(chunks)
    if debug:
        elapsed = time.perf_counter() - started
        est_tokens = max(1, round(len(reply) / 4)) if reply else 0
        tok_per_sec = est_tokens / max(elapsed, 1e-6)
        ram_mb = get_process_ram_mb()
        writer(
            f"[debug] time: {elapsed:.2f}s | speed: {tok_per_sec:.1f} tok/s | "
            f"Friday RAM: {ram_mb:.1f} MB",
            True,
        )
    return reply


async def _answer_without_search(
    *,
    backend: LLMBackend,
    conversation: ConversationManager,
    user_text: str,
    writer: OutputWriter,
    persona_name: str,
    reason: str,
    debug: bool = False,
) -> None:
    """Inform the user search was unavailable, then answer from model knowledge."""
    writer(
        f"{persona_name}: {reason} Answering from my own knowledge (may be out of date).",
        True,
    )
    conversation.add_user_message(user_text)
    messages = conversation.get_messages()
    fallback_messages = list(messages)
    if fallback_messages and fallback_messages[0].role == "system":
        fallback_messages[0] = ChatMessage(
            role="system",
            content=(
                f"{fallback_messages[0].content} "
                "Live web search failed; answer from your own knowledge and briefly note "
                "that your answer may be out of date if the topic is time-sensitive."
            ),
        )
    try:
        reply = await _stream_reply(
            backend,
            fallback_messages,
            writer,
            persona_name,
            debug=debug,
        )
    except Exception:
        writer("", True)
        writer(
            f"{persona_name}: Sorry, the local LLM failed to respond. Is Ollama running?",
            True,
        )
        return
    conversation.add_assistant_message(reply)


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
    stats_collector: StatsCollector | None = None,
    on_activity: Callable[[], None] | None = None,
    debug: bool = False,
    logger: logging.Logger | None = None,
) -> list[ChatMessage]:
    """Run an interactive streaming chat loop with history, web search, and /stats."""
    reader = read_input or _default_input
    writer = write_output or _default_output
    cfg = config or AssistantConfig()
    fetcher = page_fetcher or _default_page_fetcher
    collector = stats_collector or collect_stats
    log = logger or logging.getLogger("friday")

    persona_name = cfg.persona.name
    effective_system_prompt = (
        system_prompt
        if system_prompt is not None
        else build_system_prompt(persona_name)
    )

    active_llm_cfg = cfg.plugins.llm.get_backend_configs().get(cfg.plugins.llm.active)
    num_ctx = active_llm_cfg.num_ctx if active_llm_cfg is not None else cfg.llm.num_ctx
    ollama_host = active_llm_cfg.host if active_llm_cfg is not None else "http://localhost:11434"

    conversation = ConversationManager(
        num_ctx=num_ctx,
        system_prompt=effective_system_prompt,
    )
    search_cache = cache or SearchCache(ttl_seconds=float(cfg.search.cache_ttl))

    writer("Type 'exit' or 'quit' to end the session. Type '/stats' for resource usage.", True)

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
            if stripped.lower() == "/stats":
                stats = await collector(ollama_host)
                writer(format_stats(stats), True)
                continue

            if on_activity is not None:
                on_activity()

            if search_provider is None:
                route = "CHAT"
            else:
                route = await route_message(
                    stripped,
                    keywords=cfg.router.keywords,
                    backend=backend,
                    use_llm_fallback=cfg.router.use_llm_fallback,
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
                except (SearchError, Exception) as exc:
                    log.error(
                        "Web search failed (%s): %s",
                        type(exc).__name__,
                        exc,
                    )
                    if debug:
                        writer(f"[debug] {type(exc).__name__}: {exc}", True)
                    await _answer_without_search(
                        backend=backend,
                        conversation=conversation,
                        user_text=stripped,
                        writer=writer,
                        persona_name=persona_name,
                        reason="Web search failed.",
                        debug=debug,
                    )
                    continue

                if not results:
                    await _answer_without_search(
                        backend=backend,
                        conversation=conversation,
                        user_text=stripped,
                        writer=writer,
                        persona_name=persona_name,
                        reason=f"No web results found for '{search_query}'.",
                        debug=debug,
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
                        debug=debug,
                    )
                except Exception as exc:
                    log.error("LLM generation failed (%s): %s", type(exc).__name__, exc)
                    writer("", True)
                    if debug:
                        writer(f"[debug] {type(exc).__name__}: {exc}", True)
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
                        debug=debug,
                    )
                except Exception as exc:
                    log.error("LLM generation failed (%s): %s", type(exc).__name__, exc)
                    writer("", True)
                    if debug:
                        writer(f"[debug] {type(exc).__name__}: {exc}", True)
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


async def _run_chat_session(config_path: Optional[Path], debug: bool) -> None:
    lifecycle = AppLifecycle.from_config_files(user_config_path=config_path)
    if debug:
        lifecycle.logger.setLevel(logging.DEBUG)
        for handler in lifecycle.logger.handlers:
            handler.setLevel(logging.DEBUG)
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
            debug=debug,
            logger=lifecycle.logger,
        )
    finally:
        await lifecycle.shutdown()


async def _run_stats_command(config_path: Optional[Path]) -> str:
    cfg = load_config(user_config_path=config_path)
    active_llm_cfg = cfg.plugins.llm.get_backend_configs().get(cfg.plugins.llm.active)
    ollama_host = active_llm_cfg.host if active_llm_cfg is not None else "http://localhost:11434"
    stats = await collect_stats(ollama_host)
    return format_stats(stats)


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
    debug: bool = typer.Option(
        False,
        "--debug",
        help="Show response timing, tok/s, RAM usage, and error details.",
    ),
) -> None:
    """Start an interactive streaming chat session with history and web search."""
    asyncio.run(_run_chat_session(config, debug))


@app.command("stats")
def stats_command(
    config: Optional[Path] = typer.Option(
        None,
        "--config",
        "-c",
        help="Optional override TOML configuration file.",
    ),
) -> None:
    """Print Friday process and local Ollama resource usage once."""
    output = asyncio.run(_run_stats_command(config))
    _default_output(output, newline=True)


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
