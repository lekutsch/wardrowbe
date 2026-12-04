"""Seasonal colour analysis (Farbtyp) used to nudge outfit suggestions.

The user's colour type only ever nudges: a flattering colour lifts an item a little, an
unflattering one lowers it a little, and nothing is ruled out. That keeps good looks possible
with any wardrobe, and it stays well below the explicit "colours to avoid" penalty.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from app.utils.garment_vocabulary import ITEM_ROLE, canonical_color

if TYPE_CHECKING:
    from app.models.item import ClothingItem
    from app.models.preference import UserPreference

_PATH = Path(__file__).parent.parent / "data" / "color_seasons.json"
_DATA = json.loads(_PATH.read_text())


@dataclass(frozen=True)
class ColorSeason:
    value: str
    family: str
    traits: str
    flattering: frozenset[str]
    unflattering: frozenset[str]


COLOR_SEASONS: dict[str, ColorSeason] = {
    entry["value"]: ColorSeason(
        value=entry["value"],
        family=entry["family"],
        traits=entry["traits"],
        flattering=frozenset(entry["flattering"]),
        unflattering=frozenset(entry["unflattering"]),
    )
    for entry in _DATA["seasons"]
}

# Stored inside user_preferences.occasion_preferences (free-form JSONB, like the gap report's
# occasions) so the feature needs no schema migration.
STORAGE_KEY = "color_season"

# How strongly a colour moves an item's preference score (which sits around 1.0).
FLATTERING_PRIMARY = 0.10
FLATTERING_SECONDARY = 0.05
UNFLATTERING_PRIMARY = -0.12
UNFLATTERING_SECONDARY = -0.04

# Colour matters most close to the face; shoes, trousers and the like get half the effect.
_NEAR_FACE_ROLES = frozenset(
    {"full_body", "base_top", "mid_layer", "suit", "outer_layer", "neckwear"}
)
_NEAR_FACE_TYPES = frozenset({"scarf", "hat"})
AWAY_FROM_FACE_WEIGHT = 0.5


def validate_color_season(value: str | None) -> str | None:
    if value is None:
        return None
    key = value.strip().lower().replace("_", "-").replace(" ", "-")
    if not key:
        return None
    if key not in COLOR_SEASONS:
        raise ValueError(f"Unknown colour type: {value}")
    return key


def color_season_of(preferences: "UserPreference | None") -> ColorSeason | None:
    if preferences is None:
        return None
    stored = (getattr(preferences, "occasion_preferences", None) or {}).get(STORAGE_KEY)
    return COLOR_SEASONS.get(stored) if isinstance(stored, str) else None


def color_season_value(preferences: "UserPreference | None") -> str | None:
    season = color_season_of(preferences)
    return season.value if season else None


def _item_colors(item: "ClothingItem") -> tuple[str | None, set[str]]:
    primary = canonical_color(item.primary_color) if item.primary_color else None
    others: set[str] = set()
    # "colors" lists every colour on the item; "secondary_colors" may exist on newer items.
    for name in [*(item.colors or []), *(getattr(item, "secondary_colors", None) or [])]:
        if isinstance(name, str) and name:
            others.add(canonical_color(name))
    if primary is None and item.colors:
        primary = canonical_color(item.colors[0])
    others.discard(primary)
    return primary, others


def _placement_weight(item: "ClothingItem") -> float:
    item_type = (item.type or "").lower()
    if item_type in _NEAR_FACE_TYPES or ITEM_ROLE.get(item_type) in _NEAR_FACE_ROLES:
        return 1.0
    return AWAY_FROM_FACE_WEIGHT


def color_season_adjustment(item: "ClothingItem", season: ColorSeason | None) -> float:
    """A small additive nudge for the item's preference score; 0.0 when no type is set."""
    if season is None:
        return 0.0
    primary, others = _item_colors(item)
    delta = 0.0
    if primary in season.flattering:
        delta += FLATTERING_PRIMARY
    elif others & season.flattering:
        delta += FLATTERING_SECONDARY
    if primary in season.unflattering:
        delta += UNFLATTERING_PRIMARY
    elif others & season.unflattering:
        delta += UNFLATTERING_SECONDARY
    return delta * _placement_weight(item)


def color_season_prompt_line(season: ColorSeason | None) -> str | None:
    if season is None:
        return None
    name = season.value.replace("-", " ").title()
    return (
        f"- Colour type (seasonal colour analysis): {name}, {season.traits}. "
        f"Flattering colours: {', '.join(sorted(season.flattering))}. "
        f"Less flattering: {', '.join(sorted(season.unflattering))}. "
        "Lean towards flattering colours, especially near the face. Less flattering colours "
        "are still fine away from the face, in small doses, or next to flattering ones: never "
        "drop an otherwise great outfit for colour type alone."
    )
