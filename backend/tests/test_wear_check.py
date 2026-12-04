"""Wear check: which chosen outfits are asked about, the three answers, and Log What I Wore."""

from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import wear_check
from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.user import User
from tests.test_tryon import _other_user

TODAY = date(2026, 12, 4)


def _at(hour: int):
    return lambda _user: datetime(TODAY.year, TODAY.month, TODAY.day, hour, 0, tzinfo=UTC)


@pytest.fixture
def evening(monkeypatch):
    monkeypatch.setattr(wear_check, "get_user_now", _at(18))


@pytest.fixture
def morning(monkeypatch):
    monkeypatch.setattr(wear_check, "get_user_now", _at(9))


async def _item(db: AsyncSession, user: User, type_: str) -> ClothingItem:
    item = ClothingItem(
        user_id=user.id, type=type_, image_path=f"{user.id}/{type_}.jpg", status=ItemStatus.ready
    )
    db.add(item)
    await db.flush()
    return item


async def _outfit(
    db: AsyncSession,
    user: User,
    day: date,
    status=OutfitStatus.accepted,
    items: list[ClothingItem] | None = None,
) -> tuple[Outfit, list[ClothingItem]]:
    items = items or [await _item(db, user, "t-shirt"), await _item(db, user, "jeans")]
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        status=status,
        source=OutfitSource.on_demand,
        scheduled_for=day,
    )
    db.add(outfit)
    await db.flush()
    for pos, item in enumerate(items):
        db.add(OutfitItem(outfit_id=outfit.id, item_id=item.id, position=pos))
    await db.commit()
    return outfit, items


async def _due(client: AsyncClient, headers) -> list[str]:
    response = await client.get("/api/v1/wear-check", headers=headers)
    assert response.status_code == 200, response.text
    return [o["scheduled_for"] for o in response.json()["outfits"]]


class TestWhichOutfits:
    async def test_asks_about_chosen_outfits_of_the_last_days(
        self, client, db_session, test_user, auth_headers, evening
    ):
        for days_ago in range(4):
            await _outfit(db_session, test_user, TODAY - timedelta(days=days_ago))
        await _outfit(db_session, test_user, TODAY - timedelta(days=1), status=OutfitStatus.pending)
        await _outfit(
            db_session, test_user, TODAY - timedelta(days=1), status=OutfitStatus.rejected
        )
        other, _ = await _other_user(db_session)
        await _outfit(db_session, other, TODAY)

        assert await _due(client, auth_headers) == ["2026-12-04", "2026-12-03", "2026-12-02"]

    async def test_today_only_from_5pm(self, client, db_session, test_user, auth_headers, morning):
        await _outfit(db_session, test_user, TODAY)
        await _outfit(db_session, test_user, TODAY - timedelta(days=1))
        assert await _due(client, auth_headers) == ["2026-12-03"]

    async def test_answered_outfits_are_not_asked_again(
        self, client, db_session, test_user, auth_headers, evening
    ):
        outfit, _ = await _outfit(db_session, test_user, TODAY)
        db_session.add(UserFeedback(outfit_id=outfit.id, accepted=True, actually_worn=False))
        await db_session.commit()
        assert await _due(client, auth_headers) == []

    async def test_a_rating_alone_still_asks(
        self, client, db_session, test_user, auth_headers, evening
    ):
        outfit, _ = await _outfit(db_session, test_user, TODAY)
        db_session.add(UserFeedback(outfit_id=outfit.id, accepted=True, rating=4))
        await db_session.commit()
        assert await _due(client, auth_headers) == ["2026-12-04"]


async def _wears(db: AsyncSession, item_ids) -> list[tuple]:
    rows = await db.execute(
        select(ItemHistory.item_id, ItemHistory.worn_at).where(ItemHistory.item_id.in_(item_ids))
    )
    return sorted(rows.all())


