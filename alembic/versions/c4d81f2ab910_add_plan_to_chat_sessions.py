"""add plan of action to chat_sessions

Revision ID: c4d81f2ab910
Revises: db446d8b3207
Create Date: 2026-07-14

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4d81f2ab910'
down_revision: Union[str, Sequence[str], None] = 'db446d8b3207'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # plan stays NULL for legacy sessions and ratings without a question bank
    # (they keep the improvised-question flow), so no backfill is needed.
    op.add_column('chat_sessions', sa.Column('plan', sa.JSON(), nullable=True))
    op.add_column('chat_sessions', sa.Column('plan_index', sa.Integer(), nullable=True))
    op.execute("UPDATE chat_sessions SET plan_index = 0 WHERE plan_index IS NULL")
    op.alter_column('chat_sessions', 'plan_index', nullable=False, server_default='0')


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('chat_sessions', 'plan_index')
    op.drop_column('chat_sessions', 'plan')
