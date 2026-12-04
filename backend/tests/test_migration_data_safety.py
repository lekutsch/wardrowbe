"""Updates must never delete wardrobe data.

Every database migration runs on the live database during update.sh. This test
fails when a migration's upgrade path removes tables, columns or rows, so such a
change can't slip into an update unnoticed. A migration that really must do it
(after its data was copied elsewhere) carries a "# data-safety: reviewed - <why>"
comment, which makes the decision visible in review.
"""

import ast
import re
from pathlib import Path

import pytest

VERSIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"

DESTRUCTIVE = re.compile(
    r"""
    \.drop_table\( | \.drop_column\( |
    \bDROP\s+TABLE\b | \bDROP\s+COLUMN\b | \bDROP\s+SCHEMA\b |
    \bDELETE\s+FROM\b | \bTRUNCATE\b
    """,
    re.IGNORECASE | re.VERBOSE,
)
REVIEWED = re.compile(r"#\s*data-safety:\s*reviewed\s*-\s*\S")
MIGRATIONS = sorted(p for p in VERSIONS.glob("*.py") if p.name != "__init__.py")


def upgrade_path_source(path: Path) -> str:
    """The migration's code without its downgrade(), which only runs by hand."""
    source = path.read_text()
    tree = ast.parse(source)
    lines = source.splitlines()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "downgrade":
            start = node.lineno - 1 - len(node.decorator_list)
            lines[start : node.end_lineno] = []
            break
    return "\n".join(lines)


def test_migrations_are_found():
    assert len(MIGRATIONS) > 10


@pytest.mark.parametrize("path", MIGRATIONS, ids=lambda p: p.name)
def test_upgrade_never_deletes_data(path):
    source = upgrade_path_source(path)
    found = sorted({m.group(0).strip() for m in DESTRUCTIVE.finditer(source)})
    if found and not REVIEWED.search(path.read_text()):
        pytest.fail(
            f"{path.name} removes data when it runs on the live database ({', '.join(found)}). "
            "Keep the old table or column instead, or copy the data first and add "
            "'# data-safety: reviewed - <why>'."
        )


def test_checker_catches_destructive_upgrades(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text(
        "def upgrade():\n"
        "    op.drop_column('clothing_items', 'colors')\n"
        "    op.execute('DELETE FROM outfits')\n\n"
        "def downgrade():\n"
        "    op.drop_table('purchase_scans')\n"
    )
    found = {m.group(0) for m in DESTRUCTIVE.finditer(upgrade_path_source(bad))}
    assert found == {".drop_column(", "DELETE FROM"}


def test_checker_ignores_downgrade(tmp_path):
    ok = tmp_path / "ok.py"
    ok.write_text(
        "def upgrade():\n"
        "    op.add_column('clothing_items', sa.Column('secondary_colors', sa.JSON()))\n\n"
        "def downgrade():\n"
        "    op.drop_column('clothing_items', 'secondary_colors')\n"
    )
    assert not DESTRUCTIVE.search(upgrade_path_source(ok))
