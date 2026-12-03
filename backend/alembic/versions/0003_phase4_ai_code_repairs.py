"""Phase 4 AI-assisted code repair columns and indexes.

Revision ID: 0003_phase4_ai_code_repairs
Revises: 0002_phase3_scan_and_analysis
Create Date: 2026-12-03
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_phase4_ai_code_repairs"
down_revision: Union[str, Sequence[str], None] = "0002_phase3_scan_and_analysis"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_columns(table_name: str) -> set[str]:
    bind = op.get_bind()
    return {col["name"] for col in sa.inspect(bind).get_columns(table_name)}


def _existing_indexes(table_name: str) -> set[str]:
    bind = op.get_bind()
    return {idx["name"] for idx in sa.inspect(bind).get_indexes(table_name)}


def upgrade() -> None:
    cols = _existing_columns("repairs")
    with op.batch_alter_table("repairs") as batch_op:
        if "project_id" not in cols:
            batch_op.add_column(sa.Column("project_id", sa.Integer(), nullable=True))
        if "project_file_id" not in cols:
            batch_op.add_column(sa.Column("project_file_id", sa.Integer(), nullable=True))
        if "analysis_id" not in cols:
            batch_op.add_column(sa.Column("analysis_id", sa.Integer(), nullable=True))
        if "original_sha256" not in cols:
            batch_op.add_column(sa.Column("original_sha256", sa.String(length=64), nullable=True))
        if "proposed_sha256" not in cols:
            batch_op.add_column(sa.Column("proposed_sha256", sa.String(length=64), nullable=True))
        if "original_content_backup" not in cols:
            batch_op.add_column(sa.Column("original_content_backup", sa.Text(), nullable=True))
        if "proposed_content" not in cols:
            batch_op.add_column(sa.Column("proposed_content", sa.Text(), nullable=True))
        if "explanation" not in cols:
            batch_op.add_column(sa.Column("explanation", sa.Text(), nullable=True))
        if "expected_impact" not in cols:
            batch_op.add_column(sa.Column("expected_impact", sa.Text(), nullable=True))
        if "potential_risks" not in cols:
            batch_op.add_column(sa.Column("potential_risks", sa.Text(), nullable=True))
        if "verification_recommendations" not in cols:
            batch_op.add_column(sa.Column("verification_recommendations", sa.Text(), nullable=True))
        if "generation_status" not in cols:
            batch_op.add_column(
                sa.Column(
                    "generation_status",
                    sa.String(length=32),
                    nullable=False,
                    server_default=sa.text("'generated'"),
                )
            )
        if "approval_status" not in cols:
            batch_op.add_column(
                sa.Column(
                    "approval_status",
                    sa.String(length=32),
                    nullable=False,
                    server_default=sa.text("'awaiting_approval'"),
                )
            )
        if "application_status" not in cols:
            batch_op.add_column(
                sa.Column(
                    "application_status",
                    sa.String(length=32),
                    nullable=False,
                    server_default=sa.text("'not_applied'"),
                )
            )
        if "verification_status" not in cols:
            batch_op.add_column(
                sa.Column(
                    "verification_status",
                    sa.String(length=32),
                    nullable=False,
                    server_default=sa.text("'not_verified'"),
                )
            )
        if "verification_summary" not in cols:
            batch_op.add_column(sa.Column("verification_summary", sa.Text(), nullable=True))
        if "error_message" not in cols:
            batch_op.add_column(sa.Column("error_message", sa.Text(), nullable=True))
        if "applied_at" not in cols:
            batch_op.add_column(sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True))
        if "rolled_back_at" not in cols:
            batch_op.add_column(
                sa.Column("rolled_back_at", sa.DateTime(timezone=True), nullable=True)
            )

    indexes = _existing_indexes("repairs")
    for idx_name, col_name in [
        ("ix_repairs_project_id", "project_id"),
        ("ix_repairs_project_file_id", "project_file_id"),
        ("ix_repairs_analysis_id", "analysis_id"),
        ("ix_repairs_approval_status", "approval_status"),
        ("ix_repairs_application_status", "application_status"),
    ]:
        if idx_name not in indexes:
            op.create_index(idx_name, "repairs", [col_name])


def downgrade() -> None:
    for idx_name in [
        "ix_repairs_application_status",
        "ix_repairs_approval_status",
        "ix_repairs_analysis_id",
        "ix_repairs_project_file_id",
        "ix_repairs_project_id",
    ]:
        op.drop_index(idx_name, table_name="repairs")

    with op.batch_alter_table("repairs") as batch_op:
        for col_name in [
            "rolled_back_at",
            "applied_at",
            "error_message",
            "verification_summary",
            "verification_status",
            "application_status",
            "approval_status",
            "generation_status",
            "verification_recommendations",
            "potential_risks",
            "expected_impact",
            "explanation",
            "proposed_content",
            "original_content_backup",
            "proposed_sha256",
            "original_sha256",
            "analysis_id",
            "project_file_id",
            "project_id",
        ]:
            batch_op.drop_column(col_name)
