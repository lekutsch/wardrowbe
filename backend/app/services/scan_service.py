"""Scan before you buy: tag a garment from a shop photo or product link with the vision model,
then compare it with the wardrobe.

The verdict is meant to be honest, not encouraging; the decision stays the user's:
- add_more: fewer than two pieces of the wardrobe have finished tagging, nothing to compare to.
- already_own: something owned is the same piece or very close.
- skip: a hard point against it: a colour the user avoids, a style they marked as not theirs,
  it fits none of their occasions, or it makes no outfit with what they own.
- good_fit: no point against it, at least three outfits, and it fills a gap, is a favourite
  colour or matches a style they like.
- second_look: everything in between (a similar piece owned, only one or two outfits, nothing
  it adds).
Every point for and against is returned as `reasons`, so the app shows why.

Comparison and outfit counts are plain rules on type, colour, pattern, material, formality and
the user's preferences (see gap_report for the outfit rule), so only the tagging step uses AI.
"""

import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import socket
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from html import unescape
from pathlib import Path
from urllib.parse import urljoin, urlparse

from curl_cffi.requests import AsyncSession
from curl_cffi.requests.exceptions import RequestException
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
from app.utils.garment_vocabulary import FORMALITY, ITEM_ROLE, canonical_color, canonical_type
from app.utils.locale import language_name
from app.utils.personal_context import ColorSeason, about_me_of, color_season_of, colour_match
from app.utils.preference_defaults import DEFAULT_OCCASION
from app.utils.prompts import json_object_from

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
MAX_REDIRECTS = 5
PAGE_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
IMAGE_ACCEPT = "image/avif,image/webp,image/png,image/jpeg,image/*;q=0.8,*/*;q=0.5"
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

# Big shops (Zalando, adidas, Nike, H&M, ...) sit behind bot protection (Akamai, Cloudflare,
# DataDome) that turns away anything that doesn't look like a real browser, down to the TLS
# handshake. Plain httpx is refused there with 403, so pages are fetched with curl_cffi, which
# speaks like Chrome or Safari. If a shop still refuses, the user gets a clear "take a screenshot"
# message instead of a vague failure.
IMPERSONATE = ("chrome", "safari")
BLOCKED_STATUSES = frozenset({401, 403, 405, 429, 503, 999})
_BLOCK_MARKERS = (
    "captcha",
    "access denied",
    "are you a robot",
    "bist du ein mensch",
    "verify you are human",
    "_incapsula_resource",
    "datadome",
    "cf-chl-",
    "challenge-platform",
    "px-captcha",
)
_URL_IN_TEXT = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


class ScanLinkBlockedError(ScanLinkError):
    code = "SCAN_LINK_BLOCKED"


class ScanLinkNoPhotoError(ScanLinkError):
    code = "SCAN_LINK_NO_PHOTO"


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


def link_from_text(text: str) -> str:
    """The link in what was pasted. Shop apps share "Look what I found: https://…", and some
    people paste with a trailing full stop or bracket."""
    text = (text or "").strip()
    found = _URL_IN_TEXT.search(text)
    if not found:
        return text
    return found.group(0).rstrip(".,;:!?)]}»\"'")


def check_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ScanLinkError("Only http and https links work")
    if parsed.username or parsed.password:
        raise ScanLinkError("Links with a user name or password aren't supported")
    if not _public_host(parsed.hostname):
        raise ScanLinkError("That address can't be reached")
    return parsed.geturl()


@dataclass
class Fetched:
    url: str
    status: int
    content_type: str
    body: bytes


