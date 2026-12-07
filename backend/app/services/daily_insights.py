"""Daily AI insights for the dashboard (Michael, 2026-12-07).

Once a day per user the AI reads the same app data as Ask AI (assistant_service.build_context)
plus this week's outfits and numbers, and writes a style summary of the week, a tip for the rest
of it and 2-4 insights of its own. The first dashboard visit of the day starts it in the
background (it takes about a minute with full thinking, longer than the tunnel lets a request
live), and the app polls until it is there. Meanwhile the app shows the last insights.

The text is stored per day (daily_insights); the charts next to it are counted on every read.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.insight import DailyInsight
from app.models.item import ClothingItem
from app.models.preference import UserPreference
from app.models.user import User
from app.services.ai_service import AIService, generation_failure_code, require_internal_ai
from app.services.week_insights import current_week, week_charts, week_days, week_stats
from app.utils.locale import language_name
from app.utils.prompts import json_object_from, load_prompt

logger = logging.getLogger(__name__)

PROMPT = load_prompt("daily_insights")
ICONS = frozenset({"sparkles", "palette", "shirt", "heart", "repeat", "sun", "calendar", "star"})
MAX_INSIGHTS = 4
MAX_ITEMS = 3
MAX_TEXT = 400


class InsightsFailedError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# --------------------------------------------------------------------------- the prompt


def _this_week_text(stats: dict, days, numbers: dict[UUID, int], charts: dict) -> str:
    lines = [
        f"THIS WEEK ({stats['week_start'].isoformat()} to {stats['week_end'].isoformat()}):",
        f"- Workdays (Mon-Fri) planned or worn: {stats['workdays_planned']}/5",
        (
            f"- AI suggestions this week: {stats['suggestions']}, "
            f"{stats['liked_percent']}% not waved away"
            if stats["suggestions"]
            else "- No AI suggestions asked for this week"
        ),
        f"- Compliments received this week: {stats['compliments']}",
        f"- Pieces marked as favourite this week: {stats['favorites']}",
        f"- New outfits this week: {stats['new_outfits']}",
        f"- Looks added to the Lookbook this week: {stats['lookbook_added']}",
    ]
    if days:
        lines.append("Outfits of the week's days:")
        for wd in days:
            refs = " ".join(
                f"[{numbers[oi.item_id]}]" for oi in wd.outfit.items if oi.item_id in numbers
            )
            state = "planned" if wd.planned else "worn"
            lines.append(
                f"- {wd.day.isoformat()} ({wd.day.strftime('%A')}), {state}, "
                f"{wd.outfit.occasion}: {refs}"
            )
        if charts["types"]:
            lines.append(
                "Types worn/planned this week: "
                + ", ".join(f"{t['key']} {t['percent']}%" for t in charts["types"])
            )
        if charts["colors"]:
            lines.append(
                "Colours worn/planned this week: "
                + ", ".join(f"{c['key']} {c['percent']}%" for c in charts["colors"])
            )
    else:
        lines.append("Nothing worn or planned this week yet.")
    return "\n".join(lines)


def _clean(text, limit: int = MAX_TEXT) -> str:
    return text.strip()[:limit] if isinstance(text, str) else ""


def parse_insights(content: str, items_by_number: dict[int, ClothingItem]) -> dict:
    data = json_object_from(content)
    if not data:
        raise InsightsFailedError("AI_ANSWER_UNREADABLE", "The AI's answer was not JSON")
    insights = []
    for raw in data.get("insights") or []:
        if not isinstance(raw, dict) or not _clean(raw.get("text")):
            continue
        ids: list[str] = []
        for number in raw.get("items") or []:
            try:
                item = items_by_number.get(int(number))
            except (TypeError, ValueError):
                continue
            if item is not None and str(item.id) not in ids:
                ids.append(str(item.id))
        icon = raw.get("icon")
        insights.append(
            {
                "icon": icon if icon in ICONS else "sparkles",
                "title": _clean(raw.get("title"), 80),
                "text": _clean(raw.get("text")),
                "item_ids": ids[:MAX_ITEMS],
            }
        )
    result = {
        "style_summary": _clean(data.get("style_summary")),
        "consider": _clean(data.get("consider")),
        "insights": insights[:MAX_INSIGHTS],
    }
    if not (result["style_summary"] or result["consider"] or result["insights"]):
        raise InsightsFailedError("AI_ANSWER_UNREADABLE", "The AI's answer was empty")
    return result


async def generate(db: AsyncSession, user: User) -> DailyInsight:
    """Write today's insights and store them. Runs in a background task with its own session."""
    from app.services.assistant_service import build_context

    require_internal_ai("text")
    context = await build_context(db, user)
    numbers = {item.id: n for n, item in context.items.items()}
    week = current_week(user)
    days = await week_days(db, user, week)
    stats = await week_stats(db, user)
    charts = week_charts(days)
    system = PROMPT.replace("<<LANGUAGE>>", language_name(user.locale))
    system += "\n\n=== THE USER'S APP DATA ===\n" + context.text
    prompt = _this_week_text(stats, days, numbers, charts) + "\n\nWrite today's insights."

    prefs = await db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    endpoints = prefs.ai_endpoints if prefs and prefs.ai_endpoints else None
    try:
        result = await AIService(endpoints=endpoints).generate_text(
            prompt, system_prompt=system, return_metadata=True
        )
    except Exception as e:
        code = generation_failure_code(e)
        raise InsightsFailedError(
            "INSIGHTS_FAILED" if code == "SUGGESTION_FAILED" else code, str(e)
        ) from e
    content = parse_insights(result.content, context.items)

    today = week.today
    await db.execute(
        insert(DailyInsight)
        .values(
            user_id=user.id,
            day=today,
            content=content,
            locale=user.locale,
            model=getattr(result, "model", None),
        )
        .on_conflict_do_update(
            constraint="uq_daily_insights_user_day",
            set_={"content": content, "locale": user.locale},
        )
    )
    await db.commit()
    return await latest(db, user.id, today)  # type: ignore[return-value]


