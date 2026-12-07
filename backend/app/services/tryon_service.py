"""Virtual try-on: dresses a person photo in a garment or a whole outfit with an image model.

The photos here show a person's face and body, so they live under STORAGE_PATH/tryon/<user_id>/
and are served only to their owner (or through a URL signed for that exact file), never through
the family-visible /images route.
"""

import asyncio
import base64
import hashlib
import hmac
import io
import logging
import shutil
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from PIL import Image, ImageOps
from sqlalchemy import and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem
from app.models.tryon import TryOn, TryOnCategory, TryOnStatus
from app.models.user import User
from app.services.image_service import ImageService
from app.utils.errors import Coded
from app.utils.garment_vocabulary import ITEM_ROLE

logger = logging.getLogger(__name__)

TRYON_DIR = "tryon"
PERSON_MAX_SIDE = 1536
GARMENT_MAX_SIDE = 1024
MAX_ACTIVE_PER_USER = 2
URL_EXPIRY_SECONDS = 3600

# Layering order for a whole outfit: what goes on first comes first. By default shoes, socks,
# tights, ties and accessories are skipped, as in Wardrowbe Cloud: image models dress the torso and
# legs reliably, but small pieces (a watch, a belt) come out loosely, and shoes only show when the
# feet are in the photo, because the result keeps the photo's framing for the before/after slider.
ROLE_LAYER_ORDER = {
    "bottom": 0,
    "full_body": 1,
    "suit": 1,
    "base_top": 2,
    "mid_layer": 3,
    "outer_layer": 4,
}
# Added when the user asks for the complete look anyway ("include shoes and accessories").
EXTRA_LAYER_ORDER = {
    "legwear": -2,
    "socks": -1,
    "neckwear": 2.5,
    "footwear": 5,
    "accessory": 6,
}
EXTRA_ROLES = frozenset(EXTRA_LAYER_ORDER)
# Nano Banana 2 keeps up to 14 objects faithful; the person photo is one more input.
MAX_GARMENTS = 10
# Pieces someone can pick by hand on the Try-On tab; past MAX_GARMENTS the rest is skipped as
# for an outfit.
MAX_PICKED_ITEMS = 20
SUPPORTED_ASPECT_RATIOS = {
    "1:1": 1.0,
    "2:3": 2 / 3,
    "3:2": 3 / 2,
    "3:4": 3 / 4,
    "4:3": 4 / 3,
    "4:5": 4 / 5,
    "5:4": 5 / 4,
    "9:16": 9 / 16,
    "16:9": 16 / 9,
}
CATEGORY_REGION = {
    TryOnCategory.upper_body: "upper-body clothing (tops, shirts, sweaters, jackets)",
    TryOnCategory.lower_body: "lower-body clothing (trousers, jeans, skirts, shorts)",
    TryOnCategory.full_body: "clothing",
}


class TryOnDisabledError(Coded, RuntimeError):
    code = "TRYON_DISABLED"


class TryOnLimitError(Coded, RuntimeError):
    code = "TRYON_DAILY_LIMIT"


class TryOnBusyError(Coded, RuntimeError):
    code = "TRYON_BUSY"


class TryOnNothingToWearError(Coded, ValueError):
    code = "TRYON_NOTHING_TO_WEAR"


class TryOnGenerationError(Coded, RuntimeError):
    code = "TRYON_GENERATION_FAILED"


@dataclass
class GarmentInput:
    # None for a piece the user doesn't own yet (an "Ask AI" inspo picture): the image model
    # draws it from the label alone.
    path: Path | None
    label: str
    role: str | None = None


# --------------------------------------------------------------------------- files and URLs


def _storage() -> Path:
    return Path(get_settings().storage_path)


def user_dir(user_id: uuid.UUID) -> Path:
    path = _storage() / TRYON_DIR / str(user_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def absolute(relative_path: str) -> Path:
    return _storage() / relative_path


def _new_relative_path(user_id: uuid.UUID, kind: str) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    return f"{TRYON_DIR}/{user_id}/{kind}_{stamp}_{uuid.uuid4().hex[:10]}.jpg"


def _encode_jpeg(image: Image.Image, max_side: int, quality: int = 90) -> bytes:
    image = ImageOps.exif_transpose(image)
    if image.mode != "RGB":
        background = Image.new("RGB", image.size, (255, 255, 255))
        rgba = image.convert("RGBA")
        background.paste(rgba, mask=rgba.split()[-1])
        image = background
    image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=quality, optimize=True)
    return out.getvalue()


