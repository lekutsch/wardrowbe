"""Scan before you buy: tag a garment from a shop photo or product link with the vision model,
then compare it with the wardrobe.

The verdict is a suggestion; the decision stays the user's:
- add_more: fewer than two pieces of the wardrobe have finished tagging, nothing to compare to.
- already_own: something owned is the same piece or very close.
- good_fit: makes at least two outfits, and fills a gap or adds something new.
- second_look: everything else.

Comparison and outfit counts are plain rules on type, colour, pattern, material and formality
(see gap_report for the outfit rule), so only the tagging step uses AI.
"""

import asyncio
import hashlib
import hmac
import ipaddress
import logging
import re
import socket
import time
import uuid
from datetime import UTC, datetime
from html import unescape
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from sqlalchemy import select

from app.config import get_settings
from app.models.item import ClothingItem, ItemStatus
from app.models.preference import UserPreference
from app.models.scan import PurchaseScan, ScanStatus
from app.models.user import User
from app.services import gap_report as gap
from app.services.ai_service import AIService, ClothingTags
from app.services.image_service import ImageService
from app.services.tryon_service import _encode_jpeg
from app.utils.errors import Coded
from app.utils.garment_vocabulary import FORMALITY, ITEM_ROLE, canonical_color
from app.utils.preference_defaults import DEFAULT_OCCASION

logger = logging.getLogger(__name__)

SCAN_DIR = "scans"
MAX_SIDE = 1536
URL_EXPIRY_SECONDS = 3600
MAX_MATCHES = 3
MAX_OUTFITS = 3
MIN_READY_ITEMS = 2
MATCH_LABELS = ((0.85, "same"), (0.7, "very_close"), (0.5, "similar"))
MAX_PAGE_BYTES = 2_000_000
MAX_IMAGE_BYTES = 15_000_000
FETCH_TIMEOUT = 15.0
MAX_REDIRECTS = 3
SCAN_TIMEOUT = 150


class ScanLinkError(Coded, ValueError):
    code = "SCAN_LINK_FAILED"


# --------------------------------------------------------------------------- files


def _storage() -> Path:
    return Path(get_settings().storage_path)


def absolute(relative_path: str) -> Path:
    return _storage() / relative_path


def store_image(user_id: uuid.UUID, data: bytes, filename: str) -> str:
    """Validates a photo, normalises it to a JPEG and returns its path relative to storage."""
    ext = Path(filename or "photo.jpg").suffix.lower() or ".jpg"
    image = ImageService()._open_bounded(data, ext)
    try:
        jpeg = _encode_jpeg(image, MAX_SIDE)
    finally:
        image.close()
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    relative = f"{SCAN_DIR}/{user_id}/scan_{stamp}_{uuid.uuid4().hex[:10]}.jpg"
    path = absolute(relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(jpeg)
    return relative


def delete_file(relative_path: str | None) -> None:
    if not relative_path or not relative_path.startswith(f"{SCAN_DIR}/"):
        return
    path = absolute(relative_path)
    if _storage() / SCAN_DIR in path.resolve().parents:
        path.unlink(missing_ok=True)


def _signature(relative_path: str, expires: int) -> str:
    key = hashlib.sha256(get_settings().secret_key.encode() + b"scan-url-signing").digest()
    return hmac.new(key, f"{relative_path}:{expires}".encode(), hashlib.sha256).hexdigest()


def signed_url(relative_path: str | None) -> str | None:
    if not relative_path:
        return None
    expires = int(time.time()) + URL_EXPIRY_SECONDS
    tail = relative_path.removeprefix(f"{SCAN_DIR}/")
    return f"/api/v1/scans/files/{tail}?expires={expires}&sig={_signature(relative_path, expires)}"


def verify_url(relative_path: str, expires: str | None, signature: str | None) -> bool:
    if not expires or not signature:
        return False
    try:
        expiry = int(expires)
    except ValueError:
        return False
    return time.time() <= expiry and hmac.compare_digest(
        signature, _signature(relative_path, expiry)
    )


# --------------------------------------------------------------------------- product links


def _public_host(host: str) -> bool:
    """True only if every address the host resolves to is a public one (no SSRF to the LAN,
    the server itself or cloud metadata endpoints)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    if not infos:
        return False
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global or address.is_multicast:
            return False
    return True


def check_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ScanLinkError("Only http and https links work")
    if parsed.username or parsed.password:
        raise ScanLinkError("Links with a user name or password aren't supported")
    if not _public_host(parsed.hostname):
        raise ScanLinkError("That address can't be reached")
    return parsed.geturl()


async def _get(client: httpx.AsyncClient, url: str, limit: int) -> tuple[httpx.Response, bytes]:
    """GET with redirects followed by hand, so every hop is checked against private networks."""
    for _ in range(MAX_REDIRECTS + 1):
        check_url(url)
        async with client.stream("GET", url) as response:
            if response.is_redirect and response.headers.get("location"):
                url = urljoin(url, response.headers["location"])
                continue
            if response.status_code >= 400:
                raise ScanLinkError(f"The shop answered with HTTP {response.status_code}")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > limit:
                    raise ScanLinkError("That page is too large")
            return response, bytes(body)
    raise ScanLinkError("Too many redirects")


_META = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
_ATTR = re.compile(r"""([a-zA-Z:_-]+)\s*=\s*("([^"]*)"|'([^']*)')""")


