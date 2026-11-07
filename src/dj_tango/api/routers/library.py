from fastapi import APIRouter, Depends, Request

from dj_tango.api.deps import container, wrap
from dj_tango.api.schemas import Envelope, ScanOut
from dj_tango.domain.rules import Conflict, ValidationFailed

router = APIRouter(tags=["library"])


@router.post("/library/scan", status_code=202, response_model=Envelope[ScanOut])
def scan(request: Request, c=Depends(container)):
    """Rescan the music folder now. 409 if a scan is already running."""
    root = c.settings().music_root
    if not root:
        stored = c.stored_music_root()
        if stored:                                  # configured, but the folder can not be reached now
            raise Conflict(f"music folder not found: {stored}", "folder_not_found")
        raise ValidationFailed("no music folder configured", "no_music_root")
    if c.scan_running():
        raise Conflict("a scan is already running", "scan_running")
    started = c.start_library(root)             # also restarts the watcher on the folder
    return wrap(request, {"started": started, "running": c.scan_running(), "root": root})


@router.post("/library/scan/cancel", status_code=202, response_model=Envelope[ScanOut])
def cancel(request: Request, c=Depends(container)):
    c.cancel_scan()
    return wrap(request, {"started": False, "running": c.scan_running(), "root": c.settings().music_root})


@router.get("/library/scan", response_model=Envelope[ScanOut])
def status(request: Request, c=Depends(container)):
    return wrap(request, {"started": False, "running": c.scan_running(), "root": c.settings().music_root})
