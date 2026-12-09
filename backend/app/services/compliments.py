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

A whole-outfit compliment also counts for the outfit itself (Michael, 2026-12-09): it lands on
the look's lookbook entry (outfit_compliments), so the Outfits card shows the counter and the
foil. A look not yet in the lookbook is put there, titled "Kompliment N" with the next free
number. Complimenting it again only raises its counter; an entry that is already in the lookbook
keeps its name. Undoing the tap that created the entry takes the entry out again.
"""

import re
from types import SimpleNamespace
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.outfit import Outfit, OutfitItem, OutfitStatus
from app.models.plan import ItemCompliment, OutfitCompliment, OutfitPlan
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
    if item_id is None:
        await _compliment_outfit(db, user, outfits[0], day, batch_id)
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
        await _undo_outfit_compliment(db, user.id, batch_id)
        await db.flush()
    return await compliments_on_day(db, user.id, day)


# The lookbook title of a complimented look, by the user's language; numbered from 1 up.
_TITLES = {"de": "Kompliment"}
_DEFAULT_TITLE = "Compliment"
_TITLE_NUMBER = re.compile(r"^\s*(?:Kompliment|Compliment)\s+(\d{1,6})\s*$", re.IGNORECASE)


async def _next_title(db: AsyncSession, user: User) -> str:
    """ "Kompliment N" with N one higher than any such title the user has (names they kept)."""
    names = await db.scalars(
        select(Outfit.name).where(Outfit.user_id == user.id, Outfit.name.is_not(None))
    )
    numbers = [int(m.group(1)) for name in names.all() if (m := _TITLE_NUMBER.match(name or ""))]
    word = _TITLES.get((user.locale or "").split("-")[0].lower(), _DEFAULT_TITLE)
    return f"{word} {max(numbers, default=0) + 1}"


async def _lookbook_entry(db: AsyncSession, user_id: UUID, pieces: set[UUID]) -> Outfit | None:
    """The user's lookbook entry with exactly these pieces (the newest), as the Outfits list
    groups them. Disliked entries are left out: the list hides them."""
    from app.services.outfit_service import disliked_clause

    rows = await db.execute(
        select(Outfit.id, Outfit.created_at, OutfitItem.item_id)
        .join(OutfitItem, OutfitItem.outfit_id == Outfit.id)
        .where(Outfit.user_id == user_id, Outfit.scheduled_for.is_(None), ~disliked_clause())
    )
    sets: dict[UUID, set[UUID]] = {}
    created: dict[UUID, object] = {}
    for outfit_id, created_at, piece in rows.all():
        sets.setdefault(outfit_id, set()).add(piece)
        created[outfit_id] = created_at
    matches = [oid for oid, items in sets.items() if items == pieces]
    if not matches:
        return None
    newest = max(matches, key=lambda oid: (created[oid], str(oid)))
    return await db.get(Outfit, newest)


async def _compliment_outfit(db: AsyncSession, user: User, outfit: Outfit, day, batch_id) -> None:
    """Count a whole-outfit compliment for the outfit: on its lookbook entry, which is made
    ("Kompliment N") when the look is not in the lookbook yet."""
    from app.services.studio_service import StudioService

    pieces = {oi.item_id for oi in outfit.items}
    if not pieces:
        return
    entry = await _lookbook_entry(db, user.id, pieces)
    created = False
    if entry is None:
        entry = await StudioService(db).clone_to_lookbook(
            user, outfit.id, await _next_title(db, user)
        )
        created = True
    elif not (entry.name or "").strip():
        entry.name = await _next_title(db, user)
    db.add(
        OutfitCompliment(
            user_id=user.id,
            outfit_id=entry.id,
            day=day,
            batch_id=batch_id,
            created_lookbook=created,
        )
    )


async def _undo_outfit_compliment(db: AsyncSession, user_id: UUID, batch_id: UUID) -> None:
    """Take an outfit's compliment back; an entry this compliment put into the lookbook goes
    again, unless it got planned or complimented again since."""
    rows = (
        await db.scalars(
            select(OutfitCompliment).where(
                OutfitCompliment.user_id == user_id, OutfitCompliment.batch_id == batch_id
            )
        )
    ).all()
    for row in rows:
        await db.delete(row)
    await db.flush()
    for row in rows:
        if not row.created_lookbook:
            continue
        still_used = await db.scalar(
            select(func.count())
            .select_from(OutfitCompliment)
            .where(OutfitCompliment.outfit_id == row.outfit_id)
        ) or await db.scalar(
            select(func.count())
            .select_from(OutfitPlan)
            .where(OutfitPlan.outfit_id == row.outfit_id)
        )
        if not still_used:
            await db.execute(
                delete(Outfit).where(Outfit.id == row.outfit_id, Outfit.user_id == user_id)
            )


async def outfit_compliment_counts(db: AsyncSession, outfit_ids: list[UUID]) -> dict[UUID, int]:
    """How often each outfit record was complimented as a whole, by outfit id."""
    if not outfit_ids:
        return {}
    rows = await db.execute(
        select(OutfitCompliment.outfit_id, func.count())
        .where(OutfitCompliment.outfit_id.in_(outfit_ids))
        .group_by(OutfitCompliment.outfit_id)
    )
    return {row[0]: row[1] for row in rows.all()}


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
