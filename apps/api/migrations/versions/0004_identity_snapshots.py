"""Identity snapshots from Microsoft Graph: snapshots, principals, resources, grants.

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "identity_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("taken_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completeness", sa.String(length=32), nullable=False),
        sa.Column("missing_scopes", sa.JSON(), nullable=False),
        sa.Column("unknowns", sa.JSON(), nullable=False),
        sa.Column("counts", sa.JSON(), nullable=False),
        sa.Column("artifact_sha256", sa.String(length=64), nullable=False),
        sa.Column("collector_version", sa.String(length=50), nullable=False),
        sa.CheckConstraint(
            "completeness IN ('complete', 'partial')", name="ck_snapshot_completeness"
        ),
        sa.ForeignKeyConstraint(
            ["artifact_sha256"],
            ["artifacts.sha256"],
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "artifact_sha256", name="uq_snapshot_tenant_artifact"),
    )
    with op.batch_alter_table("identity_snapshots", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_identity_snapshots_taken_at"), ["taken_at"], unique=False
        )

    op.create_table(
        "identity_principals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("object_id", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("display_name_redacted", sa.String(length=300), nullable=False),
        sa.Column("upn_redacted", sa.String(length=64), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sign_in", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sign_in_unknown_reason", sa.String(length=300), nullable=True),
        sa.Column("home_domain", sa.String(length=253), nullable=True),
        sa.Column("attributes", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('member', 'guest', 'service_principal', 'group')", name="ck_principal_kind"
        ),
        sa.ForeignKeyConstraint(["snapshot_id"], ["identity_snapshots.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("snapshot_id", "object_id", name="uq_principal_snapshot_object"),
    )
    with op.batch_alter_table("identity_principals", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_identity_principals_snapshot_id"), ["snapshot_id"], unique=False
        )

    op.create_table(
        "identity_resources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("resource_key", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("display_name", sa.String(length=300), nullable=False),
        sa.Column("privileged", sa.Boolean(), nullable=False),
        sa.Column("attributes", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('directory_role', 'group', 'app_role', 'oauth_scope')",
            name="ck_resource_kind",
        ),
        sa.ForeignKeyConstraint(["snapshot_id"], ["identity_snapshots.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("snapshot_id", "resource_key", name="uq_resource_snapshot_key"),
    )
    with op.batch_alter_table("identity_resources", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_identity_resources_snapshot_id"), ["snapshot_id"], unique=False
        )

    op.create_table(
        "identity_grants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("assignment_type", sa.String(length=32), nullable=False),
        sa.Column("scope", sa.String(length=300), nullable=False),
        sa.Column("grant_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("attributes", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "assignment_type IN ('active', 'eligible', 'member', 'owner', 'app_permission', 'delegated_grant')",
            name="ck_grant_assignment_type",
        ),
        sa.ForeignKeyConstraint(["principal_id"], ["identity_principals.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resource_id"], ["identity_resources.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["identity_snapshots.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "snapshot_id", "grant_fingerprint", name="uq_grant_snapshot_fingerprint"
        ),
    )
    with op.batch_alter_table("identity_grants", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_identity_grants_grant_fingerprint"), ["grant_fingerprint"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_identity_grants_snapshot_id"), ["snapshot_id"], unique=False
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("identity_grants", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_identity_grants_snapshot_id"))
        batch_op.drop_index(batch_op.f("ix_identity_grants_grant_fingerprint"))

    op.drop_table("identity_grants")
    with op.batch_alter_table("identity_resources", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_identity_resources_snapshot_id"))

    op.drop_table("identity_resources")
    with op.batch_alter_table("identity_principals", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_identity_principals_snapshot_id"))

    op.drop_table("identity_principals")
    with op.batch_alter_table("identity_snapshots", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_identity_snapshots_taken_at"))

    op.drop_table("identity_snapshots")
