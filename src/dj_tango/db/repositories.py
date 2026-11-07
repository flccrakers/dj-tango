"""Persistence only: no business decisions here."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from dj_tango.db.models import AuditEvent, Milonga, Setting, Tanda, Track, utcnow


class TrackRepository:
    def __init__(self, s: Session):
        self.s = s

    def get(self, track_id: str) -> Track | None:
        return self.s.get(Track, track_id)

    def get_by_path(self, path: str) -> Track | None:
        return self.s.scalar(select(Track).where(Track.path == path))

    def many(self, ids: list[str]) -> dict[str, Track]:
        if not ids:
            return {}
        rows = self.s.scalars(select(Track).where(Track.id.in_(ids))).all()
        return {t.id: t for t in rows}

    def add(self, t: Track) -> Track:
        self.s.add(t)
        self.s.flush()
        return t

    SORTABLE = ("title", "artist", "date", "kind", "bpm", "energy", "key", "duration", "lead", "trail",
                "status")

    @staticmethod
    def _sort_columns(sort: str):
        """SQL expression for a sortable column name (text is compared case-insensitively)."""
        text = lambda c: func.lower(c)  # noqa: E731
        return {
            "title": text(Track.title), "artist": text(Track.artist), "date": Track.date,
            "kind": case({"tango": 0, "vals": 1, "milonga": 2, "cortina": 3}, value=Track.kind, else_=4),
            "bpm": Track.bpm, "energy": Track.energy, "key": text(Track.key),
            "duration": Track.duration_ms, "lead": Track.leading_silence_ms,
            "trail": Track.trailing_silence_ms,
            "status": case((Track.missing.is_(True), 2), (Track.analyzed_at.is_(None), 1), else_=0),
        }[sort]

    def search(self, *, query: str | None, kind: str | None, bpm_min: float | None,
               bpm_max: float | None, analyzed: bool | None, include_missing: bool,
               page: int, page_size: int, sort: str | None = None,
               descending: bool = False) -> tuple[list[Track], int]:
        stmt = select(Track)
        if query:
            like = f"%{query.lower()}%"
            stmt = stmt.where(or_(*(func.lower(c).like(like) for c in
                                    (Track.title, Track.artist, Track.album, Track.path))))
        if kind:
            stmt = stmt.where(Track.kind == kind)
        if bpm_min is not None:
            stmt = stmt.where(Track.bpm >= bpm_min)
        if bpm_max is not None:
            stmt = stmt.where(Track.bpm <= bpm_max)
        if analyzed is True:
            stmt = stmt.where(Track.analyzed_at.is_not(None))
        elif analyzed is False:
            stmt = stmt.where(Track.analyzed_at.is_(None))
        if not include_missing:
            stmt = stmt.where(Track.missing.is_(False))
        total = self.s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        if sort:
            col = self._sort_columns(sort)
            # empty values always come last, whatever the direction; the path breaks ties
            order = [col.is_(None), col.desc() if descending else col.asc(), Track.path]
        else:
            order = [Track.created_at, Track.path]         # order of addition: new tracks go last
        rows = self.s.scalars(stmt.order_by(*order).limit(page_size).offset((page - 1) * page_size)).all()
        return list(rows), total

    def all_paths_under(self, root: str) -> list[Track]:
        prefix = root.rstrip("/\\")
        return list(self.s.scalars(select(Track).where(Track.path.like(f"{prefix}%"))))


class MilongaRepository:
    def __init__(self, s: Session):
        self.s = s

    def get(self, milonga_id: str) -> Milonga | None:
        stmt = (select(Milonga).where(Milonga.id == milonga_id)
                .options(selectinload(Milonga.tandas).selectinload(Tanda.items)))
        return self.s.scalar(stmt)

    def list(self, status: str | None = None) -> list[Milonga]:
        stmt = select(Milonga).options(selectinload(Milonga.tandas).selectinload(Tanda.items))
        if status:
            stmt = stmt.where(Milonga.status == status)
        return list(self.s.scalars(stmt.order_by(Milonga.starts_at, Milonga.created_at)))

    def add(self, m: Milonga) -> Milonga:
        self.s.add(m)
        self.s.flush()
        return m

    def delete(self, m: Milonga) -> None:
        self.s.delete(m)
        self.s.flush()

    def audit(self, action: str, entity: str, entity_id: str, detail: dict[str, Any]) -> None:
        self.s.add(AuditEvent(action=action, entity=entity, entity_id=entity_id,
                              detail_json=json.dumps(detail)))


class SettingsRepository:
    def __init__(self, s: Session):
        self.s = s

    def load_all(self) -> dict[str, Any]:
        return {r.key: json.loads(r.value_json) for r in self.s.scalars(select(Setting))}

    def save(self, values: dict[str, Any]) -> None:
        now: datetime = utcnow()
        existing = {r.key: r for r in self.s.scalars(select(Setting))}
        for key, val in values.items():
            row = existing.get(key)
            if row is None:
                self.s.add(Setting(key=key, value_json=json.dumps(val), updated_at=now))
            else:
                row.value_json = json.dumps(val)
                row.updated_at = now

    def delete(self, keys: list[str]) -> None:
        for r in self.s.scalars(select(Setting).where(Setting.key.in_(keys))):
            self.s.delete(r)
