"""Ask AI: a small chat about the user's own wardrobe, and inspo pictures that are never stored.

Michael (2026-12-07): the AI knows the app's context (pieces, outfits, worn and planned days,
preferences, style, what it learned from likes and dislikes). After an answer it can offer an
inspo picture: the user's try-on photo wearing an outfit they own, with a piece they don't own
yet swapped in (for example an orange leather jacket), made by the try-on image model.

Nothing of this is stored: no table, no file. The chat lives in the app's memory and is sent
along with every question; an inspo picture is kept in this process's memory only until the
app fetches it (or JOB_TTL passes) and is then dropped.
"""

import asyncio
import base64
import json
import logging
import re
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, UserFeedback
from app.models.plan import OutfitPlan
from app.models.preference import UserPreference
from app.models.tryon import TryOnProfile
from app.models.user import User
from app.services import tryon_service as tryon
from app.services.ai_service import AIService, generation_failure_code, require_internal_ai
from app.services.compliments import complimented_counts
from app.services.image_service import ImageService
from app.services.outfit_service import disliked_clause
from app.services.recommendation_service import RecommendationService
from app.utils.errors import Coded
from app.utils.garment_vocabulary import ITEM_ROLE, TYPES, normalize_type
from app.utils.personal_context import color_season_of
from app.utils.prompts import load_prompt
from app.utils.signed_urls import sign_image_url
from app.utils.timezone import get_user_today

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = load_prompt("assistant")

MAX_HISTORY = 20
MAX_MESSAGE_CHARS = 2000
MAX_CONTEXT_ITEMS = 400
MAX_LOOKBOOK = 60
MAX_WORN_DAYS = 45
WORN_DAYS_BACK = 90
MAX_PLANNED = 21
MAX_DISLIKED = 15
MAX_NEW_PIECES = 3
MAX_DESCRIPTION_CHARS = 200
JOB_TTL_SECONDS = 15 * 60
MAX_CHOICES = 80

LANGUAGES = {
    "de": "German",
    "en": "English",
    "fr": "French",
    "it": "Italian",
    "ja": "Japanese",
    "ko": "Korean",
    "zh-CN": "Simplified Chinese",
    "zh-TW": "Traditional Chinese",
}


class AssistantError(Coded, RuntimeError):
    code = "ASSISTANT_FAILED"


class InspoNewPieceSkippedError(Coded, ValueError):
    """Every new piece is a shoe or accessory while "Include shoes and accessories" is off."""

    code = "INSPO_NEW_PIECE_SKIPPED"


class InspoNothingNewError(Coded, ValueError):
    code = "INSPO_NOTHING_NEW"


# --------------------------------------------------------------------------- the context


def _item_line(num: int, item: ClothingItem, complimented: int = 0) -> str:
    parts = [f"{item.subtype} ({item.type})" if item.subtype else item.type]
    if item.colors and len(item.colors) > 1:
        parts.append(f"colors: {', '.join(item.colors)}")
    elif item.primary_color:
        parts.append(item.primary_color)
    if item.pattern and item.pattern != "solid":
        parts.append(item.pattern)
    for value in (item.material, item.formality, item.brand):
        if value:
            parts.append(str(value))
    if item.style:
        parts.append(f"style: {', '.join(item.style)}")
    if item.season:
        parts.append(f"season: {', '.join(item.season)}")
    parts.append(f"worn {item.wear_count or 0}x")
    if item.last_worn_at:
        parts.append(f"last worn {item.last_worn_at.isoformat()}")
    if item.favorite:
        parts.append("favorite")
    if complimented:
        # Someone complimented the person in it (counted per piece, app/services/compliments.py).
        parts.append(f"complimented {complimented}x")
    name = f'"{item.name}" ' if item.name else ""
    return f"[{num}] {name}{' | '.join(parts)}"


def _outfit_refs(outfit: Outfit, numbers: dict[UUID, int]) -> str:
    refs = [f"[{numbers[oi.item_id]}]" for oi in outfit.items if oi.item_id in numbers]
    return " ".join(refs)


def _outfit_name(outfit: Outfit) -> str | None:
    raw = outfit.ai_raw_response if isinstance(outfit.ai_raw_response, dict) else {}
    return outfit.name or raw.get("headline") or None


