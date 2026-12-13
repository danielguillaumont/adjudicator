"""OSCAL crosswalks and derived mappings (v3 M5).

Revision ID: 0010
Revises: 0009
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

_BEFORE = "origin IN ('curated', 'ai_suggested', 'owner')"
_AFTER = "origin IN ('curated', 'ai_suggested', 'owner', 'derived')"


def _origins(condition: str) -> None:
    with op.batch_alter_table("mappings", schema=None) as batch_op:
        batch_op.drop_constraint("ck_mapping_origin", type_="check")
        batch_op.create_check_constraint("ck_mapping_origin", condition)


def upgrade() -> None:
    """Upgrade schema."""
    _origins(_AFTER)
    op.create_table(
        "crosswalk_pairs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("crosswalk", sa.String(length=200), nullable=False),
        sa.Column("source_control_id", sa.Uuid(), nullable=False),
        sa.Column("target_control_id", sa.Uuid(), nullable=False),
        sa.Column("relationship", sa.String(length=64), nullable=False),
        sa.Column("file_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["source_control_id"], ["controls.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_control_id"], ["controls.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "crosswalk",
            "source_control_id",
            "target_control_id",
            "relationship",
            name="uq_crosswalk_pair",
        ),
    )
    with op.batch_alter_table("crosswalk_pairs", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_crosswalk_pairs_source_control_id"), ["source_control_id"], unique=False
        )


def downgrade() -> None:
    """Downgrade schema. Fails if derived mappings exist, rather than deleting them."""
    with op.batch_alter_table("crosswalk_pairs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_crosswalk_pairs_source_control_id"))
    op.drop_table("crosswalk_pairs")
    _origins(_BEFORE)
