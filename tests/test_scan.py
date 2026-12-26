import os
import time

import pytest
from helpers import make_wav

from dj_tango.ui.main_window import MainWindow
from dj_tango.i18n.catalog import Translator
from dj_tango.ui.scan_monitor import ScanMonitor
from test_ui import FakeBackend, api, server  # noqa: F401  (fixtures reused from the UI tests)


def _wav(path, n=0):
    make_wav(path, 0.1, 0.5 + n * 0.01, 0.1)
    os.utime(path, (time.time() - 30,) * 2)


@pytest.fixture
def library(container, tmp_path, client):
    root = tmp_path / "music"
    root.mkdir()
    for i in range(3):
        _wav(root / f"old{i}.wav", i)
    r = client.patch("/api/v1/settings", json={"values": {"music_root": str(root)}})
    assert r.status_code == 200
    container.scan_wait = lambda t=15: _wait_scan(container, t)
    container.scan_wait()
    return root


def _wait_scan(c, timeout=15):
    end = time.time() + timeout
    while c.scan_running() and time.time() < end:
        time.sleep(0.05)
    assert not c.scan_running()


def _types(client, since=0):
    return [(e["type"], e["data"]) for e in client.get("/api/v1/events", params={"since": since, "limit": 500}).json()["data"]]


def test_new_files_appear_after_a_rescan(client, container, library):
    total = lambda: client.get("/api/v1/tracks", params={"page_size": 500}).json()["data"]["total"]  # noqa: E731
    assert total() == 3
    for i in range(4):
        (library / "sub").mkdir(exist_ok=True)
        _wav(library / "sub" / f"new{i}.wav", i + 10)
    seen_before = client.get("/api/v1/events", params={"since": 0, "limit": 500}).json()["data"]
    last = seen_before[-1]["id"] if seen_before else 0
    r = client.post("/api/v1/library/scan")
    assert r.status_code == 202 and r.json()["data"]["root"] == str(library)
    container.scan_wait()
    assert total() == 7
    ev = _types(client, last)
    kinds = [k for k, _ in ev]
    assert kinds[0] == "scan.started" and "scan.progress" in kinds and (kinds[-1] in ("scan.finished", "analysis.queued", "analysis.done") or kinds[-1].startswith("analysis."))
    fin = next(d for k, d in ev if k == "scan.finished")
    assert fin["seen"] == 7 and fin["added"] == 4 and fin["missing"] == 0 and fin["queued"] >= 4
    prog = [d for k, d in ev if k == "scan.progress"]
    assert prog[-1]["done"] == prog[-1]["total"] == 7 and prog[-1]["added"] == 4
    assert all(d["done"] <= d["total"] for d in prog)


def test_rescan_reports_removed_and_changed_files(client, container, library):
    (library / "old0.wav").unlink()
    _wav(library / "old1.wav", 99)                                    # same name, new content
    client.post("/api/v1/library/scan")
    container.scan_wait()
    fin = [d for k, d in _types(client) if k == "scan.finished"][-1]
    assert fin["missing"] == 1 and fin["updated"] >= 1 and fin["added"] == 0


def test_only_one_scan_at_a_time(client, container, library):
    gate = __import__("threading").Event()
    real = container.library.scan

    def slow(root, progress=None, should_stop=None):
        gate.wait(5)
        return real(root, progress, should_stop)

    container.library.scan = slow
    assert client.post("/api/v1/library/scan").status_code == 202
    assert client.get("/api/v1/library/scan").json()["data"]["running"] is True
    r = client.post("/api/v1/library/scan")                           # second click while running
    assert r.status_code == 409 and r.json()["code"] == "scan_running"
    gate.set()
    container.scan_wait()
    assert client.get("/api/v1/library/scan").json()["data"]["running"] is False
    assert client.post("/api/v1/library/scan").status_code == 202     # and it can be started again
    container.scan_wait()


def test_scan_without_a_music_folder(client):
    r = client.post("/api/v1/library/scan")
    assert r.status_code == 400 and r.json()["code"] == "no_music_root"


