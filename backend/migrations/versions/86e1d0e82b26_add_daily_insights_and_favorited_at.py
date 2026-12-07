"""add daily AI insights and favourite marks

Revision ID: 86e1d0e82b26
Revises: a8fc64e56e68
Create Date: 2026-12-07

Michael (2026-12-07): the dashboard's "This week" card counts favourites marked this week, so
the time a piece became a favourite is kept in favorite_marks (favourites from before stay
favourites, without a time; clothing_items gets no column). The Insights card shows AI insights written once a day per user; daily_insights keeps
them. Only a column and a table are added.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "86e1d0e82b26"
down_revision: str | None = "a8fc64e56e68"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "favorite_marks",
        sa.Column(
            "item_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("clothing_items.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "marked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_favorite_marks_user_id", "favorite_marks", ["user_id"])
    op.create_table(
        "daily_insights",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("content", postgresql.JSONB(), nullable=False),
        sa.Column("locale", sa.String(10), nullable=True),
        sa.Column("model", sa.String(200), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("user_id", "day", name="uq_daily_insights_user_day"),
    )
    op.create_index("ix_daily_insights_user_id", "daily_insights", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_daily_insights_user_id", table_name="daily_insights")
    op.drop_table("daily_insights")
    op.drop_index("ix_favorite_marks_user_id", table_name="favorite_marks")
    op.drop_table("favorite_marks")
