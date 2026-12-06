"""Test data for wear counts: a piece's wear count is read from worn days that are over
(app/services/wear_days.py), so tests that need worn pieces record worn days."""

from datetime import date, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.user import User


async def add_worn_day(
    db: AsyncSession, user: User, items: list[ClothingItem], day: date, occasion: str = "casual"
) -> Outfit:
    """These pieces were worn on this day: a worn outfit record, as the app makes one."""
    outfit = Outfit(
        user_id=user.id,
        occasion=occasion,
        status=OutfitStatus.accepted,
        source=OutfitSource.manual,
        scheduled_for=day,
    )
    db.add(outfit)
    await db.flush()
    for pos, item in enumerate(items):
        db.add(OutfitItem(outfit_id=outfit.id, item_id=item.id, position=pos))
    db.add(UserFeedback(outfit_id=outfit.id, accepted=True, worn_at=day, actually_worn=True))
    await db.flush()
    return outfit


async def add_worn_days(
    db: AsyncSession, user: User, item: ClothingItem, count: int, last: date
) -> None:
    """The piece was worn on `count` days, the last of them `last`, one day apart."""
    for i in range(count):
        await add_worn_day(db, user, [item], last - timedelta(days=i))
