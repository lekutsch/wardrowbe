"""One outfit per set of items, with the tags of all its records (Outfits → All)."""

from datetime import date, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.family import Family
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.user import User
from app.services.studio_service import StudioService

URL = "/api/v1/outfits"


@pytest_asyncio.fixture
async def items(db_session: AsyncSession, test_user: User) -> list[ClothingItem]:
    result = []
    for item_type in ["t-shirt", "jeans", "sneakers", "jacket"]:
        item = ClothingItem(
            id=uuid4(),
            user_id=test_user.id,
            type=item_type,
            image_path=f"test/{item_type}.jpg",
            status=ItemStatus.ready,
            primary_color="blue",
            wear_count=0,
            wears_since_wash=0,
            needs_wash=False,
        )
        db_session.add(item)
        result.append(item)
    await db_session.commit()
    return result


async def _ai_suggestion(
    db: AsyncSession, user: User, item_ids, worn: bool = False, days_ago: int = 1
) -> Outfit:
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        scheduled_for=date.today() - timedelta(days=days_ago),
        status=OutfitStatus.accepted,
        source=OutfitSource.on_demand,
    )
    db.add(outfit)
    await db.flush()
    for pos, item_id in enumerate(item_ids):
        db.add(OutfitItem(outfit_id=outfit.id, item_id=item_id, position=pos))
    if worn:
        db.add(UserFeedback(outfit_id=outfit.id, accepted=True, worn_at=outfit.scheduled_for))
    await db.commit()
    return outfit


async def _michaels_case(db: AsyncSession, user: User, items) -> tuple[Outfit, Outfit, Outfit]:
    """AI suggestion → Save to Lookbook → Wear today: three records, one outfit."""
    ai = await _ai_suggestion(db, user, [i.id for i in items[:3]])
    studio = StudioService(db)
    template = await studio.clone_to_lookbook(user, ai.id, name="Blue weekend")
    await db.commit()
    wear = await studio.wear_today(user, template.id, scheduled_for=date.today())
    await db.commit()
    return ai, template, wear


async def _count(db: AsyncSession, user: User) -> int:
    return (
        await db.execute(select(func.count()).select_from(Outfit).where(Outfit.user_id == user.id))
    ).scalar_one()


