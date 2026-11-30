"""Frameworks and mappings: catalog source, owner-supplied text, mapping decisions.

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("frameworks", schema=None) as batch_op:
        batch_op.add_column(sa.Column("source", sa.String(length=500), nullable=True))
        batch_op.add_column(sa.Column("catalog_sha256", sa.String(length=64), nullable=True))
    with op.batch_alter_table("controls", schema=None) as batch_op:
        batch_op.add_column(sa.Column("owner_text", sa.Text(), nullable=True))
        batch_op.add_column(
            sa.Column("owner_text_imported_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(sa.Column("position", sa.Integer(), server_default="0", nullable=False))
    with op.batch_alter_table("mappings", schema=None) as batch_op:
        batch_op.add_column(sa.Column("suggested_by", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("decided_by", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("decision_note", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("mappings", schema=None) as batch_op:
        batch_op.drop_column("decision_note")
        batch_op.drop_column("decided_by")
        batch_op.drop_column("suggested_by")
    with op.batch_alter_table("controls", schema=None) as batch_op:
        batch_op.drop_column("position")
        batch_op.drop_column("owner_text_imported_at")
        batch_op.drop_column("owner_text")
    with op.batch_alter_table("frameworks", schema=None) as batch_op:
        batch_op.drop_column("catalog_sha256")
        batch_op.drop_column("source")
