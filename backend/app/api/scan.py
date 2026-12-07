"""Scan before you buy API: see app/services/scan_service.py."""

import re
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import and_, func, select

from app.config import get_settings
from app.database import DbSession, async_session_maker
from app.models.item import ClothingItem, ItemStatus, TaggedBy, TaggingStatus
from app.models.scan import PurchaseScan, ScanStatus
from app.models.user import User
from app.services import scan_service as svc
from app.services.image_service import ImageService
from app.utils.auth import get_current_user, get_current_user_optional
from app.utils.errors import CodedHTTPException, http_error
from app.utils.signed_urls import sign_image_url
from app.utils.uploads import read_upload_within_limit

router = APIRouter(prefix="/scans", tags=["Scan before you buy"])

FILENAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+\.jpg$")
DAILY_LIMIT = 30
MAX_RUNNING = 2
STALE_AFTER = timedelta(seconds=svc.SCAN_TIMEOUT + 120)

# Tests swap this to run scans inline against their own database.
session_maker = async_session_maker


class ScanItem(BaseModel):
    id: UUID
    type: str
    name: str | None
    primary_color: str | None
    image_url: str | None
    score: float | None = None
    label: str | None = None


class ScanOutfit(BaseModel):
    occasion: str
    items: list[ScanItem]


class ScanGap(BaseModel):
    kind: str
    occasion: str | None = None
    status: str | None = None
    adds: int | None = None
    type: str | None = None
    color: str | None = None
    owned: int | None = None


class ScanReason(BaseModel):
    kind: str
    tone: str
    color: str | None = None
    style: str | None = None
    count: int | None = None


class ScanResponse(BaseModel):
    id: UUID
    status: str
    image_url: str | None
    source_url: str | None
    title: str | None
    tags: dict | None
    verdict: str | None
    matches: list[ScanItem]
    outfits: list[ScanOutfit]
    outfit_count: int
    without_shoes: bool = False
    gaps: list[ScanGap]
    reasons: list[ScanReason] = []
    item_id: UUID | None
    error: str | None
    created_at: datetime


class ScanListResponse(BaseModel):
    items: list[ScanResponse]


def _brief(entry: dict) -> ScanItem:
    path = entry.get("thumbnail_path")
    return ScanItem(
        id=entry["id"],
        type=entry["type"],
        name=entry.get("name"),
        primary_color=entry.get("primary_color"),
        image_url=sign_image_url(path) if path else None,
        score=entry.get("score"),
        label=entry.get("label"),
    )


def to_response(scan: PurchaseScan) -> ScanResponse:
    result = scan.result or {}
    return ScanResponse(
        id=scan.id,
        status=scan.status,
        image_url=svc.signed_url(scan.image_path),
        source_url=scan.source_url,
        title=scan.title,
        tags=scan.tags,
        verdict=result.get("verdict"),
        matches=[_brief(m) for m in result.get("matches", [])],
        outfits=[
            ScanOutfit(occasion=o["occasion"], items=[_brief(i) for i in o["items"]])
            for o in result.get("outfits", [])
        ],
        outfit_count=result.get("outfit_count", 0),
        without_shoes=bool(result.get("without_shoes")),
        gaps=[ScanGap(**g) for g in result.get("gaps", [])],
        reasons=[ScanReason(**r) for r in result.get("reasons", [])],
        item_id=scan.item_id,
        error=scan.error,
        created_at=scan.created_at,
    )


async def _own_scan(db, scan_id: UUID, user: User) -> PurchaseScan:
    scan = await db.scalar(
        select(PurchaseScan).where(PurchaseScan.id == scan_id, PurchaseScan.user_id == user.id)
    )
    if scan is None:
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "SCAN_NOT_FOUND", "Scan not found")
    return scan


