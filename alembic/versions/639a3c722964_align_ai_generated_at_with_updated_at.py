from alembic import op

revision = "639a3c722964"
down_revision = "fbcb2bac21df"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Saving insights bumped updated_at just past ai_generated_at; a real edit is never that close.
    op.execute(
        """
        UPDATE days
        SET ai_generated_at = updated_at
        WHERE ai_generated_at IS NOT NULL
          AND updated_at > ai_generated_at
          AND updated_at - ai_generated_at < interval '2 seconds'
        """
    )


def downgrade() -> None:
    pass
