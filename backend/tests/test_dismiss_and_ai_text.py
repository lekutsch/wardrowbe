""" "Try another" deletes the suggestion; copies of a look keep its AI text."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.plan import OutfitPlan
from app.services.recommendation_service import RecommendationService
from app.services.studio_service import StudioService
from app.utils.timezone import get_user_today

pytestmark = pytest.mark.asyncio


async def _items(db, user, n=3):
    items = []
    for item_type in ["t-shirt", "jeans", "sneakers", "jacket"][:n]:
        item = ClothingItem(
            id=uuid4(),
            user_id=user.id,
            type=item_type,
            image_path=f"test/{item_type}.jpg",
            status=ItemStatus.ready,
            primary_color="blue",
        )
        db.add(item)
        items.append(item)
    await db.flush()
    return items


async def _suggestion(db, user, items, **kwargs):
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        scheduled_for=kwargs.pop("scheduled_for", get_user_today(user)),
        source=kwargs.pop("source", OutfitSource.on_demand),
        status=kwargs.pop("status", OutfitStatus.pending),
        reasoning="Cozy Autumn Layers",
        style_notes="Roll the sleeves once.",
        ai_raw_response={"headline": "Cozy Autumn Layers", "highlights": ["Warm", "Easy"]},
        **kwargs,
    )
    db.add(outfit)
    await db.flush()
    for pos, item in enumerate(items):
        db.add(OutfitItem(outfit_id=outfit.id, item_id=item.id, position=pos))
    await db.commit()
    return outfit


class TestTryAnother:
    async def test_an_unanswered_suggestion_is_deleted(
        self, client, db_session, test_user, auth_headers
    ):
        items = await _items(db_session, test_user)
        outfit = await _suggestion(db_session, test_user, items)
        outfit_id = outfit.id

        resp = await client.post(f"/api/v1/outfits/{outfit_id}/skip", headers=auth_headers)

        assert resp.status_code == 204, resp.text
        db_session.expire_all()
        assert await db_session.get(Outfit, outfit_id) is None
        listed = await client.get("/api/v1/outfits", headers=auth_headers)
        assert str(outfit_id) not in listed.text

    async def test_its_pieces_are_still_avoided_by_the_next_suggestion(
        self, client, db_session, test_user, auth_headers
    ):
        items = await _items(db_session, test_user)
        outfit = await _suggestion(db_session, test_user, items)

        await client.post(f"/api/v1/outfits/{outfit.id}/skip", headers=auth_headers)

        recent = await RecommendationService(
            db_session
        )._get_recently_suggested_outfit_combinations(test_user, hours=12)
        assert frozenset(i.id for i in items) in recent

    @pytest.mark.parametrize("kind", ["lookbook", "planned", "studio"])
    async def test_a_look_the_user_kept_is_only_marked_skipped(
        self, client, db_session, test_user, auth_headers, kind
    ):
        items = await _items(db_session, test_user)
        if kind == "lookbook":
            outfit = await _suggestion(db_session, test_user, items, scheduled_for=None)
        elif kind == "studio":
            outfit = await _suggestion(db_session, test_user, items, source=OutfitSource.manual)
        else:
            outfit = await _suggestion(db_session, test_user, items)
            db_session.add(
                OutfitPlan(
                    user_id=test_user.id,
                    outfit_id=outfit.id,
                    day=get_user_today(test_user) + timedelta(days=1),
                )
            )
            await db_session.commit()
        outfit_id = outfit.id

        resp = await client.post(f"/api/v1/outfits/{outfit_id}/skip", headers=auth_headers)

        assert resp.status_code == 204, resp.text
        db_session.expire_all()
        kept = await db_session.get(Outfit, outfit_id)
        assert kept is not None and kept.status == OutfitStatus.skipped

    async def test_another_users_suggestion_is_not_found(
        self, client, db_session, test_user, auth_headers
    ):
        resp = await client.post(f"/api/v1/outfits/{uuid4()}/skip", headers=auth_headers)
        assert resp.status_code == 404


class TestAiTextOnCopies:
    async def test_save_to_lookbook_keeps_headline_highlights_and_tip(
        self, client, db_session, test_user, auth_headers
    ):
        items = await _items(db_session, test_user)
        outfit = await _suggestion(db_session, test_user, items)

        resp = await client.post(
            f"/api/v1/outfits/{outfit.id}/clone-to-lookbook",
            json={"name": "Casual · Cozy Autumn Layers"},
            headers=auth_headers,
        )
        assert resp.status_code in (200, 201), resp.text
        clone = resp.json()

        page = (await client.get(f"/api/v1/outfits/{clone['id']}", headers=auth_headers)).json()
        assert page["name"] == "Casual · Cozy Autumn Layers"
        assert page["reasoning"] == "Cozy Autumn Layers"
        assert page["highlights"] == ["Warm", "Easy"]
        assert page["style_notes"] == "Roll the sleeves once."

    async def test_a_wear_of_the_lookbook_look_keeps_it_too(self, db_session, test_user):
        items = await _items(db_session, test_user)
        outfit = await _suggestion(db_session, test_user, items)
        studio = StudioService(db_session)
        look = await studio.clone_to_lookbook(test_user, outfit.id, "Mine")
        wear = await studio.wear_copy(test_user, look, get_user_today(test_user), replace=True)
        await db_session.commit()

        assert wear.reasoning == "Cozy Autumn Layers"
        assert wear.style_notes == "Roll the sleeves once."
        assert wear.ai_raw_response["highlights"] == ["Warm", "Easy"]

    async def test_a_stale_text_stays_marked_on_the_copy(self, db_session, test_user):
        items = await _items(db_session, test_user)
        outfit = await _suggestion(db_session, test_user, items)
        outfit.ai_raw_response = {**outfit.ai_raw_response, "summary_stale": True}
        await db_session.commit()

        look = await StudioService(db_session).clone_to_lookbook(test_user, outfit.id, "Mine")
        await db_session.commit()

        assert look.ai_raw_response["summary_stale"] is True

    async def test_a_look_without_ai_text_copies_nothing(self, db_session, test_user):
        items = await _items(db_session, test_user)
        outfit = await _suggestion(db_session, test_user, items, source=OutfitSource.manual)
        outfit.reasoning = None
        outfit.style_notes = None
        outfit.ai_raw_response = None
        await db_session.commit()

        look = await StudioService(db_session).clone_to_lookbook(test_user, outfit.id, "Mine")
        stored = await db_session.scalar(select(Outfit).where(Outfit.id == look.id))
        assert stored.reasoning is None and stored.ai_raw_response is None