async def _expire_stale(db, user_id: UUID) -> None:
    cutoff = datetime.now(UTC) - STALE_AFTER
    rows = await db.execute(
        select(PurchaseScan).where(
            PurchaseScan.user_id == user_id,
            PurchaseScan.status.in_([ScanStatus.pending, ScanStatus.processing]),
            PurchaseScan.created_at < cutoff,
        )
    )
    for scan in rows.scalars():
        scan.status = ScanStatus.failed
        scan.error = "Interrupted"
    await db.flush()


@router.post("", response_model=ScanResponse, status_code=status.HTTP_202_ACCEPTED)
async def start_scan(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    photo: UploadFile | None = File(None),
    url: str | None = Form(None),
) -> ScanResponse:
    """Scan a garment from a photo, or from a shop's product link."""
    settings = get_settings()
    if not settings.effective_ai_vision_enabled:
        raise CodedHTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "SCAN_DISABLED", "Photo analysis is turned off"
        )
    url = svc.link_from_text(url or "") or None
    if (photo is None) == (url is None):
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "SCAN_ONE_SOURCE", "Send a photo or a link"
        )

    await _expire_stale(db, current_user.id)
    running = await db.scalar(
        select(func.count())
        .select_from(PurchaseScan)
        .where(
            PurchaseScan.user_id == current_user.id,
            PurchaseScan.status.in_([ScanStatus.pending, ScanStatus.processing]),
        )
    )
    if running >= MAX_RUNNING:
        raise CodedHTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "SCAN_BUSY", "Wait until your scans are finished"
        )
    used = await db.scalar(
        select(func.count())
        .select_from(PurchaseScan)
        .where(
            PurchaseScan.user_id == current_user.id,
            PurchaseScan.status != ScanStatus.failed,
            PurchaseScan.created_at >= datetime.now(UTC) - timedelta(hours=24),
        )
    )
    if used >= DAILY_LIMIT:
        raise CodedHTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "SCAN_DAILY_LIMIT",
            "Daily scan limit reached",
            {"limit": DAILY_LIMIT},
        )

    title = None
    if photo is not None:
        try:
            data = await read_upload_within_limit(photo, settings.max_upload_size_mb)
        except Exception as e:
            raise http_error(status.HTTP_413_CONTENT_TOO_LARGE, e, "IMAGE_TOO_LARGE") from e
        filename = photo.filename or "photo.jpg"
    else:
        try:
            data, title = await svc.fetch_product(url, current_user.locale)
        except svc.ScanLinkError as e:
            raise http_error(status.HTTP_400_BAD_REQUEST, e, "SCAN_LINK_FAILED") from e
        except Exception as e:  # network trouble, timeouts
            raise CodedHTTPException(
                status.HTTP_400_BAD_REQUEST, "SCAN_LINK_FAILED", str(e) or "Link failed"
            ) from e
        filename = "product.jpg"
    if not data:
        raise CodedHTTPException(status.HTTP_400_BAD_REQUEST, "INVALID_IMAGE", "Empty file")
    try:
        relative = svc.store_image(current_user.id, data, filename)
    except Exception as e:
        raise http_error(status.HTTP_400_BAD_REQUEST, e, "INVALID_IMAGE") from e

    scan = PurchaseScan(
        user_id=current_user.id,
        status=ScanStatus.pending,
        image_path=relative,
        source_url=url,
        title=title,
    )
    db.add(scan)
    await db.commit()
    await db.refresh(scan)
    svc.start(scan.id, session_maker)
    return to_response(scan)


@router.get("", response_model=ScanListResponse)
async def list_scans(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    limit: int = Query(20, ge=1, le=50),
) -> ScanListResponse:
    await _expire_stale(db, current_user.id)
    rows = await db.execute(
        select(PurchaseScan)
        .where(PurchaseScan.user_id == current_user.id)
        .order_by(PurchaseScan.created_at.desc())
        .limit(limit)
    )
    return ScanListResponse(items=[to_response(s) for s in rows.scalars()])


