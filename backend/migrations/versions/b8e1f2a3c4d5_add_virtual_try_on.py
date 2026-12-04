"""add virtual try-on

Revision ID: b8e1f2a3c4d5
Revises: a7d3c9e1f5b2
Create Date: 2026-12-04

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b8e1f2a3c4d5"
down_revision: str | None = "a7d3c9e1f5b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "try_on_profiles",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("photo_path", sa.String(500), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "try_ons",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("person_image_path", sa.String(500), nullable=False),
        sa.Column("garment_image_path", sa.String(500), nullable=True),
        sa.Column("result_image_path", sa.String(500), nullable=True),
        sa.Column(
            "outfit_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("outfits.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("item_ids", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("skipped_item_ids", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("garments", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("model", sa.String(200), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_try_ons_user_id_created_at", "try_ons", ["user_id", "created_at"])
    op.create_index("ix_try_ons_outfit_id", "try_ons", ["outfit_id"])


def downgrade() -> None:
    op.drop_index("ix_try_ons_outfit_id", table_name="try_ons")
    op.drop_index("ix_try_ons_user_id_created_at", table_name="try_ons")
    op.drop_table("try_ons")
    op.drop_table("try_on_profiles")