def test_a_broken_file_does_not_stop_the_scan(client, container, library):
    real = container.library.upsert_file

    def flaky(path):
        if str(path).endswith("old1.wav"):
            raise OSError("boom")
        return real(path)

    container.library.upsert_file = flaky
    client.post("/api/v1/library/scan")
    container.scan_wait()
    fin = [d for k, d in _types(client) if k == "scan.finished"][-1]
    assert fin["errors"] == 1 and fin["seen"] == 3 and fin["missing"] == 0   # unreadable != gone


def test_cancel_does_not_flag_files_as_missing(client, container, library):
    for i in range(30):
        _wav(library / f"x{i}.wav", i)
    real = container.library.upsert_file
    calls = []

    def counting(path):
        calls.append(path)
        if len(calls) == 5:
            container.cancel_scan()
        return real(path)

    container.library.upsert_file = counting
    client.post("/api/v1/library/scan")
    container.scan_wait()
    fin = [d for k, d in _types(client) if k == "scan.finished"][-1]
    assert fin["stopped"] is True and fin["missing"] == 0 and len(calls) < 33


def test_scan_when_the_folder_is_gone(client, container, library):
    import shutil
    shutil.rmtree(library)                                            # unplugged drive / renamed folder
    r = client.post("/api/v1/library/scan")
    assert r.status_code == 409 and r.json()["code"] == "folder_not_found"
    assert str(library) in r.json()["message"]
    tracks = client.get("/api/v1/tracks", params={"include_missing": True}).json()["data"]
    assert tracks["total"] == 3 and not any(t["missing"] for t in tracks["items"])   # nothing flagged
    # the folder comes back: the same button works again
    library.mkdir()
    for i in range(3):
        _wav(library / f"old{i}.wav", i)
    assert client.post("/api/v1/library/scan").status_code == 202
    container.scan_wait()
    assert client.get("/api/v1/tracks", params={"page_size": 50}).json()["data"]["total"] == 3


def test_start_library_never_raises_on_a_missing_folder_or_a_broken_watcher(container, tmp_path):
    assert container.start_library(str(tmp_path / "nope")) is False
    ev = container.events.since(0, 500)
    assert ("scan.failed", {"reason": "folder_not_found"}) in [(e["type"], e["data"]) for e in ev]
    ok = tmp_path / "ok"
    ok.mkdir()

    def boom(_root):
        raise OSError("inotify limit")

    container.watcher.start = boom
    assert container.start_library(str(ok)) is True                    # scan still runs
    while container.scan_running():
        time.sleep(0.05)
    kinds = [e["type"] for e in container.events.since(0, 500)]
    assert "library.watch_failed" in kinds and "scan.finished" in kinds


# ------------------------------------------------------------------------------------------- UI
def test_monitor_texts_and_flow(qtbot):
    class _Api:
        def get(self, *a, **k): pass
    t = Translator("en")
    m = ScanMonitor(_Api(), t)
    shown, active, changed = [], [], []
    m.status.connect(shown.append)
    m.scan_active.connect(active.append)
    m.library_changed.connect(lambda: changed.append(1))
    ev = lambda type_, **d: m.handle({"id": 1, "type": type_, "at": "", "data": d})  # noqa: E731
    ev("scan.started", root="/music")
    assert shown[-1] == "Scan started: /music" and active == [True]
    ev("scan.progress", done=3, total=10, added=2, file="a.mp3")
    assert shown[-1] == "Scanning 3 / 10 - 2 new - a.mp3"
    ev("scan.finished", seen=10, added=2, updated=1, missing=0, errors=1, stopped=False, queued=2)
    assert shown[-1] == "Scan finished: 10 files, 2 new, 1 updated, 0 missing, 1 unreadable"
    assert active == [True, False] and changed
    ev("analysis.done", track_id="x")
    assert shown[-1] == "Analyzing audio: 1 left"
    ev("analysis.done", track_id="y")
    assert shown[-1] == "Analysis finished"
    ev("scan.failed", reason="OSError")
    assert shown[-1] == "Scan failed (OSError)"
    m.stop()
    t.set_language("fr")
    ev("scan.started", root="/m")
    assert shown[-1] == "Scan démarré : /m"


