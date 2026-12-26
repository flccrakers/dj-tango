"""Platform paths and validated user settings (see docs/parameters.md)."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

APP_NAME = "dj-tango"
Language = Literal["fr", "en", "es", "it", "de"]
SUPPORTED_LANGUAGES = ("fr", "en", "es", "it", "de")
AUDIO_EXTENSIONS = {".mp3", ".flac", ".wav", ".ogg", ".m4a", ".aac", ".opus", ".wma"}
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def data_dir() -> Path:
    override = os.environ.get("DJ_TANGO_DATA_DIR")
    if override:
        return Path(override)
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / APP_NAME


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Colors(_Strict):
    tango: str = "#D65A4A"
    vals: str = "#4C8DCC"
    milonga: str = "#C89B3C"
    cortina: str = "#737B87"

    @field_validator("*")
    @classmethod
    def _hex(cls, v: str) -> str:
        if not _HEX.match(v):
            raise ValueError("color must be #RRGGBB")
        return v.upper()


class CortinaSettings(_Strict):
    duration_s: int = Field(35, ge=0, le=600)


class PlayerSettings(_Strict):
    fadeout_s: int = Field(3, ge=0, le=30)
    track_gap_s: int = Field(2, ge=0, le=30)       # silence between two tracks of a tanda (milonga playback only)


class AudioSettings(_Strict):
    max_workers: int = Field(2, ge=1, le=8)


class WatcherSettings(_Strict):
    debounce_ms: int = Field(500, ge=100, le=5000)


class SatelliteSettings(_Strict):
    screen: str = Field("auto", max_length=200)    # "auto", "current" or a screen name (e.g. "HDMI-1")
    fullscreen: bool = True


class DiscogsSettings(_Strict):
    token: str = Field("", max_length=200)          # personal access token, empty = no year lookup


ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 50, 300, 10


class UiSettings(_Strict):
    list_zoom: int = Field(100, ge=ZOOM_MIN, le=ZOOM_MAX)   # % of the normal text size in every music list


class AppSettings(_Strict):
    music_root: str | None = None
    language: Language = "fr"
    theme: Literal["system", "light", "dark"] = "system"
    colors: Colors = Colors()
    cortina: CortinaSettings = CortinaSettings()
    player: PlayerSettings = PlayerSettings()
    audio: AudioSettings = AudioSettings()
    watcher: WatcherSettings = WatcherSettings()
    satellite: SatelliteSettings = SatelliteSettings()
    discogs: DiscogsSettings = DiscogsSettings()
    ui: UiSettings = UiSettings()

    @field_validator("music_root")
    @classmethod
    def _root(cls, v: str | None) -> str | None:
        if v is None:
            return None
        p = Path(v).expanduser()
        if not p.is_dir():
            raise ValueError("music_root must be an existing directory")
        return str(p.resolve())
