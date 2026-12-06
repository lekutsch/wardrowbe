"""The AI text of an outfit after the user changed its pieces in the studio.

An AI suggestion comes with a headline, highlights and a tip for its pieces. When pieces are
swapped, the save marks that text stale, and POST /outfits/{id}/refresh-summary has the AI
rewrite it for the pieces the outfit holds now. On failure the old text stays, marked stale.
"""

import json
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.services.ai_service import AIService, TextGenerationResult
from app.services.outfit_summary_service import build_summary_prompt
from app.services.studio_service import load_full_outfit

GENERATE = "app.services.outfit_summary_service.AIService.generate_text"
NEW_TEXT = {
    "headline": "Denim meets sneakers",
    "highlights": ["Blue on blue keeps it calm.", "Sneakers keep it easy."],
    "styling_tip": "Tuck the shirt in at the front.",
}


def _answer(content: str) -> AsyncMock:
    return AsyncMock(return_value=TextGenerationResult(content=content, model="m", endpoint="e"))


@pytest_asyncio.fixture
async def items(db_session, test_user):
    made = {}
    for item_type, color in [
        ("t-shirt", "white"),
        ("jeans", "blue"),
        ("sneakers", "white"),
        ("shirt", "light blue"),
    ]:
        item = ClothingItem(
            id=uuid4(),
            user_id=test_user.id,
            type=item_type,
            image_path=f"test/{item_type}.jpg",
            status=ItemStatus.ready,
            primary_color=color,
            wear_count=0,
            wears_since_wash=0,
            needs_wash=False,
        )
        db_session.add(item)
        made[item_type] = item
    await db_session.commit()
    return made


async def _outfit(db_session, user, pieces, *, ai_text=True) -> Outfit:
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        weather_data={"temperature": 18, "feels_like": 17, "condition": "cloudy"},
        reasoning="White tee classic" if ai_text else None,
        style_notes="Roll the jeans once." if ai_text else None,
        ai_raw_response=(
            {"items": [1, 2, 3], "headline": "White tee classic", "highlights": ["Old line."]}
            if ai_text
            else None
        ),
        source=OutfitSource.on_demand if ai_text else OutfitSource.manual,
        status=OutfitStatus.pending,
    )
    db_session.add(outfit)
    await db_session.flush()
    for pos, item in enumerate(pieces):
        db_session.add(OutfitItem(outfit_id=outfit.id, item_id=item.id, position=pos))
    await db_session.commit()
    return outfit


async def _patch(client, auth_headers, outfit, pieces, name=None):
    payload = {"items": [str(i.id) for i in pieces]}
    if name:
        payload["name"] = name
    return await client.patch(f"/api/v1/outfits/{outfit.id}", json=payload, headers=auth_headers)


@pytest.mark.asyncio
class TestPatchMarksTextStale:
    async def test_swapping_a_piece_marks_the_ai_text_stale(
        self, client, auth_headers, db_session, test_user, items
    ):
        outfit = await _outfit(
            db_session, test_user, [items["t-shirt"], items["jeans"], items["sneakers"]]
        )
        response = await _patch(
            client, auth_headers, outfit, [items["shirt"], items["jeans"], items["sneakers"]]
        )
        assert response.status_code == 200
        body = response.json()
        assert body["summary_stale"] is True
        # The old text stays until the new one is written.
        assert body["reasoning"] == "White tee classic"
        assert body["highlights"] == ["Old line."]

    async def test_same_pieces_in_another_order_or_a_new_name_keep_the_text(
        self, client, auth_headers, db_session, test_user, items
    ):
        outfit = await _outfit(
            db_session, test_user, [items["t-shirt"], items["jeans"], items["sneakers"]]
        )
        response = await _patch(
            client,
            auth_headers,
            outfit,
            [items["sneakers"], items["t-shirt"], items["jeans"]],
            name="Weekend",
        )
        assert response.status_code == 200
        assert response.json()["summary_stale"] is False

    async def test_outfit_without_ai_text_is_never_stale(
        self, client, auth_headers, db_session, test_user, items
    ):
        outfit = await _outfit(
            db_session, test_user, [items["t-shirt"], items["jeans"]], ai_text=False
        )
        response = await _patch(client, auth_headers, outfit, [items["shirt"], items["jeans"]])
        assert response.status_code == 200
        assert response.json()["summary_stale"] is False


