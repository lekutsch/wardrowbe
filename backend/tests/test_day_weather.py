"""The weather of a day: live forecast up to 7 days ahead (rolling), the usual weather of that
date after, and the umbrella hint (Michael, 2026-12-06)."""

from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.services import day_weather
from app.services.day_weather import DayWeather, get_day_weather, summarise_history
from app.services.recommendation_service import RecommendationService

TODAY = date(2026, 12, 4)
API = "/api/v1"


def _day(day: date, source="forecast", chance=10, code=1) -> DayWeather:
    return DayWeather(
        date=day.isoformat(),
        temp_min=2.0,
        temp_max=8.0,
        precipitation_chance=chance,
        condition="mostly sunny",
        condition_code=code,
        source=source,
    )


def _forecast_from(today: date) -> list[DayWeather]:
    return [_day(today + timedelta(days=i)) for i in range(day_weather.FORECAST_DAYS + 1)]


class TestWhichWeather:
    async def test_forecast_up_to_seven_days_history_after(self):
        history = AsyncMock(side_effect=lambda lat, lon, day, today: _day(day, "history"))
        with (
            patch.object(day_weather, "_forecast", AsyncMock(return_value=_forecast_from(TODAY))),
            patch.object(day_weather, "_history", history),
        ):
            for ahead in range(8):
                got = await get_day_weather(48.1, 11.6, TODAY + timedelta(days=ahead), TODAY)
                assert got.source == "forecast", ahead
            later = await get_day_weather(48.1, 11.6, TODAY + timedelta(days=8), TODAY)
            assert later.source == "history"
            assert await get_day_weather(48.1, 11.6, TODAY - timedelta(days=1), TODAY) is None

    async def test_the_window_rolls(self):
        """A day ten days away shows the usual weather; three days later, the real forecast."""
        day = TODAY + timedelta(days=10)
        history = AsyncMock(side_effect=lambda lat, lon, d, today: _day(d, "history"))
        with patch.object(day_weather, "_history", history):
            with patch.object(
                day_weather, "_forecast", AsyncMock(return_value=_forecast_from(TODAY))
            ):
                assert (await get_day_weather(1, 1, day, TODAY)).source == "history"
            later = TODAY + timedelta(days=3)
            with patch.object(
                day_weather, "_forecast", AsyncMock(return_value=_forecast_from(later))
            ):
                assert (await get_day_weather(1, 1, day, later)).source == "forecast"


class TestUsualWeather:
    def _records(self, around: date, years=5):
        daily = {"time": [], "temperature_2m_max": [], "temperature_2m_min": [],
                 "precipitation_sum": [], "weather_code": []}  # fmt: skip
        for back in range(1, years + 1):
            centre = around.replace(year=around.year - back)
            for offset in range(-10, 11):
                d = centre + timedelta(days=offset)
                near = abs(offset) <= day_weather.HISTORY_WINDOW_DAYS
                daily["time"].append(d.isoformat())
                daily["temperature_2m_max"].append(6.0 if near else 30.0)
                daily["temperature_2m_min"].append(0.0 if near else 20.0)
                # Rain on the date itself and the day after in every year: 2 of 7 days.
                daily["precipitation_sum"].append(4.0 if offset in (0, 1) else 0.0)
                daily["weather_code"].append(61 if offset in (0, 1) else 3)
        return daily

    def test_averages_the_days_around_the_date(self):
        day = date(2027, 2, 10)
        usual = summarise_history(day, self._records(day))
        assert usual.source == "history"
        assert usual.date == "2027-02-10"
        assert (usual.temp_min, usual.temp_max) == (0.0, 6.0)
        assert usual.precipitation_chance == round(100 * 2 / 7)
        assert usual.condition_code == 3 and usual.condition == "cloudy"
        assert usual.umbrella is False

    def test_year_end_and_leap_day(self):
        new_year = date(2027, 1, 1)
        assert summarise_history(new_year, self._records(new_year)).temp_max == 6.0
        leap = date(2028, 2, 29)
        assert summarise_history(leap, self._records(date(2028, 2, 28))) is not None

    def test_nothing_recorded(self):
        assert summarise_history(TODAY, {"time": []}) is None

    async def test_asks_the_archive_for_the_last_five_years(self):
        day = date(2027, 3, 20)
        seen = {}

        async def fake_get(self, url, params=None):
            seen.update(url=url, **params)
            return httpx.Response(
                200,
                json={"daily": self_records},
                request=httpx.Request("GET", url),
            )

        self_records = self._records(day)
        with (
            patch.object(day_weather, "_cache_get", AsyncMock(return_value=None)),
            patch.object(day_weather, "_cache_set", AsyncMock()),
            patch("httpx.AsyncClient.get", fake_get),
        ):
            usual = await get_day_weather(48.1, 11.6, day, TODAY)
        assert seen["url"].startswith("https://archive-api.open-meteo.com/")
        assert seen["start_date"] == "2022-03-17"
        assert seen["end_date"] == "2026-03-23"
        assert usual.source == "history" and usual.temp_max == 6.0


