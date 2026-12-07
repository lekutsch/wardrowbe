"""Likes and dislikes the learning counts (Michael, 2026-12-07).

Inside a suggestion: thumbs down is a dislike; "Love it" is a like. Saving to the Lookbook,
planning and wearing are likes too. ("Try another" as a dislike is built with PR 39.)
No scheduled suggestions: the hourly job that made them does not run.
"""

from datetime import timedelta

from sqlalchemy import delete, select

from app.models.learning import ItemPairScore
from app.models.outfit import UserFeedback
from app.models.plan import OutfitPlan
from app.workers.worker import WorkerSettings
from tests import test_plans
from tests.test_plans import API, TODAY, _plan, _suggestion

clock = test_plans.clock


async def _fresh_suggestion(db, user, day=TODAY):
    """An AI suggestion as the app makes it: no feedback row yet."""
    outfit, items = await _suggestion(db, user, day)
    await db.execute(delete(UserFeedback).where(UserFeedback.outfit_id == outfit.id))
    await db.commit()
    return outfit, items


async def _feedback(db, outfit_id):
    db.expire_all()
    return await db.scalar(select(UserFeedback).where(UserFeedback.outfit_id == outfit_id))


async def _pair(db, user, items):
    db.expire_all()
    a, b = sorted([items[0].id, items[1].id])
    return await db.scalar(
        select(ItemPairScore).where(
            ItemPairScore.user_id == user.id,
            ItemPairScore.item1_id == a,
            ItemPairScore.item2_id == b,
        )
    )


class TestDislikes:
    async def test_thumbs_down_is_a_dislike_for_the_pairs(
        self, client, db_session, test_user, auth_headers, clock
    ):
        outfit, items = await _fresh_suggestion(db_session, test_user)
        r = await client.post(f"{API}/outfits/{outfit.id}/reject", headers=auth_headers)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "rejected"
        assert (await _feedback(db_session, outfit.id)).accepted is False
        pair = await _pair(db_session, test_user, items)
        assert pair is not None and pair.times_rejected == 1 and pair.times_accepted == 0


class TestLikes:
    async def test_love_it_is_a_like_and_leaves_the_day_to_the_person(
        self, client, db_session, test_user, auth_headers, clock
    ):
        outfit, items = await _fresh_suggestion(db_session, test_user, TODAY + timedelta(days=2))
        r = await client.post(
            f"{API}/outfits/{outfit.id}/accept", params={"plan": "false"}, headers=auth_headers
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "accepted"
        assert (await _feedback(db_session, outfit.id)).accepted is True
        assert (
            await db_session.execute(select(OutfitPlan).where(OutfitPlan.outfit_id == outfit.id))
        ).first() is None
        pair = await _pair(db_session, test_user, items)
        assert pair is not None and pair.times_accepted == 1

    async def test_planning_a_suggestion_is_a_like(
        self, client, db_session, test_user, auth_headers, clock
    ):
        outfit, items = await _fresh_suggestion(db_session, test_user)
        assert (await _plan(client, auth_headers, outfit.id, TODAY)).status_code == 201
        assert (await _feedback(db_session, outfit.id)).accepted is True
        pair = await _pair(db_session, test_user, items)
        assert pair is not None and pair.times_accepted == 1

    async def test_a_like_after_a_dislike_turns_it_around(
        self, client, db_session, test_user, auth_headers, clock
    ):
        outfit, items = await _fresh_suggestion(db_session, test_user)
        await client.post(f"{API}/outfits/{outfit.id}/reject", headers=auth_headers)
        r = await client.post(
            f"{API}/outfits/{outfit.id}/accept", params={"plan": "false"}, headers=auth_headers
        )
        assert r.status_code == 200, r.text
        assert (await _feedback(db_session, outfit.id)).accepted is True
        pair = await _pair(db_session, test_user, items)
        assert pair.times_accepted == 1 and pair.times_rejected == 0


def test_scheduled_suggestions_are_not_made():
    names = {job.coroutine.__name__ for job in WorkerSettings.cron_jobs}
    assert "check_scheduled_notifications" not in names
    assert "update_learning_profiles" in names
