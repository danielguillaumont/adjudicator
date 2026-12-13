"""Allow Prowler as a collection tool (v2 M1).

Revision ID: 0008
Revises: 0007
"""

from __future__ import annotations

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

_BEFORE = "tool IN ('scubagear', 'maester', 'manual')"
_AFTER = "tool IN ('scubagear', 'maester', 'prowler', 'manual')"


def _tools(condition: str) -> None:
    for table, name in (("collection_runs", "ck_run_tool"), ("checks", "ck_check_tool")):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_constraint(name, type_="check")
            batch_op.create_check_constraint(name, condition)


def upgrade() -> None:
    """Upgrade schema."""
    _tools(_AFTER)


def downgrade() -> None:
    """Downgrade schema. Fails if Prowler runs exist, rather than deleting them."""
    _tools(_BEFORE)
