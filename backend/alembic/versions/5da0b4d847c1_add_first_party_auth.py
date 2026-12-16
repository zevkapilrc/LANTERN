"""add first-party PKCE authentication

Revision ID: 5da0b4d847c1
Revises: 41bc2ac81e2d
Create Date: 2026-12-17 01:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import lantern.models

revision: str = "5da0b4d847c1"
down_revision: str | None = "41bc2ac81e2d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("password_hash", sa.String(length=256), nullable=True))
    with op.batch_alter_table("conversations") as batch:
        batch.add_column(sa.Column("owner_user_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_conversations_owner_user_id_users",
            "users",
            ["owner_user_id"],
            ["id"],
            ondelete="CASCADE",
        )
    op.create_index(
        "ix_conversations_owner_updated",
        "conversations",
        ["owner_user_id", "updated_at"],
    )
    op.execute(
        sa.text(
            """
            UPDATE conversations
            SET owner_user_id = (
                SELECT projects.owner_id
                FROM projects
                WHERE projects.id = conversations.project_id
            )
            WHERE owner_user_id IS NULL
              AND EXISTS (
                  SELECT 1
                  FROM projects
                  WHERE projects.id = conversations.project_id
                    AND projects.owner_id IS NOT NULL
              )
            """
        )
    )
    op.create_table(
        "oauth_authorization_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.String(length=80), nullable=False),
        sa.Column("redirect_uri", sa.String(length=512), nullable=False),
        sa.Column("code_challenge", sa.String(length=128), nullable=False),
        sa.Column("state", sa.String(length=128), nullable=False),
        sa.Column("csrf_token_hash", sa.String(length=64), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("expires_at", lantern.models.UTCDateTime(), nullable=False),
        sa.Column("authorized_at", lantern.models.UTCDateTime(), nullable=True),
        sa.Column("consumed_at", lantern.models.UTCDateTime(), nullable=True),
        sa.Column("created_at", lantern.models.UTCDateTime(), nullable=False),
        sa.CheckConstraint(
            "length(code_challenge) = 43",
            name="ck_oauth_authorization_requests_challenge_length",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code_hash", name="uq_oauth_authorization_requests_code_hash"),
    )
    op.create_index(
        "ix_oauth_authorization_requests_expiry",
        "oauth_authorization_requests",
        ["expires_at"],
    )
    op.create_table(
        "user_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("token_type", sa.String(length=16), nullable=False),
        sa.Column("expires_at", lantern.models.UTCDateTime(), nullable=False),
        sa.Column("revoked_at", lantern.models.UTCDateTime(), nullable=True),
        sa.Column("created_at", lantern.models.UTCDateTime(), nullable=False),
        sa.CheckConstraint("token_type IN ('access', 'refresh')", name="ck_user_tokens_type"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_user_tokens_hash"),
    )
    op.create_index("ix_user_tokens_family", "user_tokens", ["family_id"])
    op.create_index("ix_user_tokens_expiry", "user_tokens", ["expires_at"])


def downgrade() -> None:
    raise RuntimeError(
        "This migration is intentionally forward-only to protect users and conversations."
    )
