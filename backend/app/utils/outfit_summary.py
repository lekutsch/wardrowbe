"""Whether an outfit's AI text (headline, highlights, tip) still fits its pieces.

A look the user made without the AI has no text yet: it carries the same stale mark until the
AI has written its first one.
"""

from app.models.outfit import Outfit

STALE_KEY = "summary_stale"
NAME_MAX_LENGTH = 100


def has_ai_summary(outfit: Outfit) -> bool:
    raw = outfit.ai_raw_response if isinstance(outfit.ai_raw_response, dict) else {}
    return bool(outfit.reasoning or outfit.style_notes or raw.get("highlights"))


def is_summary_stale(outfit: Outfit) -> bool:
    raw = outfit.ai_raw_response
    return isinstance(raw, dict) and bool(raw.get(STALE_KEY))


def mark_summary_stale(outfit: Outfit) -> None:
    """Ask for a new AI text; also for the first one of a look that has none."""
    raw = dict(outfit.ai_raw_response) if isinstance(outfit.ai_raw_response, dict) else {}
    raw[STALE_KEY] = True
    # A new dict, so SQLAlchemy sees the JSONB column change.
    outfit.ai_raw_response = raw


def copy_ai_summary(source: Outfit, target: Outfit) -> None:
    """Give a copy of a look (lookbook entry, dated wear) the AI text of the look it copies.

    Every view of the look then shows the same headline, highlights and tip, whichever record
    it opens. A stale mark travels with the text, so the copy is rewritten too.
    """
    if not has_ai_summary(source) and not is_summary_stale(source):
        return
    target.reasoning = source.reasoning
    target.style_notes = source.style_notes
    target.ai_raw_response = (
        dict(source.ai_raw_response) if isinstance(source.ai_raw_response, dict) else None
    )


def name_for_headline(name: str | None, old_headline: str | None, headline: str) -> str | None:
    """The look's name once the AI has written a new headline.

    An empty name becomes the headline. A name made from the old headline (the headline itself,
    or "<occasion> · <headline>", which saving to the lookbook suggests) follows the new one.
    A name the user typed stays.
    """
    name = (name or "").strip()
    old = (old_headline or "").strip()
    if not headline:
        return name or None
    if not name or name == old:
        return headline[:NAME_MAX_LENGTH]
    for separator in (" · ", "・"):
        if old and name.endswith(separator + old):
            return (name[: -len(old)] + headline)[:NAME_MAX_LENGTH]
    return name
