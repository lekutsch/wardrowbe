"""Virtual try-on API: see app/services/tryon_service.py."""

import logging
import re
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import and_, func, select

from app.config import get_settings
from app.database import DbSession, async_session_maker
from app.models.item import ClothingItem
from app.models.scan import PurchaseScan, ScanStatus
from app.models.tryon import TryOn, TryOnCategory, TryOnProfile, TryOnStatus
from app.models.user import User
from app.services import scan_service
from app.services import tryon_service as svc
from app.services.image_service import ImageService
from app.services.outfit_groups import get_group
from app.utils.auth import get_current_user, get_current_user_optional
from app.utils.errors import CodedHTTPException, http_error
from app.utils.signed_urls import sign_image_url
from app.utils.uploads import read_upload_within_limit

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/try-on", tags=["Try-On"])

FILENAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+\.jpg$")
MAX_PAGE = 100

# Tests swap this to run generation inline against their own database.
session_maker = async_session_maker


class TryOnConfig(BaseModel):
    enabled: bool
    daily_limit: int
    used_today: int
    profile_photo_url: str | None
    profile_photo_category: str | None


class TryOnGarment(BaseModel):
    item_id: UUID | None = None
    type: str | None = None
    name: str | None = None
    label: str
    image_url: str | None = None


class TryOnResponse(BaseModel):
    id: UUID
    status: str
    category: str
    person_image_url: str | None
    result_image_url: str | None
    garments: list[TryOnGarment]
    skipped: list[TryOnGarment]
    outfit_id: UUID | None
    # Set when the try-on dresses a piece scanned in "Should I buy this?".
    scan_id: UUID | None = None
    # Whether shoes and accessories were dressed ("Include shoes and accessories"), so a retry
    # starts with the same switch setting.
    include_extras: bool
    model: str | None
    error: str | None
    duration_ms: int | None
    created_at: datetime
    completed_at: datetime | None


class TryOnList(BaseModel):
    items: list[TryOnResponse]
    total: int


def _garment_view(entry: dict) -> TryOnGarment:
    return TryOnGarment(
        item_id=entry.get("item_id"),
        type=entry.get("type"),
        name=entry.get("name"),
        label=entry.get("label") or entry.get("name") or entry.get("type") or "garment",
        image_url=None,
    )


async def _to_response(db, tryon: TryOn) -> TryOnResponse:
    garments = [_garment_view(g) for g in tryon.garments if not g.get("skipped")]
    skipped = [_garment_view(g) for g in tryon.garments if g.get("skipped")]

    # Wardrobe thumbnails for the pieces that still exist; an uploaded garment has its own file.
    ids = [g.item_id for g in garments + skipped if g.item_id]
    thumbs: dict[UUID, str] = {}
    if ids:
        rows = await db.execute(
            select(ClothingItem.id, ClothingItem.thumbnail_path, ClothingItem.image_path).where(
                and_(ClothingItem.id.in_(ids), ClothingItem.user_id == tryon.user_id)
            )
        )
        thumbs = {row.id: sign_image_url(row.thumbnail_path or row.image_path) for row in rows}
    for g in garments + skipped:
        if g.item_id:
            g.image_url = thumbs.get(g.item_id)
    own = next((g for g in garments if not g.item_id), None)
    if tryon.garment_image_path and own is not None:
        own.image_url = svc.signed_url(tryon.garment_image_path)
    scan_id = next((g.get("scan_id") for g in tryon.garments if g.get("scan_id")), None)

    return TryOnResponse(
        id=tryon.id,
        status=tryon.status,
        category=tryon.category,
        person_image_url=svc.signed_url(tryon.person_image_path),
        result_image_url=svc.signed_url(tryon.result_image_path),
        garments=garments,
        skipped=skipped,
        outfit_id=tryon.outfit_id,
        scan_id=scan_id,
        include_extras=svc.dressed_extras(tryon.garments),
        model=tryon.model,
        error=tryon.error,
        duration_ms=tryon.duration_ms,
        created_at=tryon.created_at,
        completed_at=tryon.completed_at,
    )


async def _read_photo(upload: UploadFile) -> bytes:
    try:
        data = await read_upload_within_limit(upload, get_settings().max_upload_size_mb)
    except Exception as e:
        raise http_error(status.HTTP_413_CONTENT_TOO_LARGE, e, "IMAGE_TOO_LARGE") from e
    if not data:
        raise CodedHTTPException(status.HTTP_400_BAD_REQUEST, "INVALID_IMAGE", "Empty file")
    return data


def _store(user: User, data: bytes, filename: str | None, kind: str) -> str:
    try:
        return svc.store_upload(user.id, data, filename or "photo.jpg", kind)
    except Exception as e:
        raise http_error(status.HTTP_400_BAD_REQUEST, e, "INVALID_IMAGE") from e


