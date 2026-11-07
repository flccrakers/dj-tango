import os
import stat
import time

import pytest
from helpers import tag_files

from dj_tango.audio.analyzer import read_tags


@pytest.fixture
def real(container, tmp_path):
    """A library with one real MP3 and one real OGG, scanned and analysed."""
    files = tag_files(tmp_path)
    root = tmp_path / "lib"
    root.mkdir()
    for p in files.values():
        (root / p.name).write_bytes(p.read_bytes())
        os.utime(root / p.name, (time.time() - 30,) * 2)
    res = container.library.scan(root)
    for tid in res["to_analyze"]:
        container.analysis.run(tid)
    from dj_tango.db.repositories import TrackRepository
    with container.sf() as s:
        rows, _ = TrackRepository(s).search(query=None, kind=None, bpm_min=None, bpm_max=None,
                                            analyzed=None, include_missing=False, page=1,
                                            page_size=10)
        return {os.path.splitext(t.path)[1][1:]: (t.id, t.path) for t in rows}


def test_single_edit_writes_file_and_library(client, real):
    for ext, (tid, path) in real.items():
        r = client.patch(f"/api/v1/tracks/{tid}", json={
            "title": "La Cumparsita", "artist": "Juan D'Arienzo", "album": "Edición", "date": "1951-06"})
        assert r.status_code == 200, (ext, r.text)
        d = r.json()["data"]
        assert (d["title"], d["artist"], d["album"], d["date"]) == (
            "La Cumparsita", "Juan D'Arienzo", "Edición", "1951-06")
        tags = read_tags(path)                       # really written in the file
        assert tags["title"] == "La Cumparsita" and tags["artist"] == "Juan D'Arienzo"
        assert tags["date"] == "1951-06"


def test_computed_values_untouched_and_analysis_kept(client, container, real):
    tid, path = real["mp3"]
    before = client.get(f"/api/v1/tracks/{tid}").json()["data"]
    assert before["bpm"] is not None
    client.patch(f"/api/v1/tracks/{tid}", json={"artist": "Otro"})
    after = client.get(f"/api/v1/tracks/{tid}").json()["data"]
    for k in ("bpm", "energy", "key", "duration_ms", "leading_silence_ms",
              "trailing_silence_ms", "analyzed_at"):
        assert after[k] == before[k], k
    # file touched by us -> the analysis is considered up to date, not replayed
    assert container.analysis.run(tid) == "skipped"
    # computed fields cannot be set through the API
    for bad in ({"bpm": 100}, {"energy": 1}, {"key": "C"}, {"leading_silence_ms": 5},
                {"duration_ms": 1}, {"path": "/x"}):
        assert client.patch(f"/api/v1/tracks/{tid}", json=bad).status_code == 422, bad


def test_clear_and_validation(client, real):
    tid, path = real["ogg"]
    r = client.patch(f"/api/v1/tracks/{tid}", json={"artist": "X", "date": "1940"})
    assert r.json()["data"]["artist"] == "X"
    r = client.patch(f"/api/v1/tracks/{tid}", json={"artist": "", "date": ""})
    d = r.json()["data"]
    assert d["artist"] is None and d["date"] is None
    tags = read_tags(path)
    assert not tags.get("artist") and not tags.get("date")
    for bad in ({"title": ""}, {"title": "   "}, {"date": "hier"}, {"date": "1940-13-45 10:00"},
                {"kind": "polka"}, {"kind": None}, {"title": None}):
        assert client.patch(f"/api/v1/tracks/{tid}", json=bad).status_code == 422, bad
    assert client.patch(f"/api/v1/tracks/{tid}", json={}).status_code == 400
    assert client.patch("/api/v1/tracks/nope", json={"artist": "a"}).status_code == 404


def test_kind_is_library_only(client, real):
    tid, path = real["mp3"]
    before = read_tags(path)
    r = client.patch(f"/api/v1/tracks/{tid}", json={"kind": "vals"})
    assert r.status_code == 200 and r.json()["data"]["kind"] == "vals"
    assert read_tags(path)["title"] == before["title"]


