import json

import httpx
import pytest

from dj_tango.audio import discogs
from dj_tango.db.models import Track
from dj_tango.db.repositories import TrackRepository


@pytest.fixture(autouse=True)
def no_throttle(monkeypatch):
    monkeypatch.setattr(discogs, "MIN_INTERVAL_S", 0)
    yield


def client_for(payload, status=200, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=payload)
    return httpx.Client(transport=httpx.MockTransport(handler))


# -- Discogs lookup ------------------------------------------------------------------
def test_find_year_takes_earliest_valid_year():
    seen = []
    cl = client_for({"results": [{"year": "1952"}, {"year": "1938"}, {"year": "abc"}, {}, {"year": "1200"}]},
                    seen=seen)
    assert discogs.find_year("Di Sarli", "Poema", "tok", client=cl) == 1938
    req = seen[0]
    assert req.headers["Authorization"] == "Discogs token=tok"
    assert req.url.params["artist"] == "Di Sarli" and req.url.params["track"] == "Poema"


def test_find_year_none_when_unknown_or_missing_input():
    assert discogs.find_year("A", "B", "tok", client=client_for({"results": []})) is None
    assert discogs.find_year("", "B", "tok", client=client_for({"results": [{"year": "1940"}]})) is None
    assert discogs.find_year("A", "B", "", client=client_for({"results": [{"year": "1940"}]})) is None


@pytest.mark.parametrize("status", [401, 429, 500])
def test_find_year_errors(status):
    with pytest.raises(discogs.DiscogsError):
        discogs.find_year("A", "B", "tok", client=client_for({}, status))


# -- analysis integration ------------------------------------------------------------
def _setup(container, tracks, *, date=None, artist="Di Sarli", token="tok", year=1938, calls=None):
    ids, _ = tracks
    with container.sf() as s, s.begin():
        t = TrackRepository(s).get(ids[0])
        t.date, t.artist, t.title = date, artist, "Poema"
    calls = calls if calls is not None else []

    def fake_year(a, ti, k):
        calls.append((a, ti, k))
        return year

    container.analysis._token = lambda: token
    container.analysis._year = fake_year
    return ids[0], calls


def _date(container, tid):
    with container.sf() as s:
        return TrackRepository(s).get(tid).date


def test_analysis_fills_missing_year(container, tracks):
    tid, calls = _setup(container, tracks)
    assert container.analysis.run(tid) == "done"
    assert _date(container, tid) == "1938" and calls == [("Di Sarli", "Poema", "tok")]


def test_analysis_keeps_existing_date(container, tracks):
    tid, calls = _setup(container, tracks, date="1940-05-01")
    container.analysis.run(tid)
    assert _date(container, tid) == "1940-05-01" and calls == []


def test_analysis_without_token_or_artist(container, tracks):
    tid, calls = _setup(container, tracks, token="")
    assert container.analysis.run(tid) == "done"
    assert _date(container, tid) is None and calls == []
    tid, calls = _setup(container, tracks, artist=None)
    container.analysis.run(tid, force=True)
    assert calls == []


def test_analysis_survives_discogs_failure(container, tracks):
    tid, _ = _setup(container, tracks)

    def boom(*a):
        raise discogs.DiscogsError("http_500")

    container.analysis._year = boom
    assert container.analysis.run(tid) == "done"
    assert _date(container, tid) is None
    with container.sf() as s:
        assert "discogs_checked" not in (TrackRepository(s).get(tid).meta_json or "")


def test_unknown_year_is_not_asked_again_unless_forced(container, tracks):
    tid, calls = _setup(container, tracks, year=None)
    container.analysis.run(tid)
    container.analysis.run(tid, force=True)
    assert len(calls) == 2
    container.analysis.run(tid, force=True)
    with container.sf() as s:
        assert json.loads(TrackRepository(s).get(tid).meta_json)["discogs_checked"] is True
    # not forced: skipped before any lookup
    with container.sf() as s, s.begin():
        TrackRepository(s).get(tid).analyzed_at = None
    n = len(calls)
    container.analysis.run(tid)
    assert len(calls) == n


def test_discogs_token_setting(client):
    assert client.get("/api/v1/settings").json()["data"]["settings"]["discogs"]["token"] == ""
    r = client.patch("/api/v1/settings", json={"values": {"discogs": {"token": "abc"}}})
    assert r.json()["data"]["settings"]["discogs"]["token"] == "abc"
    r = client.patch("/api/v1/settings", json={"reset": ["discogs"]})
    assert r.json()["data"]["settings"]["discogs"]["token"] == ""
    assert client.patch("/api/v1/settings", json={"values": {"discogs": {"x": 1}}}).status_code == 400


# -- deletion ------------------------------------------------------------------------
def _use_root(client, music):
    client.patch("/api/v1/settings", json={"values": {"music_root": str(music)}})


