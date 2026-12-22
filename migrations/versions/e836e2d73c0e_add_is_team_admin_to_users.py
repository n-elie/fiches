"""add is_team_admin to users

Revision ID: e836e2d73c0e
Revises: 0a3cd0aca31d
Create Date: 2026-12-22 22:02:27.438822

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e836e2d73c0e'
down_revision = '0a3cd0aca31d'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('is_team_admin', sa.Boolean(),
                                      nullable=False, server_default=sa.false()))

def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('is_team_admin')