"""person life status

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-09 17:07:48.578378
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('people', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('life_status', sa.String(length=10), nullable=False, server_default='unknown')
        )

    # Quem já tem um evento de falecimento fica como falecido
    op.execute(
        "UPDATE people SET life_status = 'deceased' "
        "WHERE id IN (SELECT person_id FROM events WHERE type = 'death' AND person_id IS NOT NULL)"
    )


def downgrade() -> None:
    with op.batch_alter_table('people', schema=None) as batch_op:
        batch_op.drop_column('life_status')
