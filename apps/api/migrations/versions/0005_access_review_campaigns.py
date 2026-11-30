"""Access review campaigns: settings, campaigns and items; access_review evidence.

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

_KINDS_BEFORE = "kind IN ('check_result', 'document', 'screenshot', 'note')"
_KINDS_AFTER = "kind IN ('check_result', 'document', 'screenshot', 'note', 'access_review')"


def _evidence_kinds(condition: str) -> None:
    with op.batch_alter_table("evidence_items", schema=None) as batch_op:
        batch_op.drop_constraint("ck_evidence_kind", type_="check")
        batch_op.create_check_constraint("ck_evidence_kind", condition)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "access_settings",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("partner_domains", sa.JSON(), nullable=False),
        sa.Column("break_glass_object_ids", sa.JSON(), nullable=False),
        sa.Column("global_admin_limit", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("global_admin_limit > 0", name="access_ga_limit_positive"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("tenant_id"),
    )
    op.create_table(
        "review_campaigns",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("scope", sa.JSON(), nullable=False),
        sa.Column("reviewers", sa.JSON(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("hmac_key_ref", sa.String(length=100), nullable=False),
        sa.Column("created_by", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("report_sha256", sa.String(length=64), nullable=True),
        sa.CheckConstraint("status IN ('open', 'completed')", name="ck_campaign_status"),
        sa.ForeignKeyConstraint(
            ["report_sha256"],
            ["artifacts.sha256"],
        ),
        sa.ForeignKeyConstraint(["snapshot_id"], ["identity_snapshots.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "review_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("campaign_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("item_group", sa.String(length=32), nullable=False),
        sa.Column("reviewer_label", sa.String(length=200), nullable=False),
        sa.Column("grant_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("principal_object_id", sa.String(length=64), nullable=False),
        sa.Column("principal_key", sa.String(length=64), nullable=False),
        sa.Column("principal_label", sa.String(length=300), nullable=False),
        sa.Column("principal_kind", sa.String(length=32), nullable=False),
        sa.Column("resource_key", sa.String(length=200), nullable=False),
        sa.Column("resource_name", sa.String(length=300), nullable=False),
        sa.Column("privileged", sa.Boolean(), nullable=False),
        sa.Column("assignment_type", sa.String(length=32), nullable=False),
        sa.Column("scope", sa.String(length=300), nullable=False),
        sa.Column("facts", sa.JSON(), nullable=False),
        sa.Column("recommendations", sa.JSON(), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=True),
        sa.Column("justification", sa.Text(), nullable=True),
        sa.Column("decided_by", sa.String(length=200), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("decision IN ('keep', 'revoke', 'needs_info')", name="ck_item_decision"),
        sa.CheckConstraint(
            "item_group IN ('privileged_roles', 'other_roles', 'guests', 'app_permissions', 'groups')",
            name="ck_item_group",
        ),
        sa.ForeignKeyConstraint(["campaign_id"], ["review_campaigns.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("campaign_id", "grant_fingerprint", name="uq_item_campaign_grant"),
    )
    with op.batch_alter_table("review_items", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_review_items_campaign_id"), ["campaign_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_review_items_grant_fingerprint"), ["grant_fingerprint"], unique=False
        )
    _evidence_kinds(_KINDS_AFTER)


def downgrade() -> None:
    """Downgrade schema."""
    _evidence_kinds(_KINDS_BEFORE)
    with op.batch_alter_table("review_items", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_review_items_grant_fingerprint"))
        batch_op.drop_index(batch_op.f("ix_review_items_campaign_id"))

    op.drop_table("review_items")
    op.drop_table("review_campaigns")
    op.drop_table("access_settings")
