import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = 'b04799d4d4d2'
down_revision = '639a3c722964'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column('days', 'completed_at')


def downgrade() -> None:
    op.add_column('days', sa.Column('completed_at', postgresql.TIMESTAMP(timezone=True), autoincrement=False, nullable=True))
