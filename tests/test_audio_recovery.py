import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from dj_tango.ui.player import QtBackend


@pytest.fixture
def be(qtbot):
    b = QtBackend()
    b._watchdog.stop()
    sources = []
    b._p.setSource = lambda url: sources.append(url.toLocalFile())      # no real media in tests
    played = []
    b._p.play = lambda: played.append(1)
    b.sources, b.played = sources, played
    yield b
    b._debounce.stop()


def _playing(b, pos=42000):
    b.load("/m/a.mp3", 1000)
    b._pending_start = False
    b.play()
    b._p.position = lambda: pos
    b.sources.clear()
    b.played.clear()


def test_device_change_rebuilds_output_and_resumes_at_same_position(qtbot, be):
    _playing(be)
    old = be._out
    be.set_volume(0.3)
    with qtbot.waitSignal(be.output_rebuilt, timeout=2000):
        be._devices_changed()                                  # burst of events...
        be._devices_changed()                                  # ...one rebuild only
    assert be._out is not old and abs(be._out.volume() - 0.3) < 0.01
    assert be.sources == ["/m/a.mp3"]
    assert be._start_ms == 42000 and be._pending_start and be._want_play


def test_rebuild_while_paused_stays_paused(qtbot, be):
    _playing(be)
    be.pause()
    be._rebuild("test")
    assert be._pending_start and not be._want_play


def test_rebuild_without_media_does_not_reload(be):
    be._rebuild("test")
    assert be.sources == []


def test_first_error_recovers_silently_second_is_reported(qtbot, be):
    _playing(be)
    failures = []
    be.failed.connect(failures.append)
    be._recover_or_fail("Resource error")
    assert failures == [] and be.sources == ["/m/a.mp3"]
    be._recover_or_fail("Resource error")
    assert failures == ["Resource error"] and len(be.sources) == 1


def test_a_new_track_gets_a_new_recovery_attempt(be):
    _playing(be)
    be._recover_or_fail("x")
    be.load("/m/b.mp3")
    assert be._recovered is False
    be.sources.clear()
    be._recover_or_fail("x")
    assert be.sources == ["/m/b.mp3"]


def test_watchdog_rebuilds_when_position_is_frozen(be, monkeypatch):
    _playing(be)
    monkeypatch.setattr(type(be._p), "mediaStatus", lambda self: be._QMP.MediaStatus.BufferedMedia)
    be._last_move -= 10
    be._check_stall()
    assert be.sources == ["/m/a.mp3"]
    be.sources.clear()
    be._last_move -= 10
    be._check_stall()                                          # already recovered once: no loop
    assert be.sources == []


def test_watchdog_ignores_pause_buffering_and_loading(be, monkeypatch):
    _playing(be)
    be._last_move -= 10
    monkeypatch.setattr(type(be._p), "mediaStatus", lambda self: be._QMP.MediaStatus.BufferingMedia)
    be._check_stall()
    assert be.sources == []
    be._last_move -= 10
    be.pause()
    be._check_stall()
    assert be.sources == []


def test_output_failure_is_reported_not_raised(be, monkeypatch):
    _playing(be)
    failures = []
    be.failed.connect(failures.append)
    monkeypatch.setattr(be, "_new_output", lambda: (_ for _ in ()).throw(RuntimeError("no device")))
    old = be._out
    be._rebuild("test")
    assert be._out is old and "no device" in failures[0]