def _outfit_title(outfit: Outfit) -> str:
    raw = outfit.ai_raw_response if isinstance(outfit.ai_raw_response, dict) else {}
    title = outfit.name or raw.get("headline") or ""
    return f' "{title}"' if title else ""


def _wardrobe_stats(items: list[ClothingItem]) -> list[str]:
    colors: Counter[str] = Counter()
    worn_colors: Counter[str] = Counter()
    types: Counter[str] = Counter()
    for item in items:
        if item.primary_color:
            colors[item.primary_color] += 1
            worn_colors[item.primary_color] += item.wear_count or 0
        types[item.type] += 1
    lines = []
    if colors:
        lines.append(
            "- Pieces per main colour: "
            + ", ".join(f"{c} {n} (worn {worn_colors[c]}x)" for c, n in colors.most_common())
        )
    if types:
        lines.append("- Pieces per type: " + ", ".join(f"{t} {n}" for t, n in types.most_common()))
    return lines


@dataclass
class ChatContext:
    text: str
    items: dict[int, ClothingItem]
    outfits: dict[str, Outfit]

    @property
    def number_of(self) -> dict[UUID, int]:
        return {item.id: n for n, item in self.items.items()}


async def _ready_items(db: AsyncSession, user_id: UUID) -> list[ClothingItem]:
    rows = await db.execute(
        select(ClothingItem)
        .where(
            ClothingItem.user_id == user_id,
            ClothingItem.is_archived.is_(False),
            ClothingItem.status == ItemStatus.ready,
        )
        .order_by(ClothingItem.type, ClothingItem.created_at)
        .limit(MAX_CONTEXT_ITEMS)
    )
    return list(rows.scalars())


def _with_items():
    return selectinload(Outfit.items)