async def _download(url: str, limit: int, accept: str, referer: str | None, profile: str, locale):
    """One GET without following redirects, read up to `limit` bytes. Patched in tests."""
    headers = {"Accept": accept, "Accept-Language": _accept_language(locale)}
    async with AsyncSession(impersonate=profile, timeout=FETCH_TIMEOUT) as session:
        response = await session.get(
            url, headers=headers, referer=referer, allow_redirects=False, stream=True
        )
        try:
            body = bytearray()
            if response.status_code < 300:
                async for chunk in response.aiter_content():
                    body.extend(chunk)
                    if len(body) > limit:
                        raise ScanLinkError("That page is too large")
            location = response.headers.get("location")
            return (
                Fetched(
                    url=url,
                    status=response.status_code,
                    content_type=(response.headers.get("content-type") or "").lower(),
                    body=bytes(body),
                ),
                location,
            )
        finally:
            await response.aclose()


def _accept_language(locale: str | None) -> str:
    lang = (locale or "en").split("-")[0].lower()
    return f"{lang},en;q=0.8" if lang != "en" else "en,de;q=0.8"


async def _get(url, limit, accept, profile, locale, referer=None) -> Fetched:
    """GET with redirects followed by hand, so every hop is checked against private networks."""
    for _ in range(MAX_REDIRECTS + 1):
        check_url(url)
        fetched, location = await _download(url, limit, accept, referer, profile, locale)
        if 300 <= fetched.status < 400 and location:
            referer, url = url, urljoin(url, location)
            continue
        if fetched.status in BLOCKED_STATUSES:
            raise ScanLinkBlockedError(
                f"The shop blocks automatic reading (HTTP {fetched.status})",
                host=urlparse(url).hostname or "",
            )
        if fetched.status >= 400:
            raise ScanLinkError(f"The shop answered with HTTP {fetched.status}")
        return fetched
    raise ScanLinkError("Too many redirects")


_META = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
_LINK = re.compile(r"<link\b[^>]*>", re.IGNORECASE)
_ATTR = re.compile(r"""([a-zA-Z:_-]+)\s*=\s*("([^"]*)"|'([^']*)')""")
_LD_JSON = re.compile(
    r"<script\b[^>]*type\s*=\s*[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
    re.IGNORECASE | re.DOTALL,
)
_TITLE = re.compile(r"<title\b[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def _attrs(tag: str) -> dict[str, str]:
    return {m[0].lower(): unescape(m[2] or m[3]) for m in _ATTR.findall(tag)}


def _meta_tags(html: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for tag in _META.findall(html):
        attrs = _attrs(tag)
        key = (attrs.get("property") or attrs.get("name") or attrs.get("itemprop") or "").lower()
        if key and "content" in attrs and key not in found and attrs["content"].strip():
            found[key] = attrs["content"].strip()
    return found


def _ld_products(html: str) -> list[dict]:
    """Every schema.org Product in the page's JSON-LD (shops publish it for search engines,
    including many that render the rest of the page with JavaScript)."""
    products: list[dict] = []

    def walk(node, depth=0):
        if depth > 6 or len(products) > 5:
            return
        if isinstance(node, list):
            for entry in node:
                walk(entry, depth + 1)
        elif isinstance(node, dict):
            kind = node.get("@type")
            kinds = kind if isinstance(kind, list) else [kind]
            if any(isinstance(k, str) and k.lower() in ("product", "productgroup") for k in kinds):
                products.append(node)
            for key in ("@graph", "mainEntity", "itemListElement", "item", "hasVariant"):
                if key in node:
                    walk(node[key], depth + 1)

    for block in _LD_JSON.findall(html)[:20]:
        try:
            walk(json.loads(unescape(block.strip()) if block.strip().startswith("&") else block))
        except (ValueError, RecursionError):
            continue
    return products


def _ld_image(value) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, list):
        for entry in value:
            found = _ld_image(entry)
            if found:
                return found
    if isinstance(value, dict):
        return _ld_image(value.get("contentUrl") or value.get("url"))
    return None


def _ld_text(value) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, dict):
        return _ld_text(value.get("name"))
    return None


