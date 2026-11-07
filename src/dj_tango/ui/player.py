"""Player state machine: Idle -> Loading -> Playing -> Paused -> Fading -> Ended/Error."""
from __future__ import annotations

import dataclasses
import time
from dataclasses import dataclass
from enum import Enum

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal


class State(str, Enum):
    IDLE = "idle"
    LOADING = "loading"
    PLAYING = "playing"
    PAUSED = "paused"
    FADING = "fading"
    ENDED = "ended"
    ERROR = "error"


ACTIVE = (State.LOADING, State.PLAYING, State.PAUSED, State.FADING)   # something is being played


MIN_AUDIBLE_MS = 1000   # a "leading silence" that swallows the whole track is ignored


def start_offset(track: dict) -> int:
    """Where to start playing a track: right after its detected leading silence."""
    lead = track.get("leading_silence_ms") or 0
    dur = track.get("duration_ms") or 0
    if lead <= 0 or (dur and lead >= dur - MIN_AUDIBLE_MS):
        return 0
    return int(lead)


def end_trim(track: dict, start_ms: int = 0) -> int:
    """Trailing silence to skip: the track ends where that silence begins."""
    trail = track.get("trailing_silence_ms") or 0
    dur = track.get("duration_ms") or 0
    if trail <= 0:
        return 0
    if dur and dur - trail < start_ms + MIN_AUDIBLE_MS:     # nothing audible would remain
        return 0
    return int(trail)


def item_key(item: "QueueItem"):
    """Identity of a queue entry across two builds of the same milonga."""
    return item.track_id or ("silence", item.kind)


@dataclass
class QueueItem:
    kind: str                       # tango|vals|milonga|cortina
    label: str
    path: str | None = None         # None => timed silence
    silence_s: int = 0
    track_id: str | None = None
    tanda_index: int = 0
    is_tanda_last: bool = False
    title: str = ""
    artist: str = ""
    duration_ms: int = 0
    bpm: float | None = None
    key: str | None = None
    start_ms: int = 0               # leading silence: playback always begins after it
    end_trim_ms: int = 0            # trailing silence: the track ends where it begins
    playable: bool = True           # False: listed, but skipped (file missing from the library)


class QtBackend(QObject):
    """Thin adapter over QMediaPlayer so the controller can be tested with a fake."""
    position = pyqtSignal(int)
    ended = pyqtSignal()
    failed = pyqtSignal(str)
    loaded = pyqtSignal()
    duration = pyqtSignal(int)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer

        self._QMP = QMediaPlayer
        self._out = QAudioOutput(self)
        self._p = QMediaPlayer(self)
        self._p.setAudioOutput(self._out)
        self._p.positionChanged.connect(self.position.emit)
        self._p.durationChanged.connect(self.duration.emit)
        self._p.errorOccurred.connect(lambda _e, msg: self.failed.emit(msg))
        self._p.mediaStatusChanged.connect(self._status)
        self._start_ms = 0
        self._pending_start = False
        self._want_play = False

    def _status(self, st) -> None:
        S = self._QMP.MediaStatus
        if st == S.EndOfMedia:
            self.ended.emit()
        elif st in (S.LoadedMedia, S.BufferedMedia) and self._pending_start:
            self._pending_start = False      # position first, then play: the blank is never heard
            if self._start_ms:
                self._p.setPosition(self._start_ms)
            if self._want_play:
                self._p.play()
            self.loaded.emit()
        elif st == S.LoadedMedia:
            self.loaded.emit()
        elif st == S.InvalidMedia:
            self.failed.emit("invalid media")

    def load(self, path: str, start_ms: int = 0) -> None:
        self._start_ms = max(0, int(start_ms))
        self._pending_start = True
        self._want_play = False
        self._p.setSource(QUrl.fromLocalFile(path))

    def play(self) -> None:
        if self._pending_start:
            self._want_play = True           # wait until the media is loaded and positioned
        else:
            self._p.play()

    def pause(self) -> None:
        self._want_play = False
        self._p.pause()

    def stop(self) -> None:
        self._pending_start = False
        self._want_play = False
        self._p.stop()

    def seek(self, ms: int) -> None:
        self._p.setPosition(max(0, int(ms)))

    def set_volume(self, v: float) -> None:
        self._out.setVolume(max(0.0, min(1.0, v)))


