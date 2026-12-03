"""роли: наблюдатель становится пользователем

Роли: superuser, admin, editor, user (docs/adr/0007). Роль «viewer» убрана.

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE users SET role = 'user' WHERE role = 'viewer'")


def downgrade() -> None:
    op.execute("UPDATE users SET role = 'viewer' WHERE role = 'user'")
