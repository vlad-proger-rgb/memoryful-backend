from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '6a5d4e2d52f3'
down_revision = 'b04799d4d4d2'
branch_labels = None
depends_on = None

# Old messages never recorded where a tool ran, so tools go first, as the chat shows them today.
CONVERT = """
INSERT INTO chat_messages (id, chat_id, user_id, role, parts, created_at)
SELECT
    gen_random_uuid(),
    c.id,
    c.user_id,
    m.value ->> 'role',
    (
        SELECT coalesce(json_agg(p.part ORDER BY p.place), '[]')
        FROM (
            SELECT
                t.place,
                json_build_object(
                    'type', 'tool', 'id', NULL, 'name', t.value ->> 'name', 'args', t.value -> 'args'
                ) AS part
            FROM json_array_elements(m.value -> 'tools') WITH ORDINALITY AS t (value, place)
            UNION ALL
            SELECT NULL, json_build_object('type', 'text', 'text', m.value ->> 'content')
            WHERE m.value ->> 'content' <> ''
        ) AS p
    ),
    coalesce((m.value ->> 'created_at')::timestamptz, c.created_at)
FROM chats AS c
CROSS JOIN LATERAL json_array_elements(c.messages) WITH ORDINALITY AS m (value, place)
ORDER BY c.created_at, c.id, m.place
"""


def upgrade() -> None:
    op.create_table('chat_messages',
    sa.Column('chat_id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('model_id', sa.Uuid(), nullable=True),
    sa.Column('position', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('role', sa.Enum('user', 'assistant', name='chatrole', native_enum=False, length=32), nullable=False),
    sa.Column('parts', sa.JSON(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['chat_id'], ['chats.id'], name=op.f('fk_chat_messages_chat_id_chats')),
    sa.ForeignKeyConstraint(['model_id'], ['chat_models.id'], name=op.f('fk_chat_messages_model_id_chat_models')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_chat_messages_user_id_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_chat_messages'))
    )
    op.create_index('ix_chat_messages_chat_id_position', 'chat_messages', ['chat_id', 'position'], unique=False)
    op.alter_column('chats', 'messages',
               existing_type=postgresql.JSON(astext_type=sa.Text()),
               nullable=True)

    op.execute(CONVERT)


def downgrade() -> None:
    op.execute("UPDATE chats SET messages = '[]' WHERE messages IS NULL")

    op.alter_column('chats', 'messages',
               existing_type=postgresql.JSON(astext_type=sa.Text()),
               nullable=False)
    op.drop_index('ix_chat_messages_chat_id_position', table_name='chat_messages')
    op.drop_table('chat_messages')
