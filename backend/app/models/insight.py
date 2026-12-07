"""The dashboard's daily AI insights and favourite marks (Michael, 2026-12-07).

DailyInsight: one set of AI insights per user and day.

Only the AI's text is kept here. The charts beside it (categories and colours of the week) are
counted from the days on every read, so they follow every change at once."""

import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class DailyInsight(Base):
    __tablename__ = "daily_insights"
    __table_args__ = (UniqueConstraint("user_id", "day", name="uq_daily_insights_user_day"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    day: Mapped[date] = mapped_column(Date, nullable=False)
    # {"style_summary", "consider", "insights": [{"title", "text", "item_ids"}]}
    content: Mapped[dict] = mapped_column(JSONB, nullable=False)
    locale: Mapped[str | None] = mapped_column(String(10))
    model: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FavoriteMark(Base):
    """When a piece became a favourite, for the dashboard's "This week" count of pieces marked
    as favourite. One row per piece; it goes when the piece stops being a favourite.
    Favourites from before this existed have none. Kept apart from clothing_items so that the
    item table keeps its columns."""

    __tablename__ = "favorite_marks"

    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clothing_items.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    marked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
