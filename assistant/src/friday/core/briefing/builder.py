"""Rule-based briefing command parser, section assembler, and optional single-call LLM polish."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
import re
from typing import Any, Literal

from friday.core.address import AddressBook
from friday.core.briefing.cache import BriefingCache
from friday.core.briefing.news import HeadlineItem, fetch_headlines
from friday.core.briefing.weather import WeatherError, WeatherReport, fetch_weather
from friday.core.config import AssistantConfig
from friday.core.greetings import time_of_day
from friday.core.reminders.scheduler import next_occurrence_for_reminder
from friday.core.reminders.store import ReminderStore
from friday.core.reminders.tips import TipLibrary
from friday.core.tasks.models import Task
from friday.core.tasks.store import TaskStore
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.interfaces.search import SearchProvider

BriefingAction = Literal["briefing", "weather", "news"]


@dataclass(frozen=True, slots=True)
class BriefingCommand:
    """Parsed rule-based briefing, weather, or headlines command."""

    action: BriefingAction
    city: str = ""
    topic: str = ""


@dataclass(slots=True)
class BriefingData:
    """Complete structured daily briefing assembled for chat or BriefingCard."""

    date_str: str
    greeting_line: str
    weather: WeatherReport | None = None
    weather_error: str = ""
    needs_city: bool = False
    tasks_due: list[Task] = field(default_factory=list)
    tasks_overdue: list[Task] = field(default_factory=list)
    reminders_remaining: int = 0
    headlines: list[HeadlineItem] = field(default_factory=list)
    headlines_error: str = ""
    tip: str = ""
    summary_text: str = ""
    polished: bool = False
    offline_sections: list[str] = field(default_factory=list)
    last_updated: str = ""


_BRIEFING_RE = re.compile(
    r"^(?:please\s+)?(?:show\s+(?:me\s+)?|give\s+me\s+|my\s+)?(?:daily|morning|today'?s)?\s*briefing[?.!]*$",
    re.IGNORECASE,
)
_WEATHER_IN_RE = re.compile(
    r"^(?:please\s+)?(?:(?:what(?:'s|\s+is)\s+the\s+)?(?:weather|forecast)\s+(?:in|for)\s+(.+?))[?.!]*$",
    re.IGNORECASE,
)
_WEATHER_BARE_RE = re.compile(
    r"^(?:please\s+)?(?:(?:what(?:'s|\s+is)\s+the\s+)?(?:weather|weather\s+today|weather\s+forecast)|today'?s\s+weather)[?.!]*$",
    re.IGNORECASE,
)
_HEADLINES_ABOUT_RE = re.compile(
    r"^(?:please\s+)?(?:show\s+|get\s+|latest\s+|top\s+)?(?:headlines|news)\s+(?:about|on|for)\s+(.+?)[?.!]*$",
    re.IGNORECASE,
)
_NEWS_BARE_RE = re.compile(
    r"^(?:please\s+)?(?:(?:show|get|top|latest|today'?s)\s+)?(?:news|headlines)[?.!]*$",
    re.IGNORECASE,
)


def parse_briefing_command(text: str) -> BriefingCommand | None:
    """Parse explicit rule-based briefing/weather/news commands with zero false positives."""
    stripped = text.strip()
    if not stripped:
        return None
    low = stripped.lower()
    if low.startswith(("what does ", "how does ", "why does ", "explain ", "write ", "tell me a story")):
        return None

    if _BRIEFING_RE.match(stripped):
        return BriefingCommand(action="briefing")

    m_w_city = _WEATHER_IN_RE.match(stripped)
    if m_w_city:
        city = " ".join(m_w_city.group(1).strip().split())
        if city:
            return BriefingCommand(action="weather", city=city)

    if _WEATHER_BARE_RE.match(stripped):
        return BriefingCommand(action="weather")

    m_h_topic = _HEADLINES_ABOUT_RE.match(stripped)
    if m_h_topic:
        topic = " ".join(m_h_topic.group(1).strip().split())
        if topic:
            return BriefingCommand(action="news", topic=topic)

    if _NEWS_BARE_RE.match(stripped):
        return BriefingCommand(action="news")

    return None


def reminders_remaining_today(
    reminder_store: ReminderStore | None,
    now: datetime,
    config: AssistantConfig,
) -> int:
    """Count enabled wellness reminders whose next scheduled occurrence lands later today."""
    if reminder_store is None or not config.wellness.enabled:
        return 0
    try:
        reminders = reminder_store.list_reminders()
    except Exception:
        return 0
    count = 0
    for rem in reminders:
        if not rem.enabled or rem.kind == "task" or rem.category == "task":
            continue
        due = next_occurrence_for_reminder(rem, now, config.wellness)
        if due is not None and due.date() == now.date():
            count += 1
    return count


def assemble_briefing_text(data: BriefingData, *, max_headlines: int = 3) -> str:
    """Assemble plain-text briefing cleanly, gracefully omitting any missing sections."""
    lines: list[str] = [data.greeting_line]

    if data.offline_sections:
        stamp = f" (last updated {data.last_updated})" if data.last_updated else ""
        lines.append(f"[Offline — showing cached data for {', '.join(data.offline_sections)}{stamp}]")

    if data.weather is not None:
        w = data.weather
        lines.append(
            f"Weather ({w.city}): {w.temperature:.0f}{w.unit_symbol} {w.condition} "
            f"(High {w.high:.0f}{w.unit_symbol} / Low {w.low:.0f}{w.unit_symbol}, "
            f"rain {w.rain_chance}%)"
        )
    elif data.needs_city:
        lines.append("Weather: No city configured yet.")
    elif data.weather_error:
        lines.append(f"Weather: Unavailable ({data.weather_error})")

    open_total = len(data.tasks_overdue) + len(data.tasks_due)
    if open_total > 0 or data.reminders_remaining > 0:
        parts: list[str] = []
        if open_total > 0:
            over_note = f" ({len(data.tasks_overdue)} overdue)" if data.tasks_overdue else ""
            parts.append(f"{open_total} task{'s' if open_total != 1 else ''} due today{over_note}")
        if data.reminders_remaining > 0:
            parts.append(
                f"{data.reminders_remaining} wellness reminder{'s' if data.reminders_remaining != 1 else ''} left today"
            )
        lines.append("Schedule: " + ", ".join(parts) + ".")

    top_news = data.headlines[:max_headlines]
    if top_news:
        lines.append("Top headlines:")
        for item in top_news:
            link_part = f" ({item.url})" if item.url else ""
            lines.append(f"- {item.title} — {item.source}{link_part}")
    elif data.headlines_error:
        lines.append(f"Headlines: Unavailable ({data.headlines_error})")

    if data.tip:
        lines.append(f"Tip: {data.tip}")

    return "\n".join(lines)


class BriefingService:
    """Coordinates cached daily briefing assembly, live weather/news, and optional LLM polish."""

    def __init__(
        self,
        *,
        config: AssistantConfig,
        cache: BriefingCache,
        search_provider: SearchProvider | None = None,
        task_store: TaskStore | None = None,
        reminder_store: ReminderStore | None = None,
        tip_library: TipLibrary | None = None,
        address_book: AddressBook | None = None,
        backend: LLMBackend | None = None,
        clock: Callable[[], datetime] | None = None,
        weather_fetcher: Any | None = None,
    ) -> None:
        self.config = config
        self.cache = cache
        self.search_provider = search_provider
        self.task_store = task_store
        self.reminder_store = reminder_store
        self.tip_library = tip_library
        self.address_book = address_book
        self.backend = backend
        self._clock = clock or datetime.now
        self._weather_fetcher = weather_fetcher or fetch_weather

    def _greeting_intro(self, now: datetime) -> str:
        tod = time_of_day(now)
        salutation = f"Good {tod}" if tod != "night" else "Good evening"
        template = f"{salutation}, {{name}}! Here is your daily briefing:"
        if self.address_book is not None:
            return self.address_book.format(template)
        return f"{salutation}! Here is your daily briefing:"

    def _daily_tip(self, now: datetime, *, force_refresh: bool = False) -> str:
        if self.tip_library is None:
            return ""
        hit = None if force_refresh else self.cache.get_section("daily_tip", day=now.date(), allow_stale=False)
        if hit is not None and isinstance(hit.value, str) and hit.value:
            return hit.value
        tip = self.tip_library.next_tip("general")
        if tip:
            self.cache.set_section("daily_tip", tip, day=now.date())
        return tip

    async def _polish_summary(self, plain_text: str) -> tuple[str, bool]:
        if not self.config.briefing.use_llm_polish or self.backend is None:
            return plain_text, False
        prompt = [
            ChatMessage(
                role="system",
                content=(
                    "Rewrite this daily briefing into a friendly, natural, concise 4-6 line summary. "
                    "Keep every number, temperature, task count, and headline title accurate."
                ),
            ),
            ChatMessage(role="user", content=plain_text),
        ]
        chunks: list[str] = []
        try:
            async def _run() -> str:
                async for ch in self.backend.chat(prompt, stream=False, temperature=0.4, num_predict=220):
                    chunks.append(ch)
                return "".join(chunks).strip()

            polished = await asyncio.wait_for(_run(), timeout=8.0)
            if polished:
                return polished, True
        except Exception:
            pass
        return plain_text, False

    async def build_briefing(
        self,
        *,
        force_refresh: bool = False,
        city_override: str = "",
        now: datetime | None = None,
    ) -> BriefingData:
        """Build the daily briefing on demand (no background timers or unsolicited LLM calls)."""
        ref = now or self._clock()
        if force_refresh:
            self.cache.invalidate_day(day=ref.date())

        city = (city_override or self.config.briefing.city).strip()
        units = self.config.briefing.units

        weather_coro = (
            self._weather_fetcher(city, units=units, cache=self.cache, force_refresh=force_refresh)
            if city
            else None
        )
        news_coro = fetch_headlines(
            self.search_provider,
            self.config.briefing.news_topics,
            max_items=5,
            cache=self.cache,
            force_refresh=force_refresh,
        )

        weather_report: WeatherReport | None = None
        weather_error = ""
        headlines: list[HeadlineItem] = []
        headlines_error = ""
        headlines_stale = False
        headlines_ts = ""

        if weather_coro is not None:
            w_res, n_res = await asyncio.gather(weather_coro, news_coro, return_exceptions=True)
            if isinstance(w_res, Exception):
                weather_error = str(w_res)
            else:
                weather_report = w_res
        else:
            n_res = await asyncio.gather(news_coro, return_exceptions=True)
            n_res = n_res[0]

        if isinstance(n_res, Exception):
            headlines_error = str(n_res)
        else:
            headlines, headlines_stale, headlines_ts = n_res

        tasks_due: list[Task] = []
        tasks_overdue: list[Task] = []
        if self.task_store is not None:
            tasks_due, tasks_overdue = await asyncio.to_thread(
                self.task_store.list_due_today_and_overdue,
                ref,
            )

        rems_left = await asyncio.to_thread(
            reminders_remaining_today,
            self.reminder_store,
            ref,
            self.config,
        )
        tip = self._daily_tip(ref, force_refresh=force_refresh)

        offline_sections: list[str] = []
        last_updated = ""
        if weather_report is not None and weather_report.offline_stale:
            offline_sections.append("weather")
            last_updated = weather_report.fetched_at
        if headlines_stale:
            offline_sections.append("headlines")
            last_updated = last_updated or headlines_ts
        if not last_updated:
            last_updated = (weather_report.fetched_at if weather_report else "") or headlines_ts or ref.strftime("%Y-%m-%d %H:%M")

        data = BriefingData(
            date_str=ref.date().isoformat(),
            greeting_line=self._greeting_intro(ref),
            weather=weather_report,
            weather_error=weather_error,
            needs_city=(not bool(city)),
            tasks_due=tasks_due,
            tasks_overdue=tasks_overdue,
            reminders_remaining=rems_left,
            headlines=headlines,
            headlines_error=headlines_error,
            tip=tip,
            offline_sections=offline_sections,
            last_updated=last_updated,
        )
        plain = assemble_briefing_text(data, max_headlines=3)
        final_text, polished = await self._polish_summary(plain)
        data.summary_text = final_text
        data.polished = polished
        return data

    async def handle_chat_command(
        self,
        cmd: BriefingCommand,
        *,
        now: datetime | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Handle rule-based briefing / weather / news commands from chat."""
        ref = now or self._clock()
        meta: dict[str, Any] = {"action": cmd.action, "weather_kind": "", "needs_city": False}

        if cmd.action == "briefing":
            data = await self.build_briefing(now=ref)
            if data.weather is not None:
                meta["weather_kind"] = data.weather.condition_kind
            meta["needs_city"] = data.needs_city
            return data.summary_text, meta

        if cmd.action == "weather":
            city = (cmd.city or self.config.briefing.city).strip()
            if not city:
                meta["needs_city"] = True
                return (
                    "What city should I check the weather for? Try 'weather in London' or set it in the Briefing card.",
                    meta,
                )
            try:
                w = await self._weather_fetcher(
                    city,
                    units=self.config.briefing.units,
                    cache=self.cache,
                )
                meta["weather_kind"] = w.condition_kind
                prefix = f"[Offline — last updated {w.fetched_at}] " if w.offline_stale else ""
                line = (
                    f"{prefix}{w.city}: {w.temperature:.0f}{w.unit_symbol}, {w.condition} "
                    f"(High {w.high:.0f}{w.unit_symbol} / Low {w.low:.0f}{w.unit_symbol}, "
                    f"rain chance {w.rain_chance}%)."
                )
                if self.address_book is not None:
                    name = self.address_book.next_name()
                    if name:
                        line = f"{name.capitalize()}, {line[0].lower() + line[1:]}" if not prefix else f"{line} ({name.lower()})"
                return line, meta
            except WeatherError as exc:
                return f"Couldn't fetch weather right now: {exc}", meta

        # cmd.action == "news"
        topics = [cmd.topic] if cmd.topic else list(self.config.briefing.news_topics)
        try:
            items, stale, cached_at = await fetch_headlines(
                self.search_provider,
                topics,
                max_items=5,
                cache=self.cache,
            )
            if not items:
                return "I couldn't find any headlines right now.", meta
            header = f"Top headlines ({', '.join(topics)}):"
            if stale:
                header = f"[Offline — last updated {cached_at}] {header}"
            lines = [header] + [f"- {it.title} — {it.source}" for it in items[:5]]
            return "\n".join(lines), meta
        except Exception as exc:
            return f"Couldn't fetch headlines right now: {exc}", meta
