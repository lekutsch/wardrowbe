"""Wardrobe review decisions: which pieces the user chose to keep or isn't sure about yet.

"Let go" is not stored here: it archives the item (ClothingItem.is_archived) with the reason.
"""

import enum
import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ReviewDecision(enum.StrEnum):
    keep = "keep"
    unsure = "unsure"


class ItemReview(Base):
    __tablename__ = "item_reviews"

    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clothing_items.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    decision: Mapped[str] = mapped_column(String(10), nullable=False)
    # Set for "unsure": the piece comes back to the review on this day.
    review_after: Mapped[date | None] = mapped_column(Date)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
