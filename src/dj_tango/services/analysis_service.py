"""Asynchronous, idempotent, cancellable audio analysis with a bounded worker pool."""
from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from dj_tango.audio import analyzer
from dj_tango.db.models import utcnow
from dj_tango.db.repositories import TrackRepository
from dj_tango.events import EventBus

log = logging.getLogger("dj_tango.analysis")


class AnalysisService:
    def __init__(self, session_factory: sessionmaker[Session], events: EventBus,
                 max_workers: int = 2,
                 analyze_fn: Callable[[Path | str], analyzer.AnalysisFeatures] | None = None):
        self.sf = session_factory
        self.events = events
        self._analyze = analyze_fn or analyzer.analyze_file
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
        p = Path(path)
        if not p.exists():
            self.events.publish("analysis.failed", track_id=track_id, reason="file_not_found")
            return "failed"
        if not analyzer.is_stable(p):
            self.events.publish("analysis.skipped", track_id=track_id, reason="file_not_stable")
            return "skipped"
        try:
            mtime = p.stat().st_mtime
            fp = analyzer.file_fingerprint(p)
            if not force and analyzed is not None and old_mtime == mtime and old_fp == fp:
                self.events.publish("analysis.skipped", track_id=track_id, reason="unchanged")
                return "skipped"
            if track_id in self._cancelled:
                return "cancelled"
            feats = self._analyze(p)
            if track_id in self._cancelled:
                return "cancelled"
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the scan
            log.warning("analysis failed for %s: %s", track_id, exc)
            self.events.publish("analysis.failed", track_id=track_id, reason=type(exc).__name__)
            return "failed"
        with self.sf() as s, s.begin():
            t = TrackRepository(s).get(track_id)
            if t is None:
                return "missing"
            meta = json.loads(t.meta_json or "{}")
            meta["bpm_confidence"] = feats.bpm_confidence
            t.meta_json = json.dumps(meta)
            t.bpm, t.energy, t.key = feats.bpm, feats.energy, feats.key or None
            t.duration_ms = feats.duration_ms or t.duration_ms
            t.leading_silence_ms = feats.leading_silence_ms
            t.trailing_silence_ms = feats.trailing_silence_ms
            t.fingerprint, t.mtime = fp, mtime
            t.analyzed_at = utcnow()
        self.events.publish("analysis.done", track_id=track_id, bpm=feats.bpm)
        return "done"