def store_upload(user_id: uuid.UUID, data: bytes, filename: str, kind: str) -> str:
    """Validates an uploaded photo, normalises it to a JPEG and returns its relative path."""
    ext = Path(filename or "photo.jpg").suffix.lower() or ".jpg"
    image = ImageService()._open_bounded(data, ext)
    try:
        jpeg = _encode_jpeg(image, PERSON_MAX_SIDE)
    finally:
        image.close()
    relative = _new_relative_path(user_id, kind)
    user_dir(user_id)
    absolute(relative).write_bytes(jpeg)
    return relative


def copy_file(user_id: uuid.UUID, relative_source: str, kind: str) -> str:
    relative = _new_relative_path(user_id, kind)
    user_dir(user_id)
    shutil.copyfile(absolute(relative_source), absolute(relative))
    return relative


def delete_files(*relative_paths: str | None) -> None:
    root = (_storage() / TRYON_DIR).resolve()
    for relative in relative_paths:
        if not relative:
            continue
        path = absolute(relative).resolve()
        # Only ever delete inside tryon/, whatever a row says.
        if path.is_relative_to(root):
            path.unlink(missing_ok=True)


def _signing_key() -> bytes:
    return hmac.new(
        get_settings().secret_key.encode(), b"tryon-url-signing", hashlib.sha256
    ).digest()


def _signature(relative_path: str, expires: int) -> str:
    message = f"{relative_path}:{expires}".encode()
    return hmac.new(_signing_key(), message, hashlib.sha256).hexdigest()[:32]


def signed_url(relative_path: str | None) -> str | None:
    """A URL for <img> tags, valid for an hour and only for this one file."""
    if not relative_path:
        return None
    expires = int(time.time()) + URL_EXPIRY_SECONDS
    # relative_path is tryon/<user_id>/<file>; the route is /try-on/files/<user_id>/<file>.
    tail = relative_path.removeprefix(f"{TRYON_DIR}/")
    return f"/api/v1/try-on/files/{tail}?expires={expires}&sig={_signature(relative_path, expires)}"


def verify_url(relative_path: str, expires: str | None, signature: str | None) -> bool:
    if not expires or not signature:
        return False
    try:
        expiry = int(expires)
    except ValueError:
        return False
    if time.time() > expiry:
        return False
    return hmac.compare_digest(signature, _signature(relative_path, expiry))


# --------------------------------------------------------------------------- outfit selection


def tryable_items(
    items: list[ClothingItem], include_extras: bool = False, always: list[ClothingItem] = ()
) -> tuple[list[ClothingItem], list[ClothingItem]]:
    """Splits an outfit into the pieces an image model can dress (in layering order) and the rest.

    With include_extras, shoes, socks, tights, ties and accessories are dressed too. Clothing
    always comes first, so a very large outfit drops accessories past MAX_GARMENTS, never a top.
    `always` pieces are dressed whatever they are (the piece scanned before buying: the person
    asked to see exactly that one) and take their place in the layering order.
    """
    order = {**ROLE_LAYER_ORDER, **EXTRA_LAYER_ORDER} if include_extras else ROLE_LAYER_ORDER
    always = list(always)
    cap = MAX_GARMENTS - len(always)
    wearable = [i for i in items if ITEM_ROLE.get(i.type) in order]
    skipped = [i for i in items if ITEM_ROLE.get(i.type) not in order]
    if len(wearable) > cap:
        by_priority = sorted(
            wearable, key=lambda i: ITEM_ROLE[i.type] in EXTRA_ROLES
        )  # stable: clothing first, then extras in outfit order
        keep = {i.id for i in by_priority[:cap]}
        skipped += [i for i in wearable if i.id not in keep]
        wearable = [i for i in wearable if i.id in keep]
    every_layer = {**ROLE_LAYER_ORDER, **EXTRA_LAYER_ORDER}
    wearable = [*wearable, *always]
    wearable.sort(
        key=lambda i: every_layer.get(ITEM_ROLE.get(i.type), ROLE_LAYER_ORDER["base_top"])
    )
    return wearable, skipped


def dressed_extras(garments: list[dict]) -> bool:
    """Whether a try-on dressed shoes or accessories, i.e. ran with include_extras."""
    return any(
        not g.get("skipped") and ITEM_ROLE.get(g.get("type") or "") in EXTRA_ROLES
        for g in garments or []
    )


def category_for_items(items: list[ClothingItem]) -> TryOnCategory:
    return category_for_roles(ITEM_ROLE.get(i.type) for i in items)