async def latest(db: AsyncSession, user_id: UUID, on_or_before: date) -> DailyInsight | None:
    return await db.scalar(
        select(DailyInsight)
        .where(DailyInsight.user_id == user_id, DailyInsight.day <= on_or_before)
        .order_by(DailyInsight.day.desc())
        .limit(1)
    )


# --------------------------------------------------------------------------- the background job


@dataclass
class _Run:
    day: date
    task: asyncio.Task | None = None
    error_code: str | None = None
    tasks: set = field(default_factory=set)


_runs: dict[UUID, _Run] = {}


def status_of(user_id: UUID, today: date) -> tuple[str, str | None]:
    """("running" | "failed" | "idle", error code) of today's job for the user."""
    run = _runs.get(user_id)
    if run is None or run.day != today:
        return "idle", None
    if run.task is not None and not run.task.done():
        return "running", None
    if run.error_code:
        return "failed", run.error_code
    return "idle", None


def start(user_id: UUID, today: date, session_maker: async_sessionmaker) -> None:
    """Start writing today's insights unless that is already under way."""
    if status_of(user_id, today)[0] == "running":
        return
    run = _Run(day=today)
    _runs[user_id] = run

    async def work() -> None:
        try:
            async with session_maker() as db:
                user = await db.get(User, user_id)
                if user is not None:
                    await generate(db, user)
        except InsightsFailedError as e:
            logger.warning("Daily insights failed for %s (%s): %s", user_id, e.code, e)
            run.error_code = e.code
        except Exception as e:  # noqa: BLE001 - the app must hear about every failure
            code = getattr(e, "code", None)
            if not isinstance(code, str):
                logger.exception("Daily insights failed for %s", user_id)
                code = "INSIGHTS_FAILED"
            run.error_code = code

    run.task = asyncio.create_task(work())
