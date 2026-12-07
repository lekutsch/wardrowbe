"""What was worn on a day: pieces picked by hand, for today or a day before (calendar).

A day holds one outfit: if another outfit is planned or worn that day the answer is 409
PLAN_DAY_TAKEN, and the same request with replace takes its place. Planned days need no
answer: once a planned day is over it counts as worn (app/services/plan_service.py).
"""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field

from app.api.outfits import OutfitResponse, _run_learning_safely, outfit_to_response
from app.api.plan_errors import plan_error
from app.database import DbSession
from app.models.user import User
from app.services.plan_service import PlanDayTakenError, WearInFutureError
from app.services.studio_service import ItemOwnershipError, StudioService
from app.services.suggestion_cache import clear_suggestions
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException, http_error

router = APIRouter(prefix="/wear-check", tags=["Wear check"])


class LogWornRequest(BaseModel):
    worn_on: date
    items: list[UUID] = Field(min_length=1, max_length=30)
    occasion: str = Field("casual", max_length=50)
    replace: bool = False
    # "Change pieces" of a day: the day keeps its thumbs up / complimented answer.
    keep_reaction: bool = False


@router.post("/log", response_model=OutfitResponse, status_code=status.HTTP_201_CREATED)
async def log_worn(
    request: LogWornRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> OutfitResponse:
    """The pieces worn on a day that has come (plan_service.ensure_not_future sets the range)."""
    service = StudioService(db)
    try:
        outfit = await service.log_worn(
            current_user,
            list(dict.fromkeys(request.items)),
            request.worn_on,
            request.occasion,
            replace=request.replace,
            keep_reaction=request.keep_reaction,
        )
    except WearInFutureError as e:
        raise http_error(status.HTTP_400_BAD_REQUEST, e, "WEAR_DATE_IN_FUTURE") from None
    except PlanDayTakenError as e:
        raise plan_error(e) from None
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
