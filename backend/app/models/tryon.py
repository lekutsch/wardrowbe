"""Virtual try-on: a person photo dressed in one garment or a whole outfit by an image model."""

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class TryOnStatus(enum.StrEnum):
    pending = "pending"
    processing = "processing"
    completed = "completed"
    failed = "failed"


class TryOnCategory(enum.StrEnum):
    upper_body = "upper_body"
    lower_body = "lower_body"
    full_body = "full_body"


class TryOn(Base):
    __tablename__ = "try_ons"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # Plain strings rather than Postgres enums, so adding a value needs no migration.
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=TryOnStatus.pending)
    category: Mapped[str] = mapped_column(String(20), nullable=False)

    # Paths are relative to STORAGE_PATH and always under tryon/<user_id>/, which the
    # family-visible /images route can't serve: these photos show the person's face and body.
    person_image_path: Mapped[str] = mapped_column(String(500), nullable=False)
    # Set when the garment was uploaded for this try-on instead of picked from the wardrobe.
    garment_image_path: Mapped[str | None] = mapped_column(String(500))
    result_image_path: Mapped[str | None] = mapped_column(String(500))

    outfit_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("outfits.id", ondelete="SET NULL")
    )
    # Wardrobe items worn in the result, in layering order, and outfit items left out
    # (shoes, bags, accessories). Ids only: a deleted item must not delete the try-on.
    item_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    skipped_item_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # Type and name of each garment at generation time, so the details stay readable
    # after an item is renamed or deleted.
    garments: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    model: Mapped[str | None] = mapped_column(String(200))
    error: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TryOnProfile(Base):
    """The saved person photo that pre-fills every try-on (one per user).

    A table of its own rather than columns on users, so older migrations' tests that build
    users through the ORM keep working.
    """

    __tablename__ = "try_on_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    photo_path: Mapped[str] = mapped_column(String(500), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
