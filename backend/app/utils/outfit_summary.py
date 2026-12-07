"""Whether an outfit's AI text (headline, highlights, tip) still fits its pieces."""

from app.models.outfit import Outfit

STALE_KEY = "summary_stale"


def has_ai_summary(outfit: Outfit) -> bool:
    raw = outfit.ai_raw_response if isinstance(outfit.ai_raw_response, dict) else {}
    return bool(outfit.reasoning or outfit.style_notes or raw.get("highlights"))


def is_summary_stale(outfit: Outfit) -> bool:
    raw = outfit.ai_raw_response
    return isinstance(raw, dict) and bool(raw.get(STALE_KEY)) and has_ai_summary(outfit)


def mark_summary_stale(outfit: Outfit) -> None:
    if not has_ai_summary(outfit):
        return
    raw = dict(outfit.ai_raw_response) if isinstance(outfit.ai_raw_response, dict) else {}
    raw[STALE_KEY] = True
    # A new dict, so SQLAlchemy sees the JSONB column change.
    outfit.ai_raw_response = raw


def copy_ai_summary(source: Outfit, target: Outfit) -> None:
    """Give a copy of a look (lookbook entry, dated wear) the AI text of the look it copies.

    Every view of the look then shows the same headline, highlights and tip, whichever record
    it opens. A stale mark travels with the text, so the copy is rewritten too.
    """
    if not has_ai_summary(source):
        return
    target.reasoning = source.reasoning
    target.style_notes = source.style_notes
    target.ai_raw_response = (
        dict(source.ai_raw_response) if isinstance(source.ai_raw_response, dict) else None
    )
