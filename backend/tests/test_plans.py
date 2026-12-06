"""Planned outfits: planning, one outfit per day, past days counting as worn, and every view
staying honest.

The rule under test everywhere: planned is not worn while its day can still change. Once the
day is over (the user's midnight) the plan counts as worn, with no question asked (Michael,
2026-12-06).
"""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.family import Family
from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.plan import OutfitPlan
from app.models.user import User
from app.services.notification_service import NotificationDispatcher
from tests.test_tryon import _other_user

TODAY = date(2026, 12, 4)
API = "/api/v1"


@pytest.fixture
def clock():
    """The user's clock (UTC users): set_day(day, hour)."""
    with patch("app.utils.timezone.datetime") as mocked:

        def set_day(day: date = TODAY, hour: int = 9) -> None:
            mocked.now.return_value = datetime(day.year, day.month, day.day, hour, tzinfo=UTC)

        set_day()
        yield set_day


async def _item(db: AsyncSession, user: User, type_: str) -> ClothingItem:
    item = ClothingItem(
        user_id=user.id, type=type_, image_path=f"{user.id}/{type_}.jpg", status=ItemStatus.ready
    )
    db.add(item)
    await db.flush()
    return item


async def _look(
    db: AsyncSession,
    user: User,
    items: list[ClothingItem] | None = None,
    *,
    day: date | None = None,
    source: OutfitSource = OutfitSource.manual,
    status: OutfitStatus = OutfitStatus.pending,
    name: str | None = "Office",
) -> tuple[Outfit, list[ClothingItem]]:
    """A lookbook look (no day) or, with a day, a suggestion for that day."""
    items = items or [await _item(db, user, "t-shirt"), await _item(db, user, "jeans")]
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        status=status,
        source=source,
        scheduled_for=day,
        name=name if day is None else None,
    )
    db.add(outfit)
    await db.flush()
    for pos, item in enumerate(items):
        db.add(OutfitItem(outfit_id=outfit.id, item_id=item.id, position=pos))
    db.add(UserFeedback(outfit_id=outfit.id, accepted=True if day is None else None))
    await db.commit()
    # Requests load their own copies, as each request has its own session in the app.
    db.expunge_all()
    return outfit, items


async def _suggestion(db, user, day, items=None, status=OutfitStatus.pending):
    return await _look(db, user, items, day=day, source=OutfitSource.on_demand, status=status)


async def _plan(client: AsyncClient, headers, outfit_id, day: date, replace=False):
    return await client.post(
        f"{API}/plans",
        headers=headers,
        json={"outfit_id": str(outfit_id), "day": day.isoformat(), "replace": replace},
    )


async def _plans(client: AsyncClient, headers) -> list[tuple[str, str]]:
    response = await client.get(f"{API}/plans", headers=headers)
    assert response.status_code == 200, response.text
    return [(p["day"], p["outfit"]["id"]) for p in response.json()]


async def _wears(db: AsyncSession, item_ids) -> list[tuple]:
    db.expire_all()
    rows = await db.execute(
        select(ItemHistory.item_id, ItemHistory.worn_at).where(ItemHistory.item_id.in_(item_ids))
    )
    return sorted(rows.all())


async def _wear_count(db: AsyncSession, item_id) -> int:
    db.expire_all()
    return (await db.get(ClothingItem, item_id)).wear_count


async def _log(client, headers, day: date, item_ids, replace=False):
    return await client.post(
        f"{API}/wear-check/log",
        headers=headers,
        json={
            "worn_on": day.isoformat(),
            "items": [str(i) for i in item_ids],
            "replace": replace,
        },
    )


async def _taken(response) -> None:
    assert response.status_code == 409, response.text
    assert response.json()["error_code"] == "PLAN_DAY_TAKEN"


async def _day_cards(client, headers, day: date) -> list[dict]:
    """The calendar's cards for a day (History and Outfits calendar use group=day)."""
    response = await client.get(
        f"{API}/outfits",
        headers=headers,
        params={"date_from": day.isoformat(), "date_to": day.isoformat(), "group": "day"},
    )
    assert response.status_code == 200, response.text
    return response.json()["outfits"]