async def build_context(db: AsyncSession, user: User) -> ChatContext:
    today = get_user_today(user)
    items = await _ready_items(db, user.id)
    by_number = dict(enumerate(items, 1))
    numbers = {item.id: n for n, item in by_number.items()}
    outfits: dict[str, Outfit] = {}

    def outfit_label(outfit: Outfit) -> str:
        label = f"O{len(outfits) + 1}"
        outfits[label] = outfit
        return label

    sections = [f"TODAY: {today.isoformat()} ({today.strftime('%A')})"]
    if user.location_name:
        sections.append(f"LOCATION: {user.location_name}")

    # Preferences, style profile, body, learned likes: the same lines outfit suggestions use.
    prefs = await db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    rec = RecommendationService(db)
    learned = await rec._get_learned_preferences(user.id)
    pref_text = rec._format_preferences_for_prompt(
        prefs, learned, body_measurements=getattr(user, "body_measurements", None)
    ).strip()
    extra_prefs = []
    occasion_prefs = (prefs.occasion_preferences if prefs else None) or {}
    # A set colour type and "about me" are already in pref_text (personal_prompt_lines).
    if color_season_of(prefs) is None:
        extra_prefs.append(
            "- Personal colour type: not set in the app. If colour analysis matters, reason from "
            "the colours they own, wear most and like, and say that they can set their colour "
            "type in Settings."
        )
    gap = occasion_prefs.get("gap_report") if isinstance(occasion_prefs, dict) else None
    if isinstance(gap, list) and gap:
        occ = ", ".join(
            f"{g.get('occasion')} {g.get('days_per_week')} days/week"
            for g in gap
            if isinstance(g, dict) and g.get("occasion")
        )
        if occ:
            extra_prefs.append(f"- Typical week: {occ}")
    sections.append((pref_text or "USER PREFERENCES:") + "\n" + "\n".join(extra_prefs))

    compliments = await complimented_counts(db, user.id)
    if items:
        sections.append(
            f"WARDROBE ({len(items)} pieces, [number] = piece):\n"
            + "\n".join(_item_line(n, i, compliments.get(i.id, 0)) for n, i in by_number.items())
            + "\n\nWARDROBE STATS:\n"
            + "\n".join(_wardrobe_stats(items))
        )
    else:
        sections.append("WARDROBE: empty so far.")

    # Saved looks (Lookbook): outfits not tied to a day, without the disliked ones.
    lookbook = (
        await db.execute(
            select(Outfit)
            .where(
                Outfit.user_id == user.id,
                Outfit.scheduled_for.is_(None),
                ~disliked_clause(),
            )
            .options(_with_items())
            .order_by(Outfit.created_at.desc())
            .limit(MAX_LOOKBOOK)
        )
    ).scalars()
    lines = []
    for outfit in lookbook:
        refs = _outfit_refs(outfit, numbers)
        if refs:
            lines.append(
                f"{outfit_label(outfit)}{_outfit_title(outfit)} ({outfit.occasion}): {refs}"
            )
    if lines:
        sections.append("SAVED LOOKS (Lookbook, [O-number] = outfit):\n" + "\n".join(lines))

    worn = (
        await db.execute(
            select(Outfit)
            .join(UserFeedback, UserFeedback.outfit_id == Outfit.id)
            .where(
                Outfit.user_id == user.id,
                Outfit.scheduled_for.is_not(None),
                Outfit.scheduled_for <= today,
                Outfit.scheduled_for >= today - timedelta(days=WORN_DAYS_BACK),
                UserFeedback.worn_at.is_not(None),
                UserFeedback.actually_worn.is_not(False),
            )
            .options(_with_items(), selectinload(Outfit.feedback))
            .order_by(Outfit.scheduled_for.desc())
            .limit(MAX_WORN_DAYS)
        )
    ).scalars()
    # Days the person gave an extra thumbs up (dashboard / calendar, day_reactions.py).
    from app.models.plan import DayReaction

    thumbs_up = set(
        (
            await db.execute(
                select(DayReaction.day).where(
                    DayReaction.user_id == user.id, DayReaction.liked.is_(True)
                )
            )
        ).scalars()
    )
    lines = []
    for outfit in worn:
        refs = _outfit_refs(outfit, numbers)
        if refs:
            rating = outfit.feedback.rating if outfit.feedback else None
            rated = f", rated {rating}/5" if rating else ""
            if outfit.scheduled_for in thumbs_up:
                rated += ", thumbs up"
            lines.append(
                f"{outfit_label(outfit)} worn {outfit.scheduled_for.isoformat()} "
                f"({outfit.occasion}{rated}): {refs}"
            )
    if lines:
        sections.append(f"WORN DAYS (last {WORN_DAYS_BACK} days):\n" + "\n".join(lines))

    plans = (
        await db.execute(
            select(OutfitPlan)
            .where(OutfitPlan.user_id == user.id, OutfitPlan.day >= today)
            .options(selectinload(OutfitPlan.outfit).selectinload(Outfit.items))
            .order_by(OutfitPlan.day)
            .limit(MAX_PLANNED)
        )
    ).scalars()
    lines = []
    for plan in plans:
        refs = _outfit_refs(plan.outfit, numbers)
        if refs:
            lines.append(
                f"{outfit_label(plan.outfit)} planned {plan.day.isoformat()} "
                f"({plan.outfit.occasion}): {refs}"
            )
    if lines:
        sections.append("PLANNED DAYS:\n" + "\n".join(lines))

    disliked = (
        await db.execute(
            select(Outfit)
            .where(Outfit.user_id == user.id, disliked_clause())
            .options(_with_items())
            .order_by(Outfit.created_at.desc())
            .limit(MAX_DISLIKED)
        )
    ).scalars()
    lines = [r for r in (_outfit_refs(o, numbers) for o in disliked) if r]
    if lines:
        sections.append(
            "COMBINATIONS THE USER DISLIKED (these pieces together didn't work):\n"
            + "\n".join(f"- {r}" for r in lines)
        )

    return ChatContext(text="\n\n".join(sections), items=by_number, outfits=outfits)


# --------------------------------------------------------------------------- the answer


def _parse_answer(content: str) -> dict:
    text = (content or "").strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(text[start : end + 1])
            if isinstance(data, dict) and isinstance(data.get("answer"), str):
                return data
        except ValueError:
            pass
    # Not the JSON asked for: show what the AI wrote, without a picture offer.
    if not text:
        raise ValueError("The AI answered with nothing")
    return {"answer": text, "inspo": None}


def _thumb(item: ClothingItem) -> str | None:
    return sign_image_url(item.thumbnail_path or item.image_path)


