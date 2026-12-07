"""Planning outfits for days, and turning a plan into a wear once the day came.

The rules, in one place:

- A plan says "this look on that day". It is not an outfit record, so nothing that counts wears
  (wear counts, the "Worn" tag, history, statistics, gap report, family feed) sees it.
- One plan per day. Planning a taken day fails with PLAN_DAY_TAKEN unless the caller says to
  replace. A day on which something was already worn is taken as well; replacing it takes the
  wear back, as removing the "Worn" tag does.
- Days can be planned from today up to PLAN_DAYS_AHEAD days ahead. Earlier days (up to
  WEAR_DAYS_BACK ago) are filled in or corrected as worn instead, from the calendar.
- Up to and including its day a plan can be moved, swapped or removed, and counts for nothing.
  Once the day is over (the user's midnight) it counts as worn: wear_past_plans turns it into a
  dated wear record of the look, with one wear per piece for that day. There is no "Did you
  wear it?" step (Michael, 2026-12-06); a wrong day is undone by removing its "Worn" tag.
- A day holds one outfit, worn or planned, whichever way it gets there. Everything that
  records a wear on a day (Log what I wore, feedback "worn", wore-instead, studio, wear today)
  goes through claim_day_for_wear: another outfit on that day -> PLAN_DAY_TAKEN unless the
  caller says to replace. Wearing the planned look itself (or the same pieces) is no conflict
  and settles the plan.
- A plan follows its look: edits show, and when the look's record is deleted the plan moves to
  another record with the same pieces, or goes when none is left.
"""

from dataclasses import dataclass
from datetime import date, timedelta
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
from app.services.day_reactions import clear_reaction
from app.services.item_service import ItemService
from app.services.learning_service import record_reaction
from app.services.outfit_service import disliked_clause
from app.utils.errors import Coded
from app.utils.timezone import get_user_today

PLAN_DAYS_AHEAD = 365
# How far back a day can still be filled in or corrected as worn, whichever way.
WEAR_DAYS_BACK = 365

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


class WearInFutureError(Coded, ValueError):
    code = "WEAR_DATE_IN_FUTURE"


