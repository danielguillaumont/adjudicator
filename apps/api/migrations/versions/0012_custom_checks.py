"""Allow Adjudicator's own custom checks as a collection tool (v5 M0).

Revision ID: 0012
Revises: 0011
"""

from __future__ import annotations

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

_BEFORE = "tool IN ('scubagear', 'maester', 'prowler', 'tcm', 'manual')"
_AFTER = "tool IN ('scubagear', 'maester', 'prowler', 'tcm', 'checks', 'manual')"


def _tools(condition: str) -> None:
    for table, name in (("collection_runs", "ck_run_tool"), ("checks", "ck_check_tool")):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_constraint(name, type_="check")
            batch_op.create_check_constraint(name, condition)


def upgrade() -> None:
    """Upgrade schema."""
    _tools(_AFTER)


def downgrade() -> None:
    """Downgrade schema. Fails if custom-check runs exist, rather than deleting them."""
    _tools(_BEFORE)
