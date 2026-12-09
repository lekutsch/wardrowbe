"""One outfit, many tags.

The app stores one row per use of a look: an AI suggestion, its lookbook copy and each
day it was worn are separate outfits with the same items. Every view that lists outfits
asks for them grouped, in one of two scopes:

- SCOPE_OUTFIT (Outfits list): all rows with the same set of items are one card.
- SCOPE_DAY (calendars, history, family feed): rows with the same items on the same day
  are one card, so an AI suggestion and the wear of it that day show once.

A group carries the tags of all its rows. Nothing is merged in the database, so wear
history keeps its dated rows; grouping happens only when a list is read.

Removing a tag deletes the rows that carry only that tag. A row that also carries another
tag (an AI suggestion that was itself marked worn, for example) is never deleted that way,
so removing a tag can never erase wear history it does not name.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.outfit import (
    FamilyOutfitRating,
    Outfit,
    OutfitItem,
    OutfitSource,
)
from app.models.plan import OutfitPlan
from app.models.tryon import TryOn
from app.services.compliments import outfit_compliment_counts
from app.services.item_service import ItemService
from app.services.outfit_service import OutfitListFilters, OutfitService, disliked_clause
from app.services.plan_service import PlanService
from app.utils.errors import Coded

TAG_AI = "ai"
TAG_LOOKBOOK = "lookbook"
TAG_WORN = "worn"
TAG_STUDIO = "studio"
TAG_PAIRING = "pairing"
TAG_EXTERNAL = "external"
TAG_REPLACEMENT = "replacement"
# Not a record's tag: the look is planned for today or a coming day (outfit_plans). Once the
# day is over the plan becomes a wear record and the card shows "worn" instead.
TAG_PLANNED = "planned"

SCOPE_OUTFIT = "outfit"
SCOPE_DAY = "day"
SCOPES = (SCOPE_OUTFIT, SCOPE_DAY)

# Display order of a group's tags.
TAG_ORDER = [
    TAG_LOOKBOOK,
    TAG_WORN,
    TAG_PLANNED,
    TAG_AI,
    TAG_STUDIO,
    TAG_PAIRING,
    TAG_EXTERNAL,
    TAG_REPLACEMENT,
]


class TagNotOnOutfitError(Coded, ValueError):
    code = "OUTFIT_TAG_NOT_FOUND"


class LastTagError(Coded, ValueError):
    code = "OUTFIT_LAST_TAG"


class TagSharedWithOtherTagError(Coded, ValueError):
    code = "OUTFIT_TAG_SHARED"


def is_worn(outfit: Outfit) -> bool:
    fb = outfit.feedback
    return fb is not None and fb.worn_at is not None and fb.actually_worn is not False


def outfit_tags(outfit: Outfit) -> list[str]:
    """The tags of one row. Needs outfit.feedback loaded."""
    tags: set[str] = set()
    if outfit.scheduled_for is None:
        tags.add(TAG_LOOKBOOK)
    if is_worn(outfit):
        tags.add(TAG_WORN)
    if outfit.replaces_outfit_id is not None:
        tags.add(TAG_REPLACEMENT)
    elif outfit.source in (OutfitSource.scheduled, OutfitSource.on_demand):
        tags.add(TAG_AI)
    elif outfit.source == OutfitSource.pairing:
        tags.add(TAG_PAIRING)
    elif outfit.source == OutfitSource.external:
        tags.add(TAG_EXTERNAL)
    elif (
        outfit.source == OutfitSource.manual
        and outfit.scheduled_for is not None
        and outfit.cloned_from_outfit_id is None
    ):
        # Made in the studio for a date. A dated copy of a lookbook look is just a wear.
        tags.add(TAG_STUDIO)
    if not tags:
        tags.add(TAG_STUDIO)
    return [t for t in TAG_ORDER if t in tags]


def _sorted_tags(tags: set[str]) -> list[str]:
    return [t for t in TAG_ORDER if t in tags]


@dataclass
class OutfitGroup:
    key: tuple
    member_ids: list[UUID]
    latest: datetime
    scope: str = SCOPE_OUTFIT
    members: list[Outfit] = field(default_factory=list)
    matched_ids: set[UUID] = field(default_factory=set)
    # Days this look is planned for (on any of its records), today and later.
    planned_days: list[date] = field(default_factory=list)
    # How often the look was complimented as a whole (outfit_compliments on its records).
    compliments: int = 0

    @property
    def tags(self) -> list[str]:
        tags: set[str] = set()
        for m in self.members:
            tags.update(outfit_tags(m))
        # The look as a whole is planned; a day card shows what happened on that day.
        if self.planned_days and self.scope == SCOPE_OUTFIT:
            tags.add(TAG_PLANNED)
        return _sorted_tags(tags)

    @property
    def representative(self) -> Outfit:
        """The row that opens the card.

        Outfit scope: the lookbook copy, which carries the name and the wear list.
        Day scope: the wear, because that is what happened on the day.
        """
        if self.scope == SCOPE_DAY:
            pool = [m for m in self.members if is_worn(m)]
        else:
            pool = [m for m in self.members if m.scheduled_for is None]
        return max(pool or self.members, key=lambda m: (m.created_at, str(m.id)))

    @property
    def wear_dates(self) -> list[date]:
        return sorted(
            {m.feedback.worn_at for m in self.members if is_worn(m)},  # type: ignore[union-attr]
            reverse=True,
        )


async def _item_sets(
    db: AsyncSession, user_id: UUID, scope: str, disliked: bool = False
) -> dict[UUID, tuple]:
    """Every outfit of the user with the key of its group and its creation time.

    Disliked outfits are a world of their own: they never join a group with outfits the user
    kept, and are only grouped when the "Disliked" chip asks for them.
    """
    if scope not in SCOPES:
        raise ValueError(f"unknown grouping scope {scope}")
    dislike = disliked_clause()
    rows = await db.execute(
        select(Outfit.id, Outfit.created_at, Outfit.scheduled_for, OutfitItem.item_id)
        .outerjoin(OutfitItem, OutfitItem.outfit_id == Outfit.id)
        .where(Outfit.user_id == user_id, dislike if disliked else ~dislike)
    )
    items: dict[UUID, set[UUID]] = defaultdict(set)
    info: dict[UUID, tuple[datetime, date | None]] = {}
    for outfit_id, created_at, scheduled_for, item_id in rows.all():
        info[outfit_id] = (created_at, scheduled_for)
        if item_id is not None:
            items[outfit_id].add(item_id)
    result: dict[UUID, tuple] = {}
    for outfit_id, (created_at, scheduled_for) in info.items():
        item_ids = items.get(outfit_id)
        # An outfit without items matches nothing else.
        key = tuple(sorted(str(i) for i in item_ids)) if item_ids else ("outfit", str(outfit_id))
        if scope == SCOPE_DAY:
            key = (str(scheduled_for), *key)
        result[outfit_id] = (key, created_at)
    return result


def _build_groups(item_sets: dict[UUID, tuple], scope: str) -> dict[tuple, OutfitGroup]:
    groups: dict[tuple, OutfitGroup] = {}
    for outfit_id, (key, created_at) in item_sets.items():
        group = groups.get(key)
        if group is None:
            groups[key] = OutfitGroup(
                key=key, member_ids=[outfit_id], latest=created_at, scope=scope
            )
        else:
            group.member_ids.append(outfit_id)
            if created_at > group.latest:
                group.latest = created_at
    return groups


async def _load_members(db: AsyncSession, groups: list[OutfitGroup]) -> None:
    ids = [i for g in groups for i in g.member_ids]
    if not ids:
        return
    result = await db.execute(
        select(Outfit)
        .where(Outfit.id.in_(ids))
        .options(
            selectinload(Outfit.items).selectinload(OutfitItem.item),
            selectinload(Outfit.feedback),
            selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
        )
    )
    by_id = {o.id: o for o in result.scalars().all()}
    for g in groups:
        g.members = sorted(
            (by_id[i] for i in g.member_ids if i in by_id),
            key=lambda m: (m.created_at, str(m.id)),
            reverse=True,
        )
    user_ids = {o.user_id for o in by_id.values()}
    planned: dict[UUID, list[date]] = {}
    for user_id in user_ids:
        planned.update(await PlanService(db).planned_days_by_outfit(user_id, list(by_id)))
    counts = await outfit_compliment_counts(db, list(by_id))
    for g in groups:
        g.planned_days = sorted({d for i in g.member_ids for d in planned.get(i, [])})
        g.compliments = sum(counts.get(i, 0) for i in g.member_ids)


async def list_groups(
    db: AsyncSession,
    filters: OutfitListFilters,
    page: int,
    page_size: int,
    scope: str = SCOPE_OUTFIT,
) -> tuple[list[OutfitGroup], int]:
    """Groups with at least one row matching the filters, newest activity first.

    A group keeps all its rows as members, also the ones the filters leave out, so the
    card shows every tag; matched_ids says which rows the filters picked.
    """
    matched = set(await OutfitService(db).get_ids_by_filter(filters))
    item_sets = await _item_sets(db, filters.user_id, scope, disliked=filters.disliked)
    groups = [
        g for g in _build_groups(item_sets, scope).values() if matched.intersection(g.member_ids)
    ]
    groups.sort(key=lambda g: (g.latest, g.key), reverse=True)
    total = len(groups)
    page_groups = groups[(page - 1) * page_size : page * page_size]
    for g in page_groups:
        g.matched_ids = matched.intersection(g.member_ids)
    await _load_members(db, page_groups)
    return page_groups, total


async def get_group(db: AsyncSession, user_id: UUID, outfit_id: UUID) -> OutfitGroup | None:
    """The outfit-scope group of one row: the outfit as the Outfits list shows it."""
    item_sets = await _item_sets(db, user_id, SCOPE_OUTFIT)
    entry = item_sets.get(outfit_id)
    if entry is None:
        # A disliked outfit opened from the "Disliked" chip.
        item_sets = await _item_sets(db, user_id, SCOPE_OUTFIT, disliked=True)
        entry = item_sets.get(outfit_id)
    if entry is None:
        return None
    group = _build_groups(item_sets, SCOPE_OUTFIT)[entry[0]]
    group.matched_ids = set(group.member_ids)
    await _load_members(db, [group])
    return group


async def remove_tag(db: AsyncSession, user_id: UUID, outfit_id: UUID, tag: str) -> OutfitGroup:
    """Delete the rows of the outfit's group that carry only this tag.

    Raises LookupError when the outfit is not the user's.
    """
    group = await get_group(db, user_id, outfit_id)
    if group is None:
        raise LookupError("outfit not found")

    if tag == TAG_PLANNED:
        # Taking "planned" off takes the look out of the calendar; no record goes.
        if not group.planned_days:
            raise TagNotOnOutfitError("outfit is not planned")
        await db.execute(
            delete(OutfitPlan).where(
                OutfitPlan.user_id == user_id, OutfitPlan.outfit_id.in_(group.member_ids)
            )
        )
        await db.flush()
        group.planned_days = []
        return group

    carriers = [m for m in group.members if tag in outfit_tags(m)]
    if not carriers:
        raise TagNotOnOutfitError(f"outfit has no tag {tag}")

    shared = sorted(
        {t for m in carriers for t in outfit_tags(m) if t != tag},
        key=TAG_ORDER.index,
    )
    if shared:
        raise TagSharedWithOtherTagError(
            f"tag {tag} sits on the same record as {', '.join(shared)}"
        )

    if len(carriers) == len(group.members):
        raise LastTagError("removing the last tag would delete the outfit")

    # Try-ons made on a removed record stay with the outfit: they move to a record that stays.
    carrier_ids = {m.id for m in carriers}
    remaining = [m for m in group.members if m.id not in carrier_ids]
    keeper = OutfitGroup(key=group.key, member_ids=[], latest=group.latest, members=remaining)
    await db.execute(
        update(TryOn)
        .where(TryOn.user_id == user_id, TryOn.outfit_id.in_(carrier_ids))
        .values(outfit_id=keeper.representative.id)
    )
    # The pieces' wear counts and history follow the removed days.
    await ItemService(db).forget_outfit_wears(user_id, list(carrier_ids))
    # Plans of a removed record move to the record that stays.
    await PlanService(db).release_looks(user_id, list(carrier_ids))
    for m in carriers:
        await db.delete(m)
    await db.flush()

    group.members = [m for m in group.members if m.id not in carrier_ids]
    group.member_ids = [i for i in group.member_ids if i not in carrier_ids]
    group.matched_ids -= carrier_ids
    return group


__all__ = [
    "SCOPES",
    "SCOPE_DAY",
    "SCOPE_OUTFIT",
    "TAG_ORDER",
    "TAG_PLANNED",
    "LastTagError",
    "OutfitGroup",
    "TagNotOnOutfitError",
    "TagSharedWithOtherTagError",
    "get_group",
    "list_groups",
    "outfit_tags",
    "remove_tag",
]
