"""add rubric points + last missed concepts to element_progress

Revision ID: e7f92c3ba041
Revises: c4d81f2ab910
Create Date: 2026-07-14

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e7f92c3ba041'
down_revision: Union[str, Sequence[str], None] = 'c4d81f2ab910'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # All three stay NULL for rows recorded before rubric grading existed; the
    # progress formula falls back to best_quality for those.
    op.add_column('element_progress', sa.Column('points_hit', sa.Integer(), nullable=True))
    op.add_column('element_progress', sa.Column('points_total', sa.Integer(), nullable=True))
    op.add_column('element_progress', sa.Column('last_missed_concepts', sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('element_progress', 'last_missed_concepts')
    op.drop_column('element_progress', 'points_total')
    op.drop_column('element_progress', 'points_hit')
