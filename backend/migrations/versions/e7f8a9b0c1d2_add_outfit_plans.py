"""add outfit plans

Revision ID: e7f8a9b0c1d2
Revises: d1a2b3c4e5f6
Create Date: 2026-12-06

Outfits chosen for a day ("Wear this", status accepted, no answer yet) were the only kind of
plan before; they become plans so that one place asks "Did you wear it?". Only the last seven
days are carried over, newest choice per day, as the wear check asks about no older days.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e7f8a9b0c1d2"
down_revision: str | None = "d1a2b3c4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "outfit_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column(
            "outfit_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("outfits.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True
        ),
        sa.UniqueConstraint("user_id", "day", name="uq_outfit_plans_user_day"),
    )
    op.create_index("ix_outfit_plans_outfit_id", "outfit_plans", ["outfit_id"])

    op.execute(
        """
        INSERT INTO outfit_plans (id, user_id, day, outfit_id, created_at, updated_at)
        SELECT DISTINCT ON (o.user_id, o.scheduled_for)
               gen_random_uuid(), o.user_id, o.scheduled_for, o.id, now(), now()
        FROM outfits o
        LEFT JOIN user_feedback f ON f.outfit_id = o.id
        WHERE o.status = 'accepted'
          AND o.scheduled_for IS NOT NULL
          AND o.scheduled_for >= current_date - 7
          AND o.occasion <> 'pairing'
          AND (f.id IS NULL OR (f.actually_worn IS NULL AND f.worn_at IS NULL
                                AND f.wore_instead_items IS NULL))
          AND EXISTS (SELECT 1 FROM outfit_items oi WHERE oi.outfit_id = o.id)
        ORDER BY o.user_id, o.scheduled_for, o.created_at DESC
        """
    )


def downgrade() -> None:
    op.drop_index("ix_outfit_plans_outfit_id", table_name="outfit_plans")
    op.drop_table("outfit_plans")
