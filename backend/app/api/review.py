"""Wardrobe review: go through the least-worn pieces one at a time and keep, park or let go.

- Keep: the piece never comes back to the review.
- Not sure: it comes back after UNSURE_DAYS.
- Let go: the piece is archived with a reason (donated, sold, ...). Archived pieces are
  left out of suggestions and analytics, keep their wear history, and can be restored.
Every answer can be undone.
"""

from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import selectinload

from app.database import DbSession
from app.models.item import ClothingItem, ItemStatus
from app.models.review import ItemReview, ReviewDecision
from app.models.user import User
from app.schemas.item import ItemResponse
from app.services.item_service import ItemService
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException
from app.utils.timezone import get_user_today

router = APIRouter(prefix="/review", tags=["Wardrobe review"])

UNSURE_DAYS = 90
LetGoReason = Literal["donated", "sold", "doesnt_fit", "worn_out", "other"]


class ReviewQueueResponse(BaseModel):
    items: list[ItemResponse]
    remaining: int


class ReviewDecisionRequest(BaseModel):
    decision: Literal["keep", "unsure", "let_go"]
    reason: LetGoReason | None = None


class ReviewDecisionResponse(BaseModel):
    item_id: UUID
    decision: str
    review_after: str | None = None


def _due_filter(user: User):
    """Ready, unarchived pieces with no standing decision (or a "not sure" that is due again)."""
    today = get_user_today(user)
    decided = (
        select(ItemReview.item_id)
        .where(
            ItemReview.user_id == user.id,
            or_(
                ItemReview.decision == ReviewDecision.keep,
                and_(
                    ItemReview.decision == ReviewDecision.unsure,
                    ItemReview.review_after > today,
                ),
            ),
        )
        .scalar_subquery()
    )
    return and_(
        ClothingItem.user_id == user.id,
        ClothingItem.is_archived.is_(False),
        ClothingItem.status == ItemStatus.ready,
        ClothingItem.id.not_in(decided),
    )


@router.get("", response_model=ReviewQueueResponse)
async def review_queue(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    limit: int = Query(20, ge=1, le=50),
) -> ReviewQueueResponse:
    """Pieces to review, least worn first, then longest unworn, then oldest."""
    due = _due_filter(current_user)
    rows = await db.execute(
        select(ClothingItem)
        .where(due)
        .options(selectinload(ClothingItem.additional_images))
        .order_by(
            ClothingItem.wear_count.asc(),
            ClothingItem.last_worn_at.asc().nulls_first(),
            ClothingItem.created_at.asc(),
            ClothingItem.id,
        )
        .limit(limit)
    )
    remaining = await db.scalar(select(func.count()).select_from(ClothingItem).where(due))
    return ReviewQueueResponse(
        items=[ItemResponse.model_validate(item) for item in rows.scalars().all()],
        remaining=remaining or 0,
    )


async def _own_item(db, item_id: UUID, user: User) -> ClothingItem:
    item = await ItemService(db).get_by_id(item_id, user.id)
    if not item:
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "ITEM_NOT_FOUND", "Item not found")
    return item


@router.post("/{item_id}", response_model=ReviewDecisionResponse)
async def decide(
    item_id: UUID,
    request: ReviewDecisionRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> ReviewDecisionResponse:
    item = await _own_item(db, item_id, current_user)
    if item.is_archived:
        raise CodedHTTPException(status.HTTP_409_CONFLICT, "ITEM_ARCHIVED", "Item is archived")

    if request.decision == "let_go":
        await db.execute(delete(ItemReview).where(ItemReview.item_id == item.id))
        await ItemService(db).archive(item, request.reason)

        return ReviewDecisionResponse(item_id=item.id, decision="let_go")

    review_after = (
        get_user_today(current_user) + timedelta(days=UNSURE_DAYS)
        if request.decision == ReviewDecision.unsure
        else None
    )
    values = {"decision": request.decision, "review_after": review_after, "decided_at": func.now()}
    await db.execute(
        insert(ItemReview)
        .values(item_id=item.id, user_id=current_user.id, **values)
        .on_conflict_do_update(index_elements=[ItemReview.item_id], set_=values)
    )

    return ReviewDecisionResponse(
        item_id=item.id,
        decision=request.decision,
        review_after=review_after.isoformat() if review_after else None,
    )


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def undo(
    item_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> None:
    """Undo a review answer: forget keep / not sure, or restore a piece that was let go."""
    item = await _own_item(db, item_id, current_user)
    await db.execute(delete(ItemReview).where(ItemReview.item_id == item.id))
    if item.is_archived:
        await ItemService(db).restore(item)