def category_for_roles(item_roles) -> TryOnCategory:
    roles = set(item_roles) - EXTRA_ROLES
    if not roles:
        # Only shoes and accessories: they can sit anywhere on the body.
        return TryOnCategory.full_body
    if roles & {"full_body", "suit"} or (
        roles & {"bottom"} and roles & {"base_top", "mid_layer", "outer_layer"}
    ):
        return TryOnCategory.full_body
    if roles <= {"bottom"}:
        return TryOnCategory.lower_body
    return TryOnCategory.upper_body


def garment_label(item: ClothingItem) -> str:
    parts = [item.primary_color, item.type.replace("-", " ")]
    label = " ".join(p for p in parts if p)
    return f"{label} ({item.name})" if item.name else label


async def load_outfit_items(db: AsyncSession, user_id: uuid.UUID, outfit_id: uuid.UUID):
    outfit = await db.scalar(
        select(Outfit).where(and_(Outfit.id == outfit_id, Outfit.user_id == user_id))
    )
    if outfit is None:
        return None
    rows = await db.execute(
        select(ClothingItem)
        .join(OutfitItem, OutfitItem.item_id == ClothingItem.id)
        .where(OutfitItem.outfit_id == outfit_id)
        .order_by(OutfitItem.position)
    )
    return list(rows.scalars())


# --------------------------------------------------------------------------- limits


async def used_last_24h(db: AsyncSession, user_id: uuid.UUID) -> int:
    since = datetime.now(UTC) - timedelta(hours=24)
    return int(
        await db.scalar(
            select(func.count())
            .select_from(TryOn)
            .where(
                and_(
                    TryOn.user_id == user_id,
                    TryOn.created_at >= since,
                    TryOn.status != TryOnStatus.failed,
                )
            )
        )
        or 0
    )


def models() -> list[str]:
    return [m.strip() for m in get_settings().ai_tryon_model.split(",") if m.strip()]


def is_enabled() -> bool:
    settings = get_settings()
    return bool(models()) and bool(settings.ai_base_url) and settings.ai_internal_enabled


async def check_can_start(db: AsyncSession, user: User) -> None:
    if not is_enabled():
        raise TryOnDisabledError("Virtual try-on is not set up on this server")
    await expire_stale(db, user.id)
    active = await db.scalar(
        select(func.count())
        .select_from(TryOn)
        .where(
            and_(
                TryOn.user_id == user.id,
                TryOn.status.in_([TryOnStatus.pending, TryOnStatus.processing]),
            )
        )
    )
    if (active or 0) >= MAX_ACTIVE_PER_USER:
        raise TryOnBusyError("Wait until your current try-ons are finished")
    limit = get_settings().tryon_daily_limit
    if await used_last_24h(db, user.id) >= limit:
        raise TryOnLimitError(f"Daily try-on limit of {limit} reached", limit=limit)


def stale_after() -> timedelta:
    # Every model may use its full timeout, plus time to queue and save.
    return timedelta(seconds=get_settings().tryon_timeout * max(1, len(models())) + 120)


