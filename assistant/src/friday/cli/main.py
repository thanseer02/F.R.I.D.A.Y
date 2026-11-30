"""Typer CLI implementing `friday chat`, `friday stats`, and `friday ui`."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
import logging
from pathlib import Path
import secrets
import sys
import threading
from typing import Optional
import webbrowser

import typer

from friday.core.cache import SearchCache
from friday.core.chat_engine import ChatEngine, PageFetcher
from friday.core.config import AssistantConfig, load_config
from friday.core.lifecycle import AppLifecycle
from friday.core.stats import ResourceStats, collect_stats, format_stats, get_process_ram_mb
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.interfaces.search import PageContent, SearchProvider

app = typer.Typer(
    name="friday",
    help="Friday: lightweight, event-driven local AI assistant.",
    no_args_is_help=True,
)

InputReader = Callable[[str], Awaitable[str]]
OutputWriter = Callable[[str, bool], None]
StatsCollector = Callable[[str], Awaitable[ResourceStats]]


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
    search_provider: SearchProvider | None = None,
    config: AssistantConfig | None = None,
    cache: SearchCache | None = None,
    page_fetcher: PageFetcher | None = None,
    stats_collector: StatsCollector | None = None,
    on_activity: Callable[[], None] | None = None,
    debug: bool = False,
    logger: logging.Logger | None = None,
) -> list[ChatMessage]:
    """Run an interactive streaming chat loop backed by ChatEngine."""
    reader = read_input or _default_input
    writer = write_output or _default_output
    cfg = config or AssistantConfig()
    collector = stats_collector or collect_stats
    log = logger or logging.getLogger("friday")

    engine = ChatEngine(
        backend,
        search_provider=search_provider,
        config=cfg,
        cache=cache,
        page_fetcher=page_fetcher,
        system_prompt=system_prompt,
        logger=log,
    )
    persona_name = engine.persona_name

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
                stats = await collector(engine.ollama_host)
                writer(format_stats(stats), True)
                continue

            if on_activity is not None:
                on_activity()

            started_speaker = False
            sources_to_print: list[PageContent] = []

            async for event in engine.send_message(stripped):
                if event.type == "status":
                    phase = event.data.get("phase")
                    if phase == "searching":
                        writer(f"(searching: {event.data.get('query', '')})", True)
                    elif phase == "fallback":
                        err = event.data.get("error")
                        if debug and err:
                            writer(f"[debug] {err}", True)
                        writer(f"{persona_name}: {event.data.get('message', '')}", True)
                elif event.type == "token":
                    if not started_speaker:
                        writer(f"{persona_name}: ", False)
                        started_speaker = True
                    writer(str(event.data.get("text", "")), False)
                elif event.type == "sources":
                    items = event.data.get("items") or []
                    sources_to_print = [
                        PageContent(title=str(i["title"]), url=str(i["url"]), text="")
                        for i in items
                    ]
                elif event.type == "error":
                    if started_speaker:
                        writer("", True)
                        started_speaker = False
                    detail = event.data.get("detail")
                    if debug and detail:
                        writer(f"[debug] {detail}", True)
                    writer(f"{persona_name}: {event.data.get('message', 'Error.')}", True)
                elif event.type == "done":
                    if started_speaker:
                        writer("", True)
                        started_speaker = False
                    if debug:
                        elapsed = float(event.data.get("elapsed", 0.0))
                        tok_per_sec = float(event.data.get("tokens_per_sec", 0.0))
                        ram_mb = get_process_ram_mb()
                        writer(
                            f"[debug] time: {elapsed:.2f}s | speed: {tok_per_sec:.1f} tok/s | "
                            f"Friday RAM: {ram_mb:.1f} MB",
                            True,
                        )
                    if sources_to_print:
                        writer("Sources:", True)
                        for idx, src in enumerate(sources_to_print, start=1):
                            writer(f"[{idx}] {src.title} - {src.url}", True)

            if on_activity is not None:
                on_activity()
    finally:
        await backend.unload()

    return engine.get_history()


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


def _run_ui_command(
    config_path: Optional[Path],
    port: int,
    no_browser: bool,
    window: bool,
) -> None:
    import uvicorn

    from friday.ui.server import create_ui_app, find_free_port

    if window:
        try:
            import webview
        except ImportError:
            _default_output(
                "pywebview is not installed. Install optional window support with: "
                'pip install "friday[window]"',
                newline=True,
            )
            raise typer.Exit(code=1)

    chosen_port = port if port > 0 else find_free_port("127.0.0.1")
    token = secrets.token_urlsafe(32)
    url = f"http://127.0.0.1:{chosen_port}/?token={token}"

    lifecycle = AppLifecycle.from_config_files(user_config_path=config_path)

    async def _serve_browser() -> None:
        await lifecycle.startup()
        backend = lifecycle.get_active_llm()
        search_provider = lifecycle.get_active_search()
        ui_app = create_ui_app(
            backend=backend,
            search_provider=search_provider,
            config=lifecycle.config,
            port=chosen_port,
            auth_token=token,
            lifecycle=lifecycle,
        )
        uv_config = uvicorn.Config(
            ui_app,
            host="127.0.0.1",
            port=chosen_port,
            workers=1,
            log_level="warning",
        )
        server = uvicorn.Server(uv_config)
        _default_output(f"Friday UI running at {url} (Press Ctrl+C to quit)", newline=True)
        if not no_browser:
            asyncio.get_running_loop().call_later(0.25, webbrowser.open, url)
        await server.serve()

    if not window:
        try:
            asyncio.run(_serve_browser())
        except KeyboardInterrupt:
            pass
        return

    # Native desktop webview path (pywebview requires main thread on macOS).
    asyncio.run(lifecycle.startup())
    backend = lifecycle.get_active_llm()
    search_provider = lifecycle.get_active_search()
    ui_app = create_ui_app(
        backend=backend,
        search_provider=search_provider,
        config=lifecycle.config,
        port=chosen_port,
        auth_token=token,
        lifecycle=lifecycle,
    )
    server = uvicorn.Server(
        uvicorn.Config(
            ui_app,
            host="127.0.0.1",
            port=chosen_port,
            workers=1,
            log_level="warning",
        )
    )
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()
    try:
        webview.create_window(lifecycle.config.persona.name, url)
        webview.start()
    finally:
        server.should_exit = True
        server_thread.join(timeout=3.0)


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


@app.command("ui")
def ui_command(
    config: Optional[Path] = typer.Option(
        None,
        "--config",
        "-c",
        help="Optional override TOML configuration file.",
    ),
    port: int = typer.Option(
        0,
        "--port",
        "-p",
        help="Port on 127.0.0.1 (0 picks a free port automatically).",
    ),
    no_browser: bool = typer.Option(
        False,
        "--no-browser",
        help="Start the local UI server without opening a browser tab.",
    ),
    window: bool = typer.Option(
        False,
        "--window",
        help="Open in a native window using optional pywebview.",
    ),
) -> None:
    """Launch the local Friday chat UI in your browser (or native window)."""
    _run_ui_command(config, port, no_browser, window)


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
