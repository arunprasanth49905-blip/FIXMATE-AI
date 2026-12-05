"""Add users table, single-admin partial unique index, and project ownership.

Revision ID: 0004_auth_and_ownership
Revises: 0003_phase4_ai_code_repairs
Create Date: 2026-12-05
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_auth_and_ownership"
down_revision: Union[str, Sequence[str], None] = "0003_phase4_ai_code_repairs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _existing_columns(table_name: str) -> set[str]:
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table_name)}


def _existing_indexes(table_name: str) -> set[str]:
    return {idx["name"] for idx in sa.inspect(op.get_bind()).get_indexes(table_name)}


def upgrade() -> None:
    tables = _existing_tables()
    if "users" not in tables:
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("full_name", sa.String(length=150), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=False, unique=True),
            sa.Column("password_hash", sa.String(length=255), nullable=False),
            sa.Column("role", sa.String(length=16), nullable=False, server_default="user"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("token_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_users_email", "users", ["email"], unique=True)
        op.create_index("ix_users_role", "users", ["role"], unique=False)
        op.create_index(
            "uq_users_single_admin",
            "users",
            ["role"],
            unique=True,
            sqlite_where=sa.text("role = 'admin'"),
            postgresql_where=sa.text("role = 'admin'"),
        )

    proj_cols = _existing_columns("projects")
    if "owner_id" not in proj_cols:
        with op.batch_alter_table("projects") as batch_op:
            batch_op.add_column(sa.Column("owner_id", sa.Integer(), nullable=True))
        op.create_index("ix_projects_owner_id", "projects", ["owner_id"], unique=False)


def downgrade() -> None:
    proj_cols = _existing_columns("projects")
    if "owner_id" in proj_cols:
        if "ix_projects_owner_id" in _existing_indexes("projects"):
            op.drop_index("ix_projects_owner_id", table_name="projects")
        with op.batch_alter_table("projects") as batch_op:
            batch_op.drop_column("owner_id")

    if "users" in _existing_tables():
        op.drop_index("uq_users_single_admin", table_name="users")
        op.drop_index("ix_users_role", table_name="users")
        op.drop_index("ix_users_email", table_name="users")
        op.drop_table("users")
