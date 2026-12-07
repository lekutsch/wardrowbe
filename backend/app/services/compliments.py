"""Compliments, counted per piece (Michael, 2026-12-07).

Only today's outfit can be complimented, and only from the dashboard. The person picks
"Entire outfit" (every piece gets +1) or "Individual piece" (only the chosen piece gets +1).
Every tap is a new compliment, so a piece's counter rises each time; the item page shows it as
"x times complimented". The last tap of today can be taken back (a mistap).

For the learning a compliment weighs twice a thumbs up (COMPLIMENT_WEIGHT): a whole-outfit
compliment is a strong like of its pieces and of how they go together (item pairs); a single
piece teaches only that piece's colour and style.

The counter can also be set by hand in the item's edit mode (set_compliment_count): raising it
adds single-piece compliments marked manual, lowering it takes compliments away (hand-set ones
first, then the newest). Hand-set ones count for the item, the Complimented filter, the gold
card and the learning like any other, but not for a day's dashboard counter or its undo.
"""

from types import SimpleNamespace
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.outfit import OutfitStatus
from app.models.plan import ItemCompliment
from app.models.user import User
from app.services.day_reactions import _LIKE, LIKE_WEIGHT, NothingOnDayError, _day_outfit
from app.utils.timezone import get_user_today

COMPLIMENT_WEIGHT = 2 * LIKE_WEIGHT


class NotTodayError(Exception):
    code = "COMPLIMENT_ONLY_TODAY"


class PieceNotInOutfitError(Exception):
    code = "COMPLIMENT_PIECE_NOT_IN_OUTFIT"


def _check_today(user: User, day) -> None:
    if day != get_user_today(user):
        raise NotTodayError("only today's outfit can be complimented")


async def compliments_on_day(db: AsyncSession, user_id: UUID, day) -> int:
    """How many compliments (taps) the day got."""
    count = await db.scalar(
        select(func.count(func.distinct(ItemCompliment.batch_id))).where(
            ItemCompliment.user_id == user_id,
            ItemCompliment.day == day,
            ItemCompliment.manual.is_(False),
        )
    )
    return count or 0


async def add_compliment(db: AsyncSession, user: User, day, item_id: UUID | None = None) -> int:
    """Count a compliment for today's outfit: every piece, or only item_id. Returns the day's
    number of compliments."""
    _check_today(user, day)
    outfits = await _day_outfit(db, user.id, day)
    pieces: list[UUID] = []
    for outfit in outfits:
        for oi in outfit.items:
            if oi.item_id not in pieces:
                pieces.append(oi.item_id)
    if not pieces:
        raise NothingOnDayError("the day holds no outfit")
    if item_id is not None and item_id not in pieces:
        raise PieceNotInOutfitError("that piece is not part of today's outfit")
    batch_id = uuid4()
    for piece in [item_id] if item_id is not None else pieces:
        db.add(
            ItemCompliment(
                user_id=user.id,
                item_id=piece,
                day=day,
                batch_id=batch_id,
                whole_outfit=item_id is None,
                occasion=outfits[0].occasion,
            )
        )
    await db.flush()
    return await compliments_on_day(db, user.id, day)


async def undo_last_compliment(db: AsyncSession, user: User, day) -> int:
    """Take back today's last compliment (a mistap). Returns the day's number of compliments."""
    _check_today(user, day)
    batch_id = await db.scalar(
        select(ItemCompliment.batch_id)
        .where(
            ItemCompliment.user_id == user.id,
            ItemCompliment.day == day,
            ItemCompliment.manual.is_(False),
        )
        .order_by(ItemCompliment.created_at.desc())
        .limit(1)
    )
    if batch_id is not None:
        await db.execute(
            delete(ItemCompliment).where(
                ItemCompliment.user_id == user.id, ItemCompliment.batch_id == batch_id
            )
        )
        await db.flush()
    return await compliments_on_day(db, user.id, day)


MAX_COMPLIMENTS = 9999


async def set_compliment_count(db: AsyncSession, user: User, item_id: UUID, count: int) -> None:
    """Set how often a piece was complimented, typed in the item's edit mode (Michael,
    2026-12-07). The caller has checked that the piece is the user's."""
    rows = (
        await db.execute(
            select(ItemCompliment.id, ItemCompliment.manual)
            .where(ItemCompliment.user_id == user.id, ItemCompliment.item_id == item_id)
            .order_by(ItemCompliment.created_at.desc(), ItemCompliment.id)
        )
    ).all()
    current = len(rows)
    if count > current:
        today = get_user_today(user)
        for _ in range(count - current):
            # Each its own batch: a separate single-piece compliment for the learning.
            db.add(
                ItemCompliment(
                    user_id=user.id,
                    item_id=item_id,
                    day=today,
                    batch_id=uuid4(),
                    whole_outfit=False,
                    manual=True,
                )
            )
    elif count < current:
        # Hand-set ones go first, then the newest from the dashboard. Taking one piece out of a
        # whole-outfit compliment leaves the other pieces' counts as they are.
        ordered = [r.id for r in rows if r.manual] + [r.id for r in rows if not r.manual]
        doomed = ordered[: current - count]
        await db.execute(delete(ItemCompliment).where(ItemCompliment.id.in_(doomed)))
    await db.flush()


async def complimented_counts(db: AsyncSession, user_id: UUID) -> dict[UUID, int]:
    """How often each piece was complimented, by item id."""
    rows = await db.execute(
        select(ItemCompliment.item_id, func.count())
        .where(ItemCompliment.user_id == user_id)
        .group_by(ItemCompliment.item_id)
    )
    return {row[0]: row[1] for row in rows.all()}


async def compliment_outfits(
    db: AsyncSession, user_id: UUID, item_ids: set[UUID] | None = None
) -> list[SimpleNamespace]:
    """Each compliment as COMPLIMENT_WEIGHT liked "outfits" of its pieces, for the learning.
    With item_ids, only compliments touching one of those pieces."""
    rows = await db.execute(
        select(ItemCompliment)
        .where(ItemCompliment.user_id == user_id)
        .options(selectinload(ItemCompliment.item))
        .order_by(ItemCompliment.created_at)
    )
    batches: dict[UUID, list[ItemCompliment]] = {}
    for row in rows.scalars().all():
        batches.setdefault(row.batch_id, []).append(row)
    result: list[SimpleNamespace] = []
    for batch in batches.values():
        if item_ids is not None and not {row.item_id for row in batch} & item_ids:
            continue
        like = SimpleNamespace(
            status=OutfitStatus.accepted,
            feedback=_LIKE,
            occasion=batch[0].occasion or "casual",
            weather_data=None,
            items=[SimpleNamespace(item_id=row.item_id, item=row.item) for row in batch],
        )
        result.extend([like] * COMPLIMENT_WEIGHT)
    return result
