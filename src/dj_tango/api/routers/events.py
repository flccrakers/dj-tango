from fastapi import APIRouter, Depends, Query, Request

from dj_tango.api.deps import container, wrap
from dj_tango.api.schemas import Envelope, EventOut

router = APIRouter(tags=["events"])


@router.get("/events", response_model=Envelope[list[EventOut]])
def events(request: Request, since: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500),
           c=Depends(container)):
    return wrap(request, c.events.since(since, limit))
