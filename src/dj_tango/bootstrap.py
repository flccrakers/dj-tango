"""Composition root: wires DB, services, watcher."""
from __future__ import annotations

import logging
import logging.handlers
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from dj_tango.config import AppSettings, data_dir
from dj_tango.db import migrate
from dj_tango.db.session import make_engine, make_session_factory
from dj_tango.events import EventBus
from dj_tango.services.analysis_service import AnalysisService
from dj_tango.services.library_service import LibraryService
from dj_tango.services.milonga_service import MilongaService
from dj_tango.services.settings_service import SettingsService
from dj_tango.services.tag_service import TagService
from dj_tango.watcher.library_watcher import LibraryWatcher


@dataclass
class Container:
    engine: Engine
    sf: sessionmaker[Session]
    events: EventBus
    library: LibraryService
    analysis: AnalysisService
    milongas: MilongaService
    watcher: LibraryWatcher
    tags: TagService
    schema_version: str
    _scan_threads: list = field(default_factory=list)
    _scan_lock: threading.Lock = field(default_factory=threading.Lock)
    _scan_stop: threading.Event = field(default_factory=threading.Event)

    def settings(self) -> AppSettings:
        with self.sf() as s:
            return SettingsService(s).get()

    def start_library(self, root: str | None, background: bool = True) -> bool:
        """(Re)start the watcher and a full scan for `root`. Returns False if a scan is already running."""
        self.watcher.stop()
        if not root:
            return False
        if not os.path.isdir(root):
            self.events.publish("scan.failed", reason="folder_not_found")
            return False
        self.watcher.debounce_s = self.settings().watcher.debounce_ms / 1000
        try:
            self.watcher.start(root)
        except Exception as exc:  # noqa: BLE001 - e.g. inotify limit: scan anyway, say the watcher is off
            self.events.publish("library.watch_failed", reason=type(exc).__name__)
        return self.start_scan(root, background)

    def stored_music_root(self) -> str | None:
        """The folder as saved, even when it can not be reached right now (unplugged drive)."""
        from dj_tango.db.repositories import SettingsRepository

        with self.sf() as s:
            return SettingsRepository(s).load_all().get("music_root")

    def scan_running(self) -> bool:
        return self._scan_lock.locked()

    def start_scan(self, root: str, background: bool = True) -> bool:
        """Run ONE scan at a time; progress and result go to the event bus (`scan.*`)."""
        if not self._scan_lock.acquire(blocking=False):
            return False                                       # already scanning
        self._scan_stop.clear()

        def work() -> None:
            try:
                self.events.publish("scan.started", root=root)

                def progress(done: int, total: int, path: str, added: int) -> None:
                    self.events.publish("scan.progress", done=done, total=total, added=added,
                                        file=os.path.basename(path))

                try:
                    res = self.library.scan(root, progress, self._scan_stop.is_set)
                except FileNotFoundError:
                    self.events.publish("scan.failed", reason="folder_not_found")
                    return
                except Exception as exc:  # noqa: BLE001
                    self.events.publish("scan.failed", reason=type(exc).__name__)
                    return
                queued = 0
                for tid in res.pop("to_analyze"):
                    queued += 1 if self.analysis.submit(tid) else 0
                self.events.publish("scan.finished", queued=queued, **res)
            finally:
                self._scan_lock.release()

        if background:
            th = threading.Thread(target=work, daemon=True, name="scan")
            th.start()
            self._scan_threads.append(th)
        else:
            work()
        return True

    def cancel_scan(self) -> None:
        self._scan_stop.set()

    def shutdown(self) -> None:
        self.cancel_scan()
        self.watcher.stop()
        for th in self._scan_threads:
            th.join(timeout=5)
        self.analysis.shutdown()
        self.engine.dispose()


def setup_logging(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        directory / "dj-tango.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s", defaults={"request_id": "-"}))
    root = logging.getLogger("dj_tango")
    if not any(isinstance(h, logging.handlers.RotatingFileHandler) for h in root.handlers):
        root.addHandler(handler)
    root.setLevel(logging.INFO)


def build_container(db_path: Path | str | None = None, *, with_logging: bool = True,
                    analyze_fn=None) -> Container:
    base = data_dir()
    if db_path is None:
        db_path = base / "dj-tango.sqlite"
        if with_logging:
            setup_logging(base / "logs")
    version = migrate.upgrade(db_path)
    engine = make_engine(db_path)
    sf = make_session_factory(engine)
    events = EventBus()
    with sf() as s:
        cfg = SettingsService(s).get()
    library = LibraryService(sf)
    analysis = AnalysisService(sf, events, cfg.audio.max_workers, analyze_fn,
                               token_fn=lambda: _load_settings(sf).discogs.token)
    milongas = MilongaService(sf, lambda: _load_settings(sf))
    watcher = LibraryWatcher(
        library, on_track=analysis.submit, debounce_ms=cfg.watcher.debounce_ms,
        on_event=lambda t, **d: events.publish(t, **d))
    tags = TagService(sf, lambda: _load_settings(sf), events)
    return Container(engine, sf, events, library, analysis, milongas, watcher, tags, version)


def _load_settings(sf: sessionmaker[Session]) -> AppSettings:
    with sf() as s:
        return SettingsService(s).get()
