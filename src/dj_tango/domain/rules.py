"""Pure business rules (no I/O)."""
from __future__ import annotations

from collections.abc import Iterable, Sequence

KINDS = ("tango", "vals", "milonga", "cortina")
MILONGA_STATUSES = ("draft", "ready", "archived")

# (min, max) tracks per tanda kind. A cortina may be silent (0 track + duration).
TANDA_POLICY = {"tango": (1, 5), "vals": (1, 5), "milonga": (1, 5), "cortina": (0, 1)}


class DomainError(Exception):
    status_code = 400
    code = "validation_error"

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code


class ValidationFailed(DomainError):
    status_code = 400


class NotFound(DomainError):
    status_code = 404
    code = "not_found"


class Conflict(DomainError):
    status_code = 409
    code = "conflict"


def check_kind(kind: str) -> str:
    if kind not in KINDS:
        raise ValidationFailed(f"unknown kind: {kind}", "invalid_kind")
    return kind


def check_tanda_size(kind: str, n_tracks: int) -> None:
    lo, hi = TANDA_POLICY[kind]
    if n_tracks > hi:
        raise ValidationFailed(f"a {kind} tanda holds at most {hi} track(s)", "tanda_too_large")


def is_tanda_valid(kind: str, n_tracks: int, duration_ms: int) -> bool:
    lo, hi = TANDA_POLICY[kind]
    if kind == "cortina":
        return (n_tracks == 1) or (n_tracks == 0 and duration_ms > 0)
    return lo <= n_tracks <= hi


def check_permutation(perm: Sequence[int], size: int) -> None:
    """perm[i] = current position of the tanda that must end at position i."""
    if len(perm) != size or sorted(perm) != list(range(size)):
        raise ValidationFailed(
            "permutation must contain each position exactly once", "invalid_permutation"
        )


def find_duplicates(groups: Iterable[Sequence[str]]) -> list[str]:
    seen: set[str] = set()
    dups: list[str] = []
    for group in groups:
        for tid in group:
            if tid in seen and tid not in dups:
                dups.append(tid)
            seen.add(tid)
    return dups


def total_duration_ms(tanda_durations: Sequence[int], n_cortinas: int, fadeout_s: int,
                      n_gaps: int = 0, gap_s: int = 0) -> int:
    """Total incl. cortinas (already in tanda durations), an estimated fadeout per cortina and the
    pause played between the tracks of a tanda (`n_gaps` of `gap_s` seconds)."""
    return sum(tanda_durations) + n_cortinas * fadeout_s * 1000 + n_gaps * gap_s * 1000
