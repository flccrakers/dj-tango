"""Watchdog observer + path-deduplicated queue + debouncer."""
from __future__ import annotations

import threading
import time
from collections.abc import Callable

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from dj_tango.audio.analyzer import is_stable
from dj_tango.services.library_service import LibraryService, is_audio_file


class _Handler(FileSystemEventHandler):
    def __init__(self, watcher: LibraryWatcher):
        self.w = watcher

    def on_created(self, e: FileSystemEvent) -> None:
        if not e.is_directory:
            self.w.enqueue(str(e.src_path), "upsert")

    def on_modified(self, e: FileSystemEvent) -> None:
        if not e.is_directory:
            self.w.enqueue(str(e.src_path), "upsert")

    def on_deleted(self, e: FileSystemEvent) -> None:
        if not e.is_directory:
            self.w.enqueue(str(e.src_path), "deleted")

    def on_moved(self, e: FileSystemEvent) -> None:
        if not e.is_directory:
            self.w.enqueue(str(e.src_path), "moved", str(e.dest_path))


class LibraryWatcher:
    def __init__(self, library: LibraryService, on_track: Callable[[str], None],
                 debounce_ms: int = 500, on_event: Callable[..., None] | None = None):
        self.library = library
        self.on_track = on_track
        self.debounce_s = debounce_ms / 1000
        self.on_event = on_event or (lambda *a, **k: None)
        self._queue: dict[str, tuple[str, str | None, float]] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._observer: Observer | None = None
        self._thread: threading.Thread | None = None

    def enqueue(self, path: str, action: str, dest: str | None = None) -> None:
        if action == "moved":
            if not (is_audio_file(path) or (dest and is_audio_file(dest))):
                return
        elif not is_audio_file(path):
            return
        with self._lock:
            prev = self._queue.get(path)
            if prev and prev[0] == "moved" and action == "upsert":
                return
            self._queue[path] = (action, dest, time.monotonic())

    def start(self, root: str) -> None:
        self.stop()
        self._stop.clear()
        self._observer = Observer()
        self._observer.schedule(_Handler(self), root, recursive=True)
        self._observer.start()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="watcher")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._observer:
            self._observer.stop()
            self._observer.join(timeout=5)
            self._observer = None
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None
        with self._lock:
            self._queue.clear()

    def process_due(self, now: float | None = None) -> int:
        now = time.monotonic() if now is None else now
        with self._lock:
            due = [(p, v) for p, v in self._queue.items() if now - v[2] >= self.debounce_s]
        handled = 0
        for path, (action, dest, _) in due:
            if action == "upsert":
                if not is_stable(path):
                    with self._lock:  # still being written: wait another debounce window
                        if path in self._queue:
                            self._queue[path] = (action, dest, now)
                    continue
                res = self.library.upsert_file(path)
                if res and res[1]:
                    self.on_track(res[0])
                self.on_event("library.upserted", path=path)
            elif action == "moved" and dest:
                self.library.move(path, dest)
                self.on_event("library.moved", src=path, dest=dest)
            elif action == "deleted":
                self.library.mark_missing(path)
                self.on_event("library.missing", path=path)
            with self._lock:
                if self._queue.get(path, (None, None, 0))[2] <= now:
                    self._queue.pop(path, None)
            handled += 1
        return handled

    def _loop(self) -> None:
        while not self._stop.wait(0.1):
            try:
                self.process_due()
            except Exception:  # noqa: BLE001
                pass