def test_button_scan_end_to_end_in_the_window(qtbot, api, container, library):
    from PyQt6.QtCore import Qt
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.resize(1300, 800)
    win.show()
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 3, timeout=8000)
    assert win.library.btn_scan.text() == win.t.tr("scan.button") and win.library.btn_scan.isEnabled()
    qtbot.waitUntil(lambda: win.scan._timer.isActive(), timeout=5000)
    # the user copies new music into the folder, then clicks the button
    for i in range(5):
        _wav(library / f"fresh{i}.wav", 50 + i)
    texts = []
    win.scan.status.connect(texts.append)
    qtbot.mouseClick(win.library.btn_scan, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 8, timeout=15000)       # list refreshed
    tr = win.t.tr                                    # the app switches to the saved language (fr)
    qtbot.waitUntil(lambda: any(t.startswith(tr("scan.started", root="")) for t in texts), timeout=10000)
    qtbot.waitUntil(lambda: any(tr("scan.progress", done=8, total=8, added=5, file="")[:12] in t
                                for t in texts), timeout=10000)
    qtbot.waitUntil(lambda: any(t.startswith(tr("scan.finished", seen=8, added=5, updated=0, missing=0)[:12])
                                for t in texts), timeout=15000)
    fin = next(t for t in texts if t.startswith(tr("scan.finished", seen=8, added=5, updated=0, missing=0)[:12]))
    assert fin.startswith(tr("scan.finished", seen=8, added=5, updated=0, missing=0)[:40]) or "8" in fin
    assert "8" in fin and "5" in fin
    # the text lives in the status bar, next to the connection label
    qtbot.waitUntil(lambda: win.activity.text() != "", timeout=5000)
    assert win.activity.parent() is win.statusBar() and win.conn.parent() is win.statusBar()
    assert win.activity.geometry().top() < win.height() and win.activity.isVisible()
    qtbot.waitUntil(lambda: win.library.btn_scan.isEnabled() and not win.scan.active, timeout=5000)
    # analysis of the new files is reported and the "analyzed" state shows up in the list
    qtbot.waitUntil(lambda: all(r["analyzed_at"] for r in win.library.rows), timeout=30000)


def test_button_without_music_folder_explains(qtbot, api, container):
    from PyQt6.QtCore import Qt
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.start()
    qtbot.waitUntil(lambda: win.library.btn_scan.isEnabled(), timeout=5000)
    qtbot.mouseClick(win.library.btn_scan, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: win.t.tr("scan.no_root") in win.statusBar().currentMessage(), timeout=5000)
    assert win.library.btn_scan.isEnabled()                                          # usable again


def test_second_click_while_scanning_is_harmless(qtbot, api, container, library):
    from PyQt6.QtCore import Qt
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 3, timeout=8000)
    gate = __import__("threading").Event()
    real = container.library.scan
    container.library.scan = lambda r, p=None, s=None: (gate.wait(5), real(r, p, s))[1]
    qtbot.mouseClick(win.library.btn_scan, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: container.scan_running(), timeout=5000)
    assert not win.library.btn_scan.isEnabled() and win.library.btn_scan.text() == win.t.tr("scan.running")
    win.start_scan()                                                                  # forced second request
    qtbot.waitUntil(lambda: win.t.tr("scan.already") in win.statusBar().currentMessage(), timeout=5000)
    gate.set()
    qtbot.waitUntil(lambda: not container.scan_running(), timeout=10000)
    qtbot.waitUntil(lambda: win.library.btn_scan.isEnabled(), timeout=10000)


def test_files_added_while_the_app_runs_show_up_without_clicking(qtbot, api, container, library):
    """The folder watcher alone must refresh the list (that is what silently failed before)."""
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.show()
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 3 and win.scan._timer.isActive(), timeout=8000)
    for i in range(2):
        _wav(library / f"live{i}.wav", 70 + i)
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 5, timeout=15000)


def test_scan_failure_message_in_the_status_bar(qtbot, api, container, library):
    import shutil

    from PyQt6.QtCore import Qt
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 3, timeout=8000)
    shutil.rmtree(library)
    qtbot.mouseClick(win.library.btn_scan, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: win.t.tr("scan.folder_not_found") in win.statusBar().currentMessage(), timeout=5000)
    assert win.library.btn_scan.isEnabled() and win.library.table.rowCount() == 3


