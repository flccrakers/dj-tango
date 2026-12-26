"""Audio analysis primitives (pure functions around librosa/soundfile)."""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path

TARGET_SR = 22050
STABLE_AFTER_S = 2.0
_KEYS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


@dataclass
class AnalysisFeatures:
    duration_ms: int
    bpm: float
    bpm_confidence: float
    energy: float
    key: str
    leading_silence_ms: int = 0
    trailing_silence_ms: int = 0


def is_stable(path: Path | str, now: float | None = None) -> bool:
    """A file modified less than 2 seconds ago is considered still being written."""
    try:
        mtime = Path(path).stat().st_mtime
    except OSError:
        return False
    return ((now if now is not None else time.time()) - mtime) >= STABLE_AFTER_S


def file_fingerprint(path: Path | str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_mono(path: Path | str, target_sr: int = TARGET_SR):
    import librosa

    return librosa.load(str(path), sr=target_sr, mono=True)


def estimate_tempo(samples, sr: int) -> tuple[float, float]:
    """Return (bpm, confidence in 0..1). Heuristic: the estimate is not authoritative."""
    import librosa
    import numpy as np

    if len(samples) < sr:  # < 1 s
        return 0.0, 0.0
    onset = librosa.onset.onset_strength(y=samples, sr=sr)
    tempo, beats = librosa.beat.beat_track(onset_envelope=onset, sr=sr)
    bpm = float(np.atleast_1d(tempo)[0])
    if len(beats) < 2 or onset.max() <= 0:
        return bpm, 0.0
    on_beat = float(np.mean(onset[np.clip(beats, 0, len(onset) - 1)]))
    ratio = on_beat / (float(np.mean(onset)) + 1e-9)
    return bpm, float(min(1.0, max(0.0, (ratio - 1.0) / 2.0)))


def rms_energy(samples) -> float:
    import numpy as np

    if len(samples) == 0:
        return 0.0
    rms = float(np.sqrt(np.mean(np.square(samples))))
    return float(min(1.0, rms / 0.3))


def estimate_key(samples, sr: int) -> str:
    import librosa
    import numpy as np

    if len(samples) < sr // 2:
        return ""
    chroma = librosa.feature.chroma_stft(y=samples, sr=sr).mean(axis=1)
    return _KEYS[int(np.argmax(chroma))]


SILENCE_TOP_DB = 60   # below (peak - 60 dB) counts as silence


def measure_silence(samples, sr: int, top_db: float = SILENCE_TOP_DB) -> tuple[int, int]:
    """Return (leading_ms, trailing_ms) of near-silence around the audible part."""
    import librosa

    n = len(samples)
    if n == 0:
        return 0, 0
    _, (start, end) = librosa.effects.trim(samples, top_db=top_db, frame_length=2048, hop_length=512)
    if end <= start:                      # entirely silent
        return int(n / sr * 1000), 0
    return int(start / sr * 1000), int((n - end) / sr * 1000)


def analyze_file(path: Path | str) -> AnalysisFeatures:
    samples, sr = load_mono(path)
    bpm, conf = estimate_tempo(samples, sr)
    lead, trail = measure_silence(samples, sr)
    return AnalysisFeatures(
        duration_ms=int(len(samples) / sr * 1000),
        bpm=round(bpm, 2),
        bpm_confidence=round(conf, 3),
        energy=round(rms_energy(samples), 4),
        key=estimate_key(samples, sr),
        leading_silence_ms=lead,
        trailing_silence_ms=trail,
    )


def has_valid_date(raw: str | None) -> bool:
    """False for an empty date or a placeholder such as 0000 / 0000-00-00."""
    import re

    m = re.match(r"^\s*(\d{4})", raw or "")
    return bool(m) and int(m.group(1)) >= 1000


def clean_date(raw: str | None) -> str | None:
    """Keep what the tag holds (year, YYYY-MM or YYYY-MM-DD); drop time parts and junk."""
    import re

    if not raw:
        return None
    m = re.match(r"^\s*(\d{4})(?:[-/.](\d{1,2})(?:[-/.](\d{1,2}))?)?", raw)
    if not m:
        return None
    if int(m.group(1)) < 1000:
        return None
    parts = [m.group(1)] + [f"{int(g):02d}" for g in m.groups()[1:] if g]
    return "-".join(parts)


def read_tags(path: Path | str) -> dict:
    """Tags + duration via mutagen. Never raises: unreadable files yield an empty dict."""
    try:
        import mutagen

        f = mutagen.File(str(path), easy=True)
    except Exception:  # noqa: BLE001
        return {}
    if f is None:
        return {}

    def first(name: str) -> str | None:
        v = (f.tags or {}).get(name)
        return str(v[0]) if v else None

    out = {"title": first("title"), "artist": first("artist"), "album": first("album"),
           "genre": first("genre"), "date": clean_date(first("date") or first("originaldate"))}
    length = getattr(getattr(f, "info", None), "length", None)
    if length:
        out["duration_ms"] = int(length * 1000)
    return out


def guess_kind(tags: dict) -> str:
    genre = (tags.get("genre") or "").lower()
    if "cortina" in genre:
        return "cortina"
    if "vals" in genre or "waltz" in genre:
        return "vals"
    if "milonga" in genre:
        return "milonga"
    return "tango"
