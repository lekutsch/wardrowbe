"""Thumbs up and "Complimented" for a day's outfit (Michael, 2026-12-07).

Answered on the dashboard's day card or in the calendar: one answer per day, the same in both
places, kept when the plan becomes worn after midnight. It goes when the day is emptied or gets
another outfit; changing single pieces keeps it. A thumbs up is one extra like for the learning,
"Complimented" two. "Complimented" is counted per piece and per outfit.
"""

from datetime import timedelta

from sqlalchemy import select

from app.models.learning import ItemPairScore
from tests import test_plans
from tests.test_plans import API, TODAY, _item, _log, _look, _plan
from tests.wear_days_helpers import add_worn_day

clock = test_plans.clock
YESTERDAY = TODAY - timedelta(days=1)


async def _react(client, headers, day, liked=False, complimented=False):
    return await client.put(
        f"{API}/plans/day/{day.isoformat()}/reaction",
        headers=headers,
        json={"liked": liked, "complimented": complimented},
    )


async def _reaction(client, headers, day) -> dict:
    r = await client.get(f"{API}/plans/day/{day.isoformat()}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["reaction"]


async def _pair(db, user_id, item_ids):
    db.expire_all()
    a, b = sorted(item_ids)
    return await db.scalar(
        select(ItemPairScore).where(
            ItemPairScore.user_id == user_id,
            ItemPairScore.item1_id == a,
            ItemPairScore.item2_id == b,
        )
    )


class TestOneAnswerPerDay:
    async def test_todays_plan_can_be_answered_and_keeps_it_after_midnight(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _items = await _look(db_session, test_user)
        assert (await _plan(client, auth_headers, look.id, TODAY)).status_code == 201
        r = await _react(client, auth_headers, TODAY, liked=True, complimented=True)
        assert r.status_code == 200, r.text
        assert await _reaction(client, auth_headers, TODAY) == {
            "liked": True,
            "complimented": True,
        }

        clock(TODAY + timedelta(days=1))
        day = (
            await client.get(f"{API}/plans/day/{TODAY.isoformat()}", headers=auth_headers)
        ).json()
        assert day["plan"] is None and len(day["worn"]) == 1
        assert day["reaction"] == {"liked": True, "complimented": True}

    async def test_a_day_ahead_or_an_empty_day_cannot_be_answered(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _items = await _look(db_session, test_user)
        tomorrow = TODAY + timedelta(days=1)
        assert (await _plan(client, auth_headers, look.id, tomorrow)).status_code == 201
        r = await _react(client, auth_headers, tomorrow, liked=True)
        assert r.status_code == 400 and r.json()["error_code"] == "DAY_NOT_RATEABLE"
        r = await _react(client, auth_headers, YESTERDAY, liked=True)
        assert r.status_code == 400 and r.json()["error_code"] == "DAY_HAS_NO_OUTFIT"

    async def test_taking_both_back_leaves_no_answer(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _items = await _look(db_session, test_user)
        await _plan(client, auth_headers, look.id, TODAY)
        await _react(client, auth_headers, TODAY, liked=True)
        r = await _react(client, auth_headers, TODAY)
        assert r.json() == {"liked": False, "complimented": False}
        assert await _reaction(client, auth_headers, TODAY) == {
            "liked": False,
            "complimented": False,
        }


class TestTheAnswerFollowsTheOutfit:
    async def test_another_look_on_the_day_drops_it(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _ = await _look(db_session, test_user)
        other, _ = await _look(db_session, test_user, name="Other")
        plan = (await _plan(client, auth_headers, look.id, TODAY)).json()
        await _react(client, auth_headers, TODAY, complimented=True)
        r = await client.patch(
            f"{API}/plans/{plan['id']}", headers=auth_headers, json={"outfit_id": str(other.id)}
        )
        assert r.status_code == 200, r.text
        assert (await _reaction(client, auth_headers, TODAY))["complimented"] is False

    async def test_removing_the_plan_drops_it(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _ = await _look(db_session, test_user)
        plan = (await _plan(client, auth_headers, look.id, TODAY)).json()
        await _react(client, auth_headers, TODAY, liked=True)
        r = await client.delete(f"{API}/plans/{plan['id']}", headers=auth_headers)
        assert r.status_code == 204
        assert (await _reaction(client, auth_headers, TODAY))["liked"] is False

    async def test_emptying_a_worn_day_drops_it(
        self, client, db_session, test_user, auth_headers, clock
    ):
        shirt = await _item(db_session, test_user, "shirt")
        jeans = await _item(db_session, test_user, "jeans")
        await add_worn_day(db_session, test_user, [shirt, jeans], YESTERDAY)
        await db_session.commit()
        await _react(client, auth_headers, YESTERDAY, liked=True)
        r = await client.delete(
            f"{API}/plans/day/{YESTERDAY.isoformat()}/worn", headers=auth_headers
        )
        assert r.status_code == 204
        assert (await _reaction(client, auth_headers, YESTERDAY))["liked"] is False

    async def test_changing_pieces_keeps_it_swapping_drops_it(
        self, client, db_session, test_user, auth_headers, clock
    ):
        shirt = await _item(db_session, test_user, "shirt")
        jeans = await _item(db_session, test_user, "jeans")
        skirt = await _item(db_session, test_user, "skirt")
        await add_worn_day(db_session, test_user, [shirt, jeans], YESTERDAY)
        await db_session.commit()
        await _react(client, auth_headers, YESTERDAY, complimented=True)

        r = await client.post(
            f"{API}/wear-check/log",
            headers=auth_headers,
            json={
                "worn_on": YESTERDAY.isoformat(),
                "items": [str(shirt.id), str(skirt.id)],
                "replace": True,
                "keep_reaction": True,
            },
        )
        assert r.status_code == 201, r.text
        assert (await _reaction(client, auth_headers, YESTERDAY))["complimented"] is True

        r = await _log(client, auth_headers, YESTERDAY, [jeans.id], replace=True)
        assert r.status_code == 201, r.text
        assert (await _reaction(client, auth_headers, YESTERDAY))["complimented"] is False


class TestLearningAndCounts:
    async def test_thumbs_up_is_one_extra_like_complimented_two(
        self, client, db_session, test_user, auth_headers, clock
    ):
        shirt = await _item(db_session, test_user, "shirt")
        jeans = await _item(db_session, test_user, "jeans")
        await add_worn_day(db_session, test_user, [shirt, jeans], YESTERDAY)
        await db_session.commit()
        user_id, ids = test_user.id, [shirt.id, jeans.id]

        await _react(client, auth_headers, YESTERDAY, liked=True)
        liked = (await _pair(db_session, user_id, ids)).times_accepted
        await _react(client, auth_headers, YESTERDAY, liked=True, complimented=True)
        both = (await _pair(db_session, user_id, ids)).times_accepted
        await _react(client, auth_headers, YESTERDAY)
        pair = await _pair(db_session, user_id, ids)
        plain = pair.times_accepted if pair else 0

        assert liked == plain + 1
        assert both == plain + 3

    async def test_complimented_is_counted_per_piece_and_per_outfit(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        for day in (YESTERDAY, YESTERDAY - timedelta(days=1)):
            await add_worn_day(db_session, test_user, items, day)
        await db_session.commit()
        for day in (YESTERDAY, YESTERDAY - timedelta(days=1)):
            assert (await _react(client, auth_headers, day, complimented=True)).status_code == 200

        stats = (
            await client.get(f"{API}/items/{items[0].id}/wear-stats", headers=auth_headers)
        ).json()
        assert stats["complimented_count"] == 2
        outfit = (await client.get(f"{API}/outfits/{look.id}", headers=auth_headers)).json()
        assert outfit["complimented_count"] == 2