def test_monitor_replays_history_silently_and_resumes_a_running_scan(qtbot):
    class _Api:
        def get(self, *a, **k): pass
    t = Translator("en")
    m = ScanMonitor(_Api(), t)
    shown, changed, active = [], [], []
    m.status.connect(shown.append)
    m.library_changed.connect(lambda: changed.append(1))
    m.scan_active.connect(active.append)
    hist = [
        {"id": 1, "type": "scan.started", "at": "", "data": {"root": "/m"}},
        {"id": 2, "type": "scan.progress", "at": "", "data": {"done": 5, "total": 50, "added": 5, "file": "a"}},
        {"id": 3, "type": "analysis.queued", "at": "", "data": {}},
        {"id": 4, "type": "analysis.done", "at": "", "data": {}},
    ]
    m._init_cursor(hist)
    assert m.last_id == 4 and m.active and active == [True]       # the running scan is known
    assert shown == [] and changed == []                           # but nothing flashes
    # a stray "done" for an analysis we never saw queued does not announce anything
    m2 = ScanMonitor(_Api(), t)
    out = []
    m2.status.connect(out.append)
    m2.handle({"id": 9, "type": "analysis.done", "at": "", "data": {}})
    assert out == []
    # analysis still running when the window opens: it is shown
    m3 = ScanMonitor(_Api(), t)
    out3 = []
    m3.status.connect(out3.append)
    m3._init_cursor([{"id": 1, "type": "scan.finished", "at": "", "data": {"seen": 3, "added": 3, "updated": 0, "missing": 0, "queued": 3}}])
    assert out3 == ["Analyzing audio: 3 left"]
    m.stop(); m2.stop(); m3.stop()


# ------------------------------------------------------------------------- order of the list
def _paths(client):
    items = client.get("/api/v1/tracks", params={"page_size": 500}).json()["data"]["items"]
    return [os.path.relpath(t["path"], os.path.dirname(items[0]["path"])) if False else t["path"] for t in items]


def _names(client):
    return [os.path.basename(p) for p in _paths(client)]


def test_new_tracks_are_added_at_the_end_in_a_predictable_order(client, container, library):
    assert _names(client) == ["old0.wav", "old1.wav", "old2.wav"]
    # new files whose names sort BEFORE the old ones, created in a shuffled order, in sub-folders
    (library / "B_dir").mkdir()
    (library / "a_dir").mkdir()
    for name in ("zz.wav", "Beta.wav", "alpha.wav", "A_first.wav"):
        _wav(library / name, 1)
    _wav(library / "B_dir" / "two.wav", 2)
    _wav(library / "a_dir" / "one.wav", 3)
    client.post("/api/v1/library/scan")
    container.scan_wait()
    names = _names(client)
    assert names[:3] == ["old0.wav", "old1.wav", "old2.wav"]                # existing ones keep their place
    # new ones last: files of the folder A-Z (case-insensitive), then sub-folders A-Z
    assert names[3:] == ["A_first.wav", "alpha.wav", "Beta.wav", "zz.wav", "one.wav", "two.wav"]


def test_second_batch_goes_after_the_first_and_order_is_stable(client, container, library):
    _wav(library / "m1.wav", 1)
    client.post("/api/v1/library/scan")
    container.scan_wait()
    first = _names(client)
    assert first[-1] == "m1.wav"
    _wav(library / "a0.wav", 2)                                              # sorts before everything
    client.post("/api/v1/library/scan")
    container.scan_wait()
    second = _names(client)
    assert second == first + ["a0.wav"]
    client.post("/api/v1/library/scan")                                      # nothing new: same list
    container.scan_wait()
    assert _names(client) == second


def test_editing_tags_does_not_move_a_track(client, container, library):
    from helpers import tag_files
    src = tag_files(library.parent)
    for ext, p in src.items():
        (library / f"zz_tagged.{ext}").write_bytes(p.read_bytes())
        os.utime(library / f"zz_tagged.{ext}", (time.time() - 30,) * 2)
    client.post("/api/v1/library/scan")
    container.scan_wait()
    before = _names(client)
    first = client.get("/api/v1/tracks", params={"page_size": 5}).json()["data"]["items"][0]
    r = client.patch(f"/api/v1/tracks/{first['id']}", json={"kind": "vals"})
    assert r.status_code == 200
    items = client.get("/api/v1/tracks", params={"page_size": 5}).json()["data"]["items"]
    assert [t["id"] for t in items][0] == first["id"]                        # still first
    assert _names(client) == before


