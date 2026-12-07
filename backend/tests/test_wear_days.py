"""Wear counts come from the days, wash tracking is gone, and a day can be filled in, swapped
or emptied from the calendar (Michael, 2026-12-06).

- A piece's wear count is a lifetime counter: +1 for each day that is over and whose outfit
  still holds the piece. Plans and today never count; a swap or removal takes it back.
- Nothing is left out of suggestions because it "needs a wash", and the wash endpoints are gone.
"""

from datetime import date, timedelta
from unittest.mock import patch

from sqlalchemy import select

from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem
from app.models.user import User
from app.services.wear_days import refresh_wear_stats
from tests import test_plans
from tests.test_plans import API, TODAY, _item, _log, _look, _plan
from tests.wear_days_helpers import add_worn_day

YESTERDAY = TODAY - timedelta(days=1)
# The user's clock fixture of the plan tests: set_day(day, hour).
clock = test_plans.clock


async def _item_json(client, headers, item_id) -> dict:
    r = await client.get(f"{API}/items/{item_id}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def _count(client, headers, item_id) -> tuple[int, str | None]:
    body = await _item_json(client, headers, item_id)
    return body["wear_count"], body["last_worn_at"]


class TestLifetimeCounter:
    async def test_a_day_counts_once_it_is_over(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        r = await _log(client, auth_headers, TODAY, [items[0].id])
        assert r.status_code == 201, r.text
        assert await _count(client, auth_headers, items[0].id) == (0, None)

        clock(TODAY + timedelta(days=1))
        assert await _count(client, auth_headers, items[0].id) == (1, TODAY.isoformat())

    async def test_a_plan_does_not_count_until_its_day_is_over(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        assert (await _plan(client, auth_headers, look.id, TODAY)).status_code == 201
        assert (
            await _plan(client, auth_headers, look.id, TODAY + timedelta(days=1))
        ).status_code == 201
        assert await _count(client, auth_headers, items[0].id) == (0, None)

        clock(TODAY + timedelta(days=1))
        assert await _count(client, auth_headers, items[0].id) == (1, TODAY.isoformat())
        clock(TODAY + timedelta(days=2))
        assert await _count(client, auth_headers, items[0].id) == (
            2,
            (TODAY + timedelta(days=1)).isoformat(),
        )

    async def test_two_records_on_one_day_count_once(
        self, client, db_session, test_user, auth_headers, clock
    ):
        shirt = await _item(db_session, test_user, "shirt")
        await add_worn_day(db_session, test_user, [shirt], YESTERDAY)
        await add_worn_day(db_session, test_user, [shirt], YESTERDAY)
        await db_session.commit()
        assert await _count(client, auth_headers, shirt.id) == (1, YESTERDAY.isoformat())

    async def test_a_piece_taken_out_of_the_days_outfit_stops_counting(
        self, client, db_session, test_user, auth_headers, clock
    ):
        shirt = await _item(db_session, test_user, "shirt")
        jeans = await _item(db_session, test_user, "jeans")
        day = await add_worn_day(db_session, test_user, [shirt, jeans], YESTERDAY)
        await db_session.commit()
        assert await _count(client, auth_headers, jeans.id) == (1, YESTERDAY.isoformat())

        await db_session.execute(
            OutfitItem.__table__.delete().where(
                OutfitItem.outfit_id == day.id, OutfitItem.item_id == jeans.id
            )
        )
        await db_session.commit()
        assert await _count(client, auth_headers, jeans.id) == (0, None)
        assert await _count(client, auth_headers, shirt.id) == (1, YESTERDAY.isoformat())

    async def test_changing_the_pieces_of_a_past_day_moves_the_wear(
        self, client, db_session, test_user, auth_headers, clock
    ):
        # Michael 2026-12-07: changing a past day's pieces adjusts the counts afterwards: the
        # removed piece -1, the added piece +1, the kept piece unchanged.
        shirt = await _item(db_session, test_user, "shirt")
        jeans = await _item(db_session, test_user, "jeans")
        skirt = await _item(db_session, test_user, "skirt")
        await add_worn_day(db_session, test_user, [shirt, jeans], YESTERDAY)
        await db_session.commit()
        assert await _count(client, auth_headers, jeans.id) == (1, YESTERDAY.isoformat())

        r = await _log(client, auth_headers, YESTERDAY, [shirt.id, skirt.id], replace=True)
        assert r.status_code == 201, r.text
        assert await _count(client, auth_headers, shirt.id) == (1, YESTERDAY.isoformat())
        assert await _count(client, auth_headers, jeans.id) == (0, None)
        assert await _count(client, auth_headers, skirt.id) == (1, YESTERDAY.isoformat())

    async def test_a_stored_count_from_before_is_corrected(
        self, client, db_session, test_user, auth_headers, clock
    ):
        """Counts kept by hand before (item "worn" button, wash era) give way to the days."""
        shirt = await _item(db_session, test_user, "shirt")
        shirt.wear_count = 7
        await db_session.commit()
        assert await _count(client, auth_headers, shirt.id) == (0, None)

    async def test_only_the_users_own_pieces_change(
        self, client, db_session, test_user, auth_headers, clock
    ):
        from tests.test_tryon import _other_user

        other, _ = await _other_user(db_session)
        theirs = await _item(db_session, other, "shirt")
        theirs.wear_count = 4
        theirs_id = theirs.id
        await db_session.commit()
        await client.get(f"{API}/items", headers=auth_headers)
        db_session.expire_all()
        assert (await db_session.get(ClothingItem, theirs_id)).wear_count == 4


class TestItemWearViews:
    async def test_history_and_stats_list_the_days_that_are_over(
        self, client, db_session, test_user, auth_headers, clock
    ):
        shirt = await _item(db_session, test_user, "shirt")
        await add_worn_day(db_session, test_user, [shirt], TODAY - timedelta(days=3))
        await add_worn_day(db_session, test_user, [shirt], YESTERDAY, occasion="office")
        await db_session.commit()
        await _log(client, auth_headers, TODAY, [shirt.id])

        history = await client.get(f"{API}/items/{shirt.id}/history", headers=auth_headers)
        assert [h["worn_at"] for h in history.json()] == [
            YESTERDAY.isoformat(),
            (TODAY - timedelta(days=3)).isoformat(),
        ]
        assert history.json()[0]["outfit"]["items"][0]["id"] == str(shirt.id)

        stats = (
            await client.get(f"{API}/items/{shirt.id}/wear-stats", headers=auth_headers)
        ).json()
        assert stats["total_wears"] == 2
        assert stats["days_since_last_worn"] == 1
        assert await _count(client, auth_headers, shirt.id) == (2, YESTERDAY.isoformat())

    async def test_wear_and_wash_buttons_are_gone(
        self, client, db_session, test_user, auth_headers, clock
    ):
        shirt = await _item(db_session, test_user, "shirt")
        await db_session.commit()
        for path in ("wear", "wash"):
            r = await client.post(f"{API}/items/{shirt.id}/{path}", headers=auth_headers, json={})
            assert r.status_code in (404, 405), (path, r.status_code)
        r = await client.get(f"{API}/items/{shirt.id}/wash-history", headers=auth_headers)
        assert r.status_code in (404, 405)
        body = await _item_json(client, auth_headers, shirt.id)
        assert not {"needs_wash", "wears_since_wash", "wash_interval"} & set(body)


class TestNoWashExclusion:
    async def test_a_piece_marked_dirty_before_is_still_suggested(
        self, db_session, test_user, clock
    ):
        from app.services.recommendation_service import RecommendationService

        shirt = await _item(db_session, test_user, "t-shirt")
        shirt.needs_wash = True
        await db_session.commit()
        candidates = await RecommendationService(db_session).get_candidate_items(
            test_user, weather=None, occasion="casual", preferences=None, exclude_items=[]
        )
        assert shirt.id in {c.id for c in candidates}

    async def test_the_worker_has_no_wash_reminder(self):
        from app.workers.worker import WorkerSettings

        assert not [f for f in WorkerSettings.functions if "wash" in f.__name__]


class TestDayFromTheCalendar:
    async def test_emptying_a_worn_day_takes_it_back(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        r = await client.post(
            f"{API}/outfits/{look.id}/wear-today",
            headers=auth_headers,
            json={"scheduled_for": YESTERDAY.isoformat()},
        )
        assert r.status_code == 200, r.text
        assert await _count(client, auth_headers, items[0].id) == (1, YESTERDAY.isoformat())

        r = await client.delete(f"{API}/plans/day/{YESTERDAY}/worn", headers=auth_headers)
        assert r.status_code == 204
        day = (await client.get(f"{API}/plans/day/{YESTERDAY}", headers=auth_headers)).json()
        assert day["worn"] == [] and day["plan"] is None
        assert await _count(client, auth_headers, items[0].id) == (0, None)
        # The lookbook look itself stays.
        assert (
            await client.get(f"{API}/outfits/{look.id}", headers=auth_headers)
        ).status_code == 200

    async def test_emptying_a_day_with_nothing_worn_is_harmless(
        self, client, db_session, test_user, auth_headers, clock
    ):
        r = await client.delete(f"{API}/plans/day/{YESTERDAY}/worn", headers=auth_headers)
        assert r.status_code == 204

    async def test_every_way_to_fill_a_past_day_accepts_the_same_days(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        a_month_ago = TODAY - timedelta(days=30)
        too_old = TODAY - timedelta(days=366)

        assert (await _log(client, auth_headers, a_month_ago, [items[0].id])).status_code == 201
        r = await _log(client, auth_headers, too_old, [items[0].id])
        assert r.status_code == 400
        assert r.json()["error_code"] == "WEAR_LOG_DATE_OUT_OF_RANGE"

        r = await client.post(
            f"{API}/outfits/{look.id}/wear-today",
            headers=auth_headers,
            json={"scheduled_for": too_old.isoformat()},
        )
        assert r.status_code == 400
        assert r.json()["error_code"] == "WEAR_LOG_DATE_OUT_OF_RANGE"
        r = await _log(client, auth_headers, TODAY + timedelta(days=1), [items[0].id])
        assert r.status_code == 400
        assert r.json()["error_code"] == "WEAR_DATE_IN_FUTURE"

    async def test_rating_an_outfit_does_not_mark_it_worn(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        r = await client.post(
            f"{API}/outfits/{look.id}/feedback", headers=auth_headers, json={"rating": 4}
        )
        assert r.status_code == 200, r.text
        worn = (
            await db_session.execute(
                select(Outfit.id).where(
                    Outfit.user_id == test_user.id, Outfit.scheduled_for.is_not(None)
                )
            )
        ).all()
        assert worn == []


class TestWorker:
    async def test_the_hourly_job_updates_counts_of_users_without_plans(
        self, db_session, test_user, clock
    ):
        from app.workers.plans import _wear_past_plans_inner

        shirt = await _item(db_session, test_user, "shirt")
        shirt_id = shirt.id
        await add_worn_day(db_session, test_user, [shirt], YESTERDAY)
        await db_session.commit()

        class _Factory:
            def __call__(self):
                return db_session

        with patch.object(db_session, "close", autospec=True):
            await _wear_past_plans_inner({"db_session_factory": _Factory()})
        db_session.expire_all()
        assert (await db_session.get(ClothingItem, shirt_id)).wear_count == 1


async def test_refresh_reports_how_many_pieces_changed(db_session, test_user, clock):
    shirt = await _item(db_session, test_user, "shirt")
    await add_worn_day(db_session, test_user, [shirt], YESTERDAY)
    await db_session.commit()
    user = await db_session.get(User, test_user.id)
    assert await refresh_wear_stats(db_session, user) == 1
    assert await refresh_wear_stats(db_session, user) == 0


def test_today_is_not_a_settled_day():
    from app.services.wear_days import settled_wear_days

    sql = str(settled_wear_days(test_today_is_not_a_settled_day, date(2026, 1, 1)))
    assert "scheduled_for <" in sql
