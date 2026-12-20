from alembic import op
import sqlalchemy as sa


revision = '1cfa44d9536b'
down_revision = '6a5d4e2d52f3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('chat_messages', sa.Column('status', sa.Enum('complete', 'failed', name='messagestatus', native_enum=False, length=32), server_default='complete', nullable=False))


def downgrade() -> None:
    op.drop_column('chat_messages', 'status')
