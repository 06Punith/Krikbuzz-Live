"""predictions, leaderboard scoring and moderated chat

Revision ID: 0003_predictions_chat
Revises: 0002_cricket
Create Date: 2026-12-22 00:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_predictions_chat"
down_revision: str | None = "0002_cricket"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_OUTBOX_EVENT_TYPES = (
    "event_type IN ('match_started', 'cycle_started', 'cycle_completed', "
    "'innings_started', 'innings_completed', 'ball')"
)
_NEW_OUTBOX_EVENT_TYPES = (
    "event_type IN ('match_started', 'cycle_started', 'cycle_completed', "
    "'innings_started', 'innings_completed', 'ball', 'chat', 'leaderboard')"
)


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_outbox_events_event_type_valid"),
        "outbox_events",
        type_="check",
    )
    op.alter_column(
        "outbox_events",
        "cycle_id",
        existing_type=sa.Uuid(),
        nullable=True,
    )
    op.create_check_constraint(
        op.f("ck_outbox_events_event_type_valid"),
        "outbox_events",
        _NEW_OUTBOX_EVENT_TYPES,
    )

    op.create_table(
        "predictions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("cycle_id", sa.Uuid(), nullable=False),
        sa.Column("innings_id", sa.Uuid(), nullable=False),
        sa.Column("innings_number", sa.SmallInteger(), nullable=False),
        sa.Column("over_number", sa.SmallInteger(), nullable=False),
        sa.Column("bucket", sa.String(length=5), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "bucket IN ('0-5', '6-10', '11+')",
            name=op.f("ck_predictions_bucket_valid"),
        ),
        sa.CheckConstraint(
            "innings_number IN (1, 2)",
            name=op.f("ck_predictions_innings_number_valid"),
        ),
        sa.CheckConstraint(
            "over_number BETWEEN 1 AND 20",
            name=op.f("ck_predictions_over_number_range"),
        ),
        sa.ForeignKeyConstraint(
            ["cycle_id"],
            ["match_cycles.id"],
            name=op.f("fk_predictions_cycle_id_match_cycles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["innings_id"],
            ["innings.id"],
            name=op.f("fk_predictions_innings_id_innings"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_predictions_match_id_matches"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_predictions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_predictions")),
        sa.UniqueConstraint(
            "user_id",
            "match_id",
            "cycle_id",
            "innings_number",
            "over_number",
            name=op.f("uq_predictions_user_match_cycle_innings_over"),
        ),
    )
    op.create_index(
        "ix_predictions_match_innings_over",
        "predictions",
        ["match_id", "innings_id", "over_number"],
        unique=False,
    )
    op.create_index(
        "ix_predictions_user_match_created",
        "predictions",
        ["user_id", "match_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "prediction_scores",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("prediction_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("cycle_id", sa.Uuid(), nullable=False),
        sa.Column("innings_id", sa.Uuid(), nullable=False),
        sa.Column("innings_number", sa.SmallInteger(), nullable=False),
        sa.Column("over_number", sa.SmallInteger(), nullable=False),
        sa.Column("predicted_bucket", sa.String(length=5), nullable=False),
        sa.Column("actual_runs", sa.Integer(), nullable=False),
        sa.Column("actual_bucket", sa.String(length=5), nullable=False),
        sa.Column("points", sa.SmallInteger(), nullable=False),
        sa.Column("is_exact", sa.Boolean(), nullable=False),
        sa.Column("is_correct", sa.Boolean(), nullable=False),
        sa.Column(
            "scored_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "actual_bucket IN ('0-5', '6-10', '11+')",
            name=op.f("ck_prediction_scores_actual_bucket_valid"),
        ),
        sa.CheckConstraint(
            "actual_runs >= 0",
            name=op.f("ck_prediction_scores_actual_runs_non_negative"),
        ),
        sa.CheckConstraint(
            "is_correct = (points > 0)",
            name=op.f("ck_prediction_scores_correct_points_consistent"),
        ),
        sa.CheckConstraint(
            "(is_exact = true AND points = 10) OR "
            "(is_exact = false AND points IN (0, 3))",
            name=op.f("ck_prediction_scores_exact_points_consistent"),
        ),
        sa.CheckConstraint(
            "points IN (0, 3, 10)",
            name=op.f("ck_prediction_scores_points_valid"),
        ),
        sa.CheckConstraint(
            "predicted_bucket IN ('0-5', '6-10', '11+')",
            name=op.f("ck_prediction_scores_predicted_bucket_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["cycle_id"],
            ["match_cycles.id"],
            name=op.f("fk_prediction_scores_cycle_id_match_cycles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["innings_id"],
            ["innings.id"],
            name=op.f("fk_prediction_scores_innings_id_innings"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_prediction_scores_match_id_matches"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["prediction_id"],
            ["predictions.id"],
            name=op.f("fk_prediction_scores_prediction_id_predictions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_prediction_scores_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_prediction_scores")),
        sa.UniqueConstraint(
            "prediction_id", name=op.f("uq_prediction_scores_prediction_id")
        ),
        sa.UniqueConstraint(
            "match_id",
            "cycle_id",
            "innings_number",
            "over_number",
            "user_id",
            name=op.f("uq_prediction_scores_fan_over"),
        ),
    )
    op.create_index(
        "ix_prediction_scores_match_user",
        "prediction_scores",
        ["match_id", "user_id"],
        unique=False,
    )
    op.create_index(
        "ix_prediction_scores_match_points",
        "prediction_scores",
        ["match_id", "points"],
        unique=False,
    )

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.String(length=80), nullable=False),
        sa.Column("text", sa.String(length=280), nullable=False),
        sa.Column(
            "moderation_status",
            sa.String(length=16),
            server_default="accepted",
            nullable=False,
        ),
        sa.Column("moderation_category", sa.String(length=64), nullable=True),
        sa.Column("moderation_reason", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "moderation_status = 'accepted'",
            name=op.f("ck_chat_messages_moderation_status_valid"),
        ),
        sa.CheckConstraint(
            "char_length(text) BETWEEN 1 AND 280",
            name=op.f("ck_chat_messages_text_length_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_chat_messages_match_id_matches"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_chat_messages_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_messages")),
    )
    op.create_index(
        "ix_chat_messages_match_created",
        "chat_messages",
        ["match_id", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_chat_messages_user_created",
        "chat_messages",
        ["user_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_chat_messages_user_created", table_name="chat_messages")
    op.drop_index("ix_chat_messages_match_created", table_name="chat_messages")
    op.drop_table("chat_messages")

    op.drop_index("ix_prediction_scores_match_points", table_name="prediction_scores")
    op.drop_index("ix_prediction_scores_match_user", table_name="prediction_scores")
    op.drop_table("prediction_scores")

    op.drop_index("ix_predictions_user_match_created", table_name="predictions")
    op.drop_index("ix_predictions_match_innings_over", table_name="predictions")
    op.drop_table("predictions")

    # Earlier releases cannot represent chat/leaderboard rows or cycle-less
    # outbox rows, so remove them before restoring the NOT NULL/check contract.
    op.execute(
        "DELETE FROM outbox_events "
        "WHERE event_type IN ('chat', 'leaderboard') OR cycle_id IS NULL"
    )
    op.drop_constraint(
        op.f("ck_outbox_events_event_type_valid"),
        "outbox_events",
        type_="check",
    )
    op.alter_column(
        "outbox_events",
        "cycle_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
    op.create_check_constraint(
        op.f("ck_outbox_events_event_type_valid"),
        "outbox_events",
        _OLD_OUTBOX_EVENT_TYPES,
    )
