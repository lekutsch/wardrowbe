"""Outfit suggestions whose AI answer was cut off, unreadable, or failed for another reason.

Every one of these used to reach the person as "AI service is currently unavailable", also
when the AI had answered and the answer had only been cut off at the token limit (Gemini 3
Flash thinks in full and thinking shares AI_MAX_TOKENS with the answer).
"""

import json
import logging
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import pytest
import yaml

from app.models.item import ClothingItem, ItemStatus
from app.services.ai_service import (
    GENERATION_FAILURE_CODES,
    AIService,
    AIUnusableResponseError,
    TextGenerationResult,
    _AIProviderResponseError,
    generation_failure_code,
)
from app.services.day_weather import DayWeather
from app.services.recommendation_service import (
    RecommendationService,
    complete_outfits_of_cut_off_answer,
)
from app.services.weather_service import WeatherData
from app.utils.timezone import get_user_today

REPO_ROOT = Path(__file__).resolve().parents[2]
MESSAGES = REPO_ROOT / "frontend" / "messages"


class _ComposeLoader(yaml.SafeLoader):
    """Reads compose override files, whose !reset and !override tags are compose-only."""


_ComposeLoader.add_multi_constructor("!", lambda loader, suffix, node: None)

REQUEST = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")

OUTFIT_1 = {"items": [1, 2, 3], "headline": "Rainy {city} day", "styling_tip": 'Say "hi"'}
OUTFIT_2 = {"items": [1, 2, 3], "headline": "Second", "highlights": ["a", "b"]}


def _cut_off(*complete: dict, tail: str = '{"items": [1, 2], "headline": "Thi') -> str:
    body = ",\n    ".join(json.dumps(o) for o in complete)
    return '```json\n{\n  "outfits": [\n    ' + body + ",\n    " + tail


class TestCutOffAnswers:
    def test_complete_outfits_before_the_cut_are_kept(self):
        assert complete_outfits_of_cut_off_answer(_cut_off(OUTFIT_1, OUTFIT_2)) == [
            OUTFIT_1,
            OUTFIT_2,
        ]

    def test_cut_inside_a_string_with_braces_keeps_the_earlier_outfit(self):
        content = _cut_off(OUTFIT_1, tail='{"items": [2], "styling_tip": "use { and } carefu')
        assert complete_outfits_of_cut_off_answer(content) == [OUTFIT_1]

    def test_nothing_complete_gives_nothing(self):
        assert complete_outfits_of_cut_off_answer('```json\n{"outfits": [{"items": [1, ') == []
        assert complete_outfits_of_cut_off_answer("I think the best outfit is") == []

    def test_outfit_without_items_is_not_kept(self):
        assert complete_outfits_of_cut_off_answer(_cut_off({"headline": "x"})) == []

    def test_multi_outfit_parse_uses_what_the_cut_off_answer_holds(self):
        service = RecommendationService(db=None)
        assert service._parse_multi_outfit_response(_cut_off(OUTFIT_1)) == [OUTFIT_1]

    def test_unreadable_answer_still_raises_with_its_end_in_the_message(self):
        service = RecommendationService(db=None)
        with pytest.raises(ValueError, match="I think"):
            service._parse_multi_outfit_response("```json\nI think the best outfit is")

    @pytest.mark.parametrize(
        "content",
        [
            '```json\n{"outfits": [{"items": [1, 2, 3]}]}',  # closing fence never came
            '```json\n{"outfits": [{"items": [1, 2, 3],}],}\n```',  # trailing commas
        ],
    )
    def test_fence_and_trailing_comma_variants_parse_whole(self, content):
        service = RecommendationService(db=None)
        assert service._parse_multi_outfit_response(content) == [{"items": [1, 2, 3]}]


def _http_error(status: int, body: dict | None = None) -> httpx.HTTPStatusError:
    response = httpx.Response(status, json=body or {}, request=REQUEST)
    return httpx.HTTPStatusError("error", request=REQUEST, response=response)


