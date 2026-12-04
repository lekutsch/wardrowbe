"""Wear check: "Did you wear it?" for outfits the user chose to wear.

Only outfits the user picked ("Wear this", status accepted) are asked about, for the day before
yesterday, yesterday, and from 5 pm also today. The first answer stands:

- wore: one wear for every piece in the outfit on that day (one per piece per day, however
  many outfits it was in).
- not_this: noted as not worn; no wears.
- something_else: the pieces actually worn are recorded instead, as a replacement outfit.

"Log what I wore" records an unplanned outfit for today or one of the five days before.
"""

from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import selectinload

from app.api.outfits import (
    OutfitResponse,
    _run_learning_safely,
    fetch_wore_instead_items_map,
    outfit_to_response,
)
from app.database import DbSession
from app.models.item import ItemHistory
from app.models.outfit import (
    FamilyOutfitRating,
    Outfit,
    OutfitItem,
    OutfitStatus,
    UserFeedback,
)
from app.models.user import User
from app.services.item_service import ItemService
from app.services.studio_service import ItemOwnershipError, StudioService
from app.services.suggestion_cache import clear_suggestions
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException
from app.utils.timezone import get_user_now

router = APIRouter(prefix="/wear-check", tags=["Wear check"])

ASK_TODAY_FROM_HOUR = 17
DAYS_BACK = 2
LOG_DAYS_BACK = 5


class WearCheckList(BaseModel):
    outfits: list[OutfitResponse]


class WearCheckAnswer(BaseModel):
    answer: Literal["wore", "not_this", "something_else"]
    items: list[UUID] = Field(default_factory=list, max_length=30)


class LogWornRequest(BaseModel):
    worn_on: date
    items: list[UUID] = Field(min_length=1, max_length=30)
    occasion: str = Field("casual", max_length=50)


def _window(user: User) -> tuple[date, date]:
    now = get_user_now(user)
    today = now.date()
    last = today if now.hour >= ASK_TODAY_FROM_HOUR else today - timedelta(days=1)
    return today - timedelta(days=DAYS_BACK), last


def _unanswered():
    return or_(
        ~Outfit.feedback.has(),
        Outfit.feedback.has(
            and_(
                UserFeedback.actually_worn.is_(None),
                UserFeedback.worn_at.is_(None),
                UserFeedback.wore_instead_items.is_(None),
            )
        ),
    )


def _due(user: User):
    first, last = _window(user)
    return and_(
        Outfit.user_id == user.id,
        Outfit.status == OutfitStatus.accepted,
        Outfit.scheduled_for.is_not(None),
        Outfit.scheduled_for >= first,
        Outfit.scheduled_for <= last,
        _unanswered(),
    )


def _with_details(query):
    return query.options(
        selectinload(Outfit.items).selectinload(OutfitItem.item),
        selectinload(Outfit.feedback),
        selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
    )


async def record_once_per_day(
    db, user: User, item_ids: list[UUID], worn_on: date, occasion: str, outfit_id: UUID
) -> int:
    """Record a wear for each piece not already worn that day. Returns how many were recorded."""
    already = set(
        (
            await db.execute(
                select(ItemHistory.item_id).where(
                    ItemHistory.item_id.in_(item_ids), ItemHistory.worn_at == worn_on
                )
            )
        )
        .scalars()
        .all()
    )
    fresh = [i for i in dict.fromkeys(item_ids) if i not in already]
    if fresh:
        await ItemService(db).record_wears(
            user.id, fresh, worn_on, occasion=occasion, outfit_id=outfit_id
        )
    return len(fresh)


