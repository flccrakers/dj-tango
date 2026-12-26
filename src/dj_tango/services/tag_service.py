"""Edit track tags: written into the file first, then mirrored in the library."""
from __future__ import annotations

import json
import os
from typing import Any, Callable

from sqlalchemy.orm import Session, sessionmaker

from dj_tango.audio.analyzer import file_fingerprint
from dj_tango.audio.tagwriter import FILE_FIELDS, TagWriteError, write_tags
from dj_tango.config import AppSettings
from dj_tango.db.models import AuditEvent
from dj_tango.db.repositories import TrackRepository
from dj_tango.domain.rules import ValidationFailed
from dj_tango.events import EventBus
from dj_tango.services.library_service import validate_inside_root

EDITABLE = (*FILE_FIELDS, "kind")   # everything else (bpm, energy, key, silences...) is computed


class TagService:
    def __init__(self, session_factory: sessionmaker[Session],
                 settings_provider: Callable[[], AppSettings], events: EventBus,
                 writer: Callable[[str, dict], None] = write_tags):
        self.sf = session_factory
        self._settings = settings_provider
        self.events = events
        self._write = writer

    def update(self, ids: list[str], changes: dict[str, Any]) -> dict[str, Any]:
        """Apply `changes` to each track. One transaction per track: a failure on one file
        (read-only, unsupported format...) never blocks or half-updates the others."""
        changes = {k: v for k, v in changes.items() if k in EDITABLE}
        if not changes:
            raise ValidationFailed("no editable field provided", "no_changes")
        ids = list(dict.fromkeys(ids))
        if "title" in changes and len(ids) > 1:
            raise ValidationFailed("the title can only be set on a single track", "title_multiple")
        file_changes = {k: v for k, v in changes.items() if k in FILE_FIELDS}
        root = self._settings().music_root
        updated, failed = [], []
        for tid in ids:
            try:
                updated.append(self._update_one(tid, changes, file_changes, root))
            except TagWriteError as exc:
                failed.append({"id": tid, "reason": exc.reason})
        if updated:
            self.events.publish("tracks.updated", count=len(updated))
        return {"tracks": updated, "failed": failed}

    def _update_one(self, tid: str, changes: dict, file_changes: dict, root: str | None):
        with self.sf() as s, s.begin():
            t = TrackRepository(s).get(tid)
            if t is None:
                raise TagWriteError("not_found")
            if file_changes:
                if t.missing:
                    raise TagWriteError("file_missing")
                if root:
                    try:
                        validate_inside_root(t.path, root)
                    except ValidationFailed as exc:
                        raise TagWriteError("path_outside_root") from exc
                self._write(t.path, file_changes)
                # the file just changed on purpose: record it so the watcher does not see an
                # external edit and the existing analysis is kept
                st = os.stat(t.path)
                t.mtime, t.size = st.st_mtime, st.st_size
                if t.fingerprint:
                    t.fingerprint = file_fingerprint(t.path)
            for key, value in changes.items():
                setattr(t, key, value if value not in ("",) else None)
            if "discogs_candidates" in (t.meta_json or "") and "date" in changes and changes["date"]:
                meta = json.loads(t.meta_json or "{}")
                meta.pop("discogs_candidates", None)       # resolved: forget the search state
                meta.pop("discogs_checked", None)
                t.meta_json = json.dumps(meta)
            s.add(AuditEvent(action="track.tags", entity="track", entity_id=t.id,
                             detail_json=json.dumps({"fields": sorted(changes)})))
            s.flush()
            return t
