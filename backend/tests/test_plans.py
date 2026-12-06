"""Planned outfits: planning, one outfit per day, the wear check, and every view staying honest.

The rule under test everywhere: planned is not worn. Only a confirmed day adds wears.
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


async def _due(client: AsyncClient, headers) -> list[str]:
    response = await client.get(f"{API}/wear-check", headers=headers)
    assert response.status_code == 200, response.text
    return [p["day"] for p in response.json()["plans"]]


async def _answer(client, headers, plan_id, answer, items=None):
    return await client.post(
        f"{API}/plans/{plan_id}/answer",
        headers=headers,
        json={"answer": answer, "items": [str(i) for i in items or []]},
    )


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


class TestWearCheck:
    async def test_asks_about_plans_of_the_last_week_and_today_from_5pm(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, _ = await _look(db_session, test_user)
        for days_ago in (0, 1, 7, 8):
            db_session.add(
                OutfitPlan(
                    user_id=test_user.id, day=TODAY - timedelta(days=days_ago), outfit_id=look.id
                )
            )
        db_session.add(
            OutfitPlan(user_id=test_user.id, day=TODAY + timedelta(days=1), outfit_id=look.id)
        )
        await db_session.commit()

        clock(TODAY, 9)
        assert await _due(client, auth_headers) == ["2026-12-03", "2026-11-27"]
        clock(TODAY, 18)
        assert await _due(client, auth_headers) == ["2026-12-04", "2026-12-03", "2026-11-27"]

    async def test_wore_it_makes_a_wear_on_the_plan_day(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        ids = [i.id for i in items]
        yesterday = TODAY - timedelta(days=1)
        clock(yesterday)
        plan = (await _plan(client, auth_headers, look.id, yesterday)).json()
        assert await _wears(db_session, ids) == []

        clock(TODAY)
        r = await _answer(client, auth_headers, plan["id"], "wore")
        assert r.status_code == 200, r.text
        wear = r.json()["wear"]
        assert wear["scheduled_for"] == yesterday.isoformat()
        assert wear["feedback"]["worn_at"] == yesterday.isoformat()
        assert await _wears(db_session, ids) == sorted((i, yesterday) for i in ids)
        assert await _plans(client, auth_headers) == []
        assert await _due(client, auth_headers) == []
        again = await _answer(client, auth_headers, plan["id"], "wore")
        assert again.status_code == 404

    async def test_a_piece_counts_once_a_day(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        plan = (await _plan(client, auth_headers, look.id, TODAY)).json()
        # The jeans were already logged today.
        await client.post(
            f"{API}/wear-check/log",
            headers=auth_headers,
            json={"worn_on": TODAY.isoformat(), "items": [str(items[1].id)]},
        )
        # Logging settled today's plan, so there is nothing left to answer.
        assert (await _answer(client, auth_headers, plan["id"], "wore")).status_code == 404
        assert await _wear_count(db_session, items[1].id) == 1

    async def test_not_this_records_nothing(
        self, client, db_session, test_user, auth_headers, clock
    ):
        suggestion, items = await _suggestion(db_session, test_user, TODAY)
        plan = (await _plan(client, auth_headers, suggestion.id, TODAY)).json()
        r = await _answer(client, auth_headers, plan["id"], "not_this")
        assert r.status_code == 200
        assert r.json()["wear"] is None
        assert await _wears(db_session, [i.id for i in items]) == []
        db_session.expire_all()
        fb = (
            await db_session.execute(
                select(UserFeedback).where(UserFeedback.outfit_id == suggestion.id)
            )
        ).scalar_one()
        assert fb.actually_worn is False  # the suggestion of that day keeps the answer

    async def test_something_else_records_those_pieces(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        dress = await _item(db_session, test_user, "dress")
        await db_session.commit()
        dress_id = dress.id
        plan = (await _plan(client, auth_headers, look.id, TODAY)).json()
        missing = await _answer(client, auth_headers, plan["id"], "something_else")
        assert missing.status_code == 400
        assert missing.json()["error_code"] == "WEAR_CHECK_ITEMS_REQUIRED"
        r = await _answer(client, auth_headers, plan["id"], "something_else", [dress_id])
        assert r.status_code == 200, r.text
        assert await _wears(db_session, [i.id for i in items]) == []
        assert await _wears(db_session, [dress_id]) == [(dress_id, TODAY)]

    async def test_a_coming_day_cannot_be_answered(
        self, client, db_session, test_user, auth_headers, clock
    ):
        look, items = await _look(db_session, test_user)
        plan = (await _plan(client, auth_headers, look.id, TODAY + timedelta(days=1))).json()
        r = await _answer(client, auth_headers, plan["id"], "wore")
        assert r.status_code == 409
        assert r.json()["error_code"] == "PLAN_NOT_DUE"
        assert await _wears(db_session, [i.id for i in items]) == []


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
    async def test_a_day_beyond_the_forecast_is_refused(
        self, client, db_session, test_user, auth_headers, clock
    ):
        for day in (TODAY - timedelta(days=1), TODAY + timedelta(days=15)):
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

    async def test_planned_is_not_worn_until_confirmed(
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
            "card_tags": ["lookbook"],
            "card_wear_count": 0,
            "planned_days": [saturday.isoformat()],
        }

        # Saturday comes. Before 5 pm nothing is asked; in the evening it is.
        clock(saturday, 10)
        assert await _due(client, auth_headers) == []
        day = (await client.get(f"{API}/plans/day/{saturday}", headers=auth_headers)).json()
        assert day["plan"]["id"] == plan["id"] and day["worn"] == []
        clock(saturday, 19)
        assert await _due(client, auth_headers) == [saturday.isoformat()]

        r = await _answer(client, auth_headers, plan["id"], "wore")
        assert r.status_code == 200, r.text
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
        assert await _due(client, auth_headers) == []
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
    async def test_open_choices_of_the_last_week_became_plans(self, db_session, test_user):
        """Before plans, "Wear this" left an accepted, unanswered outfit; the wear check asked
        about those. The migration turns the recent ones into plans, newest per day."""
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

            await chosen(today - timedelta(days=1))
            newest = await chosen(today - timedelta(days=1))
            answered = await chosen(today - timedelta(days=2), actually_worn=False)
            too_old = await chosen(today - timedelta(days=9))
            await db_session.commit()
            from tests.migration_helpers import alembic

            alembic("upgrade", "head")
            rows = (
                await db_session.execute(
                    text("SELECT day, outfit_id FROM outfit_plans WHERE user_id = :u"),
                    {"u": test_user.id},
                )
            ).all()
            assert rows == [(today - timedelta(days=1), newest)]
            assert answered not in [r[1] for r in rows] and too_old not in [r[1] for r in rows]