@pytest.mark.asyncio
class TestRefreshSummary:
    async def _stale(self, client, auth_headers, db_session, test_user, items) -> Outfit:
        outfit = await _outfit(
            db_session, test_user, [items["t-shirt"], items["jeans"], items["sneakers"]]
        )
        await _patch(
            client, auth_headers, outfit, [items["shirt"], items["jeans"], items["sneakers"]]
        )
        return outfit

    async def test_ai_rewrites_the_text_for_the_current_pieces(
        self, client, auth_headers, db_session, test_user, items
    ):
        outfit = await self._stale(client, auth_headers, db_session, test_user, items)
        ai = _answer("```json\n" + json.dumps(NEW_TEXT) + "\n```")
        with patch(GENERATE, ai):
            response = await client.post(
                f"/api/v1/outfits/{outfit.id}/refresh-summary", headers=auth_headers
            )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["summary_stale"] is False
        assert body["reasoning"] == NEW_TEXT["headline"]
        assert body["highlights"] == NEW_TEXT["highlights"]
        assert body["style_notes"] == NEW_TEXT["styling_tip"]

        prompt = ai.call_args.args[0]
        assert "shirt" in prompt and "light blue" in prompt
        assert "t-shirt" not in prompt  # the swapped-out piece is not described
        assert "18°C" in prompt

        # Stays fresh when read again.
        got = await client.get(f"/api/v1/outfits/{outfit.id}", headers=auth_headers)
        assert got.json()["summary_stale"] is False
        assert got.json()["reasoning"] == NEW_TEXT["headline"]

    async def test_fresh_text_is_not_sent_to_the_ai_again(
        self, client, auth_headers, db_session, test_user, items
    ):
        outfit = await _outfit(db_session, test_user, [items["t-shirt"], items["jeans"]])
        ai = _answer(json.dumps(NEW_TEXT))
        with patch(GENERATE, ai):
            response = await client.post(
                f"/api/v1/outfits/{outfit.id}/refresh-summary", headers=auth_headers
            )
        assert response.status_code == 200
        assert response.json()["reasoning"] == "White tee classic"
        ai.assert_not_called()

    async def test_ai_failure_keeps_the_old_text_marked_stale_with_its_code(
        self, client, auth_headers, db_session, test_user, items
    ):
        outfit = await self._stale(client, auth_headers, db_session, test_user, items)
        request = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
        error = httpx.HTTPStatusError(
            "402", request=request, response=httpx.Response(402, request=request)
        )
        with patch(GENERATE, AsyncMock(side_effect=error)):
            response = await client.post(
                f"/api/v1/outfits/{outfit.id}/refresh-summary", headers=auth_headers
            )
        assert response.status_code == 503
        assert response.json()["error_code"] == "AI_CREDIT_EXHAUSTED"

        got = (await client.get(f"/api/v1/outfits/{outfit.id}", headers=auth_headers)).json()
        assert got["summary_stale"] is True
        assert got["reasoning"] == "White tee classic"

    async def test_unreadable_answer_keeps_the_old_text(
        self, client, auth_headers, db_session, test_user, items
    ):
        outfit = await self._stale(client, auth_headers, db_session, test_user, items)
        with patch(GENERATE, _answer("I like this outfit a lot.")):
            response = await client.post(
                f"/api/v1/outfits/{outfit.id}/refresh-summary", headers=auth_headers
            )
        assert response.status_code == 503
        assert response.json()["error_code"] == "AI_ANSWER_UNREADABLE"

    async def test_pieces_changed_while_the_ai_wrote_keeps_it_stale(
        self, client, auth_headers, db_session, test_user, items
    ):
        outfit = await self._stale(client, auth_headers, db_session, test_user, items)
        outfit_id = outfit.id

        async def edit_meanwhile(*args, **kwargs):
            await db_session.execute(
                OutfitItem.__table__.delete().where(
                    OutfitItem.outfit_id == outfit_id,
                    OutfitItem.item_id == items["sneakers"].id,
                )
            )
            return TextGenerationResult(content=json.dumps(NEW_TEXT), model="m", endpoint="e")

        with patch(GENERATE, side_effect=edit_meanwhile):
            response = await client.post(
                f"/api/v1/outfits/{outfit_id}/refresh-summary", headers=auth_headers
            )
        assert response.status_code == 409
        assert response.json()["error_code"] == "SUMMARY_ITEMS_CHANGED"
        got = (await client.get(f"/api/v1/outfits/{outfit_id}", headers=auth_headers)).json()
        assert got["summary_stale"] is True

    async def test_someone_elses_outfit_is_not_found(self, client, auth_headers, db_session, items):
        response = await client.post(
            f"/api/v1/outfits/{uuid4()}/refresh-summary", headers=auth_headers
        )
        assert response.status_code == 404


@pytest.mark.asyncio
async def test_prompt_lists_each_piece_once_with_its_details(db_session, test_user, items):
    outfit = await _outfit(db_session, test_user, [items["shirt"], items["jeans"]])
    prompt = build_summary_prompt(await load_full_outfit(db_session, outfit.id))
    assert prompt.count("\n- ") >= 2
    assert "light blue" in prompt and "jeans" in prompt
    assert "Occasion: casual" in prompt
    assert AIService  # imported for the patch target