async def _set_profile_photo(db, user: User, relative: str | None, category: str | None) -> None:
    """Replaces (or with None removes) the saved try-on photo, deleting the old file."""
    profile = await db.get(TryOnProfile, user.id)
    old = profile.photo_path if profile else None
    if relative is None:
        if profile is not None:
            await db.delete(profile)
    elif profile is None:
        db.add(TryOnProfile(user_id=user.id, photo_path=relative, category=category))
    else:
        profile.photo_path = relative
        profile.category = category
    await db.flush()
    if old != relative:
        svc.delete_files(old)


async def _owned(db, user: User, tryon_id: UUID) -> TryOn:
    tryon = await db.scalar(
        select(TryOn).where(and_(TryOn.id == tryon_id, TryOn.user_id == user.id))
    )
    if tryon is None:
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "TRYON_NOT_FOUND", "Try-on not found")
    return tryon


@router.get("/config", response_model=TryOnConfig)
async def get_config(
    db: DbSession, current_user: Annotated[User, Depends(get_current_user)]
) -> TryOnConfig:
    profile = await db.get(TryOnProfile, current_user.id)
    return TryOnConfig(
        enabled=svc.is_enabled(),
        daily_limit=get_settings().tryon_daily_limit,
        used_today=await svc.used_last_24h(db, current_user.id),
        profile_photo_url=svc.signed_url(profile.photo_path if profile else None),
        profile_photo_category=profile.category if profile else None,
    )


@router.put("/profile-photo", response_model=TryOnConfig)
async def save_profile_photo(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    photo: UploadFile = File(...),
    category: TryOnCategory = Form(TryOnCategory.full_body),
) -> TryOnConfig:
    """Saves the person photo that pre-fills every try-on."""
    relative = _store(current_user, await _read_photo(photo), photo.filename, "profile")
    await _set_profile_photo(db, current_user, relative, category)
    return await get_config(db, current_user)


@router.delete("/profile-photo", status_code=status.HTTP_204_NO_CONTENT)
async def delete_profile_photo(
    db: DbSession, current_user: Annotated[User, Depends(get_current_user)]
) -> None:
    await _set_profile_photo(db, current_user, None, None)


