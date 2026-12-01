"""Typer CLI implementing `friday chat`, `friday stats`, and `friday desktop`."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import logging
from pathlib import Path
import sys
from typing import Optional

import typer

from friday import __version__
from friday.core.briefing.builder import BriefingService
from friday.core.briefing.cache import BriefingCache
from friday.core.cache import SearchCache
from friday.core.chat_engine import ChatEngine, PageFetcher
from friday.core.config import AssistantConfig, load_config
from friday.core.lifecycle import AppLifecycle
from friday.core.memory_manager import MemoryManager
from friday.core.reminders.store import ReminderStore
from friday.core.stats import ResourceStats, collect_stats, format_stats, get_process_ram_mb
from friday.core.tasks.service import TaskService
from friday.core.tasks.store import TaskStore
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.interfaces.search import PageContent, SearchProvider

def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"friday {__version__}")
        raise typer.Exit()


def _root_callback(
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Show Friday version and exit.",
    ),
) -> None:
    """Friday CLI."""


app = typer.Typer(
    name="friday",
    help="Friday: lightweight, event-driven local AI assistant.",
    no_args_is_help=True,
)
app.callback()(_root_callback)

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
    user_config_path: Optional[Path] = None,
    memory_manager: MemoryManager | None = None,
    task_service: TaskService | None = None,
    briefing_service: BriefingService | None = None,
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
        memory_manager=memory_manager,
        task_service=task_service,
        briefing_service=briefing_service,
        user_config_path=user_config_path,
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
        try:
            await engine.extract_session_memories()
        except Exception as exc:
            log.warning("Exit memory extraction skipped (%s): %s", type(exc).__name__, exc)
        if memory_manager is not None and memory_manager.store is not None:
            memory_manager.store.close()
        if task_service is not None:
            task_service.store.close()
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
        memory_mgr = MemoryManager(lifecycle.get_memory_store(), lifecycle.config.memory)
        rem_store = ReminderStore(lifecycle.paths.data_dir / "friday_wellness.db")
        rem_store.initialize(lifecycle.config.wellness)
        task_store = TaskStore(lifecycle.paths.data_dir / "friday_tasks.db")
        task_svc = TaskService(task_store, reminder_store=rem_store, config=lifecycle.config.tasks)
        briefing_svc = BriefingService(
            config=lifecycle.config,
            cache=BriefingCache(lifecycle.paths.data_dir / "briefing_cache.json"),
            search_provider=search_provider,
            task_store=task_store,
            reminder_store=rem_store,
            backend=backend,
        )
        lifecycle.touch_activity()
        await run_chat_loop(
            backend,
            search_provider=search_provider,
            config=lifecycle.config,
            on_activity=lifecycle.touch_activity,
            debug=debug,
            logger=lifecycle.logger,
            user_config_path=config_path or lifecycle.paths.user_config_file,
            memory_manager=memory_mgr,
            task_service=task_svc,
            briefing_service=briefing_svc,
        )
    finally:
        await lifecycle.shutdown()


async def _run_stats_command(config_path: Optional[Path]) -> str:
    cfg = load_config(user_config_path=config_path)
    active_llm_cfg = cfg.plugins.llm.get_backend_configs().get(cfg.plugins.llm.active)
    ollama_host = active_llm_cfg.host if active_llm_cfg is not None else "http://localhost:11434"
    stats = await collect_stats(ollama_host)
    return format_stats(stats)


def _run_desktop_cli(
    config_path: Optional[Path],
    *,
    restart: bool = False,
    poses: bool = False,
) -> None:
    """Import Qt desktop entry point lazily and execute it."""
    try:
        if poses:
            from friday.desktop.poses_gallery import launch_poses_gallery

            raise typer.Exit(code=launch_poses_gallery(config_path=config_path))

        from friday.desktop.app import launch_desktop
    except ImportError:
        _default_output(
            'PySide6 is not installed. Install desktop support with: pip install -e ".[desktop]"',
            newline=True,
        )
        raise typer.Exit(code=1)

    raise typer.Exit(code=launch_desktop(config_path=config_path, restart=restart))


@app.command("desktop")
def desktop_command(
    config: Optional[Path] = typer.Option(
        None,
        "--config",
        "-c",
        help="Optional override TOML configuration file.",
    ),
    install_autostart: bool = typer.Option(
        False,
        "--install-autostart",
        help="Install optional login autostart entry and exit.",
    ),
    remove_autostart: bool = typer.Option(
        False,
        "--remove-autostart",
        help="Remove login autostart entry and exit.",
    ),
    restart: bool = typer.Option(
        False,
        "--restart",
        help="Stop any running Friday desktop instance and launch a fresh one.",
    ),
    poses: bool = typer.Option(
        False,
        "--poses",
        help="Open a gallery window showing all character poses for review.",
    ),
) -> None:
    """Launch the native Friday floating desktop character and chat panel."""
    if install_autostart and remove_autostart:
        _default_output("Pass either --install-autostart or --remove-autostart, not both.", newline=True)
        raise typer.Exit(code=2)

    if install_autostart:
        from friday.platform.autostart import get_autostart_manager

        created = get_autostart_manager().enable()
        _default_output(f"Installed login autostart at: {created}", newline=True)
        return

    if remove_autostart:
        from friday.platform.autostart import get_autostart_manager

        removed = get_autostart_manager().disable()
        if removed is not None:
            _default_output(f"Removed login autostart: {removed}", newline=True)
        else:
            _default_output("No login autostart entry found.", newline=True)
        return

    _run_desktop_cli(config, restart=restart, poses=poses)


@app.command("restart")
def restart_command(
    config: Optional[Path] = typer.Option(
        None,
        "--config",
        "-c",
        help="Optional override TOML configuration file.",
    ),
) -> None:
    """Stop any running Friday desktop instance and start a fresh one."""
    _run_desktop_cli(config, restart=True)


@app.command("ui", deprecated=True)
def ui_command() -> None:
    """Deprecated: web UI was replaced by the native desktop app (`friday desktop`)."""
    sys.stderr.write(
        "DeprecationWarning: 'friday ui' has been replaced by the native desktop app. "
        "Please use 'friday desktop' instead.\n"
    )
    sys.stderr.flush()
    raise typer.Exit(code=1)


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
    if "--version" in sys.argv[1:] or "-V" in sys.argv[1:]:
        typer.echo(f"friday {__version__}")
        return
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
