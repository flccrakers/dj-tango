"""Asynchronous, idempotent, cancellable audio analysis with a bounded worker pool."""
from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from dj_tango.audio import analyzer, discogs
from dj_tango.db.models import utcnow
from dj_tango.db.repositories import TrackRepository
from dj_tango.events import EventBus

log = logging.getLogger("dj_tango.analysis")


class AnalysisService:
    def __init__(self, session_factory: sessionmaker[Session], events: EventBus,
                 max_workers: int = 2,
                 analyze_fn: Callable[[Path | str], analyzer.AnalysisFeatures] | None = None,
                 token_fn: Callable[[], str] | None = None,
                 year_fn: Callable[[str, str, str], object] | None = None):
        self.sf = session_factory
        self.events = events
        self._analyze = analyze_fn or analyzer.analyze_file
        self._token = token_fn or (lambda: "")
        self._year = year_fn or discogs.find_year_detailed
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="analysis")
        self._pending: dict[str, Future] = {}
        self._cancelled: set[str] = set()
        self._lock = threading.Lock()
        self._closed = False

    # -- public -------------------------------------------------------------
    def submit(self, track_id: str, force: bool = False) -> bool:
        """Queue an analysis. Returns False if already queued or service closed."""
        with self._lock:
            if self._closed or track_id in self._pending:
                return False
            self._cancelled.discard(track_id)
            fut = self._pool.submit(self.run, track_id, force)
            self._pending[track_id] = fut
            fut.add_done_callback(lambda _f, tid=track_id: self._done(tid))
        self.events.publish("analysis.queued", track_id=track_id)
        return True

    def cancel(self, track_id: str) -> None:
        with self._lock:
            self._cancelled.add(track_id)
            fut = self._pending.get(track_id)
        if fut:
            fut.cancel()

    def requeue_pending(self) -> int:
        """Resume after a crash: queue every non-missing track never analysed."""
        from sqlalchemy import select

        from dj_tango.db.models import Track

        with self.sf() as s:
            ids = list(s.scalars(select(Track.id).where(Track.analyzed_at.is_(None),
                                                         Track.missing.is_(False))))
        return sum(1 for i in ids if self.submit(i))

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
            self._cancelled.update(self._pending)
        self._pool.shutdown(wait=True, cancel_futures=True)

    def wait_idle(self, timeout: float = 30) -> None:
        with self._lock:
            futs = list(self._pending.values())
        for f in futs:
            try:
                f.result(timeout=timeout)
            except Exception:  # noqa: BLE001
                pass

    # -- worker -------------------------------------------------------------
    def _done(self, track_id: str) -> None:
        with self._lock:
            self._pending.pop(track_id, None)
            self._cancelled.discard(track_id)

    def run(self, track_id: str, force: bool = False) -> str:
        """Run one analysis synchronously. Returns done|skipped|failed|cancelled|missing."""
        if track_id in self._cancelled:
            return "cancelled"
        with self.sf() as s:
            t = TrackRepository(s).get(track_id)
            if t is None or t.missing:
                return "missing"
            path, old_mtime, old_fp, analyzed = t.path, t.mtime, t.fingerprint, t.analyzed_at
            need_year = (not analyzer.has_valid_date(t.date) and bool(t.artist and t.title)
                         and (force or "discogs_checked" not in (t.meta_json or "")))
            artist, title = t.artist or "", t.title or ""
        p = Path(path)
        if not p.exists():
            self.events.publish("analysis.failed", track_id=track_id, reason="file_not_found")
            return "failed"
        if not analyzer.is_stable(p):
            self.events.publish("analysis.skipped", track_id=track_id, reason="file_not_stable")
            return "skipped"
        name = " - ".join(x for x in (artist, title) if x) or p.stem
        self.events.publish("analysis.started", track_id=track_id, name=name)
        try:
            mtime = p.stat().st_mtime
            fp = analyzer.file_fingerprint(p)
            if not force and analyzed is not None and old_mtime == mtime and old_fp == fp:
                self.events.publish("analysis.skipped", track_id=track_id, reason="unchanged")
                return "skipped"
            if track_id in self._cancelled:
                return "cancelled"
            self.events.publish("analysis.step", track_id=track_id, name=name, step="audio")
            feats = self._analyze(p)
            if track_id in self._cancelled:
                return "cancelled"
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the scan
            log.warning("analysis failed for %s: %s", track_id, exc)
            self.events.publish("analysis.failed", track_id=track_id, reason=type(exc).__name__)
            return "failed"
        if need_year:
            self.events.publish("analysis.step", track_id=track_id, name=name, step="discogs")
        year, year_checked, status, reason, candidates = self._lookup_year(
            need_year, artist, title, force)
        with self.sf() as s, s.begin():
            t = TrackRepository(s).get(track_id)
            if t is None:
                return "missing"
            meta = json.loads(t.meta_json or "{}")
            meta["bpm_confidence"] = feats.bpm_confidence
            if year_checked:
                meta["discogs_checked"] = True
            if status == "candidates":
                meta["discogs_candidates"] = candidates
            elif year_checked:
                meta.pop("discogs_candidates", None)
            if year and not analyzer.has_valid_date(t.date):
                t.date = str(year)
            elif status == "found":
                status = "not_needed"             # the date was filled meanwhile: keep it
            t.meta_json = json.dumps(meta)
            t.bpm, t.energy, t.key = feats.bpm, feats.energy, feats.key or None
            t.duration_ms = feats.duration_ms or t.duration_ms
            t.leading_silence_ms = feats.leading_silence_ms
            t.trailing_silence_ms = feats.trailing_silence_ms
            t.fingerprint, t.mtime = fp, mtime
            t.analyzed_at = utcnow()
        self.events.publish("analysis.done", track_id=track_id, bpm=feats.bpm, name=name,
                            year=year, year_status=status, year_error=reason,
                            candidates=len(candidates))
        return "done"

    def _lookup_year(self, needed: bool, artist: str, title: str,
                     force: bool = False) -> tuple[int | None, bool, str, str, list]:
        """Ask Discogs for the year of a track without date. Never fails the analysis.

        Returns (year, checked, status, reason, candidates); status is one of
        not_needed | no_token | found | candidates | not_found | error.
        `candidates` are suggestions (other orchestra / close title) the user must confirm.
        """
        if not needed:
            return None, False, "not_needed", "", []
        try:
            token = self._token()
            if not token:
                if force:
                    self.events.publish("analysis.discogs_failed", reason="no_token")
                return None, False, "no_token", "no_token", []
            res = self._year(artist, title, token)
            if isinstance(res, discogs.YearResult):
                year, cands = res.year, res.suggestions
                log.info("discogs %s - %s: year=%s step=%s suggestions=%d requests=%d",
                         artist, title, year, res.step, len(cands), res.requests)
            else:                                   # plain int / None (custom lookup)
                year, cands = res, []
            if year:
                return year, True, "found", "", []
            if cands:
                return None, True, "candidates", "", cands
            return None, True, "not_found", "", []
        except Exception as exc:  # noqa: BLE001 - network/token problems must not break analysis
            log.warning("discogs lookup failed for %s - %s: %s", artist, title, exc)
            self.events.publish("analysis.discogs_failed", reason=str(exc))
            return None, False, "error", str(exc), []

    # -- suggestions the user has to choose from ---------------------------------------
    def pending_suggestions(self) -> list[dict]:
        """Tracks without a valid date that have year suggestions waiting."""
        from sqlalchemy import select

        from dj_tango.db.models import Track

        out = []
        with self.sf() as s:
            for t in s.scalars(select(Track).where(Track.meta_json.like("%discogs_candidates%"),
                                                   Track.missing.is_(False))):
                cands = json.loads(t.meta_json or "{}").get("discogs_candidates") or []
                if cands and not analyzer.has_valid_date(t.date):
                    out.append({"id": t.id, "title": t.title, "artist": t.artist, "path": t.path,
                                "candidates": cands})
        out.sort(key=lambda x: (x["artist"] or "", x["title"] or ""))
        return out

    def dismiss_suggestions(self, ids: list[str]) -> int:
        n = 0
        with self.sf() as s, s.begin():
            for tid in dict.fromkeys(ids):
                t = TrackRepository(s).get(tid)
                if t is None:
                    continue
                meta = json.loads(t.meta_json or "{}")
                if meta.pop("discogs_candidates", None) is not None:
                    meta.pop("discogs_checked", None)      # next analysis searches again
                    t.meta_json = json.dumps(meta)
                    n += 1
        return n