class PlayerController(QObject):
    state_changed = pyqtSignal(object)
    item_changed = pyqtSignal(object)        # QueueItem | None
    progress = pyqtSignal(int, int)          # position_ms, duration_ms
    volume_changed = pyqtSignal(float, bool)  # volume, muted
    error = pyqtSignal(str, object)          # message, QueueItem
    queue_changed = pyqtSignal()             # the queue was loaded or replaced

    FADE_STEP_MS = 100

    def __init__(self, backend, fadeout_s: int = 3, cortina_s: int = 35, track_gap_s: int = 0,
                 parent: QObject | None = None):
        super().__init__(parent)
        self.backend = backend
        self.fadeout_s = fadeout_s
        self.cortina_s = cortina_s
        self.track_gap_s = track_gap_s      # pause between two tracks of a tanda (milonga playback only)
        self.queue: list[QueueItem] = []
        self.index = -1
        self.state = State.IDLE
        self.volume = 0.8
        self.muted = False
        self.duration_ms = 0
        self.position_ms = 0
        self._armed = False
        self.source = "single"              # "single" (one track) or "milonga"
        self.queue_tag: str | None = None   # id of the milonga the queue comes from
        self._detached = False              # current track was dropped by a reload: it plays to its end
        self._orphan: QueueItem | None = None
        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(self.FADE_STEP_MS)
        self._fade_timer.timeout.connect(self._fade_tick)
        self._fade_left = 0
        self._silence_timer = QTimer(self)
        self._silence_timer.setSingleShot(True)
        self._silence_timer.timeout.connect(self.next)
        self._gap_timer = QTimer(self)                      # pause between the tracks of a tanda
        self._gap_timer.setSingleShot(True)
        self._gap_timer.timeout.connect(self._gap_done)
        self._gap_active = False
        self._gap_left_ms: int | None = None                # remaining time while paused inside a gap
        backend.ended.connect(self._on_media_end)
        backend.failed.connect(self._on_failed)
        backend.position.connect(self._on_position)
        backend.duration.connect(self._on_duration)
        self._silence_started = 0.0
        self._silence_tick = QTimer(self)
        self._silence_tick.setInterval(250)
        self._silence_tick.timeout.connect(self._tick_silence)
        self.backend.set_volume(self._effective())

    # -- queue -----------------------------------------------------------------
    def load_queue(self, items: list[QueueItem], source: str = "single", tag: str | None = None) -> None:
        self.queue = list(items)               # swap first: stop() emits signals that read the queue
        self.source, self.queue_tag = source, tag
        self.index = -1
        self.stop()
        self.queue_changed.emit()

    def milonga_mode(self) -> bool:
        """True while a milonga is being played (paused included, stopped / ended excluded)."""
        return self.source == "milonga" and self.state in ACTIVE

    def replace_queue(self, items: list[QueueItem], source: str = "milonga", tag: str | None = None) -> bool:
        """Swap the queue WITHOUT interrupting what is playing.

        If the current track is still in the new queue, playback goes on and the next track will be
        the one that follows it there (returns True). Otherwise the current track plays to its end
        and playback stops after it (returns False). Idle player: simply loads the queue."""
        cur = self.current
        if self.state not in ACTIVE or cur is None:
            self.load_queue(items, source, tag)
            return True
        new = list(items)
        key = item_key(cur)
        # k-th occurrence of this track in the old queue -> k-th one in the new queue
        ordinal = 0 if self._detached else sum(1 for it in self.queue[:max(self.index, 0)] if item_key(it) == key)
        found = [i for i, it in enumerate(new) if item_key(it) == key]
        self.queue, self.source, self.queue_tag = new, source, tag
        if found:
            j = found[min(ordinal, len(found) - 1)]
            # the playing instance keeps its timing: nothing may change under the listener's feet
            new[j] = dataclasses.replace(new[j], start_ms=cur.start_ms, end_trim_ms=cur.end_trim_ms,
                                         silence_s=cur.silence_s)
            self.index, self._detached, self._orphan = j, False, None
        else:
            self._orphan, self._detached = cur, True
            self.index = len(new)                  # nothing follows: playback stops when it ends
        self.queue_changed.emit()
        self.item_changed.emit(self.current)
        return bool(found)

    def play_at(self, idx: int) -> None:
        """Jump to queue entry `idx` (any track of the milonga) and carry on from there."""
        if not 0 <= idx < len(self.queue):
            return
        self._fade_timer.stop()
        self._silence_timer.stop()
        self._silence_tick.stop()
        self.backend.stop()
        self.backend.set_volume(self._effective())
        self._start(idx)

    @property
    def current(self) -> QueueItem | None:
        if self._detached:
            return self._orphan
        return self.queue[self.index] if 0 <= self.index < len(self.queue) else None

    @property
    def upcoming(self) -> QueueItem | None:
        i = self.index + 1
        return self.queue[i] if 0 <= i < len(self.queue) else None

    def _set_state(self, s: State) -> None:
        if s != self.state:
            self.state = s
            self.state_changed.emit(s)

    # -- commands ----------------------------------------------------------------
    def play(self) -> None:
        if self.state == State.PAUSED and self._gap_left_ms is not None:
            self._gap_timer.start(max(0, self._gap_left_ms))      # paused during the pause: carry on with it
            self._gap_left_ms = None
            self._set_state(State.PLAYING)
            return
        if self.state == State.PAUSED:
            self.backend.play()
            self._set_state(State.PLAYING)
            return
        if self.state in (State.PLAYING, State.LOADING, State.FADING):
            return
        if not self.queue:
            return
        if self.state in (State.ENDED, State.ERROR) or self.index < 0 or self.index >= len(self.queue):
            self.index = -1
        self._start(self.index + 1)

    def pause(self) -> None:
        if self.state == State.PLAYING:
            if self._gap_active:
                self._gap_left_ms = self._gap_timer.remainingTime()
                self._gap_timer.stop()
            else:
                self.backend.pause()
            self._set_state(State.PAUSED)

    # -- pause between the tracks of a tanda --------------------------------------------------
    def _gap_applies(self) -> bool:
        """True when the audio file that just ended is followed by something else in the milonga.

        So the pause comes after every track of a tanda (the last one included, before the cortina) and
        after the fade-out of a cortina (before the next tanda). A silent cortina is already a pause."""
        if self.source != "milonga" or self.track_gap_s <= 0 or self._detached:
            return False
        cur = self.current
        has_next = 0 <= self.index + 1 < len(self.queue)
        return bool(cur and has_next and cur.path is not None)

    def _track_finished(self) -> None:
        """A file ended by itself (or its fade-out finished): wait the configured pause, else move on."""
        if self.state in (State.PLAYING, State.FADING) and self._gap_applies():
            self._fade_timer.stop()
            self.backend.stop()
            self.backend.set_volume(self._effective())     # volume back after a fade-out
            self._gap_active, self._gap_left_ms = True, None
            self._set_state(State.PLAYING)                 # not "fading" any more: we are waiting
            self._gap_timer.start(self.track_gap_s * 1000)
        else:
            self.next()

    def _gap_done(self) -> None:
        self._gap_active = False
        self._start(self.index + 1)

    def _cancel_gap(self) -> None:
        self._gap_timer.stop()
        self._gap_active, self._gap_left_ms = False, None

    def stop(self) -> None:
        self._cancel_gap()
        self._fade_timer.stop()
        self._silence_timer.stop()
        self._silence_tick.stop()
        self.backend.stop()
        self.backend.set_volume(self._effective())
        self.index = -1
        self._detached, self._orphan = False, None
        self.position_ms = self.duration_ms = 0
        self.progress.emit(0, 0)
        self._set_state(State.IDLE)
        self.item_changed.emit(None)

    def next(self) -> None:
        self._fade_timer.stop()
        self._silence_timer.stop()
        self._silence_tick.stop()
        self.backend.stop()
        self.backend.set_volume(self._effective())   # restore volume for the next track
        self._start(self.index + 1)

    def previous(self) -> None:
        """Restart the current track, or go back one item when near its start."""
        if self.state in (State.IDLE, State.ENDED, State.ERROR) or self.current is None:
            return
        if self._gap_active:                              # in the pause: replay the track that just ended
            self.backend.stop()
            self._start(self.index)
            return
        start = self.current.start_ms
        if (self.position_ms - start > 3000 or self.index == 0 or self.current.path is None
                or self._detached):
            if self.current.path is not None:
                self.seek(start)         # "restart" = back to the audible start, not the blank
            return
        self._fade_timer.stop()
        self._silence_timer.stop()
        self._silence_tick.stop()
        self.backend.stop()
        self.backend.set_volume(self._effective())
        self._start(self.index - 1)

    def fade_out(self) -> None:
        if self.state != State.PLAYING:
            return
        if self.fadeout_s <= 0:
            self._track_finished()                      # no fade to wait for: cut, then the pause
            return
        self._fade_left = max(1, int(self.fadeout_s * 1000 / self.FADE_STEP_MS))
        self._fade_total = self._fade_left
        self._set_state(State.FADING)
        self._fade_timer.start()

    def _effective(self) -> float:
        return 0.0 if self.muted else self.volume

    def set_volume(self, v: float) -> None:
        self.volume = max(0.0, min(1.0, v))
        if self.volume > 0 and self.muted:
            self.muted = False
        if self.state != State.FADING:
            self.backend.set_volume(self._effective())
        self.volume_changed.emit(self.volume, self.muted)

    def set_muted(self, muted: bool) -> None:
        self.muted = muted
        if self.state != State.FADING:
            self.backend.set_volume(self._effective())
        self.volume_changed.emit(self.volume, self.muted)

    def seek(self, ms: int) -> None:
        """Seek inside the current file (not available for timed silences)."""
        cur = self.current
        if cur is None or cur.path is None or self.state in (State.IDLE, State.ENDED, State.ERROR):
            return
        ms = max(0, min(int(ms), self.end_ms() or self.duration_ms or int(ms)))
        self.backend.seek(ms)
        self.position_ms = ms
        self._emit_progress()

    def end_ms(self, item: QueueItem | None = None) -> int:
        """Position at which the current file stops (0 = play to the natural end)."""
        item = item or self.current
        if item is None or item.path is None or item.end_trim_ms <= 0:
            return 0
        total = self.duration_ms or item.duration_ms
        return max(0, total - item.end_trim_ms) if total else 0

    def _emit_progress(self) -> None:
        # the bar fills up to the audible end, not to the end of the trailing blank
        total = self.end_ms() or self.duration_ms
        self.progress.emit(min(self.position_ms, total) if total else self.position_ms, total)

    # -- internals ------------------------------------------------------------------
    def _start(self, idx: int) -> None:
        self._cancel_gap()
        self._detached, self._orphan = False, None
        while idx < len(self.queue) and not self.queue[idx].playable:
            idx += 1                                  # unavailable files are listed but never played
        if idx >= len(self.queue):
            self.index = len(self.queue)
            self._set_state(State.ENDED)
            self.item_changed.emit(None)
            return
        self.index = idx
        item = self.queue[idx]
        self.duration_ms = item.duration_ms or item.silence_s * 1000
        self.position_ms = item.start_ms if item.path else 0
        self._armed = False
        self.item_changed.emit(item)
        self._emit_progress()
        if item.path is None:                       # timed silence cortina
            self._set_state(State.PLAYING)
            self._silence_started = time.monotonic()
            self._silence_timer.start(max(0, item.silence_s) * 1000)
            self._silence_tick.start()
            return
        self._set_state(State.LOADING)
        self.backend.load(item.path, item.start_ms)
        self.backend.play()
        self._set_state(State.PLAYING)

    def _fade_tick(self) -> None:
        self._fade_left -= 1
        self.backend.set_volume(self._effective() * max(0, self._fade_left) / self._fade_total)
        if self._fade_left <= 0:
            self._fade_timer.stop()
            self._track_finished()                      # faded out: the pause, then what follows

    def _on_media_end(self) -> None:
        if self._gap_active:
            return
        if self.state in (State.PLAYING, State.FADING):
            self._track_finished()

    def _tick_silence(self) -> None:
        if self.state == State.PLAYING and self.current and self.current.path is None:
            ms = int((time.monotonic() - self._silence_started) * 1000)
            self.position_ms = min(ms, self.duration_ms)
            self.progress.emit(self.position_ms, self.duration_ms)

    def _on_duration(self, ms: int) -> None:
        if ms > 0:
            self.duration_ms = ms
            self._emit_progress()

    def _on_position(self, pos: int) -> None:
        if self._gap_active:
            return                          # the stopped player may still report positions: keep the display still
        cur = self.current
        self.position_ms = pos
        self._emit_progress()
        end = self.end_ms()
        if end and cur and self.state in (State.PLAYING, State.FADING):
            if pos < end:
                self._armed = True          # ignore stale positions left over from the previous track
            elif self._armed:
                self._track_finished()      # reached the trailing blank: move on, do not play it
                return
        # a cortina track is faded when it reaches the configured duration
        if (cur and cur.kind == "cortina" and cur.path and self.state == State.PLAYING
                and self.cortina_s > 0 and pos - cur.start_ms >= self.cortina_s * 1000):
            self.fade_out()

    def _on_failed(self, msg: str) -> None:
        cur = self.current
        self._fade_timer.stop()
        self._set_state(State.ERROR)
        self.error.emit(msg, cur)
