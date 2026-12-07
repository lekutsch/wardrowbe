"""The dashboard's week: the "This week" numbers and the Insights card (Michael, 2026-12-07).

"This week" is the user's calendar week, Monday to Sunday, in their time zone. Everything here
is counted from the data on each read, so every like, plan, compliment or new look shows at
once. Only the AI's daily text is stored (models/insight.py).

The six numbers:
- workdays_planned: Monday to Friday days that have a planned or a worn outfit, of 5.
- liked_percent: of the AI suggestions made this week, the share the user did not wave away
  (thumbs down or "Try another", outfit_service.disliked_clause).
- compliments: compliments received this week (one per tap, compliments.py).
- favorites: pieces marked as favourite this week.
- new_outfits: outfits whose set of pieces is new this week. A lookbook copy or a wear of a look
  that already existed is not new; disliked suggestions never count.
- lookbook_added: looks saved to the Lookbook this week (one per set of pieces).
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.insight import FavoriteMark
from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem, OutfitSource, UserFeedback
from app.models.plan import ItemCompliment, OutfitPlan
from app.models.user import User
from app.services.outfit_service import disliked_clause
from app.utils.garment_vocabulary import canonical_color, canonical_type
from app.utils.timezone import get_user_timezone, get_user_today

WORKDAYS = 5
TOP_TYPES = 6  # the donut shows this many types, the rest as "other"


@dataclass(frozen=True)
class Week:
    monday: date
    sunday: date
    today: date
    start_utc: datetime  # Monday 00:00 in the user's time zone

    @property
    def friday(self) -> date:
        return self.monday + timedelta(days=WORKDAYS - 1)


def current_week(user: User) -> Week:
    today = get_user_today(user)
    monday = today - timedelta(days=today.weekday())
    start = datetime.combine(monday, time.min, tzinfo=get_user_timezone(user)).astimezone(UTC)
    return Week(monday=monday, sunday=monday + timedelta(days=6), today=today, start_utc=start)


def _worn():
    return and_(UserFeedback.worn_at.is_not(None), UserFeedback.actually_worn.is_not(False))


async def _days_with_outfits(db: AsyncSession, user_id: UUID, first: date, last: date) -> set:
    planned = await db.scalars(
        select(OutfitPlan.day).where(
            OutfitPlan.user_id == user_id, OutfitPlan.day >= first, OutfitPlan.day <= last
        )
    )
    worn = await db.scalars(
        select(Outfit.scheduled_for)
        .join(UserFeedback, UserFeedback.outfit_id == Outfit.id)
        .where(
            Outfit.user_id == user_id,
            Outfit.scheduled_for >= first,
            Outfit.scheduled_for <= last,
            _worn(),
        )
    )
    return set(planned.all()) | set(worn.all())


async def _new_item_sets(db: AsyncSession, user_id: UUID, since: datetime) -> tuple[int, int]:
    """(new outfits, looks added to the Lookbook) since the given time; see module docstring."""
    rows = await db.execute(
        select(Outfit.id, Outfit.created_at, Outfit.scheduled_for, OutfitItem.item_id)
        .join(OutfitItem, OutfitItem.outfit_id == Outfit.id)
        .where(Outfit.user_id == user_id, ~disliked_clause())
    )
    items: dict[UUID, set[UUID]] = defaultdict(set)
    info: dict[UUID, tuple[datetime, date | None]] = {}
    for outfit_id, created_at, scheduled_for, item_id in rows.all():
        items[outfit_id].add(item_id)
        info[outfit_id] = (created_at, scheduled_for)
    first_seen: dict[frozenset, datetime] = {}
    lookbook_sets: set[frozenset] = set()
    for outfit_id, pieces in items.items():
        key = frozenset(pieces)
        created_at, scheduled_for = info[outfit_id]
        if key not in first_seen or created_at < first_seen[key]:
            first_seen[key] = created_at
        if scheduled_for is None and created_at >= since:
            lookbook_sets.add(key)
    new = sum(1 for seen in first_seen.values() if seen >= since)
    return new, len(lookbook_sets)


async def week_stats(db: AsyncSession, user: User) -> dict:
    week = current_week(user)
    workdays = await _days_with_outfits(db, user.id, week.monday, week.friday)

    suggestion = and_(
        Outfit.user_id == user.id,
        Outfit.source.in_([OutfitSource.scheduled, OutfitSource.on_demand]),
        Outfit.replaces_outfit_id.is_(None),
        Outfit.cloned_from_outfit_id.is_(None),
        Outfit.created_at >= week.start_utc,
    )
    suggested = await db.scalar(select(func.count(Outfit.id)).where(suggestion)) or 0
    disliked = (
        await db.scalar(select(func.count(Outfit.id)).where(suggestion, disliked_clause())) or 0
    )

    compliments = await db.scalar(
        select(func.count(func.distinct(ItemCompliment.batch_id))).where(
            ItemCompliment.user_id == user.id,
            ItemCompliment.day >= week.monday,
            ItemCompliment.day <= week.sunday,
        )
    )
    favorites = await db.scalar(
        select(func.count(FavoriteMark.item_id))
        .join(ClothingItem, ClothingItem.id == FavoriteMark.item_id)
        .where(
            FavoriteMark.user_id == user.id,
            FavoriteMark.marked_at >= week.start_utc,
            ClothingItem.favorite.is_(True),
            ClothingItem.is_archived.is_(False),
        )
    )
    new_outfits, lookbook_added = await _new_item_sets(db, user.id, week.start_utc)

    return {
        "week_start": week.monday,
        "week_end": week.sunday,
        "workdays_planned": len(workdays),
        "workdays_total": WORKDAYS,
        "suggestions": suggested,
        "liked_percent": round((suggested - disliked) / suggested * 100) if suggested else None,
        "compliments": compliments or 0,
        "favorites": favorites or 0,
        "new_outfits": new_outfits,
        "lookbook_added": lookbook_added,
    }


# --------------------------------------------------------------------------- the week's outfits


@dataclass
class WeekDay:
    day: date
    planned: bool  # True when the day only has a plan, nothing worn yet
    outfit: Outfit


async def week_days(db: AsyncSession, user: User, week: Week | None = None) -> list[WeekDay]:
    """The outfit of every day this week that has one: what was worn, else what is planned."""
    week = week or current_week(user)
    full = (selectinload(Outfit.items).selectinload(OutfitItem.item), selectinload(Outfit.feedback))
    worn_rows = await db.scalars(
        select(Outfit)
        .join(UserFeedback, UserFeedback.outfit_id == Outfit.id)
        .where(
            Outfit.user_id == user.id,
            Outfit.scheduled_for >= week.monday,
            Outfit.scheduled_for <= week.sunday,
            _worn(),
        )
        .options(*full)
        .order_by(Outfit.created_at.desc())
    )
    days: dict[date, WeekDay] = {}
    for outfit in worn_rows.unique().all():
        days.setdefault(outfit.scheduled_for, WeekDay(outfit.scheduled_for, False, outfit))
    plans = await db.scalars(
        select(OutfitPlan)
        .where(
            OutfitPlan.user_id == user.id,
            OutfitPlan.day >= week.monday,
            OutfitPlan.day <= week.sunday,
        )
        .options(selectinload(OutfitPlan.outfit).options(*full))
    )
    for plan in plans.all():
        days.setdefault(plan.day, WeekDay(plan.day, True, plan.outfit))
    return [days[d] for d in sorted(days)]


def _pieces(days: list[WeekDay]) -> list[ClothingItem]:
    """Each piece once per day it is in that day's outfit."""
    pieces: list[ClothingItem] = []
    for wd in days:
        seen: set[UUID] = set()
        for oi in wd.outfit.items:
            if oi.item is not None and oi.item_id not in seen:
                seen.add(oi.item_id)
                pieces.append(oi.item)
    return pieces


def _shares(counter: Counter, total: int) -> list[dict]:
    return [
        {"key": key, "count": count, "percent": round(count / total * 100, 1)}
        for key, count in counter.most_common()
    ]


def week_charts(days: list[WeekDay]) -> dict:
    """Types and colours of the pieces worn or planned this week, for the Insights card."""
    pieces = _pieces(days)
    total = len(pieces)
    types = Counter(canonical_type(p.type) for p in pieces if p.type)
    top = types.most_common(TOP_TYPES)
    other = total - sum(count for _, count in top)
    type_shares = _shares(Counter(dict(top)), total) if total else []
    if other > 0:
        type_shares.append(
            {"key": "other", "count": other, "percent": round(other / total * 100, 1)}
        )
    colors = Counter(canonical_color(p.primary_color) for p in pieces if p.primary_color)
    color_total = sum(colors.values())
    return {
        "days": len(days),
        "worn_days": sum(1 for d in days if not d.planned),
        "pieces": total,
        "types": type_shares,
        "colors": _shares(colors, color_total) if color_total else [],
    }
