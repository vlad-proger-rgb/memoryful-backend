
from alembic import op
import sqlalchemy as sa


revision = 'f63dd234cc57'
down_revision = '6eec7b99e26f'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column('days', 'steps')


def downgrade() -> None:
    op.add_column('days', sa.Column('steps', sa.INTEGER(), autoincrement=False, nullable=True))
