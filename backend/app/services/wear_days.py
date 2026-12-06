"""How often and when a piece was worn, read from the days.

The rule (Michael, 2026-12-06): a piece's wear count is a lifetime counter of the days on which
it was part of that day's outfit, counted once the day is over. So:

- A plan never counts. Once its day is over it turns into a worn outfit for that day
  (plan_service.wear_past_plans) and counts from then on.
- Today's outfit counts from the user's next midnight on, also when it was logged as worn.
- A piece counts for a day only if it is still in that day's outfit: a swap, a removed "Worn"
  tag or a deleted outfit takes the day back with nothing to undo.
- One day counts once, whatever the number of records.

wear_count and last_worn_at on the item are a stored copy of this, so that lists can sort and
filter by them. refresh_wear_stats brings the copy up to date. It runs on every signed-in
request (after past plans are settled) and hourly in the worker, so a day that ends shows in
every view without anything being counted up or down by hand.
"""

from datetime import date
from uuid import UUID

from sqlalchemy import and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem, UserFeedback
from app.models.user import User
from app.utils.timezone import get_user_today


def settled_wear_days(user_id: UUID, today: date):
    """One row per (piece, day) the piece was worn on a day that is over.

    Columns: item_id, day, outfit_id, occasion. A day with more than one worn record (which
    claim_day_for_wear prevents, but older data may hold) gives one row per record; callers
    that count days count distinct days.
    """
    return (
        select(
            OutfitItem.item_id.label("item_id"),
            Outfit.scheduled_for.label("day"),
            Outfit.id.label("outfit_id"),
            Outfit.occasion.label("occasion"),
        )
        .join(Outfit, Outfit.id == OutfitItem.outfit_id)
        .join(UserFeedback, UserFeedback.outfit_id == Outfit.id)
        .where(
            Outfit.user_id == user_id,
            Outfit.scheduled_for.is_not(None),
            Outfit.scheduled_for < today,
            UserFeedback.worn_at.is_not(None),
            UserFeedback.actually_worn.is_not(False),
        )
    )


async def refresh_wear_stats(db: AsyncSession, user: User) -> int:
    """Set every piece's wear count and last worn day from the user's days. Returns how many
    pieces changed. Only pieces whose numbers differ are written."""
    today = get_user_today(user)
    days = settled_wear_days(user.id, today).subquery()
    # Its own name for the pieces, so the subquery is not tied to the row being updated.
    piece = aliased(ClothingItem)
    stats = (
        select(
            piece.id.label("id"),
            func.count(func.distinct(days.c.day)).label("wears"),
            func.max(days.c.day).label("last"),
        )
        .select_from(piece)
        .outerjoin(days, days.c.item_id == piece.id)
        .where(piece.user_id == user.id)
        .group_by(piece.id)
        .subquery()
    )
    result = await db.execute(
        update(ClothingItem)
        .where(
            and_(
                ClothingItem.id == stats.c.id,
                (ClothingItem.wear_count.is_distinct_from(stats.c.wears))
                | (ClothingItem.last_worn_at.is_distinct_from(stats.c.last)),
            )
        )
        .values(wear_count=stats.c.wears, last_worn_at=stats.c.last)
        .returning(ClothingItem.id)
        .execution_options(synchronize_session=False)
    )
    changed = result.scalars().all()
    # Pieces this session holds already show the new numbers on their next read.
    for item_id in changed:
        loaded = db.identity_map.get(db.sync_session.identity_key(ClothingItem, item_id))
        if loaded is not None:
            db.expire(loaded, ["wear_count", "last_worn_at"])
    return len(changed)


async def refresh_wear_stats_safely(db: AsyncSession, user: User) -> None:
    """refresh_wear_stats and commit; never fails the caller (logged, tried again next time)."""
    import logging

    try:
        if await refresh_wear_stats(db, user):
            await db.commit()
    except Exception:
        logging.getLogger(__name__).exception("Could not refresh wear counts of user %s", user.id)
        await db.rollback()
        await db.refresh(user)


async def item_wear_days(
    db: AsyncSession, user: User, item_id: UUID, limit: int | None = None
) -> list:
    """The days this piece was worn on, newest first: rows of (day, outfit_id, occasion)."""
    days = settled_wear_days(user.id, get_user_today(user)).where(OutfitItem.item_id == item_id)
    query = days.order_by(Outfit.scheduled_for.desc(), Outfit.created_at.desc())
    rows = (await db.execute(query)).all()
    seen: set[date] = set()
    out = []
    for row in rows:
        if row.day in seen:
            continue
        seen.add(row.day)
        out.append(row)
        if limit is not None and len(out) >= limit:
            break
    return out