def test_batch_edit(client, real):
    ids = [v[0] for v in real.values()]
    r = client.patch("/api/v1/tracks", json={"ids": ids, "changes": {
        "artist": "Francisco Canaro", "album": "Colección", "date": "1936", "kind": "milonga"}})
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert not d["failed"] and {t["artist"] for t in d["tracks"]} == {"Francisco Canaro"}
    assert {t["kind"] for t in d["tracks"]} == {"milonga"}
    for _, path in real.values():
        assert read_tags(path)["artist"] == "Francisco Canaro"
    # a batch must not rename every track with the same title
    assert client.patch("/api/v1/tracks", json={"ids": ids, "changes": {"title": "Same"}}).status_code == 400
    assert client.patch("/api/v1/tracks", json={"ids": [], "changes": {"artist": "x"}}).status_code == 422


def test_partial_failure_does_not_block_others(client, real):
    (id_a, path_a), (id_b, path_b) = real["mp3"], real["ogg"]
    os.chmod(path_a, stat.S_IRUSR)                    # read-only file
    try:
        r = client.patch("/api/v1/tracks", json={"ids": [id_a, id_b, "ghost"],
                                                 "changes": {"artist": "Tanturi"}})
        d = r.json()["data"]
        assert r.status_code == 200
        assert [t["id"] for t in d["tracks"]] == [id_b]
        assert {(f["id"], f["reason"]) for f in d["failed"]} == {(id_a, "read_only"), ("ghost", "not_found")}
        # the failed one is untouched everywhere (file and library)
        assert client.get(f"/api/v1/tracks/{id_a}").json()["data"]["artist"] != "Tanturi"
        assert read_tags(path_a).get("artist") != "Tanturi"
        assert read_tags(path_b)["artist"] == "Tanturi"
        # single route reports the failure as a conflict
        r = client.patch(f"/api/v1/tracks/{id_a}", json={"artist": "Tanturi"})
        assert r.status_code == 409 and r.json()["code"] == "read_only"
    finally:
        os.chmod(path_a, stat.S_IRUSR | stat.S_IWUSR)


def test_missing_file_and_outside_root(client, container, real, tmp_path):
    tid, path = real["mp3"]
    os.unlink(path)
    container.library.mark_missing(path)
    r = client.patch(f"/api/v1/tracks/{tid}", json={"artist": "x"})
    assert r.status_code == 409 and r.json()["code"] == "file_missing"
    # library-only field still editable when the file is gone
    assert client.patch(f"/api/v1/tracks/{tid}", json={"kind": "vals"}).status_code == 200
    tid2, path2 = real["ogg"]
    other = tmp_path / "elsewhere"
    other.mkdir()
    client.patch("/api/v1/settings", json={"values": {"music_root": str(other)}})
    r = client.patch(f"/api/v1/tracks/{tid2}", json={"artist": "x"})
    assert r.status_code == 409 and r.json()["code"] == "path_outside_root"


def test_unsupported_format_reported(client, container, music):
    res = container.library.scan(music)               # fake "mp3" files hold no audio
    tid = res["to_analyze"][0]
    r = client.patch(f"/api/v1/tracks/{tid}", json={"artist": "x"})
    assert r.status_code == 409 and r.json()["code"] == "unsupported_format"
    assert client.get(f"/api/v1/tracks/{tid}").json()["data"]["artist"] is None


def test_audit_trail(client, container, real):
    from sqlalchemy import select

    from dj_tango.db.models import AuditEvent
    tid, _ = real["mp3"]
    client.patch(f"/api/v1/tracks/{tid}", json={"artist": "a", "date": "1950"})
    with container.sf() as s:
        ev = s.scalars(select(AuditEvent).where(AuditEvent.action == "track.tags")).one()
    assert ev.entity_id == tid and "artist" in ev.detail_json and "date" in ev.detail_json
