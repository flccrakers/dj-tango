def test_requires_token(client):
    r = client.get("/api/v1/health", headers={"X-Session-Token": "bad"})
    assert r.status_code == 401 and {"code", "message", "request_id"} <= set(r.json())


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["data"]["status"] == "ok" and r.json()["request_id"]


def test_tracks_search_and_404(client, tracks):
    ids, res = tracks
    assert res["added"] == 6
    r = client.get("/api/v1/tracks", params={"query": "a", "page_size": 2})
    assert r.status_code == 200 and r.json()["data"]["total"] >= 1
    assert client.get("/api/v1/tracks", params={"kind": "bad"}).status_code == 422
    assert client.post("/api/v1/tracks/nope/analyze").status_code == 404
    assert client.get("/api/v1/tracks/nope").status_code == 404
    one = client.get(f"/api/v1/tracks/{ids[0]}").json()["data"]
    assert one["id"] == ids[0] and "date" in one and one["leading_silence_ms"] is None
    r = client.post(f"/api/v1/tracks/{ids[0]}/analyze")
    assert r.status_code == 202


def test_analysis_runs(container, tracks):
    ids, _ = tracks
    assert container.analysis.run(ids[0]) == "done"
    from dj_tango.db.repositories import TrackRepository
    with container.sf() as s:
        t = TrackRepository(s).get(ids[0])
        assert (t.leading_silence_ms, t.trailing_silence_ms) == (400, 1500)
    assert container.analysis.run(ids[0]) == "skipped"  # idempotent
    assert container.analysis.run(ids[0], force=True) == "done"


def test_milonga_lifecycle(client, tracks):
    ids, _ = tracks
    body = {"name": "Noche", "tandas": [
        {"kind": "tango", "track_ids": ids[:3]},
        {"kind": "cortina", "duration_s": 35},
        {"kind": "vals", "track_ids": ids[3:5]},
    ]}
    r = client.post("/api/v1/milongas", json=body)
    assert r.status_code == 201, r.text
    m = r.json()["data"]
    assert [t["position"] for t in m["tandas"]] == [0, 1, 2]
    mid = m["id"]
    # reorder
    r = client.post(f"/api/v1/milongas/{mid}/reorder", json={"order": [2, 1, 0]})
    assert [t["kind"] for t in r.json()["data"]["tandas"]] == ["vals", "cortina", "tango"]
    assert client.post(f"/api/v1/milongas/{mid}/reorder", json={"order": [0, 0, 1]}).status_code == 400
    # duplicates conflict
    dup = {"name": "D", "tandas": [{"kind": "tango", "track_ids": ids[:1]},
                                   {"kind": "vals", "track_ids": ids[:1]}]}
    assert client.post("/api/v1/milongas", json=dup).status_code == 409
    # too many
    assert client.post("/api/v1/milongas", json={"name": "x", "tandas": [
        {"kind": "tango", "track_ids": ids[:6]}]}).status_code == 422
    # ready needs a valid tanda
    empty = client.post("/api/v1/milongas", json={"name": "E"}).json()["data"]["id"]
    assert client.patch(f"/api/v1/milongas/{empty}", json={"status": "ready"}).status_code == 409
    assert client.patch(f"/api/v1/milongas/{mid}", json={"status": "ready"}).status_code == 200
    assert client.delete(f"/api/v1/milongas/{mid}").status_code == 204
    assert client.get(f"/api/v1/milongas/{mid}").status_code == 404


