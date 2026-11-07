from __future__ import annotations

from typing import Any

from fastapi import Request

from dj_tango.bootstrap import Container


def container(request: Request) -> Container:
    return request.app.state.container


def wrap(request: Request, data: Any) -> dict[str, Any]:
    return {"data": data, "request_id": request.state.request_id}
