"""copy AI text to lookbook copies, drop dismissed suggestions

Revision ID: bbb8ea3f23ba
Revises: e7f8a9b0c1d2
Create Date: 2026-12-06

1. Lookbook entries and dated wears made from an AI suggestion did not carry its headline,
   highlights and tip, so the outfit page lost them after "Save to lookbook". Copies that have
   no AI text of their own get it from the look they were copied from, if that still has the
   same pieces. Run a few times so a wear of a lookbook copy of a suggestion gets it too.
2. Old skipped suggestions still showed under Outfits. From now on "Try another" keeps a
   suggestion as disliked (feedback accepted=False, "Disliked" chip) and every other skip
   deletes it. Old skipped rows cannot tell a dislike from an option left behind, so they are
   deleted. Only unanswered AI suggestions for a day, never worn or planned and without wear
   history, are removed.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "bbb8ea3f23ba"
down_revision: str | None = "e7f8a9b0c1d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ITEMS = "(SELECT array_agg(oi.item_id ORDER BY oi.item_id) FROM outfit_items oi WHERE oi.outfit_id = {})"


def upgrade() -> None:
    for _ in range(3):
        op.execute(
            f"""
            UPDATE outfits t
            SET reasoning = s.reasoning,
                style_notes = s.style_notes,
                ai_raw_response = s.ai_raw_response
            FROM outfits s
            WHERE t.cloned_from_outfit_id = s.id
              AND t.user_id = s.user_id
              AND t.reasoning IS NULL
              AND t.style_notes IS NULL
              AND t.ai_raw_response IS NULL
              AND (s.reasoning IS NOT NULL OR s.style_notes IS NOT NULL)
              AND {_ITEMS.format("t.id")} = {_ITEMS.format("s.id")}
            """
        )

    # data-safety: reviewed - Michael asked (2026-12-06) that old skipped suggestions leave the
    # Outfits list; only unanswered AI suggestions that were never worn, planned or kept.
    op.execute(
        """
        DELETE FROM outfits o
        WHERE o.status::text = 'skipped'
          AND o.scheduled_for IS NOT NULL
          AND o.source::text IN ('scheduled', 'on_demand')
          AND NOT EXISTS (
              SELECT 1 FROM user_feedback f WHERE f.outfit_id = o.id AND f.worn_at IS NOT NULL
          )
          AND NOT EXISTS (SELECT 1 FROM outfit_plans p WHERE p.outfit_id = o.id)
          AND NOT EXISTS (SELECT 1 FROM item_history h WHERE h.outfit_id = o.id)
        """
    )


def downgrade() -> None:
    # Copied text and deleted suggestions are not restored.
    pass
