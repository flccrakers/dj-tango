import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dj_tango.api.app import create_app
from dj_tango.audio.analyzer import AnalysisFeatures
from dj_tango.bootstrap import build_container

TOKEN = "test-token"


def fake_analyze(path):
    return AnalysisFeatures(duration_ms=180000, bpm=120.0, bpm_confidence=0.8, energy=0.5, key="A",
                            leading_silence_ms=400, trailing_silence_ms=1500)


@pytest.fixture
def container(tmp_path):
    c = build_container(tmp_path / "db" / "t.sqlite", with_logging=False, analyze_fn=fake_analyze)
    yield c
    c.shutdown()


@pytest.fixture
def client(container):
    app = create_app(container, TOKEN)
    with TestClient(app, headers={"X-Session-Token": TOKEN}, raise_server_exceptions=False) as cl:
        yield cl


@pytest.fixture
def music(tmp_path):
    root = tmp_path / "music"
    root.mkdir()
    old = time.time() - 60
    for n in ("a", "b", "c", "d", "e", "f"):
        p = root / f"{n}.mp3"
        p.write_bytes(b"not really audio " + n.encode())
        os.utime(p, (old, old))
    return root


@pytest.fixture
def tracks(container, music):
    res = container.library.scan(music)
    from dj_tango.db.repositories import TrackRepository
    with container.sf() as s:
        rows, _ = TrackRepository(s).search(query=None, kind=None, bpm_min=None, bpm_max=None,
                                            analyzed=None, include_missing=True, page=1,
                                            page_size=100)
        return [t.id for t in rows], res


@pytest.fixture(autouse=True)
def no_real_power_management(monkeypatch):
    """Tests must never inhibit the real screensaver: D-Bus calls answer 'unavailable' unless a test fakes them."""
    from dj_tango.ui.keep_awake import KeepAwake
    monkeypatch.setattr(KeepAwake, "_dbus_call", staticmethod(lambda *a, **k: None))