@router.post("", response_model=TryOnResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_try_on(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    category: TryOnCategory | None = Form(None),
    item_id: UUID | None = Form(None),
    item_ids: Annotated[list[UUID] | None, Form()] = None,
    outfit_id: UUID | None = Form(None),
    scan_id: UUID | None = Form(None),
    garment_label: str | None = Form(None, max_length=100),
    save_as_profile_photo: bool = Form(False),
    include_extras: bool = Form(False),
    person_photo: UploadFile | None = File(None),
    garment_photo: UploadFile | None = File(None),
) -> TryOnResponse:
    """Starts a try-on of wardrobe pieces (item_id/item_ids), a whole outfit, an uploaded photo,
    or a piece scanned in "Should I buy this?" (scan_id), optionally with wardrobe pieces to wear
    it with (item_ids).

    The person photo is the upload if given, otherwise the saved try-on photo. Wardrobe pieces and
    outfits go through the same selection (svc.tryable_items): shoes, socks, tights, ties and
    accessories are only dressed with include_extras, whichever way the pieces were chosen, and
    the category follows from the pieces. Only an uploaded photo uses the category given.
    """
    wardrobe_ids = list(dict.fromkeys([*([item_id] if item_id else []), *(item_ids or [])]))
    sources = sum(
        x
        for x in (
            bool(wardrobe_ids) and scan_id is None,
            outfit_id is not None,
            garment_photo is not None,
            scan_id is not None,
        )
    )
    if sources != 1:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST,
            "TRYON_ONE_GARMENT_SOURCE",
            "Choose one wardrobe item, one outfit or one garment photo",
        )
    profile = await db.get(TryOnProfile, current_user.id)
    if person_photo is None and profile is None:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "TRYON_PERSON_PHOTO_REQUIRED", "Add a photo of yourself"
        )
    try:
        await svc.check_can_start(db, current_user)
    except svc.TryOnDisabledError as e:
        raise http_error(status.HTTP_503_SERVICE_UNAVAILABLE, e, "TRYON_DISABLED") from e
    except (svc.TryOnBusyError, svc.TryOnLimitError) as e:
        raise http_error(status.HTTP_429_TOO_MANY_REQUESTS, e, "TRYON_DAILY_LIMIT") from e

    garments: list[dict] = []
    item_ids_used: list[str] = []
    skipped_ids: list[str] = []
    garment_path: str | None = None
    scan: PurchaseScan | None = None
    if scan_id is not None:
        scan = await db.scalar(
            select(PurchaseScan).where(
                PurchaseScan.id == scan_id, PurchaseScan.user_id == current_user.id
            )
        )
        if scan is None:
            raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "SCAN_NOT_FOUND", "Scan not found")
        if scan.status != ScanStatus.completed or not scan.tags:
            raise CodedHTTPException(
                status.HTTP_409_CONFLICT, "SCAN_NOT_READY", "This scan hasn't finished"
            )
        scan_file = scan_service.absolute(scan.image_path)
        if not scan_file.exists():
            raise CodedHTTPException(
                status.HTTP_404_NOT_FOUND, "IMAGE_NOT_FOUND", "Image not found"
            )

    if scan is not None:
        items = []
        if wardrobe_ids:
            if len(wardrobe_ids) > svc.MAX_PICKED_ITEMS:
                raise CodedHTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    "TRYON_TOO_MANY_PIECES",
                    f"Choose at most {svc.MAX_PICKED_ITEMS} pieces",
                )
            rows = await db.execute(
                select(ClothingItem).where(
                    and_(
                        ClothingItem.id.in_(wardrobe_ids),
                        ClothingItem.user_id == current_user.id,
                    )
                )
            )
            by_id = {i.id: i for i in rows.scalars()}
            if len(by_id) != len(wardrobe_ids):
                raise CodedHTTPException(
                    status.HTTP_404_NOT_FOUND, "ITEM_NOT_FOUND", "Item not found"
                )
            items = [by_id[i] for i in wardrobe_ids]
        tags = scan.tags or {}
        # Stands in for the scanned piece in the layering rules; never saved.
        piece = ClothingItem(
            id=scan.id,
            type=tags.get("type") or "top",
            primary_color=tags.get("primary_color"),
            name=scan.title,
        )
        wearable, skipped = svc.tryable_items(items, include_extras, always=[piece])
        category = svc.category_for_items(wearable)
        garment_path = svc.store_upload(
            current_user.id, scan_file.read_bytes(), "scan.jpg", "garment"
        )
        item_ids_used = [str(i.id) for i in wearable if i is not piece]
        skipped_ids = [str(i.id) for i in skipped]
        garments = [
            (
                {
                    "label": svc.garment_label(piece),
                    "type": piece.type,
                    "name": scan.title,
                    "scan_id": str(scan.id),
                }
                if i is piece
                else _garment_entry(i)
            )
            for i in wearable
        ] + [{**_garment_entry(i), "skipped": True} for i in skipped]
    elif outfit_id is not None or wardrobe_ids:
        if outfit_id is not None:
            items = await svc.load_outfit_items(db, current_user.id, outfit_id)
            if items is None:
                raise CodedHTTPException(
                    status.HTTP_404_NOT_FOUND, "OUTFIT_NOT_FOUND", "Outfit not found"
                )
        else:
            if len(wardrobe_ids) > svc.MAX_PICKED_ITEMS:
                raise CodedHTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    "TRYON_TOO_MANY_PIECES",
                    f"Choose at most {svc.MAX_PICKED_ITEMS} pieces",
                )
            rows = await db.execute(
                select(ClothingItem).where(
                    and_(
                        ClothingItem.id.in_(wardrobe_ids),
                        ClothingItem.user_id == current_user.id,
                    )
                )
            )
            by_id = {i.id: i for i in rows.scalars()}
            if len(by_id) != len(wardrobe_ids):
                raise CodedHTTPException(
                    status.HTTP_404_NOT_FOUND, "ITEM_NOT_FOUND", "Item not found"
                )
            items = [by_id[i] for i in wardrobe_ids]
        wearable, skipped = svc.tryable_items(items, include_extras)
        if not wearable:
            raise CodedHTTPException(
                status.HTTP_400_BAD_REQUEST,
                "TRYON_NOTHING_TO_WEAR",
                "None of these pieces can be tried on without shoes and accessories",
            )
        images = ImageService()
        # A piece whose photo is gone is left out while generating; nothing left is an error.
        if not any(images.get_image_path(i.image_path).exists() for i in wearable):
            raise CodedHTTPException(
                status.HTTP_404_NOT_FOUND, "IMAGE_NOT_FOUND", "Image not found"
            )
        category = svc.category_for_items(wearable)
        item_ids_used = [str(i.id) for i in wearable]
        skipped_ids = [str(i.id) for i in skipped]
        garments = [_garment_entry(i) for i in wearable] + [
            {**_garment_entry(i), "skipped": True} for i in skipped
        ]
    else:
        assert garment_photo is not None
        garment_path = _store(
            current_user, await _read_photo(garment_photo), garment_photo.filename, "garment"
        )
        category = category or TryOnCategory.upper_body
        label = (garment_label or "").strip() or "garment"
        garments = [{"label": label, "name": garment_label}]

    if person_photo is not None:
        person_path = _store(
            current_user, await _read_photo(person_photo), person_photo.filename, "person"
        )
        if save_as_profile_photo:
            await _set_profile_photo(
                db, current_user, svc.copy_file(current_user.id, person_path, "profile"), category
            )
    else:
        # Each try-on keeps its own copy, so replacing the saved photo never changes old results.
        person_path = svc.copy_file(current_user.id, profile.photo_path, "person")

    tryon = TryOn(
        user_id=current_user.id,
        status=TryOnStatus.pending,
        category=category,
        person_image_path=person_path,
        garment_image_path=garment_path,
        outfit_id=outfit_id,
        item_ids=item_ids_used,
        skipped_item_ids=skipped_ids,
        garments=garments,
    )
    db.add(tryon)
    await db.commit()
    await db.refresh(tryon)
    svc.start(tryon.id, session_maker)
    return await _to_response(db, tryon)