def _clean_new_pieces(raw) -> list[dict]:
    pieces = []
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict):
            continue
        piece_type = normalize_type(entry.get("type")) or ""
        description = " ".join(str(entry.get("description") or "").split())
        if piece_type not in TYPES or not description:
            continue
        pieces.append({"type": piece_type, "description": description[:MAX_DESCRIPTION_CHARS]})
    return pieces[:MAX_NEW_PIECES]


def _resolve_inspo(raw, context: ChatContext) -> dict | None:
    """The AI's picture plan, with numbers turned into the user's own pieces."""
    if not isinstance(raw, dict):
        return None
    new_pieces = _clean_new_pieces(raw.get("new_pieces"))
    keep_ids: list[UUID] = []
    for value in raw.get("keep_items") or []:
        try:
            item = context.items.get(int(str(value).strip("[] ")))
        except ValueError:
            item = None
        if item is not None and item.id not in keep_ids:
            keep_ids.append(item.id)
    if not new_pieces:
        return None
    base = context.outfits.get(str(raw.get("base_outfit") or "").strip("[] ").upper())
    keep = [i for i in context.items.values() if i.id in keep_ids]
    keep.sort(key=lambda i: keep_ids.index(i.id))
    return {
        "title": str(raw.get("title") or "").strip()[:120] or None,
        "base_outfit_id": str(base.id) if base else None,
        "base_outfit_name": _outfit_name(base) if base else None,
        "keep_items": [
            {"id": str(i.id), "type": i.type, "name": i.name, "thumbnail_url": _thumb(i)}
            for i in keep[: tryon.MAX_GARMENTS]
        ],
        "new_pieces": new_pieces,
    }


def _history_messages(history: list[dict], context: ChatContext) -> list[dict]:
    """Earlier turns as the model sees them: its own turns in the JSON it answered with."""
    numbers = context.number_of
    messages = []
    for turn in history[-MAX_HISTORY:]:
        content = str(turn.get("content") or "")[: MAX_MESSAGE_CHARS * 2]
        if turn.get("role") == "assistant":
            inspo = turn.get("inspo") if isinstance(turn.get("inspo"), dict) else None
            plan = None
            if inspo:
                plan = {
                    "title": inspo.get("title"),
                    "keep_items": [
                        numbers[UUID(str(i))]
                        for i in inspo.get("keep_item_ids") or []
                        if _is_uuid(i) and UUID(str(i)) in numbers
                    ],
                    "new_pieces": _clean_new_pieces(inspo.get("new_pieces")),
                }
            messages.append(
                {
                    "role": "assistant",
                    "content": json.dumps({"answer": content, "inspo": plan}, ensure_ascii=False),
                }
            )
        else:
            messages.append({"role": "user", "content": content[:MAX_MESSAGE_CHARS]})
    return messages


def _is_uuid(value) -> bool:
    try:
        UUID(str(value))
        return True
    except ValueError:
        return False


async def answer(db: AsyncSession, user_id: UUID, message: str, history: list[dict]) -> dict:
    """Runs in a background job with its own session (the request is long gone by then)."""
    require_internal_ai("text")
    user = await db.get(User, user_id)
    if user is None:
        raise AssistantError("User not found")
    context = await build_context(db, user)
    language = LANGUAGES.get(user.locale or "", "English")
    system = SYSTEM_PROMPT.replace("<<LANGUAGE>>", language).replace("<<TYPES>>", ", ".join(TYPES))
    system += "\n\n=== THE USER'S APP DATA ===\n" + context.text
    prefs = await db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    endpoints = prefs.ai_endpoints if prefs and prefs.ai_endpoints else None
    try:
        result = await AIService(endpoints=endpoints).generate_text(
            message[:MAX_MESSAGE_CHARS],
            system_prompt=system,
            return_metadata=True,
            history=_history_messages(history, context),
        )
        data = _parse_answer(result.content)
    except Exception as e:
        code = generation_failure_code(e)
        logger.warning(f"Ask AI failed for {user.id} ({code}): {e}")
        failure = AssistantError(f"Ask AI failed: {e}")
        failure.code = "ASSISTANT_FAILED" if code == "SUGGESTION_FAILED" else code
        raise failure from e
    inspo = _resolve_inspo(data.get("inspo"), context)
    return {
        "answer": data["answer"].strip(),
        "inspo": inspo,
        "make_inspo_now": bool(inspo and data.get("make_inspo_now")),
    }