class WearDayTooOldError(WearInFutureError):
    """Same handling as a future day: the day cannot take a wear."""

    code = "WEAR_LOG_DATE_OUT_OF_RANGE"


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
    """Nothing can be worn on a day that has not come yet; such a day is planned instead.
    Days more than WEAR_DAYS_BACK ago are out of range too. Every way of recording a wear on a
    day checks this, so they all accept the same days."""
    today = get_user_today(user)
    if day > today:
        raise WearInFutureError("a day in the future can be planned, not worn")
    if day < today - timedelta(days=WEAR_DAYS_BACK):
        raise WearDayTooOldError("this day is too long ago")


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
            await clear_reaction(self.db, user.id, day)
            await self.db.flush()
        worn = await self.worn_on_day(user.id, day)
        if worn:
            if not replace:
                raise PlanDayTakenError("something was already worn that day")
            await self.unwear_day(user.id, worn)
            await clear_reaction(self.db, user.id, day)

    async def unwear_day(self, user_id: UUID, worn: list[Outfit]) -> None:
        """Take back what was worn on a day so another outfit can take its place. The pieces'
        wear counts follow, as when the "Worn" tag is removed."""
        from app.services.outfit_groups import (
            TAG_REPLACEMENT,
            TAG_STUDIO,
            TAG_WORN,
            outfit_tags,
        )

        await ItemService(self.db).forget_outfit_wears(user_id, [o.id for o in worn])
        for outfit in worn:
            # A record that only says "this was worn" (a logged or wore-instead outfit, or a
            # dated copy of a look) goes; a suggestion or lookbook look stays, not worn.
            if set(outfit_tags(outfit)) <= {TAG_WORN, TAG_STUDIO, TAG_REPLACEMENT}:
                await self.release_looks(user_id, [outfit.id])
                await self.db.delete(outfit)
            else:
                outfit.feedback.worn_at = None
                outfit.feedback.actually_worn = False
        await self.db.flush()

    async def unwear(self, user: User, day: date) -> int:
        """Empty a day that was worn: the same as removing its "Worn" tag, from the day itself.
        Returns how many worn records were taken back (0: nothing was worn that day)."""
        await self._lock_user(user.id)
        worn = await self.worn_on_day(user.id, day)
        if worn:
            await self.unwear_day(user.id, worn)
        await clear_reaction(self.db, user.id, day)
        return len(worn)

    def _accept_suggestion(self, look: Outfit) -> None:
        # Choosing a look for a day is a like, as "Wear this" always was (the learning reads it).
        record_reaction(look, True, answer_open_only=True)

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
        if moving or look is not None:
            # The answer (thumbs up, complimented) was about this day's outfit.
            await clear_reaction(self.db, user.id, plan.day)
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
        await clear_reaction(self.db, user.id, plan.day)
        await self.db.delete(plan)
        await self.db.flush()

    async def claim_day_for_wear(
        self,
        user: User,
        day: date,
        item_ids: list[UUID],
        *,
        replace: bool,
        outfit_id: UUID | None = None,
        look_id: UUID | None = None,
        keep_reaction: bool = False,
    ) -> None:
        """Before a wear is recorded on a day: make sure no other outfit holds the day.

        The planned look itself (outfit_id or look_id, or the same pieces) fulfils the plan.
        Anything else planned or worn on that day raises PlanDayTakenError, or with replace the
        plan goes and the other wears are taken back.
        """
        await self._lock_user(user.id)
        pieces = frozenset(item_ids)
        plan = await self.plan_for_day(user.id, day)
        plan_conflict = (
            plan is not None
            and plan.outfit_id not in {outfit_id, look_id}
            and frozenset(oi.item_id for oi in plan.outfit.items) != pieces
        )
        worn = [o for o in await self.worn_on_day(user.id, day) if o.id != outfit_id]
        if (plan_conflict or worn) and not replace:
            raise PlanDayTakenError("the day already has another outfit")
        if (plan_conflict or worn) and not keep_reaction:
            # Another outfit takes the day; changing its pieces (keep_reaction) keeps the answer.
            await clear_reaction(self.db, user.id, day)
        if worn:
            await self.unwear_day(user.id, worn)

    # ---- the day came --------------------------------------------------------------------

    async def wear_past_plans(self, user: User) -> list[UUID]:
        """Plans whose day is over become worn records. Returns the new wear records' ids.

        Runs on every signed-in request and hourly in the worker, so every view shows a past
        plan as worn. A plan whose look has no pieces left is dropped without a wear.
        """
        from app.services.studio_service import StudioService

        today = get_user_today(user)
        plans = (
            (
                await self.db.execute(
                    _plan_query()
                    .where(OutfitPlan.user_id == user.id, OutfitPlan.day < today)
                    .order_by(OutfitPlan.day)
                    .with_for_update(of=OutfitPlan, skip_locked=True)
                )
            )
            .scalars()
            .unique()
            .all()
        )
        studio = StudioService(self.db)
        wear_ids: list[UUID] = []
        for plan in plans:
            look, day = plan.outfit, plan.day
            await self.db.delete(plan)
            await self.db.flush()
            # Something else was recorded for that day already: that is what was worn.
            if look.items and not await self.worn_on_day(user.id, day):
                wear = await studio.wear_copy(user, look, day)
                wear_ids.append(wear.id)
        return wear_ids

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
            # A plan never moves onto a look the user disliked.
            .where(Outfit.user_id == user_id, ~disliked_clause())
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
    "PLAN_DAYS_AHEAD",
    "WEAR_DAYS_BACK",
    "DayOutfits",
    "PlanDayOutOfRangeError",
    "PlanDayTakenError",
    "PlanLookEmptyError",
    "PlanLookNotFoundError",
    "PlanNotFoundError",
    "PlanService",
    "WearDayTooOldError",
    "WearInFutureError",
    "ensure_not_future",
    "is_worn_record",
]


async def has_past_plans(db: AsyncSession, user: User) -> bool:
    found = await db.scalar(
        select(OutfitPlan.id)
        .where(OutfitPlan.user_id == user.id, OutfitPlan.day < get_user_today(user))
        .limit(1)
    )
    return found is not None


async def settle_past_plans(db: AsyncSession, user: User) -> int:
    """Turn the user's plans of days that are over into wears, commit, and teach the learning
    from them. Never fails the caller: a problem is logged and tried again next time."""
    import logging

    from app.services.learning_service import LearningService

    log = logging.getLogger(__name__)
    try:
        if not await has_past_plans(db, user):
            return 0
        wear_ids = await PlanService(db).wear_past_plans(user)
        await db.commit()
    except Exception:
        log.exception("Could not turn past plans of user %s into wears", user.id)
        await db.rollback()
        # A rollback expires every loaded object; the caller goes on using this user.
        await db.refresh(user)
        return 0
    for wear_id in wear_ids:
        try:
            await LearningService(db).process_feedback(wear_id, user.id)
        except Exception:
            log.exception("learning failed for planned wear %s", wear_id)
    return len(wear_ids)
