"""кто последним сохранил шаблон: след авторства

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("templates", schema=None) as batch_op:
        batch_op.add_column(sa.Column("updated_by", sa.String(length=64), nullable=True))
    # Для старых шаблонов лучшее, что известно: автор.
    op.execute("UPDATE templates SET updated_by = owner_sub WHERE updated_by IS NULL")


def downgrade() -> None:
    with op.batch_alter_table("templates", schema=None) as batch_op:
        batch_op.drop_column("updated_by")
