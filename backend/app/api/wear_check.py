"""Wear check: "Did you wear it?" for planned outfits whose day came.

Plans of the last seven days are asked about, and from 5 pm also today's. The answers
(wore, not_this, something_else) are given on the plan: POST /plans/{id}/answer, which is
where the rules live (app/services/plan_service.py).

"Log what I wore" records an unplanned outfit for today or one of the five days before; it
settles that day's plan, as anything recorded as worn on a day does.
"""

from datetime import date, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field

from app.api.outfits import OutfitResponse, _run_learning_safely, outfit_to_response
from app.api.plans import PlanResponse, plans_to_response
from app.database import DbSession
from app.models.user import User
from app.services.plan_service import PlanService
from app.services.studio_service import ItemOwnershipError, StudioService
from app.services.suggestion_cache import clear_suggestions
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException
from app.utils.timezone import get_user_now

router = APIRouter(prefix="/wear-check", tags=["Wear check"])

LOG_DAYS_BACK = 5


class WearCheckList(BaseModel):
    plans: list[PlanResponse]


class LogWornRequest(BaseModel):
    worn_on: date
    items: list[UUID] = Field(min_length=1, max_length=30)
    occasion: str = Field("casual", max_length=50)


@router.get("", response_model=WearCheckList)
async def pending_checks(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> WearCheckList:
    """Plans whose day came and that still wait for an answer, newest day first."""
    plans = await PlanService(db).due_plans(current_user)
    return WearCheckList(plans=await plans_to_response(db, plans, current_user.id))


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
        outfit = await service.log_worn(
            current_user, list(dict.fromkeys(request.items)), request.worn_on, request.occasion
        )
    except ItemOwnershipError:
        raise CodedHTTPException(
            status.HTTP_403_FORBIDDEN,
            "OUTFIT_ITEM_OWNERSHIP",
            "One or more items do not belong to you",
        ) from None
    await db.commit()
    await _run_learning_safely(db, outfit.id, current_user.id)
    await clear_suggestions(current_user.id, outfit.occasion)
    full = await service.get_full_outfit(outfit.id)
    return outfit_to_response(full)
