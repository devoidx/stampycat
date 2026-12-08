"""colnect cache

Stored Colnect responses (see models.ColnectCache). Deleted by `python -m app.purge colnect`.

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('colnect_cache',
    sa.Column('key', sa.String(length=300), nullable=False),
    sa.Column('payload', sa.JSON(), nullable=False),
    sa.Column('fetched_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('key')
    )
    with op.batch_alter_table('colnect_cache', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_colnect_cache_fetched_at'), ['fetched_at'], unique=False)



def downgrade() -> None:
    with op.batch_alter_table('colnect_cache', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_colnect_cache_fetched_at'))

    op.drop_table('colnect_cache')
