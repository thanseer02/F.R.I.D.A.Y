"""Open-Meteo weather fetching, geocoding cache, WMO code parsing, and offline fallback."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

import httpx

from friday.core.briefing.cache import BriefingCache

_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# WMO Weather interpretation codes -> (Human label, reaction kind)
_WMO_CODES: dict[int, tuple[str, str]] = {
    0: ("Clear sky", "sunny"),
    1: ("Mainly clear", "sunny"),
    2: ("Partly cloudy", "cloudy"),
    3: ("Overcast", "cloudy"),
    45: ("Foggy", "cloudy"),
    48: ("Depositing rime fog", "cloudy"),
    51: ("Light drizzle", "rain"),
    53: ("Moderate drizzle", "rain"),
    55: ("Dense drizzle", "rain"),
    56: ("Freezing drizzle", "rain"),
    57: ("Dense freezing drizzle", "rain"),
    61: ("Slight rain", "rain"),
    63: ("Moderate rain", "rain"),
    65: ("Heavy rain", "rain"),
    66: ("Freezing rain", "rain"),
    67: ("Heavy freezing rain", "rain"),
    71: ("Slight snow", "snow"),
    73: ("Moderate snow", "snow"),
    75: ("Heavy snow", "snow"),
    77: ("Snow grains", "snow"),
    80: ("Rain showers", "rain"),
    81: ("Moderate rain showers", "rain"),
    82: ("Violent rain showers", "rain"),
    85: ("Snow showers", "snow"),
    86: ("Heavy snow showers", "snow"),
    95: ("Thunderstorm", "storm"),
    96: ("Thunderstorm with hail", "storm"),
    99: ("Severe thunderstorm", "storm"),
}


class WeatherError(RuntimeError):
    """Raised when geocoding or Open-Meteo forecast fetch fails."""


@dataclass(frozen=True, slots=True)
class WeatherReport:
    """Normalized daily weather summary for display and caching."""

    city: str
    temperature: float
    high: float
    low: float
    rain_chance: int
    condition: str
    condition_kind: str  # sunny | rain | cloudy | snow | storm
    unit_symbol: str     # "°C" | "°F"
    fetched_at: str = ""
    from_cache: bool = False
    offline_stale: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(
        cls,
        raw: dict[str, Any],
        *,
        from_cache: bool = False,
        offline_stale: bool = False,
        fetched_at: str = "",
    ) -> WeatherReport:
        return cls(
            city=str(raw.get("city") or ""),
            temperature=float(raw.get("temperature") or 0.0),
            high=float(raw.get("high") or 0.0),
            low=float(raw.get("low") or 0.0),
            rain_chance=int(raw.get("rain_chance") or 0),
            condition=str(raw.get("condition") or "Unknown"),
            condition_kind=str(raw.get("condition_kind") or "cloudy"),
            unit_symbol=str(raw.get("unit_symbol") or "°C"),
            fetched_at=fetched_at or str(raw.get("fetched_at") or ""),
            from_cache=from_cache,
            offline_stale=offline_stale,
        )


def interpret_wmo_code(code: int) -> tuple[str, str]:
    """Map an Open-Meteo WMO code to ``(condition_text, kind)``."""
    return _WMO_CODES.get(int(code), ("Cloudy", "cloudy"))


def parse_open_meteo_forecast(
    city: str,
    payload: dict[str, Any],
    *,
    units: str = "metric",
    fetched_at: str = "",
) -> WeatherReport:
    """Parse Open-Meteo JSON response into ``WeatherReport``."""
    current = payload.get("current") or {}
    daily = payload.get("daily") or {}
    if not isinstance(current, dict) or not isinstance(daily, dict):
        raise WeatherError("Unexpected weather payload structure.")

    temp = current.get("temperature_2m")
    if temp is None:
        raise WeatherError("Missing current temperature in weather payload.")

    code = int(current.get("weather_code") or 0)
    condition, kind = interpret_wmo_code(code)

    highs = daily.get("temperature_2m_max") or [temp]
    lows = daily.get("temperature_2m_min") or [temp]
    precip = daily.get("precipitation_probability_max") or [0]

    high = float(highs[0]) if highs and highs[0] is not None else float(temp)
    low = float(lows[0]) if lows and lows[0] is not None else float(temp)
    rain_pct = int(precip[0]) if precip and precip[0] is not None else 0
    unit_sym = "°F" if units.strip().lower() == "imperial" else "°C"

    return WeatherReport(
        city=city,
        temperature=round(float(temp), 1),
        high=round(high, 1),
        low=round(low, 1),
        rain_chance=max(0, min(100, rain_pct)),
        condition=condition,
        condition_kind=kind,
        unit_symbol=unit_sym,
        fetched_at=fetched_at or datetime.now().strftime("%Y-%m-%d %H:%M"),
        from_cache=False,
        offline_stale=False,
    )


async def fetch_weather(
    city: str,
    *,
    units: str = "metric",
    cache: BriefingCache | None = None,
    force_refresh: bool = False,
    timeout: float = 6.0,
    client: httpx.AsyncClient | None = None,
) -> WeatherReport:
    """Fetch Open-Meteo weather with geocode caching, 30-min cache, and offline fallback."""
    clean_city = " ".join(city.strip().split())
    if not clean_city:
        raise WeatherError("No city configured for weather.")

    norm_units = "imperial" if units.strip().lower() == "imperial" else "metric"
    cache_key = f"weather:{clean_city.lower()}:{norm_units}"

    if cache is not None and not force_refresh:
        hit = cache.get_section(cache_key, allow_stale=False)
        if hit is not None and isinstance(hit.value, dict):
            return WeatherReport.from_dict(
                hit.value,
                from_cache=True,
                offline_stale=False,
                fetched_at=hit.cached_at_iso,
            )

    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=timeout)
    try:
        coords = cache.get_coords(clean_city) if cache is not None else None
        if coords is None:
            geo_resp = await http.get(
                _GEOCODE_URL,
                params={"name": clean_city, "count": 1, "language": "en", "format": "json"},
                timeout=timeout,
            )
            geo_resp.raise_for_status()
            geo_json = geo_resp.json()
            results = geo_json.get("results") or []
            if not results:
                raise WeatherError(f"Could not find coordinates for '{clean_city}'.")
            top = results[0]
            resolved = str(top.get("name") or clean_city)
            country = str(top.get("country_code") or "").strip()
            display_city = f"{resolved}, {country}" if country else resolved
            coords = {
                "city": display_city,
                "lat": float(top["latitude"]),
                "lon": float(top["longitude"]),
            }
            if cache is not None:
                cache.set_coords(clean_city, coords)

        params: dict[str, Any] = {
            "latitude": coords["lat"],
            "longitude": coords["lon"],
            "current": "temperature_2m,weather_code",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "forecast_days": 1,
            "timezone": "auto",
        }
        if norm_units == "imperial":
            params["temperature_unit"] = "fahrenheit"

        fc_resp = await http.get(_FORECAST_URL, params=params, timeout=timeout)
        fc_resp.raise_for_status()
        report = parse_open_meteo_forecast(
            str(coords.get("city") or clean_city),
            fc_resp.json(),
            units=norm_units,
        )
        if cache is not None:
            cached_at = cache.set_section(cache_key, report.to_dict())
            return WeatherReport.from_dict(
                report.to_dict(),
                from_cache=False,
                offline_stale=False,
                fetched_at=cached_at,
            )
        return report
    except Exception as exc:
        if cache is not None:
            stale = cache.get_section(cache_key, allow_stale=True)
            if stale is not None and isinstance(stale.value, dict):
                return WeatherReport.from_dict(
                    stale.value,
                    from_cache=True,
                    offline_stale=True,
                    fetched_at=stale.cached_at_iso,
                )
        if isinstance(exc, WeatherError):
            raise
        raise WeatherError(f"{type(exc).__name__}: {exc}") from exc
    finally:
        if owns_client:
            await http.aclose()