@pytest.mark.asyncio
async def test_same_items_show_as_one_outfit_with_all_tags(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    ai, template, wear = await _michaels_case(db_session, test_user, items)

    response = await client.get(URL, params={"group": "outfit"}, headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    [card] = body["outfits"]
    assert card["id"] == str(template.id)  # the lookbook copy opens the card
    assert card["group"]["tags"] == ["lookbook", "worn", "ai"]
    assert {m["id"] for m in card["group"]["members"]} == {
        str(ai.id),
        str(template.id),
        str(wear.id),
    }
    assert card["group"]["wear_count"] == 1
    assert card["group"]["last_worn"] == date.today().isoformat()


@pytest.mark.asyncio
async def test_ungrouped_list_is_unchanged(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    await _michaels_case(db_session, test_user, items)

    response = await client.get(URL, headers=auth_headers)

    assert response.json()["total"] == 3
    assert all(o["group"] is None for o in response.json()["outfits"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("params", "matching_tag"),
    [
        ({"is_lookbook": True}, "lookbook"),
        ({"is_lookbook": False, "worn": True}, "worn"),
        ({"source": "scheduled,on_demand"}, "ai"),
    ],
)
async def test_tag_chips_find_the_outfit_and_mark_matching_records(
    client: AsyncClient, db_session, test_user, auth_headers, items, params, matching_tag
):
    await _michaels_case(db_session, test_user, items)

    response = await client.get(URL, params={**params, "group": "outfit"}, headers=auth_headers)

    body = response.json()
    assert body["total"] == 1
    members = body["outfits"][0]["group"]["members"]
    matching = [m for m in members if m["matches_filter"]]
    assert len(matching) == 1
    assert matching_tag in matching[0]["tags"]


@pytest.mark.asyncio
async def test_chip_without_matching_record_hides_the_outfit(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    await _michaels_case(db_session, test_user, items)

    response = await client.get(
        URL, params={"is_replacement": True, "group": "outfit"}, headers=auth_headers
    )

    assert response.json()["total"] == 0


@pytest.mark.asyncio
async def test_different_items_stay_separate_and_pages_count_outfits(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    await _michaels_case(db_session, test_user, items)
    await _ai_suggestion(db_session, test_user, [items[0].id, items[3].id], days_ago=3)

    first = await client.get(URL, params={"group": "outfit", "page_size": 1}, headers=auth_headers)
    second = await client.get(
        URL, params={"group": "outfit", "page_size": 1, "page": 2}, headers=auth_headers
    )

    assert first.json()["total"] == 2
    assert first.json()["has_more"] is True
    ids = {first.json()["outfits"][0]["id"], second.json()["outfits"][0]["id"]}
    assert len(ids) == 2


@pytest.mark.asyncio
async def test_removing_lookbook_keeps_the_outfit_and_its_wear_history(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    ai, template, wear = await _michaels_case(db_session, test_user, items)
    template_id, wear_id, ai_id = template.id, wear.id, ai.id

    response = await client.post(
        f"{URL}/{template_id}/tags/remove", json={"tag": "lookbook"}, headers=auth_headers
    )

    assert response.status_code == 200
    group = response.json()
    assert group["tags"] == ["worn", "ai"]
    assert {m["id"] for m in group["members"]} == {str(ai_id), str(wear_id)}
    db_session.expire_all()
    assert await db_session.get(Outfit, template_id) is None
    kept = await db_session.get(Outfit, wear_id)
    assert kept is not None
    feedback = (
        await db_session.execute(select(UserFeedback).where(UserFeedback.outfit_id == wear_id))
    ).scalar_one()
    assert feedback.worn_at == date.today()
    assert await db_session.get(Outfit, ai_id) is not None


@pytest.mark.asyncio
async def test_a_tag_on_a_worn_record_is_not_removed_alone(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    """An AI suggestion that was itself marked worn: removing AI must not erase the wear."""
    ai = await _ai_suggestion(db_session, test_user, [i.id for i in items[:3]], worn=True)
    template = await StudioService(db_session).clone_to_lookbook(test_user, ai.id, name="Look")
    await db_session.commit()
    before = await _count(db_session, test_user)

    response = await client.post(
        f"{URL}/{template.id}/tags/remove", json={"tag": "ai"}, headers=auth_headers
    )

    assert response.status_code == 409
    assert response.json()["error_code"] == "OUTFIT_TAG_SHARED"
    assert await _count(db_session, test_user) == before


@pytest.mark.asyncio
async def test_the_last_tag_is_not_removed(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    ai = await _ai_suggestion(db_session, test_user, [i.id for i in items[:2]])

    response = await client.post(
        f"{URL}/{ai.id}/tags/remove", json={"tag": "ai"}, headers=auth_headers
    )

    assert response.status_code == 409
    assert response.json()["error_code"] == "OUTFIT_LAST_TAG"
    assert await _count(db_session, test_user) == 1


@pytest.mark.asyncio
async def test_unknown_tag_and_foreign_outfit_are_refused(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    ai = await _ai_suggestion(db_session, test_user, [i.id for i in items[:2]])

    missing_tag = await client.post(
        f"{URL}/{ai.id}/tags/remove", json={"tag": "lookbook"}, headers=auth_headers
    )
    foreign = await client.post(
        f"{URL}/{uuid4()}/tags/remove", json={"tag": "ai"}, headers=auth_headers
    )

    assert missing_tag.status_code == 404
    assert missing_tag.json()["error_code"] == "OUTFIT_TAG_NOT_FOUND"
    assert foreign.status_code == 404
    assert await _count(db_session, test_user) == 1


@pytest.mark.asyncio
async def test_group_endpoint_lists_the_records_of_one_outfit(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    ai, template, wear = await _michaels_case(db_session, test_user, items)

    response = await client.get(f"{URL}/{wear.id}/group", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["representative_id"] == str(template.id)
    assert response.json()["tags"] == ["lookbook", "worn", "ai"]


async def _try_on(db: AsyncSession, user: User, outfit: Outfit):
    from app.models.tryon import TryOn, TryOnStatus

    tryon = TryOn(
        user_id=user.id,
        status=TryOnStatus.completed,
        category="upper_body",
        person_image_path=f"tryon/{user.id}/person.jpg",
        outfit_id=outfit.id,
    )
    db.add(tryon)
    await db.commit()
    return tryon


@pytest.mark.asyncio
async def test_outfit_page_finds_try_ons_of_every_record_of_the_outfit(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    # Tried on as an AI suggestion, then saved to the lookbook: the card opens the lookbook copy.
    ai, template, _wear = await _michaels_case(db_session, test_user, items)
    tryon = await _try_on(db_session, test_user, ai)

    grouped = await client.get(
        "/api/v1/try-on",
        params={"outfit_id": str(template.id), "same_items": True},
        headers=auth_headers,
    )
    single = await client.get(
        "/api/v1/try-on", params={"outfit_id": str(template.id)}, headers=auth_headers
    )

    assert [t["id"] for t in grouped.json()["items"]] == [str(tryon.id)]
    assert single.json()["items"] == []


@pytest.mark.asyncio
async def test_removing_a_tag_keeps_its_try_ons_with_the_outfit(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    from app.models.tryon import TryOn

    ai, template, _wear = await _michaels_case(db_session, test_user, items)
    tryon = await _try_on(db_session, test_user, ai)
    tryon_id, template_id = tryon.id, template.id

    response = await client.post(
        f"{URL}/{ai.id}/tags/remove", json={"tag": "ai"}, headers=auth_headers
    )

    assert response.status_code == 200
    db_session.expire_all()
    assert (await db_session.get(TryOn, tryon_id)).outfit_id == template_id


async def _wear_counts(db: AsyncSession, items, user: User) -> list[tuple[int, object, int]]:
    """(wear count, last worn day, wear log entries) of the first three pieces, as the next
    request sees them: every request brings the counts up to date from the days."""
    from sqlalchemy import inspect

    from app.models.item import ItemHistory
    from app.services.wear_days import refresh_wear_stats

    await refresh_wear_stats(db, user)
    await db.commit()

    # Identity keys: reading item.id on an expired object would reload it outside await.
    ids = [inspect(item).identity[0] for item in items[:3]]
    db.expire_all()
    result = []
    for item_id in ids:
        fresh = await db.get(ClothingItem, item_id)
        history = (
            await db.execute(
                select(func.count()).select_from(ItemHistory).where(ItemHistory.item_id == item_id)
            )
        ).scalar_one()
        result.append((fresh.wear_count, fresh.last_worn_at, history))
    return result


@pytest.mark.asyncio
async def test_removing_worn_takes_back_the_pieces_wears(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    _ai, _template, wear = await _michaels_case(db_session, test_user, items)
    wear_id = wear.id
    # Worn today: logged, but it counts once the day is over.
    assert await _wear_counts(db_session, items, test_user) == [(0, None, 1)] * 3

    response = await client.post(
        f"{URL}/{wear_id}/tags/remove", json={"tag": "worn"}, headers=auth_headers
    )

    assert response.status_code == 200
    assert await _wear_counts(db_session, items, test_user) == [(0, None, 0)] * 3


@pytest.mark.asyncio
async def test_deleting_a_worn_day_keeps_the_other_wears(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    _ai, template, wear = await _michaels_case(db_session, test_user, items)
    wear_id = wear.id
    earlier = date.today() - timedelta(days=3)
    await StudioService(db_session).wear_today(test_user, template.id, scheduled_for=earlier)
    await db_session.commit()
    # The earlier day is over and counts; today counts from tomorrow on.
    assert await _wear_counts(db_session, items, test_user) == [(1, earlier, 2)] * 3

    response = await client.delete(f"{URL}/{wear_id}", headers=auth_headers)

    assert response.status_code == 204
    assert await _wear_counts(db_session, items, test_user) == [(1, earlier, 1)] * 3


@pytest.mark.asyncio
async def test_bulk_delete_takes_back_the_pieces_wears(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    _ai, _template, wear = await _michaels_case(db_session, test_user, items)

    response = await client.post(
        f"{URL}/bulk/delete", json={"outfit_ids": [str(wear.id)]}, headers=auth_headers
    )

    assert response.json()["deleted"] == 1
    assert await _wear_counts(db_session, items, test_user) == [(0, None, 0)] * 3


# --- Calendars, history and the family feed group by day -------------------------------


def _month(day: date) -> dict:
    return {"date_from": day.replace(day=1).isoformat(), "date_to": day.isoformat()}


@pytest.mark.asyncio
async def test_calendar_shows_the_suggestion_and_its_wear_on_the_same_day_once(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    """Michael's report: AI suggestion for today + Wear today were two calendar cards."""
    ai = await _ai_suggestion(db_session, test_user, [i.id for i in items[:3]], days_ago=0)
    studio = StudioService(db_session)
    template = await studio.clone_to_lookbook(test_user, ai.id, name="Blue weekend")
    await db_session.commit()
    wear = await studio.wear_today(test_user, template.id, scheduled_for=date.today())
    await db_session.commit()

    response = await client.get(
        URL, params={**_month(date.today()), "group": "day"}, headers=auth_headers
    )

    body = response.json()
    assert body["total"] == 1
    [card] = body["outfits"]
    assert card["id"] == str(wear.id)  # the day's card opens the wear
    assert card["group"]["tags"] == ["worn", "ai"]
    assert {m["id"] for m in card["group"]["members"]} == {str(ai.id), str(wear.id)}
    assert {m["source"] for m in card["group"]["members"]} == {"on_demand", "manual"}


@pytest.mark.asyncio
async def test_calendar_keeps_wears_on_different_days_apart(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    ai, template, _ = await _michaels_case(db_session, test_user, items)
    await StudioService(db_session).wear_today(
        test_user, template.id, scheduled_for=date.today() - timedelta(days=2)
    )
    await db_session.commit()

    response = await client.get(
        URL,
        params={
            "date_from": (date.today() - timedelta(days=10)).isoformat(),
            "date_to": date.today().isoformat(),
            "group": "day",
        },
        headers=auth_headers,
    )

    days = sorted(o["scheduled_for"] for o in response.json()["outfits"])
    # the AI suggestion (yesterday), and one wear each two days ago and today
    assert days == sorted(
        {
            ai.scheduled_for.isoformat(),
            (date.today() - timedelta(days=2)).isoformat(),
            date.today().isoformat(),
        }
    )
    assert all(len(o["group"]["members"]) == 1 for o in response.json()["outfits"])


@pytest.mark.asyncio
async def test_history_status_filter_still_finds_the_day(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    ai = await _ai_suggestion(db_session, test_user, [i.id for i in items[:3]], days_ago=0)
    template = await StudioService(db_session).clone_to_lookbook(test_user, ai.id, name="L")
    await db_session.commit()
    await StudioService(db_session).wear_today(test_user, template.id, date.today())
    await db_session.commit()

    response = await client.get(
        URL,
        params={**_month(date.today()), "status": "accepted", "group": "day"},
        headers=auth_headers,
    )

    [card] = response.json()["outfits"]
    matching = [m for m in card["group"]["members"] if m["matches_filter"]]
    assert [m["id"] for m in matching] == [str(ai.id)]


@pytest.mark.asyncio
async def test_family_feed_groups_by_day_and_never_shows_the_lookbook(
    client: AsyncClient, db_session, test_user, auth_headers
):
    family = Family(name="Fam", invite_code=f"GRP{uuid4().hex[:6]}", created_by=test_user.id)
    db_session.add(family)
    await db_session.flush()
    test_user.family_id = family.id
    member = User(
        id=uuid4(),
        external_id=f"member-{uuid4()}",
        email=f"member-{uuid4()}@example.com",
        display_name="Sister",
        timezone="UTC",
        is_active=True,
        family_id=family.id,
    )
    db_session.add(member)
    await db_session.flush()
    clothes = []
    for item_type in ["t-shirt", "jeans"]:
        clothes.append(
            ClothingItem(
                id=uuid4(),
                user_id=member.id,
                type=item_type,
                image_path=f"test/{item_type}.jpg",
                status=ItemStatus.ready,
                wear_count=0,
                wears_since_wash=0,
                needs_wash=False,
            )
        )
    db_session.add_all(clothes)
    await db_session.commit()
    ai = await _ai_suggestion(db_session, member, [c.id for c in clothes], days_ago=0)
    template = await StudioService(db_session).clone_to_lookbook(member, ai.id, name="Hers")
    await db_session.commit()
    await StudioService(db_session).wear_today(member, template.id, date.today())
    await db_session.commit()

    # Even when asked for the outfit scope, a family member's feed is grouped by day.
    response = await client.get(
        URL, params={"family_member_id": str(member.id), "group": "outfit"}, headers=auth_headers
    )

    body = response.json()
    assert body["total"] == 1
    member_ids = {m["id"] for m in body["outfits"][0]["group"]["members"]}
    assert str(template.id) not in member_ids
    assert body["outfits"][0]["group"]["tags"] == ["worn", "ai"]


# --- The original flow, end to end over the API -----------------------------------------


@pytest.mark.asyncio
async def test_suggest_save_wear_untag_delete_flow(
    client: AsyncClient, db_session, test_user, auth_headers, items
):
    """Suggestion → Save to Lookbook → Wear today → remove Lookbook → delete the outfit."""
    item_ids = [i.id for i in items[:3]]
    ai = await _ai_suggestion(db_session, test_user, item_ids, days_ago=0)

    saved = await client.post(
        f"{URL}/{ai.id}/clone-to-lookbook", json={"name": "Blue weekend"}, headers=auth_headers
    )
    assert saved.status_code == 200
    template_id = saved.json()["id"]
    worn = await client.post(
        f"{URL}/{template_id}/wear-today",
        json={"scheduled_for": date.today().isoformat()},
        headers=auth_headers,
    )
    assert worn.status_code == 200
    wear_id = worn.json()["id"]

    # The lookbook page still lists the wear of the template, record by record.
    wears = await client.get(
        URL, params={"cloned_from_outfit_id": template_id}, headers=auth_headers
    )
    assert [o["id"] for o in wears.json()["outfits"]] == [wear_id]

    # List: one card, three tags. Calendar: one card for today, two tags.
    listed = (await client.get(URL, params={"group": "outfit"}, headers=auth_headers)).json()
    assert listed["total"] == 1 and listed["outfits"][0]["group"]["tags"] == [
        "lookbook",
        "worn",
        "ai",
    ]
    day = (
        await client.get(URL, params={**_month(date.today()), "group": "day"}, headers=auth_headers)
    ).json()
    assert day["total"] == 1 and day["outfits"][0]["group"]["tags"] == ["worn", "ai"]

    # Worn today: the pieces' wear counts go up once the day is over, not before.
    db_session.expire_all()
    for item_id in item_ids:
        assert (await db_session.get(ClothingItem, item_id)).wear_count == 0

    # Remove Lookbook: the template goes, the wear and the suggestion stay.
    removed = await client.post(
        f"{URL}/{template_id}/tags/remove", json={"tag": "lookbook"}, headers=auth_headers
    )
    assert removed.status_code == 200
    assert removed.json()["tags"] == ["worn", "ai"]
    assert removed.json()["representative_id"] in {str(ai.id), wear_id}

    # Delete the whole outfit, the way the outfit page does it.
    members = [m["id"] for m in removed.json()["members"]]
    deleted = await client.post(
        f"{URL}/bulk/delete", json={"outfit_ids": members}, headers=auth_headers
    )
    assert deleted.json()["deleted"] == 2
    assert await _count(db_session, test_user) == 0
    # The clothes themselves are never touched.
    for item_id in item_ids:
        assert await db_session.get(ClothingItem, item_id) is not None


@pytest.mark.asyncio
async def test_unknown_group_scope_is_rejected(client: AsyncClient, auth_headers):
    response = await client.get(URL, params={"group": "week"}, headers=auth_headers)

    assert response.status_code == 422