@router.get("/files/{user_id}/{filename}")
async def get_file(
    user_id: UUID,
    filename: str,
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
    expires: str | None = Query(None),
    sig: str | None = Query(None),
) -> FileResponse:
    if not FILENAME_PATTERN.match(filename):
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "INVALID_IMAGE_PATH", "Invalid filename format"
        )
    relative = f"{svc.SCAN_DIR}/{user_id}/{filename}"
    allowed = svc.verify_url(relative, expires, sig) or (
        current_user is not None and current_user.id == user_id
    )
    if not allowed:
        raise CodedHTTPException(status.HTTP_401_UNAUTHORIZED, "ACCESS_DENIED", "Access denied")
    path = svc.absolute(relative)
    if not path.resolve().is_relative_to(svc.absolute(svc.SCAN_DIR).resolve()):
        raise CodedHTTPException(status.HTTP_400_BAD_REQUEST, "INVALID_IMAGE_PATH", "Invalid path")
    if not path.exists():
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "IMAGE_NOT_FOUND", "Image not found")
    return FileResponse(
        path=str(path),
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=3600, must-revalidate"},
    )


@router.get("/{scan_id}", response_model=ScanResponse)
async def get_scan(
    scan_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> ScanResponse:
    await _expire_stale(db, current_user.id)
    return to_response(await _own_scan(db, scan_id, current_user))


@router.delete("/{scan_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_scan(
    scan_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> None:
    scan = await _own_scan(db, scan_id, current_user)
    path = scan.image_path
    await db.delete(scan)
    await db.commit()
    svc.delete_file(path)


class BoughtResponse(BaseModel):
    item_id: UUID


@router.post(
    "/{scan_id}/bought", response_model=BoughtResponse, status_code=status.HTTP_201_CREATED
)
async def bought(
    scan_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> BoughtResponse:
    """I bought it: adds the scanned piece to the wardrobe, already tagged."""
    scan = (
        await db.execute(
            select(PurchaseScan)
            .where(and_(PurchaseScan.id == scan_id, PurchaseScan.user_id == current_user.id))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if scan is None:
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "SCAN_NOT_FOUND", "Scan not found")
    if scan.status != ScanStatus.completed or not scan.tags:
        raise CodedHTTPException(
            status.HTTP_409_CONFLICT, "SCAN_NOT_READY", "This scan hasn't finished"
        )
    if scan.item_id is not None:
        return BoughtResponse(item_id=scan.item_id)

    data = svc.absolute(scan.image_path).read_bytes()
    paths = await ImageService().process_and_store(current_user.id, data, "scan.jpg")
    tags = scan.tags
    item = ClothingItem(
        user_id=current_user.id,
        image_path=paths["image_path"],
        thumbnail_path=paths.get("thumbnail_path"),
        medium_path=paths.get("medium_path"),
        image_hash=paths.get("image_hash"),
        type=tags.get("type") or "unknown",
        subtype=tags.get("subtype"),
        primary_color=tags.get("primary_color"),
        colors=tags.get("colors") or [],
        pattern=tags.get("pattern"),
        material=tags.get("material"),
        style=tags.get("style") or [],
        formality=tags.get("formality"),
        season=tags.get("season") or [],
        tags={
            "colors": tags.get("colors") or [],
            "pattern": tags.get("pattern"),
            "material": tags.get("material"),
            "style": tags.get("style") or [],
            "season": tags.get("season") or [],
            "formality": tags.get("formality"),
            "fit": tags.get("fit"),
        },
        name=(scan.title or None) and scan.title[:100],
        ai_processed=True,
        ai_confidence=tags.get("confidence"),
        ai_description=tags.get("description"),
        status=ItemStatus.ready,
        tagging_status=TaggingStatus.tagged,
        tagged_by=TaggedBy.auto,
        tagged_at=datetime.now(UTC),
        purchase_date=datetime.now(UTC).date(),
    )
    db.add(item)
    await db.flush()
    scan.item_id = item.id
    await db.commit()
    return BoughtResponse(item_id=item.id)
