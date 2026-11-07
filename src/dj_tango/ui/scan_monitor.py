"""Polls /events and turns scan / analysis events into one live status line."""
from __future__ import annotations

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

POLL_MS = 400
IDLE_POLL_MS = 1500


class ScanMonitor(QObject):
    status = pyqtSignal(str)          # text for the status bar ("" = clear)
    scan_active = pyqtSignal(bool)    # a scan is running (button state)
    library_changed = pyqtSignal()    # tracks were added / changed: reload the list

    def __init__(self, api, tr, parent: QObject | None = None):
        super().__init__(parent)
        self.api, self.t = api, tr
        self.last_id = 0
        self.active = False
        self.analyzing = 0              # queued - finished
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
        elif kind == "analysis.queued":
            self.analyzing += 1
        elif kind in ("analysis.done", "analysis.failed", "analysis.skipped"):
            before = self.analyzing
            self.analyzing = max(0, self.analyzing - 1)
            if not self.active and before > 0:          # only report analyses we know were queued
                if self.analyzing:
                    self._say(tr("scan.analyzing", n=self.analyzing))
                else:
                    self._say(tr("scan.analysis_done"))
                    self._changed()
                    self._hold_then_clear(8000)
            if kind == "analysis.done" and before > 0 and self.analyzing % 25 == 0:
                self._changed()
        elif kind in ("library.upserted", "library.moved", "library.missing"):
            self._changed()                       # watcher: a file appeared/left
            self._say(tr("scan." + kind.split(".", 1)[1], file=_name(d)))
            self._hold_then_clear(6000)
        elif kind == "library.watch_failed":
            self._say(tr("scan.watch_failed"))
            self._hold_then_clear(10000)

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