class TestAnswers:
    async def test_wore_it_adds_one_wear_per_piece_on_that_day(
        self, client, db_session, test_user, auth_headers, evening
    ):
        yesterday = TODAY - timedelta(days=1)
        outfit, items = await _outfit(db_session, test_user, yesterday)
        ids = [i.id for i in items]
        # Same jeans in a second chosen outfit that day.
        second, _ = await _outfit(
            db_session,
            test_user,
            yesterday,
            items=[items[1], await _item(db_session, test_user, "sneakers")],
        )
        outfit_id, second_id = outfit.id, second.id

        response = await client.post(
            f"/api/v1/wear-check/{outfit_id}", headers=auth_headers, json={"answer": "wore"}
        )
        assert response.status_code == 200, response.text
        assert response.json()["feedback"]["actually_worn"] is True
        response = await client.post(
            f"/api/v1/wear-check/{second_id}", headers=auth_headers, json={"answer": "wore"}
        )
        assert response.status_code == 200

        db_session.expire_all()
        history = await _wears(db_session, ids)
        assert [w for _, w in history] == [yesterday, yesterday]  # jeans counted once
        jeans = await db_session.get(ClothingItem, ids[1])
        assert jeans.wear_count == 1
        assert jeans.last_worn_at == yesterday

    async def test_first_answer_stands(self, client, db_session, test_user, auth_headers, evening):
        outfit, items = await _outfit(db_session, test_user, TODAY)
        outfit_id, ids = outfit.id, [i.id for i in items]
        first = await client.post(
            f"/api/v1/wear-check/{outfit_id}", headers=auth_headers, json={"answer": "not_this"}
        )
        assert first.status_code == 200
        second = await client.post(
            f"/api/v1/wear-check/{outfit_id}", headers=auth_headers, json={"answer": "wore"}
        )
        assert second.status_code == 409
        assert second.json()["error_code"] == "WEAR_CHECK_ANSWERED"
        assert await _wears(db_session, ids) == []
        assert await _due(client, auth_headers) == []

    async def test_something_else_records_what_was_worn(
        self, client, db_session, test_user, auth_headers, evening
    ):
        yesterday = TODAY - timedelta(days=1)
        outfit, items = await _outfit(db_session, test_user, yesterday)
        dress = await _item(db_session, test_user, "dress")
        await db_session.commit()
        outfit_id, ids, dress_id = outfit.id, [i.id for i in items], dress.id

        missing = await client.post(
            f"/api/v1/wear-check/{outfit_id}",
            headers=auth_headers,
            json={"answer": "something_else"},
        )
        assert missing.status_code == 400
        assert missing.json()["error_code"] == "WEAR_CHECK_ITEMS_REQUIRED"

        response = await client.post(
            f"/api/v1/wear-check/{outfit_id}",
            headers=auth_headers,
            json={"answer": "something_else", "items": [str(dress_id)]},
        )
        assert response.status_code == 200, response.text
        db_session.expire_all()
        assert await _wears(db_session, ids) == []
        assert await _wears(db_session, [dress_id]) == [(dress_id, yesterday)]
        assert await _due(client, auth_headers) == []

    async def test_cannot_answer_someone_elses_or_unchosen_outfit(
        self, client, db_session, test_user, auth_headers, evening
    ):
        other, _ = await _other_user(db_session)
        theirs, _ = await _outfit(db_session, other, TODAY)
        pending, _ = await _outfit(db_session, test_user, TODAY, status=OutfitStatus.pending)
        theirs_id, pending_id = theirs.id, pending.id
        r = await client.post(
            f"/api/v1/wear-check/{theirs_id}", headers=auth_headers, json={"answer": "wore"}
        )
        assert r.status_code == 404
        r = await client.post(
            f"/api/v1/wear-check/{pending_id}", headers=auth_headers, json={"answer": "wore"}
        )
        assert r.status_code == 409


class TestLogWhatIWore:
    async def test_logs_an_unplanned_outfit(
        self, client, db_session, test_user, auth_headers, evening
    ):
        shirt = await _item(db_session, test_user, "shirt")
        skirt = await _item(db_session, test_user, "skirt")
        await db_session.commit()
        ids = [shirt.id, skirt.id]
        day = TODAY - timedelta(days=5)
        response = await client.post(
            "/api/v1/wear-check/log",
            headers=auth_headers,
            json={"worn_on": day.isoformat(), "items": [str(i) for i in ids]},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["status"] == "accepted"
        assert body["scheduled_for"] == day.isoformat()
        db_session.expire_all()
        assert sorted(w for _, w in await _wears(db_session, ids)) == [day, day]
        assert await _due(client, auth_headers) == []

    async def test_only_today_and_five_days_back(
        self, client, db_session, test_user, auth_headers, evening
    ):
        shirt = await _item(db_session, test_user, "shirt")
        await db_session.commit()
        for day in (TODAY - timedelta(days=6), TODAY + timedelta(days=1)):
            response = await client.post(
                "/api/v1/wear-check/log",
                headers=auth_headers,
                json={"worn_on": day.isoformat(), "items": [str(shirt.id)]},
            )
            assert response.status_code == 400
            assert response.json()["error_code"] == "WEAR_LOG_DATE_OUT_OF_RANGE"

    async def test_rejects_someone_elses_pieces(
        self, client, db_session, test_user, auth_headers, evening
    ):
        other, _ = await _other_user(db_session)
        theirs = await _item(db_session, other, "shirt")
        await db_session.commit()
        response = await client.post(
            "/api/v1/wear-check/log",
            headers=auth_headers,
            json={"worn_on": TODAY.isoformat(), "items": [str(theirs.id)]},
        )
        assert response.status_code == 403
