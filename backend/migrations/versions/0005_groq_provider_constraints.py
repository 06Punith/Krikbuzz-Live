"""allow groq provider in grounded AI results

Revision ID: 0005_groq_provider_constraints
Revises: 0004_grounded_ai
Create Date: 2026-12-27 00:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0005_groq_provider_constraints"
down_revision: str | None = "0004_grounded_ai"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("ai_commentary", "innings_summaries")


def upgrade() -> None:
    for table in _TABLES:
        constraint = op.f(f"ck_{table}_provider_valid")
        op.drop_constraint(constraint, table, type_="check")
        op.create_check_constraint(
            constraint,
            table,
            "provider IN ('gemini', 'groq', 'fallback')",
        )


def downgrade() -> None:
    for table in _TABLES:
        constraint = op.f(f"ck_{table}_provider_valid")
        op.drop_constraint(constraint, table, type_="check")
        op.create_check_constraint(
            constraint,
            table,
            "provider IN ('gemini', 'fallback')",
        )
