"""Adaptive Runden: Lernkarten für Spaced Repetition mit FSRS (ADR-14)

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-27 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NOW = sa.text("CURRENT_TIMESTAMP")


def upgrade() -> None:
    op.create_table(
        "review_card",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("focus", sa.String(length=32), nullable=False),
        sa.Column("spanish", sa.Text(), nullable=False),
        sa.Column("german", sa.Text(), nullable=False),
        sa.Column("accepted_answers", sa.JSON(), nullable=False),
        sa.Column("hint", sa.Text(), nullable=False),
        sa.Column("repeat_exact", sa.Boolean(), nullable=False),
        sa.Column("state", sa.SmallInteger(), nullable=False),
        sa.Column("step", sa.Integer(), nullable=True),
        sa.Column("stability", sa.Float(), nullable=True),
        sa.Column("difficulty", sa.Float(), nullable=True),
        sa.Column("due", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_review", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviews", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.CheckConstraint(
            "direction IN ('de_es', 'es_de')", name=op.f("ck_review_card_direction_valid")
        ),
        sa.CheckConstraint("state BETWEEN 1 AND 3", name=op.f("ck_review_card_state_valid")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_card")),
    )
    op.create_index(
        "ix_review_card_user_direction_due",
        "review_card",
        ["user_id", "direction", "due"],
        unique=False,
    )
    op.add_column("drill_item", sa.Column("review_card_id", sa.Uuid(), nullable=True))
    op.add_column(
        "drill_item",
        sa.Column("is_review", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_foreign_key(
        op.f("fk_drill_item_review_card_id_review_card"),
        "drill_item",
        "review_card",
        ["review_card_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_drill_item_review_card_id"), "drill_item", ["review_card_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_drill_item_review_card_id"), table_name="drill_item")
    op.drop_constraint(
        op.f("fk_drill_item_review_card_id_review_card"), "drill_item", type_="foreignkey"
    )
    op.drop_column("drill_item", "is_review")
    op.drop_column("drill_item", "review_card_id")
    op.drop_index("ix_review_card_user_direction_due", table_name="review_card")
    op.drop_table("review_card")