def product_from_html(html: str, page_url: str) -> tuple[str | None, str | None]:
    """The product photo and name a shop page advertises: link-preview tags first, then the
    JSON-LD product data search engines read, then the older image_src link."""
    meta = _meta_tags(html)
    products = _ld_products(html)
    image = (
        meta.get("og:image:secure_url")
        or meta.get("og:image")
        or meta.get("og:image:url")
        or meta.get("twitter:image")
        or meta.get("twitter:image:src")
        or next((i for i in (_ld_image(p.get("image")) for p in products) if i), None)
        or meta.get("image")
        or next(
            (
                a.get("href")
                for a in map(_attrs, _LINK.findall(html))
                if (a.get("rel") or "").lower() == "image_src" and a.get("href")
            ),
            None,
        )
    )
    name = meta.get("og:title") or meta.get("twitter:title")
    if not name and products:
        product = products[0]
        name = _ld_text(product.get("name"))
        brand = _ld_text(product.get("brand"))
        if name and brand and brand.lower() not in name.lower():
            name = f"{brand} {name}"
    if not name:
        found = _TITLE.search(html)
        name = unescape(found.group(1)).strip() if found else None
    if image and image.startswith("//"):
        image = f"{urlparse(page_url).scheme or 'https'}:{image}"
    title = " ".join(name.split())[:200] if name else None
    return (urljoin(page_url, image) if image else None), (title or None)


def _looks_blocked(html: str) -> bool:
    head = html[:20000].lower()
    return any(marker in head for marker in _BLOCK_MARKERS)


async def _fetch_with(url: str, profile: str, locale: str | None) -> tuple[bytes, str | None]:
    page = await _get(url, MAX_PAGE_BYTES, PAGE_ACCEPT, profile, locale)
    if page.content_type.startswith("image/"):
        return page.body, None
    html = page.body.decode("utf-8", "replace")
    image_url, title = product_from_html(html, page.url)
    if not image_url:
        if _looks_blocked(html):
            raise ScanLinkBlockedError(
                "The shop showed a robot check instead of the product",
                host=urlparse(page.url).hostname or "",
            )
        raise ScanLinkNoPhotoError("No product photo found on that page")
    image = await _get(image_url, MAX_IMAGE_BYTES, IMAGE_ACCEPT, profile, locale, page.url)
    if image.content_type and not image.content_type.startswith(
        ("image/", "binary/", "application/octet")
    ):
        raise ScanLinkError("The product photo couldn't be downloaded")
    return image.body, title


async def fetch_product(url: str, locale: str | None = None) -> tuple[bytes, str | None]:
    """Downloads the product photo behind a shop link. Returns (image bytes, product title).
    A refused request is tried once more as a different browser, as shops tune their bot rules
    per browser."""
    url = check_url(link_from_text(url))
    host = urlparse(url).hostname or ""
    blocked: ScanLinkError | None = None
    for profile in IMPERSONATE:
        try:
            return await _fetch_with(url, profile, locale)
        except ScanLinkBlockedError as e:
            logger.info("Shop link refused as %s: %s", profile, e)
            blocked = e
        except RequestException as e:
            # Bot walls often just drop or stall the connection instead of answering 403.
            logger.info("Shop link failed as %s: %s", profile, e)
            blocked = ScanLinkBlockedError("The shop didn't answer", host=host)
    assert blocked is not None
    raise blocked


# --------------------------------------------------------------------------- comparison


def _formality_index(value: str | None) -> int | None:
    return FORMALITY.index(value) if value in FORMALITY else None


def similarity(tags: dict, item: ClothingItem) -> float:
    """0 to 1: how alike the scanned piece and a wardrobe piece are. Different roles never match."""
    scan_type = canonical_type(tags.get("type") or "")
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


