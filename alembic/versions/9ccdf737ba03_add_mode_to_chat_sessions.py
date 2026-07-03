"""add mode to chat_sessions

Revision ID: 9ccdf737ba03
Revises: 3a121b4c3439
Create Date: 2026-07-02 18:33:38.271862

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9ccdf737ba03'
down_revision: Union[str, Sequence[str], None] = '3a121b4c3439'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # This is a brand new enum type (unlike evaluationquality, which already existed
    # from an earlier migration's create_table) -- op.add_column doesn't create it
    # implicitly, so create it explicitly first.
    sessionmode = sa.Enum('TUTOR', 'CHECKRIDE', name='sessionmode')
    sessionmode.create(op.get_bind(), checkfirst=True)

    # Add nullable first, backfill existing sessions as tutor mode (today's only
    # behavior), then tighten to NOT NULL -- same pattern as the best_quality migration.
    op.add_column('chat_sessions', sa.Column('mode', sessionmode, nullable=True))
    op.execute("UPDATE chat_sessions SET mode = 'TUTOR' WHERE mode IS NULL")
    op.alter_column('chat_sessions', 'mode', nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('chat_sessions', 'mode')
    sa.Enum(name="sessionmode").drop(op.get_bind(), checkfirst=True)