def test_export_import_roundtrip(client, tracks, tmp_path, container, music):
    ids, _ = tracks
    client.patch("/api/v1/settings", json={"values": {"music_root": str(music)}})
    body = {"name": "RT", "tandas": [
        {"kind": "tango", "track_ids": ids[:4]}, {"kind": "cortina", "duration_s": 35}]}
    mid = client.post("/api/v1/milongas", json=body).json()["data"]["id"]
    dest = tmp_path / "out" / "rt.json"
    r = client.post(f"/api/v1/milongas/{mid}/export", json={"format": "json", "path": str(dest)})
    assert r.status_code == 200 and dest.exists()
    m3u = client.post(f"/api/v1/milongas/{mid}/export", json={"format": "m3u"}).json()["data"]
    assert m3u["content"].startswith("#EXTM3U") and "#CORTINA duration=35" in m3u["content"]
    assert not any(ln.startswith("/") for ln in m3u["content"].splitlines() if ln and ln[0] != "#")
    # import as new
    r = client.post("/api/v1/import", json={"format": "json", "path": str(dest)})
    assert r.status_code == 201, r.text
    rep = r.json()["data"]
    new = client.get(f"/api/v1/milongas/{rep['milonga_id']}").json()["data"]
    assert [t["kind"] for t in new["tandas"]] == ["tango", "cortina"]
    assert new["tandas"][0]["track_ids"] == ids[:4] and not rep["missing_tracks"]
    # merge appends, nothing overwritten
    r = client.post("/api/v1/import", json={"format": "json", "path": str(dest),
                                            "mode": "merge", "target_id": mid})
    merged = client.get(f"/api/v1/milongas/{mid}").json()["data"]
    assert len(merged["tandas"]) == 4
    assert [t["position"] for t in merged["tandas"]] == [0, 1, 2, 3]
    # m3u import
    r = client.post("/api/v1/import", json={"format": "m3u", "content": m3u["content"]})
    assert r.status_code == 201 and r.json()["data"]["tandas_imported"] == 2
    # bad inputs
    assert client.post("/api/v1/import", json={"content": "{}"}).status_code == 400
    assert client.post("/api/v1/import", json={"format": "m3u", "content": "x"}).status_code == 400


def test_settings(client, music):
    r = client.get("/api/v1/settings").json()["data"]
    assert r["settings"]["language"] == "fr"
    r = client.patch("/api/v1/settings", json={"values": {"language": "es", "player": {"fadeout_s": 5}}})
    assert r.status_code == 200 and r.json()["data"]["settings"]["player"]["fadeout_s"] == 5
    assert client.patch("/api/v1/settings", json={"values": {"cortina": {"duration_s": 999}}}).status_code == 400
    assert client.patch("/api/v1/settings", json={"values": {"colors": {"tango": "red"}}}).status_code == 400
    assert client.patch("/api/v1/settings", json={"values": {"music_root": "/nonexistent"}}).status_code == 400
    r = client.patch("/api/v1/settings", json={"values": {"music_root": str(music)}}).json()["data"]
    assert r["rescan_triggered"] is True
    r = client.patch("/api/v1/settings", json={"values": {"language": "en"}}).json()["data"]
    assert r["rescan_triggered"] is False
    r = client.patch("/api/v1/settings", json={"reset": ["player.fadeout_s", "language"]}).json()["data"]
    assert r["settings"]["player"]["fadeout_s"] == 3 and r["settings"]["language"] == "fr"


def test_events(client):
    assert client.get("/api/v1/events").status_code == 200


def test_tracks_sorting(client, container, tracks):
    from dj_tango.db.models import Track
    ids, _ = tracks
    with container.sf() as s:
        for i, (tid, title, bpm) in enumerate(zip(ids, ["beta", "Alpha", "gamma", "Delta", None, "epsilon"],
                                                  [118.0, None, 124.0, 120.0, 110.0, 130.0])):
            t = s.get(Track, tid)
            t.title, t.bpm = title, bpm
        s.commit()
    get = lambda **p: client.get("/api/v1/tracks", params=p).json()["data"]["items"]  # noqa: E731
    titles = lambda **p: [t["title"] for t in get(**p)]  # noqa: E731
    # text sorts case-insensitively, empty values last in both directions
    assert titles(sort="title") == ["Alpha", "beta", "Delta", "epsilon", "gamma", None]
    assert titles(sort="title", order="desc") == ["gamma", "epsilon", "Delta", "beta", "Alpha", None]
    assert [t["bpm"] for t in get(sort="bpm")] == [110.0, 118.0, 120.0, 124.0, 130.0, None]
    assert [t["bpm"] for t in get(sort="bpm", order="desc")] == [130.0, 124.0, 120.0, 118.0, 110.0, None]
    assert len(get()) == 6                                           # default order unchanged
    for col in ("title", "artist", "date", "kind", "bpm", "energy", "key", "duration", "lead", "trail", "status"):
        assert client.get("/api/v1/tracks", params={"sort": col}).status_code == 200, col
    assert client.get("/api/v1/tracks", params={"sort": "nope"}).status_code == 400
    assert client.get("/api/v1/tracks", params={"order": "sideways"}).status_code == 422
