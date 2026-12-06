"""The weather of one day, as the dashboard, the calendars and suggestions use it.

- Today up to FORECAST_DAYS ahead: the live forecast for the user's place (cached one hour).
- Later days: what the weather usually is there around that date, from the last HISTORY_YEARS
  years of recorded weather (Open-Meteo archive), marked as source "history".

Nothing is stored per plan: the window rolls, so a day in three weeks shows the usual weather
today and the forecast once it is FORECAST_DAYS days away (Michael, 2026-12-06).
"""

import json
import logging
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta

import httpx
import redis.asyncio as aioredis

from app.config import get_settings
from app.services.weather_service import (
    WMO_CODES,
    WeatherData,
    WeatherService,
    WeatherServiceError,
)
from app.utils.redis_lock import get_redis

logger = logging.getLogger(__name__)

FORECAST_DAYS = 7
HISTORY_YEARS = 5
HISTORY_WINDOW_DAYS = 3  # days either side of the date that count as "around that date"
RAINY_DAY_MM = 1.0  # a recorded day with at least this much rain counts as a rainy day
UMBRELLA_CHANCE = 50  # from this chance of rain, the dashboard says to take an umbrella

FORECAST_CACHE_TTL = 3600
HISTORY_CACHE_TTL = 60 * 60 * 24 * 30
CACHE_PREFIX = "dayweather:"

# WMO codes for rain, drizzle, showers and thunderstorms.
RAIN_CODES = frozenset({51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99})


@dataclass
class DayWeather:
    date: str
    temp_min: float
    temp_max: float
    precipitation_chance: int
    condition: str
    condition_code: int
    source: str  # "forecast" or "history"
    humidity: int | None = None
    wind_speed: float | None = None
    uv_index: float | None = None

    @property
    def umbrella(self) -> bool:
        return self.precipitation_chance >= UMBRELLA_CHANCE or self.condition_code in RAIN_CODES


def to_weather_data(day: DayWeather) -> WeatherData:
    """The day's weather in the shape outfit suggestions take, for the whole day."""
    return WeatherData(
        temperature=round((day.temp_min + day.temp_max) / 2, 1),
        feels_like=round(day.temp_max, 1),
        humidity=day.humidity if day.humidity is not None else 50,
        precipitation_chance=day.precipitation_chance,
        precipitation_mm=0,
        wind_speed=day.wind_speed if day.wind_speed is not None else 0,
        condition=day.condition,
        condition_code=day.condition_code,
        is_day=True,
        uv_index=day.uv_index if day.uv_index is not None else 0,
        timestamp=datetime.utcnow(),
        temp_min=day.temp_min,
        temp_max=day.temp_max,
        window_min=day.temp_min,
        window_max=day.temp_max,
    )


async def _cache_get(key: str) -> object | None:
    try:
        raw = await (await get_redis()).get(key)
    except aioredis.RedisError:
        return None
    return json.loads(raw) if raw else None


async def _cache_set(key: str, value: object, ttl: int) -> None:
    try:
        await (await get_redis()).set(key, json.dumps(value), ex=ttl)
    except aioredis.RedisError:
        logger.debug("Redis unavailable for day weather cache write")


async def _forecast(lat: float, lon: float) -> list[DayWeather]:
    key = f"{CACHE_PREFIX}forecast:{round(lat, 2)},{round(lon, 2)}"
    cached = await _cache_get(key)
    if isinstance(cached, list):
        return [DayWeather(**d) for d in cached]
    days = await WeatherService().get_daily_forecast(lat, lon, days=FORECAST_DAYS + 1)
    result = [
        DayWeather(
            date=d.date,
            temp_min=d.temp_min,
            temp_max=d.temp_max,
            precipitation_chance=int(d.precipitation_chance or 0),
            condition=d.condition,
            condition_code=d.condition_code,
            source="forecast",
            humidity=d.humidity,
            wind_speed=d.wind_speed,
            uv_index=d.uv_index,
        )
        for d in days
    ]
    await _cache_set(key, [asdict(d) for d in result], FORECAST_CACHE_TTL)
    return result


def _same_day_in(year: int, day: date) -> date:
    try:
        return day.replace(year=year)
    except ValueError:  # 29 February in a common year
        return day.replace(year=year, day=28)


def _near(recorded: date, day: date) -> bool:
    return any(
        abs((recorded - _same_day_in(year, day)).days) <= HISTORY_WINDOW_DAYS
        for year in (recorded.year - 1, recorded.year, recorded.year + 1)
    )


def _value(daily: dict, name: str, i: int):
    values = daily.get(name) or []
    return values[i] if i < len(values) else None


def summarise_history(day: date, daily: dict) -> DayWeather | None:
    """Usual weather around this calendar date from recorded daily values."""
    highs, lows, rainy, codes = [], [], [], []
    for i, raw in enumerate(daily.get("time", [])):
        if not _near(date.fromisoformat(raw), day):
            continue
        high = _value(daily, "temperature_2m_max", i)
        low = _value(daily, "temperature_2m_min", i)
        rain = _value(daily, "precipitation_sum", i)
        code = _value(daily, "weather_code", i)
        if high is None or low is None:
            continue
        highs.append(high)
        lows.append(low)
        rainy.append((rain or 0) >= RAINY_DAY_MM)
        if code is not None:
            codes.append(int(code))
    if not highs:
        return None
    code = Counter(codes).most_common(1)[0][0] if codes else 0
    return DayWeather(
        date=day.isoformat(),
        temp_min=round(sum(lows) / len(lows), 1),
        temp_max=round(sum(highs) / len(highs), 1),
        precipitation_chance=round(100 * sum(rainy) / len(rainy)),
        condition=WMO_CODES.get(code, "unknown"),
        condition_code=code,
        source="history",
    )


async def _history(lat: float, lon: float, day: date, today: date) -> DayWeather | None:
    key = f"{CACHE_PREFIX}history:{round(lat, 2)},{round(lon, 2)}:{day.month:02d}-{day.day:02d}"
    cached = await _cache_get(key)
    if isinstance(cached, dict):
        return DayWeather(**{**cached, "date": day.isoformat()})
    window = timedelta(days=HISTORY_WINDOW_DAYS)
    start = _same_day_in(day.year - HISTORY_YEARS, day) - window
    # The archive lags a few days behind today.
    end = min(_same_day_in(day.year - 1, day) + window, today - timedelta(days=5))
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "daily": ["temperature_2m_max", "temperature_2m_min", "precipitation_sum", "weather_code"],
        "timezone": "auto",
    }
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
        try:
            response = await client.get(
                f"{get_settings().openmeteo_archive_url}/archive", params=params
            )
            response.raise_for_status()
            daily = response.json().get("daily", {})
        except httpx.HTTPError as e:
            raise WeatherServiceError(f"Failed to fetch weather history: {e}") from None
    result = summarise_history(day, daily)
    if result is not None:
        await _cache_set(key, asdict(result), HISTORY_CACHE_TTL)
    return result


async def get_day_weather(lat: float, lon: float, day: date, today: date) -> DayWeather | None:
    """The weather of a day from today on: forecast within FORECAST_DAYS, usual weather after.

    None for a past day or when nothing is known. Raises WeatherServiceError when the
    weather service cannot be reached.
    """
    ahead = (day - today).days
    if ahead < 0:
        return None
    if ahead <= FORECAST_DAYS:
        return next((d for d in await _forecast(lat, lon) if d.date == day.isoformat()), None)
    return await _history(lat, lon, day, today)


__all__ = [
    "FORECAST_DAYS",
    "DayWeather",
    "get_day_weather",
    "summarise_history",
    "to_weather_data",
]
