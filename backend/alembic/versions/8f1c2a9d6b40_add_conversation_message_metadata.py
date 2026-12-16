"""add conversation message metadata

Revision ID: 8f1c2a9d6b40
Revises: 5da0b4d847c1
Create Date: 2026-12-17 02:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8f1c2a9d6b40"
down_revision: str | None = "5da0b4d847c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversation_messages",
        sa.Column(
            "metadata_json",
            sa.JSON(),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    raise RuntimeError(
        "This migration is intentionally forward-only to protect persisted conversations."
    )
