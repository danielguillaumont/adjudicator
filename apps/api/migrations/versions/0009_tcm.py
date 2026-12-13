"""Microsoft TCM: collection tool, durable drifts and monitors (v2 M3).

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

_BEFORE = "tool IN ('scubagear', 'maester', 'prowler', 'manual')"
_AFTER = "tool IN ('scubagear', 'maester', 'prowler', 'tcm', 'manual')"


def _tools(condition: str) -> None:
    for table, name in (("collection_runs", "ck_run_tool"), ("checks", "ck_check_tool")):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_constraint(name, type_="check")
            batch_op.create_check_constraint(name, condition)


def upgrade() -> None:
    """Upgrade schema."""
    _tools(_AFTER)
    op.create_table(
        "config_drifts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("drift_uid", sa.String(length=64), nullable=False),
        sa.Column("monitor_uid", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=120), nullable=False),
        sa.Column("resource_name_redacted", sa.String(length=300), nullable=False),
        sa.Column("instance_redacted", sa.JSON(), nullable=False),
        sa.Column("properties_redacted", sa.JSON(), nullable=False),
        sa.Column("first_reported_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("status IN ('active', 'fixed', 'gone')", name="ck_config_drift_status"),
        sa.ForeignKeyConstraint(["last_run_id"], ["collection_runs.id"]),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "drift_uid", name="uq_config_drift_tenant_uid"),
    )
    with op.batch_alter_table("config_drifts", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_config_drifts_tenant_id"), ["tenant_id"], unique=False)
    op.create_table(
        "tcm_monitors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("monitor_uid", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=300), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("baseline_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("baseline_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "monitor_uid", name="uq_tcm_monitor_tenant_uid"),
    )
    with op.batch_alter_table("tcm_monitors", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_tcm_monitors_tenant_id"), ["tenant_id"], unique=False)


def downgrade() -> None:
    """Downgrade schema. Fails if TCM runs exist, rather than deleting them."""
    with op.batch_alter_table("tcm_monitors", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_tcm_monitors_tenant_id"))
    op.drop_table("tcm_monitors")
    with op.batch_alter_table("config_drifts", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_config_drifts_tenant_id"))
    op.drop_table("config_drifts")
    _tools(_BEFORE)
