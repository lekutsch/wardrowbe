"""Planned outfits: which look the user means to wear on a day.

A plan is not an outfit record. It only points at a look (any outfit row: a lookbook look or a
suggestion), so wear counts, the "Worn" tag, history, statistics, the gap report and the family
feed never see it. Only when the user confirms the day does a dated wear record come into being.
One plan per user and day; the database enforces it.
"""

import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.item import ClothingItem
    from app.models.outfit import Outfit


class OutfitPlan(Base):
    __tablename__ = "outfit_plans"
    __table_args__ = (UniqueConstraint("user_id", "day", name="uq_outfit_plans_user_day"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    day: Mapped[date] = mapped_column(Date, nullable=False)
    outfit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("outfits.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    outfit: Mapped["Outfit"] = relationship("Outfit")


class DayReaction(Base):
    """How the person liked the outfit of a day: thumbs up, and "Complimented" (someone
    complimented it). Kept per day, so the dashboard and the calendar show the same answer, and
    it stays when the day's plan turns into a worn record. It goes when the day is emptied or
    gets another outfit; changing single pieces keeps it (Michael, 2026-12-07)."""

    __tablename__ = "day_reactions"
    __table_args__ = (UniqueConstraint("user_id", "day", name="uq_day_reactions_user_day"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    day: Mapped[date] = mapped_column(Date, nullable=False)
    liked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    complimented: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ItemCompliment(Base):
    """Someone complimented a piece (Michael, 2026-12-07). Only today's outfit can be
    complimented, from the dashboard: either the whole outfit (one row per piece, sharing a
    batch_id) or one chosen piece (one row). Every tap adds a batch, so a piece's counter is the
    number of its rows and rises with each compliment. Rows stay when the day's outfit changes
    later: the compliment was about the piece."""

    __tablename__ = "item_compliments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("clothing_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    day: Mapped[date] = mapped_column(Date, nullable=False)
    # One tap: the whole outfit's rows share it, so "undo" takes the tap back as a whole.
    batch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    whole_outfit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The day's occasion, so the learning can file the like under it.
    occasion: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Added by typing a higher count in the item's edit mode, not tapped on the dashboard: it
    # counts for the piece, but not for the day's counter or its undo.
    manual: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    item: Mapped["ClothingItem"] = relationship("ClothingItem")


class OutfitCompliment(Base):
    """Someone complimented the whole outfit (Michael, 2026-12-09). Besides +1 for every piece
    (item_compliments, same batch_id), the outfit itself counts: the row points at the look's
    lookbook entry, which the compliment puts into the lookbook as "Kompliment N" when it was not
    there yet. The outfit's counter is the number of rows of its group (Outfits list)."""

    __tablename__ = "outfit_compliments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    outfit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("outfits.id", ondelete="CASCADE"), nullable=False, index=True
    )
    day: Mapped[date] = mapped_column(Date, nullable=False)
    # The tap: shared with the pieces' item_compliments rows, so "undo" takes both back.
    batch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    # This compliment put the look into the lookbook; undoing it takes the entry out again.
    created_lookbook: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


def _attach_complimented_count() -> None:
    """ClothingItem.complimented_count: how often the piece was complimented, read with the
    item itself, so every item response (wardrobe grid, detail, after an edit) carries it.

    The count is loaded as complimented_total; complimented_count never triggers a load (an
    async session cannot lazy-load) and reads 0 when the row was only partly refreshed."""
    from sqlalchemy import select
    from sqlalchemy.orm import column_property

    from app.models.item import ClothingItem

    ClothingItem.complimented_total = column_property(
        select(func.count(ItemCompliment.id))
        .where(ItemCompliment.item_id == ClothingItem.id)
        .correlate_except(ItemCompliment)
        .scalar_subquery()
    )
    ClothingItem.complimented_count = property(
        lambda self: self.__dict__.get("complimented_total") or 0
    )


_attach_complimented_count()
