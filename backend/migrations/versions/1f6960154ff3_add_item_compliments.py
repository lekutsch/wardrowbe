"""add item compliments

Revision ID: 1f6960154ff3
Revises: 3bdfbd668a1e
Create Date: 2026-12-07

Compliments are counted per piece (Michael, 2026-12-07): one row per complimented piece and tap.
New table only. Days already marked "Complimented" (day_reactions.complimented) are copied over
as a whole-outfit compliment of that day's outfit; the old column stays and is no longer read.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "1f6960154ff3"
down_revision: str | None = "3bdfbd668a1e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "item_compliments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "item_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("clothing_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("batch_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("whole_outfit", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("occasion", sa.String(50), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True
        ),
    )
    op.create_index("ix_item_compliments_user_id", "item_compliments", ["user_id"])
    op.create_index("ix_item_compliments_item_id", "item_compliments", ["item_id"])
    op.create_index("ix_item_compliments_batch_id", "item_compliments", ["batch_id"])

    # Copy the days marked "Complimented" so far: the pieces worn that day, else the plan's look.
    op.execute(
        """
        WITH marked AS (
            SELECT id, user_id, day FROM day_reactions WHERE complimented
        ),
        worn AS (
            SELECT m.id AS reaction_id, oi.item_id, o.occasion
            FROM marked m
            JOIN outfits o ON o.user_id = m.user_id AND o.scheduled_for = m.day
            JOIN user_feedback uf ON uf.outfit_id = o.id
                AND uf.worn_at IS NOT NULL AND uf.actually_worn IS NOT FALSE
            JOIN outfit_items oi ON oi.outfit_id = o.id
        ),
        planned AS (
            SELECT m.id AS reaction_id, oi.item_id, o.occasion
            FROM marked m
            JOIN outfit_plans p ON p.user_id = m.user_id AND p.day = m.day
            JOIN outfits o ON o.id = p.outfit_id
            JOIN outfit_items oi ON oi.outfit_id = o.id
            WHERE NOT EXISTS (SELECT 1 FROM worn w WHERE w.reaction_id = m.id)
        ),
        pieces AS (
            SELECT reaction_id, item_id, min(occasion) AS occasion
            FROM (SELECT * FROM worn UNION ALL SELECT * FROM planned) AS a
            GROUP BY reaction_id, item_id
        )
        INSERT INTO item_compliments
            (id, user_id, item_id, day, batch_id, whole_outfit, occasion, created_at)
        SELECT gen_random_uuid(), m.user_id, pieces.item_id, m.day,
               md5(m.id::text)::uuid, true, pieces.occasion, now()
        FROM pieces JOIN marked m ON m.id = pieces.reaction_id
        """
    )


def downgrade() -> None:
    op.drop_table("item_compliments")
