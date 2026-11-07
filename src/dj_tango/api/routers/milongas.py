from fastapi import APIRouter, Depends, Request

from dj_tango.api.deps import container, wrap
from dj_tango.api.schemas import (
    Envelope,
    ExportIn,
    ExportOut,
    ImportIn,
    ImportReport,
    MilongaCreate,
    MilongaOut,
    MilongaPatch,
    ReorderIn,
    Status,
)
from dj_tango.domain.rules import ValidationFailed

router = APIRouter(tags=["milongas"])


@router.get("/milongas", response_model=Envelope[list[MilongaOut]])
def list_(request: Request, status: Status | None = None, c=Depends(container)):
    return wrap(request, c.milongas.list(status))


@router.post("/milongas", status_code=201, response_model=Envelope[MilongaOut])
def create(body: MilongaCreate, request: Request, c=Depends(container)):
    return wrap(request, c.milongas.create(body.model_dump()))


@router.get("/milongas/{milonga_id}", response_model=Envelope[MilongaOut])
def get(milonga_id: str, request: Request, c=Depends(container)):
    return wrap(request, c.milongas.get(milonga_id))


@router.patch("/milongas/{milonga_id}", response_model=Envelope[MilongaOut])
def patch(milonga_id: str, body: MilongaPatch, request: Request, c=Depends(container)):
    return wrap(request, c.milongas.update(milonga_id, body.model_dump(exclude_unset=True)))


@router.delete("/milongas/{milonga_id}", status_code=204)
def delete(milonga_id: str, c=Depends(container)):
    c.milongas.delete(milonga_id)


@router.post("/milongas/{milonga_id}/reorder", response_model=Envelope[MilongaOut])
def reorder(milonga_id: str, body: ReorderIn, request: Request, c=Depends(container)):
    return wrap(request, c.milongas.reorder(milonga_id, body.order))


@router.post("/milongas/{milonga_id}/export", response_model=Envelope[ExportOut])
def export(milonga_id: str, body: ExportIn, request: Request, c=Depends(container)):
    return wrap(request, c.milongas.export(milonga_id, body.format, body.path))


@router.post("/import", status_code=201, response_model=Envelope[ImportReport])
def import_(body: ImportIn, request: Request, c=Depends(container)):
    content = body.content
    if content is None:
        if not body.path:
            raise ValidationFailed("content or path is required", "missing_content")
        try:
            with open(body.path, encoding="utf-8") as f:
                content = f.read()
        except (OSError, UnicodeDecodeError) as exc:
            raise ValidationFailed(f"cannot read file: {exc}", "unreadable_file") from exc
    return wrap(request, c.milongas.import_project(
        fmt=body.format, content=content, mode=body.mode, name=body.name,
        target_id=body.target_id))
