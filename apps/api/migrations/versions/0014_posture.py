"""Authentication methods policy snapshots and Secure Score days (v5 M2).

Revision ID: 0014
Revises: 0013
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "auth_methods_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("taken_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("artifact_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["artifact_sha256"], ["artifacts.sha256"]),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("auth_methods_snapshots", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_auth_methods_snapshots_tenant_id"), ["tenant_id"], unique=False
        )
    op.create_table(
        "secure_score_days",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.String(length=10), nullable=False),
        sa.Column("current_score", sa.String(length=40), nullable=False),
        sa.Column("max_score", sa.String(length=40), nullable=False),
        sa.Column("controls", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "day", name="uq_secure_score_tenant_day"),
    )
    with op.batch_alter_table("secure_score_days", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_secure_score_days_tenant_id"), ["tenant_id"], unique=False
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("secure_score_days", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_secure_score_days_tenant_id"))
    op.drop_table("secure_score_days")
    with op.batch_alter_table("auth_methods_snapshots", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_auth_methods_snapshots_tenant_id"))
    op.drop_table("auth_methods_snapshots")
