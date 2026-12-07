"""merge the compliments and daily-insights heads

Revision ID: f0a1b2c3d4e5
Revises: 86e1d0e82b26, e7c0c4b079f4
Create Date: 2026-12-07

PR 52 (manual compliments) and PR 53 (daily insights) were merged in parallel and both
branched from a8fc64e56e68, which left two heads and made `alembic upgrade head` fail.
This empty merge revision joins them. It works whichever of the two a database already has.
"""

from collections.abc import Sequence

revision: str = "f0a1b2c3d4e5"
down_revision: str | Sequence[str] | None = ("86e1d0e82b26", "e7c0c4b079f4")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
