"""person search text

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-09 12:30:57.036570
"""
import unicodedata

from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def _normalize(text: str) -> str:
    # Cópia local de app.textutil.normalize_text: a migração não deve mudar se o código mudar.
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold().strip()


def upgrade() -> None:
    with op.batch_alter_table('people', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('search_text', sa.String(length=800), nullable=False, server_default='')
        )

    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, given_names, surname, birth_surname, nickname FROM people")
    ).all()
    for row in rows:
        bind.execute(
            sa.text("UPDATE people SET search_text = :text WHERE id = :id"),
            {"text": _normalize(" ".join(row[1:])), "id": row[0]},
        )


def downgrade() -> None:
    with op.batch_alter_table('people', schema=None) as batch_op:
        batch_op.drop_column('search_text')
