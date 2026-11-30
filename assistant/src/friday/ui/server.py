"""FastAPI local chat UI server with per-run token auth, strict CORS, and SSE."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
import json
from pathlib import Path
import secrets
import socket
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from friday.core.chat_engine import PageFetcher
from friday.core.config import AssistantConfig
from friday.core.lifecycle import AppLifecycle
from friday.core.stats import ResourceStats, collect_stats
from friday.interfaces.llm import ChatMessage, LLMBackend, Role
from friday.interfaces.search import SearchProvider
from friday.ui.session import SessionManager

STATIC_DIR = Path(__file__).resolve().parent / "static"
StatsCollector = Callable[[str], Any]


class HistoryTurn(BaseModel):
    """Client-supplied chat history turn (for IndexedDB restore or regenerate)."""

    role: Role
    content: str


class ChatRequest(BaseModel):
    """Payload for POST /api/chat."""

    message: str = Field(min_length=1)
    session_id: str = Field(default="default", min_length=1, max_length=128)
    web_search: bool = True
    history: list[HistoryTurn] | None = None


class SessionRequest(BaseModel):
    """Payload for POST /api/stop and POST /api/new."""

    session_id: str = Field(default="default", min_length=1, max_length=128)


def find_free_port(host: str = "127.0.0.1") -> int:
    """Bind an ephemeral TCP socket on localhost to pick a free port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def _format_sse(event_name: str, payload: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def create_ui_app(
    *,
    backend: LLMBackend,
    search_provider: SearchProvider | None = None,
    config: AssistantConfig | None = None,
    port: int = 8000,
    auth_token: str | None = None,
    page_fetcher: PageFetcher | None = None,
    stats_collector: StatsCollector | None = None,
    lifecycle: AppLifecycle | None = None,
) -> FastAPI:
    """Create the FastAPI app bound to localhost with token auth and strict CORS."""
    cfg = config or AssistantConfig()
    token = auth_token or secrets.token_urlsafe(32)
    collector = stats_collector or collect_stats

    active_llm_cfg = cfg.plugins.llm.get_backend_configs().get(cfg.plugins.llm.active)
    model_name = active_llm_cfg.model if active_llm_cfg is not None else "llama3.2:3b"
    ollama_host = active_llm_cfg.host if active_llm_cfg is not None else "http://localhost:11434"

    sessions = SessionManager(
        backend,
        search_provider=search_provider,
        config=cfg,
        page_fetcher=page_fetcher,
        logger=lifecycle.logger if lifecycle is not None else None,
        on_activity=lifecycle.touch_activity if lifecycle is not None else None,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await sessions.close_all()
            if lifecycle is not None:
                await lifecycle.shutdown()
            else:
                await backend.unload()

    app = FastAPI(title="Friday Local UI", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.auth_token = token
    app.state.sessions = sessions

    allowed_origin = f"http://127.0.0.1:{port}"
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[allowed_origin],
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Friday-Token"],
    )

    def require_token(request: Request) -> None:
        provided = request.headers.get("X-Friday-Token") or request.query_params.get("token") or ""
        if not provided or not secrets.compare_digest(provided, token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing access token.",
            )

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/status", dependencies=[Depends(require_token)])
    async def get_status() -> dict[str, Any]:
        stats: ResourceStats = await collector(ollama_host)
        loaded_model = stats.ollama_models[0].name if stats.ollama_models else None
        loaded_ram_mb = (
            round(stats.ollama_models[0].ram_mb, 1) if stats.ollama_models else None
        )
        unload_in = (
            round(stats.ollama_models[0].expires_in_seconds, 1)
            if stats.ollama_models and stats.ollama_models[0].expires_in_seconds is not None
            else None
        )
        return {
            "persona": cfg.persona.name,
            "model": model_name,
            "ollama_reachable": stats.ollama_reachable,
            "loaded_model": loaded_model,
            "loaded_model_ram_mb": loaded_ram_mb,
            "unload_in_seconds": unload_in,
            "friday_ram_mb": round(stats.process.ram_mb, 1),
            "fix_command": "ollama serve",
        }

    @app.post("/api/chat", dependencies=[Depends(require_token)])
    async def post_chat(payload: ChatRequest) -> StreamingResponse:
        session = sessions.get_or_create(payload.session_id)
        sessions.touch_activity()
        restored_history = (
            [ChatMessage(role=t.role, content=t.content) for t in payload.history]
            if payload.history is not None
            else None
        )

        async def event_stream() -> AsyncIterator[str]:
            try:
                async for event in session.stream_turn(
                    payload.message,
                    web_search=payload.web_search,
                    history=restored_history,
                ):
                    yield _format_sse(event.type, event.data)
            finally:
                sessions.touch_activity()

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/stop", dependencies=[Depends(require_token)])
    async def post_stop(payload: SessionRequest) -> dict[str, bool]:
        session = sessions.get(payload.session_id)
        if session is None:
            return {"stopped": False}
        stopped = await session.stop()
        return {"stopped": stopped}

    @app.post("/api/new", dependencies=[Depends(require_token)])
    async def post_new(payload: SessionRequest) -> dict[str, bool]:
        session = sessions.get(payload.session_id)
        if session is not None:
            await session.reset()
        return {"cleared": True}

    return app
