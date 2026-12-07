"""Thumbs up and "Complimented" for the outfit of a day (Michael, 2026-12-07).

A planned or worn outfit already counts as liked. Thumbs up on its day makes that preference
stronger, and "Complimented" (someone complimented it) counts twice as much as a thumbs up.
The answer is kept per day (day_reactions), so the dashboard's day card and the calendar show
the same, and it stays when the day's plan becomes a worn record after midnight.

- Only a day that has come and holds an outfit (planned or worn) can be answered, from today
  back as far as a day can be filled in (WEAR_DAYS_BACK).
- The answer goes when the day is emptied or gets another outfit (plan_service calls
  clear_reaction); changing single pieces of a worn day keeps it.
- The learning reads each answered day as extra likes of that day's pieces (reaction_outfits).
- "Complimented" is counted per piece and per outfit (complimented_counts).
"""

from dataclasses import dataclass
from datetime import date, timedelta
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.outfit import OutfitStatus
from app.models.plan import DayReaction
from app.models.user import User
from app.utils.timezone import get_user_today

# How many extra likes each answer gives the day's pieces in the learning.
LIKE_WEIGHT = 1
COMPLIMENTED_WEIGHT = 2 * LIKE_WEIGHT


class DayNotAnswerableError(Exception):
    code = "DAY_NOT_RATEABLE"


class NothingOnDayError(Exception):
    code = "DAY_HAS_NO_OUTFIT"


@dataclass
class Reaction:
    liked: bool = False
    complimented: bool = False


def reaction_of(row: DayReaction | None) -> Reaction:
    return Reaction(liked=row.liked, complimented=row.complimented) if row else Reaction()


async def get_reaction(db: AsyncSession, user_id: UUID, day: date) -> DayReaction | None:
    return await db.scalar(
        select(DayReaction).where(DayReaction.user_id == user_id, DayReaction.day == day)
    )


async def clear_reaction(db: AsyncSession, user_id: UUID, day: date) -> None:
    await db.execute(
        delete(DayReaction).where(DayReaction.user_id == user_id, DayReaction.day == day)
    )


async def _day_outfit(db: AsyncSession, user_id: UUID, day: date):
    """The outfit a day holds: what was worn (newest first), else the plan's look."""
    from app.services.plan_service import PlanService

    plans = PlanService(db)
    worn = await plans.worn_on_day(user_id, day)
    if worn:
        return worn
    plan = await plans.plan_for_day(user_id, day)
    return [plan.outfit] if plan is not None else []


async def set_reaction(
    db: AsyncSession, user: User, day: date, *, liked: bool, complimented: bool
) -> Reaction:
    from app.services.plan_service import WEAR_DAYS_BACK

    today = get_user_today(user)
    if day > today or day < today - timedelta(days=WEAR_DAYS_BACK):
        raise DayNotAnswerableError("only a day that has come can be answered")
    if not await _day_outfit(db, user.id, day):
        raise NothingOnDayError("the day holds no outfit")
    row = await get_reaction(db, user.id, day)
    if not liked and not complimented:
        if row is not None:
            await db.delete(row)
        await db.flush()
        return Reaction()
    if row is None:
        row = DayReaction(user_id=user.id, day=day)
        db.add(row)
    row.liked = liked
    row.complimented = complimented
    await db.flush()
    return reaction_of(row)


def _pieces(outfits) -> set[UUID]:
    return {oi.item_id for outfit in outfits for oi in outfit.items}


async def _answered_days(db: AsyncSession, user_id: UUID) -> list[DayReaction]:
    rows = await db.execute(
        select(DayReaction).where(
            DayReaction.user_id == user_id,
            (DayReaction.liked.is_(True)) | (DayReaction.complimented.is_(True)),
        )
    )
    return list(rows.scalars().all())


_LIKE = SimpleNamespace(
    accepted=True,
    rating=None,
    comfort_rating=None,
    style_rating=None,
    worn_at=None,
    worn_with_modifications=False,
    actually_worn=None,
    wore_instead_items=None,
)


async def reaction_outfits(
    db: AsyncSession, user_id: UUID, item_ids: set[UUID] | None = None
) -> list[SimpleNamespace]:
    """Each answered day as extra liked outfits of its pieces, for the learning: one for a
    thumbs up, two for "Complimented". With item_ids, only days holding one of those pieces."""
    result: list[SimpleNamespace] = []
    for row in await _answered_days(db, user_id):
        outfits = await _day_outfit(db, user_id, row.day)
        if not outfits:
            continue
        pieces = [oi for outfit in outfits for oi in outfit.items]
        if item_ids is not None and not {oi.item_id for oi in pieces} & item_ids:
            continue
        like = SimpleNamespace(
            status=OutfitStatus.accepted,
            feedback=_LIKE,
            occasion=outfits[0].occasion,
            weather_data=outfits[0].weather_data,
            items=pieces,
        )
        weight = (LIKE_WEIGHT if row.liked else 0) + (
            COMPLIMENTED_WEIGHT if row.complimented else 0
        )
        result.extend([like] * weight)
    return result


async def complimented_counts(db: AsyncSession, user_id: UUID) -> tuple[dict, dict]:
    """How often each piece, and each set of pieces (an outfit), was complimented: the number of
    complimented days whose outfit held it. Returns (by item id, by frozenset of item ids)."""
    by_item: dict[UUID, int] = {}
    by_pieces: dict[frozenset, int] = {}
    for row in await _answered_days(db, user_id):
        if not row.complimented:
            continue
        pieces = _pieces(await _day_outfit(db, user_id, row.day))
        if not pieces:
            continue
        for item_id in pieces:
            by_item[item_id] = by_item.get(item_id, 0) + 1
        key = frozenset(pieces)
        by_pieces[key] = by_pieces.get(key, 0) + 1
    return by_item, by_pieces
