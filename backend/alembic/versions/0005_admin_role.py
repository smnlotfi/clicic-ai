"""Allow admin role in users.ck_users_role constraint.

Revision ID: 0005_admin_role
Revises: 0004_trigger_rls_fix
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0005_admin_role"
down_revision: Union[str, None] = "0004_trigger_rls_fix"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_users_role", "users", type_="check")
    op.create_check_constraint(
        "ck_users_role",
        "users",
        "role IN ('patient', 'doctor', 'admin')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_users_role", "users", type_="check")
    op.create_check_constraint(
        "ck_users_role",
        "users",
        "role IN ('patient', 'doctor')",
    )
