"""Write user-editable tags into audio files (mutagen "easy" interface)."""
from __future__ import annotations

import os
from pathlib import Path

# Tags that live in the file. `kind` is library-only and never written to a file.
FILE_FIELDS = ("title", "artist", "album", "date")


class TagWriteError(Exception):
    def __init__(self, reason: str, detail: str = ""):
        super().__init__(detail or reason)
        self.reason = reason


def write_tags(path: Path | str, fields: dict[str, str | None]) -> None:
    """Set (or delete, when the value is empty) the given tags. Raises TagWriteError."""
    import mutagen

    p = Path(path)
    if not p.is_file():
        raise TagWriteError("file_missing")
    if not os.access(p, os.W_OK):
        raise TagWriteError("read_only")
    try:
        f = mutagen.File(str(p), easy=True)
    except Exception as exc:  # noqa: BLE001
        raise TagWriteError("unsupported_format", str(exc)) from exc
    if f is None:
        raise TagWriteError("unsupported_format")
    try:
        if f.tags is None:
            f.add_tags()
        for key, value in fields.items():
            if key not in FILE_FIELDS:
                continue
            if value in (None, ""):
                if key in f.tags:
                    del f.tags[key]
            else:
                f.tags[key] = [value]
        f.save()
    except PermissionError as exc:
        raise TagWriteError("read_only", str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - unsupported container, bad key, I/O...
        raise TagWriteError("write_error", f"{type(exc).__name__}: {exc}") from exc
