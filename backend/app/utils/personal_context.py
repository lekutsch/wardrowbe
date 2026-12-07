"""What the person told the app about themselves, for every AI prompt (Michael, 2026-12-07).

Two settings, both on the Settings page next to the colours:

- Colour type (seasonal colour analysis, "Farbtyp"): type and subtype, e.g. Autumn / Soft
  Autumn. It is information only. It never weighs or filters outfit suggestions; the AI may
  mention it, and "Should I buy" names how well the piece's colour suits it.
- "What you should know about me": free text such as "I love high-quality knitwear, never
  suggest polyester". Every AI prompt carries it, and the AI follows it.

Both are stored in user_preferences.occasion_preferences (free-form JSONB, like the gap report's
occasions), so they need no schema migration.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from app.utils.garment_vocabulary import canonical_color

if TYPE_CHECKING:
    from app.models.preference import UserPreference

_PATH = Path(__file__).parent.parent / "data" / "color_seasons.json"
_DATA = json.loads(_PATH.read_text())

COLOR_SEASON_KEY = "color_season"
ABOUT_ME_KEY = "about_me"
ABOUT_ME_MAX = 1000


@dataclass(frozen=True)
class ColorSeason:
    value: str
    family: str
    traits: str
    flattering: frozenset[str]
    unflattering: frozenset[str]

    @property
    def name(self) -> str:
        if self.value == self.family:
            return self.value.title()
        return self.value.replace("-", " ").title()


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


def validate_color_season(value: str | None) -> str | None:
    if value is None:
        return None
    key = value.strip().lower().replace("_", "-").replace(" ", "-")
    if not key:
        return None
    if key not in COLOR_SEASONS:
        raise ValueError(f"Unknown colour type: {value}")
    return key


def clean_about_me(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text[:ABOUT_ME_MAX] or None


def _stored(preferences: "UserPreference | None") -> dict:
    if preferences is None:
        return {}
    stored = getattr(preferences, "occasion_preferences", None)
    return stored if isinstance(stored, dict) else {}


def color_season_of(preferences: "UserPreference | None") -> ColorSeason | None:
    value = _stored(preferences).get(COLOR_SEASON_KEY)
    return COLOR_SEASONS.get(value) if isinstance(value, str) else None


def color_season_value(preferences: "UserPreference | None") -> str | None:
    season = color_season_of(preferences)
    return season.value if season else None


def about_me_of(preferences: "UserPreference | None") -> str | None:
    value = _stored(preferences).get(ABOUT_ME_KEY)
    return clean_about_me(value) if isinstance(value, str) else None


ColourMatch = Literal["flattering", "unflattering", "neutral"]


def colour_match(season: ColorSeason, colors: list[str | None]) -> tuple[ColourMatch, str | None]:
    """How a piece's colours sit with the colour type, judged by its main colour first.
    Returns the match and the colour it was judged by."""
    names = [canonical_color(c) for c in colors if c]
    names = list(dict.fromkeys(n for n in names if n))
    if not names:
        return "neutral", None
    main = names[0]
    if main in season.flattering:
        return "flattering", main
    if main in season.unflattering:
        return "unflattering", main
    return "neutral", main


def personal_prompt_lines(preferences: "UserPreference | None") -> list[str]:
    """Lines for the preferences part of a prompt; empty when nothing is set."""
    lines: list[str] = []
    season = color_season_of(preferences)
    if season:
        lines.append(
            f"- Colour type (seasonal colour analysis): {season.name} ({season.traits}). "
            f"Flattering colours: {', '.join(sorted(season.flattering))}. "
            f"Less flattering: {', '.join(sorted(season.unflattering))}. "
            "This is background information, not a rule: never drop or rank down a piece or "
            "an outfit because of it. Mention it where it helps, for example which colour near "
            "the face suits them."
        )
    about = about_me_of(preferences)
    if about:
        lines.append(
            "- What the user wants you to know about them (their own words; follow it, and it "
            f'outranks the generic style data above): "{about}"'
        )
    return lines


def personal_prompt_block(preferences: "UserPreference | None") -> str:
    """The same lines as a block to append to a prompt that has no preferences section."""
    lines = personal_prompt_lines(preferences)
    if not lines:
        return ""
    return "\n\nABOUT THE USER:\n" + "\n".join(lines)
