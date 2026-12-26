"""Polls /events and turns scan / analysis events into one live status line."""
from __future__ import annotations

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

POLL_MS = 400
IDLE_POLL_MS = 1500


class ScanMonitor(QObject):
    status = pyqtSignal(str)          # text for the status bar ("" = clear)
    scan_active = pyqtSignal(bool)    # a scan is running (button state)
    library_changed = pyqtSignal()    # tracks were added / changed: reload the list
    suggestions_ready = pyqtSignal(int)   # n tracks with year suggestions to review

    def __init__(self, api, tr, parent: QObject | None = None):
        super().__init__(parent)
        self.api, self.t = api, tr
        self.last_id = 0
        self.active = False
        self.analyzing = 0              # queued - finished
        self.batch_total = 0            # queued in the current batch
        self.batch_done = 0
        self.batch_years = 0            # years found on Discogs in the batch
        self.batch_suggestions = 0      # tracks with year suggestions to choose from
        self._busy = False
        self._silent = False
        self._timer = QTimer(self)
        self._timer.setInterval(IDLE_POLL_MS)
        self._timer.timeout.connect(self.poll)
        self._clear = QTimer(self)
        self._clear.setSingleShot(True)
        self._clear.timeout.connect(lambda: self.status.emit(""))

    def start(self) -> None:
        # begin at "now": events from before this window opened are not replayed as news
        self.api.get("/events", params={"since": 0, "limit": 500},
                     on_success=self._init_cursor, on_error=lambda _e: self._timer.start())

    def _init_cursor(self, events: list[dict]) -> None:
        """Replay the history silently to learn the current state (a scan may already be running,
        e.g. the one started at launch), without flashing old messages."""
        self._silent = True
        try:
            for ev in events:
                self.last_id = max(self.last_id, ev["id"])
                self.handle(ev)
        finally:
            self._silent = False
        self._clear.stop()
        if self.analyzing and not self.active:
            self.status.emit(self.t.tr("scan.analyzing", n=self.analyzing))
        self._timer.setInterval(POLL_MS if (self.active or self.analyzing) else IDLE_POLL_MS)
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def poll_soon(self) -> None:
        self._timer.setInterval(POLL_MS)
        QTimer.singleShot(50, self.poll)

    def poll(self) -> None:
        if self._busy:
            return
        self._busy = True
        self.api.get("/events", params={"since": self.last_id, "limit": 500},
                     on_success=self._events, on_error=self._failed)

    def _failed(self, _e) -> None:
        self._busy = False

    def _events(self, events: list[dict]) -> None:
        self._busy = False
        for ev in events:
            self.last_id = max(self.last_id, ev["id"])
            self.handle(ev)
        self._timer.setInterval(POLL_MS if (self.active or self.analyzing > 0) else IDLE_POLL_MS)

    def _say(self, text: str) -> None:
        if not self._silent:
            self.status.emit(text)

    def _changed(self) -> None:
        if not self._silent:
            self.library_changed.emit()

    def handle(self, ev: dict) -> None:
        tr, d, kind = self.t.tr, ev["data"], ev["type"]
        if kind == "scan.started":
            self._set_active(True)
            self.analyzing = 0
            self._clear.stop()
            self._say(tr("scan.started", root=d.get("root", "")))
        elif kind == "scan.progress":
            total = d.get("total") or 0
            text = tr("scan.progress", done=d["done"], total=total, added=d.get("added", 0),
                      file=d.get("file", "")) if total else tr("scan.progress_nototal", done=d["done"], file=d.get("file", ""))
            self._say(text)
            if d.get("added", 0) and (d["done"] % 50 == 0):
                self._changed()                  # new tracks show up while scanning
        elif kind == "scan.finished":
            self._set_active(False)
            self.analyzing = d.get("queued", 0)
            self._say(tr("scan.finished", seen=d["seen"], added=d["added"], updated=d.get("updated", 0),
                                missing=d["missing"]) + (tr("scan.errors", n=d["errors"]) if d.get("errors") else "")
                             + (tr("scan.stopped") if d.get("stopped") else ""))
            self._changed()
            self._hold_then_clear(12000 if not self.analyzing else 0)
        elif kind == "scan.failed":
            self._set_active(False)
            reason = d.get("reason", "")
            self._say(tr("scan.folder_not_found") if reason == "folder_not_found"
                             else tr("scan.failed", reason=reason))
        elif kind == "analysis.discogs_failed":
            self._say(tr("scan.discogs_failed", reason=d.get("reason", "")))
            self._hold_then_clear(8000)
        elif kind == "analysis.queued":
            if self.analyzing == 0:
                self.batch_total = self.batch_done = self.batch_years = self.batch_suggestions = 0
            self.analyzing += 1
            self.batch_total += 1
        elif kind in ("analysis.started", "analysis.step"):
            if not self.active:
                key = {"audio": "scan.analysis_audio", "discogs": "scan.analysis_discogs"}.get(
                    d.get("step"), "scan.analysis_started")
                self._clear.stop()
                self._say(tr(key, name=d.get("name", ""), done=self.batch_done + 1,
                             total=max(self.batch_total, self.batch_done + 1)))
        elif kind in ("analysis.done", "analysis.failed", "analysis.skipped"):
            before = self.analyzing
            self.analyzing = max(0, self.analyzing - 1)
            if before > 0:
                self.batch_done += 1
            if kind == "analysis.done" and d.get("year_status") == "found":
                self.batch_years += 1
            if kind == "analysis.done" and d.get("year_status") == "candidates":
                self.batch_suggestions += 1
            if not self.active and before > 0:          # only report analyses we know were queued
                if self.analyzing:
                    self._say(tr("scan.analyzing", n=self.analyzing))
                else:
                    self._say(self._summary(kind, d))
                    self._changed()
                    if self.batch_suggestions and not self._silent:
                        self.suggestions_ready.emit(self.batch_suggestions)
                    self._hold_then_clear(10000)
            if kind == "analysis.done" and before > 0 and self.analyzing % 25 == 0:
                self._changed()
        elif kind == "analysis.discogs_failed":
            self._say(tr("scan.discogs_failed", reason=d.get("reason", "")))
            self._hold_then_clear(8000)
        elif kind in ("library.upserted", "library.moved", "library.missing"):
            self._changed()                       # watcher: a file appeared/left
            self._say(tr("scan." + kind.split(".", 1)[1], file=_name(d)))
            self._hold_then_clear(6000)
        elif kind == "library.watch_failed":
            self._say(tr("scan.watch_failed"))
            self._hold_then_clear(10000)

    def _summary(self, kind: str, d: dict) -> str:
        """Final status line of an analysis batch (detailed when a single track was analysed)."""
        tr = self.t.tr
        if kind != "analysis.done" or self.batch_total != 1:
            if self.batch_total > 1:
                extra = tr("scan.analysis_summary_suggestions", n=self.batch_suggestions) \
                    if self.batch_suggestions else ""
                return tr("scan.analysis_summary", n=self.batch_total, years=self.batch_years) + extra
            return tr("scan.analysis_done")
        st = d.get("year_status", "not_needed")
        if st == "candidates":
            detail = tr("scan.year_candidates", n=d.get("candidates", 0))
        elif st == "found":
            detail = tr("scan.year_found", year=d.get("year"))
        elif st == "not_found":
            detail = tr("scan.year_not_found")
        elif st == "no_token":
            detail = tr("scan.year_no_token")
        elif st == "error":
            detail = tr("scan.discogs_failed", reason=d.get("year_error", ""))
        else:
            detail = tr("scan.year_not_needed")
        return tr("scan.analysis_one", name=d.get("name", ""), detail=detail)

    def _set_active(self, on: bool) -> None:
        if on != self.active:
            self.active = on
            self.scan_active.emit(on)

    def _hold_then_clear(self, ms: int) -> None:
        if ms and not self._silent:
            self._clear.start(ms)


def _name(d: dict) -> str:
    import os
    return os.path.basename(d.get("path") or d.get("dest") or d.get("src") or "")
