"""Planned outfits: wear a look on a day, today or ahead. See app/services/plan_service.py."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, Field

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
from app.services.plan_service import PlanService
from app.services.studio_service import StudioService
from app.services.suggestion_cache import clear_suggestions
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException

router = APIRouter(prefix="/plans", tags=["Plans"])


class PlanResponse(BaseModel):
    id: UUID
    day: date
    outfit: OutfitResponse


class DayResponse(BaseModel):
    day: date
    plan: PlanResponse | None = None
    worn: list[OutfitResponse]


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


class PlanAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: Literal["wore", "not_this", "something_else"]
    items: list[UUID] = Field(default_factory=list, max_length=30)


class PlanAnswerResponse(BaseModel):
    wear: OutfitResponse | None = None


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
    return DayResponse(
        day=day, plan=plan, worn=await _outfits_response(db, result.worn, current_user.id)
    )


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


@router.post("/{plan_id}/answer", response_model=PlanAnswerResponse)
async def answer_plan(
    plan_id: UUID,
    request: PlanAnswerRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> PlanAnswerResponse:
    """The plan's day came: did you wear it?"""
    if request.answer == "something_else" and not request.items:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "WEAR_CHECK_ITEMS_REQUIRED", "Pick what you wore instead"
        )
    service = PlanService(db)
    try:
        plan = await service.get_plan(current_user.id, plan_id)
        look_id, occasion = plan.outfit_id, plan.outfit.occasion
        wear = await service.answer(current_user, plan_id, request.answer, request.items)
    except PLAN_ERRORS as e:
        raise plan_error(e) from None
    wear_id = wear.id if wear is not None else None
    await db.commit()
    await _run_learning_safely(db, look_id, current_user.id)
    if wear_id is None:
        return PlanAnswerResponse()
    await _run_learning_safely(db, wear_id, current_user.id)
    await clear_suggestions(current_user.id, occasion)
    full = await StudioService(db).get_full_outfit(wear_id)
    return PlanAnswerResponse(wear=(await _outfits_response(db, [full], current_user.id))[0])