def test_delete_removes_file_and_row_and_tanda_entry(client, container, music, tracks):
    ids, _ = tracks
    _use_root(client, music)
    container.start_scan  # root now stored; scan already done by fixture
    with container.sf() as s:
        path = TrackRepository(s).get(ids[0]).path
    m = client.post("/api/v1/milongas", json={"name": "M"}).json()["data"]
    from dj_tango.db.models import Tanda, TandaTrack
    with container.sf() as s, s.begin():
        s.add(Tanda(milonga_id=m["id"], position=0, kind="tango"))
    with container.sf() as s, s.begin():
        tanda = s.query(Tanda).one()
        s.add_all([TandaTrack(tanda_id=tanda.id, track_id=ids[0], position=0),
                   TandaTrack(tanda_id=tanda.id, track_id=ids[1], position=1)])
    r = client.post("/api/v1/tracks/delete", json={"ids": [ids[0]]})
    assert r.status_code == 200 and r.json()["data"] == {"deleted": [ids[0]], "failed": []}
    import os
    assert not os.path.exists(path)
    with container.sf() as s:
        assert s.get(Track, ids[0]) is None and s.get(Track, ids[1]) is not None
        left = s.query(TandaTrack).one()
        assert left.track_id == ids[1] and left.position == 0


def test_delete_unknown_and_outside_root(client, container, music, tracks, tmp_path):
    ids, _ = tracks
    _use_root(client, music)
    outside = tmp_path / "outside.mp3"
    outside.write_bytes(b"x")
    with container.sf() as s, s.begin():
        TrackRepository(s).get(ids[0]).path = str(outside)
    r = client.post("/api/v1/tracks/delete", json={"ids": [ids[0], "nope"]}).json()["data"]
    assert r["deleted"] == []
    assert {f["reason"] for f in r["failed"]} == {"path_outside_root", "not_found"}
    assert outside.exists()
    with container.sf() as s:
        assert s.get(Track, ids[0]) is not None


def test_delete_without_music_root_is_refused(client, container, music, tracks):
    ids, _ = tracks
    r = client.post("/api/v1/tracks/delete", json={"ids": [ids[0]]}).json()["data"]
    assert r["deleted"] == [] and r["failed"][0]["reason"] == "path_outside_root"


def test_delete_already_missing_file_still_cleans_db(client, container, music, tracks):
    ids, _ = tracks
    _use_root(client, music)
    with container.sf() as s:
        path = TrackRepository(s).get(ids[0]).path
    import os
    os.remove(path)
    r = client.post("/api/v1/tracks/delete", json={"ids": [ids[0]]}).json()["data"]
    assert r["deleted"] == [ids[0]]


def test_delete_validates_body(client):
    assert client.post("/api/v1/tracks/delete", json={"ids": []}).status_code == 422


# -- placeholder dates / forced analysis ----------------------------------------------
@pytest.mark.parametrize("old", ["", "0000", "0000-00-00", "  ", None])
def test_placeholder_date_is_replaced(container, tracks, old):
    tid, calls = _setup(container, tracks, date=old)
    container.analysis.run(tid)
    assert _date(container, tid) == "1938" and len(calls) == 1


def test_forced_analysis_asks_again_even_if_already_checked(container, tracks):
    tid, calls = _setup(container, tracks, date="0000", year=None)
    container.analysis.run(tid)
    container.analysis._year = lambda a, t, k: 1941
    container.analysis.run(tid, force=True)
    assert _date(container, tid) == "1941"


def test_forced_analysis_without_token_reports_it(container, tracks):
    tid, _ = _setup(container, tracks, token="")
    assert container.analysis.run(tid, force=True) == "done"
    ev = [e for e in container.events.since(0) if e["type"] == "analysis.discogs_failed"]
    assert ev and ev[-1]["data"]["reason"] == "no_token"


def test_find_year_falls_back_to_free_text_search():
    calls = []

    def handler(request):
        calls.append(dict(request.url.params))
        ok = "q" in request.url.params
        res = [{"year": "1945", "title": "Di Sarli - Poema"}] if ok else []
        return httpx.Response(200, json={"results": res})

    cl = httpx.Client(transport=httpx.MockTransport(handler))
    assert discogs.find_year("Di Sarli", "Poema", "tok", client=cl) == 1945
    assert "track" in calls[0] and "q" in calls[-1]


def test_has_valid_date_and_clean_date():
    from dj_tango.audio.analyzer import clean_date, has_valid_date
    assert not any(has_valid_date(x) for x in (None, "", "0000", "0000-00-00", "abc"))
    assert has_valid_date("1938") and has_valid_date("1938-05-02")
    assert clean_date("0000") is None and clean_date("1938/5") == "1938-05"
