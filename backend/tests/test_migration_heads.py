"""Alembic must have exactly one head, or `alembic upgrade head` fails on deploy.

Two PRs that each add a migration on the same parent pass CI on their own but leave two
heads once both are merged (PR 52 + 53, 2026-12-07). This runs with the normal test suite.
"""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND = Path(__file__).resolve().parent.parent


def test_single_alembic_head():
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    heads = ScriptDirectory.from_config(config).get_heads()
    assert len(heads) == 1, (
        f"Multiple Alembic heads {heads}: add a merge revision "
        "(alembic merge -m 'merge heads' <head1> <head2>)."
    )
