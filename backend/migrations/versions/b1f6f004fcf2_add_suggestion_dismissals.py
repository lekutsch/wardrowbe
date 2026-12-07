"""add suggestion dismissals

Revision ID: b1f6f004fcf2
Revises: e7f8a9b0c1d2
Create Date: 2026-12-07

"Try another" deletes the AI suggestion but is a dislike: the pieces, occasion and weather of
each waved-away suggestion are kept here so the learning still counts it. New table only.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b1f6f004fcf2"
down_revision: str | None = "e7f8a9b0c1d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "suggestion_dismissals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("occasion", sa.String(50), nullable=False),
        sa.Column("item_ids", postgresql.ARRAY(postgresql.UUID(as_uuid=True)), nullable=False),
        sa.Column("weather_data", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True
        ),
    )
    op.create_index("ix_suggestion_dismissals_user_id", "suggestion_dismissals", ["user_id"])


def downgrade() -> None:
    # data-safety: reviewed - downgrade only removes the table this migration added
    op.drop_index("ix_suggestion_dismissals_user_id", table_name="suggestion_dismissals")
    op.drop_table("suggestion_dismissals")