def _meta_tags(html: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for tag in _META.findall(html):
        attrs = {m[0].lower(): unescape(m[2] or m[3]) for m in _ATTR.findall(tag)}
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        if key and "content" in attrs and key not in found:
            found[key] = attrs["content"].strip()
    return found


def product_from_html(html: str, page_url: str) -> tuple[str | None, str | None]:
    """The product image and title a shop page advertises for link previews."""
    meta = _meta_tags(html)
    image = meta.get("og:image") or meta.get("og:image:url") or meta.get("twitter:image")
    title = meta.get("og:title") or meta.get("twitter:title")
    return (urljoin(page_url, image) if image else None), (title[:200] if title else None)


async def fetch_product(url: str) -> tuple[bytes, str | None]:
    """Downloads the product photo behind a shop link. Returns (image bytes, product title)."""
    url = check_url(url)
    headers = {"User-Agent": "Mozilla/5.0 (compatible; wardrobe-scan)", "Accept": "*/*"}
    async with httpx.AsyncClient(
        timeout=FETCH_TIMEOUT, follow_redirects=False, headers=headers
    ) as client:
        response, body = await _get(client, url, MAX_PAGE_BYTES)
        content_type = response.headers.get("content-type", "")
        if content_type.startswith("image/"):
            return body, None
        image_url, title = product_from_html(body.decode("utf-8", "replace"), str(response.url))
        if not image_url:
            raise ScanLinkError("No product photo found on that page")
        image_response, image = await _get(client, image_url, MAX_IMAGE_BYTES)
        if not image_response.headers.get("content-type", "image/").startswith("image/"):
            raise ScanLinkError("The product photo couldn't be downloaded")
        return image, title


# --------------------------------------------------------------------------- comparison


def _formality_index(value: str | None) -> int | None:
    return FORMALITY.index(value) if value in FORMALITY else None


def similarity(tags: dict, item: ClothingItem) -> float:
    """0 to 1: how alike the scanned piece and a wardrobe piece are. Different roles never match."""
    scan_type = tags.get("type")
    role = ITEM_ROLE.get(scan_type or "")
    if not role or ITEM_ROLE.get(item.type) != role:
        return 0.0
    score = 0.4 if item.type == scan_type else 0.2
    scan_colors = {canonical_color(c) for c in tags.get("colors") or []}
    primary = tags.get("primary_color")
    if primary and item.primary_color == primary:
        score += 0.25
    elif scan_colors & set(item.colors or []):
        score += 0.1
    if (tags.get("pattern") or "solid") == (item.pattern or "solid"):
        score += 0.1
    if tags.get("material") and tags.get("material") == item.material:
        score += 0.1
    a, b = _formality_index(tags.get("formality")), _formality_index(item.formality)
    if a is not None and b is not None:
        score += 0.1 if a == b else 0.05 if abs(a - b) == 1 else 0
    if set(tags.get("style") or []) & set(item.style or []):
        score += 0.05
    return round(min(score, 1.0), 2)


def match_label(score: float) -> str | None:
    for threshold, label in MATCH_LABELS:
        if score >= threshold:
            return label
    return None


def _item_brief(item: ClothingItem) -> dict:
    return {
        "id": str(item.id),
        "type": item.type,
        "name": item.name,
        "primary_color": item.primary_color,
        "thumbnail_path": item.thumbnail_path or item.image_path,
    }


def _rank(items: list[ClothingItem]) -> list[ClothingItem]:
    return sorted(items, key=lambda i: (not i.favorite, -(i.wear_count or 0), str(i.id)))


def _fits(tags_formality: str | None, occasion: str) -> bool:
    return (tags_formality or "casual") in gap.OCCASION_FORMALITY.get(
        occasion, gap.FALLBACK_FORMALITY
    )


def _occasion_outfits(scan: dict, items: list[ClothingItem], occasion: str):
    """Outfits the scanned piece makes for one occasion: (count, example combinations)."""
    pool: dict[str, list[ClothingItem]] = {slot: [] for slot in gap.SLOTS}
    for item in items:
        slot = gap.slot_for(item.type)
        if slot and gap.fits_occasion(item, occasion):
            pool[slot].append(item)
    for slot in pool:
        pool[slot] = _rank(pool[slot])
    tops, bottoms, ones, shoes = (pool[s] for s in ("top", "bottom", "one_piece", "shoes"))
    slot = gap.slot_for(scan.get("type"))
    if slot == "top":
        count = len(bottoms) * len(shoes)
        examples = [[b, s] for b in bottoms for s in shoes]
    elif slot == "bottom":
        count = len(tops) * len(shoes)
        examples = [[t, s] for t in tops for s in shoes]
    elif slot == "one_piece":
        count = len(shoes)
        examples = [[s] for s in shoes]
    elif slot == "shoes":
        count = len(tops) * len(bottoms) + len(ones)
        examples = [[t, b] for t in tops for b in bottoms] + [[o] for o in ones]
    else:
        # A layer or accessory doesn't make an outfit on its own: it goes with existing ones.
        count = len(tops) * len(bottoms) * len(shoes) + len(ones) * len(shoes)
        examples = [[t, b, s] for t in tops for b in bottoms for s in shoes] + [
            [o, s] for o in ones for s in shoes
        ]
    return count, examples


def compare(scan: dict, items: list[ClothingItem], plan: list[tuple[str, int]], favorites) -> dict:
    """The full comparison shown on a completed scan."""
    if len(items) < MIN_READY_ITEMS:
        return {
            "verdict": "add_more",
            "matches": [],
            "outfits": [],
            "outfit_count": 0,
            "gaps": [],
            "ready_items": len(items),
        }

    scored = sorted(
        ((similarity(scan, item), item) for item in items),
        key=lambda pair: (-pair[0], str(pair[1].id)),
    )
    matches = [
        {**_item_brief(item), "score": score, "label": match_label(score)}
        for score, item in scored
        if match_label(score)
    ][:MAX_MATCHES]

    outfit_count = 0
    examples: list[dict] = []
    seen: set[tuple[str, ...]] = set()
    gaps: list[dict] = []
    slot = gap.slot_for(scan.get("type"))
    for occasion, days in plan:
        if not _fits(scan.get("formality"), occasion):
            continue
        count, combos = _occasion_outfits(scan, items, occasion)
        outfit_count += count
        for combo in combos:
            key = tuple(sorted(str(i.id) for i in combo))
            if key in seen or len(examples) >= MAX_OUTFITS:
                continue
            seen.add(key)
            examples.append({"occasion": occasion, "items": [_item_brief(i) for i in combo]})
        before = gap.occasion_report(items, occasion, days)
        if slot and before.status != "covered" and before.next_piece == slot:
            gaps.append(
                {"kind": "occasion", "occasion": occasion, "status": before.status, "adds": count}
            )

    scan_type = scan.get("type")
    owned_of_type = sum(1 for i in items if i.type == scan_type)
    if scan_type in gap.COMMON_TYPES and owned_of_type < 2:
        gaps.append({"kind": "type", "type": scan_type, "owned": owned_of_type})
    scan_colors = {scan.get("primary_color"), *(scan.get("colors") or [])} - {None}
    for thin in gap.thin_favorite_colors(items, favorites):
        if thin["color"] in scan_colors:
            gaps.append({"kind": "color", "color": thin["color"], "owned": thin["count"]})

    close = any(m["label"] in ("same", "very_close") for m in matches)
    adds_new = not matches
    if close:
        verdict = "already_own"
    elif outfit_count >= 2 and (gaps or adds_new):
        verdict = "good_fit"
    else:
        verdict = "second_look"
    return {
        "verdict": verdict,
        "matches": matches,
        "outfits": examples,
        "outfit_count": outfit_count,
        "gaps": gaps,
        "ready_items": len(items),
    }


def tags_to_dict(tags: ClothingTags) -> dict:
    return {
        "type": tags.type,
        "subtype": tags.subtype,
        "primary_color": tags.primary_color,
        "colors": tags.colors or [],
        "pattern": tags.pattern,
        "material": tags.material,
        "style": tags.style or [],
        "formality": tags.formality,
        "season": tags.season or [],
        "fit": tags.fit,
        "description": tags.description,
        "confidence": tags.confidence,
    }


async def ready_items(db, user_id: uuid.UUID) -> list[ClothingItem]:
    rows = await db.execute(
        select(ClothingItem).where(
            ClothingItem.user_id == user_id,
            ClothingItem.is_archived.is_(False),
            ClothingItem.status == ItemStatus.ready,
        )
    )
    return list(rows.scalars().all())


# --------------------------------------------------------------------------- the job


async def analyze(image_path: Path, locale: str, endpoints) -> ClothingTags:
    """Tags the photo with the vision model. Patched in tests."""
    return await AIService(endpoints=endpoints).analyze_image(image_path, locale=locale)


async def run(scan_id: uuid.UUID, session_maker) -> None:
    started = time.monotonic()
    async with session_maker() as db:
        scan = await db.get(PurchaseScan, scan_id)
        if scan is None or scan.status != ScanStatus.pending:
            return
        scan.status = ScanStatus.processing
        await db.commit()
        try:
            user = await db.get(User, scan.user_id)
            prefs = await db.scalar(
                select(UserPreference).where(UserPreference.user_id == scan.user_id)
            )
            tags = await asyncio.wait_for(
                analyze(
                    absolute(scan.image_path),
                    (user.locale if user else None) or "en",
                    prefs.ai_endpoints if prefs and prefs.ai_endpoints else None,
                ),
                timeout=SCAN_TIMEOUT,
            )
            if tags.type in (None, "", "unknown"):
                raise ValueError("No garment recognised in that photo")
            tag_dict = tags_to_dict(tags)
            items = await ready_items(db, scan.user_id)
            plan = gap.occasion_plan(
                prefs.occasion_preferences if prefs else None,
                (prefs.default_occasion if prefs else None) or DEFAULT_OCCASION,
            )
            result = compare(
                tag_dict, items, plan, (prefs.color_favorites if prefs else None) or []
            )
            current = await db.scalar(
                select(PurchaseScan.status)
                .where(PurchaseScan.id == scan_id)
                .execution_options(populate_existing=True)
            )
            if current != ScanStatus.processing:
                return
            scan.tags = tag_dict
            scan.result = result
            scan.status = ScanStatus.completed
        except Exception as e:  # noqa: BLE001 - every failure must end the scan
            logger.exception("Scan %s failed", scan_id)
            await db.rollback()
            scan = await db.get(PurchaseScan, scan_id)
            if scan is None:
                return
            scan.status = ScanStatus.failed
            scan.error = (str(e) or e.__class__.__name__)[:500]
        scan.duration_ms = int((time.monotonic() - started) * 1000)
        await db.commit()


_tasks: set[asyncio.Task] = set()


def start(scan_id: uuid.UUID, session_maker) -> None:
    task = asyncio.create_task(run(scan_id, session_maker))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
