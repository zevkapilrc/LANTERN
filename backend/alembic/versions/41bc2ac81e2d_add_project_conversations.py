"""add project-scoped conversations

Revision ID: 41bc2ac81e2d
Revises: 3cbbce95174d
Create Date: 2026-12-17 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import lantern.models

revision: str = "41bc2ac81e2d"
down_revision: str | None = "3cbbce95174d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conversations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("created_at", lantern.models.UTCDateTime(), nullable=False),
        sa.Column("updated_at", lantern.models.UTCDateTime(), nullable=False),
        sa.CheckConstraint("length(title) > 0", name="ck_conversations_title_nonempty"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_conversations_project_updated",
        "conversations",
        ["project_id", "updated_at"],
    )
    op.create_table(
        "conversation_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", lantern.models.UTCDateTime(), nullable=False),
        sa.Column("updated_at", lantern.models.UTCDateTime(), nullable=False),
        sa.CheckConstraint("length(content) > 0", name="ck_conversation_messages_content_nonempty"),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="ck_conversation_messages_role"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_conversation_messages_conversation_created",
        "conversation_messages",
        ["conversation_id", "created_at"],
    )


def downgrade() -> None:
    raise RuntimeError(
        "This migration is intentionally forward-only to protect persisted conversations."
    )
