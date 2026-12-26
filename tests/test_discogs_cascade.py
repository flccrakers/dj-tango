import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json

import httpx
import pytest

from dj_tango.audio import discogs
from dj_tango.db.models import Track
from dj_tango.db.repositories import TrackRepository


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(discogs, "MIN_INTERVAL_S", 0)
    yield


def mock(handler):
    calls = []

    def h(request):
        p = dict(request.url.params)
        calls.append(p)
        return httpx.Response(200, json={"results": handler(p)})

    return httpx.Client(transport=httpx.MockTransport(h)), calls


# -- normalisation -------------------------------------------------------------------
@pytest.mark.parametrize("raw,want", [
    ("01. Poema (Remasterizado)", "poema"), ("La Cumparsita [Tango] - 1938", "la cumparsita"),
    ("02 - Bahía Blanca", "bahia blanca"), ("Milonga   sentimental", "milonga sentimental"),
    ("Poema Remasterizado", "poema")])
def test_normalize_title(raw, want):
    assert discogs.normalize_title(raw) == want


@pytest.mark.parametrize("raw,key", [
    ("Carlos Di Sarli y su Orquesta Típica", "sarli"), ("Di Sarli, Carlos", "sarli"),
    ("Orquesta Osvaldo Pugliese", "pugliese"), ("Juan D'Arienzo / Héctor Mauré", "arienzo"),
    ("Francisco Canaro", "canaro")])
def test_artist_key(raw, key):
    assert discogs.artist_key(raw) == key


def test_distinctive_word_skips_stop_words():
    assert discogs.distinctive_word("El día que me quieras") == "quieras"
    assert discogs.distinctive_word("La") == ""


def test_similarity():
    assert discogs.similarity("Poema", "poema (remasterizado)") == 1.0
    assert discogs.similarity("Poema", "Xyz") < 0.6


# -- cascade -------------------------------------------------------------------------
def test_step_1_stops_the_cascade():
    cl, calls = mock(lambda p: [{"year": "1938", "title": "Di Sarli - Poema"}])
    r = discogs.find_year_detailed("Carlos Di Sarli", "Poema", "t", client=cl)
    assert (r.year, r.step, r.requests, len(calls)) == (1938, 1, 1, 1) and r.suggestions == []


def test_normalised_second_attempt_finds_what_the_raw_tags_miss():
    def handler(p):
        return [{"year": "1940", "title": "Pugliese - Recuerdo"}] if p.get("track") == "recuerdo" else []
    cl, calls = mock(handler)
    r = discogs.find_year_detailed("Orquesta Osvaldo Pugliese", "01. Recuerdo (Remasterizado)", "t", client=cl)
    assert r.year == 1940 and r.step == 2 and calls[1]["artist"] == "osvaldo pugliese"


def test_free_text_step_requires_the_artist_in_the_result():
    def handler(p):
        if "q" in p:
            return [{"year": "1999", "title": "Someone Else - Recuerdo"},
                    {"year": "1941", "title": "Osvaldo Pugliese - Recuerdo"}]
        return []
    cl, _ = mock(handler)
    r = discogs.find_year_detailed("Osvaldo Pugliese", "Recuerdo", "t", client=cl)
    assert r.year == 1941 and r.step == 3


def test_other_orchestra_becomes_a_suggestion_not_a_year():
    def handler(p):
        if "artist" in p:
            return []
        return [{"year": "1927", "title": "Francisco Canaro - Poema"},
                {"year": "1938", "title": "Carlos Di Sarli - Poema"},
                {"year": "1950", "title": "Nobody - Totally different"}]
    cl, calls = mock(handler)
    r = discogs.find_year_detailed("Juan D'Arienzo", "Poema", "t", client=cl)
    assert r.year is None and r.step >= 4 and len(calls) <= discogs.MAX_REQUESTS
    names = [(s["artist"], s["year"]) for s in r.suggestions]
    assert ("Francisco Canaro", 1927) in names and ("Carlos Di Sarli", 1938) in names
    assert all(s["score"] >= discogs.MIN_SCORE for s in r.suggestions)
    assert all(s["title"] != "Totally different" for s in r.suggestions)


