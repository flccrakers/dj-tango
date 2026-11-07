"""Embedded Uvicorn on 127.0.0.1 with an ephemeral port and a session token."""
from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass

import uvicorn

from dj_tango.api.app import create_app
from dj_tango.bootstrap import Container


@dataclass
class StartupState:
    port: int
    token: str


class EmbeddedServer:
    def __init__(self, container: Container, token: str | None = None):
        self.container = container
        self.token = token or secrets.token_urlsafe(32)
        self.app = create_app(container, self.token)
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    def start(self, timeout: float = 10) -> StartupState:
        config = uvicorn.Config(self.app, host="127.0.0.1", port=0, log_level="warning")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True, name="uvicorn")
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self._server.started:
            if time.monotonic() > deadline or not self._thread.is_alive():
                raise RuntimeError("API server failed to start")
            time.sleep(0.02)
        port = self._server.servers[0].sockets[0].getsockname()[1]
        root = self.container.settings().music_root
        if root:
            self.container.start_library(root)
        return StartupState(port=port, token=self.token)

    def stop(self) -> None:
        if self._server:
            self._server.should_exit = True
        if self._thread:
            self._thread.join(timeout=10)
