"""Auditor evidence request lists (v3 M6).

Revision ID: 0011
Revises: 0010
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "request_lists",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("auditor_redacted", sa.String(length=200), nullable=True),
        sa.Column("framework_key", sa.String(length=60), nullable=True),
        sa.Column("source_file", sa.String(length=300), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("request_lists", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_request_lists_tenant_id"), ["tenant_id"], unique=False)
    op.create_table(
        "evidence_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("list_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("ref", sa.String(length=80), nullable=False),
        sa.Column("text_redacted", sa.Text(), nullable=False),
        sa.Column("hint_redacted", sa.Text(), nullable=True),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.ForeignKeyConstraint(["list_id"], ["request_lists.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("list_id", "position", name="uq_evidence_request_position"),
    )
    op.create_table(
        "request_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("control_id", sa.Uuid(), nullable=True),
        sa.Column("evidence_id", sa.Uuid(), nullable=True),
        sa.Column("origin", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("decided_by", sa.String(length=200), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("origin IN ('suggested', 'owner')", name="ck_request_link_origin"),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')", name="ck_request_link_status"
        ),
        sa.CheckConstraint(
            "(control_id IS NULL) <> (evidence_id IS NULL)", name="ck_request_link_target"
        ),
        sa.ForeignKeyConstraint(["control_id"], ["controls.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["evidence_id"], ["evidence_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["request_id"], ["evidence_requests.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("request_links", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_request_links_request_id"), ["request_id"], unique=False
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("request_links", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_request_links_request_id"))
    op.drop_table("request_links")
    op.drop_table("evidence_requests")
    with op.batch_alter_table("request_lists", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_request_lists_tenant_id"))
    op.drop_table("request_lists")