def test_close_title_is_suggested_through_the_distinctive_word():
    def handler(p):
        if p.get("q") == "cumparsita":
            return [{"year": "1916", "title": "Canaro - La Cumparsita"}]
        return []
    cl, calls = mock(handler)
    r = discogs.find_year_detailed("Canaro", "La Cumparsita Tango Orquesta Remix", "t", client=cl)
    assert any(s["year"] == 1916 for s in r.suggestions)
    assert len(calls) <= discogs.MAX_REQUESTS


def test_nothing_found_costs_at_most_six_requests():
    cl, calls = mock(lambda p: [])
    r = discogs.find_year_detailed("Zzz Qqq", "Wwww Eeee Rrrr", "t", client=cl)
    assert r.year is None and r.suggestions == [] and r.step == 0
    assert len(calls) <= discogs.MAX_REQUESTS


def test_suggestions_are_deduplicated_and_limited():
    res = [{"year": str(1930 + i), "title": f"Orq {i} - Poema"} for i in range(20)] \
        + [{"year": "1925", "title": "Orq 3 - Poema"}]
    cl, _ = mock(lambda p: [] if "artist" in p else res)
    r = discogs.find_year_detailed("X", "Poema", "t", client=cl)
    assert len(r.suggestions) == discogs.MAX_SUGGESTIONS
    assert len({(s["artist"], s["title"]) for s in r.suggestions}) == len(r.suggestions)
    assert next(s for s in r.suggestions if s["artist"] == "Orq 3")["year"] == 1925


def test_no_cache_between_lookups():
    cl, calls = mock(lambda p: [{"year": "1938", "title": "Di Sarli - Poema"}])
    discogs.find_year_detailed("Carlos Di Sarli", "Poema", "t", client=cl)
    discogs.find_year_detailed("Carlos Di Sarli", "Poema", "t", client=cl)
    assert len(calls) == 2


def test_errors_are_raised():
    def h(request):
        return httpx.Response(500, json={})
    cl = httpx.Client(transport=httpx.MockTransport(h))
    for _ in range(2):
        with pytest.raises(discogs.DiscogsError):
            discogs.find_year_detailed("A B", "C D", "t", client=cl)


# -- analysis + API ------------------------------------------------------------------
def _prep(container, tracks, year_fn):
    ids, _ = tracks
    with container.sf() as s, s.begin():
        t = s.get(Track, ids[0])
        t.artist, t.title, t.date = "Juan D'Arienzo", "Poema", None
    container.analysis._token = lambda: "tok"
    container.analysis._year = year_fn
    return ids[0]


SUGG = discogs.YearResult(suggestions=[
    {"artist": "Carlos Di Sarli", "title": "Poema", "year": 1938, "score": 1.0, "same_artist": False}], step=4)


def test_analysis_stores_suggestions_and_leaves_the_date_alone(container, tracks):
    tid = _prep(container, tracks, lambda a, t, k: SUGG)
    container.analysis.run(tid)
    with container.sf() as s:
        t = TrackRepository(s).get(tid)
        assert t.date is None
        assert json.loads(t.meta_json)["discogs_candidates"][0]["year"] == 1938
    done = [e for e in container.events.since(0) if e["type"] == "analysis.done"][-1]["data"]
    assert done["year_status"] == "candidates" and done["candidates"] == 1


def test_suggestion_routes_apply_and_dismiss(client, container, tracks):
    tid = _prep(container, tracks, lambda a, t, k: SUGG)
    container.analysis.run(tid)
    items = client.get("/api/v1/tracks/year-suggestions").json()["data"]["items"]
    assert [i["id"] for i in items] == [tid] and items[0]["candidates"][0]["artist"] == "Carlos Di Sarli"
    # applying a date through the normal tag route resolves the suggestion
    from dj_tango.audio.tagwriter import write_tags  # noqa: F401
    container.tags._write = lambda path, changes: None
    r = client.patch("/api/v1/tracks", json={"ids": [tid], "changes": {"date": "1938", "artist": "Carlos Di Sarli"}})
    assert r.status_code == 200
    assert client.get("/api/v1/tracks/year-suggestions").json()["data"]["items"] == []
    with container.sf() as s:
        t = TrackRepository(s).get(tid)
        assert t.date == "1938" and t.artist == "Carlos Di Sarli"


def test_dismiss_removes_pending_suggestions(client, container, tracks):
    tid = _prep(container, tracks, lambda a, t, k: SUGG)
    container.analysis.run(tid)
    r = client.post("/api/v1/tracks/year-suggestions/dismiss", json={"ids": [tid, "nope"]})
    assert r.json()["data"]["dismissed"] == 1
    assert client.get("/api/v1/tracks/year-suggestions").json()["data"]["items"] == []
    assert client.post("/api/v1/tracks/year-suggestions/dismiss", json={"ids": []}).status_code == 422


