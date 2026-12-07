"""The AI text on an outfit (headline, highlights, styling tip) after its pieces changed.

An AI suggestion comes with text written for its pieces. When the user swaps pieces in the
studio, that text no longer fits: the patch marks it stale (``summary_stale`` in
``ai_raw_response``) and this service asks the AI to describe the outfit as it is now.
On failure the old text stays, still marked stale, so the app can say so and retry.
"""

import logging
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.outfit import Outfit, OutfitItem
from app.models.user import User
from app.services.ai_service import AIService, generation_failure_code, require_internal_ai
from app.services.recommendation_service import RecommendationService
from app.services.studio_service import load_full_outfit
from app.utils.errors import Coded
from app.utils.outfit_summary import STALE_KEY
from app.utils.personal_context import personal_prompt_block
from app.utils.prompts import load_prompt

logger = logging.getLogger(__name__)

SUMMARY_PROMPT = load_prompt("outfit_summary")


class SummaryRefreshError(Coded, Exception):
    code = "SUMMARY_REFRESH_FAILED"


class SummaryItemsChangedError(Coded, Exception):
    """The pieces changed again while the AI was writing; its text is for the old pieces."""

    code = "SUMMARY_ITEMS_CHANGED"


def _item_line(item) -> str:
    parts = [f"{item.subtype} ({item.type})" if item.subtype else (item.type or "item")]
    if item.colors and len(item.colors) > 1:
        parts.append(f"colors: {', '.join(item.colors)}")
    elif item.primary_color:
        parts.append(item.primary_color)
    if item.pattern and item.pattern != "solid":
        parts.append(item.pattern)
    if item.material:
        parts.append(item.material)
    if item.formality:
        parts.append(item.formality)
    if item.style:
        parts.append(f"style: {', '.join(item.style)}")
    name = f'"{item.name}" ' if item.name else ""
    return f"- {name}{', '.join(str(p) for p in parts)}"


def _weather_text(weather: dict | None) -> str:
    if not isinstance(weather, dict) or weather.get("temperature") is None:
        return ""
    text = f"- Weather: {weather['temperature']}°C"
    if weather.get("feels_like") is not None:
        text += f" (feels like {weather['feels_like']}°C)"
    if weather.get("condition"):
        text += f", {weather['condition']}"
    if weather.get("precipitation_chance") is not None:
        text += f", {weather['precipitation_chance']}% chance of rain"
    return text


def build_summary_prompt(outfit: Outfit) -> str:
    items = [oi.item for oi in sorted(outfit.items, key=lambda x: x.position)]
    return SUMMARY_PROMPT.format(
        occasion=outfit.occasion,
        weather_text=_weather_text(outfit.weather_data),
        items_text="\n".join(_item_line(i) for i in items),
    )


def _item_ids(outfit: Outfit) -> set[UUID]:
    return {oi.item_id for oi in outfit.items}


class OutfitSummaryService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def refresh(self, user: User, outfit: Outfit) -> Outfit:
        """Rewrite the AI text for the outfit's current pieces. The caller commits."""
        require_internal_ai("text")
        items_before = _item_ids(outfit)
        preferences = user.preferences
        prompt = build_summary_prompt(outfit) + personal_prompt_block(preferences)
        endpoints = preferences.ai_endpoints if preferences and preferences.ai_endpoints else None
        ai_service = AIService(endpoints=endpoints)

        try:
            result = await ai_service.generate_text(prompt, return_metadata=True)
            data = RecommendationService(self.db)._parse_ai_response(result.content)
            if isinstance(data, list) and data:
                data = data[0]
            if isinstance(data, dict) and isinstance(data.get("outfits"), list) and data["outfits"]:
                data = data["outfits"][0]
            if not isinstance(data, dict):
                raise ValueError(f"Expected a JSON object, got {type(data).__name__}")
            headline = str(data.get("headline") or "").strip()
            tip = str(data.get("styling_tip") or "").strip()
            highlights = [str(h).strip() for h in (data.get("highlights") or []) if str(h).strip()][
                :3
            ]
            if not headline and not highlights and not tip:
                raise ValueError("The AI answer has no headline, highlights or tip")
        except Exception as e:
            code = generation_failure_code(e)
            if code == "SUGGESTION_FAILED":
                code = SummaryRefreshError.code
            logger.warning(f"Outfit summary refresh failed for {outfit.id} ({code}): {e}")
            failure = SummaryRefreshError(f"Outfit summary refresh failed: {e}")
            failure.code = code
            raise failure from e

        # The AI takes a while; if the pieces changed again meanwhile, this text is for the
        # old ones. Leave the outfit stale so the newer edit gets its own text.
        current = await self.db.execute(
            select(OutfitItem.item_id).where(OutfitItem.outfit_id == outfit.id)
        )
        if set(current.scalars().all()) != items_before:
            raise SummaryItemsChangedError("Outfit pieces changed while the summary was written")

        raw = dict(outfit.ai_raw_response) if isinstance(outfit.ai_raw_response, dict) else {}
        raw.update(
            {
                "headline": headline or None,
                "highlights": highlights,
                "styling_tip": tip or None,
                STALE_KEY: False,
                "summary_refreshed_at": datetime.now(UTC).isoformat(),
                "_summary_model": result.model,
            }
        )
        outfit.ai_raw_response = raw
        outfit.reasoning = headline or None
        outfit.style_notes = tip or None
        await self.db.flush()
        return await load_full_outfit(self.db, outfit.id)
