import os
import time

from dj_tango.audio.analyzer import is_stable
from dj_tango.services.library_service import is_audio_file, validate_inside_root
import pytest
from helpers import make_wav, tag_files
from dj_tango.domain.rules import ValidationFailed


def test_filters():
    assert is_audio_file("a.mp3") and not is_audio_file(".a.mp3") and not is_audio_file("a.tmp")


def test_stability(tmp_path):
    p = tmp_path / "f.mp3"
    p.write_bytes(b"x")
    assert not is_stable(p)
    old = time.time() - 10
    os.utime(p, (old, old))
    assert is_stable(p)


def test_path_validation(tmp_path):
    (tmp_path / "r").mkdir()
    (tmp_path / "out").mkdir()
    (tmp_path / "r" / "link").symlink_to(tmp_path / "out")
    with pytest.raises(ValidationFailed):
        validate_inside_root(tmp_path / "r" / "link" / "x.mp3", tmp_path / "r")


def test_missing_and_purge(container, music):
    container.library.scan(music)
    (music / "a.mp3").unlink()
    res = container.library.scan(music)
    assert res["missing"] == 1
    assert container.library.purge_missing() == 1


def test_watcher_debounce(container, music):
    from dj_tango.watcher.library_watcher import LibraryWatcher
    got = []
    w = LibraryWatcher(container.library, got.append, debounce_ms=100)
    w.enqueue(str(music / "a.mp3"), "upsert")
    assert w.process_due() == 0  # too early
    assert w.process_due(time.monotonic() + 1) == 1 and len(got) == 1
    w.enqueue(str(music / "ignored.tmp"), "upsert")
    assert not w._queue


def test_clean_date():
    from dj_tango.audio.analyzer import clean_date
    assert clean_date("1952") == "1952"
    assert clean_date("1952-03-07T10:00:00") == "1952-03-07"
    assert clean_date("1952-3") == "1952-03"
    assert clean_date("1952/03/07") == "1952-03-07"
    assert clean_date("n/a") is None and clean_date(None) is None and clean_date("") is None


def test_measure_silence_real_audio(tmp_path):
    from dj_tango.audio.analyzer import analyze_file
    p = tmp_path / "s.wav"
    make_wav(p, 1.0, 3.0, 2.0)
    f = analyze_file(p)
    assert abs(f.leading_silence_ms - 1000) < 150
    assert abs(f.trailing_silence_ms - 2000) < 150
    q = tmp_path / "n.wav"
    make_wav(q, 0, 3.0, 0)
    g = analyze_file(q)
    assert g.leading_silence_ms < 100 and g.trailing_silence_ms < 100


def test_read_date_from_mp3_and_ogg(tmp_path):
    from dj_tango.audio.analyzer import read_tags
    for ext, p in tag_files(tmp_path).items():
        tags = read_tags(p)
        assert tags["title"] == "Poema", ext
        assert tags["date"] and tags["date"].startswith("1938"), (ext, tags)


def test_date_and_silence_end_to_end(container, tmp_path):
    import json
    from dj_tango.audio.analyzer import analyze_file
    from dj_tango.db.repositories import TrackRepository
    from dj_tango.services.analysis_service import AnalysisService
    files = tag_files(tmp_path)
    root = tmp_path / "lib"
    root.mkdir()
    for ext, p in files.items():
        (root / p.name).write_bytes(p.read_bytes())
        os.utime(root / p.name, (time.time() - 30,) * 2)
    res = container.library.scan(root)
    svc = AnalysisService(container.sf, container.events, 1, analyze_file)
    for tid in res["to_analyze"]:
        assert svc.run(tid) == "done"
    with container.sf() as s:
        rows, _ = TrackRepository(s).search(query=None, kind=None, bpm_min=None, bpm_max=None,
                                            analyzed=True, include_missing=False, page=1, page_size=10)
    assert len(rows) == 2
    for t in rows:
        assert t.date.startswith("1938")
        assert t.leading_silence_ms is not None and t.trailing_silence_ms is not None
    svc.shutdown()


def test_migration_0002_keeps_existing_rows(tmp_path):
    from sqlalchemy import create_engine, text
    from alembic import command
    from dj_tango.db import migrate
    p = tmp_path / "old.sqlite"
    command.upgrade(migrate._config(p), "0001")
    eng = create_engine(f"sqlite:///{p}")
    with eng.begin() as c:
        c.execute(text("insert into tracks(id,path,kind,missing,meta_json,created_at) "
                       "values('x','/a.mp3','tango',0,'{}','2020-01-01')"))
    eng.dispose()
    assert migrate.upgrade(p) == "0002"
    eng = create_engine(f"sqlite:///{p}")
    with eng.connect() as c:
        row = c.execute(text("select path,date,leading_silence_ms from tracks")).one()
    assert tuple(row) == ("/a.mp3", None, None)
    assert p.with_suffix(".sqlite.bak").exists()
