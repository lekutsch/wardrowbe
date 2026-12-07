"""Planned outfits: wear a look on a day, today or ahead. See app/services/plan_service.py."""

import logging
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict

from app.api.outfits import (
    OutfitResponse,
    _run_learning_safely,
    fetch_wore_instead_items_map,
    outfit_to_response,
)
from app.api.plan_errors import PLAN_ERRORS, plan_error
from app.database import DbSession
from app.models.outfit import Outfit
from app.models.plan import OutfitPlan
from app.models.user import User
from app.services.compliments import NotTodayError as ComplimentNotTodayError
from app.services.compliments import (
    PieceNotInOutfitError,
    add_compliment,
    compliments_on_day,
    undo_last_compliment,
)
from app.services.day_reactions import (
    DayNotAnswerableError,
    NothingOnDayError,
    get_reaction,
    reaction_of,
    set_reaction,
)
from app.services.learning_service import LearningService
from app.services.plan_service import PlanService
from app.services.suggestion_cache import clear_suggestions
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/plans", tags=["Plans"])


class PlanResponse(BaseModel):
    id: UUID
    day: date
    outfit: OutfitResponse


class DayReactionBody(BaseModel):
    """Thumbs up for the day's outfit (app/services/day_reactions.py)."""

    model_config = ConfigDict(extra="forbid")

    liked: bool = False


class ComplimentRequest(BaseModel):
    """A compliment for today's outfit: every piece, or only item_id (app/services/compliments.py)."""

    model_config = ConfigDict(extra="forbid")

    item_id: UUID | None = None


class ComplimentsResponse(BaseModel):
    compliments: int


class DayResponse(BaseModel):
    day: date
    plan: PlanResponse | None = None
    worn: list[OutfitResponse]
    reaction: DayReactionBody = DayReactionBody()
    # How many compliments the day got (taps; only today's can be added).
    compliments: int = 0


class PlanCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outfit_id: UUID
    day: date
    replace: bool = False


class PlanUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: date | None = None
    outfit_id: UUID | None = None
    replace: bool = False


async def plans_to_response(db, plans: list[OutfitPlan], user_id: UUID) -> list[PlanResponse]:
    looks = [p.outfit for p in plans]
    extras = await fetch_wore_instead_items_map(db, looks, user_id=user_id)
    return [
        PlanResponse(id=p.id, day=p.day, outfit=outfit_to_response(p.outfit, extras)) for p in plans
    ]


async def _outfits_response(db, outfits: list[Outfit], user_id: UUID) -> list[OutfitResponse]:
    extras = await fetch_wore_instead_items_map(db, outfits, user_id=user_id)
    return [outfit_to_response(o, extras) for o in outfits]


@router.get("", response_model=list[PlanResponse])
async def list_plans(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
) -> list[PlanResponse]:
    plans = await PlanService(db).list_plans(current_user.id, date_from, date_to)
    return await plans_to_response(db, plans, current_user.id)


