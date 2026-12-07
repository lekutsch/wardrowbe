"""Ask AI: chat about the wardrobe and inspo pictures. See app/services/assistant_service.py.

Both answers take a while (the text model thinks in full, an image takes up to minutes), longer
than a request may stay open behind the tunnel, so each starts a job the app polls. Nothing is
written to the database or to disk.
"""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field

from app.database import DbSession, async_session_maker
from app.models.user import User
from app.services import assistant_service as svc
from app.services import tryon_service as tryon
from app.services.ai_service import AIDisabledError, require_internal_ai
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException, http_error
from app.utils.rate_limit import rate_limit_by_user

router = APIRouter(prefix="/assistant", tags=["Ask AI"])

# Tests swap this to use their own database.
session_maker = async_session_maker


class InspoPlanIn(BaseModel):
    title: str | None = Field(None, max_length=200)
    keep_item_ids: list[UUID] = Field(default_factory=list, max_length=tryon.MAX_PICKED_ITEMS)
    new_pieces: list[dict] = Field(default_factory=list, max_length=svc.MAX_NEW_PIECES)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=svc.MAX_MESSAGE_CHARS * 2)
    inspo: InspoPlanIn | None = None


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=svc.MAX_MESSAGE_CHARS)
    history: list[ChatTurn] = Field(default_factory=list, max_length=svc.MAX_HISTORY * 2)


class InspoRequest(BaseModel):
    keep_item_ids: list[UUID] = Field(default_factory=list, max_length=tryon.MAX_PICKED_ITEMS)
    new_pieces: list[dict] = Field(..., min_length=1, max_length=svc.MAX_NEW_PIECES)
    include_extras: bool = False


class JobResponse(BaseModel):
    id: str
    kind: str
    status: Literal["running", "done", "failed"]
    result: dict | None = None
    error_code: str | None = None
    error_params: dict | None = None


class InspoConfig(BaseModel):
    enabled: bool
    has_photo: bool
    daily_limit: int
    used_today: int


def _job_response(job: svc.Job) -> JobResponse:
    return JobResponse(
        id=job.id,
        kind=job.kind,
        status=job.status,
        result=job.result,
        error_code=job.error_code,
        error_params=job.error_params,
    )


def _start(user: User, kind: str, work) -> JobResponse:
    try:
        return _job_response(svc.start_job(user.id, kind, work))
    except svc.AssistantBusyError as e:
        raise http_error(status.HTTP_429_TOO_MANY_REQUESTS, e, "ASSISTANT_BUSY") from e


@router.post("/chat", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
async def ask(
    body: ChatRequest, current_user: Annotated[User, Depends(get_current_user)]
) -> JobResponse:
    """Starts an answer to the user's question, with the chat so far (kept only by the app)."""
    try:
        require_internal_ai("text")
    except AIDisabledError as e:
        raise CodedHTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "AI_SUGGESTIONS_DISABLED", str(e)
        ) from e
    await rate_limit_by_user(current_user.id, "assistant_chat", max_requests=20, window_seconds=600)
    user_id = current_user.id
    history = [
        {
            "role": t.role,
            "content": t.content,
            "inspo": t.inspo.model_dump(mode="json") if t.inspo else None,
        }
        for t in body.history
    ]

    async def work() -> dict:
        async with session_maker() as db:
            return await svc.answer(db, user_id, body.message, history)

    return _start(current_user, "chat", work)


async def _inspo_used(db, user: User) -> int:
    return await tryon.used_last_24h(db, user.id) + svc.inspo_used_today(user.id)


@router.get("/inspo/config", response_model=InspoConfig)
async def inspo_config(
    db: DbSession, current_user: Annotated[User, Depends(get_current_user)]
) -> InspoConfig:
    return InspoConfig(
        enabled=tryon.is_enabled(),
        has_photo=await svc.profile_photo(db, current_user.id) is not None,
        daily_limit=svc.daily_limit(),
        used_today=await _inspo_used(db, current_user),
    )


class OutfitChoices(BaseModel):
    outfits: list[dict]


@router.get("/inspo/outfits", response_model=OutfitChoices)
async def inspo_outfits(
    db: DbSession, current_user: Annotated[User, Depends(get_current_user)]
) -> OutfitChoices:
    """Owned outfits to show a new piece on, for "choose another outfit"."""
    return OutfitChoices(outfits=await svc.outfit_choices(db, current_user))


@router.post("/inspo", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_inspo(
    body: InspoRequest, db: DbSession, current_user: Annotated[User, Depends(get_current_user)]
) -> JobResponse:
    """Starts an inspo picture: the try-on photo in owned pieces plus new ones. Not stored.

    Counts toward the try-on daily limit, like a try-on.
    """
    if not tryon.is_enabled():
        raise CodedHTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "TRYON_DISABLED",
            "Virtual try-on is not set up on this server",
        )
    person = await svc.profile_photo(db, current_user.id)
    if person is None:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "TRYON_PERSON_PHOTO_REQUIRED", "Add a photo of yourself"
        )
    limit = svc.daily_limit()
    if await _inspo_used(db, current_user) >= limit:
        raise CodedHTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "TRYON_DAILY_LIMIT",
            f"Daily try-on limit of {limit} reached",
            {"limit": limit},
        )
    try:
        garments, category = await svc.plan_inspo(
            db, current_user, body.keep_item_ids, body.new_pieces, body.include_extras
        )
    except (svc.InspoNewPieceSkippedError, svc.InspoNothingNewError) as e:
        raise http_error(status.HTTP_400_BAD_REQUEST, e, "INSPO_NOTHING_NEW") from e

    user_id = current_user.id

    async def work() -> dict:
        try:
            result = await svc.make_inspo(person, garments, category)
        except tryon.TryOnGenerationError as e:
            raise svc.AssistantError(str(e), code="TRYON_GENERATION_FAILED") from e
        svc.record_inspo(user_id)
        return result

    return _start(current_user, "inspo", work)


@router.get("/jobs/{job_id}", response_model=JobResponse)
async def get_job(
    job_id: str, current_user: Annotated[User, Depends(get_current_user)]
) -> JobResponse:
    """A job's state. A finished job is handed out once and then forgotten."""
    job = svc.get_job(current_user.id, job_id)
    if job is None:
        raise CodedHTTPException(
            status.HTTP_404_NOT_FOUND, "ASSISTANT_JOB_NOT_FOUND", "This answer is gone"
        )
    return _job_response(job)
