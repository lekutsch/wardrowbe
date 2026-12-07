"""mark compliments set by hand

Revision ID: e7c0c4b079f4
Revises: a8fc64e56e68
Create Date: 2026-12-07

Michael (2026-12-07): a piece's compliment counter can be set in the item's edit mode. Raising
it adds compliments marked manual, which count for the piece but not for the dashboard's day
counter or its undo. New column only; existing rows are dashboard taps (manual = false).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e7c0c4b079f4"
down_revision: str | None = "a8fc64e56e68"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "item_compliments",
        sa.Column("manual", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("item_compliments", "manual")