class TestUmbrella:
    @pytest.mark.parametrize(
        ("chance", "code", "umbrella"),
        [(10, 1, False), (49, 3, False), (50, 3, True), (20, 61, True), (0, 95, True)],
    )
    def test_rain_likely_or_raining(self, chance, code, umbrella):
        assert _day(TODAY, chance=chance, code=code).umbrella is umbrella


class TestDayEndpoint:
    async def test_gives_the_day_with_source_and_umbrella(
        self, client, db_session, test_user, auth_headers
    ):
        test_user.location_lat, test_user.location_lon = 48.1, 11.6
        await db_session.commit()
        tomorrow = date.today() + timedelta(days=1)
        rainy = _day(tomorrow, chance=80, code=63)
        with patch.object(day_weather, "get_day_weather", AsyncMock(return_value=rainy)):
            r = await client.get(f"{API}/weather/day/{tomorrow}", headers=auth_headers)
        assert r.status_code == 200, r.text
        assert r.json()["source"] == "forecast"
        assert r.json()["umbrella"] is True

        past = date.today() - timedelta(days=2)
        r = await client.get(f"{API}/weather/day/{past}", headers=auth_headers)
        assert r.status_code == 200 and r.json() is None

    async def test_needs_a_location(self, client, db_session, test_user, auth_headers):
        test_user.location_lat = test_user.location_lon = test_user.location_name = None
        await db_session.commit()
        r = await client.get(f"{API}/weather/day/{date.today()}", headers=auth_headers)
        assert r.status_code == 400
        assert r.json()["error_code"] == "LOCATION_NOT_SET"


class TestSuggestionsUseTheDay:
    async def test_a_later_day_is_suggested_for_that_day_s_weather(self, db_session, test_user):
        test_user.location_lat, test_user.location_lon = 48.1, 11.6
        await db_session.refresh(test_user, ["preferences"])
        later = date.today() + timedelta(days=30)
        usual = _day(later, "history", chance=70, code=61)
        usual.temp_min, usual.temp_max = -4.0, 2.0
        seen = {}

        class Stop(Exception):
            pass

        def capture(weather, *args, **kwargs):
            seen["weather"] = weather
            raise Stop

        service = RecommendationService(db_session)
        service.weather_service = AsyncMock()
        with (
            patch.object(day_weather, "get_day_weather", AsyncMock(return_value=usual)) as got,
            patch(
                "app.services.recommendation_service.stays_above_hot_threshold",
                side_effect=capture,
            ),
            pytest.raises(Stop),
        ):
            await service.generate_recommendation(
                user=test_user, occasion="casual", scheduled_date=later
            )
        assert got.await_args.args[2] == later
        assert seen["weather"].temperature == -1.0
        assert seen["weather"].precipitation_chance == 70
        service.weather_service.get_current_weather.assert_not_awaited()
