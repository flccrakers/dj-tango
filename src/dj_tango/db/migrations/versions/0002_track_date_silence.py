"""track date (tags) and leading/trailing silence (analysis)

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tracks") as b:
        b.add_column(sa.Column("date", sa.String(32)))
        b.add_column(sa.Column("leading_silence_ms", sa.Integer))
        b.add_column(sa.Column("trailing_silence_ms", sa.Integer))


def downgrade() -> None:
    with op.batch_alter_table("tracks") as b:
        b.drop_column("trailing_silence_ms")
        b.drop_column("leading_silence_ms")
        b.drop_column("date")
