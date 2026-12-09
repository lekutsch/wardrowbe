"""count compliments for whole outfits

Revision ID: c0d4b9b3f681
Revises: f0a1b2c3d4e5
Create Date: 2026-12-09

Michael (2026-12-09): a whole-outfit compliment also counts for the outfit itself. It lands on
the look's lookbook entry; a look not yet in the lookbook is put there as "Kompliment N".

The whole-outfit compliments given so far are carried over the same way, oldest first: each
lands on the lookbook entry with exactly its pieces, or on a new "Kompliment N" entry copied
from the newest outfit with those pieces. A compliment whose pieces no outfit holds any more
(pieces changed or deleted since) keeps counting for the pieces only.
"""

import re
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c0d4b9b3f681"
down_revision: str | None = "f0a1b2c3d4e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TITLE_NUMBER = re.compile(r"^\s*(?:Kompliment|Compliment)\s+(\d{1,6})\s*$", re.IGNORECASE)


def upgrade() -> None:
    op.create_table(
        "outfit_compliments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "outfit_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("outfits.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("batch_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_lookbook", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True
        ),
    )
    op.create_index("ix_outfit_compliments_user_id", "outfit_compliments", ["user_id"])
    op.create_index("ix_outfit_compliments_outfit_id", "outfit_compliments", ["outfit_id"])
    op.create_index("ix_outfit_compliments_batch_id", "outfit_compliments", ["batch_id"])
    _carry_over()


def _carry_over() -> None:
    bind = op.get_bind()
    batches = bind.execute(
        sa.text(
            """
            SELECT c.user_id, c.batch_id, MIN(c.day) AS day, MIN(c.created_at) AS created_at,
                   array_agg(c.item_id) AS items, u.locale
            FROM item_compliments c JOIN users u ON u.id = c.user_id
            WHERE c.whole_outfit AND NOT c.manual
            GROUP BY c.user_id, c.batch_id, u.locale
            ORDER BY MIN(c.created_at)
            """
        )
    ).all()
    if not batches:
        return

    outfit_sets: dict = {}

    def outfits_of(user_id):
        if user_id not in outfit_sets:
            rows = bind.execute(
                sa.text(
                    """
                    SELECT o.id, o.scheduled_for IS NULL AS lookbook, o.status::text AS status,
                           o.created_at, oi.item_id
                    FROM outfits o JOIN outfit_items oi ON oi.outfit_id = o.id
                    WHERE o.user_id = :u
                    """
                ),
                {"u": user_id},
            ).all()
            info: dict = {}
            for oid, lookbook, status, created_at, item_id in rows:
                entry = info.setdefault(
                    oid,
                    {"lookbook": lookbook, "status": status, "created": created_at, "items": set()},
                )
                entry["items"].add(item_id)
            outfit_sets[user_id] = info
        return outfit_sets[user_id]

    def next_title(user_id, locale):
        names = bind.execute(
            sa.text("SELECT name FROM outfits WHERE user_id = :u AND name IS NOT NULL"),
            {"u": user_id},
        ).scalars()
        numbers = [int(m.group(1)) for n in names if (m := _TITLE_NUMBER.match(n or ""))]
        word = "Kompliment" if (locale or "").lower().startswith("de") else "Compliment"
        return f"{word} {max(numbers, default=0) + 1}"

    for user_id, batch_id, day, created_at, items, locale in batches:
        pieces = set(items)
        info = outfits_of(user_id)
        same = [
            (v["created"], str(oid), oid, v)
            for oid, v in info.items()
            if v["items"] == pieces and v["status"] != "rejected"
        ]
        if not same:
            continue
        lookbook = [s for s in same if s[3]["lookbook"]]
        created = False
        if lookbook:
            entry_id = max(lookbook)[2]
            bind.execute(
                sa.text(
                    "UPDATE outfits SET name = :n WHERE id = :id "
                    "AND (name IS NULL OR btrim(name) = '')"
                ),
                {"n": next_title(user_id, locale), "id": entry_id},
            )
        else:
            source_id = max(same)[2]
            entry_id = uuid.uuid4()
            bind.execute(
                sa.text(
                    """
                    INSERT INTO outfits (id, user_id, occasion, scheduled_for, source, status,
                        cloned_from_outfit_id, source_item_id, name, reasoning, style_notes,
                        ai_raw_response, created_at, updated_at)
                    SELECT :id, user_id, occasion, NULL, 'manual', 'pending', id, source_item_id,
                        :name, reasoning, style_notes, ai_raw_response, now(), now()
                    FROM outfits WHERE id = :src
                    """
                ),
                {"id": entry_id, "name": next_title(user_id, locale), "src": source_id},
            )
            bind.execute(
                sa.text(
                    """
                    INSERT INTO outfit_items (outfit_id, item_id, position, layer_type)
                    SELECT :id, item_id, position, layer_type FROM outfit_items
                    WHERE outfit_id = :src
                    """
                ),
                {"id": entry_id, "src": source_id},
            )
            bind.execute(
                sa.text(
                    "INSERT INTO user_feedback (id, outfit_id, accepted, worn_with_modifications) "
                    "VALUES (:fid, :id, true, false)"
                ),
                {"fid": uuid.uuid4(), "id": entry_id},
            )
            info[entry_id] = {
                "lookbook": True,
                "status": "pending",
                "created": created_at,
                "items": set(pieces),
            }
            created = True
        bind.execute(
            sa.text(
                """
                INSERT INTO outfit_compliments
                    (id, user_id, outfit_id, day, batch_id, created_lookbook, created_at)
                VALUES (:id, :u, :o, :d, :b, :c, :t)
                """
            ),
            {
                "id": uuid.uuid4(),
                "u": user_id,
                "o": entry_id,
                "d": day,
                "b": batch_id,
                "c": created,
                "t": created_at,
            },
        )


def downgrade() -> None:
    # Lookbook entries made by compliments stay: they are ordinary looks by now.
    op.drop_index("ix_outfit_compliments_batch_id", table_name="outfit_compliments")
    op.drop_index("ix_outfit_compliments_outfit_id", table_name="outfit_compliments")
    op.drop_index("ix_outfit_compliments_user_id", table_name="outfit_compliments")
    op.drop_table("outfit_compliments")
