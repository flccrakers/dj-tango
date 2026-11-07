from fastapi import APIRouter, Depends, Request

from dj_tango.api.deps import container, wrap
from dj_tango.api.schemas import Envelope, Health

router = APIRouter(tags=["health"])


@router.get("/health", response_model=Envelope[Health])
def health(request: Request, c=Depends(container)):
    return wrap(request, {"status": "ok", "version": request.app.state.version,
                          "schema_version": c.schema_version})
