from __future__ import annotations

import hmac
import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from dj_tango import __version__
from dj_tango.api.routers import events, health, library, milongas, settings, tracks
from dj_tango.bootstrap import Container
from dj_tango.domain.rules import DomainError

log = logging.getLogger("dj_tango.api")
PUBLIC_PATHS = {"/api/v1/health"} if False else set()  # /health also needs the token


def _err(status: int, code: str, message: str, rid: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "message": message,
                                                     "request_id": rid},
                        headers={"X-Request-ID": rid})


def create_app(container: Container, token: str) -> FastAPI:
    app = FastAPI(title="dj-tango", version=__version__, docs_url=None, redoc_url=None,
                  openapi_url="/api/v1/openapi.json")
    app.state.container = container
    app.state.token = token
    app.state.version = __version__

    @app.middleware("http")
    async def guard(request: Request, call_next):
        rid = uuid.uuid4().hex
        request.state.request_id = rid
        supplied = request.headers.get("X-Session-Token", "")
        if not hmac.compare_digest(supplied.encode(), token.encode()):
            return _err(401, "unauthorized", "missing or invalid session token", rid)
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error [%s]", rid)
            return _err(500, "internal_error", "unexpected error", rid)
        response.headers["X-Request-ID"] = rid
        return response

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        return _err(exc.status_code, exc.code, exc.message, request.state.request_id)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        msg = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors())
        return _err(422, "schema_error", msg, request.state.request_id)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception):
        log.exception("unhandled error [%s]", getattr(request.state, "request_id", "-"))
        return _err(500, "internal_error", "unexpected error",
                    getattr(request.state, "request_id", "-"))

    for r in (health, tracks, library, milongas, settings, events):
        app.include_router(r.router, prefix="/api/v1")
    return app
