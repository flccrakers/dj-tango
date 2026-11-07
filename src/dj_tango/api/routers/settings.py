from fastapi import APIRouter, Depends, Request

from dj_tango.api.deps import container, wrap
from dj_tango.api.schemas import Envelope, SettingsOut, SettingsPatch
from dj_tango.services.settings_service import SettingsService

router = APIRouter(tags=["settings"])


@router.get("/settings", response_model=Envelope[SettingsOut])
def get(request: Request, c=Depends(container)):
    return wrap(request, {"settings": c.settings().model_dump(), "rescan_triggered": False})


@router.patch("/settings", response_model=Envelope[SettingsOut])
def patch(body: SettingsPatch, request: Request, c=Depends(container)):
    with c.sf() as s, s.begin():
        new, root_changed = SettingsService(s).update(body.values, body.reset)
    if root_changed:
        c.start_library(new.music_root)  # rescan only when music_root changes
    return wrap(request, {"settings": new.model_dump(), "rescan_triggered": root_changed})