class TestFailureCodes:
    @pytest.mark.parametrize(
        ("exc", "code"),
        [
            (_http_error(402), "AI_CREDIT_EXHAUSTED"),
            (_http_error(401), "AI_KEY_REJECTED"),
            (_http_error(429), "AI_RATE_LIMITED"),
            (_http_error(408), "AI_ANSWER_TIMEOUT"),
            (
                _http_error(400, {"error": {"message": "x is not a valid model ID"}}),
                "AI_MODEL_NOT_FOUND",
            ),
            (_http_error(502), "AI_REQUEST_FAILED"),
            (_AIProviderResponseError("Insufficient credits"), "AI_CREDIT_EXHAUSTED"),
            (_AIProviderResponseError("upstream overloaded"), "AI_REQUEST_FAILED"),
            (httpx.ReadTimeout("slow", request=REQUEST), "AI_ANSWER_TIMEOUT"),
            (httpx.ConnectError("down", request=REQUEST), "AI_UNREACHABLE"),
            (ValueError("Could not parse AI response as JSON"), "AI_ANSWER_UNREADABLE"),
            (AIUnusableResponseError("no completion"), "AI_ANSWER_UNREADABLE"),
            (RuntimeError("database went away"), "SUGGESTION_FAILED"),
        ],
    )
    def test_each_failure_gets_its_own_code(self, exc, code):
        assert generation_failure_code(exc) == code
        assert code in GENERATION_FAILURE_CODES

    @pytest.mark.parametrize("locale", sorted(p.name for p in MESSAGES.iterdir()))
    def test_every_code_has_a_message_in_every_language(self, locale):
        if not MESSAGES.exists():
            pytest.skip("frontend messages not available")
        messages = json.loads((MESSAGES / locale / "errors.json").read_text())
        assert [c for c in GENERATION_FAILURE_CODES if not messages.get(c)] == []


@pytest.mark.asyncio
async def test_a_cut_off_answer_is_logged(caplog):
    payload = {
        "model": "google/gemini-3.8-flash",
        "choices": [{"message": {"content": _cut_off(OUTFIT_1)}, "finish_reason": "length"}],
    }
    response = httpx.Response(200, json=payload, request=REQUEST)
    with (
        patch("httpx.AsyncClient.post", return_value=response),
        caplog.at_level(logging.WARNING, logger="app.services.ai_service"),
    ):
        await AIService().generate_text("suggest")
    assert "cut off at AI_MAX_TOKENS" in caplog.text


def test_private_deploys_give_thinking_and_answer_room():
    prod = yaml.safe_load((REPO_ROOT / "docker-compose.prod.yml").read_text())
    assert prod["x-backend-env"]["AI_MAX_TOKENS"] == "${AI_MAX_TOKENS:-}"
    for name in ("docker-compose.private.yml", "docker-compose.staging.yml"):
        compose = yaml.load(  # noqa: S506 - a SafeLoader subclass
            (REPO_ROOT / "deploy" / "private" / name).read_text(), Loader=_ComposeLoader
        )
        for service in ("backend", "worker"):
            env = compose["services"][service]["environment"]
            assert env["AI_MAX_TOKENS"] == "${AI_MAX_TOKENS:-32000}", (name, service)


async def _suggest(client, auth_headers, db_session, user, ai_answer, ahead=0, **patches):
    user.location_lat = 52.5
    user.location_lon = 13.4
    db_session.add_all(
        ClothingItem(
            user_id=user.id,
            type=t,
            image_path=f"t/{uuid4()}.jpg",
            status=ItemStatus.ready,
            primary_color="blue",
            colors=["blue"],
        )
        for t in ("shirt", "jeans", "sneakers")
    )
    await db_session.commit()
    day = get_user_today(user) + timedelta(days=ahead)
    day_weather = DayWeather(
        date=day.isoformat(),
        temp_min=3,
        temp_max=9,
        precipitation_chance=60,
        condition="rainy",
        condition_code=61,
        source="forecast",
    )
    now = WeatherData(
        temperature=5,
        feels_like=3,
        humidity=80,
        precipitation_chance=10,
        precipitation_mm=0,
        wind_speed=5,
        condition="cloudy",
        condition_code=3,
        is_day=True,
        uv_index=1,
        timestamp=datetime.utcnow(),
    )
    ai = (
        AsyncMock(side_effect=ai_answer)
        if isinstance(ai_answer, BaseException)
        else AsyncMock(
            return_value=TextGenerationResult(content=ai_answer, model="m", endpoint="e")
        )
    )
    patches = {
        "app.services.recommendation_service.AIService.generate_text": ai,
        "app.services.recommendation_service.day_weather.get_day_weather": AsyncMock(
            return_value=day_weather
        ),
        "app.services.weather_service.WeatherService.get_current_weather": AsyncMock(
            return_value=now
        ),
        **patches,
    }
    with ExitStack() as stack:
        for target, value in patches.items():
            stack.enter_context(patch(target, value))
        return await client.post(
            "/api/v1/outfits/suggest-options",
            json={"occasion": "casual", "for_date": day.isoformat()},
            headers=auth_headers,
        )


