"""In-memory ring buffer of scan/analysis events, polled via GET /events."""
from __future__ import annotations

import itertools
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any


class EventBus:
    def __init__(self, maxlen: int = 500):
        self._items: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._ids = itertools.count(1)
        self._lock = threading.Lock()

    def publish(self, type_: str, **data: Any) -> dict[str, Any]:
        with self._lock:
            ev = {"id": next(self._ids), "type": type_,
                  "at": datetime.now(timezone.utc).isoformat(), "data": data}
            self._items.append(ev)
            return ev

    def since(self, last_id: int = 0, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            return [e for e in self._items if e["id"] > last_id][:limit]