def _occasion_outfits(
    scan: dict, items: list[ClothingItem], occasion: str, shoes_optional: bool = False
):
    """Outfits the scanned piece makes for one occasion: (count, example combinations).

    With shoes_optional (nobody's shoes are in the wardrobe yet), outfits are counted without
    shoes rather than not at all: most people photograph their clothes long before their shoes.
    """
    pool: dict[str, list[ClothingItem]] = {slot: [] for slot in gap.SLOTS}
    for item in items:
        slot = gap.slot_for(item.type)
        if slot and gap.fits_occasion(item, occasion):
            pool[slot].append(item)
    for slot in pool:
        pool[slot] = _rank(pool[slot])
    tops, bottoms, ones, shoes = (pool[s] for s in ("top", "bottom", "one_piece", "shoes"))
    if shoes_optional and not shoes:
        shoes = [None]
    slot = gap.slot_for(scan.get("type"))
    count, examples = _combos(slot, tops, bottoms, ones, shoes)
    return count, [[i for i in combo if i is not None] for combo in examples]


def _combos(slot, tops, bottoms, ones, shoes):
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


def compare(
    scan: dict,
    items: list[ClothingItem],
    plan: list[tuple[str, int]],
    favorites,
    avoid=(),
    style_profile: dict | None = None,
    season: ColorSeason | None = None,
    about_me: dict | None = None,
) -> dict:
    """The full comparison shown on a completed scan.

    season: the colour type from Settings. It is only reported (a neutral "info" reason) and
    never moves the verdict (Michael, 2026-12-07). about_me: the AI's reading of the piece
    against "What you should know about me" (about_me_check)."""
    # A scan tagged before "t-shirt" became "shirt" compares as the shirt it now is.
    if isinstance(scan.get("type"), str):
        scan = {**scan, "type": canonical_type(scan["type"])}
    if len(items) < MIN_READY_ITEMS:
        return {
            "verdict": "add_more",
            "matches": [],
            "outfits": [],
            "outfit_count": 0,
            "gaps": [],
            "reasons": [],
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
    no_shoes = not any(gap.slot_for(i.type) == "shoes" for i in items)
    for occasion, days in plan:
        if not _fits(scan.get("formality"), occasion):
            continue
        count, combos = _occasion_outfits(scan, items, occasion, shoes_optional=no_shoes)
        outfit_count += count
        for combo in combos:
            key = tuple(sorted(str(i.id) for i in combo))
            if not combo or key in seen or len(examples) >= MAX_OUTFITS:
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
    # Neighbouring types blur (a top tagged "top" one day and "blouse" the next), so a basic isn't
    # missing when something the same or very close is owned, whatever its type is called.
    close = any(m["label"] in ("same", "very_close") for m in matches)
    if scan_type in gap.COMMON_TYPES and owned_of_type < 2 and not close:
        gaps.append({"kind": "type", "type": scan_type, "owned": owned_of_type})
    scan_colors = {scan.get("primary_color"), *(scan.get("colors") or [])} - {None}
    for thin in gap.thin_favorite_colors(items, favorites):
        if thin["color"] in scan_colors:
            gaps.append({"kind": "color", "color": thin["color"], "owned": thin["count"]})

    reasons = _reasons(scan, matches, outfit_count, gaps, plan, favorites, avoid, style_profile)
    reasons.extend(_personal_reasons(scan, season, about_me))
    return {
        "verdict": _verdict(matches, outfit_count, reasons),
        "matches": matches,
        "outfits": examples,
        "outfit_count": outfit_count,
        "without_shoes": no_shoes and slot != "shoes" and outfit_count > 0,
        "gaps": gaps,
        "reasons": reasons,
        "ready_items": len(items),
    }


# Style tags the tagger gives, read against the five sliders in Settings > Style.
STYLE_AXES: dict[str, tuple[str, ...]] = {
    "casual": ("casual", "streetwear"),
    "formal": ("classic", "elegant", "preppy"),
    "sporty": ("sporty", "athletic"),
    "minimalist": ("minimalist", "modern"),
    "bold": ("bohemian", "streetwear", "vintage"),
}
FORMAL_LEVELS = frozenset({"business-casual", "formal", "very-formal"})
LIKED_STYLE = 60  # the outfit prompt calls a slider above 60 a preferred style
DISLIKED_STYLE = 30  # and below 30 a less preferred one
MANY_OUTFITS = 6
FEW_OUTFITS = 3
HARD_CONS = frozenset(
    {"avoid_color", "no_outfits", "no_occasion", "style_disliked", "about_me_conflict"}
)


def _style_axes(scan: dict) -> set[str]:
    tags = set(scan.get("style") or [])
    axes = {axis for axis, styles in STYLE_AXES.items() if tags & set(styles)}
    if scan.get("formality") in FORMAL_LEVELS:
        axes.add("formal")
    if (scan.get("pattern") or "solid") not in ("solid", "") and "minimalist" not in axes:
        axes.add("bold")
    return axes


def _reasons(scan, matches, outfit_count, gaps, plan, favorites, avoid, style_profile) -> list:
    """Every point for and against, in the order they are shown. tone is pro or con."""
    reasons: list[dict] = []
    colors = [canonical_color(c) for c in [scan.get("primary_color"), *(scan.get("colors") or [])]]
    colors = list(dict.fromkeys(c for c in colors if c))
    avoided = {canonical_color(c) for c in avoid or []}
    liked = {canonical_color(c) for c in favorites or []}

    hit = next((c for c in colors if c in avoided), None)
    if hit:
        reasons.append({"kind": "avoid_color", "tone": "con", "color": hit})

    profile = {k: v for k, v in (style_profile or {}).items() if isinstance(v, (int, float))}
    axes = _style_axes(scan)
    disliked = sorted(a for a in axes if profile.get(a, 50) < DISLIKED_STYLE)
    favoured = sorted(a for a in axes if profile.get(a, 50) > LIKED_STYLE)
    if disliked and not favoured:
        reasons.append({"kind": "style_disliked", "tone": "con", "style": disliked[0]})
    elif favoured:
        reasons.append({"kind": "style_liked", "tone": "pro", "style": favoured[0]})

    if plan and not any(_fits(scan.get("formality"), occasion) for occasion, _ in plan):
        reasons.append({"kind": "no_occasion", "tone": "con"})
    elif outfit_count == 0:
        reasons.append({"kind": "no_outfits", "tone": "con"})
    elif outfit_count < FEW_OUTFITS:
        reasons.append({"kind": "few_outfits", "tone": "con", "count": outfit_count})
    elif outfit_count >= MANY_OUTFITS:
        reasons.append({"kind": "many_outfits", "tone": "pro", "count": outfit_count})

    close = [m for m in matches if m["label"] in ("same", "very_close")]
    similar = [m for m in matches if m["label"] == "similar"]
    if close:
        reasons.append({"kind": "already_own", "tone": "con", "count": len(close)})
    elif similar:
        reasons.append({"kind": "similar_owned", "tone": "con", "count": len(similar)})
    else:
        reasons.append({"kind": "new_piece", "tone": "pro"})

    if any(g["kind"] in ("occasion", "type") for g in gaps):
        reasons.append({"kind": "fills_gap", "tone": "pro"})
    fav = next((c for c in colors if c in liked), None)
    if fav and not hit:
        reasons.append({"kind": "favorite_color", "tone": "pro", "color": fav})
    return reasons


def _personal_reasons(scan: dict, season: ColorSeason | None, about_me: dict | None) -> list:
    """Reasons from the person's own settings. The colour type is tone "info": shown, but never
    counted for or against. A clash with their own notes counts as a hard point against."""
    reasons: list[dict] = []
    if about_me and about_me.get("note"):
        verdict = about_me.get("verdict")
        if verdict == "conflict":
            reasons.append({"kind": "about_me_conflict", "tone": "con", "note": about_me["note"]})
        elif verdict == "fits":
            reasons.append({"kind": "about_me_fits", "tone": "pro", "note": about_me["note"]})
    if season is not None:
        match, color = colour_match(
            season, [scan.get("primary_color"), *(scan.get("colors") or [])]
        )
        reasons.append(
            {
                "kind": f"color_type_{match}",
                "tone": "info",
                "color": color,
                "season": season.value,
            }
        )
    return reasons


def _verdict(matches, outfit_count, reasons) -> str:
    """Honest on purpose: one hard point against means no, and "good fit" needs it to go with
    enough of your things AND bring something your wardrobe lacks or you love, with no point
    against it."""
    kinds = {r["kind"] for r in reasons}
    if any(m["label"] in ("same", "very_close") for m in matches):
        return "already_own"
    if kinds & HARD_CONS:
        return "skip"
    cons = [r for r in reasons if r["tone"] == "con"]
    strong_pro = kinds & {"fills_gap", "favorite_color", "style_liked"}
    if not cons and outfit_count >= FEW_OUTFITS and strong_pro:
        return "good_fit"
    return "second_look"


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


ABOUT_ME_TIMEOUT = 120
ABOUT_ME_PROMPT = """You help someone decide whether to buy a piece of clothing.

The piece, as tagged from its photo:
{piece}

In their own words, this is what they want their stylist to know about them:
"{about}"

Does the piece go against what they wrote, fit it well, or does their text not concern this
piece? Judge only from what the tags show; if the material is unknown, do not assume one.

Reply with ONLY this JSON:
{{"verdict": "conflict" or "fits" or "unrelated", "note": "one short sentence in {language}, \
speaking to them with du/you, naming what in their text it is about"}}"""


async def about_me_check(tags: dict, about: str, locale: str | None, endpoints) -> dict | None:
    """The piece read against "What you should know about me". None when it could not be
    judged; the scan then goes on without it. Patched in tests."""
    piece = "\n".join(f"- {k}: {v}" for k, v in tags.items() if v not in (None, "", []))
    prompt = ABOUT_ME_PROMPT.format(piece=piece, about=about, language=language_name(locale))
    try:
        result = await asyncio.wait_for(
            AIService(endpoints=endpoints).generate_text(prompt), timeout=ABOUT_ME_TIMEOUT
        )
    except Exception as e:  # noqa: BLE001 - the verdict works without it
        logger.warning("About-me check failed: %s", e)
        return None
    data = json_object_from(result if isinstance(result, str) else result.content)
    if not data or data.get("verdict") not in ("conflict", "fits", "unrelated"):
        return None
    note = data.get("note")
    return {"verdict": data["verdict"], "note": note.strip()[:300] if isinstance(note, str) else ""}


async def _colour_taste(db, user_id: uuid.UUID, prefs) -> tuple[list[str], list[str]]:
    """Favourite and avoided colours: what the person set in Settings plus what the app learned
    from their feedback (likes, plans and wears, thumbs, compliments; the same learned profile
    the outfit suggestions use). A colour set as favourite is never treated as avoided."""
    from app.services.recommendation_service import RecommendationService

    stated_fav = list((prefs.color_favorites if prefs else None) or [])
    stated_avoid = list((prefs.color_avoid if prefs else None) or [])
    learned = await RecommendationService(db)._get_learned_preferences(user_id)
    liked = {canonical_color(c) for c in stated_fav}
    favorites = list(dict.fromkeys([*stated_fav, *learned.get("learned_favorite_colors", [])]))
    avoid = list(
        dict.fromkeys(
            [
                *stated_avoid,
                *(
                    c
                    for c in learned.get("learned_avoid_colors", [])
                    if canonical_color(c) not in liked
                ),
            ]
        )
    )
    return favorites, avoid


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
            favorites, avoid = await _colour_taste(db, scan.user_id, prefs)
            about = about_me_of(prefs)
            about_reading = (
                await about_me_check(
                    tag_dict,
                    about,
                    user.locale if user else None,
                    prefs.ai_endpoints if prefs and prefs.ai_endpoints else None,
                )
                if about
                else None
            )
            result = compare(
                tag_dict,
                items,
                plan,
                favorites,
                avoid,
                prefs.style_profile if prefs else None,
                season=color_season_of(prefs),
                about_me=about_reading,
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
