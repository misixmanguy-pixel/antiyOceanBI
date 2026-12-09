"""token_keepalive

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-09 05:00:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "token_keepalive_configs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_user_id", sa.Integer(), nullable=False),
        sa.Column("auto_refresh_enabled", sa.Boolean(), nullable=False),
        sa.Column("check_interval_minutes", sa.Integer(), nullable=False),
        sa.Column("access_refresh_ahead_minutes", sa.Integer(), nullable=False),
        sa.Column("refresh_token_ahead_days", sa.Integer(), nullable=False),
        sa.Column("max_retry_attempts", sa.Integer(), nullable=False),
        sa.Column("last_run_at", sa.DateTime(), nullable=True),
        sa.Column("last_run_summary", sa.String(length=500), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("token_keepalive_configs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_token_keepalive_configs_owner_user_id"), ["owner_user_id"], unique=True)

    op.create_table(
        "token_refresh_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_user_id", sa.Integer(), nullable=False),
        sa.Column("credential_id", sa.Integer(), nullable=True),
        sa.Column("credential_name", sa.String(length=100), nullable=False),
        sa.Column("platform_type", sa.String(length=32), nullable=False),
        sa.Column("trigger_source", sa.String(length=32), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("rotation_version", sa.Integer(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("message", sa.String(length=500), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["credential_id"], ["app_credentials.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("token_refresh_logs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_token_refresh_logs_created_at"), ["created_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_token_refresh_logs_owner_user_id"), ["owner_user_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("token_refresh_logs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_token_refresh_logs_owner_user_id"))
        batch_op.drop_index(batch_op.f("ix_token_refresh_logs_created_at"))

    op.drop_table("token_refresh_logs")
    with op.batch_alter_table("token_keepalive_configs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_token_keepalive_configs_owner_user_id"))

    op.drop_table("token_keepalive_configs")
