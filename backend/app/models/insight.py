"""The dashboard's daily AI insights: one set per user and day (Michael, 2026-12-07).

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
