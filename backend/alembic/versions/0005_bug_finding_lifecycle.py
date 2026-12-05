"""Add persistent bug finding resolution lifecycle columns and status normalization.

Revision ID: 0005_bug_finding_lifecycle
Revises: 0004_auth_and_ownership
Create Date: 2026-12-05
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_bug_finding_lifecycle"
down_revision: Union[str, Sequence[str], None] = "0004_auth_and_ownership"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_columns(table_name: str) -> set[str]:
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table_name)}


def _existing_indexes(table_name: str) -> set[str]:
    return {idx["name"] for idx in sa.inspect(op.get_bind()).get_indexes(table_name)}


def upgrade() -> None:
    cols = _existing_columns("bug_findings")
    with op.batch_alter_table("bug_findings") as batch_op:
        if "updated_at" not in cols:
            batch_op.add_column(
                sa.Column(
                    "updated_at",
                    sa.DateTime(timezone=True),
                    nullable=False,
                    server_default=sa.text("CURRENT_TIMESTAMP"),
                )
            )
        if "resolved_at" not in cols:
            batch_op.add_column(
                sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True)
            )
        if "dismissal_reason" not in cols:
            batch_op.add_column(sa.Column("dismissal_reason", sa.Text(), nullable=True))

    op.execute(sa.text("UPDATE bug_findings SET updated_at = created_at WHERE updated_at IS NULL"))
    op.execute(
        sa.text(
            "UPDATE bug_findings SET status = 'resolved', resolved_at = COALESCE(resolved_at, created_at) "
            "WHERE status = 'repaired'"
        )
    )
    op.execute(sa.text("UPDATE bug_findings SET status = 'open' WHERE status = 'acknowledged'"))

    indexes = _existing_indexes("bug_findings")
    if "ix_bug_findings_status" not in indexes:
        op.create_index("ix_bug_findings_status", "bug_findings", ["status"], unique=False)


def downgrade() -> None:
    indexes = _existing_indexes("bug_findings")
    if "ix_bug_findings_status" in indexes:
        op.drop_index("ix_bug_findings_status", table_name="bug_findings")

    cols = _existing_columns("bug_findings")
    with op.batch_alter_table("bug_findings") as batch_op:
        if "dismissal_reason" in cols:
            batch_op.drop_column("dismissal_reason")
        if "resolved_at" in cols:
            batch_op.drop_column("resolved_at")
        if "updated_at" in cols:
            batch_op.drop_column("updated_at")
