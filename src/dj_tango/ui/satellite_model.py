"""What the satellite shows, computed from the player queue (no Qt widget in here)."""
from __future__ import annotations

from dataclasses import dataclass, field

from dj_tango.ui.player import ACTIVE, PlayerController, QueueItem, State

DASH = "\u2014"


@dataclass
class SatelliteInfo:
    active: bool = False                  # something is playing (or paused)
    paused: bool = False
    artist: str = ""
    title: str = ""
    kind: str = ""                        # tango | vals | milonga | cortina ("" = single track)
    remaining_ms: int | None = None       # time left on the current track (audible part)
    progress: float | None = None         # 0..1 share of the audible part already played
    in_tanda: bool = False                # the track belongs to a tanda of a milonga
    tanda_pos: int = 0                    # 1-based position of the track inside its tanda
    tanda_size: int = 0
    tracks_left: int = 0                  # tracks still to come in the current tanda (after this one)
    next_kind: str = ""                   # type of the next tanda ("" = none)
    next_artists: list[str] = field(default_factory=list)
    milonga_name: str = ""


def _unique(names: list[str]) -> list[str]:
    seen, out = set(), []
    for n in names:
        key = n.casefold()
        if n and key not in seen:
            seen.add(key)
            out.append(n)
    return out


def tanda_span(queue: list[QueueItem], idx: int) -> tuple[int, int]:
    """[start, end) of the tanda the queue entry `idx` belongs to."""
    ti = queue[idx].tanda_index
    start = idx
    while start > 0 and queue[start - 1].tanda_index == ti:
        start -= 1
    end = idx + 1
    while end < len(queue) and queue[end].tanda_index == ti:
        end += 1
    return start, end


def compute(ctl: PlayerController, milonga_name: str = "") -> SatelliteInfo:
    cur = ctl.current
    if cur is None or ctl.state not in ACTIVE:
        return SatelliteInfo(milonga_name=milonga_name)
    info = SatelliteInfo(active=True, paused=ctl.state == State.PAUSED, milonga_name=milonga_name)
    info.artist, info.title = cur.artist or "", cur.title or (cur.label if cur.path else "")
    if cur.path is None:                                   # silent cortina
        info.title = info.title or ""
    info.kind = cur.kind
    end = ctl.end_ms(cur) or ctl.duration_ms or cur.duration_ms
    if cur.path is None:
        end = ctl.duration_ms or cur.silence_s * 1000
    if end:
        info.remaining_ms = max(0, end - ctl.position_ms)
        begin = cur.start_ms if cur.path else 0
        if end > begin:
            info.progress = min(1.0, max(0.0, (ctl.position_ms - begin) / (end - begin)))

    if ctl.source != "milonga" or ctl._detached or not 0 <= ctl.index < len(ctl.queue):
        return info                                        # single track: no tanda information
    q = ctl.queue
    start, stop = tanda_span(q, ctl.index)
    info.in_tanda = True
    info.tanda_size = stop - start
    info.tanda_pos = ctl.index - start + 1
    info.tracks_left = stop - ctl.index - 1
    # next tanda to announce = the first one after this that is not a cortina (cortinas are never announced)
    nxt = stop
    while nxt < len(q) and q[nxt].kind == "cortina":
        nxt = tanda_span(q, nxt)[1]
    if nxt < len(q):
        ns, ne = tanda_span(q, nxt)
        info.next_kind = q[nxt].kind
        info.next_artists = _unique([it.artist for it in q[ns:ne] if it.path])
    return info


def fmt_remaining(ms: int | None) -> str:
    if ms is None:
        return DASH
    s = (ms + 999) // 1000                                 # round up: never show 0:00 while it still plays
    return f"{s // 60}:{s % 60:02d}"
