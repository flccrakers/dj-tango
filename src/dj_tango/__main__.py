"""Entry point: `python -m dj_tango` (UI) or `python -m dj_tango --headless` (API only)."""
from __future__ import annotations

import signal
import sys
import threading


def headless() -> None:
    from dj_tango.bootstrap import build_container
    from dj_tango.server import EmbeddedServer

    container = build_container()
    server = EmbeddedServer(container)
    state = server.start()
    print(f"API: http://127.0.0.1:{state.port}/api/v1  token={state.token}", flush=True)
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    try:
        stop.wait()
    finally:
        server.stop()
        container.shutdown()


def main() -> None:
    if "--headless" in sys.argv:
        headless()
    else:
        from dj_tango.app import run
        sys.exit(run())


if __name__ == "__main__":
    main()