class TestSuggestEndpoint:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("ahead", [0, 1, 30])
    async def test_whole_answer_gives_outfits_for_any_day(
        self, client, test_user, auth_headers, db_session, ahead
    ):
        answer = json.dumps({"outfits": [OUTFIT_1, OUTFIT_2]})
        r = await _suggest(client, auth_headers, db_session, test_user, answer, ahead)
        assert r.status_code == 200, r.text

    @pytest.mark.asyncio
    async def test_cut_off_answer_still_gives_its_outfits(
        self, client, test_user, auth_headers, db_session
    ):
        r = await _suggest(
            client, auth_headers, db_session, test_user, _cut_off(OUTFIT_1, OUTFIT_2)
        )
        assert r.status_code == 200, r.text
        assert len(r.json()) >= 1

    @pytest.mark.asyncio
    async def test_unreadable_answer_says_so(self, client, test_user, auth_headers, db_session):
        r = await _suggest(client, auth_headers, db_session, test_user, "```json\nI think")
        assert r.status_code == 503
        assert r.json()["error_code"] == "AI_ANSWER_UNREADABLE"

    @pytest.mark.asyncio
    async def test_no_credit_says_so(self, client, test_user, auth_headers, db_session):
        r = await _suggest(client, auth_headers, db_session, test_user, _http_error(402))
        assert r.status_code == 503
        assert r.json()["error_code"] == "AI_CREDIT_EXHAUSTED"

    @pytest.mark.asyncio
    async def test_app_failure_after_the_answer_is_not_blamed_on_the_ai(
        self, client, test_user, auth_headers, db_session
    ):
        answer = json.dumps({"outfits": [OUTFIT_1]})
        r = await _suggest(
            client,
            auth_headers,
            db_session,
            test_user,
            answer,
            **{
                "app.services.recommendation_service.RecommendationService._save_outfit": AsyncMock(
                    side_effect=RuntimeError("boom")
                )
            },
        )
        assert r.status_code == 503
        assert r.json()["error_code"] == "SUGGESTION_FAILED"


