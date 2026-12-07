"""Thumbs up for a day's outfit, and compliments per piece (Michael, 2026-12-07).

Thumbs up is answered on the dashboard's day card or in the calendar: one answer per day, the
same in both places, kept when the plan becomes worn after midnight. It goes when the day is
emptied or gets another outfit; changing single pieces keeps it. It is one extra like.

Compliments: only today's outfit, from the dashboard. The whole outfit (+1 every piece) or one
piece (+1 only it); every tap counts again, the last one can be taken back. Counted per piece,
two likes each in the learning; only a whole-outfit compliment touches item pairs.
"""

from datetime import timedelta

from sqlalchemy import select

from app.models.learning import ItemPairScore
from tests import test_plans
from tests.test_plans import API, TODAY, _item, _log, _look, _plan
from tests.wear_days_helpers import add_worn_day

clock = test_plans.clock
YESTERDAY = TODAY - timedelta(days=1)


async def _react(client, headers, day, liked=False):
    return await client.put(
        f"{API}/plans/day/{day.isoformat()}/reaction", headers=headers, json={"liked": liked}
    )


async def _compliment(client, headers, day, item_id=None):
    return await client.post(
        f"{API}/plans/day/{day.isoformat()}/compliments",
        headers=headers,
        json={"item_id": str(item_id)} if item_id else {},
    )


