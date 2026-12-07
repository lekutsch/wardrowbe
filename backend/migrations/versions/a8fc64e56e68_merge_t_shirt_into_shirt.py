"""merge the T-shirt type into Shirt

Revision ID: a8fc64e56e68
Revises: 1f6960154ff3
Create Date: 2026-12-07

Michael (2026-12-07): the wardrobe has one "Shirt" category, not "Shirt" and "T-Shirt". Every
piece typed t-shirt becomes a shirt; one without a subtype gets the subtype "t-shirt", so what it
was stays visible on the piece. Saved scans, try-on pieces and learned outfit compositions name
the type too and are moved with it, so nothing still compares or looks up "t-shirt". Only values
change; no row or column is removed.
"""

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "a8fc64e56e68"
down_revision: str | None = "1f6960154ff3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen copy of garment_vocabulary.json's type_aliases at this revision, because a migration must
# keep doing what it did when it shipped even after the vocabulary changes. Matched lower-cased and
# trimmed, so "T-Shirt" typed by an API client moves as well.
OLD_NAMES = ("t-shirt", "tshirt", "t shirt", "tee", "tee-shirt")
NEW_TYPE = "shirt"
SUBTYPE = "t-shirt"


def _is_old(value: Any) -> bool:
    return isinstance(value, str) and value.strip().lower() in OLD_NAMES


def _retype(value: Any) -> tuple[Any, bool]:
    """The JSON value with every "type": "t-shirt" inside it made "shirt", and whether any was."""
    if isinstance(value, dict):
        changed = False
        out = {}
        for key, inner in value.items():
            if key == "type" and _is_old(inner):
                out[key] = NEW_TYPE
                changed = True
            else:
                out[key], inner_changed = _retype(inner)
                changed = changed or inner_changed
        return out, changed
    if isinstance(value, list):
        results = [_retype(inner) for inner in value]
        return [r[0] for r in results], any(r[1] for r in results)
    return value, False


def _retype_json_columns(conn: sa.Connection, table: str, columns: tuple[str, ...]) -> None:
    where = " OR ".join(f"{c}::text ILIKE '%\"type\"%'" for c in columns)
    rows = conn.execute(sa.text(f"SELECT id, {', '.join(columns)} FROM {table} WHERE {where}"))
    for row in rows.mappings().all():
        updates = {}
        for column in columns:
            new_value, changed = _retype(row[column])
            if changed:
                updates[column] = json.dumps(new_value)
        if updates:
            assignments = ", ".join(f"{c} = CAST(:{c} AS jsonb)" for c in updates)
            conn.execute(
                sa.text(f"UPDATE {table} SET {assignments} WHERE id = :id"),
                {**updates, "id": row["id"]},
            )


def upgrade() -> None:
    conn = op.get_bind()
    old = {"old": list(OLD_NAMES)}
    conn.execute(
        sa.text(
            "UPDATE clothing_items SET subtype = :subtype "
            "WHERE lower(btrim(type)) = ANY(:old) AND (subtype IS NULL OR btrim(subtype) = '')"
        ),
        {**old, "subtype": SUBTYPE},
    )
    conn.execute(
        sa.text("UPDATE clothing_items SET type = :new WHERE lower(btrim(type)) = ANY(:old)"),
        {**old, "new": NEW_TYPE},
    )

    _retype_json_columns(conn, "purchase_scans", ("tags", "result"))
    _retype_json_columns(conn, "try_ons", ("garments",))

    # item_composition maps a slot to a type: {"top": "t-shirt", "bottom": "jeans"}.
    rows = conn.execute(
        sa.text(
            "SELECT outfit_id, item_composition FROM outfit_performances "
            "WHERE item_composition IS NOT NULL"
        )
    )
    for row in rows.mappings().all():
        composition = row["item_composition"]
        if not isinstance(composition, dict) or not any(map(_is_old, composition.values())):
            continue
        fixed = {slot: NEW_TYPE if _is_old(t) else t for slot, t in composition.items()}
        conn.execute(
            sa.text(
                "UPDATE outfit_performances SET item_composition = CAST(:value AS jsonb) "
                "WHERE outfit_id = :id"
            ),
            {"value": json.dumps(fixed), "id": row["outfit_id"]},
        )


def downgrade() -> None:
    # Best effort: a shirt still carrying the subtype "t-shirt" goes back to the t-shirt type.
    # Scans, try-ons and learned compositions keep "shirt", which the old code also understands.
    op.execute(
        "UPDATE clothing_items SET type = 't-shirt', subtype = NULL "
        "WHERE type = 'shirt' AND subtype = 't-shirt'"
    )
