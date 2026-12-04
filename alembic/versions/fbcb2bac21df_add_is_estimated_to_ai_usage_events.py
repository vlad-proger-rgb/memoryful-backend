
import sqlalchemy as sa
from alembic import op

revision = 'fbcb2bac21df'
down_revision = '6aa9f925188a'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('ai_usage_events', sa.Column('is_estimated', sa.Boolean(), server_default=sa.text('false'), nullable=False))


def downgrade() -> None:
    op.drop_column('ai_usage_events', 'is_estimated')
