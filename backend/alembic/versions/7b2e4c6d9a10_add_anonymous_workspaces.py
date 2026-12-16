"""add anonymous browser workspaces

Revision ID: 7b2e4c6d9a10
Revises: 2b7c1a4e9d31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b2e4c6d9a10"
down_revision: str | None = "2b7c1a4e9d31"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "anonymous_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id"),
    )
    with op.batch_alter_table("conversations") as batch:
        batch.add_column(sa.Column("owner_session_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_conversations_owner_session_id_anonymous_sessions",
            "anonymous_sessions",
            ["owner_session_id"],
            ["id"],
            ondelete="CASCADE",
        )
    with op.batch_alter_table("ai_usage") as batch:
        batch.alter_column("user_id", existing_type=sa.Uuid(), nullable=True)
        batch.add_column(sa.Column("owner_session_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_ai_usage_owner_session_id_anonymous_sessions",
            "anonymous_sessions",
            ["owner_session_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_unique_constraint(
            "uq_ai_usage_session_day", ["owner_session_id", "usage_date"]
        )
    with op.batch_alter_table("knowledge_items") as batch:
        batch.alter_column("owner_user_id", existing_type=sa.Uuid(), nullable=True)
        batch.add_column(sa.Column("owner_session_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_knowledge_items_owner_session_id_anonymous_sessions",
            "anonymous_sessions",
            ["owner_session_id"],
            ["id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    with op.batch_alter_table("conversations") as batch:
        batch.drop_constraint(
            "fk_conversations_owner_session_id_anonymous_sessions", type_="foreignkey"
        )
        batch.drop_column("owner_session_id")
    with op.batch_alter_table("ai_usage") as batch:
        batch.drop_constraint("uq_ai_usage_session_day", type_="unique")
        batch.drop_constraint("fk_ai_usage_owner_session_id_anonymous_sessions", type_="foreignkey")
        batch.drop_column("owner_session_id")
        batch.alter_column("user_id", existing_type=sa.Uuid(), nullable=False)
    with op.batch_alter_table("knowledge_items") as batch:
        batch.drop_constraint(
            "fk_knowledge_items_owner_session_id_anonymous_sessions", type_="foreignkey"
        )
        batch.drop_column("owner_session_id")
        batch.alter_column("owner_user_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_table("anonymous_sessions")
