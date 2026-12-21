from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = '6eec7b99e26f'
down_revision = '1cfa44d9536b'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column('chats', 'messages')


def downgrade() -> None:
    op.add_column('chats', sa.Column('messages', postgresql.JSON(astext_type=sa.Text()), autoincrement=False, nullable=True))
