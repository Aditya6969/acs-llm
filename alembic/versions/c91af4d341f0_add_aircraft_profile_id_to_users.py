"""add aircraft_profile_id to users

Revision ID: c91af4d341f0
Revises: f2a4b7c8d915
Create Date: 2026-07-21

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c91af4d341f0'
down_revision: Union[str, Sequence[str], None] = 'f2a4b7c8d915'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # NULL = never chosen (existing users included) -- no backfill, the frontend
    # gates to the picker whenever this is unset.
    op.add_column('users', sa.Column('aircraft_profile_id', sa.String(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('users', 'aircraft_profile_id')
