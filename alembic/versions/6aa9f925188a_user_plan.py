
import sqlalchemy as sa
from alembic import op

revision = '6aa9f925188a'
down_revision = '42300dfdccc2'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('plan', sa.Enum('free', 'paid', name='plan', native_enum=False, length=32), server_default='free', nullable=False))


def downgrade() -> None:
    op.drop_column('users', 'plan')