async def expire_stale(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Fails try-ons whose generation died with the server (a restart or an update)."""
    cutoff = datetime.now(UTC) - stale_after()
    await db.execute(
        update(TryOn)
        .where(
            and_(
                TryOn.user_id == user_id,
                TryOn.status.in_([TryOnStatus.pending, TryOnStatus.processing]),
                TryOn.created_at < cutoff,
            )
        )
        .values(status=TryOnStatus.failed, error="Interrupted. Please try again.")
    )
    await db.flush()


# --------------------------------------------------------------------------- generation


def build_prompt(category: str, garments: list[GarmentInput]) -> str:
    region = CATEGORY_REGION.get(TryOnCategory(category), "clothing")
    if len(garments) == 1:
        wear = f"the garment shown in image 2 ({garments[0].label})"
    else:
        listed = "; ".join(f"image {n + 2}: {g.label}" for n, g in enumerate(garments))
        wear = (
            "all the garments shown in images 2 to "
            f"{len(garments) + 1}, layered in this order from inside to outside ({listed})"
        )
    extras = any(g.role in EXTRA_ROLES for g in garments)
    if extras:
        replace = (
            f"Replace their {region} with the clothing shown, put the shoes on their feet and "
            "add each accessory where it is normally worn or carried (a bag in the hand or on "
            "the shoulder, a watch on the wrist, a hat on the head, a belt at the waist, a "
            "scarf or tie at the neck); keep any other clothing they wear unchanged. "
            "If a piece would be outside the frame, for example shoes when the feet are not in "
            "the photo, leave it out rather than change the framing. "
        )
    else:
        replace = (
            f"Replace only their {region} with the garment"
            f"{'s' if len(garments) > 1 else ''}; keep any other clothing they wear unchanged. "
        )
    return (
        "Virtual try-on. Image 1 is a photo of a real person. "
        f"Create a photorealistic photo of exactly this person wearing {wear}. "
        f"{replace}"
        "Keep the same face, identity, skin tone, hair, body shape, pose, hands, background, "
        "lighting, camera angle and framing as image 1. "
        "Reproduce each garment faithfully: its exact colour, pattern, fabric, texture, cut, "
        "length, buttons, zips, prints and logos, fitted naturally to the body with realistic "
        "folds and shadows. Do not add other people, text, borders or watermarks."
    )


def aspect_ratio_for(width: int, height: int) -> str:
    ratio = width / height if height else 1.0
    return min(SUPPORTED_ASPECT_RATIOS, key=lambda k: abs(SUPPORTED_ASPECT_RATIOS[k] - ratio))


def _data_url(path: Path, max_side: int) -> str:
    with Image.open(path) as image:
        jpeg = _encode_jpeg(image, max_side)
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()


def _provider_error(response: httpx.Response) -> str:
    try:
        body = response.json()
        error = body.get("error") if isinstance(body, dict) else None
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])[:300]
    except ValueError:
        pass
    return f"HTTP {response.status_code}"


async def _image_from_response(client: httpx.AsyncClient, body: dict) -> bytes:
    data = body.get("data") if isinstance(body, dict) else None
    if not data:
        raise TryOnGenerationError("The image model returned no image")
    first = data[0]
    if first.get("b64_json"):
        return base64.b64decode(first["b64_json"])
    url = first.get("url")
    if isinstance(url, str) and url.startswith("data:"):
        return base64.b64decode(url.split(",", 1)[1])
    if isinstance(url, str) and url.startswith("https://"):
        download = await client.get(url)
        download.raise_for_status()
        return download.content
    raise TryOnGenerationError("The image model returned no image")


def build_inspo_prompt(category: str, garments: list[GarmentInput]) -> str:
    """Dresses the person in owned pieces (with photos) plus new pieces described in words.

    Only pieces with a photo are numbered as images, in the order generate_image sends them.
    """
    region = CATEGORY_REGION.get(TryOnCategory(category), "clothing")
    lines = []
    image_number = 2
    for g in garments:
        if g.path is not None:
            lines.append(f"- {g.label}: exactly the garment in image {image_number}")
            image_number += 1
        else:
            lines.append(
                f"- {g.label}: a NEW piece with no photo; design it from this description so it "
                "looks like a real, well-made product"
            )
    extras = any(g.role in EXTRA_ROLES for g in garments)
    extra_rule = (
        "Put shoes on the feet and each accessory where it is normally worn or carried. If a "
        "piece would be outside the frame, leave it out rather than change the framing. "
        if extras
        else ""
    )
    return (
        "Fashion inspiration picture. Image 1 is a photo of a real person. "
        "Create a photorealistic photo of exactly this person wearing this complete outfit, "
        "layered from inside to outside:\n"
        + "\n".join(lines)
        + f"\nReplace their {region} with this outfit; keep any other clothing they wear "
        "unchanged. "
        f"{extra_rule}"
        "Keep the same face, identity, skin tone, hair, body shape, pose, hands, background, "
        "lighting, camera angle and framing as image 1. "
        "Reproduce each photographed garment faithfully: its exact colour, pattern, fabric, "
        "texture, cut, length, buttons, zips, prints and logos. Fit everything naturally to the "
        "body with realistic folds and shadows. Do not add other people, text, borders or "
        "watermarks."
    )


async def generate_image(
    person: Path, garments: list[GarmentInput], category: str, prompt: str | None = None
) -> tuple[bytes, str]:
    """Calls the configured image models in order and returns (JPEG bytes, model id).

    Garments without a photo (path None) are left out of the image references; pass a prompt
    that describes them (build_inspo_prompt).
    """
    settings = get_settings()
    with Image.open(person) as image:
        aspect = aspect_ratio_for(*image.size)
    payload_base = {
        "prompt": prompt or build_prompt(category, garments),
        "n": 1,
        "aspect_ratio": aspect,
        "input_references": [
            {"type": "image_url", "image_url": {"url": _data_url(person, PERSON_MAX_SIDE)}},
            *(
                {"type": "image_url", "image_url": {"url": _data_url(g.path, GARMENT_MAX_SIDE)}}
                for g in garments
                if g.path is not None
            ),
        ],
    }
    headers = {"Content-Type": "application/json"}
    if settings.ai_api_key:
        headers["Authorization"] = f"Bearer {settings.ai_api_key}"
    url = settings.ai_base_url.rstrip("/") + "/images"

    errors: list[str] = []
    async with httpx.AsyncClient(timeout=settings.tryon_timeout) as client:
        for model in models():
            try:
                response = await client.post(
                    url, json={**payload_base, "model": model}, headers=headers
                )
                if response.status_code >= 400:
                    errors.append(f"{model}: {_provider_error(response)}")
                    continue
                raw = await _image_from_response(client, response.json())
                with Image.open(io.BytesIO(raw)) as result:
                    result.load()
                    return _encode_jpeg(result, 2048, quality=92), model
            except (httpx.HTTPError, ValueError, OSError, TryOnGenerationError) as e:
                errors.append(f"{model}: {e}"[:300])
    logger.warning("Try-on generation failed: %s", " | ".join(errors))
    raise TryOnGenerationError(errors[-1] if errors else "No image model configured")


async def run(tryon_id: uuid.UUID, session_maker) -> None:
    """Generates one try-on. Runs as a background task, with its own database session."""
    started = time.monotonic()
    async with session_maker() as db:
        tryon = await db.get(TryOn, tryon_id)
        if tryon is None or tryon.status != TryOnStatus.pending:
            return
        tryon.status = TryOnStatus.processing
        await db.commit()

        try:
            garments = await _garment_inputs(db, tryon)
            if not garments:
                raise TryOnNothingToWearError("None of the garments can be tried on")
            jpeg, model = await generate_image(
                absolute(tryon.person_image_path), garments, tryon.category
            )
            relative = _new_relative_path(tryon.user_id, "result")
            user_dir(tryon.user_id)
            absolute(relative).write_bytes(jpeg)
            # The try-on may have been deleted while it was generating.
            current = await db.scalar(
                select(TryOn.status)
                .where(TryOn.id == tryon_id)
                .execution_options(populate_existing=True)
            )
            if current != TryOnStatus.processing:
                delete_files(relative)
                return
            tryon.result_image_path = relative
            tryon.model = model
            tryon.status = TryOnStatus.completed
        except Exception as e:  # noqa: BLE001 - every failure must end the try-on
            logger.exception("Try-on %s failed", tryon_id)
            await db.rollback()
            tryon = await db.get(TryOn, tryon_id)
            if tryon is None:
                return
            tryon.status = TryOnStatus.failed
            tryon.error = str(e)[:500] or e.__class__.__name__
        tryon.duration_ms = int((time.monotonic() - started) * 1000)
        tryon.completed_at = datetime.now(UTC)
        await db.commit()


async def _garment_inputs(db: AsyncSession, tryon: TryOn) -> list[GarmentInput]:
    """The garment images in dressing order. Wardrobe pieces come from the wardrobe; the one entry
    without an item_id (an uploaded garment, or a scanned piece) is the try-on's own garment file.
    """
    entries = [g for g in tryon.garments or [] if not g.get("skipped")]
    if tryon.garment_image_path and not any(not g.get("item_id") for g in entries):
        entries = [{"label": "garment"}, *entries]  # very old records kept no garment entry
    ids = [uuid.UUID(g["item_id"]) for g in entries if g.get("item_id")]
    by_id: dict[uuid.UUID, ClothingItem] = {}
    if ids:
        rows = await db.execute(
            select(ClothingItem).where(
                and_(ClothingItem.id.in_(ids), ClothingItem.user_id == tryon.user_id)
            )
        )
        by_id = {item.id: item for item in rows.scalars()}
    images = ImageService()
    inputs = []
    own_garment_used = False
    for entry in entries:
        if entry.get("item_id"):
            item = by_id.get(uuid.UUID(entry["item_id"]))
            if item is None:
                continue
            path = images.get_image_path(item.image_path)
            if path.exists():
                inputs.append(GarmentInput(path, garment_label(item), ITEM_ROLE.get(item.type)))
        elif tryon.garment_image_path and not own_garment_used:
            own_garment_used = True
            inputs.append(
                GarmentInput(
                    absolute(tryon.garment_image_path),
                    entry.get("label") or "garment",
                    ITEM_ROLE.get(entry.get("type") or ""),
                )
            )
    return inputs


# Background tasks are referenced here so the event loop can't garbage-collect them mid-run.
_tasks: set[asyncio.Task] = set()


def start(tryon_id: uuid.UUID, session_maker) -> None:
    task = asyncio.create_task(run(tryon_id, session_maker))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
