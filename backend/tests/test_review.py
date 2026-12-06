"""Wardrobe review: queue order, keep / not sure / let go, undo, and what archiving hides."""

from datetime import date, timedelta

from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem, ItemStatus
from app.models.review import ItemReview
from app.models.user import User
from tests.test_tryon import _other_user
from tests.wear_days_helpers import add_worn_days


async def _item(db: AsyncSession, user: User, name: str, **extra) -> ClothingItem:
    """A piece; wear_count and last_worn_at become that many worn days ending on that day,
    as wear counts are read from the days (app/services/wear_days.py)."""
    wears = extra.pop("wear_count", 0)
    last = extra.pop("last_worn_at", None) or date.today() - timedelta(days=1)
    item = ClothingItem(
        user_id=user.id,
        type=extra.pop("type", "shirt"),
        name=name,
        image_path=f"{user.id}/{name}.jpg",
        status=extra.pop("status", ItemStatus.ready),
        **extra,
    )
    db.add(item)
    await db.flush()
    await add_worn_days(db, user, item, wears, last)
    await db.commit()
    await db.refresh(item)
    return item


async def _queue(client: AsyncClient, headers) -> tuple[list[str], int]:
    response = await client.get("/api/v1/review", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    return [i["name"] for i in body["items"]], body["remaining"]


class TestQueue:
    async def test_least_worn_first_then_longest_unworn(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        today = date.today()
        yesterday = today - timedelta(days=1)
        await _item(db_session, test_user, "worn-often", wear_count=9, last_worn_at=yesterday)
        await _item(db_session, test_user, "worn-once-recent", wear_count=1, last_worn_at=yesterday)
        await _item(
            db_session,
            test_user,
            "worn-once-long-ago",
            wear_count=1,
            last_worn_at=today - timedelta(days=200),
        )
        await _item(db_session, test_user, "never-worn", wear_count=0)

        names, remaining = await _queue(client, auth_headers)
        assert names == ["never-worn", "worn-once-long-ago", "worn-once-recent", "worn-often"]
        assert remaining == 4

    async def test_skips_pieces_not_ready_and_archived_and_others(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        await _item(db_session, test_user, "ready")
        await _item(db_session, test_user, "tagging", status=ItemStatus.processing)
        await _item(db_session, test_user, "failed", status=ItemStatus.error)
        await _item(db_session, test_user, "archived", is_archived=True, status=ItemStatus.archived)
        other, _ = await _other_user(db_session)
        await _item(db_session, other, "someone-elses")

        names, remaining = await _queue(client, auth_headers)
        assert names == ["ready"]
        assert remaining == 1

    async def test_requires_sign_in(self, client: AsyncClient):
        response = await client.get("/api/v1/review")
        assert response.status_code == 401


class TestDecisions:
    async def test_keep_never_comes_back(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        item = await _item(db_session, test_user, "coat")
        response = await client.post(
            f"/api/v1/review/{item.id}", headers=auth_headers, json={"decision": "keep"}
        )
        assert response.status_code == 200
        assert response.json()["review_after"] is None
        assert await _queue(client, auth_headers) == ([], 0)

    async def test_not_sure_returns_after_90_days(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        item = await _item(db_session, test_user, "scarf")
        response = await client.post(
            f"/api/v1/review/{item.id}", headers=auth_headers, json={"decision": "unsure"}
        )
        assert response.status_code == 200
        due = date.fromisoformat(response.json()["review_after"])
        assert 89 <= (due - date.today()).days <= 91
        assert await _queue(client, auth_headers) == ([], 0)

        await db_session.execute(
            update(ItemReview)
            .where(ItemReview.item_id == item.id)
            .values(review_after=date.today() - timedelta(days=1))
        )
        await db_session.commit()
        assert await _queue(client, auth_headers) == (["scarf"], 1)

        # Answering again replaces the old decision.
        response = await client.post(
            f"/api/v1/review/{item.id}", headers=auth_headers, json={"decision": "keep"}
        )
        assert response.status_code == 200
        item_id = item.id
        db_session.expire_all()
        rows = (
            (await db_session.execute(select(ItemReview).where(ItemReview.item_id == item_id)))
            .scalars()
            .all()
        )
        assert [r.decision for r in rows] == ["keep"]

    async def test_let_go_archives_with_reason_and_hides_the_piece(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        item = await _item(db_session, test_user, "jeans", wear_count=3)
        response = await client.post(
            f"/api/v1/review/{item.id}",
            headers=auth_headers,
            json={"decision": "let_go", "reason": "donated"},
        )
        assert response.status_code == 200

        item_id = item.id
        db_session.expire_all()
        stored = await db_session.get(ClothingItem, item_id)
        assert stored.is_archived is True
        assert stored.archive_reason == "donated"
        assert stored.wear_count == 3  # wear history stays

        assert await _queue(client, auth_headers) == ([], 0)
        listed = await client.get("/api/v1/items", headers=auth_headers)
        assert listed.json()["items"] == []
        archived = await client.get("/api/v1/items?is_archived=true", headers=auth_headers)
        assert [i["id"] for i in archived.json()["items"]] == [str(item_id)]
        assert archived.json()["items"][0]["archive_reason"] == "donated"

        analytics = await client.get("/api/v1/analytics", headers=auth_headers)
        assert analytics.json()["wardrobe"]["total_items"] == 0

    async def test_let_go_without_reason(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        item = await _item(db_session, test_user, "belt")
        response = await client.post(
            f"/api/v1/review/{item.id}", headers=auth_headers, json={"decision": "let_go"}
        )
        assert response.status_code == 200
        item_id = item.id
        db_session.expire_all()
        assert (await db_session.get(ClothingItem, item_id)).is_archived is True

    async def test_rejects_unknown_reason_and_decision(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        item = await _item(db_session, test_user, "hat")
        for body in ({"decision": "let_go", "reason": "burned"}, {"decision": "maybe"}):
            response = await client.post(
                f"/api/v1/review/{item.id}", headers=auth_headers, json=body
            )
            assert response.status_code == 422

    async def test_archived_piece_cannot_be_reviewed(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        item = await _item(
            db_session, test_user, "old", is_archived=True, status=ItemStatus.archived
        )
        response = await client.post(
            f"/api/v1/review/{item.id}", headers=auth_headers, json={"decision": "keep"}
        )
        assert response.status_code == 409
        assert response.json()["error_code"] == "ITEM_ARCHIVED"

    async def test_cannot_review_someone_elses_piece(
        self, client: AsyncClient, db_session: AsyncSession, auth_headers
    ):
        other, _ = await _other_user(db_session)
        item = await _item(db_session, other, "theirs")
        for method, kwargs in (("post", {"json": {"decision": "let_go"}}), ("delete", {})):
            response = await getattr(client, method)(
                f"/api/v1/review/{item.id}", headers=auth_headers, **kwargs
            )
            assert response.status_code == 404
        item_id = item.id
        db_session.expire_all()
        assert (await db_session.get(ClothingItem, item_id)).is_archived is False


class TestUndo:
    async def test_undo_keep_puts_it_back_in_the_queue(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        item = await _item(db_session, test_user, "dress")
        await client.post(
            f"/api/v1/review/{item.id}", headers=auth_headers, json={"decision": "keep"}
        )
        response = await client.delete(f"/api/v1/review/{item.id}", headers=auth_headers)
        assert response.status_code == 204
        assert await _queue(client, auth_headers) == (["dress"], 1)

    async def test_undo_let_go_restores_the_piece(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        item = await _item(db_session, test_user, "boots", type="boots")
        await client.post(
            f"/api/v1/review/{item.id}",
            headers=auth_headers,
            json={"decision": "let_go", "reason": "worn_out"},
        )
        response = await client.delete(f"/api/v1/review/{item.id}", headers=auth_headers)
        assert response.status_code == 204

        item_id = item.id
        db_session.expire_all()
        stored = await db_session.get(ClothingItem, item_id)
        assert stored.is_archived is False
        assert stored.archive_reason is None
        assert stored.status == ItemStatus.ready
        assert await _queue(client, auth_headers) == (["boots"], 1)
