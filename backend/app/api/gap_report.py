"""Gap report API: see app/services/gap_report.py."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from app.database import DbSession
from app.models.item import ClothingItem, ItemStatus
from app.models.user import User
from app.services import gap_report as gap
from app.services.preference_service import PreferenceService
from app.utils.auth import get_current_user
from app.utils.garment_vocabulary import OCCASIONS
from app.utils.preference_defaults import DEFAULT_OCCASION

router = APIRouter(prefix="/gap-report", tags=["Gap report"])

MAX_OCCASIONS = 8


class OccasionCounts(BaseModel):
    top: int
    bottom: int
    one_piece: int
    shoes: int


class OccasionGap(BaseModel):
    occasion: str
    days_per_week: int
    outfits: int
    status: str
    counts: OccasionCounts
    formality: list[str]
    next_piece: str | None
    next_piece_adds: int


class TypeCount(BaseModel):
    type: str
    count: int


class ColorCount(BaseModel):
    color: str
    count: int


class GapReportResponse(BaseModel):
    occasions: list[OccasionGap]
    configured: bool
    missing_types: list[TypeCount]
    favorite_colors: list[ColorCount]
    ready_items: int


class OccasionSetting(BaseModel):
    occasion: str
    days_per_week: int = Field(ge=1, le=7)

    @field_validator("occasion")
    @classmethod
    def known_occasion(cls, value: str) -> str:
        if value not in OCCASIONS:
            raise ValueError("Unknown occasion")
        return value


class OccasionSettingsRequest(BaseModel):
    occasions: list[OccasionSetting] = Field(max_length=MAX_OCCASIONS)

    @field_validator("occasions")
    @classmethod
    def unique(cls, value: list[OccasionSetting]) -> list[OccasionSetting]:
        if len({o.occasion for o in value}) != len(value):
            raise ValueError("Each occasion can only be listed once")
        return value


async def _build(db, user: User) -> GapReportResponse:
    prefs = await PreferenceService(db).get_or_create_preferences(user.id)
    rows = await db.execute(
        select(ClothingItem).where(
            ClothingItem.user_id == user.id,
            ClothingItem.is_archived.is_(False),
            ClothingItem.status == ItemStatus.ready,
        )
    )
    items = list(rows.scalars().all())
    configured = bool(gap.chosen_occasions(prefs.occasion_preferences))
    plan = gap.occasion_plan(prefs.occasion_preferences, prefs.default_occasion or DEFAULT_OCCASION)
    return GapReportResponse(
        occasions=[
            OccasionGap(**{**vars(report), "counts": OccasionCounts(**report.counts)})
            for report in (gap.occasion_report(items, o, d) for o, d in plan)
        ],
        configured=configured,
        missing_types=[TypeCount(**t) for t in gap.missing_types(items)],
        favorite_colors=[
            ColorCount(**c) for c in gap.thin_favorite_colors(items, prefs.color_favorites or [])
        ],
        ready_items=len(items),
    )


@router.get("", response_model=GapReportResponse)
async def get_gap_report(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> GapReportResponse:
    return await _build(db, current_user)


@router.put("/occasions", response_model=GapReportResponse)
async def set_occasions(
    request: OccasionSettingsRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> GapReportResponse:
    """Which occasions to plan for and how many days a week each. An empty list resets to the
    default occasion, five days a week."""
    prefs = await PreferenceService(db).get_or_create_preferences(current_user.id)
    prefs.occasion_preferences = {
        **(prefs.occasion_preferences or {}),
        "gap_report": [o.model_dump() for o in request.occasions],
    }
    flag_modified(prefs, "occasion_preferences")
    await db.flush()
    return await _build(db, current_user)
