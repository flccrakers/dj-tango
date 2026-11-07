from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def new_id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Track(Base):
    __tablename__ = "tracks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    path: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    title: Mapped[str | None] = mapped_column(Text)
    artist: Mapped[str | None] = mapped_column(Text)
    album: Mapped[str | None] = mapped_column(Text)
    date: Mapped[str | None] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16), default="tango", nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    bpm: Mapped[float | None] = mapped_column(Float)
    energy: Mapped[float | None] = mapped_column(Float)
    leading_silence_ms: Mapped[int | None] = mapped_column(Integer)
    trailing_silence_ms: Mapped[int | None] = mapped_column(Integer)
    key: Mapped[str | None] = mapped_column(String(16))
    fingerprint: Mapped[str | None] = mapped_column(String(64))
    mtime: Mapped[float | None] = mapped_column(Float)
    size: Mapped[int | None] = mapped_column(Integer)
    missing: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    meta_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    analyzed_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    __table_args__ = (
        CheckConstraint("kind IN ('tango','vals','milonga','cortina')", name="ck_tracks_kind"),
    )


class Milonga(Base):
    __tablename__ = "milongas"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    venue: Mapped[str | None] = mapped_column(Text)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime)
    language: Mapped[str] = mapped_column(String(8), default="fr", nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="draft", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

    tandas: Mapped[list[Tanda]] = relationship(
        back_populates="milonga", cascade="all, delete-orphan", order_by="Tanda.position"
    )

    __table_args__ = (
        CheckConstraint("status IN ('draft','ready','archived')", name="ck_milongas_status"),
    )


class Tanda(Base):
    __tablename__ = "tandas"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    milonga_id: Mapped[str] = mapped_column(
        ForeignKey("milongas.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    label: Mapped[str | None] = mapped_column(Text)
    color: Mapped[str | None] = mapped_column(String(9))
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    milonga: Mapped[Milonga] = relationship(back_populates="tandas")
    items: Mapped[list[TandaTrack]] = relationship(
        back_populates="tanda", cascade="all, delete-orphan", order_by="TandaTrack.position"
    )

    __table_args__ = (
        CheckConstraint("position >= 0", name="ck_tandas_position"),
        CheckConstraint("duration_ms >= 0", name="ck_tandas_duration"),
        CheckConstraint("kind IN ('tango','vals','milonga','cortina')", name="ck_tandas_kind"),
    )


class TandaTrack(Base):
    __tablename__ = "tanda_tracks"
    tanda_id: Mapped[str] = mapped_column(
        ForeignKey("tandas.id", ondelete="CASCADE"), primary_key=True
    )
    track_id: Mapped[str] = mapped_column(
        ForeignKey("tracks.id", ondelete="RESTRICT"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)

    tanda: Mapped[Tanda] = relationship(back_populates="items")
    track: Mapped[Track] = relationship()

    __table_args__ = (CheckConstraint("position >= 0", name="ck_tanda_tracks_position"),)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    detail_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
