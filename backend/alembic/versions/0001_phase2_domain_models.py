"""Phase 2 domain models (non-destructive on existing Phase 1 database).

Revision ID: 0001_phase2_domain_models
Revises:
Create Date: 2026-12-02
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_phase2_domain_models"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    existing_tables = set(sa.inspect(bind).get_table_names())

    if "system_metadata" not in existing_tables:
        ts_default = (
            sa.text("(datetime('now'))")
            if bind.dialect.name == "sqlite"
            else sa.text("CURRENT_TIMESTAMP")
        )
        op.create_table(
            "system_metadata",
            sa.Column("key", sa.String(length=128), nullable=False),
            sa.Column("value", sa.Text(), nullable=False),
            sa.Column(
                "updated_at",
                sa.Text(),
                server_default=ts_default,
                nullable=False,
            ),
            sa.PrimaryKeyConstraint("key", name=op.f("pk_system_metadata")),
        )

    if "projects" not in existing_tables:
        op.create_table(
            "projects",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("name", sa.String(length=150), nullable=False),
            sa.Column("root_path", sa.String(length=512), nullable=False),
            sa.Column("repository_url", sa.String(length=512), nullable=True),
            sa.Column("language", sa.String(length=64), nullable=True),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_projects")),
            sa.UniqueConstraint("name", name=op.f("uq_projects_name")),
            sa.UniqueConstraint("root_path", name=op.f("uq_projects_root_path")),
        )
        op.create_index("ix_projects_status", "projects", ["status"], unique=False)

    if "project_files" not in existing_tables:
        op.create_table(
            "project_files",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("relative_path", sa.String(length=512), nullable=False),
            sa.Column("language", sa.String(length=64), nullable=True),
            sa.Column("size_bytes", sa.Integer(), nullable=False),
            sa.Column("sha256_hash", sa.String(length=64), nullable=True),
            sa.Column("last_analyzed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["project_id"],
                ["projects.id"],
                name=op.f("fk_project_files_project_id_projects"),
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_project_files")),
            sa.UniqueConstraint("project_id", "relative_path", name="uq_project_files_project_path"),
        )
        op.create_index("ix_project_files_project_id", "project_files", ["project_id"], unique=False)

    if "code_analyses" not in existing_tables:
        op.create_table(
            "code_analyses",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("trigger_source", sa.String(length=64), nullable=False),
            sa.Column("summary", sa.Text(), nullable=True),
            sa.Column("total_files_scanned", sa.Integer(), nullable=False),
            sa.Column("total_findings", sa.Integer(), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["project_id"],
                ["projects.id"],
                name=op.f("fk_code_analyses_project_id_projects"),
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_code_analyses")),
        )
        op.create_index("ix_code_analyses_project_id", "code_analyses", ["project_id"], unique=False)
        op.create_index("ix_code_analyses_status", "code_analyses", ["status"], unique=False)

    if "bug_findings" not in existing_tables:
        op.create_table(
            "bug_findings",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("analysis_id", sa.Integer(), nullable=False),
            sa.Column("project_file_id", sa.Integer(), nullable=True),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("severity", sa.String(length=32), nullable=False),
            sa.Column("category", sa.String(length=64), nullable=False),
            sa.Column("line_start", sa.Integer(), nullable=True),
            sa.Column("line_end", sa.Integer(), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("confidence", sa.Float(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["analysis_id"],
                ["code_analyses.id"],
                name=op.f("fk_bug_findings_analysis_id_code_analyses"),
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["project_file_id"],
                ["project_files.id"],
                name=op.f("fk_bug_findings_project_file_id_project_files"),
                ondelete="SET NULL",
            ),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_bug_findings")),
        )
        op.create_index("ix_bug_findings_analysis_id", "bug_findings", ["analysis_id"], unique=False)
        op.create_index(
            "ix_bug_findings_severity_status",
            "bug_findings",
            ["severity", "status"],
            unique=False,
        )

    if "repairs" not in existing_tables:
        op.create_table(
            "repairs",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("bug_finding_id", sa.Integer(), nullable=False),
            sa.Column("summary", sa.String(length=255), nullable=False),
            sa.Column("patch_diff", sa.Text(), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("verified_by_tests", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["bug_finding_id"],
                ["bug_findings.id"],
                name=op.f("fk_repairs_bug_finding_id_bug_findings"),
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_repairs")),
        )
        op.create_index("ix_repairs_bug_finding_id", "repairs", ["bug_finding_id"], unique=False)
        op.create_index("ix_repairs_status", "repairs", ["status"], unique=False)

    if "repair_history" not in existing_tables:
        op.create_table(
            "repair_history",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("repair_id", sa.Integer(), nullable=False),
            sa.Column("action", sa.String(length=64), nullable=False),
            sa.Column("previous_status", sa.String(length=32), nullable=True),
            sa.Column("new_status", sa.String(length=32), nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["repair_id"],
                ["repairs.id"],
                name=op.f("fk_repair_history_repair_id_repairs"),
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_repair_history")),
        )
        op.create_index(
            "ix_repair_history_repair_id", "repair_history", ["repair_id"], unique=False
        )


def downgrade() -> None:
    op.drop_index("ix_repair_history_repair_id", table_name="repair_history")
    op.drop_table("repair_history")
    op.drop_index("ix_repairs_status", table_name="repairs")
    op.drop_table("repairs")
    op.drop_index("ix_bug_findings_severity_status", table_name="bug_findings")
    op.drop_index("ix_bug_findings_analysis_id", table_name="bug_findings")
    op.drop_table("bug_findings")
    op.drop_index("ix_code_analyses_status", table_name="code_analyses")
    op.drop_index("ix_code_analyses_project_id", table_name="code_analyses")
    op.drop_table("code_analyses")
    op.drop_index("ix_project_files_project_id", table_name="project_files")
    op.drop_table("project_files")
    op.drop_index("ix_projects_status", table_name="projects")
    op.drop_table("projects")
