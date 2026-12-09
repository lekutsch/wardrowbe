from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import TypeVar
from uuid import UUID

from fastapi import status
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.item import ClothingItem, ItemHistory
from app.models.outfit import (
    FamilyOutfitRating,
    Outfit,
    OutfitItem,
    OutfitSource,
    OutfitStatus,
    UserFeedback,
)
from app.models.plan import OutfitCompliment, OutfitPlan
from app.models.user import User
from app.utils.errors import CodedHTTPException


@dataclass
class OutfitListFilters:
    user_id: UUID
    status: str | None = None
    occasion: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    source: str | None = None
    is_lookbook: bool | None = None
    is_replacement: bool | None = None
    has_source_item: bool | None = None
    worn: bool | None = None
    # The Outfits list's "Worn / Planned" chip: worn records and looks planned for a day.
    worn_or_planned: bool = False
    # Only outfits complimented as a whole (outfit_compliments).
    complimented: bool = False
    item_type: str | None = None
    family_member_view: bool = False
    search: str | None = None
    occasions: list[str] | None = None
    cloned_from_outfit_id: UUID | None = None
    # Disliked outfits (see disliked_clause) show only under the "Disliked" chip.
    disliked: bool = False


def disliked_clause():
    """An outfit the user did not like: turned down (thumbs down) or waved away with "Try
    another". Never one that was worn. Every list leaves these out unless it asks for them."""
    worn = Outfit.feedback.has(
        and_(UserFeedback.worn_at.is_not(None), UserFeedback.actually_worn.is_not(False))
    )
    tried_another = and_(
        Outfit.status == OutfitStatus.skipped,
        Outfit.feedback.has(UserFeedback.accepted.is_(False)),
    )
    return and_(or_(Outfit.status == OutfitStatus.rejected, tried_another), ~worn)


E = TypeVar("E", bound=StrEnum)


def parse_enum_csv(raw: str, enum_type: type[E]) -> tuple[list[E], list[str]]:
    parsed: list[E] = []
    unknown: list[str] = []
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        try:
            parsed.append(enum_type(token))
        except ValueError:
            unknown.append(token)
    return parsed, unknown


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# Suggestions nobody answered yet; "Try another" deletes them.
_DISMISSABLE_STATUSES = (
    OutfitStatus.pending,
    OutfitStatus.sent,
    OutfitStatus.viewed,
    OutfitStatus.skipped,
    OutfitStatus.expired,
)


