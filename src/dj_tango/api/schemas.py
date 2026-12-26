from __future__ import annotations

from datetime import datetime
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from dj_tango.config import Language

Kind = Literal["tango", "vals", "milonga", "cortina"]
Status = Literal["draft", "ready", "archived"]
T = TypeVar("T")


class Envelope(BaseModel, Generic[T]):
    data: T
    request_id: str


class ErrorResponse(BaseModel):
    code: str
    message: str
    request_id: str


class Health(BaseModel):
    status: str
    version: str
    schema_version: str | None


class TrackOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    path: str
    title: str | None
    artist: str | None
    album: str | None
    date: str | None = None
    kind: Kind
    duration_ms: int | None
    leading_silence_ms: int | None = None
    trailing_silence_ms: int | None = None
    bpm: float | None
    energy: float | None
    key: str | None
    analyzed_at: datetime | None
    missing: bool


class TrackPage(BaseModel):
    items: list[TrackOut]
    total: int
    page: int
    page_size: int


class TrackPatch(BaseModel):
    """User-editable fields only. Computed values (bpm, energy, key, silences, duration)
    are rejected (extra=forbid). Empty artist/album/date clear the tag."""
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(None, max_length=500)
    artist: str | None = Field(None, max_length=500)
    album: str | None = Field(None, max_length=500)
    date: str | None = Field(None, max_length=32)
    kind: Kind | None = None

    @field_validator("title")
    @classmethod
    def _title(cls, v: str | None) -> str:
        if v is None or not v.strip():
            raise ValueError("title cannot be empty")
        return v.strip()

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str | None) -> str:
        if v is None:
            raise ValueError("kind cannot be null")
        return v

    @field_validator("artist", "album")
    @classmethod
    def _text(cls, v: str | None) -> str | None:
        return (v or "").strip() or None

    @field_validator("date")
    @classmethod
    def _date(cls, v: str | None) -> str | None:
        from dj_tango.audio.analyzer import clean_date

        if v is None or not v.strip():
            return None
        cleaned = clean_date(v)
        if cleaned is None or len(v.strip()) > 10:
            raise ValueError("date must be YYYY, YYYY-MM or YYYY-MM-DD")
        return cleaned


class TrackBatchPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(min_length=1, max_length=500)
    changes: TrackPatch


class TagFailure(BaseModel):
    id: str
    reason: str


class TagUpdateReport(BaseModel):
    tracks: list[TrackOut]
    failed: list[TagFailure]


class YearCandidate(BaseModel):
    artist: str
    title: str
    year: int
    score: float
    same_artist: bool = False


class YearSuggestion(BaseModel):
    id: str
    title: str | None
    artist: str | None
    path: str
    candidates: list[YearCandidate]


class YearSuggestionList(BaseModel):
    items: list[YearSuggestion]


class SuggestionDismissBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(min_length=1, max_length=500)


class SuggestionDismissReport(BaseModel):
    dismissed: int


class TrackDeleteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(min_length=1, max_length=500)


class TrackDeleteReport(BaseModel):
    deleted: list[str]
    failed: list[TagFailure]


class AnalyzeAccepted(BaseModel):
    track_id: str
    queued: bool


class TandaIn(BaseModel):
    kind: Kind
    label: str | None = Field(None, max_length=120)
    color: str | None = Field(None, pattern=r"^#[0-9A-Fa-f]{6}$")
    track_ids: list[str] = Field(default_factory=list, max_length=5)
    duration_s: int | None = Field(None, ge=0, le=600)
    locked: bool = False


class TandaOut(BaseModel):
    id: str
    position: int
    kind: Kind
    label: str | None
    color: str | None
    duration_ms: int
    locked: bool
    valid: bool
    track_ids: list[str]


class MilongaCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    venue: str | None = None
    starts_at: datetime | None = None
    language: Language = "fr"
    notes: str | None = None
    tandas: list[TandaIn] = Field(default_factory=list)
    allow_duplicates: bool = False


class MilongaPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(None, min_length=1, max_length=200)
    venue: str | None = None
    starts_at: datetime | None = None
    language: Language | None = None
    notes: str | None = None
    status: Status | None = None
    tandas: list[TandaIn] | None = None
    allow_duplicates: bool = False


class MilongaOut(BaseModel):
    id: str
    name: str
    venue: str | None
    starts_at: datetime | None
    language: str
    notes: str | None
    status: Status
    created_at: datetime
    updated_at: datetime
    total_duration_ms: int
    tandas: list[TandaOut]


class ReorderIn(BaseModel):
    order: list[int] = Field(description="order[i] = current position of the tanda placed at i")


class ExportIn(BaseModel):
    format: Literal["m3u", "json"] = "json"
    path: str | None = Field(None, description="destination file; omitted = inline content")


class ExportOut(BaseModel):
    format: str
    path: str | None
    content: str | None


class ImportIn(BaseModel):
    format: Literal["json", "m3u"] = "json"
    mode: Literal["merge", "replace"] = "merge"
    content: str | None = None
    path: str | None = None
    name: str | None = Field(None, description="name for an imported M3U")
    target_id: str | None = Field(None, description="milonga to merge into / replace")


class ImportReport(BaseModel):
    milonga_id: str
    created: bool
    tandas_imported: int
    missing_tracks: list[str]
    remapped_ids: dict[str, str]


class SettingsPatch(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    reset: list[str] = Field(default_factory=list)


class SettingsOut(BaseModel):
    settings: dict[str, Any]
    rescan_triggered: bool = False


class ScanOut(BaseModel):
    started: bool
    running: bool
    root: str | None


class EventOut(BaseModel):
    id: int
    type: str
    at: str
    data: dict[str, Any]
