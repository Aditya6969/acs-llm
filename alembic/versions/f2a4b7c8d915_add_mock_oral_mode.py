"""add mock_oral to sessionmode enum

Revision ID: f2a4b7c8d915
Revises: e7f92c3ba041
Create Date: 2026-07-14

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f2a4b7c8d915'
down_revision: Union[str, Sequence[str], None] = 'e7f92c3ba041'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Postgres 12+ allows ADD VALUE inside a transaction (the new value just
    # can't be used in the same transaction, which we don't need to do).
    op.execute("ALTER TYPE sessionmode ADD VALUE IF NOT EXISTS 'MOCK_ORAL'")


def downgrade() -> None:
    """Downgrade schema."""
    # Postgres has no ALTER TYPE ... DROP VALUE; leaving the value in place is
    # harmless once no rows reference it.
    pass
