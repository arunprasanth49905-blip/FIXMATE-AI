"""Add missing foreign-key constraints on projects.owner_id and repairs references.

Revision ID: 0006_add_missing_foreign_keys
Revises: 0005_bug_finding_lifecycle
Create Date: 2026-12-05
"""

from typing import Optional, Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006_add_missing_foreign_keys"
down_revision: Union[str, Sequence[str], None] = "0005_bug_finding_lifecycle"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_PROJECTS_FK = (
    "fk_projects_owner_id_users",
    ["owner_id"],
    "users",
    ["id"],
    "CASCADE",
)

_REPAIRS_FKS = [
    ("fk_repairs_project_id_projects", ["project_id"], "projects", ["id"], "CASCADE"),
    (
        "fk_repairs_project_file_id_project_files",
        ["project_file_id"],
        "project_files",
        ["id"],
        "SET NULL",
    ),
    ("fk_repairs_analysis_id_code_analyses", ["analysis_id"], "code_analyses", ["id"], "SET NULL"),
]


def _fk_signature(fk: dict) -> tuple[tuple[str, ...], str, tuple[str, ...]]:
    return (
        tuple(fk.get("constrained_columns") or ()),
        str(fk.get("referred_table") or ""),
        tuple(fk.get("referred_columns") or ()),
    )


def _find_matching_fk_name(
    existing_fks: list[dict],
    cols: list[str],
    ref_table: str,
    ref_cols: list[str],
) -> Optional[str]:
    target = (tuple(cols), ref_table, tuple(ref_cols))
    for fk in existing_fks:
        if _fk_signature(fk) == target:
            return fk.get("name")
    return None


def _check_orphans(table: str, col: str, ref_table: str, ref_col: str) -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            f"SELECT id FROM {table} "
            f"WHERE {col} IS NOT NULL AND {col} NOT IN (SELECT {ref_col} FROM {ref_table}) "
            f"ORDER BY id ASC"
        )
    ).fetchall()
    if rows:
        orphan_ids = [int(r[0]) for r in rows]
        raise RuntimeError(
            f"Migration aborted: orphaned references in {table}.{col} -> {ref_table}.{ref_col}. "
            f"Affected {table} row IDs: {orphan_ids}"
        )


def _ensure_index(table: str, index_name: str, columns: list[str], unique: bool = False) -> None:
    bind = op.get_bind()
    existing = {idx["name"] for idx in sa.inspect(bind).get_indexes(table)}
    if index_name not in existing:
        op.create_index(index_name, table, columns, unique=unique)


def _verify_sqlite_foreign_keys() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        return
    violations = bind.execute(sa.text("PRAGMA foreign_key_check")).fetchall()
    if violations:
        raise RuntimeError(
            f"Foreign key integrity check failed after migration: {violations}"
        )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    # Mandatory orphan preflight before any table rebuild
    _check_orphans("projects", "owner_id", "users", "id")
    _check_orphans("repairs", "project_id", "projects", "id")
    _check_orphans("repairs", "project_file_id", "project_files", "id")
    _check_orphans("repairs", "analysis_id", "code_analyses", "id")

    recreate_mode = "always" if bind.dialect.name == "sqlite" else "auto"

    # 1. Add missing FK on projects.owner_id -> users.id (ON DELETE CASCADE)
    proj_fks = inspector.get_foreign_keys("projects")
    fk_name, cols, ref_table, ref_cols, ondelete = _PROJECTS_FK
    if _find_matching_fk_name(proj_fks, cols, ref_table, ref_cols) is None:
        with op.batch_alter_table("projects", recreate=recreate_mode) as batch_op:
            batch_op.create_foreign_key(
                fk_name,
                ref_table,
                cols,
                ref_cols,
                ondelete=ondelete,
            )
        _ensure_index("projects", "ix_projects_status", ["status"])
        _ensure_index("projects", "ix_projects_owner_id", ["owner_id"])

    # 2. Add missing FKs on repairs.{project_id, project_file_id, analysis_id}
    rep_fks = sa.inspect(bind).get_foreign_keys("repairs")
    missing_repair_fks = [
        spec
        for spec in _REPAIRS_FKS
        if _find_matching_fk_name(rep_fks, spec[1], spec[2], spec[3]) is None
    ]
    if missing_repair_fks:
        with op.batch_alter_table("repairs", recreate=recreate_mode) as batch_op:
            for r_fk_name, r_cols, r_ref_table, r_ref_cols, r_ondelete in missing_repair_fks:
                batch_op.create_foreign_key(
                    r_fk_name,
                    r_ref_table,
                    r_cols,
                    r_ref_cols,
                    ondelete=r_ondelete,
                )
        _ensure_index("repairs", "ix_repairs_bug_finding_id", ["bug_finding_id"])
        _ensure_index("repairs", "ix_repairs_status", ["status"])
        _ensure_index("repairs", "ix_repairs_project_id", ["project_id"])
        _ensure_index("repairs", "ix_repairs_project_file_id", ["project_file_id"])
        _ensure_index("repairs", "ix_repairs_analysis_id", ["analysis_id"])
        _ensure_index("repairs", "ix_repairs_approval_status", ["approval_status"])
        _ensure_index("repairs", "ix_repairs_application_status", ["application_status"])

    _verify_sqlite_foreign_keys()


def downgrade() -> None:
    bind = op.get_bind()
    recreate_mode = "always" if bind.dialect.name == "sqlite" else "auto"

    rep_fks = sa.inspect(bind).get_foreign_keys("repairs")
    to_drop_repairs: list[str] = []
    for spec in _REPAIRS_FKS:
        existing_name = _find_matching_fk_name(rep_fks, spec[1], spec[2], spec[3])
        if existing_name:
            to_drop_repairs.append(existing_name)

    if to_drop_repairs:
        with op.batch_alter_table("repairs", recreate=recreate_mode) as batch_op:
            for fk_name in to_drop_repairs:
                batch_op.drop_constraint(fk_name, type_="foreignkey")
        _ensure_index("repairs", "ix_repairs_bug_finding_id", ["bug_finding_id"])
        _ensure_index("repairs", "ix_repairs_status", ["status"])
        _ensure_index("repairs", "ix_repairs_project_id", ["project_id"])
        _ensure_index("repairs", "ix_repairs_project_file_id", ["project_file_id"])
        _ensure_index("repairs", "ix_repairs_analysis_id", ["analysis_id"])
        _ensure_index("repairs", "ix_repairs_approval_status", ["approval_status"])
        _ensure_index("repairs", "ix_repairs_application_status", ["application_status"])

    proj_fks = sa.inspect(bind).get_foreign_keys("projects")
    existing_proj_fk = _find_matching_fk_name(
        proj_fks, _PROJECTS_FK[1], _PROJECTS_FK[2], _PROJECTS_FK[3]
    )
    if existing_proj_fk:
        with op.batch_alter_table("projects", recreate=recreate_mode) as batch_op:
            batch_op.drop_constraint(existing_proj_fk, type_="foreignkey")
        _ensure_index("projects", "ix_projects_status", ["status"])
        _ensure_index("projects", "ix_projects_owner_id", ["owner_id"])