# --------------------------------------------------------------------------- inspo pictures


# A new piece takes the place of the owned pieces in its slot: a new jacket replaces the
# outfit's jacket, a new dress its top and bottom. Accessories add up instead.
# Mirrored in frontend/lib/tryon-pieces.ts (replacedRoles).
_REPLACES = {
    "full_body": {"full_body", "suit", "bottom", "base_top", "mid_layer"},
    "suit": {"full_body", "suit", "bottom", "base_top", "mid_layer", "outer_layer"},
    "bottom": {"bottom", "full_body", "suit"},
    "base_top": {"base_top", "full_body", "suit"},
}
_ADDS_UP = {"accessory"}


def replaced_roles(new_roles) -> set[str]:
    gone: set[str] = set()
    for role in new_roles:
        if role and role not in _ADDS_UP:
            gone |= _REPLACES.get(role, {role})
    return gone


def _dressable(role: str | None, include_extras: bool) -> bool:
    return role in tryon.ROLE_LAYER_ORDER or (include_extras and role in tryon.EXTRA_ROLES)


def _layer(role: str | None) -> float:
    return {**tryon.ROLE_LAYER_ORDER, **tryon.EXTRA_LAYER_ORDER}.get(role or "", 99)


async def plan_inspo(
    db: AsyncSession,
    user: User,
    keep_item_ids: list[UUID],
    new_pieces: list[dict],
    include_extras: bool,
) -> tuple[list[tryon.GarmentInput], str]:
    """The garments for an inspo picture, with the same rule as every try-on: shoes, socks,
    tights, ties and accessories only with include_extras. New pieces come first when the
    image model's limit is reached, since they are the point of the picture."""
    new = _clean_new_pieces(new_pieces)
    if not new:
        raise InspoNothingNewError("No new piece to show")
    dressed_new = [p for p in new if _dressable(ITEM_ROLE.get(p["type"]), include_extras)]
    if not dressed_new:
        raise InspoNewPieceSkippedError("The new piece is a shoe or accessory")

    owned: list[ClothingItem] = []
    if keep_item_ids:
        rows = await db.execute(
            select(ClothingItem).where(
                and_(ClothingItem.id.in_(keep_item_ids), ClothingItem.user_id == user.id)
            )
        )
        owned = list(rows.scalars())
    room = tryon.MAX_GARMENTS - len(dressed_new)
    wearable, _ = tryon.tryable_items(owned, include_extras)
    # A swapped-in piece replaces the owned piece in the same slot (one jacket, not two).
    gone = replaced_roles(ITEM_ROLE.get(p["type"]) for p in dressed_new)
    wearable = [i for i in wearable if ITEM_ROLE.get(i.type) not in gone]
    wearable = wearable[:room]

    images = ImageService()
    garments = [
        tryon.GarmentInput(
            images.get_image_path(i.image_path), tryon.garment_label(i), ITEM_ROLE.get(i.type)
        )
        for i in wearable
        if images.get_image_path(i.image_path).exists()
    ] + [
        tryon.GarmentInput(
            None, f"{p['description']} ({p['type'].replace('-', ' ')})", ITEM_ROLE.get(p["type"])
        )
        for p in dressed_new
    ]
    garments.sort(key=lambda g: _layer(g.role))
    category = tryon.category_for_roles(g.role for g in garments)
    return garments, category


# --------------------------------------------------------------------------- jobs in memory


@dataclass
class Job:
    id: str
    user_id: UUID
    kind: str
    created: float = field(default_factory=time.monotonic)
    status: str = "running"
    result: dict | None = None
    error_code: str | None = None
    error_params: dict | None = None
    task: asyncio.Task | None = None


_jobs: dict[str, Job] = {}


class AssistantBusyError(Coded, RuntimeError):
    code = "ASSISTANT_BUSY"


def _purge() -> None:
    now = time.monotonic()
    for job_id, job in list(_jobs.items()):
        if now - job.created > JOB_TTL_SECONDS:
            if job.task and not job.task.done():
                job.task.cancel()
            _jobs.pop(job_id, None)