@router.get("", response_model=WearCheckList)
async def pending_checks(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> WearCheckList:
    """Chosen outfits still waiting for an answer, newest day first."""
    rows = await db.execute(
        _with_details(select(Outfit).where(_due(current_user))).order_by(
            Outfit.scheduled_for.desc(), Outfit.created_at.desc()
        )
    )
    outfits = list(rows.scalars().unique().all())
    extras = await fetch_wore_instead_items_map(db, outfits, user_id=current_user.id)
    return WearCheckList(outfits=[outfit_to_response(o, extras) for o in outfits])


@router.post("/log", response_model=OutfitResponse, status_code=status.HTTP_201_CREATED)
async def log_worn(
    request: LogWornRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> OutfitResponse:
    """Log What I Wore: an outfit that wasn't planned, for today or one of the five days before."""
    today = get_user_now(current_user).date()
    if not today - timedelta(days=LOG_DAYS_BACK) <= request.worn_on <= today:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST,
            "WEAR_LOG_DATE_OUT_OF_RANGE",
            "You can log today or one of the five days before",
        )
    service = StudioService(db)
    try:
        outfit = await service.create_from_scratch(
            user=current_user,
            item_ids=list(dict.fromkeys(request.items)),
            occasion=request.occasion,
            name=None,
            scheduled_for=request.worn_on,
            mark_worn=False,
            source_item_id=None,
        )
    except ItemOwnershipError:
        raise CodedHTTPException(
            status.HTTP_403_FORBIDDEN,
            "OUTFIT_ITEM_OWNERSHIP",
            "One or more items do not belong to you",
        ) from None
    outfit.status = OutfitStatus.accepted
    outfit.feedback.worn_at = request.worn_on
    outfit.feedback.actually_worn = True
    await record_once_per_day(
        db,
        current_user,
        [oi.item_id for oi in outfit.items],
        request.worn_on,
        request.occasion,
        outfit.id,
    )
    await db.commit()
    await _run_learning_safely(db, outfit.id, current_user.id)
    await clear_suggestions(current_user.id, outfit.occasion)
    full = await service.get_full_outfit(outfit.id)
    return outfit_to_response(full)


@router.post("/{outfit_id}", response_model=OutfitResponse)
async def answer_check(
    outfit_id: UUID,
    request: WearCheckAnswer,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> OutfitResponse:
    outfit = (
        await db.execute(
            _with_details(
                select(Outfit).where(Outfit.id == outfit_id, Outfit.user_id == current_user.id)
            ).with_for_update(of=Outfit)
        )
    ).scalar_one_or_none()
    if outfit is None:
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "OUTFIT_NOT_FOUND", "Outfit not found")
    feedback = outfit.feedback
    if (
        outfit.status != OutfitStatus.accepted
        or outfit.scheduled_for is None
        or (
            feedback is not None
            and (
                feedback.actually_worn is not None
                or feedback.worn_at is not None
                or feedback.wore_instead_items is not None
            )
        )
    ):
        raise CodedHTTPException(
            status.HTTP_409_CONFLICT, "WEAR_CHECK_ANSWERED", "This outfit was already answered"
        )
    if request.answer == "something_else" and not request.items:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "WEAR_CHECK_ITEMS_REQUIRED", "Pick what you wore instead"
        )

    if feedback is None:
        feedback = UserFeedback(outfit_id=outfit.id, accepted=True)
        outfit.feedback = feedback
        db.add(feedback)

    replacement_id: UUID | None = None
    if request.answer == "wore":
        feedback.actually_worn = True
        feedback.worn_at = outfit.scheduled_for
        await record_once_per_day(
            db,
            current_user,
            [oi.item_id for oi in outfit.items],
            outfit.scheduled_for,
            outfit.occasion,
            outfit.id,
        )
    elif request.answer == "not_this":
        feedback.actually_worn = False
    else:
        feedback.actually_worn = False
        feedback.wore_instead_items = [str(i) for i in request.items]
        try:
            replacement = await StudioService(db).create_wore_instead(
                user=current_user,
                original_outfit_id=outfit.id,
                item_ids=list(request.items),
                rating=None,
                comment=None,
                scheduled_for=outfit.scheduled_for,
            )
        except ItemOwnershipError:
            raise CodedHTTPException(
                status.HTTP_403_FORBIDDEN,
                "OUTFIT_ITEM_OWNERSHIP",
                "One or more items do not belong to you",
            ) from None
        replacement_id = replacement.id

    await db.commit()
    await _run_learning_safely(db, outfit.id, current_user.id)
    if replacement_id is not None:
        await _run_learning_safely(db, replacement_id, current_user.id)
        await clear_suggestions(current_user.id, outfit.occasion)

    full = await StudioService(db).get_full_outfit(outfit.id)
    return outfit_to_response(
        full, await fetch_wore_instead_items_map(db, [full], user_id=current_user.id)
    )
