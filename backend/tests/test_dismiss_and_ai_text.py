""" "Try another" deletes the suggestion; copies of a look keep its AI text."""

from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.models.item import ClothingItem, ItemStatus
from app.models.learning import ItemPairScore
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.plan import OutfitPlan
from app.services.learning_service import (
    _HAS_PROFILE_SIGNAL,
    LearningService,
    _item_pairs,
    _PairTally,
)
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


class TestDisliked:
    async def _dislike(self, client, db, user, headers, items=None):
        items = items or await _items(db, user)
        outfit = await _suggestion(db, user, items)
        resp = await client.post(f"/api/v1/outfits/{outfit.id}/skip?dislike=true", headers=headers)
        assert resp.status_code == 204, resp.text
        return outfit.id, items

    async def test_try_another_keeps_it_as_disliked(
        self, client, db_session, test_user, auth_headers
    ):
        outfit_id, _ = await self._dislike(client, db_session, test_user, auth_headers)

        db_session.expire_all()
        kept = await db_session.scalar(
            select(Outfit).where(Outfit.id == outfit_id).options(selectinload(Outfit.feedback))
        )
        assert kept.status == OutfitStatus.skipped
        assert kept.feedback.accepted is False

    async def test_disliked_shows_only_under_its_chip(
        self, client, db_session, test_user, auth_headers
    ):
        outfit_id, _ = await self._dislike(client, db_session, test_user, auth_headers)
        rejected_items = await _items(db_session, test_user, n=4)
        rejected = await _suggestion(
            db_session, test_user, rejected_items, status=OutfitStatus.rejected
        )
        kept = await _suggestion(db_session, test_user, await _items(db_session, test_user))

        for params in ("group=outfit", "group=day", ""):
            listed = await client.get(f"/api/v1/outfits?{params}", headers=auth_headers)
            ids = {o["id"] for o in listed.json()["outfits"]}
            assert str(kept.id) in ids
            assert str(outfit_id) not in ids and str(rejected.id) not in ids

        disliked = await client.get(
            "/api/v1/outfits?group=outfit&disliked=true", headers=auth_headers
        )
        ids = {o["id"] for o in disliked.json()["outfits"]}
        assert ids == {str(outfit_id), str(rejected.id)}

        group = await client.get(f"/api/v1/outfits/{outfit_id}/group", headers=auth_headers)
        assert group.status_code == 200, group.text

    async def test_a_disliked_look_never_joins_a_kept_one(
        self, client, db_session, test_user, auth_headers
    ):
        items = await _items(db_session, test_user)
        look = await _suggestion(db_session, test_user, items, scheduled_for=None)
        outfit_id, _ = await self._dislike(client, db_session, test_user, auth_headers, items)

        listed = await client.get("/api/v1/outfits?group=outfit", headers=auth_headers)
        cards = [o for o in listed.json()["outfits"] if o["id"] == str(look.id)]
        assert len(cards) == 1
        assert str(outfit_id) not in {m["id"] for m in cards[0]["group"]["members"]}

    async def test_try_another_counts_only_against_its_pairs(self, db_session, test_user):
        items = await _items(db_session, test_user)
        outfit = await _suggestion(db_session, test_user, items, status=OutfitStatus.skipped)
        outfit.feedback = UserFeedback(outfit_id=outfit.id, accepted=False)
        await db_session.commit()
        learning = LearningService(db_session)

        profile_rows = await db_session.scalars(
            select(Outfit.id).where(Outfit.user_id == test_user.id, _HAS_PROFILE_SIGNAL)
        )
        assert outfit.id not in set(profile_rows)

        await learning.rebuild_pair_scores(test_user.id, _item_pairs(i.id for i in items))
        await db_session.commit()
        pair = await db_session.scalar(
            select(ItemPairScore).where(ItemPairScore.user_id == test_user.id)
        )
        assert pair.times_rejected == 1

    def test_likes_teach_more_than_dislikes(self):
        learning = LearningService(None)
        liked = SimpleNamespace(status=OutfitStatus.accepted, feedback=None)
        disliked = SimpleNamespace(status=OutfitStatus.rejected, feedback=None)
        assert learning._get_outfit_signal(liked) == pytest.approx(0.4)
        assert learning._get_outfit_signal(disliked) == pytest.approx(-0.2)

    def test_one_dislike_does_not_cancel_one_like_of_a_pair(self):
        learning = LearningService(None)
        tally = _PairTally(times_paired=2, times_accepted=1, times_rejected=1)
        assert learning._compute_pair_compatibility(tally) > 0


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
