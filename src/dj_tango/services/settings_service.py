from __future__ import annotations

from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from dj_tango.config import AppSettings
from dj_tango.db.repositories import SettingsRepository
from dj_tango.domain.rules import ValidationFailed


def _deep_merge(base: dict, patch: dict) -> dict:
    out = dict(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _delete_path(d: dict, dotted: str) -> None:
    parts = dotted.split(".")
    cur = d
    for p in parts[:-1]:
        cur = cur.get(p)
        if not isinstance(cur, dict):
            return
    cur.pop(parts[-1], None)


class SettingsService:
    def __init__(self, session: Session):
        self.repo = SettingsRepository(session)

    def get(self) -> AppSettings:
        try:
            return AppSettings.model_validate(self.repo.load_all())
        except ValidationError:
            # stored value became invalid (e.g. music_root removed): fall back per-key
            data = self.repo.load_all()
            data.pop("music_root", None)
            return AppSettings.model_validate(data)

    def update(self, values: dict[str, Any], reset: list[str]) -> tuple[AppSettings, bool]:
        """Return (new settings, music_root_changed)."""
        old = self.get()
        raw = old.model_dump()
        # keep only explicitly-stored values to avoid freezing defaults
        stored = self.repo.load_all()
        for dotted in reset:
            _delete_path(stored, dotted)
            if "." not in dotted:
                stored.pop(dotted, None)
        merged = _deep_merge(stored, values)
        try:
            new = AppSettings.model_validate(merged)
        except ValidationError as exc:
            raise ValidationFailed(
                "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()),
                "invalid_settings",
            ) from exc
        self.repo.delete([k for k in self.repo.load_all() if k not in merged])
        self.repo.save({k: v for k, v in merged.items()})
        # store the normalised music_root
        if "music_root" in merged and merged["music_root"] is not None:
            self.repo.save({"music_root": new.music_root})
        return new, new.music_root != old.music_root and raw is not None