class TestOneOutfitPerTry:
    """Michael 2026-12-06: one outfit per try; "Anderes versuchen" asks for the next one."""

    async def _items(self, db_session, user):
        items = [
            ClothingItem(
                user_id=user.id,
                type=t,
                image_path=f"t/{uuid4()}.jpg",
                status=ItemStatus.ready,
                primary_color=c,
                colors=[c],
            )
            for t, c in (
                ("shirt", "blue"),
                ("shirt", "white"),
                ("jeans", "blue"),
                ("sneakers", "white"),
            )
        ]
        user.location_lat = 52.5
        user.location_lon = 13.4
        db_session.add_all(items)
        await db_session.commit()
        return items

    def _weather(self):
        return WeatherData(
            temperature=15,
            feels_like=15,
            humidity=50,
            precipitation_chance=0,
            precipitation_mm=0,
            wind_speed=5,
            condition="clear",
            condition_code=0,
            is_day=True,
            uv_index=1,
            timestamp=datetime.utcnow(),
        )

    @staticmethod
    def _numbers_of(prompt: str, items) -> dict:
        """Item number per item id, read from the AVAILABLE ITEMS list of the prompt."""
        import re

        numbers = {}
        for item in items:
            colour = item.primary_color
            for match in re.finditer(r"\[(\d+)\][^\n]*", prompt):
                line = match.group(0).lower()
                if (
                    item.type in line
                    and colour in line
                    and int(match.group(1)) not in numbers.values()
                ):
                    numbers[item.id] = int(match.group(1))
                    break
        return numbers

    @pytest.mark.asyncio
    @pytest.mark.parametrize("endpoint", ["suggest", "suggest-options"])
    async def test_prompt_asks_for_one_outfit_and_must_include_is_kept(
        self, client, test_user, auth_headers, db_session, endpoint
    ):
        items = await self._items(db_session, test_user)
        white_shirt = items[1]
        prompts = []

        async def answer(_service, prompt, **_):
            prompts.append(prompt)
            # The AI "forgets" the must-include piece: the app still puts it in.
            return TextGenerationResult(
                content=json.dumps({"outfits": [{"items": [1, 2, 3, 4]}]}), model="m", endpoint="e"
            )

        with (
            patch("app.services.recommendation_service.AIService.generate_text", answer),
            patch(
                "app.services.weather_service.WeatherService.get_current_weather",
                AsyncMock(return_value=self._weather()),
            ),
        ):
            r = await client.post(
                f"/api/v1/outfits/{endpoint}",
                json={"occasion": "casual", "include_items": [str(white_shirt.id)]},
                headers=auth_headers,
            )

        assert r.status_code == 200, r.text
        outfits = r.json() if isinstance(r.json(), list) else [r.json()]
        assert len(outfits) == 1
        assert str(white_shirt.id) in {i["id"] for i in outfits[0]["items"]}
        assert "exactly 1 outfit" in prompts[0]
        assert "exactly 3" not in prompts[0]
        assert "MUST appear in the outfit" in prompts[0]

    @pytest.mark.asyncio
    async def test_generate_again_does_not_bring_back_the_same_outfit(
        self, client, test_user, auth_headers, db_session
    ):
        items = await self._items(db_session, test_user)
        blue_shirt, white_shirt, jeans, sneakers = items
        prompts = []
        first = {blue_shirt.id, jeans.id, sneakers.id}

        async def answer(_service, prompt, **_):
            prompts.append(prompt)
            numbers = self._numbers_of(prompt.split("AVAILABLE ITEMS:")[1], items)
            # The AI keeps proposing the first look until told it was just suggested.
            pick = (
                {white_shirt.id, jeans.id, sneakers.id}
                if "was suggested just before" in prompt
                else first
            )
            return TextGenerationResult(
                content=json.dumps({"outfits": [{"items": sorted(numbers[i] for i in pick)}]}),
                model="m",
                endpoint="e",
            )

        with (
            patch("app.services.recommendation_service.AIService.generate_text", answer),
            patch(
                "app.services.weather_service.WeatherService.get_current_weather",
                AsyncMock(return_value=self._weather()),
            ),
        ):
            one = await client.post(
                "/api/v1/outfits/suggest-options", json={"occasion": "casual"}, headers=auth_headers
            )
            await client.post(f"/api/v1/outfits/{one.json()[0]['id']}/skip", headers=auth_headers)
            two = await client.post(
                "/api/v1/outfits/suggest-options", json={"occasion": "casual"}, headers=auth_headers
            )

        assert one.status_code == 200 and two.status_code == 200, (one.text, two.text)
        assert {i["id"] for i in one.json()[0]["items"]} == {str(i) for i in first}
        assert {i["id"] for i in two.json()[0]["items"]} != {str(i) for i in first}
        assert len(prompts) == 3  # first try, second try, and the one repeat asked again

    def test_notification_prompt_asks_for_the_bare_outfit(self):
        import re

        from app.services.recommendation_service import RECOMMENDATION_PROMPT, SINGLE_OUTFIT_FORMAT

        assert re.search(
            r"Respond with valid JSON containing exactly 1 outfit", RECOMMENDATION_PROMPT
        )
        rendered = SINGLE_OUTFIT_FORMAT.format()
        assert rendered.startswith('Respond with valid JSON:\n{"items"')