async def _complimented(client, headers, item_id) -> int:
    r = await client.get(f"{API}/items/{item_id}/wear-stats", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["complimented_count"]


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
        r = await _react(client, auth_headers, TODAY, liked=True)
        assert r.status_code == 200, r.text
        assert await _reaction(client, auth_headers, TODAY) == {"liked": True}

        clock(TODAY + timedelta(days=1))
        day = (
            await client.get(f"{API}/plans/day/{TODAY.isoformat()}", headers=auth_headers)
        ).json()
        assert day["plan"] is None and len(day["worn"]) == 1
        assert day["reaction"] == {"liked": True}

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
        assert r.json() == {"liked": False}
        assert await _reaction(client, auth_headers, TODAY) == {"liked": False}


class TestTheAnswerFollowsTheOutfit:
    async def test_another_look_on_the_day_drops_it(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _ = await _look(db_session, test_user)
        other, _ = await _look(db_session, test_user, name="Other")
        plan = (await _plan(client, auth_headers, look.id, TODAY)).json()
        await _react(client, auth_headers, TODAY, liked=True)
        r = await client.patch(
            f"{API}/plans/{plan['id']}", headers=auth_headers, json={"outfit_id": str(other.id)}
        )
        assert r.status_code == 200, r.text
        assert (await _reaction(client, auth_headers, TODAY))["liked"] is False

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
        await _react(client, auth_headers, YESTERDAY, liked=True)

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
        assert (await _reaction(client, auth_headers, YESTERDAY))["liked"] is True

        r = await _log(client, auth_headers, YESTERDAY, [jeans.id], replace=True)
        assert r.status_code == 201, r.text
        assert (await _reaction(client, auth_headers, YESTERDAY))["liked"] is False


class TestLearningAndCounts:
    async def test_thumbs_up_is_one_extra_like_a_whole_outfit_compliment_two(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        assert (await _plan(client, auth_headers, look.id, TODAY)).status_code == 201
        user_id, ids = test_user.id, [items[0].id, items[1].id]

        pair = await _pair(db_session, user_id, ids)
        plain = pair.times_accepted if pair else 0
        await _react(client, auth_headers, TODAY, liked=True)
        liked = (await _pair(db_session, user_id, ids)).times_accepted
        assert (await _compliment(client, auth_headers, TODAY)).status_code == 200
        both = (await _pair(db_session, user_id, ids)).times_accepted

        assert liked == plain + 1
        assert both == plain + 3

    async def test_a_single_piece_compliment_leaves_the_pairs_alone(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        assert (await _plan(client, auth_headers, look.id, TODAY)).status_code == 201
        user_id, ids = test_user.id, [items[0].id, items[1].id]
        await _react(client, auth_headers, TODAY, liked=True)
        before = (await _pair(db_session, user_id, ids)).times_accepted
        assert (await _compliment(client, auth_headers, TODAY, items[0].id)).status_code == 200
        assert (await _pair(db_session, user_id, ids)).times_accepted == before


class TestCompliments:
    async def test_whole_outfit_counts_every_piece_and_rises_each_time(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        await _plan(client, auth_headers, look.id, TODAY)
        r = await _compliment(client, auth_headers, TODAY)
        assert r.status_code == 200, r.text
        assert r.json() == {"compliments": 1}
        assert (await _compliment(client, auth_headers, TODAY)).json() == {"compliments": 2}
        for item in items:
            assert await _complimented(client, auth_headers, item.id) == 2
        day = await client.get(f"{API}/plans/day/{TODAY.isoformat()}", headers=auth_headers)
        assert day.json()["compliments"] == 2

    async def test_individual_piece_counts_only_that_piece(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        await _plan(client, auth_headers, look.id, TODAY)
        r = await _compliment(client, auth_headers, TODAY, items[0].id)
        assert r.status_code == 200, r.text
        assert await _complimented(client, auth_headers, items[0].id) == 1
        assert await _complimented(client, auth_headers, items[1].id) == 0

    async def test_a_piece_outside_the_outfit_is_refused(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _items = await _look(db_session, test_user)
        stray = await _item(db_session, test_user, "skirt")
        await _plan(client, auth_headers, look.id, TODAY)
        r = await _compliment(client, auth_headers, TODAY, stray.id)
        assert r.status_code == 400
        assert r.json()["error_code"] == "COMPLIMENT_PIECE_NOT_IN_OUTFIT"

    async def test_only_today_and_only_with_an_outfit(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        await add_worn_day(db_session, test_user, items, YESTERDAY)
        await db_session.commit()
        await _plan(client, auth_headers, look.id, TODAY + timedelta(days=1))
        for day in (YESTERDAY, TODAY + timedelta(days=1)):
            r = await _compliment(client, auth_headers, day)
            assert r.status_code == 400 and r.json()["error_code"] == "COMPLIMENT_ONLY_TODAY"
        r = await _compliment(client, auth_headers, TODAY)
        assert r.status_code == 400 and r.json()["error_code"] == "DAY_HAS_NO_OUTFIT"

    async def test_undo_takes_back_only_the_last_tap(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        await _plan(client, auth_headers, look.id, TODAY)
        await _compliment(client, auth_headers, TODAY)
        await _compliment(client, auth_headers, TODAY, items[0].id)
        r = await client.delete(
            f"{API}/plans/day/{TODAY.isoformat()}/compliments/last", headers=auth_headers
        )
        assert r.status_code == 200, r.text
        assert r.json() == {"compliments": 1}
        assert await _complimented(client, auth_headers, items[0].id) == 1
        assert await _complimented(client, auth_headers, items[1].id) == 1

    async def test_compliments_stay_with_the_pieces_when_the_day_changes(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        other, _ = await _look(db_session, test_user, name="Other")
        plan = (await _plan(client, auth_headers, look.id, TODAY)).json()
        await _compliment(client, auth_headers, TODAY)
        r = await client.patch(
            f"{API}/plans/{plan['id']}", headers=auth_headers, json={"outfit_id": str(other.id)}
        )
        assert r.status_code == 200, r.text
        assert await _complimented(client, auth_headers, items[0].id) == 1
        clock(TODAY + timedelta(days=1))
        assert await _complimented(client, auth_headers, items[0].id) == 1


class TestWardrobeComplimented:
    async def test_items_carry_their_count_and_can_be_filtered(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        await _plan(client, auth_headers, look.id, TODAY)
        await _compliment(client, auth_headers, TODAY, items[0].id)
        await _compliment(client, auth_headers, TODAY, items[0].id)

        r = await client.get(f"{API}/items", headers=auth_headers, params={"complimented": True})
        assert r.status_code == 200, r.text
        listed = r.json()["items"]
        assert [i["id"] for i in listed] == [str(items[0].id)]
        assert listed[0]["complimented_count"] == 2

        r = await client.get(f"{API}/items", headers=auth_headers)
        counts = {i["id"]: i["complimented_count"] for i in r.json()["items"]}
        assert counts[str(items[1].id)] == 0

        # An edit (e.g. favourite) answers with the count too, so the card keeps its look.
        r = await client.patch(
            f"{API}/items/{items[0].id}", headers=auth_headers, json={"favorite": True}
        )
        assert r.status_code == 200, r.text
        assert r.json()["complimented_count"] == 2


class TestSetComplimentCount:
    """The counter typed in the item's edit mode (Michael, 2026-12-07)."""

    async def _set(self, client, headers, item_id, count):
        return await client.patch(
            f"{API}/items/{item_id}", headers=headers, json={"complimented_count": count}
        )

    async def test_raising_counts_for_the_piece_filter_and_learning_not_the_day(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        await _plan(client, auth_headers, look.id, TODAY)
        await _compliment(client, auth_headers, TODAY)

        r = await self._set(client, auth_headers, items[1].id, 4)
        assert r.status_code == 200, r.text
        assert r.json()["complimented_count"] == 4
        assert await _complimented(client, auth_headers, items[1].id) == 4
        assert await _complimented(client, auth_headers, items[0].id) == 1

        listed = await client.get(
            f"{API}/items", headers=auth_headers, params={"complimented": True}
        )
        counts = {i["id"]: i["complimented_count"] for i in listed.json()["items"]}
        assert counts[str(items[1].id)] == 4

        # The dashboard's day counter and its undo only know the taps.
        day = await client.get(f"{API}/plans/day/{TODAY.isoformat()}", headers=auth_headers)
        assert day.json()["compliments"] == 1
        r = await client.delete(
            f"{API}/plans/day/{TODAY.isoformat()}/compliments/last", headers=auth_headers
        )
        assert r.json() == {"compliments": 0}
        assert await _complimented(client, auth_headers, items[1].id) == 3

    async def test_lowering_takes_hand_set_ones_first_and_zero_leaves_the_filter(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        await _plan(client, auth_headers, look.id, TODAY)
        await _compliment(client, auth_headers, TODAY)
        await self._set(client, auth_headers, items[0].id, 3)

        r = await self._set(client, auth_headers, items[0].id, 1)
        assert r.json()["complimented_count"] == 1
        # The tapped one is left, so the day still has its compliment.
        day = await client.get(f"{API}/plans/day/{TODAY.isoformat()}", headers=auth_headers)
        assert day.json()["compliments"] == 1

        r = await self._set(client, auth_headers, items[0].id, 0)
        assert r.json()["complimented_count"] == 0
        assert await _complimented(client, auth_headers, items[1].id) == 1
        listed = await client.get(
            f"{API}/items", headers=auth_headers, params={"complimented": True}
        )
        assert [i["id"] for i in listed.json()["items"]] == [str(items[1].id)]

    async def test_a_negative_count_is_refused(
        self, client, db_session, test_user, auth_headers, clock
    ):
        _, items = await _look(db_session, test_user)
        r = await self._set(client, auth_headers, items[0].id, -1)
        assert r.status_code == 422
