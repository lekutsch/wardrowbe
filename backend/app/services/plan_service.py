"""Planning outfits for days, and turning a plan into a wear once the day came.

The rules, in one place:

- A plan says "this look on that day". It is not an outfit record, so nothing that counts wears
  (wear counts, the "Worn" tag, history, statistics, gap report, family feed) sees it.
- One plan per day. Planning a taken day fails with PLAN_DAY_TAKEN unless the caller says to
  replace. A day on which something was already worn is taken as well; replacing it takes the
  wear back, as removing the "Worn" tag does.
- Days can be planned from today up to PLAN_DAYS_AHEAD days ahead. Earlier days are logged as
  worn instead ("Log what I wore").
- Only a confirmed day counts as worn: answering "wore" makes a dated wear record of the look on
  the plan's day and records one wear per piece for that day.
- Whatever records a wear on a day settles that day's plan (wear check answer, log, feedback).
- A plan follows its look: edits show, and when the look's record is deleted the plan moves to
  another record with the same pieces, or goes when none is left.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.outfit import (
    FamilyOutfitRating,
    Outfit,
    OutfitItem,
    OutfitStatus,
    UserFeedback,
)
from app.models.plan import OutfitPlan
from app.models.user import User
from app.services.item_service import ItemService
from app.utils.errors import Coded
from app.utils.timezone import get_user_now, get_user_today

PLAN_DAYS_AHEAD = 365
# The wear check asks about plans of the last week, and from this hour about today's too.
CHECK_DAYS_BACK = 7
ASK_TODAY_FROM_HOUR = 17

ANSWER_WORE = "wore"
ANSWER_NOT_THIS = "not_this"
ANSWER_SOMETHING_ELSE = "something_else"

# Suggestions that were not answered yet; choosing one for a day accepts it.
_OPEN_STATUSES = (
    OutfitStatus.pending,
    OutfitStatus.sent,
    OutfitStatus.viewed,
    OutfitStatus.skipped,
    OutfitStatus.expired,
)


class PlanNotFoundError(Coded, LookupError):
    code = "PLAN_NOT_FOUND"


class PlanLookNotFoundError(Coded, LookupError):
    code = "OUTFIT_NOT_FOUND"


class PlanDayOutOfRangeError(Coded, ValueError):
    code = "PLAN_DAY_OUT_OF_RANGE"


class PlanLookEmptyError(Coded, ValueError):
    code = "PLAN_LOOK_EMPTY"


class PlanDayTakenError(Coded, ValueError):
    """The day already has a plan or a worn outfit; GET /plans/day/{day} shows which."""

    code = "PLAN_DAY_TAKEN"


class PlanNotDueError(Coded, ValueError):
    code = "PLAN_NOT_DUE"


class WearInFutureError(Coded, ValueError):
    code = "WEAR_DATE_IN_FUTURE"


def _full_outfit_options():
    return (
        selectinload(Outfit.items).selectinload(OutfitItem.item),
        selectinload(Outfit.feedback),
        selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
    )


def _plan_query():
    return select(OutfitPlan).options(
        selectinload(OutfitPlan.outfit).options(*_full_outfit_options())
    )


def is_worn_record(outfit: Outfit) -> bool:
    fb = outfit.feedback
    return fb is not None and fb.worn_at is not None and fb.actually_worn is not False


def ensure_not_future(user: User, day: date) -> None:
    """Nothing can be worn on a day that has not come yet; such a day is planned instead."""
    if day > get_user_today(user):
        raise WearInFutureError("a day in the future can be planned, not worn")


@dataclass
class DayOutfits:
    plan: OutfitPlan | None
    worn: list[Outfit]


class PlanService:
    def __init__(self, db: AsyncSession):
        self.db = db

    # ---- reading -------------------------------------------------------------------------

    async def list_plans(
        self, user_id: UUID, date_from: date | None = None, date_to: date | None = None
    ) -> list[OutfitPlan]:
        clauses = [OutfitPlan.user_id == user_id]
        if date_from is not None:
            clauses.append(OutfitPlan.day >= date_from)
        if date_to is not None:
            clauses.append(OutfitPlan.day <= date_to)
        rows = await self.db.execute(_plan_query().where(and_(*clauses)).order_by(OutfitPlan.day))
        return list(rows.scalars().unique().all())

    async def get_plan(
        self, user_id: UUID, plan_id: UUID, *, lock: bool = False, fresh: bool = False
    ) -> OutfitPlan:
        query = _plan_query().where(OutfitPlan.id == plan_id, OutfitPlan.user_id == user_id)
        if fresh:
            query = query.execution_options(populate_existing=True)
        if lock:
            query = query.with_for_update(of=OutfitPlan)
        plan = (await self.db.execute(query)).scalar_one_or_none()
        if plan is None:
            raise PlanNotFoundError("plan not found")
        return plan

    async def plan_for_day(self, user_id: UUID, day: date) -> OutfitPlan | None:
        rows = await self.db.execute(
            _plan_query().where(OutfitPlan.user_id == user_id, OutfitPlan.day == day)
        )
        return rows.scalar_one_or_none()

    async def worn_on_day(self, user_id: UUID, day: date) -> list[Outfit]:
        rows = await self.db.execute(
            select(Outfit)
            .join(UserFeedback, UserFeedback.outfit_id == Outfit.id)
            .where(
                Outfit.user_id == user_id,
                Outfit.scheduled_for == day,
                UserFeedback.worn_at.is_not(None),
                UserFeedback.actually_worn.is_not(False),
            )
            .options(*_full_outfit_options())
            .order_by(Outfit.created_at.desc())
        )
        return list(rows.scalars().unique().all())

    async def day_outfits(self, user_id: UUID, day: date) -> DayOutfits:
        return DayOutfits(
            plan=await self.plan_for_day(user_id, day), worn=await self.worn_on_day(user_id, day)
        )

    async def due_plans(self, user: User) -> list[OutfitPlan]:
        """Plans whose day came and that wait for "Did you wear it?", newest day first."""
        now = get_user_now(user)
        today = now.date()
        last = today if now.hour >= ASK_TODAY_FROM_HOUR else today - timedelta(days=1)
        rows = await self.db.execute(
            _plan_query()
            .where(
                OutfitPlan.user_id == user.id,
                OutfitPlan.day >= today - timedelta(days=CHECK_DAYS_BACK),
                OutfitPlan.day <= last,
            )
            .order_by(OutfitPlan.day.desc())
        )
        return list(rows.scalars().unique().all())

    async def planned_days_by_outfit(self, user_id: UUID, outfit_ids: list[UUID]) -> dict:
        """Days each of these records is planned for, from today on, keyed by outfit id."""
        if not outfit_ids:
            return {}
        rows = await self.db.execute(
            select(OutfitPlan.outfit_id, OutfitPlan.day)
            .where(OutfitPlan.user_id == user_id, OutfitPlan.outfit_id.in_(outfit_ids))
            .order_by(OutfitPlan.day)
        )
        result: dict[UUID, list[date]] = {}
        for outfit_id, day in rows.all():
            result.setdefault(outfit_id, []).append(day)
        return result

    # ---- planning ------------------------------------------------------------------------

    async def _lock_user(self, user_id: UUID) -> None:
        # Serialises plan changes of one user so that two taps cannot both take a free day.
        await self.db.execute(select(User.id).where(User.id == user_id).with_for_update())

    async def _load_look(self, user_id: UUID, outfit_id: UUID) -> Outfit:
        look = (
            await self.db.execute(
                select(Outfit)
                .where(Outfit.id == outfit_id, Outfit.user_id == user_id)
                .options(*_full_outfit_options())
            )
        ).scalar_one_or_none()
        if look is None:
            raise PlanLookNotFoundError("outfit not found")
        if not look.items:
            raise PlanLookEmptyError("the outfit has no pieces left")
        return look

    def _check_plannable_day(self, user: User, day: date) -> None:
        today = get_user_today(user)
        if day < today or day > today + timedelta(days=PLAN_DAYS_AHEAD):
            raise PlanDayOutOfRangeError("plans are for today and the days ahead")

    async def _take_day(
        self, user: User, day: date, replace: bool, keep_plan_id: UUID | None = None
    ) -> None:
        """Make the day free for a new plan, or raise PlanDayTakenError."""
        existing = await self.plan_for_day(user.id, day)
        if existing is not None and existing.id != keep_plan_id:
            if not replace:
                raise PlanDayTakenError("the day already has a plan")
            await self.db.delete(existing)
            await self.db.flush()
        worn = await self.worn_on_day(user.id, day)
        if worn:
            if not replace:
                raise PlanDayTakenError("something was already worn that day")
            await self.unwear_day(user.id, worn)

    async def unwear_day(self, user_id: UUID, worn: list[Outfit]) -> None:
        """Take back what was worn on a day: a record that is only the wear goes, others stay
        as not worn. The pieces' wear counts follow, as when the "Worn" tag is removed."""
        from app.services.outfit_groups import TAG_WORN, outfit_tags

        await ItemService(self.db).forget_outfit_wears(user_id, [o.id for o in worn])
        for outfit in worn:
            if outfit_tags(outfit) == [TAG_WORN]:
                await self.release_looks(user_id, [outfit.id])
                await self.db.delete(outfit)
            else:
                outfit.feedback.worn_at = None
                outfit.feedback.actually_worn = False
        await self.db.flush()

    def _accept_suggestion(self, look: Outfit) -> None:
        # Choosing a suggestion is accepting it, as "Wear this" always was.
        if look.status in _OPEN_STATUSES:
            look.status = OutfitStatus.accepted
            look.responded_at = datetime.utcnow()
            if look.feedback is not None and look.feedback.accepted is None:
                look.feedback.accepted = True

    async def plan(
        self, user: User, outfit_id: UUID, day: date, *, replace: bool = False
    ) -> OutfitPlan:
        self._check_plannable_day(user, day)
        await self._lock_user(user.id)
        look = await self._load_look(user.id, outfit_id)
        existing = await self.plan_for_day(user.id, day)
        if existing is not None and existing.outfit_id == look.id:
            return existing
        await self._take_day(user, day, replace)
        plan = OutfitPlan(user_id=user.id, day=day, outfit_id=look.id)
        self.db.add(plan)
        self._accept_suggestion(look)
        await self.db.flush()
        return await self.get_plan(user.id, plan.id)

    async def move(
        self,
        user: User,
        plan_id: UUID,
        *,
        day: date | None = None,
        outfit_id: UUID | None = None,
        replace: bool = False,
    ) -> OutfitPlan:
        """Move a plan to another day, swap its look, or both."""
        await self._lock_user(user.id)
        plan = await self.get_plan(user.id, plan_id, lock=True)
        # Every check comes before any change, so a refused move changes nothing.
        moving = day is not None and day != plan.day
        swapping = outfit_id is not None and outfit_id != plan.outfit_id
        if moving:
            self._check_plannable_day(user, day)
        look = None
        if swapping:
            # A swap keeps the day: the day was planned, so only the past is out of range.
            if not moving and plan.day < get_user_today(user):
                raise PlanDayOutOfRangeError("a past day is answered, not changed")
            look = await self._load_look(user.id, outfit_id)
        if moving:
            await self._take_day(user, day, replace, keep_plan_id=plan.id)
            plan.day = day
        if look is not None:
            plan.outfit_id = look.id
            self._accept_suggestion(look)
        await self.db.flush()
        return await self.get_plan(user.id, plan_id, fresh=True)

    async def remove(self, user: User, plan_id: UUID) -> None:
        plan = await self.get_plan(user.id, plan_id, lock=True)
        await self.db.delete(plan)
        await self.db.flush()

    # ---- the day came --------------------------------------------------------------------

    async def answer(
        self, user: User, plan_id: UUID, answer: str, item_ids: list[UUID] | None = None
    ) -> Outfit | None:
        """Settle a plan whose day came. Returns the wear record, if one was made."""
        from app.services.studio_service import StudioService

        plan = await self.get_plan(user.id, plan_id, lock=True)
        day = plan.day
        if day > get_user_today(user):
            raise PlanNotDueError("the day has not come yet")
        look = plan.outfit
        studio = StudioService(self.db)

        wear: Outfit | None = None
        if answer == ANSWER_WORE:
            if not look.items:
                raise PlanLookEmptyError("the outfit has no pieces left")
            wear = await studio.wear_copy(user, look, day)
        elif answer == ANSWER_SOMETHING_ELSE:
            if not item_ids:
                raise ValueError("pick what you wore instead")
            wear = await studio.log_worn(user, list(dict.fromkeys(item_ids)), day, look.occasion)
            self._note_not_worn(look, day, item_ids)
        elif answer == ANSWER_NOT_THIS:
            self._note_not_worn(look, day, None)
        else:
            raise ValueError(f"unknown answer {answer}")

        await self.db.delete(plan)
        await self.db.flush()
        return wear

    def _note_not_worn(self, look: Outfit, day: date, instead: list[UUID] | None) -> None:
        # A suggestion made for this very day keeps the answer, as the wear check did before
        # plans existed; the learning reads it. A lookbook look is not about one day.
        if look.scheduled_for != day or look.feedback is None or is_worn_record(look):
            return
        look.feedback.actually_worn = False
        if instead:
            look.feedback.wore_instead_items = [str(i) for i in instead]

    async def settle_day(self, user_id: UUID, day: date) -> None:
        """Something was recorded as worn on this day, so its plan is done."""
        await self.db.execute(
            delete(OutfitPlan).where(OutfitPlan.user_id == user_id, OutfitPlan.day == day)
        )

    # ---- records going away --------------------------------------------------------------

    async def release_looks(self, user_id: UUID, outfit_ids: list[UUID]) -> None:
        """Before records are deleted: their plans move to a record with the same pieces that
        stays (lookbook first), or go with them."""
        if not outfit_ids:
            return
        removed = set(outfit_ids)
        plans = (
            (
                await self.db.execute(
                    select(OutfitPlan).where(
                        OutfitPlan.user_id == user_id, OutfitPlan.outfit_id.in_(outfit_ids)
                    )
                )
            )
            .scalars()
            .all()
        )
        if not plans:
            return
        item_sets = await self._item_sets(user_id)
        for plan in plans:
            pieces = item_sets.get(plan.outfit_id, (frozenset(), None, None))[0]
            candidates = [
                (sched is not None, -created.timestamp(), oid)
                for oid, (items, sched, created) in item_sets.items()
                if oid not in removed and pieces and items == pieces
            ]
            if candidates:
                plan.outfit_id = min(candidates)[2]
            else:
                await self.db.delete(plan)
        await self.db.flush()

    async def _item_sets(self, user_id: UUID) -> dict:
        rows = await self.db.execute(
            select(Outfit.id, Outfit.scheduled_for, Outfit.created_at, OutfitItem.item_id)
            .outerjoin(OutfitItem, OutfitItem.outfit_id == Outfit.id)
            .where(Outfit.user_id == user_id)
        )
        items: dict[UUID, set] = {}
        info: dict[UUID, tuple] = {}
        for oid, sched, created, item_id in rows.all():
            info[oid] = (sched, created)
            if item_id is not None:
                items.setdefault(oid, set()).add(item_id)
        return {
            oid: (frozenset(items.get(oid, ())), sched, created)
            for oid, (sched, created) in info.items()
        }

    async def drop_plans_of(self, user_id: UUID, outfit_id: UUID) -> None:
        """A look the user turned down is not planned any more."""
        await self.db.execute(
            delete(OutfitPlan).where(
                OutfitPlan.user_id == user_id, OutfitPlan.outfit_id == outfit_id
            )
        )


__all__ = [
    "ANSWER_NOT_THIS",
    "ANSWER_SOMETHING_ELSE",
    "ANSWER_WORE",
    "CHECK_DAYS_BACK",
    "PLAN_DAYS_AHEAD",
    "DayOutfits",
    "PlanDayOutOfRangeError",
    "PlanDayTakenError",
    "PlanLookEmptyError",
    "PlanLookNotFoundError",
    "PlanNotDueError",
    "PlanNotFoundError",
    "PlanService",
    "WearInFutureError",
    "ensure_not_future",
    "is_worn_record",
]