def test_a_trusted_year_clears_old_suggestions(container, tracks):
    tid = _prep(container, tracks, lambda a, t, k: SUGG)
    container.analysis.run(tid)
    container.analysis._year = lambda a, t, k: discogs.YearResult(year=1938, step=1)
    container.analysis.run(tid, force=True)
    with container.sf() as s:
        t = TrackRepository(s).get(tid)
        assert t.date == "1938" and "discogs_candidates" not in (t.meta_json or "")


# -- UI ------------------------------------------------------------------------------
def test_monitor_announces_suggestions_at_the_end_of_a_batch():
    from dj_tango.i18n.catalog import Translator
    from dj_tango.ui.scan_monitor import ScanMonitor
    m = ScanMonitor(type("A", (), {"get": lambda *a, **k: None})(), Translator("en"))
    out, ready = [], []
    m.status.connect(out.append)
    m.suggestions_ready.connect(ready.append)
    for i in range(2):
        m.handle({"id": i, "type": "analysis.queued", "at": "", "data": {}})
    m.handle({"id": 5, "type": "analysis.done", "at": "",
              "data": {"name": "A", "year_status": "candidates", "candidates": 2}})
    m.handle({"id": 6, "type": "analysis.done", "at": "", "data": {"name": "B", "year_status": "found", "year": 1940}})
    assert ready == [1] and "1 with suggestions to review" in out[-1]


def test_dialog_decisions(qtbot):
    from dj_tango.i18n.catalog import Translator
    from dj_tango.ui.year_dialog import YearSuggestionDialog
    c = {"artist": "Carlos Di Sarli", "title": "Poema", "year": 1938, "score": 1.0, "same_artist": False}
    items = [{"id": "a", "title": "Poema", "artist": "D'Arienzo", "path": "/x", "candidates": [c]},
             {"id": "b", "title": "Otro", "artist": "X", "path": "/y", "candidates": [c]},
             {"id": "c", "title": "Tercero", "artist": "Y", "path": "/z", "candidates": [c]}]
    d = YearSuggestionDialog(Translator("en"), items)
    qtbot.addWidget(d)
    d.artist_checks[0].setChecked(True)
    d.combos[2].setCurrentIndex(0)                          # skip
    apply, dismiss = d.decisions()
    assert apply == [{"id": "a", "changes": {"date": "1938", "artist": "Carlos Di Sarli"}},
                     {"id": "b", "changes": {"date": "1938"}}]
    assert dismiss == ["c"]


def test_resolving_or_dismissing_forgets_the_search_state(client, container, tracks):
    tid = _prep(container, tracks, lambda a, t, k: SUGG)
    container.analysis.run(tid)
    with container.sf() as s:
        assert "discogs_checked" in TrackRepository(s).get(tid).meta_json
    client.post("/api/v1/tracks/year-suggestions/dismiss", json={"ids": [tid]})
    with container.sf() as s:
        meta = TrackRepository(s).get(tid).meta_json
        assert "discogs_checked" not in meta and "discogs_candidates" not in meta
    calls = []
    container.analysis._year = lambda a, t, k: (calls.append(1), SUGG)[1]
    container.analysis.run(tid, force=True)
    container.analysis.run(tid, force=True)
    assert len(calls) == 2


def test_dialog_skip_all_keeps_every_date(qtbot):
    from dj_tango.i18n.catalog import Translator
    from dj_tango.ui.year_dialog import YearSuggestionDialog
    c = {"artist": "Carlos Di Sarli", "title": "Poema", "year": 1938, "score": 1.0, "same_artist": False}
    items = [{"id": k, "title": "T", "artist": "A", "path": "/x", "candidates": [c]} for k in "abc"]
    d = YearSuggestionDialog(Translator("fr"), items)
    qtbot.addWidget(d)
    d.artist_checks[0].setChecked(True)
    assert d.btn_skip_all.text() == "Tout ignorer (garder les dates actuelles)"
    d.btn_skip_all.click()
    apply, dismiss = d.decisions()
    assert apply == [] and dismiss == ["a", "b", "c"] and d.result() == d.DialogCode.Accepted