def test_a_renamed_or_moved_file_keeps_its_place(client, container, library):
    before = _names(client)
    os.rename(library / "old0.wav", library / "zzz_renamed.wav")
    container.library.move(str(library / "old0.wav"), str(library / "zzz_renamed.wav"))
    assert _names(client) == ["zzz_renamed.wav"] + before[1:]


def test_ui_list_shows_new_tracks_last(qtbot, api, container, library):
    from PyQt6.QtCore import Qt
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.show()
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 3, timeout=8000)
    for name in ("aaa.wav", "bbb.wav"):
        _wav(library / name, 5)
    qtbot.mouseClick(win.library.btn_scan, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 5, timeout=15000)
    titles = [win.library.table.item(r, 0).text() for r in range(5)]
    assert titles == ["old0", "old1", "old2", "aaa", "bbb"]


def _monitor():
    from dj_tango.i18n.catalog import Translator
    from dj_tango.ui.scan_monitor import ScanMonitor
    m = ScanMonitor(type("A", (), {"get": lambda *a, **k: None})(), Translator("en"))
    out = []
    m.status.connect(out.append)
    return m, out


def _ev(i, kind, **data):
    return {"id": i, "type": kind, "at": "", "data": data}


def test_monitor_describes_each_step_of_a_single_analysis():
    m, out = _monitor()
    m.handle(_ev(1, "analysis.queued"))
    m.handle(_ev(2, "analysis.started", name="Di Sarli - Poema"))
    m.handle(_ev(3, "analysis.step", name="Di Sarli - Poema", step="audio"))
    m.handle(_ev(4, "analysis.step", name="Di Sarli - Poema", step="discogs"))
    m.handle(_ev(5, "analysis.done", name="Di Sarli - Poema", year=1938, year_status="found", year_error=""))
    assert "starting" in out[0] and "1/1" in out[0] and "Poema" in out[0]
    assert "audio" in out[1] and "Discogs" in out[2]
    assert out[-1] == "Analysis finished: Di Sarli - Poema - year 1938 found on Discogs"


@pytest.mark.parametrize("status,expected", [
    ("not_found", "year not found on Discogs"), ("no_token", "no Discogs token set (Settings)"),
    ("not_needed", "date already set"), ("error", "Discogs lookup failed (http_401)")])
def test_monitor_final_message_explains_the_year_result(status, expected):
    m, out = _monitor()
    m.handle(_ev(1, "analysis.queued"))
    m.handle(_ev(2, "analysis.done", name="X", year_status=status, year_error="http_401"))
    assert expected in out[-1]


def test_monitor_batch_summary_and_progress():
    m, out = _monitor()
    for i in range(3):
        m.handle(_ev(i, "analysis.queued"))
    m.handle(_ev(10, "analysis.started", name="A"))
    assert "1/3" in out[-1]
    m.handle(_ev(11, "analysis.done", name="A", year_status="found", year=1940))
    assert out[-1] == "Analyzing audio: 2 left"
    m.handle(_ev(12, "analysis.done", name="B", year_status="not_found"))
    m.handle(_ev(13, "analysis.done", name="C", year_status="found", year=1941))
    assert out[-1] == "Analysis finished: 3 tracks, 2 year(s) found on Discogs"


def test_analysis_service_publishes_progress_events(container, tracks):
    ids, _ = tracks
    container.analysis._token = lambda: "tok"
    container.analysis._year = lambda a, t, k: 1938
    from dj_tango.db.models import Track
    with container.sf() as s, s.begin():
        t = s.get(Track, ids[0])
        t.artist, t.title, t.date = "A", "B", None
    container.analysis.run(ids[0])
    ev = [e for e in container.events.since(0) if e["type"].startswith("analysis.")]
    kinds = [(e["type"], e["data"].get("step")) for e in ev]
    assert kinds == [("analysis.started", None), ("analysis.step", "audio"),
                     ("analysis.step", "discogs"), ("analysis.done", None)]
    assert ev[-1]["data"]["year"] == 1938 and ev[-1]["data"]["year_status"] == "found"
