"""Satztrainer (FR-23, FR-25) und Fehlerlog aus mehreren Quellen (ADR-11)

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-27 10:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NOW = sa.text("CURRENT_TIMESTAMP")


def upgrade() -> None:
    op.create_table(
        "drill_round",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("cefr_level", sa.String(length=2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "direction IN ('de_es', 'es_de')", name=op.f("ck_drill_round_direction_valid")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_drill_round")),
    )
    op.create_index(
        "ix_drill_round_user_created", "drill_round", ["user_id", "created_at"], unique=False
    )

    op.create_table(
        "drill_item",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("round_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("spanish", sa.Text(), nullable=False),
        sa.Column("german", sa.Text(), nullable=False),
        sa.Column("accepted_answers", sa.JSON(), nullable=False),
        sa.Column("hint", sa.Text(), nullable=False),
        sa.Column("focus", sa.String(length=32), nullable=False),
        sa.Column("hint_level", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("verdict", sa.String(length=8), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "hint_level BETWEEN 0 AND 3", name=op.f("ck_drill_item_hint_level_valid")
        ),
        sa.CheckConstraint(
            "verdict IS NULL OR verdict IN ('correct', 'almost', 'wrong')",
            name=op.f("ck_drill_item_verdict_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["round_id"],
            ["drill_round.id"],
            name=op.f("fk_drill_item_round_id_drill_round"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_drill_item")),
        sa.UniqueConstraint("round_id", "position", name="uq_drill_item_round_position"),
    )
    op.create_index(op.f("ix_drill_item_round_id"), "drill_item", ["round_id"], unique=False)

    op.create_table(
        "drill_attempt",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("verdict", sa.String(length=8), nullable=False),
        sa.Column("graded_by", sa.String(length=8), nullable=False),
        sa.Column("hint_level", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.CheckConstraint(
            "graded_by IN ('rule', 'model')", name=op.f("ck_drill_attempt_graded_by_valid")
        ),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["drill_item.id"],
            name=op.f("fk_drill_attempt_item_id_drill_item"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_drill_attempt")),
        sa.UniqueConstraint("item_id", "attempt_no", name="uq_drill_attempt_item_no"),
    )
    op.create_index(op.f("ix_drill_attempt_item_id"), "drill_attempt", ["item_id"], unique=False)

    # Fehlerlog: bestehende Einträge stammen alle aus Gesprächen, daher der Standardwert
    op.add_column(
        "error_log",
        sa.Column(
            "source", sa.String(length=16), server_default="conversation", nullable=False
        ),
    )
    op.add_column("error_log", sa.Column("drill_item_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_error_log_drill_item_id_drill_item"),
        "error_log",
        "drill_item",
        ["drill_item_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        op.f("ix_error_log_drill_item_id"), "error_log", ["drill_item_id"], unique=False
    )
    op.alter_column("error_log", "session_id", existing_type=sa.Uuid(), nullable=True)
    op.alter_column("error_log", "message_id", existing_type=sa.Uuid(), nullable=True)
    op.create_check_constraint(
        op.f("ck_error_log_exactly_one_source"),
        "error_log",
        "(source = 'conversation' AND session_id IS NOT NULL AND message_id IS NOT NULL"
        " AND drill_item_id IS NULL)"
        " OR (source = 'drill' AND drill_item_id IS NOT NULL"
        " AND session_id IS NULL AND message_id IS NULL)",
    )


def downgrade() -> None:
    # Einträge aus dem Satztrainer passen nicht ins alte Schema und gehen beim Zurückrollen verloren
    op.execute("DELETE FROM error_log WHERE source = 'drill'")
    op.drop_constraint(op.f("ck_error_log_exactly_one_source"), "error_log", type_="check")
    op.alter_column("error_log", "message_id", existing_type=sa.Uuid(), nullable=False)
    op.alter_column("error_log", "session_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_index(op.f("ix_error_log_drill_item_id"), table_name="error_log")
    op.drop_constraint(
        op.f("fk_error_log_drill_item_id_drill_item"), "error_log", type_="foreignkey"
    )
    op.drop_column("error_log", "drill_item_id")
    op.drop_column("error_log", "source")
    op.drop_index(op.f("ix_drill_attempt_item_id"), table_name="drill_attempt")
    op.drop_table("drill_attempt")
    op.drop_index(op.f("ix_drill_item_round_id"), table_name="drill_item")
    op.drop_table("drill_item")
    op.drop_index("ix_drill_round_user_created", table_name="drill_round")
    op.drop_table("drill_round")
