"""initial schema

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

KINDS = "kind IN ('tango','vals','milonga','cortina')"


def upgrade() -> None:
    op.create_table(
        "tracks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("path", sa.Text, nullable=False, unique=True),
        sa.Column("title", sa.Text), sa.Column("artist", sa.Text), sa.Column("album", sa.Text),
        sa.Column("kind", sa.String(16), nullable=False, server_default="tango"),
        sa.Column("duration_ms", sa.Integer), sa.Column("bpm", sa.Float),
        sa.Column("energy", sa.Float), sa.Column("key", sa.String(16)),
        sa.Column("fingerprint", sa.String(64)), sa.Column("mtime", sa.Float),
        sa.Column("size", sa.Integer),
        sa.Column("missing", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("meta_json", sa.Text, nullable=False, server_default="{}"),
        sa.Column("analyzed_at", sa.DateTime),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.CheckConstraint(KINDS, name="ck_tracks_kind"),
    )
    op.create_table(
        "milongas",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.Text, nullable=False), sa.Column("venue", sa.Text),
        sa.Column("starts_at", sa.DateTime),
        sa.Column("language", sa.String(8), nullable=False, server_default="fr"),
        sa.Column("notes", sa.Text),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.CheckConstraint("status IN ('draft','ready','archived')", name="ck_milongas_status"),
    )
    op.create_table(
        "tandas",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("milonga_id", sa.String(36), sa.ForeignKey("milongas.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("label", sa.Text), sa.Column("color", sa.String(9)),
        sa.Column("duration_ms", sa.Integer, nullable=False, server_default="0"),
        sa.Column("locked", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.CheckConstraint("position >= 0", name="ck_tandas_position"),
        sa.CheckConstraint("duration_ms >= 0", name="ck_tandas_duration"),
        sa.CheckConstraint(KINDS, name="ck_tandas_kind"),
    )
    op.create_index("ix_tandas_milonga_id", "tandas", ["milonga_id"])
    op.create_table(
        "tanda_tracks",
        sa.Column("tanda_id", sa.String(36), sa.ForeignKey("tandas.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("track_id", sa.String(36), sa.ForeignKey("tracks.id", ondelete="RESTRICT"),
                  primary_key=True),
        sa.Column("position", sa.Integer, nullable=False),
        sa.CheckConstraint("position >= 0", name="ck_tanda_tracks_position"),
    )
    op.create_table(
        "settings",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value_json", sa.Text, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("at", sa.DateTime, nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("entity", sa.String(32), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=False),
        sa.Column("detail_json", sa.Text, nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    for t in ("audit_events", "settings", "tanda_tracks", "tandas", "milongas", "tracks"):
        op.drop_table(t)
