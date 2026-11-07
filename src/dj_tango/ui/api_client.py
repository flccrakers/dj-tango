"""HTTP client for the embedded API. Calls run in a QThreadPool: never blocks the GUI."""
from __future__ import annotations

import time
from typing import Any, Callable

import httpx
from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal

TIMEOUT_S = 5.0
RETRIES = 2


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, request_id: str = ""):
        super().__init__(message)
        self.status, self.code, self.message, self.request_id = status, code, message, request_id


def _safe(callback: Callable[[Any], None] | None, arg: Any) -> None:
    """Call a reply handler; a reply that arrives after its widget was closed is simply dropped
    (Qt raises RuntimeError for a deleted C++ object, e.g. while the window is shutting down)."""
    if callback is None:
        return
    try:
        callback(arg)
    except RuntimeError as exc:
        if "has been deleted" not in str(exc):
            raise


class _Signals(QObject):
    success = pyqtSignal(object)
    error = pyqtSignal(object)


class _Job(QRunnable):
    def __init__(self, fn: Callable[[], Any]):
        super().__init__()
        self.fn = fn
        self.signals = _Signals()

    def run(self) -> None:
        try:
            result = self.fn()
        except Exception as exc:  # noqa: BLE001
            self.signals.error.emit(exc)
        else:
            self.signals.success.emit(result)


class ApiClient(QObject):
    connection_changed = pyqtSignal(bool)

    def __init__(self, port: int, token: str, parent: QObject | None = None,
                 base_url: str | None = None):
        super().__init__(parent)
        self.base_url = base_url or f"http://127.0.0.1:{port}/api/v1"
        self.token = token
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(4)
        self._online = True
        self._jobs: set[_Job] = set()

    # -- blocking core (runs in worker threads, also usable in tests) ----------
    def request_sync(self, method: str, path: str, *, json: Any = None,
                     params: dict | None = None) -> Any:
        last: Exception | None = None
        for attempt in range(RETRIES + 1):
            try:
                with httpx.Client(timeout=TIMEOUT_S, headers={"X-Session-Token": self.token}) as c:
                    r = c.request(method, self.base_url + path, json=json, params=params)
                break
            except (httpx.ConnectError, httpx.TimeoutException) as exc:
                last = exc
                time.sleep(0.2 * (attempt + 1))
        else:
            raise ApiError(0, "connection_error", str(last))
        if r.status_code == 204:
            return None
        body = r.json() if r.content else {}
        if r.status_code >= 400:
            raise ApiError(r.status_code, body.get("code", "error"),
                           body.get("message", r.text), body.get("request_id", ""))
        return body.get("data")

    # -- async API ---------------------------------------------------------------
    def call(self, method: str, path: str, *, json: Any = None, params: dict | None = None,
             on_success: Callable[[Any], None] | None = None,
             on_error: Callable[[ApiError], None] | None = None) -> None:
        job = _Job(lambda: self.request_sync(method, path, json=json, params=params))
        self._jobs.add(job)

        def ok(res: Any) -> None:
            self._jobs.discard(job)
            self._set_online(True)
            _safe(on_success, res)

        def ko(exc: Exception) -> None:
            self._jobs.discard(job)
            err = exc if isinstance(exc, ApiError) else ApiError(0, "client_error", str(exc))
            if err.code == "connection_error":
                self._set_online(False)
            _safe(on_error, err)

        job.signals.success.connect(ok)
        job.signals.error.connect(ko)
        self._pool.start(job)

    def _set_online(self, online: bool) -> None:
        if online != self._online:
            self._online = online
            self.connection_changed.emit(online)

    def get(self, path: str, **kw: Any) -> None:
        self.call("GET", path, **kw)

    def post(self, path: str, **kw: Any) -> None:
        self.call("POST", path, **kw)

    def patch(self, path: str, **kw: Any) -> None:
        self.call("PATCH", path, **kw)

    def delete(self, path: str, **kw: Any) -> None:
        self.call("DELETE", path, **kw)

    def wait_done(self, ms: int = 10000) -> bool:
        return self._pool.waitForDone(ms)
