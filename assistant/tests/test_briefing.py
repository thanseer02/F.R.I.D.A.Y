"""Unit, integration, and offscreen Qt smoke tests for PHASE BRIEFING."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import datetime, timedelta
import json
from pathlib import Path

import httpx
import pytest
from PySide6.QtWidgets import QApplication

from friday.core.address import AddressBook
from friday.core.briefing.builder import (
    BriefingData,
    BriefingService,
    assemble_briefing_text,
    parse_briefing_command,
)
from friday.core.briefing.cache import BriefingCache
from friday.core.briefing.news import HeadlineItem, fetch_headlines
from friday.core.briefing.weather import (
    WeatherError,
    WeatherReport,
    fetch_weather,
    parse_open_meteo_forecast,
)
from friday.core.chat_engine import ChatEngine
from friday.core.config import AssistantConfig, BriefingSection, WellnessSection
from friday.core.reminders.store import ReminderStore
from friday.core.reminders.tips import TipLibrary
from friday.core.tasks.store import TaskStore
from friday.desktop.animator import CharacterAnimator
from friday.desktop.briefing_card import BriefingCard
from friday.desktop.bubble import SpeechBubble
from friday.desktop.character import CharacterWidget
from friday.desktop.character.poses import POSES
from friday.desktop.chat_panel import ChatPanel
from friday.desktop.greeting_controller import GreetingController
from friday.desktop.theme import DARK_PALETTE
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.interfaces.search import SearchError, SearchProvider, SearchResult


class _FakeSearchProvider(SearchProvider):
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: int = 0

    async def search(self, query: str, n: int = 3) -> list[SearchResult]:
        return await self.search_news(query, n=n)

    async def search_news(self, query: str, n: int = 5) -> list[SearchResult]:
        self.calls += 1
        if self.fail:
            raise SearchError("offline")
        return [
            SearchResult(
                title=f"{query.title()} breakthrough headline {i}",
                url=f"https://news.example.com/{query}/{i}",
                snippet="Example News",
            )
            for i in range(1, 5)
        ][:n]


class _FakeLLM(LLMBackend):
    def __init__(self, reply: str = "Polished morning briefing!") -> None:
        self.reply = reply
        self.calls: int = 0

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        stream: bool = True,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        num_ctx: int | None = None,
    ) -> AsyncIterator[str]:
        self.calls += 1
        yield self.reply

    async def unload(self) -> None:
        return None


def test_weather_parsing_clear_rain_and_error() -> None:
    clear_payload = {
        "current": {"temperature_2m": 24.3, "weather_code": 0},
        "daily": {
            "temperature_2m_max": [27.0],
            "temperature_2m_min": [16.5],
            "precipitation_probability_max": [5],
        },
    }
    w_clear = parse_open_meteo_forecast("Bengaluru, IN", clear_payload, units="metric")
    assert w_clear.condition == "Clear sky"
    assert w_clear.condition_kind == "sunny"
    assert w_clear.unit_symbol == "°C"
    assert w_clear.rain_chance == 5

    rain_payload = {
        "current": {"temperature_2m": 54.0, "weather_code": 63},
        "daily": {
            "temperature_2m_max": [58.0],
            "temperature_2m_min": [47.0],
            "precipitation_probability_max": [85],
        },
    }
    w_rain = parse_open_meteo_forecast("London, GB", rain_payload, units="imperial")
    assert w_rain.condition == "Moderate rain"
    assert w_rain.condition_kind == "rain"
    assert w_rain.unit_symbol == "°F"
    assert w_rain.rain_chance == 85

    with pytest.raises(WeatherError):
        parse_open_meteo_forecast("Nowhere", {"current": {}})


@pytest.mark.asyncio
async def test_weather_geocode_cached_once_and_offline_fallback(tmp_path: Path) -> None:
    calls: list[str] = []
    fail_mode = False

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host + request.url.path)
        if fail_mode:
            raise httpx.ConnectError("network unreachable", request=request)
        if "geocoding-api" in request.url.host:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"name": "London", "country_code": "GB", "latitude": 51.5, "longitude": -0.12}
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "current": {"temperature_2m": 14.0, "weather_code": 61},
                "daily": {
                    "temperature_2m_max": [16.0],
                    "temperature_2m_min": [9.0],
                    "precipitation_probability_max": [70],
                },
            },
        )

    t_clock = [1000.0]
    cache = BriefingCache(tmp_path / "bcache.json", section_ttl_seconds=1800.0, epoch_fn=lambda: t_clock[0])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        w1 = await fetch_weather("London", cache=cache, client=client)
        assert w1.city == "London, GB"
        assert w1.condition_kind == "rain"
        assert not w1.from_cache
        assert len(calls) == 2  # 1 geocode + 1 forecast

        # Within 30 min TTL: served directly from cache (0 network calls)
        t_clock[0] += 600.0
        w2 = await fetch_weather("London", cache=cache, client=client)
        assert w2.from_cache
        assert not w2.offline_stale
        assert len(calls) == 2

        # Expired TTL + network failure -> falls back cleanly to offline stale cache, NO repeat geocode!
        t_clock[0] += 1500.0
        fail_mode = True
        w3 = await fetch_weather("London", cache=cache, client=client)
        assert w3.offline_stale is True
        assert w3.city == "London, GB"
        assert len(calls) == 3  # forecast retried using cached coords only, no geocode!


@pytest.mark.asyncio
async def test_news_and_cache_ttl_and_per_day_rollover(tmp_path: Path) -> None:
    epoch = [1000.0]
    now_box = [datetime(2026, 12, 1, 9, 0)]
    cache = BriefingCache(
        tmp_path / "bcache.json",
        section_ttl_seconds=1800.0,
        epoch_fn=lambda: epoch[0],
        now_fn=lambda: now_box[0],
    )
    provider = _FakeSearchProvider()

    items, stale, _ = await fetch_headlines(provider, ["technology", "world"], max_items=5, cache=cache)
    assert len(items) == 5
    assert not stale
    assert provider.calls == 2

    # Within 30 min same day -> cached (0 search calls)
    epoch[0] += 100.0
    items2, stale2, _ = await fetch_headlines(provider, ["technology", "world"], max_items=5, cache=cache)
    assert len(items2) == 5
    assert not stale2
    assert provider.calls == 2

    # Next day -> fresh fetch even if < 30 min elapsed
    now_box[0] = datetime(2026, 12, 2, 9, 5)
    assert not cache.is_skipped_today()
    items3, _, _ = await fetch_headlines(provider, ["technology", "world"], max_items=5, cache=cache)
    assert len(items3) == 5
    assert provider.calls == 4

    # Offline fallback returns cached headlines cleanly
    provider.fail = True
    epoch[0] += 2000.0
    items_off, stale_off, _ = await fetch_headlines(provider, ["technology", "world"], max_items=5, cache=cache)
    assert stale_off is True
    assert len(items_off) == 5


@pytest.mark.asyncio
async def test_builder_handles_missing_sections_and_llm_polish_off_vs_on(tmp_path: Path) -> None:
    empty_data = BriefingData(date_str="2026-12-01", greeting_line="Good morning, boss!")
    txt = assemble_briefing_text(empty_data)
    assert "Good morning, boss!" in txt

    cache = BriefingCache(tmp_path / "c.json")
    llm = _FakeLLM("Friendly short polished summary.")

    # use_llm_polish = False by default -> ZERO LLM calls!
    cfg_off = AssistantConfig(briefing=BriefingSection(enabled=True, city="", use_llm_polish=False))
    svc_off = BriefingService(config=cfg_off, cache=cache, backend=llm, search_provider=None)
    b1 = await svc_off.build_briefing()
    assert b1.needs_city is True
    assert b1.polished is False
    assert llm.calls == 0

    # use_llm_polish = True -> ONE short LLM polish call
    cfg_on = AssistantConfig(briefing=BriefingSection(enabled=True, city="", use_llm_polish=True))
    svc_on = BriefingService(config=cfg_on, cache=cache, backend=llm, search_provider=_FakeSearchProvider())
    b2 = await svc_on.build_briefing()
    assert b2.polished is True
    assert b2.summary_text == "Friendly short polished summary."
    assert llm.calls == 1


@pytest.mark.parametrize(
    "text,expected",
    [
        ("briefing", ("briefing", "", "")),
        ("daily briefing", ("briefing", "", "")),
        ("weather", ("weather", "", "")),
        ("weather in London", ("weather", "London", "")),
        ("what's the weather in New York?", ("weather", "New York", "")),
        ("news", ("news", "", "")),
        ("headlines about AI", ("news", "", "AI")),
    ],
)
def test_parse_briefing_commands(text: str, expected: tuple[str, str, str]) -> None:
    cmd = parse_briefing_command(text)
    assert cmd is not None
    assert (cmd.action, cmd.city, cmd.topic) == expected


@pytest.mark.parametrize(
    "chat_text",
    [
        "what does weather mean?",
        "how does weather forecasting work?",
        "write a poem about rain and sun",
        "tell me a story about London",
        "explain Python async caching",
    ],
)
def test_non_command_chat_not_captured_by_briefing_parser(chat_text: str) -> None:
    assert parse_briefing_command(chat_text) is None


@pytest.mark.asyncio
async def test_chat_engine_briefing_and_weather_props(tmp_path: Path) -> None:
    async def _sunny_fetch(city: str, **kwargs) -> WeatherReport:
        return WeatherReport(
            city=f"{city}, GB",
            temperature=23.0,
            high=25.0,
            low=14.0,
            rain_chance=0,
            condition="Clear sky",
            condition_kind="sunny",
            unit_symbol="°C",
            fetched_at="2026-12-01 09:00",
        )

    cfg = AssistantConfig(briefing=BriefingSection(enabled=True, city="London", use_llm_polish=False))
    llm = _FakeLLM()
    svc = BriefingService(
        config=cfg,
        cache=BriefingCache(tmp_path / "bc.json"),
        search_provider=_FakeSearchProvider(),
        address_book=AddressBook(names=["boss"], frequency="always"),
        weather_fetcher=_sunny_fetch,
    )
    engine = ChatEngine(llm, config=cfg, briefing_service=svc)

    events = [ev async for ev in engine.send_message("weather in London")]
    assert events[-1].data.get("briefing_command") is True
    assert events[-1].data.get("weather_kind") == "sunny"
    assert "Clear sky" in events[-1].data.get("reply", "")
    assert llm.calls == 0


def test_briefing_card_offscreen_smoke_and_greeting_chip(tmp_path: Path) -> None:
    qt_app = QApplication.instance() or QApplication([])
    now = datetime(2026, 12, 1, 9, 0)

    cfg = AssistantConfig(briefing=BriefingSection(enabled=True, city="", auto_show=False))
    animator = CharacterAnimator()
    character = CharacterWidget(animator=animator, palette=DARK_PALETTE, position_file=tmp_path / "pos.json")
    panel = ChatPanel(DARK_PALETTE)
    bubble = SpeechBubble(DARK_PALETTE)
    addr = AddressBook(names=["sir"], frequency="always")
    cache = BriefingCache(tmp_path / "b.json", now_fn=lambda: now)

    try:
        # 1. Startup greeting shows "Daily briefing" chip without auto-opening
        gc = GreetingController(
            config=cfg,
            character=character,
            panel=panel,
            bubble=bubble,
            session_state_path=tmp_path / "sess.json",
            address_book=addr,
            briefing_skipped_fn=cache.is_skipped_today,
        )
        auto_fired: list[bool] = []
        gc.briefing_auto_requested.connect(lambda: auto_fired.append(True))
        gc.trigger_startup_greeting(now=now)
        assert "Daily briefing" in panel._all_suggestions
        assert auto_fired == []

        # 2. Render BriefingCard with fake data including weather, headlines, tip, and offline notice
        card = panel.briefing_card
        fake_data = BriefingData(
            date_str="2026-12-01",
            greeting_line="Good morning, sir! Here is your daily briefing:",
            weather=WeatherReport(
                city="London, GB",
                temperature=12.0,
                high=15.0,
                low=8.0,
                rain_chance=80,
                condition="Moderate rain",
                condition_kind="rain",
                unit_symbol="°C",
                fetched_at="2026-12-01 08:30",
                from_cache=True,
                offline_stale=True,
            ),
            needs_city=False,
            reminders_remaining=4,
            headlines=[
                HeadlineItem(title="Local AI speeds up", source="Tech Daily", url="https://example.com/1"),
                HeadlineItem(title="Quantum step forward", source="Science Wire", url="https://example.com/2"),
            ],
            tip="Take a 2-minute stretch break.",
            offline_sections=["weather"],
            last_updated="2026-12-01 08:30",
        )
        panel.show_briefing()
        card.set_briefing(fake_data)
        panel.show()
        qt_app.processEvents()

        assert card._offline_lbl.isVisible()
        assert "Local AI speeds up" in " ".join(lbl.text() for lbl in card.findChildren(type(card._offline_lbl)))
        assert "sunny" in POSES and "rain" in POSES
    finally:
        panel.close()
        bubble.close()
        character.close()