class OutfitService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def set_status(self, outfit_id: UUID, user_id: UUID, new_status: OutfitStatus) -> Outfit:
        result = await self.db.execute(
            select(Outfit).where(and_(Outfit.id == outfit_id, Outfit.user_id == user_id))
        )
        outfit = result.scalar_one_or_none()

        if not outfit:
            raise CodedHTTPException(
                status.HTTP_404_NOT_FOUND, "OUTFIT_NOT_FOUND", "Outfit not found"
            )

        outfit.status = new_status
        outfit.responded_at = datetime.utcnow()
        await self.db.commit()

        refreshed = await self.db.execute(
            select(Outfit)
            .where(Outfit.id == outfit_id)
            .options(
                selectinload(Outfit.items).selectinload(OutfitItem.item),
                selectinload(Outfit.feedback),
                selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
            )
        )
        return refreshed.scalar_one()

    async def dismiss_suggestion(
        self, outfit_id: UUID, user_id: UUID, *, dislike: bool = False
    ) -> list[UUID]:
        """Let a suggestion go.

        dislike ("Try another"): the suggestion is kept as disliked (status skipped, feedback
        accepted=False), so the learning counts it; it shows only under the "Disliked" chip.
        Without dislike (a new request, or another option was chosen) an unanswered suggestion
        for a day is deleted. Anything the user kept in some way (a lookbook entry, a worn or
        planned look, a look with wear history) is only marked skipped and stays where it is.
        Returns the pieces of the deleted suggestion, or [] if it stayed.
        """
        outfit = await self.db.scalar(
            select(Outfit)
            .where(and_(Outfit.id == outfit_id, Outfit.user_id == user_id))
            .options(selectinload(Outfit.items), selectinload(Outfit.feedback))
        )
        if not outfit:
            raise CodedHTTPException(
                status.HTTP_404_NOT_FOUND, "OUTFIT_NOT_FOUND", "Outfit not found"
            )

        kept = (
            outfit.status not in _DISMISSABLE_STATUSES
            or outfit.scheduled_for is None
            or outfit.source not in (OutfitSource.scheduled, OutfitSource.on_demand)
            or (outfit.feedback is not None and outfit.feedback.worn_at is not None)
            or await self.db.scalar(
                select(func.count())
                .select_from(OutfitPlan)
                .where(OutfitPlan.outfit_id == outfit.id)
            )
            or await self.db.scalar(
                select(func.count())
                .select_from(ItemHistory)
                .where(ItemHistory.outfit_id == outfit.id)
            )
        )
        if kept or dislike:
            outfit.status = OutfitStatus.skipped
            outfit.responded_at = datetime.utcnow()
            if dislike and not kept:
                if outfit.feedback is None:
                    outfit.feedback = UserFeedback(outfit_id=outfit.id, accepted=False)
                else:
                    outfit.feedback.accepted = False
            await self.db.commit()
            return []

        item_ids = [oi.item_id for oi in outfit.items]
        await self.db.delete(outfit)
        await self.db.commit()
        return item_ids

    def _build_filter_clauses(self, filters: OutfitListFilters) -> list:
        clauses = [Outfit.user_id == filters.user_id]
        disliked = disliked_clause()
        clauses.append(disliked if filters.disliked else ~disliked)

        if filters.family_member_view:
            clauses.append(Outfit.scheduled_for.is_not(None))

        if filters.status:
            parsed_statuses, _ = parse_enum_csv(filters.status, OutfitStatus)
            if len(parsed_statuses) == 1:
                clauses.append(Outfit.status == parsed_statuses[0])
            elif parsed_statuses:
                clauses.append(Outfit.status.in_(parsed_statuses))

        if filters.occasion:
            clauses.append(Outfit.occasion == filters.occasion)

        if filters.date_from:
            clauses.append(Outfit.scheduled_for >= filters.date_from)

        if filters.date_to:
            clauses.append(Outfit.scheduled_for <= filters.date_to)

        if filters.source:
            source_values, _ = parse_enum_csv(filters.source, OutfitSource)
            if len(source_values) == 1:
                clauses.append(Outfit.source == source_values[0])
            elif source_values:
                clauses.append(Outfit.source.in_(source_values))

        if filters.is_lookbook is True:
            clauses.append(Outfit.scheduled_for.is_(None))
        elif filters.is_lookbook is False:
            clauses.append(Outfit.scheduled_for.is_not(None))

        if filters.is_replacement is True:
            clauses.append(Outfit.replaces_outfit_id.is_not(None))
        elif filters.is_replacement is False:
            clauses.append(Outfit.replaces_outfit_id.is_(None))

        if filters.has_source_item is True:
            clauses.append(Outfit.source_item_id.is_not(None))
        elif filters.has_source_item is False:
            clauses.append(Outfit.source_item_id.is_(None))

        if filters.worn is not None:
            worn = Outfit.feedback.has(
                and_(
                    UserFeedback.worn_at.is_not(None),
                    UserFeedback.actually_worn.is_not(False),
                )
            )
            clauses.append(worn if filters.worn else ~worn)

        if filters.complimented:
            clauses.append(
                select(OutfitCompliment.id).where(OutfitCompliment.outfit_id == Outfit.id).exists()
            )

        if filters.worn_or_planned:
            worn_clause = Outfit.feedback.has(
                and_(
                    UserFeedback.worn_at.is_not(None),
                    UserFeedback.actually_worn.is_not(False),
                )
            )
            if filters.family_member_view:
                # Someone else's plans are theirs; the family sees what was worn.
                clauses.append(worn_clause)
            else:
                planned = select(OutfitPlan.id).where(OutfitPlan.outfit_id == Outfit.id).exists()
                clauses.append(or_(worn_clause, planned))

        if filters.item_type:
            clauses.append(Outfit.source_item.has(ClothingItem.type == filters.item_type))

        # Occasions match too because unnamed outfits are titled by their translated occasion;
        # the client sends the occasion keys whose label contains the search term.
        search_matches = []
        if filters.search:
            search_matches.append(
                Outfit.name.ilike(f"%{_escape_like(filters.search)}%", escape="\\")
            )
        if filters.occasions:
            search_matches.append(Outfit.occasion.in_(filters.occasions))
        if search_matches:
            clauses.append(or_(*search_matches))

        if filters.cloned_from_outfit_id is not None:
            clauses.append(Outfit.cloned_from_outfit_id == filters.cloned_from_outfit_id)

        return clauses

    async def get_ids_by_filter(
        self,
        filters: OutfitListFilters,
        excluded_ids: list[UUID] | None = None,
        after_id: UUID | None = None,
        limit: int | None = None,
    ) -> list[UUID]:
        clauses = self._build_filter_clauses(filters)
        if excluded_ids:
            clauses.append(Outfit.id.notin_(excluded_ids))
        if after_id is not None:
            clauses.append(Outfit.id > after_id)

        # invariant: a capped bulk delete resumes with after_id, so the order
        # has to be total and stable across requests.
        query = select(Outfit.id).where(and_(*clauses)).order_by(Outfit.id.asc())
        if limit is not None:
            query = query.limit(limit)

        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def list_with_filters(
        self, filters: OutfitListFilters, page: int, page_size: int
    ) -> tuple[list[Outfit], int]:
        clauses = self._build_filter_clauses(filters)

        count_query: Select = select(func.count()).select_from(Outfit).where(and_(*clauses))
        total = (await self.db.execute(count_query)).scalar_one()

        query = (
            select(Outfit)
            .where(and_(*clauses))
            .options(
                selectinload(Outfit.items).selectinload(OutfitItem.item),
                selectinload(Outfit.feedback),
                selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
            )
            .order_by(Outfit.created_at.desc(), Outfit.id.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )

        result = await self.db.execute(query)
        outfits = list(result.scalars().all())
        return outfits, total

    async def verify_family_access(self, current_user: User, family_member_id: UUID) -> UUID:
        if not current_user.family_id:
            raise CodedHTTPException(
                status.HTTP_403_FORBIDDEN,
                "NOT_IN_FAMILY",
                "You must be in a family to view family member outfits",
            )
        member_result = await self.db.execute(
            select(User).where(User.id == family_member_id, User.is_active == True)  # noqa: E712
        )
        member = member_result.scalar_one_or_none()
        if not member or member.family_id != current_user.family_id:
            raise CodedHTTPException(
                status.HTTP_403_FORBIDDEN, "MEMBER_NOT_IN_FAMILY", "User is not in your family"
            )
        return family_member_id
