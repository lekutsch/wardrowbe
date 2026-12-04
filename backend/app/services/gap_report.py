"""Gap report: how many outfits each occasion has, and the one piece that would add the most.

No AI involved: counts come from each piece's type and formality, so the report is the same
every time and follows the wardrobe as it changes.

An outfit is a top with a bottom, or a dress / jumpsuit / suit, plus shoes. Layers and
accessories don't count toward an outfit. A piece counts for an occasion when its formality is
within that occasion's dress code (pieces with no formality count as casual, as in the scorer).
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from app.models.item import ClothingItem
from app.utils.garment_vocabulary import (
    ITEM_ROLE,
    OCCASION_FORMALITY,
    WORN_ALONE_TYPES,
    canonical_color,
)

DEFAULT_DAYS_PER_WEEK = 5
FALLBACK_FORMALITY = ("casual", "smart-casual")
SLOTS = ("top", "bottom", "one_piece", "shoes")
# Types most wardrobes rely on: listed when the user owns none or only one.
COMMON_TYPES = (
    "t-shirt",
    "shirt",
    "sweater",
    "jeans",
    "pants",
    "jacket",
    "coat",
    "sneakers",
    "shoes",
    "boots",
)


def slot_for(item_type: str | None) -> str | None:
    if not item_type:
        return None
    role = ITEM_ROLE.get(item_type)
    if role == "base_top" or item_type in WORN_ALONE_TYPES:
        return "top"
    if role == "bottom":
        return "bottom"
    if role in ("full_body", "suit"):
        return "one_piece"
    if role == "footwear":
        return "shoes"
    return None


def fits_occasion(item: ClothingItem, occasion: str) -> bool:
    allowed = OCCASION_FORMALITY.get(occasion, FALLBACK_FORMALITY)
    return (item.formality or "casual").lower() in allowed


def outfit_count(counts: dict[str, int]) -> int:
    return (counts["top"] * counts["bottom"] + counts["one_piece"]) * counts["shoes"]


def gains(counts: dict[str, int]) -> dict[str, int]:
    """Outfits one more piece of each kind would add."""
    return {
        slot: outfit_count({**counts, slot: counts[slot] + 1}) - outfit_count(counts)
        for slot in SLOTS
    }


def next_piece(counts: dict[str, int]) -> tuple[str, int]:
    added = gains(counts)
    best = max(SLOTS, key=lambda slot: added[slot])
    if added[best] > 0:
        return best, added[best]
    # Nothing single adds an outfit yet (e.g. an empty wardrobe): start with what's missing.
    for slot in ("shoes", "bottom", "top"):
        if counts[slot] == 0:
            return slot, 0
    return "shoes", 0


def status_for(outfits: int, days_per_week: int) -> str:
    if outfits == 0:
        return "missing"
    if outfits < days_per_week:
        return "thin"
    return "covered"


@dataclass
class OccasionReport:
    occasion: str
    days_per_week: int
    outfits: int
    status: str
    counts: dict[str, int]
    formality: list[str]
    next_piece: str | None
    next_piece_adds: int


def occasion_report(items: list[ClothingItem], occasion: str, days_per_week: int) -> OccasionReport:
    counts = dict.fromkeys(SLOTS, 0)
    for item in items:
        slot = slot_for(item.type)
        if slot and fits_occasion(item, occasion):
            counts[slot] += 1
    outfits = outfit_count(counts)
    status = status_for(outfits, days_per_week)
    piece, adds = next_piece(counts) if status != "covered" else (None, 0)
    return OccasionReport(
        occasion=occasion,
        days_per_week=days_per_week,
        outfits=outfits,
        status=status,
        counts=counts,
        formality=list(OCCASION_FORMALITY.get(occasion, FALLBACK_FORMALITY)),
        next_piece=piece,
        next_piece_adds=adds,
    )


def missing_types(items: Iterable[ClothingItem]) -> list[dict]:
    owned = Counter(item.type for item in items)
    return [{"type": t, "count": owned[t]} for t in COMMON_TYPES if owned[t] < 2]


def thin_favorite_colors(items: list[ClothingItem], favorites: Iterable[str]) -> list[dict]:
    result = []
    seen = set()
    for raw in favorites:
        color = canonical_color(raw)
        if not color or color in seen:
            continue
        seen.add(color)
        count = sum(
            1 for item in items if item.primary_color == color or color in (item.colors or [])
        )
        if count < 2:
            result.append({"color": color, "count": count})
    return result


def chosen_occasions(occasion_preferences: dict | None) -> list[tuple[str, int]]:
    """The occasions the user picked, with days per week."""
    # Stored as a list under one key: JSONB doesn't keep object key order.
    entries = (occasion_preferences or {}).get("gap_report") or []
    plan = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        occasion, days = entry.get("occasion"), entry.get("days_per_week")
        if isinstance(occasion, str) and isinstance(days, int) and 1 <= days <= 7:
            plan.append((occasion, days))
    return plan


def occasion_plan(
    occasion_preferences: dict | None, default_occasion: str
) -> list[tuple[str, int]]:
    """The user's chosen occasions, or the default occasion 5 days a week."""
    return chosen_occasions(occasion_preferences) or [
        (default_occasion or "casual", DEFAULT_DAYS_PER_WEEK)
    ]