@router.get("/day/{day}", response_model=DayResponse)
async def get_day(
    day: date,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DayResponse:
    """The outfit of a day: what was worn, and the plan if it is still open."""
    result = await PlanService(db).day_outfits(current_user.id, day)
    plan = None
    if result.plan is not None:
        plan = (await plans_to_response(db, [result.plan], current_user.id))[0]
    reaction = reaction_of(await get_reaction(db, current_user.id, day))
    return DayResponse(
        day=day,
        plan=plan,
        worn=await _outfits_response(db, result.worn, current_user.id),
        reaction=DayReactionBody(liked=reaction.liked),
        compliments=await compliments_on_day(db, current_user.id, day),
    )


@router.put("/day/{day}/reaction", response_model=DayReactionBody)
async def set_day_reaction(
    day: date,
    body: DayReactionBody,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DayReactionBody:
    """Thumbs up for the outfit of a day that has come (dashboard day card and calendar). The
    learning counts it at once."""
    try:
        reaction = await set_reaction(db, current_user, day, liked=body.liked)
    except DayNotAnswerableError as e:
        raise CodedHTTPException(status.HTTP_400_BAD_REQUEST, "DAY_NOT_RATEABLE", str(e)) from None
    except NothingOnDayError as e:
        raise CodedHTTPException(status.HTTP_400_BAD_REQUEST, "DAY_HAS_NO_OUTFIT", str(e)) from None
    await db.commit()
    try:
        await LearningService(db).recompute_learning_profile(current_user.id)
    except Exception:
        logger.exception("learning from a day reaction failed")
    return DayReactionBody(liked=reaction.liked)


async def _learn_from_compliments(db, user_id: UUID) -> None:
    try:
        await LearningService(db).recompute_learning_profile(user_id)
    except Exception:
        logger.exception("learning from a compliment failed")


@router.post("/day/{day}/compliments", response_model=ComplimentsResponse)
async def compliment_day(
    day: date,
    body: ComplimentRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> ComplimentsResponse:
    """Someone complimented today's outfit (dashboard only): +1 for every piece, or only for
    body.item_id. Every call counts again."""
    try:
        count = await add_compliment(db, current_user, day, body.item_id)
    except ComplimentNotTodayError as e:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "COMPLIMENT_ONLY_TODAY", str(e)
        ) from None
    except PieceNotInOutfitError as e:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "COMPLIMENT_PIECE_NOT_IN_OUTFIT", str(e)
        ) from None
    except NothingOnDayError as e:
        raise CodedHTTPException(status.HTTP_400_BAD_REQUEST, "DAY_HAS_NO_OUTFIT", str(e)) from None
    await db.commit()
    await _learn_from_compliments(db, current_user.id)
    return ComplimentsResponse(compliments=count)


@router.delete("/day/{day}/compliments/last", response_model=ComplimentsResponse)
async def undo_compliment(
    day: date,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> ComplimentsResponse:
    """Take back today's last compliment (a mistap)."""
    try:
        count = await undo_last_compliment(db, current_user, day)
    except ComplimentNotTodayError as e:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "COMPLIMENT_ONLY_TODAY", str(e)
        ) from None
    await db.commit()
    await _learn_from_compliments(db, current_user.id)
    return ComplimentsResponse(compliments=count)


@router.delete("/day/{day}/worn", status_code=status.HTTP_204_NO_CONTENT)
async def unwear_day(
    day: date,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> None:
    """Take back what was worn on a day (calendar: "Remove" on a worn day). The day is empty
    afterwards and its pieces' wear counts follow, as when the "Worn" tag is removed."""
    await PlanService(db).unwear(current_user, day)
    await db.commit()


@router.post("", response_model=PlanResponse, status_code=status.HTTP_201_CREATED)
async def create_plan(
    request: PlanCreateRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> PlanResponse:
    try:
        plan = await PlanService(db).plan(
            current_user, request.outfit_id, request.day, replace=request.replace
        )
    except PLAN_ERRORS as e:
        raise plan_error(e) from None
    plan_id, look_id, occasion = plan.id, plan.outfit_id, plan.outfit.occasion
    await db.commit()
    await _run_learning_safely(db, look_id, current_user.id)
    await clear_suggestions(current_user.id, occasion)
    plan = await PlanService(db).get_plan(current_user.id, plan_id, fresh=True)
    return (await plans_to_response(db, [plan], current_user.id))[0]


@router.patch("/{plan_id}", response_model=PlanResponse)
async def update_plan(
    plan_id: UUID,
    request: PlanUpdateRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> PlanResponse:
    if request.day is None and request.outfit_id is None:
        raise CodedHTTPException(status.HTTP_400_BAD_REQUEST, "PATCH_EMPTY", "No fields provided")
    try:
        plan = await PlanService(db).move(
            current_user,
            plan_id,
            day=request.day,
            outfit_id=request.outfit_id,
            replace=request.replace,
        )
    except PLAN_ERRORS as e:
        raise plan_error(e) from None
    await db.commit()
    plan = await PlanService(db).get_plan(current_user.id, plan_id, fresh=True)
    return (await plans_to_response(db, [plan], current_user.id))[0]


@router.delete("/{plan_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_plan(
    plan_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> None:
    try:
        await PlanService(db).remove(current_user, plan_id)
    except PLAN_ERRORS as e:
        raise plan_error(e) from None
    await db.commit()
