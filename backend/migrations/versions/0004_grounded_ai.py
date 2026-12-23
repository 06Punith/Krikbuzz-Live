"""grounded AI jobs, commentary and innings summaries

Revision ID: 0004_grounded_ai
Revises: 0003_predictions_chat
Create Date: 2026-12-22 00:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_grounded_ai"
down_revision: str | None = "0003_predictions_chat"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_OUTBOX_EVENT_TYPES = (
    "event_type IN ('match_started', 'cycle_started', 'cycle_completed', "
    "'innings_started', 'innings_completed', 'ball', 'chat', 'leaderboard')"
)
_NEW_OUTBOX_EVENT_TYPES = (
    "event_type IN ('match_started', 'cycle_started', 'cycle_completed', "
    "'innings_started', 'innings_completed', 'ball', 'chat', 'leaderboard', "
    "'commentary', 'innings_summary')"
)


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_outbox_events_event_type_valid"),
        "outbox_events",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_outbox_events_event_type_valid"),
        "outbox_events",
        _NEW_OUTBOX_EVENT_TYPES,
    )

    op.create_table(
        "ai_jobs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("cycle_id", sa.Uuid(), nullable=False),
        sa.Column("ball_id", sa.Uuid(), nullable=True),
        sa.Column("innings_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="pending",
            nullable=False,
        ),
        sa.Column(
            "attempts",
            sa.SmallInteger(),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('commentary', 'innings_summary')",
            name=op.f("ck_ai_jobs_kind_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name=op.f("ck_ai_jobs_status_valid"),
        ),
        sa.CheckConstraint(
            "(kind = 'commentary' AND ball_id IS NOT NULL AND innings_id IS NULL) "
            "OR (kind = 'innings_summary' AND innings_id IS NOT NULL "
            "AND ball_id IS NULL)",
            name=op.f("ck_ai_jobs_target_consistent"),
        ),
        sa.CheckConstraint(
            "attempts >= 0", name=op.f("ck_ai_jobs_attempts_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["ball_id"],
            ["balls.id"],
            name=op.f("fk_ai_jobs_ball_id_balls"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["cycle_id"],
            ["match_cycles.id"],
            name=op.f("fk_ai_jobs_cycle_id_match_cycles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["innings_id"],
            ["innings.id"],
            name=op.f("fk_ai_jobs_innings_id_innings"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_ai_jobs_match_id_matches"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_jobs")),
    )
    op.create_index(
        "ix_ai_jobs_claim",
        "ai_jobs",
        ["status", "available_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_ai_jobs_match_created",
        "ai_jobs",
        ["match_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "uq_ai_jobs_commentary_ball",
        "ai_jobs",
        ["ball_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'commentary'"),
    )
    op.create_index(
        "uq_ai_jobs_innings_summary",
        "ai_jobs",
        ["innings_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'innings_summary'"),
    )

    op.create_table(
        "ai_commentary",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("cycle_id", sa.Uuid(), nullable=False),
        sa.Column("ball_id", sa.Uuid(), nullable=False),
        sa.Column("innings_id", sa.Uuid(), nullable=False),
        sa.Column("innings_number", sa.SmallInteger(), nullable=False),
        sa.Column("over_number", sa.SmallInteger(), nullable=False),
        sa.Column("delivery_in_over", sa.SmallInteger(), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("text", sa.String(length=700), nullable=False),
        sa.Column("provider", sa.String(length=24), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column(
            "is_fallback",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(text) BETWEEN 1 AND 700",
            name=op.f("ck_ai_commentary_text_length_valid"),
        ),
        sa.CheckConstraint(
            "provider IN ('gemini', 'fallback')",
            name=op.f("ck_ai_commentary_provider_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["ball_id"],
            ["balls.id"],
            name=op.f("fk_ai_commentary_ball_id_balls"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["cycle_id"],
            ["match_cycles.id"],
            name=op.f("fk_ai_commentary_cycle_id_match_cycles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["innings_id"],
            ["innings.id"],
            name=op.f("fk_ai_commentary_innings_id_innings"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_ai_commentary_match_id_matches"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_commentary")),
        sa.UniqueConstraint("ball_id", name=op.f("uq_ai_commentary_ball_id")),
    )
    op.create_index(
        "ix_ai_commentary_match_seq",
        "ai_commentary",
        ["match_id", "seq"],
        unique=False,
    )

    op.create_table(
        "innings_summaries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.String(length=64), nullable=False),
        sa.Column("cycle_id", sa.Uuid(), nullable=False),
        sa.Column("innings_id", sa.Uuid(), nullable=False),
        sa.Column("innings_number", sa.SmallInteger(), nullable=False),
        sa.Column(
            "highlights",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=24), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column(
            "is_fallback",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "jsonb_array_length(highlights) = 3",
            name=op.f("ck_innings_summaries_highlights_three"),
        ),
        sa.CheckConstraint(
            "provider IN ('gemini', 'fallback')",
            name=op.f("ck_innings_summaries_provider_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["cycle_id"],
            ["match_cycles.id"],
            name=op.f("fk_innings_summaries_cycle_id_match_cycles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["innings_id"],
            ["innings.id"],
            name=op.f("fk_innings_summaries_innings_id_innings"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_innings_summaries_match_id_matches"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_innings_summaries")),
        sa.UniqueConstraint("innings_id", name=op.f("uq_innings_summaries_innings_id")),
    )
    op.create_index(
        "ix_innings_summaries_match_created",
        "innings_summaries",
        ["match_id", "created_at"],
        unique=False,
    )

    # Backfill durable jobs for history persisted before Phase 5 so the worker
    # fills commentary and summaries for the current match without special
    # request-time work. Unique partial indexes make this safe to re-run.
    op.execute(
        "INSERT INTO ai_jobs (match_id, cycle_id, ball_id, kind, status) "
        "SELECT match_id, cycle_id, id, 'commentary', 'pending' FROM balls "
        "ON CONFLICT DO NOTHING"
    )
    op.execute(
        "INSERT INTO ai_jobs (match_id, cycle_id, innings_id, kind, status) "
        "SELECT mc.match_id, i.cycle_id, i.id, 'innings_summary', 'pending' "
        "FROM innings i "
        "JOIN match_cycles mc ON mc.id = i.cycle_id "
        "WHERE i.status = 'completed' "
        "ON CONFLICT DO NOTHING"
    )


def downgrade() -> None:
    op.drop_index("ix_innings_summaries_match_created", table_name="innings_summaries")
    op.drop_table("innings_summaries")

    op.drop_index("ix_ai_commentary_match_seq", table_name="ai_commentary")
    op.drop_table("ai_commentary")

    op.drop_index("uq_ai_jobs_innings_summary", table_name="ai_jobs")
    op.drop_index("uq_ai_jobs_commentary_ball", table_name="ai_jobs")
    op.drop_index("ix_ai_jobs_match_created", table_name="ai_jobs")
    op.drop_index("ix_ai_jobs_claim", table_name="ai_jobs")
    op.drop_table("ai_jobs")

    op.execute(
        "DELETE FROM outbox_events "
        "WHERE event_type IN ('commentary', 'innings_summary')"
    )
    op.drop_constraint(
        op.f("ck_outbox_events_event_type_valid"),
        "outbox_events",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_outbox_events_event_type_valid"),
        "outbox_events",
        _OLD_OUTBOX_EVENT_TYPES,
    )
