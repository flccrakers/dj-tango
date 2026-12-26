"""Scan, upsert, move and mark-missing for library files."""
from __future__ import annotations

import json
import os
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from dj_tango.audio.analyzer import guess_kind, read_tags
from dj_tango.config import AUDIO_EXTENSIONS
from dj_tango.db.models import Track
from dj_tango.db.repositories import TrackRepository
from dj_tango.domain.rules import ValidationFailed


def is_audio_file(path: str | Path, ignored_suffixes: tuple[str, ...] = (".tmp", ".part")) -> bool:
    p = Path(path)
    if p.name.startswith(".") or p.suffix.lower() in ignored_suffixes:
        return False
    return p.suffix.lower() in AUDIO_EXTENSIONS


def validate_inside_root(path: str | Path, root: str | Path) -> Path:
    """Resolve symlinks and ensure the path stays under the authorised root."""
    real = Path(path).resolve()
    root_real = Path(root).resolve()
    try:
        real.relative_to(root_real)
    except ValueError as exc:
        raise ValidationFailed("path outside music root", "path_outside_root") from exc
    return real


class LibraryService:
    def __init__(self, session_factory: sessionmaker[Session]):
        self.sf = session_factory

    def upsert_file(self, path: str | Path) -> tuple[str, bool] | None:
        """Insert or update a track from a file. Returns (track_id, needs_analysis)."""
        p = Path(path)
        try:
            st = p.stat()
        except OSError:
            return None
        if not p.is_file():
            return None
        path_s = str(p)
        with self.sf() as s, s.begin():
            repo = TrackRepository(s)
            t = repo.get_by_path(path_s)
            changed = t is None or t.mtime != st.st_mtime or t.size != st.st_size
            if t is None:
                tags = read_tags(p)
                t = repo.add(Track(
                    path=path_s, title=tags.get("title") or p.stem, artist=tags.get("artist"),
                    album=tags.get("album"), date=tags.get("date"), kind=guess_kind(tags),
                    meta_json='{"tags_v2": true}',
                    duration_ms=tags.get("duration_ms"), mtime=st.st_mtime, size=st.st_size,
                ))
            elif changed or "tags_v2" not in (t.meta_json or ""):
                # also backfills tracks indexed before the date column existed
                tags = read_tags(p)
                meta = json.loads(t.meta_json or "{}")
                meta["tags_v2"] = True
                t.meta_json = json.dumps(meta)
                t.date = tags.get("date") or t.date
                t.title = tags.get("title") or t.title
                t.artist = tags.get("artist") or t.artist
                t.album = tags.get("album") or t.album
                t.duration_ms = tags.get("duration_ms") or t.duration_ms
                if changed:
                    t.mtime, t.size = st.st_mtime, st.st_size
                    t.analyzed_at = None  # replay analysis (idempotent on fingerprint)
            t.missing = False
            return t.id, (changed or t.analyzed_at is None)

    def count_audio_files(self, root: str | Path) -> int:
        """Quick walk (no tags read) so the progress can show "n / total"."""
        total = 0
        for _dp, dirnames, filenames in os.walk(str(root), followlinks=False):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            total += sum(1 for fn in filenames if is_audio_file(fn))
        return total

    def scan(self, root: str | Path, progress=None, should_stop=None) -> dict:
        """Full scan: upsert every audio file, mark absent ones as missing (never delete).

        `progress(done, total, path, added)` is called regularly; `should_stop()` aborts cleanly."""
        root_s = str(Path(root))
        if not os.path.isdir(root_s):              # unplugged drive, renamed folder: say so, flag nothing
            raise FileNotFoundError(f"music folder not found: {root_s}")
        seen: set[str] = set()
        to_analyze: list[str] = []
        added = updated = errors = 0
        total = self.count_audio_files(root_s) if progress else 0
        done = 0
        stopped = False
        for dirpath, dirnames, filenames in os.walk(root_s, followlinks=False):
            # fixed visiting order (folders then files, case-insensitive A-Z): new tracks of one
            # scan always enter the library, and therefore the list, in the same predictable order
            dirnames[:] = sorted((d for d in dirnames if not d.startswith(".")), key=str.casefold)
            for fn in sorted(filenames, key=str.casefold):
                full = os.path.join(dirpath, fn)
                if not is_audio_file(full):
                    continue
                if should_stop and should_stop():
                    stopped = True
                    break
                try:
                    with self.sf() as s:
                        existing = TrackRepository(s).get_by_path(full)
                        existed, old_mtime = existing is not None, getattr(existing, "mtime", None)
                    res = self.upsert_file(full)
                except Exception:  # noqa: BLE001 - one unreadable file must not stop the scan
                    errors += 1
                    seen.add(full)                 # it is still on the disk: never flag it as missing
                    res = None
                    done += 1
                    if progress:
                        progress(done, total, full, added)
                    continue
                done += 1
                if res is not None:
                    seen.add(full)
                    if not existed:
                        added += 1
                    elif res[1]:
                        updated += 1
                    if res[1]:
                        to_analyze.append(res[0])
                if progress and (done % 10 == 0 or done == total or not existed):
                    progress(done, total, full, added)
            if stopped:
                break
        missing = 0
        if not stopped:                                    # a cancelled scan must not flag files as gone
            with self.sf() as s, s.begin():
                for t in TrackRepository(s).all_paths_under(root_s):
                    if t.path not in seen and not t.missing:
                        t.missing = True
                        missing += 1
        return {"seen": len(seen), "added": added, "updated": updated, "missing": missing,
                "errors": errors, "stopped": stopped, "to_analyze": to_analyze}

    def mark_missing(self, path: str) -> None:
        with self.sf() as s, s.begin():
            t = TrackRepository(s).get_by_path(path)
            if t:
                t.missing = True

    def move(self, src: str, dst: str) -> None:
        with self.sf() as s, s.begin():
            repo = TrackRepository(s)
            t = repo.get_by_path(src)
            if t is None:
                return
            existing = repo.get_by_path(dst)
            if existing is not None and existing.id != t.id:
                return
            t.path = dst
            t.missing = False

    def purge_missing(self) -> int:
        """Explicit purge of missing tracks that are not used by any tanda."""
        from sqlalchemy import delete, select

        from dj_tango.db.models import TandaTrack

        with self.sf() as s, s.begin():
            used = select(TandaTrack.track_id)
            res = s.execute(delete(Track).where(Track.missing.is_(True), Track.id.not_in(used)))
            return res.rowcount or 0

    def delete_tracks(self, ids: list[str], root: str | Path | None) -> dict:
        """Delete files from disk, then their rows (and their places in tandas)."""
        from sqlalchemy import delete, select, update

        from dj_tango.db.models import TandaTrack

        deleted: list[str] = []
        failed: list[dict] = []
        for tid in dict.fromkeys(ids):
            with self.sf() as s:
                t = TrackRepository(s).get(tid)
                path = t.path if t else None
            if path is None:
                failed.append({"id": tid, "reason": "not_found"})
                continue
            try:
                if root is None:
                    raise ValidationFailed("no music root", "path_outside_root")
                real = validate_inside_root(path, root)
                if real.exists():
                    real.unlink()
            except ValidationFailed as exc:
                failed.append({"id": tid, "reason": "path_outside_root"})
                continue
            except OSError:
                failed.append({"id": tid, "reason": "delete_failed"})
                continue
            with self.sf() as s, s.begin():
                tandas = set(s.scalars(select(TandaTrack.tanda_id).where(TandaTrack.track_id == tid)))
                s.execute(delete(TandaTrack).where(TandaTrack.track_id == tid))
                for tanda_id in tandas:       # close the gap left in each tanda
                    items = s.scalars(select(TandaTrack).where(TandaTrack.tanda_id == tanda_id)
                                      .order_by(TandaTrack.position)).all()
                    for i, it in enumerate(items):
                        it.position = i
                s.execute(delete(Track).where(Track.id == tid))
            deleted.append(tid)
        return {"deleted": deleted, "failed": failed}
