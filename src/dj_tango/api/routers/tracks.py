from fastapi import APIRouter, Depends, Query, Request

from dj_tango.api.deps import container, wrap
from dj_tango.api.schemas import (
    AnalyzeAccepted, Envelope, Kind, TagUpdateReport, TrackBatchPatch, TrackDeleteBody,
    SuggestionDismissBody, SuggestionDismissReport, TrackDeleteReport, TrackOut, TrackPage,
    TrackPatch, YearSuggestionList,
)
from dj_tango.db.repositories import TrackRepository
from dj_tango.domain.rules import Conflict, NotFound, ValidationFailed

router = APIRouter(tags=["tracks"])


@router.get("/tracks", response_model=Envelope[TrackPage])
def search(request: Request, query: str | None = None, kind: Kind | None = None,
           bpm_min: float | None = Query(None, ge=0), bpm_max: float | None = Query(None, ge=0),
           analyzed: bool | None = None, include_missing: bool = False,
           page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=20000),
           sort: str | None = Query(None, description="title|artist|date|kind|bpm|energy|key|duration|lead|trail|status"),
           order: str = Query("asc", pattern="^(asc|desc)$"),
           c=Depends(container)):
    if sort is not None and sort not in TrackRepository.SORTABLE:
        raise ValidationFailed(f"unknown sort column: {sort}")
    with c.sf() as s:
        rows, total = TrackRepository(s).search(
            query=query, kind=kind, bpm_min=bpm_min, bpm_max=bpm_max, analyzed=analyzed,
            include_missing=include_missing, page=page, page_size=page_size,
            sort=sort, descending=order == "desc")
        items = [r for r in rows]
        return wrap(request, {"items": items, "total": total, "page": page,
                              "page_size": page_size})


@router.post("/tracks/{track_id}/analyze", status_code=202,
             response_model=Envelope[AnalyzeAccepted])
def analyze(track_id: str, request: Request, c=Depends(container)):
    with c.sf() as s:
        t = TrackRepository(s).get(track_id)
        if t is None:
            raise NotFound(f"track {track_id} not found")
    queued = c.analysis.submit(track_id, force=True)
    return wrap(request, {"track_id": track_id, "queued": queued})


@router.get("/tracks/year-suggestions", response_model=Envelope[YearSuggestionList])
def year_suggestions(request: Request, c=Depends(container)):
    """Tracks for which Discogs only found another orchestra / a close title: the user picks."""
    return wrap(request, {"items": c.analysis.pending_suggestions()})


@router.post("/tracks/year-suggestions/dismiss", response_model=Envelope[SuggestionDismissReport])
def dismiss_year_suggestions(body: SuggestionDismissBody, request: Request, c=Depends(container)):
    return wrap(request, {"dismissed": c.analysis.dismiss_suggestions(body.ids)})


@router.get("/tracks/{track_id}", response_model=Envelope[TrackOut])
def get_track(track_id: str, request: Request, c=Depends(container)):
    with c.sf() as s:
        t = TrackRepository(s).get(track_id)
        if t is None:
            raise NotFound(f"track {track_id} not found")
        return wrap(request, t)


@router.patch("/tracks", response_model=Envelope[TagUpdateReport])
def patch_tracks(body: TrackBatchPatch, request: Request, c=Depends(container)):
    """Edit tags of one or several tracks. Per-track failures are reported, not raised."""
    return wrap(request, c.tags.update(body.ids, body.changes.model_dump(exclude_unset=True)))


@router.patch("/tracks/{track_id}", response_model=Envelope[TrackOut])
def patch_track(track_id: str, body: TrackPatch, request: Request, c=Depends(container)):
    report = c.tags.update([track_id], body.model_dump(exclude_unset=True))
    if report["failed"]:
        reason = report["failed"][0]["reason"]
        if reason == "not_found":
            raise NotFound(f"track {track_id} not found")
        raise Conflict(f"tags not written: {reason}", reason)
    return wrap(request, report["tracks"][0])


@router.post("/tracks/delete", response_model=Envelope[TrackDeleteReport])
def delete_tracks(body: TrackDeleteBody, request: Request, c=Depends(container)):
    """Delete audio files from disk and their rows from the database."""
    for tid in body.ids:
        c.analysis.cancel(tid)
    return wrap(request, c.library.delete_tracks(body.ids, c.settings().music_root))
