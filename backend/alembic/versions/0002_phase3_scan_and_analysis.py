"""Phase 3 scan metadata, analysis status, and finding attribution columns.

Revision ID: 0002_phase3_scan_and_analysis
Revises: 0001_phase2_domain_models
Create Date: 2026-12-02
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_phase3_scan_and_analysis"
down_revision: Union[str, Sequence[str], None] = "0001_phase2_domain_models"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_columns(table_name: str) -> set[str]:
    bind = op.get_bind()
    return {col["name"] for col in sa.inspect(bind).get_columns(table_name)}


def upgrade() -> None:
    pf_cols = _existing_columns("project_files")
    with op.batch_alter_table("project_files") as batch_op:
        if "file_name" not in pf_cols:
            batch_op.add_column(sa.Column("file_name", sa.String(length=255), nullable=True))
        if "extension" not in pf_cols:
            batch_op.add_column(sa.Column("extension", sa.String(length=32), nullable=True))
        if "last_modified_at" not in pf_cols:
            batch_op.add_column(
                sa.Column("last_modified_at", sa.DateTime(timezone=True), nullable=True)
            )
        if "indexed_at" not in pf_cols:
            batch_op.add_column(
                sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True)
            )
        if "status" not in pf_cols:
            batch_op.add_column(
                sa.Column(
                    "status",
                    sa.String(length=32),
                    nullable=False,
                    server_default=sa.text("'active'"),
                )
            )

    ca_cols = _existing_columns("code_analyses")
    with op.batch_alter_table("code_analyses") as batch_op:
        if "gemini_status" not in ca_cols:
            batch_op.add_column(
                sa.Column(
                    "gemini_status",
                    sa.String(length=32),
                    nullable=False,
                    server_default=sa.text("'not_requested'"),
                )
            )
        if "error_message" not in ca_cols:
            batch_op.add_column(sa.Column("error_message", sa.Text(), nullable=True))

    bf_cols = _existing_columns("bug_findings")
    with op.batch_alter_table("bug_findings") as batch_op:
        if "rule_id" not in bf_cols:
            batch_op.add_column(sa.Column("rule_id", sa.String(length=64), nullable=True))
        if "detection_source" not in bf_cols:
            batch_op.add_column(
                sa.Column(
                    "detection_source",
                    sa.String(length=32),
                    nullable=False,
                    server_default=sa.text("'Static Analysis'"),
                )
            )
        if "suggested_resolution" not in bf_cols:
            batch_op.add_column(
                sa.Column("suggested_resolution", sa.Text(), nullable=True)
            )
        if "column_number" not in bf_cols:
            batch_op.add_column(sa.Column("column_number", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("bug_findings") as batch_op:
        batch_op.drop_column("column_number")
        batch_op.drop_column("suggested_resolution")
        batch_op.drop_column("detection_source")
        batch_op.drop_column("rule_id")

    with op.batch_alter_table("code_analyses") as batch_op:
        batch_op.drop_column("error_message")
        batch_op.drop_column("gemini_status")

    with op.batch_alter_table("project_files") as batch_op:
        batch_op.drop_column("status")
        batch_op.drop_column("indexed_at")
        batch_op.drop_column("last_modified_at")
        batch_op.drop_column("extension")
        batch_op.drop_column("file_name")