def start_job(user_id: UUID, kind: str, work) -> Job:
    """Runs work() in the background; the app polls get_job. One job of a kind per user."""
    _purge()
    if any(
        j.user_id == user_id and j.kind == kind and j.status == "running" for j in _jobs.values()
    ):
        raise AssistantBusyError("Wait until the current answer is ready")
    job = Job(id=uuid.uuid4().hex, user_id=user_id, kind=kind)
    _jobs[job.id] = job

    async def runner() -> None:
        try:
            job.result = await work()
            job.status = "done"
        except Exception as e:  # noqa: BLE001 - the app must hear about every failure
            job.status = "failed"
            if isinstance(e, Coded):
                job.error_code = e.code
                job.error_params = getattr(e, "params", None) or None
            else:
                logger.exception("Ask AI %s job failed", kind)
                job.error_code = "ASSISTANT_FAILED"

    job.task = asyncio.create_task(runner())
    return job


def get_job(user_id: UUID, job_id: str) -> Job | None:
    """The job, once; a finished one is forgotten as soon as the app has it."""
    _purge()
    job = _jobs.get(job_id)
    if job is None or job.user_id != user_id:
        return None
    if job.status != "running":
        _jobs.pop(job_id, None)
    return job


async def make_inspo(person_path, garments, category) -> dict:
    jpeg, model = await tryon.generate_image(
        person_path, garments, category, prompt=tryon.build_inspo_prompt(category, garments)
    )
    return {
        "image": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode(),
        "model": model,
    }


async def profile_photo(db: AsyncSession, user_id: UUID):
    profile = await db.get(TryOnProfile, user_id)
    if profile is None:
        return None
    path = tryon.absolute(profile.photo_path)
    return path if path.exists() else None


# --------------------------------------------------------------------------- outfit choices


async def outfit_choices(db: AsyncSession, user: User) -> list[dict]:
    """Outfits the user can put the new piece on instead of the AI's pick: saved looks, worn
    days and planned days, newest first, each set of pieces once."""
    today = get_user_today(user)
    seen: set[frozenset] = set()
    choices: list[dict] = []

    def add(outfit: Outfit, kind: str, day=None) -> None:
        items = [
            oi.item
            for oi in sorted(outfit.items, key=lambda x: x.position)
            if oi.item and not oi.item.is_archived and oi.item.status == ItemStatus.ready
        ]
        key = frozenset(i.id for i in items)
        if not items or key in seen or len(choices) >= MAX_CHOICES:
            return
        seen.add(key)
        choices.append(
            {
                "id": str(outfit.id),
                "name": _outfit_name(outfit),
                "occasion": outfit.occasion,
                "kind": kind,
                "day": day.isoformat() if day else None,
                "items": [
                    {"id": str(i.id), "type": i.type, "name": i.name, "thumbnail_url": _thumb(i)}
                    for i in items
                ],
            }
        )

    item_options = selectinload(Outfit.items).selectinload(OutfitItem.item)
    planned = await db.execute(
        select(OutfitPlan)
        .where(OutfitPlan.user_id == user.id, OutfitPlan.day >= today)
        .options(selectinload(OutfitPlan.outfit).options(item_options))
        .order_by(OutfitPlan.day)
        .limit(MAX_PLANNED)
    )
    lookbook = await db.execute(
        select(Outfit)
        .where(Outfit.user_id == user.id, Outfit.scheduled_for.is_(None), ~disliked_clause())
        .options(item_options)
        .order_by(Outfit.created_at.desc())
        .limit(MAX_LOOKBOOK)
    )
    for outfit in lookbook.scalars():
        add(outfit, "lookbook")
    worn = await db.execute(
        select(Outfit)
        .join(UserFeedback, UserFeedback.outfit_id == Outfit.id)
        .where(
            Outfit.user_id == user.id,
            Outfit.scheduled_for.is_not(None),
            Outfit.scheduled_for <= today,
            Outfit.scheduled_for >= today - timedelta(days=WORN_DAYS_BACK),
            UserFeedback.worn_at.is_not(None),
            UserFeedback.actually_worn.is_not(False),
        )
        .options(item_options)
        .order_by(Outfit.scheduled_for.desc())
        .limit(MAX_WORN_DAYS)
    )
    for outfit in worn.scalars():
        add(outfit, "worn", outfit.scheduled_for)
    for plan in planned.scalars():
        add(plan.outfit, "planned", plan.day)
    return choices
