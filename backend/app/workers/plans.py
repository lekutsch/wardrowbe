"""Hourly: planned days that are over count as worn, and every piece's wear count follows the
days that ended, also for users who did not open the app (statistics and notifications read
them). Each user's own requests do the same on the spot."""

import logging
from datetime import date, timedelta

from sqlalchemy import select

from app.models.plan import OutfitPlan
from app.models.user import User
from app.services.plan_service import settle_past_plans
from app.services.wear_days import refresh_wear_stats_safely
from app.utils.redis_lock import distributed_lock
from app.workers.db import get_db_session

logger = logging.getLogger(__name__)


async def wear_past_plans(ctx: dict) -> dict:
    try:
        async with distributed_lock("wear-past-plans-cron", timeout=600, blocking_timeout=0):
            return await _wear_past_plans_inner(ctx)
    except TimeoutError:
        logger.debug("Skipping past plans — another worker holds the lock")
        return {"worn": 0, "skipped": "lock_held"}


async def _wear_past_plans_inner(ctx: dict) -> dict:
    db = get_db_session(ctx)
    try:
        # Days before tomorrow in UTC cover every time zone's past days; each user's own
        # midnight is checked in settle_past_plans.
        cutoff = date.today() + timedelta(days=1)
        user_ids = (
            (await db.execute(select(OutfitPlan.user_id).where(OutfitPlan.day < cutoff).distinct()))
            .scalars()
            .all()
        )
        worn = 0
        for user_id in user_ids:
            user = await db.get(User, user_id)
            if user is None or not user.is_active:
                continue
            worn += await settle_past_plans(db, user)
        # A day that just ended changes wear counts of every user, planned or not.
        refreshed = 0
        users = (await db.execute(select(User).where(User.is_active.is_(True)))).scalars().all()
        for user in users:
            await refresh_wear_stats_safely(db, user)
            refreshed += 1
        logger.info("Past plans turned into wears: %s; wear counts checked: %s", worn, refreshed)
        return {"worn": worn, "refreshed": refreshed}
    finally:
        await db.close()