def _garment_entry(item: ClothingItem) -> dict:
    return {
        "item_id": str(item.id),
        "type": item.type,
        "name": item.name,
        "label": svc.garment_label(item),
    }


@router.get("", response_model=TryOnList)
async def list_try_ons(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    outfit_id: UUID | None = Query(None),
    same_items: bool = Query(
        False,
        description="With outfit_id: also try-ons of the outfit's other records with the same "
        "items (its AI suggestion, lookbook copy and worn days), as the outfit list groups them",
    ),
    scan_id: UUID | None = Query(None, description="Only try-ons of this scanned piece"),
    limit: int = Query(30, ge=1, le=MAX_PAGE),
    offset: int = Query(0, ge=0),
) -> TryOnList:
    await svc.expire_stale(db, current_user.id)
    where = [TryOn.user_id == current_user.id]
    if scan_id is not None:
        where.append(TryOn.garments.contains([{"scan_id": str(scan_id)}]))
    if outfit_id is not None:
        group = await get_group(db, current_user.id, outfit_id) if same_items else None
        if group is not None:
            where.append(TryOn.outfit_id.in_(group.member_ids))
        else:
            where.append(TryOn.outfit_id == outfit_id)
    total = await db.scalar(select(func.count()).select_from(TryOn).where(and_(*where)))
    rows = await db.execute(
        select(TryOn)
        .where(and_(*where))
        .order_by(TryOn.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return TryOnList(
        items=[await _to_response(db, t) for t in rows.scalars()], total=int(total or 0)
    )


@router.get("/{tryon_id}", response_model=TryOnResponse)
async def get_try_on(
    tryon_id: UUID, db: DbSession, current_user: Annotated[User, Depends(get_current_user)]
) -> TryOnResponse:
    await svc.expire_stale(db, current_user.id)
    return await _to_response(db, await _owned(db, current_user, tryon_id))


@router.delete("/{tryon_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_try_on(
    tryon_id: UUID, db: DbSession, current_user: Annotated[User, Depends(get_current_user)]
) -> None:
    tryon = await _owned(db, current_user, tryon_id)
    paths = (tryon.person_image_path, tryon.garment_image_path, tryon.result_image_path)
    await db.delete(tryon)
    await db.flush()
    svc.delete_files(*paths)


@router.get("/files/{user_id}/{filename}")
async def get_file(
    user_id: UUID,
    filename: str,
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
    expires: str | None = Query(None),
    sig: str | None = Query(None),
    download: bool = Query(False),
) -> FileResponse:
    """Serves a try-on photo to its owner only: no family access, unlike /images."""
    if not FILENAME_PATTERN.match(filename):
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "INVALID_IMAGE_PATH", "Invalid filename format"
        )
    relative = f"{svc.TRYON_DIR}/{user_id}/{filename}"
    allowed = svc.verify_url(relative, expires, sig) or (
        current_user is not None and current_user.id == user_id
    )
    if not allowed:
        raise CodedHTTPException(status.HTTP_401_UNAUTHORIZED, "ACCESS_DENIED", "Access denied")
    path = svc.absolute(relative)
    if not path.resolve().is_relative_to(svc.absolute(svc.TRYON_DIR).resolve()):
        raise CodedHTTPException(status.HTTP_400_BAD_REQUEST, "INVALID_IMAGE_PATH", "Invalid path")
    if not path.exists():
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "IMAGE_NOT_FOUND", "Image not found")
    return FileResponse(
        path=str(path),
        media_type="image/jpeg",
        filename=f"kleidy-try-on-{filename}" if download else None,
        headers={"Cache-Control": "private, max-age=3600, must-revalidate"},
    )