async def _outfit_card(client, headers, outfit_id) -> dict:
    response = await client.get(f"{API}/outfits/{outfit_id}/group", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


class TestPlanning:
    async def test_plans_a_lookbook_look_ahead(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _ = await _look(db_session, test_user)
        friday = TODAY + timedelta(days=7)
        response = await _plan(client, auth_headers, look.id, friday)
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["day"] == friday.isoformat()
        assert body["outfit"]["id"] == str(look.id)
        assert await _plans(client, auth_headers) == [(friday.isoformat(), str(look.id))]

    async def test_planning_a_suggestion_accepts_it(
        self, client, db_session, test_user, auth_headers, clock
    ):
        suggestion, _ = await _suggestion(db_session, test_user, TODAY)
        tomorrow = TODAY + timedelta(days=1)
        response = await _plan(client, auth_headers, suggestion.id, tomorrow)
        assert response.status_code == 201
        db_session.expire_all()
        refreshed = await db_session.get(Outfit, suggestion.id)
        assert refreshed.status == OutfitStatus.accepted
        # The suggestion stays on the day it was made; the plan is what is on tomorrow.
        assert refreshed.scheduled_for == TODAY

    async def test_today_up_to_a_year_ahead_only(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _ = await _look(db_session, test_user)
        assert (await _plan(client, auth_headers, look.id, TODAY)).status_code == 201
        for day in (TODAY - timedelta(days=1), TODAY + timedelta(days=366)):
            response = await _plan(client, auth_headers, look.id, day)
            assert response.status_code == 400
            assert response.json()["error_code"] == "PLAN_DAY_OUT_OF_RANGE"

    async def test_planning_the_same_look_again_is_harmless(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _ = await _look(db_session, test_user)
        day = TODAY + timedelta(days=2)
        first = (await _plan(client, auth_headers, look.id, day)).json()
        second = await _plan(client, auth_headers, look.id, day)
        assert second.status_code == 201
        assert second.json()["id"] == first["id"]

    async def test_someone_elses_look_or_plan_is_not_found(
        self, client, db_session, test_user, auth_headers, clock
    ):
        other, other_headers = await _other_user(db_session)
        theirs, _ = await _look(db_session, other)
        response = await _plan(client, auth_headers, theirs.id, TODAY)
        assert response.status_code == 404
        their_plan = (await _plan(client, other_headers, theirs.id, TODAY)).json()
        for method, path in (
            ("delete", f"{API}/plans/{their_plan['id']}"),
            ("patch", f"{API}/plans/{their_plan['id']}"),
        ):
            kwargs = {"json": {"day": TODAY.isoformat()}} if method == "patch" else {}
            r = await getattr(client, method)(path, headers=auth_headers, **kwargs)
            assert r.status_code == 404
        assert await _plans(client, auth_headers) == []

    async def test_a_look_without_pieces_cannot_be_planned(
        self, client, db_session, test_user, auth_headers, clock
    ):
        empty = Outfit(
            user_id=test_user.id,
            occasion="casual",
            source=OutfitSource.manual,
            status=OutfitStatus.pending,
        )
        db_session.add(empty)
        await db_session.commit()
        response = await _plan(client, auth_headers, empty.id, TODAY)
        assert response.status_code == 409
        assert response.json()["error_code"] == "PLAN_LOOK_EMPTY"


class TestOneOutfitPerDay:
    async def test_a_taken_day_asks_to_replace(
        self, client, db_session, test_user, auth_headers, clock
    ):
        first, _ = await _look(db_session, test_user)
        second, _ = await _look(db_session, test_user, name="Party")
        day = TODAY + timedelta(days=3)
        assert (await _plan(client, auth_headers, first.id, day)).status_code == 201

        taken = await _plan(client, auth_headers, second.id, day)
        assert taken.status_code == 409
        assert taken.json()["error_code"] == "PLAN_DAY_TAKEN"
        # The dialog shows what is planned there.
        shown = (await client.get(f"{API}/plans/day/{day}", headers=auth_headers)).json()
        assert shown["plan"]["outfit"]["id"] == str(first.id)

        replaced = await _plan(client, auth_headers, second.id, day, replace=True)
        assert replaced.status_code == 201
        assert await _plans(client, auth_headers) == [(day.isoformat(), str(second.id))]

    async def test_the_database_allows_one_plan_per_day(self, db_session, test_user):
        look, _ = await _look(db_session, test_user)
        db_session.add(OutfitPlan(user_id=test_user.id, day=TODAY, outfit_id=look.id))
        db_session.add(OutfitPlan(user_id=test_user.id, day=TODAY, outfit_id=look.id))
        with pytest.raises(IntegrityError):
            await db_session.commit()
        await db_session.rollback()

    async def test_a_day_already_worn_is_taken_and_replacing_takes_the_wear_back(
        self, client, db_session, test_user, auth_headers, clock
    ):
        worn_look, worn_items = await _look(db_session, test_user)
        other_look, _ = await _look(db_session, test_user, name="Other")
        r = await client.post(
            f"{API}/outfits/{worn_look.id}/wear-today", headers=auth_headers, json={}
        )
        assert r.status_code == 200, r.text
        assert await _wear_count(db_session, worn_items[0].id) == 1

        taken = await _plan(client, auth_headers, other_look.id, TODAY)
        assert taken.status_code == 409
        assert taken.json()["error_code"] == "PLAN_DAY_TAKEN"

        replaced = await _plan(client, auth_headers, other_look.id, TODAY, replace=True)
        assert replaced.status_code == 201
        assert await _wears(db_session, [i.id for i in worn_items]) == []
        assert await _day_cards(client, auth_headers, TODAY) == []

    async def test_moving_onto_a_taken_day_asks_too(
        self, client, db_session, test_user, auth_headers, clock
    ):
        a, _ = await _look(db_session, test_user)
        b, _ = await _look(db_session, test_user, name="B")
        mon, tue = TODAY + timedelta(days=3), TODAY + timedelta(days=4)
        plan_a = (await _plan(client, auth_headers, a.id, mon)).json()
        await _plan(client, auth_headers, b.id, tue)

        r = await client.patch(
            f"{API}/plans/{plan_a['id']}", headers=auth_headers, json={"day": tue.isoformat()}
        )
        assert r.status_code == 409
        assert r.json()["error_code"] == "PLAN_DAY_TAKEN"
        r = await client.patch(
            f"{API}/plans/{plan_a['id']}",
            headers=auth_headers,
            json={"day": tue.isoformat(), "replace": True},
        )
        assert r.status_code == 200, r.text
        assert await _plans(client, auth_headers) == [(tue.isoformat(), str(a.id))]


class TestChanging:
    async def test_move_swap_and_remove(self, client, db_session, test_user, auth_headers, clock):
        a, _ = await _look(db_session, test_user)
        b, _ = await _look(db_session, test_user, name="B")
        day, later = TODAY + timedelta(days=1), TODAY + timedelta(days=5)
        plan = (await _plan(client, auth_headers, a.id, day)).json()

        moved = await client.patch(
            f"{API}/plans/{plan['id']}", headers=auth_headers, json={"day": later.isoformat()}
        )
        assert moved.status_code == 200
        swapped = await client.patch(
            f"{API}/plans/{plan['id']}", headers=auth_headers, json={"outfit_id": str(b.id)}
        )
        assert swapped.status_code == 200
        assert await _plans(client, auth_headers) == [(later.isoformat(), str(b.id))]

        past = await client.patch(
            f"{API}/plans/{plan['id']}",
            headers=auth_headers,
            json={"day": (TODAY - timedelta(days=1)).isoformat()},
        )
        assert past.status_code == 400

        removed = await client.delete(f"{API}/plans/{plan['id']}", headers=auth_headers)
        assert removed.status_code == 204
        assert await _plans(client, auth_headers) == []
        # The looks themselves stay.
        assert await db_session.get(Outfit, a.id) is not None

    async def test_turning_a_suggestion_down_drops_its_plan(
        self, client, db_session, test_user, auth_headers, clock
    ):
        suggestion, _ = await _suggestion(db_session, test_user, TODAY + timedelta(days=1))
        await _plan(client, auth_headers, suggestion.id, TODAY + timedelta(days=1))
        r = await client.post(f"{API}/outfits/{suggestion.id}/reject", headers=auth_headers)
        assert r.status_code == 200
        assert await _plans(client, auth_headers) == []

    async def test_accepting_a_suggestion_for_a_coming_day_plans_it(
        self, client, db_session, test_user, auth_headers, clock
    ):
        tomorrow = TODAY + timedelta(days=1)
        scheduled, _ = await _suggestion(db_session, test_user, tomorrow)
        r = await client.post(f"{API}/outfits/{scheduled.id}/accept", headers=auth_headers)
        assert r.status_code == 200, r.text
        assert await _plans(client, auth_headers) == [(tomorrow.isoformat(), str(scheduled.id))]

        other, _ = await _suggestion(db_session, test_user, tomorrow)
        taken = await client.post(f"{API}/outfits/{other.id}/accept", headers=auth_headers)
        assert taken.status_code == 409
        assert taken.json()["error_code"] == "PLAN_DAY_TAKEN"

        # An old suggestion is only accepted: a past day is not planned.
        old, _ = await _suggestion(db_session, test_user, TODAY - timedelta(days=3))
        r = await client.post(f"{API}/outfits/{old.id}/accept", headers=auth_headers)
        assert r.status_code == 200
        assert len(await _plans(client, auth_headers)) == 1


class TestRecordsGoingAway:
    async def test_deleting_the_look_moves_the_plan_to_its_copy(
        self, client, db_session, test_user, auth_headers, clock
    ):
        suggestion, items = await _suggestion(db_session, test_user, TODAY)
        lookbook, _ = await _look(db_session, test_user, items)
        day = TODAY + timedelta(days=2)
        await _plan(client, auth_headers, suggestion.id, day)

        r = await client.delete(f"{API}/outfits/{suggestion.id}", headers=auth_headers)
        assert r.status_code == 204
        assert await _plans(client, auth_headers) == [(day.isoformat(), str(lookbook.id))]

        r = await client.delete(f"{API}/outfits/{lookbook.id}", headers=auth_headers)
        assert r.status_code == 204
        assert await _plans(client, auth_headers) == []

    async def test_removing_a_tag_keeps_the_plan_on_the_record_that_stays(
        self, client, db_session, test_user, auth_headers, clock
    ):
        suggestion, items = await _suggestion(db_session, test_user, TODAY)
        lookbook, _ = await _look(db_session, test_user, items)
        day = TODAY + timedelta(days=2)
        await _plan(client, auth_headers, suggestion.id, day)
        r = await client.post(
            f"{API}/outfits/{lookbook.id}/tags/remove", headers=auth_headers, json={"tag": "ai"}
        )
        assert r.status_code == 200, r.text
        assert r.json()["planned_days"] == [day.isoformat()]
        assert await _plans(client, auth_headers) == [(day.isoformat(), str(lookbook.id))]

    async def test_bulk_delete_drops_plans_of_looks_that_are_gone(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _ = await _look(db_session, test_user)
        await _plan(client, auth_headers, look.id, TODAY + timedelta(days=1))
        r = await client.post(
            f"{API}/outfits/bulk/delete", headers=auth_headers, json={"outfit_ids": [str(look.id)]}
        )
        assert r.status_code == 200, r.text
        assert await _plans(client, auth_headers) == []

    async def test_a_deleted_piece_leaves_the_plan_with_the_rest(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        await _plan(client, auth_headers, look.id, TODAY + timedelta(days=1))
        await db_session.delete(await db_session.get(ClothingItem, items[0].id))
        await db_session.commit()
        plans = (await client.get(f"{API}/plans", headers=auth_headers)).json()
        assert [i["id"] for i in plans[0]["outfit"]["items"]] == [str(items[1].id)]


class TestPastDaysCountAsWorn:
    async def test_a_plan_stays_a_plan_through_its_day_and_is_worn_after(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        ids = [i.id for i in items]
        plan = (await _plan(client, auth_headers, look.id, TODAY)).json()

        clock(TODAY, 23)
        assert await _plans(client, auth_headers) == [(TODAY.isoformat(), str(look.id))]
        assert await _wears(db_session, ids) == []

        # The next request after midnight finds the day over.
        clock(TODAY + timedelta(days=1), 0)
        assert await _plans(client, auth_headers) == []
        assert await _wears(db_session, ids) == sorted((i, TODAY) for i in ids)
        cards = await _day_cards(client, auth_headers, TODAY)
        assert [c["group"]["tags"] for c in cards] == [["worn"]]
        assert cards[0]["scheduled_for"] == TODAY.isoformat()
        assert cards[0]["feedback"]["worn_at"] == TODAY.isoformat()
        # The plan is gone; changing it now is not possible.
        r = await client.delete(f"{API}/plans/{plan['id']}", headers=auth_headers)
        assert r.status_code == 404
        # The look itself stays in the lookbook.
        assert "lookbook" in (await _outfit_card(client, auth_headers, look.id))["tags"]

    async def test_the_user_s_own_midnight_counts(
        self, client, db_session, test_user, auth_headers, clock
    ):
        test_user.timezone = "America/New_York"
        await db_session.commit()
        look, items = await _look(db_session, test_user)
        clock(TODAY, 15)
        await _plan(client, auth_headers, look.id, TODAY)
        # 2 am UTC the next day is still the evening of TODAY in New York.
        clock(TODAY + timedelta(days=1), 2)
        assert await _plans(client, auth_headers) == [(TODAY.isoformat(), str(look.id))]
        clock(TODAY + timedelta(days=1), 6)
        assert await _plans(client, auth_headers) == []
        assert await _wears(db_session, [items[0].id]) == [(items[0].id, TODAY)]

    async def test_several_past_days_all_count_once(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        days = [TODAY, TODAY + timedelta(days=1), TODAY + timedelta(days=2)]
        for day in days:
            await _plan(client, auth_headers, look.id, day)
        clock(TODAY + timedelta(days=5))
        await _plans(client, auth_headers)
        await _plans(client, auth_headers)
        assert await _wears(db_session, [items[0].id]) == [(items[0].id, d) for d in days]
        assert await _wear_count(db_session, items[0].id) == 3

    async def test_the_hourly_job_does_it_for_users_who_stay_away(
        self, db_session, test_user, clock
    ):
        from app.workers.plans import _wear_past_plans_inner

        look, items = await _look(db_session, test_user)
        db_session.add(OutfitPlan(user_id=test_user.id, day=TODAY, outfit_id=look.id))
        await db_session.commit()
        clock(TODAY + timedelta(days=1), 1)

        class _Session:
            """The job closes its session; the test keeps using this one."""

            def __getattr__(self, name):
                return getattr(db_session, name)

            async def close(self):
                return None

        with (
            patch("app.workers.plans.get_db_session", return_value=_Session()),
            patch("app.workers.plans.date") as mocked_date,
        ):
            mocked_date.today.return_value = TODAY + timedelta(days=1)
            result = await _wear_past_plans_inner({})
        assert result["worn"] >= 1  # other tests leave plans in the shared test database
        assert await _wears(db_session, [items[0].id]) == [(items[0].id, TODAY)]

    async def test_logging_a_planned_day_asks_then_replaces_the_plan(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        dress = await _item(db_session, test_user, "dress")
        await db_session.commit()
        dress_id = dress.id
        await _plan(client, auth_headers, look.id, TODAY)
        await _taken(await _log(client, auth_headers, TODAY, [dress_id]))
        assert await _plans(client, auth_headers) == [(TODAY.isoformat(), str(look.id))]
        r = await _log(client, auth_headers, TODAY, [dress_id], replace=True)
        assert r.status_code == 201, r.text
        assert await _plans(client, auth_headers) == []
        clock(TODAY + timedelta(days=1))
        await _plans(client, auth_headers)
        assert await _wears(db_session, [i.id for i in items]) == []
        assert await _wears(db_session, [dress_id]) == [(dress_id, TODAY)]

    async def test_a_piece_counts_once_a_day(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        await _log(client, auth_headers, TODAY, [items[1].id])
        await _log(client, auth_headers, TODAY, [items[1].id], replace=True)
        assert await _wear_count(db_session, items[1].id) == 1

    async def test_a_coming_day_cannot_be_logged(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        r = await _log(client, auth_headers, TODAY + timedelta(days=1), [items[0].id])
        assert r.status_code == 400
        assert await _wears(db_session, [items[0].id]) == []

    async def test_a_look_without_pieces_left_is_dropped_without_a_wear(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        await _plan(client, auth_headers, look.id, TODAY)
        for item in items:
            await db_session.execute(
                OutfitItem.__table__.delete().where(OutfitItem.item_id == item.id)
            )
        await db_session.commit()
        clock(TODAY + timedelta(days=1))
        assert await _plans(client, auth_headers) == []
        assert await _day_cards(client, auth_headers, TODAY) == []


class TestEveryWayToADayHoldsOneOutfit:
    """Planned or worn, from any screen: a day holds one outfit, a second one asks to replace
    (Michael, 2026-12-06: no double planning, swapping always possible)."""

    async def _one_card(self, client, headers, day):
        """The day shows one worn outfit (a turned-down suggestion of that day may stay)."""
        cards = await _day_cards(client, headers, day)
        worn = [c for c in cards if "worn" in c["group"]["tags"]]
        assert len(worn) == 1, cards
        assert all(c["status"] == "rejected" for c in cards if c not in worn), cards
        return worn[0]

    async def test_logging_twice_asks_and_replacing_keeps_one(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        dress = await _item(db_session, test_user, "dress")
        await db_session.commit()
        dress_id = dress.id
        await _log(client, auth_headers, TODAY, [items[0].id, items[1].id])
        await _taken(await _log(client, auth_headers, TODAY, [dress_id]))
        r = await _log(client, auth_headers, TODAY, [dress_id], replace=True)
        assert r.status_code == 201, r.text
        card = await self._one_card(client, auth_headers, TODAY)
        assert [i["id"] for i in card["items"]] == [str(dress_id)]
        assert await _wears(db_session, [i.id for i in items]) == []
        assert await _wear_count(db_session, items[0].id) == 0

    async def test_a_past_planned_day_can_be_corrected_by_logging(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        dress = await _item(db_session, test_user, "dress")
        await db_session.commit()
        dress_id = dress.id
        await _plan(client, auth_headers, look.id, TODAY)
        clock(TODAY + timedelta(days=1))
        await _plans(client, auth_headers)  # the plan became worn
        await _taken(await _log(client, auth_headers, TODAY, [dress_id]))
        r = await _log(client, auth_headers, TODAY, [dress_id], replace=True)
        assert r.status_code == 201, r.text
        await self._one_card(client, auth_headers, TODAY)
        assert await _wears(db_session, [i.id for i in items]) == []
        assert await _wears(db_session, [dress_id]) == [(dress_id, TODAY)]
        # The look stays in the lookbook.
        assert "lookbook" in (await _outfit_card(client, auth_headers, look.id))["tags"]

    async def test_logging_the_planned_pieces_fulfils_the_plan(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        await _plan(client, auth_headers, look.id, TODAY)
        r = await _log(client, auth_headers, TODAY, [i.id for i in items])
        assert r.status_code == 201, r.text
        assert await _plans(client, auth_headers) == []
        clock(TODAY + timedelta(days=1))
        await _plans(client, auth_headers)
        await self._one_card(client, auth_headers, TODAY)
        assert await _wear_count(db_session, items[0].id) == 1

    async def test_feedback_worn_on_the_planned_suggestion_fulfils_it(
        self, client, db_session, test_user, auth_headers, clock
    ):
        suggestion, items = await _suggestion(db_session, test_user, TODAY)
        await _plan(client, auth_headers, suggestion.id, TODAY)
        r = await client.post(
            f"{API}/outfits/{suggestion.id}/feedback", headers=auth_headers, json={"worn": True}
        )
        assert r.status_code == 200, r.text
        assert await _plans(client, auth_headers) == []
        await self._one_card(client, auth_headers, TODAY)

    async def test_feedback_worn_on_another_outfit_of_a_planned_day_asks(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _ = await _look(db_session, test_user)
        other, other_items = await _suggestion(db_session, test_user, TODAY)
        await _plan(client, auth_headers, look.id, TODAY)
        url = f"{API}/outfits/{other.id}/feedback"
        await _taken(await client.post(url, headers=auth_headers, json={"worn": True}))
        assert await _wears(db_session, [other_items[0].id]) == []
        r = await client.post(url, headers=auth_headers, json={"worn": True, "replace": True})
        assert r.status_code == 200, r.text
        assert await _plans(client, auth_headers) == []
        await self._one_card(client, auth_headers, TODAY)

    async def test_wore_instead_on_a_day_with_another_outfit_asks(
        self, client, db_session, test_user, auth_headers, clock
    ):
        yesterday = TODAY - timedelta(days=1)
        suggestion, items = await _suggestion(db_session, test_user, yesterday)
        dress = await _item(db_session, test_user, "dress")
        await db_session.commit()
        dress_id = dress.id
        await _log(client, auth_headers, yesterday, [items[0].id])
        url = f"{API}/outfits/{suggestion.id}/wore-instead"
        await _taken(await client.post(url, headers=auth_headers, json={"items": [str(dress_id)]}))
        r = await client.post(
            url, headers=auth_headers, json={"items": [str(dress_id)], "replace": True}
        )
        assert r.status_code == 200, r.text
        card = await self._one_card(client, auth_headers, yesterday)
        assert [i["id"] for i in card["items"]] == [str(dress_id)]

    async def test_studio_and_wear_today_ask_too(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        other, _ = await _look(db_session, test_user, name="Other")
        await _plan(client, auth_headers, look.id, TODAY)
        await _taken(
            await client.post(f"{API}/outfits/{other.id}/wear-today", headers=auth_headers, json={})
        )
        await _taken(
            await client.post(
                f"{API}/outfits/studio",
                headers=auth_headers,
                json={"items": [str(items[0].id)], "occasion": "casual", "mark_worn": True},
            )
        )
        # Wearing the planned look itself is no conflict.
        r = await client.post(f"{API}/outfits/{look.id}/wear-today", headers=auth_headers, json={})
        assert r.status_code == 200, r.text
        assert await _plans(client, auth_headers) == []
        await self._one_card(client, auth_headers, TODAY)

    async def test_feedback_worn_on_a_lookbook_look_is_a_dated_copy(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        r = await client.post(
            f"{API}/outfits/{look.id}/feedback", headers=auth_headers, json={"worn": True}
        )
        assert r.status_code == 200, r.text
        card = await self._one_card(client, auth_headers, TODAY)
        assert card["id"] != str(look.id)
        assert card["scheduled_for"] == TODAY.isoformat()
        assert await _wear_count(db_session, items[0].id) == 1
        # The look itself stays undated in the lookbook.
        assert (await client.get(f"{API}/outfits/{look.id}", headers=auth_headers)).json()[
            "scheduled_for"
        ] is None

    async def test_a_day_already_logged_does_not_get_the_plan_as_well(
        self, client, db_session, test_user, auth_headers, clock
    ):
        """Should a plan and a wear ever meet on a past day, the wear is what was worn."""
        look, items = await _look(db_session, test_user)
        dress = await _item(db_session, test_user, "dress")
        await db_session.commit()
        dress_id = dress.id
        await _log(client, auth_headers, TODAY, [dress_id])
        db_session.add(OutfitPlan(user_id=test_user.id, day=TODAY, outfit_id=look.id))
        await db_session.commit()
        clock(TODAY + timedelta(days=1))
        assert await _plans(client, auth_headers) == []
        await self._one_card(client, auth_headers, TODAY)
        assert await _wears(db_session, [i.id for i in items]) == []

    async def test_deleting_a_planned_pairing_keeps_the_plan_on_its_twin(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        pairing, _ = await _look(
            db_session, test_user, items, source=OutfitSource.pairing, name=None
        )
        await _plan(client, auth_headers, pairing.id, TODAY + timedelta(days=2))
        r = await client.delete(f"{API}/pairings/{pairing.id}", headers=auth_headers)
        assert r.status_code in (200, 204), r.text
        assert await _plans(client, auth_headers) == [
            ((TODAY + timedelta(days=2)).isoformat(), str(look.id))
        ]


class TestPlannedTag:
    """Outfits list: a planned look carries "planned" until its day is over, then "worn"; the
    "Worn / Planned" chip (worn_or_planned) shows both (Michael, 2026-12-06)."""

    async def _list(self, client, headers, **params):
        r = await client.get(
            f"{API}/outfits", headers=headers, params={"group": "outfit", **params}
        )
        assert r.status_code == 200, r.text
        return {o["id"]: o["group"]["tags"] for o in r.json()["outfits"]}

    async def test_planned_then_worn_and_both_under_one_chip(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _ = await _look(db_session, test_user)
        other, _ = await _look(db_session, test_user, name="Other")
        await _plan(client, auth_headers, look.id, TODAY + timedelta(days=1))

        cards = await self._list(client, auth_headers)
        assert cards[str(look.id)] == ["lookbook", "planned"]
        assert cards[str(other.id)] == ["lookbook"]
        assert list(await self._list(client, auth_headers, worn_or_planned="true")) == [
            str(look.id)
        ]
        assert await self._list(client, auth_headers, worn="true") == {}

        # The day comes and goes: planned turns into worn, still under the same chip.
        clock(TODAY + timedelta(days=2))
        cards = await self._list(client, auth_headers, worn_or_planned="true")
        assert cards == {str(look.id): ["lookbook", "worn"]}

    async def test_planned_and_worn_never_show_together(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _ = await _look(db_session, test_user)
        await _plan(client, auth_headers, look.id, TODAY + timedelta(days=1))
        await _plan(client, auth_headers, look.id, TODAY + timedelta(days=3))

        # Monday is over and worn, Thursday still ahead: the card stays "planned" only.
        clock(TODAY + timedelta(days=2))
        cards = await self._list(client, auth_headers, worn_or_planned="true")
        assert cards == {str(look.id): ["lookbook", "planned"]}
        assert await self._list(client, auth_headers, worn="true") != {}

        # No plan left: back to "worn".
        clock(TODAY + timedelta(days=4))
        cards = await self._list(client, auth_headers, worn_or_planned="true")
        assert cards == {str(look.id): ["lookbook", "worn"]}

        # Planned again for a later day: "planned" replaces "worn" on the card.
        await _plan(client, auth_headers, look.id, TODAY + timedelta(days=10))
        cards = await self._list(client, auth_headers, worn_or_planned="true")
        assert cards == {str(look.id): ["lookbook", "planned"]}

    async def test_swapping_moves_the_tag(self, client, db_session, test_user, auth_headers, clock):
        look, _ = await _look(db_session, test_user)
        other, _ = await _look(db_session, test_user, name="Other")
        plan = (await _plan(client, auth_headers, look.id, TODAY)).json()
        await client.patch(
            f"{API}/plans/{plan['id']}", headers=auth_headers, json={"outfit_id": str(other.id)}
        )
        cards = await self._list(client, auth_headers, worn_or_planned="true")
        assert cards == {str(other.id): ["lookbook", "planned"]}

    async def test_removing_the_tag_unplans_and_keeps_the_look(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _ = await _look(db_session, test_user)
        await _plan(client, auth_headers, look.id, TODAY + timedelta(days=3))
        await _plan(client, auth_headers, look.id, TODAY + timedelta(days=5))
        r = await client.post(
            f"{API}/outfits/{look.id}/tags/remove", headers=auth_headers, json={"tag": "planned"}
        )
        assert r.status_code == 200, r.text
        assert r.json()["tags"] == ["lookbook"]
        assert await _plans(client, auth_headers) == []
        assert (await self._list(client, auth_headers))[str(look.id)] == ["lookbook"]
        again = await client.post(
            f"{API}/outfits/{look.id}/tags/remove", headers=auth_headers, json={"tag": "planned"}
        )
        assert again.status_code == 404

    async def test_bulk_delete_under_the_chip_unplans_looks_and_deletes_wears(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        worn_look, worn_items = await _look(db_session, test_user, name="Worn one")
        await _plan(client, auth_headers, look.id, TODAY + timedelta(days=1))
        await _plan(client, auth_headers, worn_look.id, TODAY)
        clock(TODAY + timedelta(days=1))
        cards = await client.get(
            f"{API}/outfits",
            headers=auth_headers,
            params={"group": "outfit", "worn_or_planned": "true"},
        )
        ids = [
            m["id"]
            for card in cards.json()["outfits"]
            for m in card["group"]["members"]
            if m["matches_filter"]
        ]
        r = await client.post(
            f"{API}/outfits/bulk/delete",
            headers=auth_headers,
            json={"outfit_ids": ids, "keep_planned_looks": True},
        )
        assert r.status_code == 200, r.text
        assert await _plans(client, auth_headers) == []
        assert await _wears(db_session, [i.id for i in worn_items]) == []
        listed = await self._list(client, auth_headers)
        # Both looks stay in the lookbook; the wear and the plan are gone.
        assert listed == {str(look.id): ["lookbook"], str(worn_look.id): ["lookbook"]}

        # Select all under the chip does the same.
        await _plan(client, auth_headers, look.id, TODAY + timedelta(days=2))
        r = await client.post(
            f"{API}/outfits/bulk/delete",
            headers=auth_headers,
            json={
                "select_all": True,
                "filters": {"worn_or_planned": True},
                "keep_planned_looks": True,
            },
        )
        assert r.status_code == 200, r.text
        assert await _plans(client, auth_headers) == []
        assert str(look.id) in await self._list(client, auth_headers)

    async def test_day_cards_and_family_do_not_show_plans(
        self, client, db_session, test_user, auth_headers, clock
    ):
        family = Family(name="Fam", invite_code=f"PLT{uuid4().hex[:6]}", created_by=test_user.id)
        db_session.add(family)
        await db_session.flush()
        test_user.family_id = family.id
        await db_session.commit()
        user_id = test_user.id
        _, sister_headers = await _other_user(db_session, family_id=family.id)
        suggestion, _ = await _suggestion(db_session, test_user, TODAY + timedelta(days=1))
        await _plan(client, auth_headers, suggestion.id, TODAY + timedelta(days=2))
        day = await _day_cards(client, auth_headers, TODAY + timedelta(days=1))
        assert [c["group"]["tags"] for c in day] == [["ai"]]
        seen = await client.get(
            f"{API}/outfits",
            headers=sister_headers,
            params={"family_member_id": str(user_id), "group": "day", "worn_or_planned": "true"},
        )
        assert seen.status_code == 200, seen.text
        assert seen.json()["total"] == 0


class TestNothingInTheFutureIsWorn:
    async def test_wear_today_and_studio_refuse_a_future_day(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        tomorrow = (TODAY + timedelta(days=1)).isoformat()
        r = await client.post(
            f"{API}/outfits/{look.id}/wear-today",
            headers=auth_headers,
            json={"scheduled_for": tomorrow},
        )
        assert r.status_code == 400
        assert r.json()["error_code"] == "WEAR_DATE_IN_FUTURE"
        r = await client.post(
            f"{API}/outfits/studio",
            headers=auth_headers,
            json={
                "items": [str(items[0].id)],
                "occasion": "casual",
                "scheduled_for": tomorrow,
                "mark_worn": True,
            },
        )
        assert r.status_code == 400
        assert await _wears(db_session, [i.id for i in items]) == []

    async def test_feedback_worn_uses_the_outfits_own_day(
        self, client, db_session, test_user, auth_headers, clock
    ):
        two_days_ago = TODAY - timedelta(days=2)
        old, old_items = await _suggestion(db_session, test_user, two_days_ago)
        r = await client.post(
            f"{API}/outfits/{old.id}/feedback", headers=auth_headers, json={"worn": True}
        )
        assert r.status_code == 200, r.text
        assert r.json()["worn_at"] == two_days_ago.isoformat()
        assert await _wears(db_session, [old_items[0].id]) == [(old_items[0].id, two_days_ago)]

        coming, coming_items = await _suggestion(db_session, test_user, TODAY + timedelta(days=1))
        r = await client.post(
            f"{API}/outfits/{coming.id}/feedback", headers=auth_headers, json={"worn": True}
        )
        assert r.status_code == 400
        assert r.json()["error_code"] == "WEAR_DATE_IN_FUTURE"
        assert await _wears(db_session, [coming_items[0].id]) == []


class TestSuggestionsForADay:
    async def test_any_plannable_day_but_no_past_or_later_day(
        self, client, db_session, test_user, auth_headers, clock
    ):
        for day in (TODAY - timedelta(days=1), TODAY + timedelta(days=366)):
            r = await client.post(
                f"{API}/outfits/suggest-options",
                headers=auth_headers,
                json={"occasion": "casual", "for_date": day.isoformat()},
            )
            assert r.status_code == 400
            assert r.json()["error_code"] == "SUGGEST_DAY_OUT_OF_RANGE"


class TestNotification:
    async def test_a_plan_is_announced_for_its_day(self, db_session, test_user, clock):
        look, _ = await _look(db_session, test_user, name="Office")
        tomorrow = TODAY + timedelta(days=1)
        message = NotificationDispatcher(db_session)._build_outfit_message(
            look, test_user, tomorrow
        )
        assert message.title.startswith("Tomorrow's")
        assert "planned outfit for tomorrow" in message.greeting


class TestFullFlow:
    """A look from the lookbook, planned, moved, swapped and worn: every view at every step."""

    async def _views(self, client, db_session, headers, look_id, items, day, family_headers):
        analytics = (await client.get(f"{API}/analytics", headers=headers)).json()
        worn_list = (
            await client.get(f"{API}/outfits", headers=headers, params={"worn": "true"})
        ).json()
        family = (
            await client.get(
                f"{API}/outfits",
                headers=family_headers,
                params={"family_member_id": str(self.user_id), "group": "day"},
            )
        ).json()
        card = await _outfit_card(client, headers, look_id)
        return {
            "wears": await _wears(db_session, [i.id for i in items]),
            "wear_count": await _wear_count(db_session, items[0].id),
            "total_wears": analytics["wardrobe"]["total_wears"],
            "worn_list": worn_list["total"],
            "day_cards": await _day_cards(client, headers, day),
            "family": family["total"],
            "card_tags": card["tags"],
            "card_wear_count": card["wear_count"],
            "planned_days": card["planned_days"],
        }

    async def test_planned_is_not_worn_until_the_day_is_over(
        self, client, db_session, test_user, auth_headers, clock
    ):
        family = Family(name="Fam", invite_code=f"PLN{uuid4().hex[:6]}", created_by=test_user.id)
        db_session.add(family)
        await db_session.flush()
        test_user.family_id = family.id
        await db_session.commit()
        _, sister_headers = await _other_user(db_session, family_id=family.id)
        self.user_id = test_user.id

        look, items = await _look(db_session, test_user, name="Office")
        friday, saturday = TODAY + timedelta(days=7), TODAY + timedelta(days=8)

        # Planned for Friday, moved to Saturday: nothing counts anywhere.
        plan = (await _plan(client, auth_headers, look.id, friday)).json()
        await client.patch(
            f"{API}/plans/{plan['id']}", headers=auth_headers, json={"day": saturday.isoformat()}
        )
        views = await self._views(
            client, db_session, auth_headers, look.id, items, saturday, sister_headers
        )
        assert views == {
            "wears": [],
            "wear_count": 0,
            "total_wears": 0,
            "worn_list": 0,
            "day_cards": [],
            "family": 0,
            "card_tags": ["lookbook", "planned"],
            "card_wear_count": 0,
            "planned_days": [saturday.isoformat()],
        }

        # Saturday comes: still a plan the whole day, so it can still be swapped.
        clock(saturday, 10)
        day = (await client.get(f"{API}/plans/day/{saturday}", headers=auth_headers)).json()
        assert day["plan"]["id"] == plan["id"] and day["worn"] == []
        other, _ = await _look(db_session, test_user, name="Weekend")
        swapped = await client.patch(
            f"{API}/plans/{plan['id']}", headers=auth_headers, json={"outfit_id": str(other.id)}
        )
        assert swapped.status_code == 200, swapped.text
        back = await client.patch(
            f"{API}/plans/{plan['id']}", headers=auth_headers, json={"outfit_id": str(look.id)}
        )
        assert back.status_code == 200, back.text
        clock(saturday, 23)
        views = await self._views(
            client, db_session, auth_headers, look.id, items, saturday, sister_headers
        )
        assert views["wears"] == [] and views["planned_days"] == [saturday.isoformat()]

        # Sunday: Saturday is over, so the plan counts as worn everywhere.
        clock(saturday + timedelta(days=1), 8)
        views = await self._views(
            client, db_session, auth_headers, look.id, items, saturday, sister_headers
        )
        assert views["wears"] == sorted((i.id, saturday) for i in items)
        assert views["wear_count"] == 1
        assert views["total_wears"] == 2
        assert views["worn_list"] == 1
        assert [c["group"]["tags"] for c in views["day_cards"]] == [["worn"]]
        assert views["family"] == 1
        assert views["card_tags"] == ["lookbook", "worn"]
        assert views["card_wear_count"] == 1
        assert views["planned_days"] == []
        day = (await client.get(f"{API}/plans/day/{saturday}", headers=auth_headers)).json()
        assert day["plan"] is None and len(day["worn"]) == 1

        # Removing "Worn" takes it all back, as before plans existed.
        r = await client.post(
            f"{API}/outfits/{look.id}/tags/remove", headers=auth_headers, json={"tag": "worn"}
        )
        assert r.status_code == 200, r.text
        views = await self._views(
            client, db_session, auth_headers, look.id, items, saturday, sister_headers
        )
        assert views["wears"] == [] and views["wear_count"] == 0 and views["day_cards"] == []


class TestMigration:
    async def test_open_choices_from_today_on_became_plans(self, db_session, test_user):
        """Before plans, "Wear this" left an accepted, unanswered outfit for a day. The migration
        turns those of today and later into plans, newest per day; past ones stay as they were
        (they never counted, and nobody is asked any more)."""
        from sqlalchemy import text

        from tests.migration_helpers import migration_downgrade

        today = date.today()
        async with migration_downgrade(db_session, "d1a2b3c4e5f6"):
            items = [await _item(db_session, test_user, "shirt")]
            await db_session.commit()

            async def chosen(day, **feedback):
                outfit, _ = await _suggestion(
                    db_session, test_user, day, items, status=OutfitStatus.accepted
                )
                if feedback:
                    fb = (
                        await db_session.execute(
                            select(UserFeedback).where(UserFeedback.outfit_id == outfit.id)
                        )
                    ).scalar_one()
                    for key, value in feedback.items():
                        setattr(fb, key, value)
                    await db_session.commit()
                return outfit.id

            await chosen(today)
            newest = await chosen(today)
            coming = await chosen(today + timedelta(days=3))
            answered = await chosen(today + timedelta(days=1), actually_worn=False)
            past = await chosen(today - timedelta(days=1))
            await db_session.commit()
            from tests.migration_helpers import alembic

            alembic("upgrade", "head")
            rows = (
                await db_session.execute(
                    text("SELECT day, outfit_id FROM outfit_plans WHERE user_id = :u ORDER BY day"),
                    {"u": test_user.id},
                )
            ).all()
            assert rows == [(today, newest), (today + timedelta(days=3), coming)]
            assert answered not in [r[1] for r in rows] and past not in [r[1] for r in rows]
