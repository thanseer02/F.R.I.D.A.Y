"""Daily briefing engine: Open-Meteo weather, DuckDuckGo news, section cache, and assembler."""

from friday.core.briefing.builder import (
    BriefingCommand,
    BriefingData,
    BriefingService,
    assemble_briefing_text,
    parse_briefing_command,
    reminders_remaining_today,
)
from friday.core.briefing.cache import BriefingCache, CachedEntry
from friday.core.briefing.news import HeadlineItem, fetch_headlines
from friday.core.briefing.weather import (
    WeatherError,
    WeatherReport,
    fetch_weather,
    interpret_wmo_code,
    parse_open_meteo_forecast,
)

__all__ = [
    "BriefingCache",
    "BriefingCommand",
    "BriefingData",
    "BriefingService",
    "CachedEntry",
    "HeadlineItem",
    "WeatherError",
    "WeatherReport",
    "assemble_briefing_text",
    "fetch_headlines",
    "fetch_weather",
    "interpret_wmo_code",
    "parse_briefing_command",
    "parse_open_meteo_forecast",
    "reminders_remaining_today",
]
