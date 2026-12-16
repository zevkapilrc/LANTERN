"""add project keys and event metadata

Revision ID: 3cbbce95174d
Revises: a76bfac28dbe
Create Date: 2026-12-16 00:35:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import lantern.models

revision: str = "3cbbce95174d"
down_revision: str | None = "a76bfac28dbe"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "project_api_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("key_prefix", sa.String(length=24), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", lantern.models.UTCDateTime(), nullable=True),
        sa.Column("revoked_at", lantern.models.UTCDateTime(), nullable=True),
        sa.Column("created_at", lantern.models.UTCDateTime(), nullable=False),
        sa.Column("updated_at", lantern.models.UTCDateTime(), nullable=False),
        sa.CheckConstraint("length(name) > 0", name="ck_project_api_keys_name_nonempty"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_hash", name="uq_project_api_keys_hash"),
        sa.UniqueConstraint("key_prefix", name="uq_project_api_keys_prefix"),
    )
    op.add_column(
        "test_cases",
        sa.Column(
            "source_type",
            sa.String(length=32),
            server_default=sa.text("'OFFLINE_IMPORT'"),
            nullable=False,
        ),
    )
    op.add_column("test_cases", sa.Column("model_name", sa.String(length=160), nullable=True))
    op.add_column("test_cases", sa.Column("model_version", sa.String(length=80), nullable=True))
    op.add_column("test_cases", sa.Column("context_text", sa.Text(), nullable=True))
    op.add_column(
        "test_cases",
        sa.Column(
            "occurred_at",
            lantern.models.UTCDateTime(),
            nullable=True,
        ),
    )
    op.execute("UPDATE test_cases SET occurred_at = created_at WHERE occurred_at IS NULL")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is intentionally forward-only to protect project API keys and event data."
    )
