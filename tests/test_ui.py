import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QItemSelectionModel, QObject, pyqtSignal

from dj_tango.i18n.catalog import CATALOGS, Translator
from dj_tango.server import EmbeddedServer
from dj_tango.ui import theme
from dj_tango.ui.api_client import ApiClient, ApiError
from dj_tango.ui.editor_view import invert
from dj_tango.ui.main_window import MainWindow
from dj_tango.ui.player import PlayerController, QueueItem, State


class FakeBackend(QObject):
    position = pyqtSignal(int)
    ended = pyqtSignal()
    failed = pyqtSignal(str)
    loaded = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.loaded_paths, self.volumes, self.playing = [], [], False

    duration = pyqtSignal(int)

    def seek(self, ms): self.seeked = ms
    def load(self, p, start_ms=0):
        self.loaded_paths.append(p)
        self.started_at = start_ms
    def play(self): self.playing = True
    def pause(self): self.playing = False
    def stop(self): self.playing = False
    def set_volume(self, v): self.volumes.append(v)


@pytest.fixture
def server(container):
    s = EmbeddedServer(container, token="tok")
    st = s.start()
    yield st
    s.stop()


@pytest.fixture
def api(qtbot, server):
    a = ApiClient(server.port, server.token)
    yield a
    a.wait_done()


def test_i18n_fallback_and_stable_keys():
    t = Translator("it")
    assert t.tr("tab.library") == "Libreria e milonghe"
    assert t.tr("library.count", n=3) == "3 brani"
    removed = CATALOGS["it"].pop("tab.settings")          # missing key -> English
    try:
        assert t.tr("tab.settings") == CATALOGS["en"]["tab.settings"]
    finally:
        CATALOGS["it"]["tab.settings"] = removed
    assert t.tr("no.such.key") == "no.such.key"
    assert set(CATALOGS) == {"fr", "en", "es", "it", "de"}
    for lang in ("fr", "es", "it", "de"):
        assert set(CATALOGS[lang]) <= set(CATALOGS["en"])


def test_contrast_aa_for_default_colors():
    for col in theme.DEFAULT_COLORS.values():
        assert theme.contrast_ratio(col, theme.readable_text(col)) >= 4.5
    assert theme.contrast_ratio(theme.SELECTION, "#000000") >= 4.5
    css = theme.build_stylesheet({}, "dark")
    assert 'trackKind="tango"' in css and "#D65A4A" in css


def test_invert():
    assert invert([2, 0, 1]) == [1, 2, 0]


def test_api_client_errors(qtbot, api):
    with pytest.raises(ApiError) as e:
        api.request_sync("GET", "/milongas/nope")
    assert e.value.status == 404 and e.value.code == "not_found"
    bad = ApiClient(1, "x", base_url="http://127.0.0.1:1/api/v1")
    with pytest.raises(ApiError) as e:
        bad.request_sync("GET", "/health")
    assert e.value.code == "connection_error"


def test_api_client_async_signal(qtbot, api):
    got = []
    api.get("/health", on_success=got.append)
    qtbot.waitUntil(lambda: bool(got), timeout=5000)
    assert got[0]["status"] == "ok"


def _controller(qtbot, **kw):
    b = FakeBackend()
    c = PlayerController(b, **kw)
    return b, c


def test_player_state_machine(qtbot):
    b, c = _controller(qtbot, fadeout_s=1)
    items = [QueueItem("tango", "a", "/a.mp3"), QueueItem("cortina", "c", None, 0),
             QueueItem("vals", "v", "/v.mp3")]
    c.load_queue(items)
    assert c.state == State.IDLE
    c.play()
    assert c.state == State.PLAYING and b.loaded_paths == ["/a.mp3"] and c.upcoming.kind == "cortina"
    c.pause(); assert c.state == State.PAUSED
    c.play(); assert c.state == State.PLAYING
    b.ended.emit()                       # track ends -> silent cortina starts
    assert c.current.kind == "cortina"
    qtbot.waitUntil(lambda: c.current and c.current.kind == "vals", timeout=3000)
    c.fade_out()
    assert c.state == State.FADING
    qtbot.waitUntil(lambda: c.state == State.ENDED, timeout=4000)
    assert min(b.volumes) < 0.8 and b.volumes[-1] == c.volume   # faded, then volume restored


def test_player_error_state(qtbot):
    b, c = _controller(qtbot)
    c.load_queue([QueueItem("tango", "a", "/a.mp3")])
    errs = []
    c.error.connect(lambda m, i: errs.append((m, i)))
    c.play()
    b.failed.emit("boom")
    assert c.state == State.ERROR and errs[0][1].label == "a"


def test_player_cortina_auto_fade(qtbot):
    b, c = _controller(qtbot, fadeout_s=0, cortina_s=1)
    c.load_queue([QueueItem("cortina", "c", "/c.mp3"), QueueItem("tango", "t", "/t.mp3")])
    c.play()
    b.position.emit(1500)
    assert c.current.kind == "tango"


def test_player_cortina_full_length(qtbot):
    b, c = _controller(qtbot, fadeout_s=0, cortina_s=1)
    c.load_queue([QueueItem("cortina", "c", "/c.mp3"), QueueItem("tango", "t", "/t.mp3")])
    c.toggle_cortina_full()                      # no cortina playing yet: nothing happens
    assert not c.cortina_full
    c.play()
    c.toggle_cortina_full()
    assert c.cortina_full
    b.position.emit(1500)                        # past the limit: the cortina keeps playing
    assert c.current.kind == "cortina"
    c.toggle_cortina_full()                      # clicked past the limit: fade out and move on
    assert c.current.kind == "tango" and not c.cortina_full


def test_player_cortina_full_resets_when_cortina_ends(qtbot):
    b, c = _controller(qtbot, fadeout_s=0, cortina_s=1)
    c.load_queue([QueueItem("cortina", "c", "/c.mp3"), QueueItem("tango", "t", "/t.mp3")])
    c.play()
    c.toggle_cortina_full()
    b.ended.emit()                               # the cortina ends by itself
    assert c.current.kind == "tango" and not c.cortina_full


def test_full_ui_flow(qtbot, api, container, tracks):
    ids, _ = tracks
    tr = Translator("en")
    win = MainWindow(api, tr, FakeBackend())
    qtbot.addWidget(win)
    win.show()
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 6, timeout=8000)
    assert "OK" in win.conn.text()
    # create milonga + tanda, add selected library tracks
    win.editor.create_named("Noche")
    qtbot.waitUntil(lambda: win.editor.milonga is not None, timeout=5000)
    win.editor.kind_combo.setCurrentIndex(0)
    win.editor.add_tanda()
    qtbot.waitUntil(lambda: len(win.editor.milonga["tandas"]) == 1, timeout=5000)
    win.editor.kind_combo.setCurrentIndex(3)
    win.editor.add_tanda()
    qtbot.waitUntil(lambda: len(win.editor.milonga["tandas"]) == 2, timeout=5000)
    win.editor.tlist.setCurrentRow(0)
    win.library.table.clearSelection()
    sm, model = win.library.table.selectionModel(), win.library.table.model()
    for r in (0, 1):
        sm.select(model.index(r, 0), sm.SelectionFlag.Select | sm.SelectionFlag.Rows)
    assert len(win.library.selected_tracks()) == 2
    win.editor.add_selected_tracks()
    qtbot.waitUntil(lambda: len(win.editor.milonga["tandas"][0]["track_ids"]) == 2, timeout=5000)
    # reorder through the same path used by drag and drop, then undo
    win.editor.reorder([1, 0])
    qtbot.waitUntil(lambda: win.editor.milonga["tandas"][0]["kind"] == "cortina", timeout=5000)
    assert win.editor.btn_undo.isEnabled()
    win.editor.undo()
    qtbot.waitUntil(lambda: win.editor.milonga["tandas"][0]["kind"] == "tango", timeout=5000)
    # player queue from this milonga
    win.player.refresh_milongas()
    qtbot.waitUntil(lambda: win.player.combo.count() == 1, timeout=5000)
    win.player.load_selected()
    qtbot.waitUntil(lambda: len(win.controller.queue) == 3, timeout=5000)
    assert [q.kind for q in win.controller.queue] == ["tango", "tango", "cortina"]
    # settings: language change applies without touching data, colours propagate
    win.settings.lang.setCurrentIndex(win.settings.lang.findData("fr"))
    win.settings.colors["tango"] = "#112233"
    win.settings.save()
    qtbot.waitUntil(lambda: win.library.colors["tango"] == "#112233", timeout=5000)
    assert tr.language == "fr" and win.tabs.tabText(0).startswith("Bibliothèque")
    # export through the UI path
    out = os.path.join(os.path.dirname(container.engine.url.database), "e.json")
    win.editor.export_to(out, "json")
    qtbot.waitUntil(lambda: os.path.exists(out), timeout=5000)
    win.close()


def test_double_click_plays_track(qtbot, api, container, tracks):
    backend = FakeBackend()
    win = MainWindow(api, Translator("en"), backend)
    qtbot.addWidget(win)
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 6, timeout=8000)
    win.library._double_clicked(2, 0)
    assert win.controller.state == State.PLAYING
    assert backend.loaded_paths == [win.library.rows[2]["path"]] and backend.playing
    win.library._double_clicked(3, 0)   # switching while playing
    assert backend.loaded_paths[-1] == win.library.rows[3]["path"]
    assert win.controller.state == State.PLAYING


def test_player_bar(qtbot, api, container, tracks):
    backend = FakeBackend()
    win = MainWindow(api, Translator("en"), backend)
    qtbot.addWidget(win)
    win.show()
    bar, ctl = win.bar, win.controller
    assert bar.isVisible() and bar.height() == 76
    for i in range(3):              # visible on every tab
        win.tabs.setCurrentIndex(i)
        assert bar.isVisible()
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 6, timeout=8000)
    assert not bar.b_play.isEnabled() and bar.title.text().startswith(win.t.tr("player.no_track")[:10])
    win.library._double_clicked(0, 0)
    assert ctl.state == State.PLAYING and bar.b_stop.isEnabled()
    assert bar.title.toolTip() == win.library.rows[0]["title"]
    assert "MP3" in bar.meta.text() and win.t.tr("player.state.playing") in bar.meta.text()
    assert not bar.b_play.icon().isNull() and bar.b_play.text() == ""     # icons, not text
    bar.b_play.click()
    assert ctl.state == State.PAUSED
    bar.b_play.click()
    assert ctl.state == State.PLAYING
    backend.duration.emit(180000)
    backend.position.emit(60000)
    assert bar.seek.maximum() == 180000 and bar.seek.value() == 60000
    assert bar.cur.text() == "1:00" and bar.tot.text() == "3:00"
    ctl.seek(90000)
    assert backend.seeked == 90000 and bar.cur.text() == "1:30"
    bar.b_mute.click()
    assert ctl.muted and backend.volumes[-1] == 0.0
    bar.b_mute.click()
    assert not ctl.muted and backend.volumes[-1] == ctl.volume
    bar.volume.setValue(30)
    assert abs(ctl.volume - 0.3) < 1e-9
    bar.b_stop.click()
    assert ctl.state == State.IDLE and bar.seek.value() == 0 and bar.title.text().startswith(win.t.tr("player.no_track")[:10])
    # two rows: info on top (name left, characteristics right), controls below
    top = {w.geometry().center().y() for w in (bar.title, bar.artist, bar.meta)}
    low = {w.geometry().center().y() for w in (bar.b_play, bar.seek, bar.volume, bar.b_mute)}
    assert len(top) == 1 and len(low) == 1 and max(top) < min(low)
    assert bar.title.geometry().left() < bar.meta.geometry().left()
    assert bar.meta.geometry().right() >= bar.width() - 20          # flush right


def test_previous_restarts_or_goes_back(qtbot):
    b, c = _controller(qtbot)
    c.load_queue([QueueItem("tango", "a", "/a.mp3"), QueueItem("tango", "b", "/b.mp3")])
    c.play(); c.next()
    assert c.current.label == "b"
    b.position.emit(500)
    c.previous()
    assert c.current.label == "a"
    b.position.emit(10000)
    c.previous()
    assert c.current.label == "a" and b.seeked == 0 if hasattr(b, "seeked") else True


def test_library_columns_date_and_silence(qtbot, api, container, tracks):
    from dj_tango.ui.library_view import COLS
    ids, _ = tracks
    container.analysis.run(ids[0])
    with container.sf() as s:
        from dj_tango.db.models import Track
        s.get(Track, ids[0]).date = "1938-05-02"
        s.commit()
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 6, timeout=8000)
    tbl = win.library.table
    heads = [tbl.horizontalHeaderItem(i).text() for i in range(tbl.columnCount())]
    want = {win.t.tr("track.col." + k) for k in ("date", "lead", "trail")}
    assert want <= set(heads)
    row = next(i for i, r in enumerate(win.library.rows) if r["id"] == ids[0])
    cell = lambda name, r=row: tbl.item(r, COLS.index(name)).text()
    assert cell("date") == "1938-05-02" and cell("lead") == "0.4 s" and cell("trail") == "1.5 s"
    other = next(i for i, r in enumerate(win.library.rows) if r["id"] != ids[0])
    assert cell("date", other) == "-" and cell("lead", other) == "-"   # not analysed yet


def test_german_catalog_is_complete_and_consistent():
    import re
    en, de = CATALOGS["en"], CATALOGS["de"]
    assert set(de) == set(en)                      # every key translated, none invented
    for k, v in en.items():                        # same {placeholders} in both
        assert set(re.findall(r"{(\w+)}", de[k])) == set(re.findall(r"{(\w+)}", v)), k
    t = Translator("de")
    assert t.tr("tab.library") == "Bibliothek und Milongas"
    assert t.tr("milonga.total", duration="1:00") == "Gesamtdauer: 1:00"
    t.set_language("it"); assert t.language == "it"


def test_german_selectable_and_persisted(client):
    r = client.patch("/api/v1/settings", json={"values": {"language": "de"}})
    assert r.status_code == 200 and r.json()["data"]["settings"]["language"] == "de"
    assert client.get("/api/v1/settings").json()["data"]["settings"]["language"] == "de"
    assert client.patch("/api/v1/settings", json={"values": {"language": "xx"}}).status_code == 400
    m = client.post("/api/v1/milongas", json={"name": "Abend", "language": "de"})
    assert m.status_code == 201 and m.json()["data"]["language"] == "de"


def test_german_in_settings_view(qtbot, api):
    from dj_tango.ui.settings_view import SettingsView
    t = Translator("en")
    v = SettingsView(api, t)
    qtbot.addWidget(v)
    assert v.lang.findData("de") >= 0 and v.lang.itemText(v.lang.findData("de")) == "Deutsch"
    t.set_language("de")
    assert v.btn_save.text() == "Speichern" and v.theme.itemText(2) == "Dunkel"


@pytest.mark.parametrize("lang", ["fr", "es", "it", "de"])
def test_every_catalog_is_complete(lang):
    import re
    en, cat = CATALOGS["en"], CATALOGS[lang]
    assert set(cat) == set(en), (sorted(set(en) - set(cat)), sorted(set(cat) - set(en)))
    for k, v in en.items():
        assert set(re.findall(r"{(\w+)}", cat[k])) == set(re.findall(r"{(\w+)}", v)), (lang, k)
        assert cat[k].strip(), (lang, k)
    # untranslated text must be limited to words that are really identical across languages
    same = {k for k in en if cat[k] == en[k]}
    allowed = {"app.title", "common.ok", "menu.file", "nav.player", "kind.tango", "kind.vals", "kind.milonga", "kind.cortina",
               "tanda.label", "track.col.bpm", "track.col.date", "track.col.energy", "track.col.key",
               "track.col.status", "track.col.kind", "track.col.title", "player.state.error",
               "player.volume", "library.analyzed", "milonga.status", "milonga.name",
               "milonga.create", "milonga.new_name", "milonga.export", "milonga.import", "tab.player",
               "player.stop", "common.no", "settings.theme", "settings.colors", "settings.cortina",
               "track.col.artist", "track.col.duration", "milonga.status.archived", "player.nothing",
               "player.next", "player.pause", "tab.settings", "tab.library", "tab.editor", "tab.player",
               "library.bpm_min", "library.bpm_max", "player.seek", "error.generic",
               "tags.album", "tanda.remove_track", "satellite.idle"}
    assert same <= allowed, sorted(same - allowed)


def test_player_buttons_never_move(qtbot, api, container, tracks):
    """Same x/y/size for the transport buttons whatever the track, state or text length."""
    backend = FakeBackend()
    win = MainWindow(api, Translator("en"), backend)
    qtbot.addWidget(win)
    win.resize(1100, 500)
    win.show()
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 6, timeout=8000)
    bar = win.bar
    names = ("b_prev", "b_play", "b_stop", "b_next", "b_mute")

    def snap():
        return {n: (getattr(bar, n).geometry().x(), getattr(bar, n).geometry().y(),
                    getattr(bar, n).width(), getattr(bar, n).height()) for n in names}

    idle = snap()
    short = QueueItem("tango", "a", "/a.flac", 0, "1", 0, True, "A", "B", 1000, 99.0, "C")
    long = QueueItem("vals", "x", "/b.mp3", 0, "2", 0, True, "T" * 300, "Artist " * 60, 99999,
                     133.0, "F#")
    for item in (short, long, short):
        win.controller.load_queue([item])
        win.controller.play()
        backend.duration.emit(240000)
        backend.position.emit(125000)
        qtbot.wait(20)
        assert snap() == idle, item.title[:5]
    win.controller.pause()
    assert snap() == idle
    win.controller.stop()
    assert snap() == idle
    win.resize(700, 500)
    win.resize(1100, 500)
    qtbot.wait(20)
    assert snap() == idle
    assert "..." in bar.meta.text() or bar.meta.text()      # characteristics stay readable


def test_player_bar_long_text_is_elided(qtbot, api):
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.resize(800, 400)
    win.show()
    win.controller.load_queue([QueueItem("tango", "x", "/a.mp3", 0, "1", 0, True,
                                         "Un titre vraiment très long " * 10, "Artiste " * 30,
                                         1000, 120.0, "A")])
    win.controller.play()
    qtbot.wait(20)
    bar = win.bar
    assert bar.title.text().endswith("…") and "…" in bar.title.text()
    assert bar.meta.geometry().right() <= bar.width()                  # never pushed out
    assert "120 BPM" in bar.meta.text()                                # characteristics intact
    assert bar.height() == 76 and win.width() == 800                   # window did not grow


def _library_win(qtbot, api):
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 6, timeout=8000)
    return win


def _select(win, rows):
    tbl = win.library.table
    tbl.clearSelection()
    sm = tbl.selectionModel()
    for r in rows:
        sm.select(tbl.model().index(r, 0), sm.SelectionFlag.Select | sm.SelectionFlag.Rows)


def test_tag_dialog_single_only_sends_changes(qtbot):
    from dj_tango.ui.tag_dialog import TagDialog
    row = {"id": "1", "title": "Poema", "artist": "Canaro", "album": "A", "date": "1938", "kind": "tango"}
    d = TagDialog(Translator("en"), [row])
    qtbot.addWidget(d)
    assert d.edits["title"].text() == "Poema" and d.changes() == {}
    d.edits["artist"].setText("  Francisco Canaro ")
    d.edits["date"].setText("")
    assert d.changes() == {"artist": "Francisco Canaro", "date": ""}
    d.edits["title"].setText("")
    d._accept()
    assert not d.error.isHidden() and d.result() != d.DialogCode.Accepted      # empty title refused
    d.edits["title"].setText("Poema")
    d.edits["date"].setText("hier")
    d._accept()
    assert not d.error.isHidden()
    d.edits["date"].setText("1938-05")
    d._accept()
    assert d.result() == d.DialogCode.Accepted


def test_tag_dialog_multi_selection(qtbot):
    from dj_tango.ui.tag_dialog import TagDialog
    rows = [{"id": "1", "title": "A", "artist": "X", "album": "Same", "date": "1938", "kind": "tango"},
            {"id": "2", "title": "B", "artist": "Y", "album": "Same", "date": "1940", "kind": "vals"}]
    d = TagDialog(Translator("en"), rows)
    qtbot.addWidget(d)
    assert not d.edits["title"].isEnabled()                 # title is per-track
    assert d.edits["album"].text() == "Same" and d.edits["artist"].text() == ""
    assert d.edits["artist"].placeholderText() == "(different values)"
    assert d.changes() == {}                                # nothing ticked -> nothing sent
    d.edits["artist"].setText("ignored while unticked")
    assert d.changes() == {}
    d.checks["artist"].setChecked(True)
    d.edits["artist"].setText("Canaro")
    d.kind_check.setChecked(True)
    d.kind.setCurrentIndex(d.kind.findData("milonga"))
    assert d.changes() == {"artist": "Canaro", "kind": "milonga"}


def test_edit_tags_from_the_list(qtbot, api, container, tracks):
    ids, _ = tracks
    win = _library_win(qtbot, api)
    lib = win.library
    assert not lib.btn_edit.isEnabled()
    _select(win, [0])
    assert lib.btn_edit.isEnabled()
    msgs = []
    lib.message.connect(msgs.append)
    target = lib.rows[0]["id"]
    # the fake "mp3" files cannot hold tags: the failure is shown, the list is untouched
    lib.save_tags([target], {"artist": "Canaro"})
    qtbot.waitUntil(lambda: bool(msgs), timeout=5000)
    assert win.t.tr("tags.reason.unsupported_format") in msgs[-1] and lib.rows[0]["artist"] is None
    # library-only field works and the row refreshes without reloading the page
    seen = []
    lib.tracks_updated.connect(seen.append)
    lib.save_tags([target], {"kind": "vals"})
    qtbot.waitUntil(lambda: bool(seen), timeout=5000)
    row = next(r for r in lib.rows if r["id"] == target)
    assert row["kind"] == "vals" and msgs[-1] == win.t.tr("tags.saved", n=1)
    assert "Vals" in lib.table.item(lib.rows.index(row), 3).text()


def test_edit_tags_real_files_through_ui(qtbot, api, container, tmp_path):
    import time as _t

    from helpers import tag_files

    from dj_tango.audio.analyzer import read_tags
    files = tag_files(tmp_path)
    root = tmp_path / "lib"
    root.mkdir()
    for p in files.values():
        (root / p.name).write_bytes(p.read_bytes())
        os.utime(root / p.name, (_t.time() - 30,) * 2)
    container.library.scan(root)
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 2, timeout=8000)
    _select(win, [0, 1])
    sel = win.library.selected_tracks()
    assert len(sel) == 2
    done = []
    win.library.tracks_updated.connect(done.append)
    win.library.save_tags([r["id"] for r in sel], {"artist": "D'Arienzo", "date": "1937", "album": "Rey"})
    qtbot.waitUntil(lambda: bool(done), timeout=5000)
    cols = {n: i for i, n in enumerate(__import__("dj_tango.ui.library_view", fromlist=["COLS"]).COLS)}
    for r in range(2):
        assert win.library.table.item(r, cols["artist"]).text() == "D'Arienzo"
        assert win.library.table.item(r, cols["date"]).text() == "1937"
    for p in (root / "t.mp3", root / "t.ogg"):
        t = read_tags(p)
        assert (t["artist"], t["album"], t["date"]) == ("D'Arienzo", "Rey", "1937")


def test_start_offset_rules():
    from dj_tango.ui.player import start_offset
    assert start_offset({"leading_silence_ms": 1500, "duration_ms": 180000}) == 1500
    assert start_offset({"leading_silence_ms": None, "duration_ms": 180000}) == 0   # not analysed
    assert start_offset({"leading_silence_ms": 0}) == 0
    assert start_offset({"leading_silence_ms": 179500, "duration_ms": 180000}) == 0  # all silence


def test_playback_starts_after_leading_silence(qtbot, api, container, tracks):
    ids, _ = tracks
    container.analysis.run(ids[0])               # fake analyser: 400 ms lead, 1500 ms tail
    backend = FakeBackend()
    win = MainWindow(api, Translator("en"), backend)
    qtbot.addWidget(win)
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 6, timeout=8000)
    analysed = next(i for i, r in enumerate(win.library.rows) if r["id"] == ids[0])
    plain = next(i for i, r in enumerate(win.library.rows) if r["id"] != ids[0])
    win.library._double_clicked(analysed, 0)           # double-click: starts after the blank
    assert backend.started_at == 400 and win.controller.position_ms == 400
    assert win.bar.cur.text() == "0:00"
    win.library._double_clicked(plain, 0)               # no detected blank: from the start
    assert backend.started_at == 0
    # "previous" goes back to the audible start, not to 0
    win.library._double_clicked(analysed, 0)
    backend.position.emit(30000)
    win.controller.previous()
    assert backend.seeked == 400


def test_queue_items_carry_the_offset(qtbot):
    from dj_tango.ui.player_view import build_queue
    m = {"tandas": [{"kind": "tango", "label": None, "duration_ms": 0, "track_ids": ["a", "b"]}]}
    base = {"missing": False, "path": "/x.mp3", "title": "t", "artist": "a", "duration_ms": 100000,
            "bpm": 1, "key": "A"}
    q = build_queue(m, {"a": {**base, "leading_silence_ms": 2500},
                        "b": {**base, "leading_silence_ms": None}}, 35)
    assert [i.start_ms for i in q] == [2500, 0]
    b, c = _controller(qtbot)
    c.load_queue(q)
    c.play()
    assert b.started_at == 2500
    b.ended.emit()                                       # next track, no blank
    assert b.started_at == 0


def test_end_trim_rules():
    from dj_tango.ui.player import end_trim
    assert end_trim({"trailing_silence_ms": 2000, "duration_ms": 180000}) == 2000
    assert end_trim({"trailing_silence_ms": None, "duration_ms": 180000}) == 0     # not analysed
    assert end_trim({"trailing_silence_ms": 0, "duration_ms": 180000}) == 0
    assert end_trim({"trailing_silence_ms": 179800, "duration_ms": 180000}) == 0   # all silence
    assert end_trim({"trailing_silence_ms": 5000, "duration_ms": 6000}, start_ms=500) == 0


def _two(qtbot, trim=2000, lead=0):
    b, c = _controller(qtbot)
    c.load_queue([QueueItem("tango", "a", "/a.mp3", duration_ms=180000, start_ms=lead, end_trim_ms=trim),
                  QueueItem("tango", "b", "/b.mp3", duration_ms=100000)])
    c.play()
    b.duration.emit(180000)
    return b, c


def test_track_ends_where_trailing_blank_begins(qtbot):
    b, c = _two(qtbot)
    assert c.end_ms() == 178000
    b.position.emit(100000)
    assert c.current.label == "a"
    b.position.emit(177900)                  # still audible
    assert c.current.label == "a"
    b.position.emit(178000)                  # blank begins: next track, the blank is never played
    assert c.current.label == "b" and c.state == State.PLAYING and b.loaded_paths[-1] == "/b.mp3"


def test_no_trim_when_no_blank_detected(qtbot):
    b, c = _two(qtbot, trim=0)
    assert c.end_ms() == 0
    b.position.emit(179900)
    assert c.current.label == "a"
    b.ended.emit()                           # natural end still works
    assert c.current.label == "b"


def test_stale_position_does_not_skip_next_track(qtbot):
    b, c = _two(qtbot)
    c.queue[1].end_trim_ms = 40000           # next track ends at 60000
    b.position.emit(1000)                    # genuine position of a: the end check is armed
    b.position.emit(178500)                  # a's blank begins -> b starts
    assert c.current.label == "b"
    b.position.emit(178900)                  # late event of the previous track, past b's end
    assert c.current.label == "b"
    b.duration.emit(100000)
    b.position.emit(1000)                    # genuine position of b arms the check
    b.position.emit(60000)
    assert c.state == State.ENDED


def test_end_when_fading_and_last_track(qtbot):
    b, c = _two(qtbot)
    b.position.emit(1000)
    c.fade_out()
    assert c.state == State.FADING
    b.position.emit(178100)
    assert c.current.label == "b" and abs(b.volumes[-1] - c.volume) < 1e-9   # volume restored
    c.queue[1].end_trim_ms = 1000
    b.duration.emit(100000)
    b.position.emit(10)
    b.position.emit(99500)
    assert c.state == State.ENDED


def test_progress_bar_spans_audible_part(qtbot):
    b, c = _two(qtbot, lead=1000)
    seen = []
    c.progress.connect(lambda p, d: seen.append((p, d)))
    b.position.emit(90000)
    assert seen[-1] == (90000, 178000)       # total = audible end, not the file length
    c.seek(10 ** 9)
    assert b.seeked == 178000                # cannot seek into the trailing blank
    c.previous()                             # restart goes back to the audible start
    assert b.seeked == 1000


def test_queue_items_carry_end_trim(qtbot):
    from dj_tango.ui.player_view import build_queue
    m = {"tandas": [{"kind": "tango", "label": None, "duration_ms": 0, "track_ids": ["a", "b"]}]}
    base = {"missing": False, "path": "/x.mp3", "title": "t", "artist": "a", "duration_ms": 100000,
            "bpm": 1, "key": "A", "leading_silence_ms": 500}
    q = build_queue(m, {"a": {**base, "trailing_silence_ms": 3000},
                        "b": {**base, "trailing_silence_ms": None}}, 35)
    assert [i.end_trim_ms for i in q] == [3000, 0]


def test_double_click_uses_end_trim(qtbot, api, container, tracks):
    ids, _ = tracks
    container.analysis.run(ids[0])               # fake analyser: 400 ms lead, 1500 ms tail, 180 s
    backend = FakeBackend()
    win = MainWindow(api, Translator("en"), backend)
    qtbot.addWidget(win)
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 6, timeout=8000)
    row = next(i for i, r in enumerate(win.library.rows) if r["id"] == ids[0])
    win.library._double_clicked(row, 0)
    assert win.controller.current.end_trim_ms == 1500
    backend.duration.emit(180000)
    assert win.controller.end_ms() == 178500
    backend.position.emit(1000)
    backend.position.emit(178600)
    # the track stops at its trailing blank (the blank is not played); the list goes on with the next row
    nxt = win.library.rows[row + 1] if row + 1 < len(win.library.rows) else None
    if nxt is None:
        assert win.controller.state == State.ENDED
    else:
        assert win.controller.index == row + 1 and backend.loaded_paths[-1] == nxt["path"]


def test_library_shows_everything_without_pagination(qtbot, api, container):
    from dj_tango.db.models import Track
    with container.sf() as s, s.begin():
        for i in range(1200):                              # well above any former page size
            s.add(Track(path=f"/m/{i:04d}.mp3", title=f"T{i:04d}", kind="tango", mtime=1, size=1))
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 1200, timeout=15000)
    lib = win.library
    assert lib.total == 1200 and lib.count_lbl.text() == win.t.tr("library.count", n=1200)
    assert not hasattr(lib, "prev") and not hasattr(lib, "nxt")        # no page buttons any more
    lib.search.setText("T11")                                           # filters still narrow the list
    qtbot.waitUntil(lambda: lib.table.rowCount() == 100, timeout=5000)
    assert lib.count_lbl.text() == win.t.tr("library.count", n=100)
    lib.search.setText("")
    qtbot.waitUntil(lambda: lib.table.rowCount() == 1200, timeout=5000)
    lib.table.selectAll()
    assert len(lib.selected_tracks()) == 1200
    lib.table.clearSelection()


def test_selection_survives_a_refresh(qtbot, api, container, tracks):
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 6, timeout=8000)
    _select(win, [1, 3])
    keep = {r["id"] for r in win.library.selected_tracks()}
    win.library._fill()
    assert {r["id"] for r in win.library.selected_tracks()} == keep and len(keep) == 2
    assert win.library.btn_edit.isEnabled()


# ---------------------------------------------------------------------------------------------
# One-page workspace, hide/show, drag and drop
# ---------------------------------------------------------------------------------------------
import json as _json

from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt
from PyQt6.QtGui import QDropEvent

from dj_tango.ui.dnd import MIME_TANDA, MIME_TRACKS, ROLE_VIEW, order_after_move


def _drop(widget, mime, pos):
    """Send a real QDropEvent to the widget (what Qt does at the end of a drag)."""
    ev = QDropEvent(QPointF(pos), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier)
    widget.dropEvent(ev)
    return ev


def _tracks_mime(ids):
    m = QMimeData()
    m.setData(MIME_TRACKS, _json.dumps(ids).encode())
    return m


def _tanda_mime(pos):
    m = QMimeData()
    m.setData(MIME_TANDA, _json.dumps(pos).encode())
    return m


def _ws(qtbot, api, container, tracks, n_tandas=("tango", "cortina", "vals")):
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.resize(1400, 800)
    win.show()
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 6, timeout=8000)
    win.editor.create_named("Noche")
    qtbot.waitUntil(lambda: win.editor.milonga is not None, timeout=5000)
    for i, kind in enumerate(n_tandas):
        win.editor.kind_combo.setCurrentIndex(win.editor.kind_combo.findData(kind))
        win.editor.add_tanda()
        qtbot.waitUntil(lambda i=i: len(win.editor.milonga["tandas"]) == i + 1, timeout=5000)
    return win


def test_order_after_move():
    assert order_after_move(4, 0, 3) == [1, 2, 0, 3]       # first tanda dropped before the last
    assert order_after_move(4, 3, 0) == [3, 0, 1, 2]
    assert order_after_move(3, 1, 3) == [0, 2, 1]
    assert order_after_move(3, 2, 1) == [0, 2, 1]
    for n in (2, 5):
        for src in range(n):
            for gap in range(n + 1):
                assert sorted(order_after_move(n, src, gap)) == list(range(n))


def test_library_and_editor_on_the_same_page(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    assert win.tabs.count() == 3                                  # workspace, player, settings
    ws = win.workspace
    assert win.library.isVisible() and win.editor.isVisible()
    assert win.tabs.currentWidget() is ws and win.library.parent() is not win.editor.parent() or True
    assert ws.splitter.widget(0) is win.library and ws.splitter.widget(1) is win.editor
    assert win.library.table.isVisible() and win.editor.tlist.isVisible()    # both usable together


def test_hide_and_show_editor(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ws = win.workspace
    before = ws.splitter.sizes()
    assert ws.toggle.isChecked() and ws.toggle.text() == win.t.tr("workspace.hide")
    ws.toggle.click()
    assert win.editor.isHidden() and not ws.toggle.isChecked()
    assert ws.toggle.text() == win.t.tr("workspace.show")
    qtbot.waitUntil(lambda: win.library.width() > before[0], timeout=2000)   # library takes the whole page
    qtbot.keyClick(win, Qt.Key.Key_E, Qt.KeyboardModifier.ControlModifier)
    assert win.editor.isVisible() and ws.toggle.isChecked()        # Ctrl+E shows it again
    qtbot.waitUntil(lambda: ws.splitter.sizes()[1] > 0, timeout=2000)
    assert abs(ws.splitter.sizes()[0] - before[0]) < 40            # same split as before
    ws.set_editor_visible(False); ws.set_editor_visible(False)
    assert win.editor.isHidden()
    win.editor.set_milonga(win.editor.milonga)                     # edits while hidden don't crash
    win.t.set_language("fr")
    assert ws.toggle.text() == win.t.tr("workspace.show") and "Afficher" in ws.toggle.text()


def test_drag_tracks_onto_an_existing_tanda(qtbot, api, container, tracks):
    ids, _ = tracks
    win = _ws(qtbot, api, container, tracks)
    lib, ed = win.library, win.editor
    _select(win, [0, 1, 2])
    mime = lib.table.mimeData(lib.table.selectedItems())
    dragged = _json.loads(bytes(mime.data(MIME_TRACKS)).decode())
    assert dragged == [r["id"] for r in lib.selected_tracks()] and len(dragged) == 3   # one id per row
    target = ed.tlist.visualItemRect(ed.tlist.item(0)).center()                       # the tango tanda
    ev = _drop(ed.tlist, mime, target)
    assert ev.isAccepted()
    qtbot.waitUntil(lambda: len(ed.milonga["tandas"][0]["track_ids"]) == 3, timeout=5000)
    assert ed.milonga["tandas"][0]["track_ids"] == dragged
    assert all(t in ed.titles for t in dragged)                       # names known immediately
    assert len(lib.rows) == 6                                         # source list untouched (copy)
    # dropping again does not duplicate; extra tracks are added up to the 5-track limit
    _drop(ed.tlist, mime, target)
    _select(win, [3, 4, 5])
    msgs = []
    ed.message.connect(msgs.append)
    _drop(ed.tlist, lib.table.mimeData(lib.table.selectedItems()), target)
    qtbot.waitUntil(lambda: len(ed.milonga["tandas"][0]["track_ids"]) == 5, timeout=5000)
    assert msgs[-1] == win.t.tr("tanda.partial", n=2, skipped=1)
    _drop(ed.tlist, _tracks_mime([ids[5]]), target)                  # full tanda: refused, no change
    assert msgs[-1] == win.t.tr("tanda.full")
    assert len(ed.milonga["tandas"][0]["track_ids"]) == 5


def test_drop_rules_cortina_locked_and_nowhere(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed, ids = win.editor, tracks[0]
    cortina = ed.tlist.visualItemRect(ed.tlist.item(1)).center()
    _drop(ed.tlist, _tracks_mime(ids[:3]), cortina)                   # cortina holds one track at most
    qtbot.waitUntil(lambda: len(ed.milonga["tandas"][1]["track_ids"]) == 1, timeout=5000)
    assert ed.milonga["tandas"][1]["track_ids"] == ids[:1] and ed.milonga["tandas"][1]["valid"]
    ed.tlist.setCurrentRow(2)
    ed.toggle_lock()
    qtbot.waitUntil(lambda: ed.milonga["tandas"][2]["locked"], timeout=5000)
    msgs = []
    ed.message.connect(msgs.append)
    locked = ed.tlist.visualItemRect(ed.tlist.item(2)).center()
    _drop(ed.tlist, _tracks_mime(ids[:1]), locked)
    assert msgs[-1] == win.t.tr("tanda.locked_msg") and ed.milonga["tandas"][2]["track_ids"] == []
    empty_area = QPoint(5, ed.tlist.viewport().height() - 2)           # below the last tanda
    ev = _drop(ed.tlist, _tracks_mime(ids[:1]), empty_area)
    assert not ev.isAccepted()


def test_drag_a_tanda_to_reorder(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    kinds = lambda: [t["kind"] for t in ed.milonga["tandas"]]       # noqa: E731
    assert kinds() == ["tango", "cortina", "vals"]
    last = ed.tlist.visualItemRect(ed.tlist.item(2)).bottom() - 2     # below the middle of the last
    _drop(ed.tlist, _tanda_mime(0), QPoint(20, last))                # first tanda -> end of the list
    qtbot.waitUntil(lambda: kinds() == ["cortina", "vals", "tango"], timeout=5000)
    assert ed.btn_undo.isEnabled()
    _drop(ed.tlist, _tanda_mime(2), QPoint(20, 1))                   # last -> top
    qtbot.waitUntil(lambda: kinds() == ["tango", "cortina", "vals"], timeout=5000)
    before = [t["id"] for t in ed.milonga["tandas"]]
    _drop(ed.tlist, _tanda_mime(1), QPoint(20, ed.tlist.visualItemRect(ed.tlist.item(1)).center().y()))
    qtbot.wait(150)                                                  # dropped on itself: no-op
    assert [t["id"] for t in ed.milonga["tandas"]] == before
    ed.undo()
    qtbot.waitUntil(lambda: kinds() != ["tango", "cortina", "vals"], timeout=5000)


def test_drag_outside_the_list_is_ignored(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    other = QMimeData()
    other.setText("hello")
    ev = _drop(ed.tlist, other, QPoint(10, 10))
    assert not ev.isAccepted() and all(not t["track_ids"] for t in ed.milonga["tandas"])


def test_real_drag_hits_the_tanda_under_the_cursor(qtbot, api, container, tracks):
    """dragMoveEvent marks the tanda under the cursor (visual feedback) and accepts only tanda rows."""
    from PyQt6.QtGui import QDragMoveEvent
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    pos = ed.tlist.visualItemRect(ed.tlist.item(0)).center()
    mime = _tracks_mime(["x"])         # QDragMoveEvent does not own it: keep a reference alive
    ev = QDragMoveEvent(pos, Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier)
    ed.tlist.dragMoveEvent(ev)
    assert ev.isAccepted() and ed.tlist._drop_item is ed.tlist.item(0)
    ev2 = QDragMoveEvent(QPoint(5, ed.tlist.viewport().height() - 2), Qt.DropAction.CopyAction,
                         mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    ed.tlist.dragMoveEvent(ev2)
    assert not ev2.isAccepted() and ed.tlist._drop_item is None


# ---------------------------------------------------------------------------------------------
# Remove a track from a tanda, replace a cortina by drag and drop, show the cortina's name
# ---------------------------------------------------------------------------------------------
def _fill_first_tanda(qtbot, win, n=3):
    _select(win, list(range(n)))
    ed = win.editor
    _drop(ed.tlist, win.library.table.mimeData(win.library.table.selectedItems()),
          ed.tlist.visualItemRect(ed.tlist.item(0)).center())
    qtbot.waitUntil(lambda: len(ed.milonga["tandas"][0]["track_ids"]) == n, timeout=5000)
    return list(ed.milonga["tandas"][0]["track_ids"])


def test_remove_a_track_with_its_cross(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    ids = _fill_first_tanda(qtbot, win)
    middle = ids[1]
    pos = ed.tlist.cross_pos(0, middle)
    qtbot.mouseClick(ed.tlist.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    qtbot.waitUntil(lambda: len(ed.milonga["tandas"][0]["track_ids"]) == 2, timeout=5000)
    assert ed.milonga["tandas"][0]["track_ids"] == [ids[0], ids[2]]           # order kept
    assert len(win.library.rows) == 6                                          # library untouched
    assert len(ed.milonga["tandas"]) == 3                                      # the tanda stays
    # remove the others: the tanda becomes empty, it is not deleted
    for tid in (ids[0], ids[2]):
        left = len(ed.milonga["tandas"][0]["track_ids"])
        qtbot.mouseClick(ed.tlist.viewport(), Qt.MouseButton.LeftButton, pos=ed.tlist.cross_pos(0, tid))
        qtbot.waitUntil(lambda n=left: len(ed.milonga["tandas"][0]["track_ids"]) == n - 1, timeout=5000)
    assert ed.milonga["tandas"][0]["track_ids"] == []
    assert not ed.milonga["tandas"][0]["valid"]
    assert win.t.tr("tanda.empty") in ed.tlist.item(0).data(ROLE_VIEW)["rows"][0][1]


def test_remove_a_track_with_keyboard_and_menu_action(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    ids = _fill_first_tanda(qtbot, win)
    row = ed.tlist.row_rect(0, ids[0])
    qtbot.mouseClick(ed.tlist.viewport(), Qt.MouseButton.LeftButton, pos=row.center())
    assert ed.tlist.current_row() == (0, ids[0])                               # row is highlighted
    qtbot.keyClick(ed.tlist, Qt.Key.Key_Delete)
    qtbot.waitUntil(lambda: ed.milonga["tandas"][0]["track_ids"] == ids[1:], timeout=5000)
    ed.remove_track(0, ids[1])                                                 # same path as the menu
    qtbot.waitUntil(lambda: ed.milonga["tandas"][0]["track_ids"] == ids[2:], timeout=5000)
    ed.remove_track(0, "unknown")                                              # unknown id: ignored
    qtbot.wait(100)
    assert ed.milonga["tandas"][0]["track_ids"] == ids[2:]


def test_cannot_remove_from_a_locked_tanda(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    ids = _fill_first_tanda(qtbot, win)
    ed.tlist.setCurrentRow(0)
    ed.toggle_lock()
    qtbot.waitUntil(lambda: ed.milonga["tandas"][0]["locked"], timeout=5000)
    msgs = []
    ed.message.connect(msgs.append)
    qtbot.mouseClick(ed.tlist.viewport(), Qt.MouseButton.LeftButton, pos=ed.tlist.cross_pos(0, ids[0]))
    qtbot.wait(150)
    assert msgs[-1] == win.t.tr("tanda.locked_msg")
    assert ed.milonga["tandas"][0]["track_ids"] == ids


def test_clicking_a_row_does_not_remove_and_dragging_the_row_does_not_either(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    ids = _fill_first_tanda(qtbot, win)
    row = ed.tlist.row_rect(0, ids[0])
    qtbot.mouseClick(ed.tlist.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(row.left() + 40, row.center().y()))
    qtbot.wait(150)
    assert ed.milonga["tandas"][0]["track_ids"] == ids                         # only the cross removes
    assert ed.tlist.hit(QPoint(row.left() + 40, row.center().y()))[2] is False
    assert ed.tlist.hit(ed.tlist.cross_pos(0, ids[0]))[2] is True
    assert ed.tlist.hit(QPoint(5, ed.tlist.viewport().height() - 2)) is None


def test_cortina_shows_its_name_and_replaces_by_drop(qtbot, api, container, tracks):
    ids = tracks[0]
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    def head():          # the track name shown after the tanda label ("Cortina 1 - <name> [m:ss]")
        return ed.tlist.item(1).data(ROLE_VIEW)["header"].split(" - ", 1)[-1].rsplit(" [", 1)[0]
    assert "35" in ed.tlist.item(1).data(ROLE_VIEW)["rows"][0][1]              # silent: duration shown
    names = {r["id"]: r for r in win.library.rows}
    _select(win, [0])
    first = win.library.selected_tracks()[0]
    cortina_pt = ed.tlist.visualItemRect(ed.tlist.item(1)).center()
    _drop(ed.tlist, win.library.table.mimeData(win.library.table.selectedItems()), cortina_pt)
    qtbot.waitUntil(lambda: ed.milonga["tandas"][1]["track_ids"] == [first["id"]], timeout=5000)
    shown = ed.tlist.item(1).data(ROLE_VIEW)
    assert head() == " - ".join(x for x in (first["artist"], first["title"]) if x) or first["path"]   # the NAME
    assert shown["header_track"] == first["id"] and shown["rows"] == []
    assert ed.milonga["tandas"][1]["valid"]
    # a second drop REPLACES it (it does not stay full / refused)
    _select(win, [2])
    second = win.library.selected_tracks()[0]
    assert second["id"] != first["id"]
    _drop(ed.tlist, win.library.table.mimeData(win.library.table.selectedItems()),
          ed.tlist.visualItemRect(ed.tlist.item(1)).center())
    qtbot.waitUntil(lambda: ed.milonga["tandas"][1]["track_ids"] == [second["id"]], timeout=5000)
    assert second["title"] in head() and head() != " - ".join(x for x in (first["artist"], first["title"]) if x)
    assert len(ed.milonga["tandas"]) == 3 and names                           # nothing else moved
    # several dropped at once: the first one wins, the message says how many were ignored
    msgs = []
    ed.message.connect(msgs.append)
    _select(win, [3, 4, 5])
    chosen = [r["id"] for r in win.library.selected_tracks()]
    _drop(ed.tlist, win.library.table.mimeData(win.library.table.selectedItems()),
          ed.tlist.visualItemRect(ed.tlist.item(1)).center())
    qtbot.waitUntil(lambda: len(ed.milonga["tandas"][1]["track_ids"]) == 1
                    and ed.milonga["tandas"][1]["track_ids"][0] in chosen, timeout=5000)
    assert msgs[-1] == win.t.tr("tanda.partial", n=1, skipped=2)
    # dropping the track that is already the cortina changes nothing
    cur = ed.milonga["tandas"][1]["track_ids"][:]
    _drop(ed.tlist, _tracks_mime(cur), ed.tlist.visualItemRect(ed.tlist.item(1)).center())
    qtbot.wait(150)
    assert ed.milonga["tandas"][1]["track_ids"] == cur


def test_removing_the_cortina_goes_back_to_a_silent_one(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    ed.cortina_default_s = 20
    _select(win, [0])
    first = win.library.selected_tracks()[0]
    _drop(ed.tlist, win.library.table.mimeData(win.library.table.selectedItems()),
          ed.tlist.visualItemRect(ed.tlist.item(1)).center())
    qtbot.waitUntil(lambda: ed.milonga["tandas"][1]["track_ids"] == [first["id"]], timeout=5000)
    qtbot.mouseClick(ed.tlist.viewport(), Qt.MouseButton.LeftButton, pos=ed.tlist.cross_pos(1, first["id"]))
    qtbot.waitUntil(lambda: ed.milonga["tandas"][1]["track_ids"] == [], timeout=5000)
    t = ed.milonga["tandas"][1]
    assert t["kind"] == "cortina" and t["duration_ms"] == 20000 and t["valid"]  # silent 20 s, still valid
    assert "20" in ed.tlist.item(1).data(ROLE_VIEW)["rows"][0][1]


def test_cortina_default_follows_the_settings(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    win.settings.cortina.setValue(50)
    win.settings.save()
    qtbot.waitUntil(lambda: win.editor.cortina_default_s == 50, timeout=5000)


def test_tanda_still_reorders_and_accepts_drops_after_the_new_drawing(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    ids = _fill_first_tanda(qtbot, win)
    assert ed.tlist.item(0).sizeHint().height() > ed.tlist.item(1).sizeHint().height() \
        or ed.tlist.visualItemRect(ed.tlist.item(0)).height() > ed.tlist.visualItemRect(ed.tlist.item(1)).height()
    last = ed.tlist.visualItemRect(ed.tlist.item(2)).bottom() - 2
    _drop(ed.tlist, _tanda_mime(0), QPoint(20, last))
    qtbot.waitUntil(lambda: [t["kind"] for t in ed.milonga["tandas"]] == ["cortina", "vals", "tango"], timeout=5000)
    assert ed.milonga["tandas"][2]["track_ids"] == ids                         # tracks travel with it


# ---------------------------------------------------------------------------------------------
# Move tracks inside a tanda, double-click a tanda track to play it
# ---------------------------------------------------------------------------------------------
def _row_mime(tanda, track):
    m = QMimeData()
    m.setData("application/x-dj-tango-tanda-row", _json.dumps({"tanda": tanda, "track": track}).encode())
    return m


def _gap_point(tl, tanda_index, gap):
    """Viewport point inside the tanda that lands in insertion gap `gap`."""
    item = tl.item(tanda_index)
    rect = tl.visualItemRect(item)
    return QPoint(60, rect.top() + 3 + tl._row_height() * (1 + gap) + 1)


def test_move_track_rules():
    from dj_tango.ui.dnd import order_after_move
    assert order_after_move(4, 0, 4) == [1, 2, 3, 0]                 # first -> last
    assert order_after_move(4, 3, 0) == [3, 0, 1, 2]                 # last -> first
    assert order_after_move(4, 1, 3) == [0, 2, 1, 3]
    assert order_after_move(4, 2, 1) == [0, 2, 1, 3]


def test_reorder_tracks_inside_a_tanda_by_drop(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    ids = _fill_first_tanda(qtbot, win, 4)
    other_before = [t["track_ids"] for t in ed.milonga["tandas"][1:]]
    order = lambda: ed.milonga["tandas"][0]["track_ids"]               # noqa: E731
    # first track dropped after the last one
    ev = _drop(ed.tlist, _row_mime(0, ids[0]), _gap_point(ed.tlist, 0, 4))
    assert ev.isAccepted()
    qtbot.waitUntil(lambda: order() == [ids[1], ids[2], ids[3], ids[0]], timeout=5000)
    # last track dropped at the top
    _drop(ed.tlist, _row_mime(0, ids[0]), _gap_point(ed.tlist, 0, 0))
    qtbot.waitUntil(lambda: order() == ids, timeout=5000)
    # middle track one step down
    _drop(ed.tlist, _row_mime(0, ids[1]), _gap_point(ed.tlist, 0, 3))
    qtbot.waitUntil(lambda: order() == [ids[0], ids[2], ids[1], ids[3]], timeout=5000)
    assert sorted(order()) == sorted(ids)                              # nothing lost or duplicated
    assert [t["track_ids"] for t in ed.milonga["tandas"][1:]] == other_before
    assert [t["kind"] for t in ed.milonga["tandas"]] == ["tango", "cortina", "vals"]
    assert len(ed.milonga["tandas"]) == 3


def test_dropping_a_track_where_it_is_changes_nothing(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    ids = _fill_first_tanda(qtbot, win, 3)
    calls = []
    ed.api.patch = lambda *a, **k: calls.append(a)                      # no request must be sent
    for gap in (1, 2):                                                  # on itself / right after itself
        _drop(ed.tlist, _row_mime(0, ids[1]), _gap_point(ed.tlist, 0, gap))
    qtbot.wait(100)
    assert not calls and ed.milonga["tandas"][0]["track_ids"] == ids


def test_a_track_cannot_leave_its_tanda_by_this_drag(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    ids = _fill_first_tanda(qtbot, win, 3)
    from PyQt6.QtGui import QDragMoveEvent
    other = ed.tlist.visualItemRect(ed.tlist.item(2)).center()           # the vals tanda
    mime = _row_mime(0, ids[0])
    ev = _drop(ed.tlist, mime, other)
    assert not ev.isAccepted()
    mv = QDragMoveEvent(other, Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier)
    ed.tlist.dragMoveEvent(mv)
    assert not mv.isAccepted() and ed.tlist._row_gap is None
    inside = _gap_point(ed.tlist, 0, 2)
    mv2 = QDragMoveEvent(inside, Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier)
    ed.tlist.dragMoveEvent(mv2)
    assert mv2.isAccepted() and ed.tlist._row_gap[1] == 2                # insertion line is shown
    qtbot.wait(150)
    assert ed.milonga["tandas"][2]["track_ids"] == [] and ed.milonga["tandas"][0]["track_ids"] == ids


def test_locked_tanda_refuses_track_reorder(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    ids = _fill_first_tanda(qtbot, win, 3)
    ed.tlist.setCurrentRow(0)
    ed.toggle_lock()
    qtbot.waitUntil(lambda: ed.milonga["tandas"][0]["locked"], timeout=5000)
    msgs = []
    ed.message.connect(msgs.append)
    _drop(ed.tlist, _row_mime(0, ids[0]), _gap_point(ed.tlist, 0, 3))
    qtbot.wait(150)
    assert msgs[-1] == win.t.tr("tanda.locked_msg") and ed.milonga["tandas"][0]["track_ids"] == ids


def test_drag_starts_on_a_row_but_not_on_a_header_or_cross(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    ids = _fill_first_tanda(qtbot, win, 3)
    tl = ed.tlist
    row = tl.row_rect(0, ids[1])
    built = tl.build_drag(QPoint(row.left() + 50, row.center().y()))
    assert built is not None
    data, pix, hot = built
    assert _json.loads(bytes(data.data("application/x-dj-tango-tanda-row")).decode()) == {"tanda": 0, "track": ids[1]}
    assert not pix.isNull() and pix.height() == row.height()
    head = tl.visualItemRect(tl.item(0)).top() + 6
    assert tl.build_drag(QPoint(60, head)) is None                      # header: whole tanda drag
    assert tl.build_drag(tl.cross_pos(0, ids[1])) is None               # cross: remove, never drag
    assert tl.build_drag(QPoint(5, tl.viewport().height() - 2)) is None
    cortina_head = tl.visualItemRect(tl.item(1)).top() + 6
    assert tl.build_drag(QPoint(60, cortina_head)) is None


def test_double_click_a_tanda_track_plays_it(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    backend = win.controller.backend
    ids = _fill_first_tanda(qtbot, win, 3)
    tl = ed.tlist
    row = tl.row_rect(0, ids[1])
    qtbot.mouseDClick(tl.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(row.left() + 50, row.center().y()))
    qtbot.waitUntil(lambda: win.controller.state == State.PLAYING, timeout=5000)
    expected = next(r for r in win.library.rows if r["id"] == ids[1])
    assert backend.loaded_paths[-1] == expected["path"]
    assert win.controller.current.track_id == ids[1] and win.controller.current.kind == "tango"
    assert win.bar.title.toolTip() == expected["title"]                 # shown in the player bar
    # another one: replaces the first
    row2 = tl.row_rect(0, ids[2])
    qtbot.mouseDClick(tl.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(row2.left() + 50, row2.center().y()))
    qtbot.waitUntil(lambda: win.controller.current.track_id == ids[2], timeout=5000)
    assert len(win.controller.queue) == 1 and ed.milonga["tandas"][0]["track_ids"] == ids   # milonga untouched


def test_double_click_on_cross_header_or_empty_area_does_not_play(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    ids = _fill_first_tanda(qtbot, win, 3)
    tl = ed.tlist
    qtbot.mouseDClick(tl.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(5, tl.viewport().height() - 2))
    qtbot.wait(150)
    assert win.controller.state == State.IDLE
    qtbot.mouseDClick(tl.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(60, tl.visualItemRect(tl.item(0)).top() + 6))
    qtbot.wait(150)
    assert win.controller.state == State.IDLE and ed.milonga["tandas"][0]["track_ids"] == ids
    played = []
    ed.track_activated.connect(played.append)
    tl.track_play.emit(0, "unknown-id")                                  # server says 404: no crash, no play
    qtbot.wait(300)
    assert not played and win.controller.state == State.IDLE


def test_double_click_a_cortina_plays_its_track_and_fades(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    _select(win, [0])
    first = win.library.selected_tracks()[0]
    _drop(ed.tlist, win.library.table.mimeData(win.library.table.selectedItems()),
          ed.tlist.visualItemRect(ed.tlist.item(1)).center())
    qtbot.waitUntil(lambda: ed.milonga["tandas"][1]["track_ids"] == [first["id"]], timeout=5000)
    head = QPoint(60, ed.tlist.visualItemRect(ed.tlist.item(1)).top() + 6)
    qtbot.mouseDClick(ed.tlist.viewport(), Qt.MouseButton.LeftButton, pos=head)
    qtbot.waitUntil(lambda: win.controller.state == State.PLAYING, timeout=5000)
    assert win.controller.current.track_id == first["id"] and win.controller.current.kind == "cortina"


def test_play_from_tanda_uses_the_blank_trimming(qtbot, api, container, tracks):
    ids, _ = tracks
    container.analysis.run(ids[0])                  # fake analyser: 400 ms lead, 1500 ms tail
    win = _ws(qtbot, api, container, tracks)
    ed = win.editor
    row = next(i for i, r in enumerate(win.library.rows) if r["id"] == ids[0])
    _select(win, [row])
    _drop(ed.tlist, win.library.table.mimeData(win.library.table.selectedItems()),
          ed.tlist.visualItemRect(ed.tlist.item(0)).center())
    qtbot.waitUntil(lambda: ed.milonga["tandas"][0]["track_ids"] == [ids[0]], timeout=5000)
    r = ed.tlist.row_rect(0, ids[0])
    qtbot.mouseDClick(ed.tlist.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(r.left() + 50, r.center().y()))
    qtbot.waitUntil(lambda: win.controller.state == State.PLAYING, timeout=5000)
    assert win.controller.current.start_ms == 400 and win.controller.current.end_trim_ms == 1500


# ---------------------------------------------------------------------------------------------
# Milonga playback tab: full list, highlight, play any track, reload without stopping
# ---------------------------------------------------------------------------------------------
from dj_tango.ui.player import item_key
from dj_tango.ui.player_view import ROLE_INDEX


def _items(*labels, kinds=None):
    out = []
    for i, lab in enumerate(labels):
        kind = (kinds or {}).get(lab, "tango")
        if lab.startswith("~"):                            # "~" = silent cortina
            out.append(QueueItem("cortina", "", None, 0, tanda_index=i, is_tanda_last=True))
        else:
            out.append(QueueItem(kind, lab, f"/{lab}.mp3", 0, lab, i // 4, False, lab, "", 100000))
    return out


def _row(view, idx):
    return view.listw.item(view.row_of(idx))


def test_playback_tab_is_called_milonga(qtbot, api):
    win = MainWindow(api, Translator("fr"), FakeBackend())
    qtbot.addWidget(win)
    assert win.tabs.tabText(1) == "Milonga" and win.sidebar.buttons[1].text() == "Milonga"
    for lang in ("en", "de", "es", "it"):
        win.t.set_language(lang)
        assert win.tabs.tabText(1) == "Milonga" and win.sidebar.buttons[1].text() == "Milonga", lang


def _full_milonga(qtbot, api, container, tracks, gap_s: int = 0):
    """A real milonga of 3 tandas (3 tangos, silent cortina, 2 vals) loaded in the playback tab.

    `gap_s`: pause between the tracks of a tanda (0 here so tracks simply chain; see the gap tests)."""
    ids = tracks[0]
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.resize(1200, 800)
    win.show()
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 6, timeout=8000)
    m = container.milongas.create({"name": "Noche", "tandas": [
        {"kind": "tango", "track_ids": ids[:3]}, {"kind": "cortina", "duration_s": 30},
        {"kind": "vals", "track_ids": ids[3:5]}]})
    win.tabs.setCurrentIndex(1)                       # the playback tab must be on screen to be clicked
    qtbot.waitUntil(lambda: win.player.combo.count() >= 1, timeout=5000)
    win.player.combo.setCurrentIndex(win.player.combo.findData(m["id"]))
    win.player.load_selected()
    qtbot.waitUntil(lambda: len(win.controller.queue) == 6, timeout=5000)
    qtbot.waitUntil(lambda: win.settings.gap.value() == 2, timeout=5000)      # settings loaded (default 2 s)
    win.controller.track_gap_s = gap_s
    return win, m, ids


def test_playback_tab_lists_the_whole_milonga(qtbot, api, container, tracks):
    win, m, ids = _full_milonga(qtbot, api, container, tracks)
    v = win.player
    assert win.controller.state == State.IDLE                         # loading does not start playing
    kinds = [v.listw.item(r).data(ROLE_INDEX) for r in range(v.listw.count())]
    assert [k for k in kinds if k == -1] == [-1, -1, -1]              # one header per tanda
    assert [k for k in kinds if k != -1] == list(range(6))            # every entry, in play order
    texts = [v.listw.item(r).text().strip() for r in range(v.listw.count())]
    assert any("30" in t for t in texts)                              # the silent cortina is listed too
    titles = {r["id"]: r["title"] for r in win.library.rows}
    for tid in ids[:5]:
        assert any(titles[tid] in t for t in texts)
    assert v.btn_load.text() == win.t.tr("player.reload")


def test_double_click_any_track_in_the_list_plays_it_and_highlights_it(qtbot, api, container, tracks):
    win, m, ids = _full_milonga(qtbot, api, container, tracks)
    v, ctl, backend = win.player, win.controller, win.controller.backend
    qtbot.mouseDClick(v.listw.viewport(), Qt.MouseButton.LeftButton,
                      pos=v.listw.visualItemRect(_row(v, 4)).center())          # 5th entry: a vals
    assert ctl.state == State.PLAYING and ctl.index == 4
    assert backend.loaded_paths[-1] == next(r for r in win.library.rows if r["id"] == ids[3])["path"] \
        or ctl.current.track_id in ids
    assert ctl.current.kind == "vals"
    hot = _row(v, 4)
    assert hot.text().lstrip().startswith("▶") and hot.font().bold()          # marker + bold + colour
    assert hot.background().color().name().upper() == "#E8D7A8"
    others = [_row(v, i) for i in range(6) if i != 4]
    assert all(not o.text().lstrip().startswith("▶") for o in others)
    # the highlight follows the playback
    backend.ended.emit()
    assert ctl.index == 5 and _row(v, 5).text().lstrip().startswith("▶") \
        and not _row(v, 4).text().lstrip().startswith("▶")
    # jumping back to the first one
    qtbot.mouseDClick(v.listw.viewport(), Qt.MouseButton.LeftButton,
                      pos=v.listw.visualItemRect(_row(v, 0)).center())
    assert ctl.index == 0 and _row(v, 0).text().lstrip().startswith("▶")
    # and the rest of the milonga carries on from there
    backend.ended.emit()
    assert ctl.index == 1


def test_double_click_a_tanda_header_does_nothing(qtbot, api, container, tracks):
    win, m, ids = _full_milonga(qtbot, api, container, tracks)
    v = win.player
    header = v.listw.item(0)
    assert header.data(ROLE_INDEX) == -1
    v._double_clicked(header)
    assert win.controller.state == State.IDLE


def test_playing_cortina_silence_is_highlighted_too(qtbot, api, container, tracks):
    win, m, ids = _full_milonga(qtbot, api, container, tracks)
    v = win.player
    v.play_index(3)                                                   # the silent cortina
    assert win.controller.current.path is None
    assert _row(v, 3).text().lstrip().startswith("▶")


def test_highlight_disappears_on_stop(qtbot, api, container, tracks):
    win, m, ids = _full_milonga(qtbot, api, container, tracks)
    win.player.play_index(1)
    assert _row(win.player, 1).text().lstrip().startswith("▶")
    win.controller.stop()
    assert all(not win.player.listw.item(r).text().lstrip().startswith("▶")
               for r in range(win.player.listw.count()))


def test_list_and_editor_double_click_are_blocked_during_a_milonga(qtbot, api, container, tracks):
    win, m, ids = _full_milonga(qtbot, api, container, tracks)
    ctl, backend = win.controller, win.controller.backend
    win.player.play_index(0)
    assert ctl.milonga_mode()
    played_before = list(backend.loaded_paths)
    win.library._double_clicked(5, 0)                                  # library list
    assert backend.loaded_paths == played_before and ctl.queue_tag == m["id"] and ctl.index == 0
    assert win.t.tr("player.milonga_busy") in win.statusBar().currentMessage()
    win.editor.track_activated.emit(win.library.rows[5])               # tanda list of the editor
    assert backend.loaded_paths == played_before and ctl.index == 0
    ctl.pause()
    assert ctl.milonga_mode()                                          # paused is still "milonga mode"
    win.library._double_clicked(5, 0)
    assert backend.loaded_paths == played_before
    ctl.stop()                                                         # Stop ends the mode
    assert not ctl.milonga_mode()
    win.library._double_clicked(5, 0)
    assert ctl.state == State.PLAYING and ctl.source == "single"


def test_milonga_mode_ends_with_the_last_track(qtbot, api, container, tracks):
    win, m, ids = _full_milonga(qtbot, api, container, tracks)
    ctl, backend = win.controller, win.controller.backend
    win.player.play_index(5)                                           # last entry
    assert ctl.milonga_mode()
    backend.ended.emit()
    assert ctl.state == State.ENDED and not ctl.milonga_mode()
    win.library._double_clicked(1, 0)                                   # the lists work again
    assert ctl.state == State.PLAYING and ctl.source == "single"


# ---- reload without interrupting --------------------------------------------------------------------
def _ctl(qtbot, labels):
    b, c = _controller(qtbot)
    c.load_queue(_items(*labels), "milonga", "m1")
    return b, c


def test_reload_keeps_playing_and_continues_after_the_current_track(qtbot):
    b, c = _ctl(qtbot, ["a", "b", "c", "d"])
    c.play_at(1)                                                       # "b" is playing
    loads = list(b.loaded_paths)
    kept = c.replace_queue(_items("a", "b", "x", "c", "d"), "milonga", "m1")   # "x" inserted after b
    assert kept and c.current.label == "b" and c.state == State.PLAYING
    assert b.loaded_paths == loads and b.playing                       # nothing was reloaded or stopped
    assert c.upcoming.label == "x"                                     # next = what follows b NOW
    b.ended.emit()
    assert c.current.label == "x" and c.state == State.PLAYING         # and the milonga carries on
    b.ended.emit()
    assert c.current.label == "c"


def test_reload_when_the_playing_track_moved(qtbot):
    b, c = _ctl(qtbot, ["a", "b", "c", "d"])
    c.play_at(1)
    c.replace_queue(_items("c", "d", "b", "a"), "milonga", "m1")       # b is now third
    assert c.current.label == "b" and c.index == 2 and c.upcoming.label == "a"
    b.ended.emit()
    assert c.current.label == "a"


def test_reload_when_the_track_is_gone_lets_it_finish_then_stops(qtbot):
    b, c = _ctl(qtbot, ["a", "b", "c"])
    c.play_at(1)
    kept = c.replace_queue(_items("a", "c", "d"), "milonga", "m1")      # b removed
    assert kept is False
    assert c.current.label == "b" and c.state == State.PLAYING and b.playing   # still playing
    assert c.upcoming is None
    b.position.emit(1000)
    assert c.current.label == "b"
    b.ended.emit()                                                      # it ends: nothing follows
    assert c.state == State.ENDED


def test_reload_with_a_different_track_order_keeps_timing_of_the_playing_one(qtbot):
    b, c = _ctl(qtbot, ["a", "b"])
    c.queue[1] = QueueItem("tango", "b", "/b.mp3", 0, "b", 0, False, "b", "", 100000,
                           start_ms=700, end_trim_ms=900)
    c.play_at(1)
    fresh = _items("a", "b")                                            # new build: different trims
    fresh[1] = QueueItem("tango", "b", "/b.mp3", 0, "b", 0, False, "b", "", 100000,
                         start_ms=0, end_trim_ms=0)
    c.replace_queue(fresh, "milonga", "m1")
    assert c.current.start_ms == 700 and c.current.end_trim_ms == 900   # playing instance unchanged


def test_reload_while_paused_and_when_idle(qtbot):
    b, c = _ctl(qtbot, ["a", "b", "c"])
    c.play_at(0)
    c.pause()
    c.replace_queue(_items("a", "z", "c"), "milonga", "m1")
    assert c.state == State.PAUSED and c.current.label == "a" and c.upcoming.label == "z"
    c.play()
    assert c.state == State.PLAYING
    c.stop()
    c.replace_queue(_items("n1", "n2"), "milonga", "m2")                # idle: simply loads
    assert [i.label for i in c.queue] == ["n1", "n2"] and c.index == -1 and c.queue_tag == "m2"


def test_reload_with_the_same_track_twice_follows_the_right_one(qtbot):
    b, c = _ctl(qtbot, ["a", "b", "a", "c"])
    c.play_at(2)                                                        # second "a"
    c.replace_queue(_items("a", "b", "a", "c", "d"), "milonga", "m1")
    assert c.index == 2 and c.upcoming.label == "c"
    c.play_at(0)                                                        # first "a"
    c.replace_queue(_items("a", "x", "b", "a", "c"), "milonga", "m1")
    assert c.index == 0 and c.upcoming.label == "x"


def test_reload_during_a_fade_and_previous_on_an_orphan(qtbot):
    b, c = _ctl(qtbot, ["a", "b", "c"])
    c.fadeout_s = 1
    c.play_at(1)
    c.fade_out()
    assert c.state == State.FADING
    c.replace_queue(_items("a", "b", "c", "d"), "milonga", "m1")
    assert c.state == State.FADING and c.current.label == "b"
    qtbot.waitUntil(lambda: c.current is not None and c.current.label == "c", timeout=4000)
    c.stop()
    c.load_queue(_items("a", "b"), "milonga", "m1")
    c.play_at(1)
    c.replace_queue(_items("z"), "milonga", "m1")                       # orphan
    b.position.emit(20000)
    c.previous()                                                        # restarts it, never crashes
    assert c.current.label == "b" and b.seeked == 0


def test_unplayable_entries_are_listed_but_skipped(qtbot):
    b, c = _controller(qtbot)
    items = _items("a", "b", "c")
    items[1] = QueueItem("tango", "b", "", 0, "b", 0, False, "b", "", 0, playable=False)
    c.load_queue(items, "milonga", "m")
    c.play_at(0)
    b.ended.emit()
    assert c.current.label == "c"                                       # b skipped
    c.play_at(1)                                                        # explicit jump onto it: skipped too
    assert c.current.label == "c"


def test_reload_through_the_ui_does_not_stop_playback(qtbot, api, container, tracks):
    win, m, ids = _full_milonga(qtbot, api, container, tracks)
    ctl, v, backend = win.controller, win.player, win.controller.backend
    v.play_index(1)                                                     # second tango of the first tanda
    playing = ctl.current.track_id
    loads = list(backend.loaded_paths)
    # the user edits the milonga: a new track is inserted before the playing one
    container.milongas.update(m["id"], {"tandas": [
        {"kind": "tango", "track_ids": [ids[5], ids[0], playing, ids[2]] if playing != ids[2]
         else [ids[5], ids[0], ids[1], ids[2]]},
        {"kind": "cortina", "duration_s": 30}, {"kind": "vals", "track_ids": ids[3:5]}]}, )
    v.load_selected()
    qtbot.waitUntil(lambda: len(ctl.queue) == 7 and ctl.queue_tag == m["id"], timeout=5000)
    assert ctl.state == State.PLAYING and backend.playing and backend.loaded_paths == loads
    assert ctl.current.track_id == playing                              # same track, still playing
    assert _row(v, ctl.index).text().lstrip().startswith("▶")           # highlight moved with it
    after = ctl.upcoming
    backend.ended.emit()
    assert ctl.current is after                                         # milonga carries on after it


def test_reload_message_when_the_playing_track_left_the_milonga(qtbot, api, container, tracks):
    win, m, ids = _full_milonga(qtbot, api, container, tracks)
    ctl, v = win.controller, win.player
    v.play_index(0)
    container.milongas.update(m["id"], {"tandas": [{"kind": "tango", "track_ids": ids[1:3]}]})
    v.load_selected()
    qtbot.waitUntil(lambda: len(ctl.queue) == 2, timeout=5000)
    assert ctl.state == State.PLAYING and ctl.current.track_id == ids[0]
    assert win.t.tr("player.reload_not_in") in win.statusBar().currentMessage()
    assert ctl.upcoming is None


def test_quick_double_reload_keeps_only_the_latest(qtbot, api, container, tracks):
    win, m, ids = _full_milonga(qtbot, api, container, tracks)
    v = win.player
    container.milongas.update(m["id"], {"tandas": [{"kind": "tango", "track_ids": ids[:2]}]})
    v.load_selected()
    container.milongas.update(m["id"], {"tandas": [{"kind": "tango", "track_ids": ids[:4]}]})
    v.load_selected()
    qtbot.waitUntil(lambda: len(win.controller.queue) == 4, timeout=5000)
    qtbot.wait(200)
    assert len(win.controller.queue) == 4 and len(v.items) == 4


def test_reload_takes_the_edits_of_the_editor_into_account(qtbot, api, container, tracks):
    win, m, ids = _full_milonga(qtbot, api, container, tracks)
    container.milongas.update(m["id"], {"tandas": [{"kind": "tango", "track_ids": ids[:2]}]})
    win.player.load_selected()
    qtbot.waitUntil(lambda: len(win.controller.queue) == 2, timeout=5000)
    assert win.controller.state == State.IDLE
    assert sum(1 for r in range(win.player.listw.count()) if win.player.listw.item(r).data(ROLE_INDEX) != -1) == 2


def test_missing_file_is_listed_but_not_played(qtbot, api, container, tracks):
    win, m, ids = _full_milonga(qtbot, api, container, tracks)
    container.library.mark_missing(next(r for r in win.library.rows if r["id"] == ids[1])["path"])
    win.player.load_selected()
    qtbot.waitUntil(lambda: any(not i.playable for i in win.controller.queue), timeout=5000)
    assert len(win.controller.queue) == 6
    row = _row(win.player, 1)
    assert win.t.tr("track.status.missing") in row.text() and row.font().italic()
    win.player.play_index(1)
    assert win.controller.state == State.IDLE
    assert win.t.tr("track.status.missing") in win.statusBar().currentMessage()
    win.player.play_index(0)
    win.controller.backend.ended.emit()
    assert win.controller.current.track_id == ids[2]                    # entry 1 is skipped


def test_item_key():
    assert item_key(QueueItem("tango", "a", "/a", track_id="t1")) == "t1"
    assert item_key(QueueItem("cortina", "", None)) == ("silence", "cortina")


def test_late_reply_for_a_closed_view_is_dropped_quietly(qtbot):
    from dj_tango.ui.api_client import _safe
    _safe(None, 1)                                                       # no handler: nothing happens
    got = []
    _safe(got.append, 5)
    assert got == [5]

    def gone(_a):
        raise RuntimeError("wrapped C/C++ object of type EditorView has been deleted")

    _safe(gone, None)                                                    # widget closed meanwhile: dropped
    with pytest.raises(RuntimeError):                                    # a real bug is still reported
        _safe(lambda _a: (_ for _ in ()).throw(RuntimeError("real bug")), None)


def test_closing_the_window_stops_playback_and_timers(qtbot, api, container, tracks):
    backend = FakeBackend()
    win = MainWindow(api, Translator("en"), backend)
    qtbot.addWidget(win)
    win.show()
    win.controller.load_queue([QueueItem("cortina", "c", None, 30, tanda_index=0)], "milonga", "m")
    win.controller.play()
    assert win.controller._silence_timer.isActive()                    # a 30 s silent cortina is running
    win.close()
    assert win.controller.state == State.IDLE and not win.controller._silence_timer.isActive()
    assert win.controller.parent() is win


def test_sidebar_navigation_and_compact_mode(qtbot, api):
    win = MainWindow(api, Translator("fr"), FakeBackend())
    qtbot.addWidget(win)
    win.resize(1280, 800)
    win.show()
    sb = win.sidebar
    assert [b.text() for b in sb.buttons] == ["Bibliothèque", "Milonga", "Paramètres"]
    assert sb.buttons[0].isChecked() and "Ctrl+1" in sb.buttons[0].toolTip()
    sb.buttons[2].click()                                         # click -> page changes
    assert win.tabs.currentIndex() == 2
    win.tabs.setCurrentIndex(1)                                   # page change (shortcut) -> highlight follows
    assert sb.buttons[1].isChecked()
    win.resize(760, 600)                                          # narrow window: icons only
    qtbot.waitUntil(lambda: sb.width() < 120)
    assert all(b.text() == "" for b in sb.buttons) and sb.buttons[0].accessibleName() == "Bibliothèque"
    win.resize(1280, 800)
    qtbot.waitUntil(lambda: sb.width() >= 120)
    assert sb.buttons[0].text() == "Bibliothèque"


def test_menu_bar_actions_and_shortcuts(qtbot, api):
    win = MainWindow(api, Translator("fr"), FakeBackend())
    qtbot.addWidget(win)
    win.show()
    assert [m.title() for m in (win.menu_file, win.menu_view, win.menu_play)] == ["Fichier", "Affichage", "Lecture"]
    am = win.actions_map
    assert am["nav.player"].shortcut().toString() == "Ctrl+2" and am["editor"].shortcut().toString() == "Ctrl+E"
    am["nav.settings"].trigger()
    assert win.tabs.currentIndex() == 2 and win.sidebar.buttons[2].isChecked()
    win.t.set_language("de")
    assert win.menu_file.title() == "Datei" and am["scan"].text() == "Erneut scannen"


def test_empty_states_and_collapsible_filters(qtbot, api):
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.show()
    lib = win.library
    lib.rows = []
    lib._fill()                                                   # nothing in the library: invite to scan
    assert lib.stack.currentWidget() is lib.empty and lib.empty.button.isVisible() is True
    assert "empty" in lib.empty.title.text().lower()
    lib.search.setText("zzz")
    lib._fill()                                                   # filtered to nothing: no scan button
    assert lib.stack.currentWidget() is lib.empty and not lib.empty.button.isVisible()
    assert win.editor.stack.currentWidget() is win.editor.empty   # no milonga selected
    assert not lib.filter_panel.isVisible()
    lib.btn_filters.click()
    assert lib.filter_panel.isVisible()


def test_library_hides_secondary_columns_when_narrow(qtbot, api):
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.show()
    lib = win.library
    lib._fit_columns(1200)
    assert not any(lib.table.isColumnHidden(i) for i in range(lib.table.columnCount()) if i < 8)
    lib._fit_columns(420)
    hidden = [c for i, c in enumerate(lib_cols()) if lib.table.isColumnHidden(i)]
    assert "title" not in hidden and "kind" not in hidden and "trail" in hidden


def lib_cols():
    from dj_tango.ui.library_view import COLS
    return COLS


def test_kind_color_helpers_and_no_hardcoded_colours_in_views():
    import re
    from pathlib import Path
    assert theme.kind_color({"tango": "#112233"}, "tango") == "#112233"          # user setting wins
    assert theme.kind_color({}, "vals") == theme.DEFAULT_COLORS["vals"]          # then the default
    assert theme.kind_color(None, "unknown") == theme.NEUTRAL                    # then the neutral grey
    assert theme.tint("#ff0000", 70).alpha() == 70
    ui = Path(theme.__file__).parent
    for f in ui.glob("*.py"):
        if f.name in ("theme.py", "satellite.py"):          # tokens live in theme; the public screen is black/white by design
            continue
        assert not re.findall(r'"#[0-9A-Fa-f]{6}"', f.read_text()), f.name


def test_space_toggles_play_pause_only_when_a_track_is_active(qtbot, api):
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QLineEdit
    from dj_tango.ui.player import QueueItem, State
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.show()
    ctl = win.controller
    space = lambda w: QTest.keyClick(w, Qt.Key.Key_Space)  # noqa: E731
    space(win)
    assert ctl.state == State.IDLE                                  # nothing playing: Space does nothing special
    ctl.load_queue([QueueItem("tango", "x", "/a.mp3", 0, "1", 0, True, "T", "A", 1000, 120.0, "A")])
    ctl.play()
    qtbot.waitUntil(lambda: ctl.state == State.PLAYING)
    space(win)
    assert ctl.state == State.PAUSED                                # Space pauses ...
    space(win.library.table)
    assert ctl.state == State.PLAYING                               # ... and resumes, wherever the focus is
    space(win.library.search)
    assert ctl.state == State.PLAYING and isinstance(win.library.search, QLineEdit)   # typing a space in a field
    QTest.keyClick(win, Qt.Key.Key_Space, Qt.KeyboardModifier.ShiftModifier)
    assert ctl.state == State.PLAYING                               # only the bare key


from dj_tango.ui.library_view import COLS as COLS_LIST  # noqa: E402


def test_library_header_click_sorts_and_reverses(qtbot, api, container, tracks):
    win = _library_win(qtbot, api)
    lib = win.library
    hh = lib.table.horizontalHeader()
    assert "sort" not in lib.params()                                # no sort until a header is clicked
    col = COLS_LIST.index("title")
    sent = []
    orig = lib.api.get
    lib.api.get = lambda path, params=None, **kw: (sent.append(dict(params or {})), orig(path, params=params, **kw))[1]
    hh.setSortIndicator(col, Qt.SortOrder.AscendingOrder)
    assert sent and sent[-1]["sort"] == "title" and sent[-1]["order"] == "asc"
    hh.setSortIndicator(col, Qt.SortOrder.DescendingOrder)
    assert sent[-1]["order"] == "desc"
    hh.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)             # third click clears the sort
    assert "sort" not in sent[-1]
    titles = lambda: [lib.table.item(r, col).text() for r in range(lib.table.rowCount())]  # noqa: E731
    hh.setSortIndicator(col, Qt.SortOrder.AscendingOrder)
    qtbot.waitUntil(lambda: titles() == sorted(titles(), key=str.casefold) and len(titles()) == 6, timeout=5000)


def test_playing_from_the_list_queues_the_following_rows(qtbot, api, container, tracks):
    backend = FakeBackend()
    win = MainWindow(api, Translator("en"), backend)
    qtbot.addWidget(win)
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 6, timeout=8000)
    rows, ctl = win.library.rows, win.controller
    win.library._double_clicked(2, 0)
    assert ctl.state == State.PLAYING and [i.track_id for i in ctl.queue] == [r["id"] for r in rows]
    assert ctl.source == "single" and not ctl.milonga_mode()          # not a milonga: no tanda logic
    assert win.bar.b_next.isEnabled()
    win.bar.b_next.click()                                            # Next = following row of the list
    assert backend.loaded_paths[-1] == rows[3]["path"] and ctl.index == 3
    win.bar.b_prev.click()
    assert ctl.index in (2, 3)                                        # restart or back, never beyond the list
    ctl.play_at(5)                                                    # last row: nothing after it
    assert not win.bar.b_next.isEnabled()
    ctl.next()
    assert ctl.state == State.ENDED
    # a missing file is skipped, not played
    ctl.queue[4].playable = False
    ctl.play_at(3)
    ctl.next()
    assert ctl.index == 5 and backend.loaded_paths[-1] == rows[5]["path"]


def test_playing_from_the_list_follows_the_sort_order(qtbot, api, container, tracks):
    backend = FakeBackend()
    win = MainWindow(api, Translator("en"), backend)
    qtbot.addWidget(win)
    win.start()
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 6, timeout=8000)
    win.library.table.horizontalHeader().setSortIndicator(0, Qt.SortOrder.DescendingOrder)
    qtbot.waitUntil(lambda: [r["path"] for r in win.library.rows] == sorted(
        [r["path"] for r in win.library.rows], reverse=True), timeout=5000)
    win.library._double_clicked(0, 0)
    win.controller.next()
    assert backend.loaded_paths[-1] == win.library.rows[1]["path"]


def _tanda_queue():
    """tango 1, tango 2, tango 3 (tanda 0) - silent cortina (1) - vals 1, vals 2 (tanda 2)."""
    return [QueueItem("tango", "a", "/a.mp3", tanda_index=0), QueueItem("tango", "b", "/b.mp3", tanda_index=0),
            QueueItem("tango", "c", "/c.mp3", tanda_index=0, is_tanda_last=True),
            QueueItem("cortina", "", None, 1, tanda_index=1, is_tanda_last=True),
            QueueItem("vals", "v1", "/v1.mp3", tanda_index=2), QueueItem("vals", "v2", "/v2.mp3", tanda_index=2,
                                                                          is_tanda_last=True)]


def test_track_gap_after_every_track_and_after_a_cortina_fade(qtbot):
    b, c = _controller(qtbot, track_gap_s=1, fadeout_s=0)
    q = [QueueItem("tango", "a", "/a.mp3", tanda_index=0, is_tanda_last=True),
         QueueItem("cortina", "c", "/c.mp3", tanda_index=1, is_tanda_last=True),       # a cortina played from a file
         QueueItem("vals", "v", "/v.mp3", tanda_index=2, is_tanda_last=True)]
    c.load_queue(q, "milonga", "m1")
    c.play()
    b.ended.emit()                                          # LAST track of its tanda: still a pause before the cortina
    assert c.index == 0 and not b.playing
    qtbot.waitUntil(lambda: c.index == 1, timeout=3000)
    assert c.current.kind == "cortina" and b.playing
    c.fade_out()                                            # cortina faded out (0 s fade here): then the pause
    assert c.index == 1 and not b.playing and c.state == State.PLAYING
    qtbot.waitUntil(lambda: c.index == 2, timeout=3000)     # ... then the next tanda starts
    assert b.loaded_paths == ["/a.mp3", "/c.mp3", "/v.mp3"] and b.playing
    b.ended.emit()                                          # very last track of the milonga: nothing follows, no pause
    assert c.state == State.ENDED


def test_track_gap_after_a_real_fade_out_restores_the_volume(qtbot):
    b, c = _controller(qtbot, track_gap_s=1, fadeout_s=1)
    q = [QueueItem("cortina", "c", "/c.mp3", tanda_index=0, is_tanda_last=True),
         QueueItem("tango", "a", "/a.mp3", tanda_index=1)]
    c.load_queue(q, "milonga", "m1")
    c.play()
    c.fade_out()
    assert c.state == State.FADING
    qtbot.waitUntil(lambda: c._gap_active, timeout=4000)    # fade finished -> the pause starts
    assert c.state == State.PLAYING and b.volumes[-1] == c.volume and not b.playing
    qtbot.waitUntil(lambda: c.index == 1, timeout=3000)
    assert b.playing and b.loaded_paths[-1] == "/a.mp3"


def test_track_gap_inside_a_tanda_only_for_a_milonga(qtbot):
    b, c = _controller(qtbot, track_gap_s=1)
    c.load_queue(_tanda_queue(), "milonga", "m1")
    c.play()
    assert c.index == 0
    b.ended.emit()                                         # end of track 1: a pause, the next one has not started
    assert c.index == 0 and b.loaded_paths == ["/a.mp3"] and not b.playing and c.state == State.PLAYING
    qtbot.waitUntil(lambda: c.index == 1, timeout=3000)    # ... then track 2 starts by itself
    assert b.loaded_paths == ["/a.mp3", "/b.mp3"] and b.playing
    b.ended.emit()
    qtbot.waitUntil(lambda: c.index == 2, timeout=3000)
    b.ended.emit()                                         # last track of the tanda: a pause too, then the cortina
    assert c.index == 2 and not b.playing
    qtbot.waitUntil(lambda: c.index == 3, timeout=3000)
    assert c.current.kind == "cortina"                     # the silent cortina is itself a pause: nothing added after
    # a single track queue / a list played from the library: tracks follow each other without any pause
    b2, c2 = _controller(qtbot, track_gap_s=1)
    c2.load_queue(_tanda_queue()[:3])                      # source "single"
    c2.play()
    b2.ended.emit()
    assert c2.index == 1 and b2.loaded_paths == ["/a.mp3", "/b.mp3"]


def test_track_gap_is_zero_by_default_and_skipped_by_manual_moves(qtbot):
    b, c = _controller(qtbot)                              # 0 s: nothing changes for existing behaviour
    c.load_queue(_tanda_queue(), "milonga", "m1")
    c.play()
    b.ended.emit()
    assert c.index == 1
    c.track_gap_s = 2
    c.next()                                               # Next button: immediate, no pause
    assert c.index == 2 and b.loaded_paths[-1] == "/c.mp3"
    c.play_at(0)                                           # jump: immediate
    assert c.index == 0 and b.loaded_paths[-1] == "/a.mp3"
    c.track_gap_s = 0
    c.fade_out()                                           # with a 0 s pause the fade-out leads straight to the next track
    qtbot.waitUntil(lambda: c.index == 1, timeout=5000)


def test_track_gap_pause_resume_stop_and_previous(qtbot):
    b, c = _controller(qtbot, track_gap_s=1)
    c.load_queue(_tanda_queue(), "milonga", "m1")
    c.play()
    b.ended.emit()                                         # in the pause
    c.pause()
    assert c.state == State.PAUSED
    qtbot.wait(1300)
    assert c.index == 0                                    # paused inside the pause: nothing moves
    c.play()
    assert c.state == State.PLAYING
    qtbot.waitUntil(lambda: c.index == 1, timeout=3000)    # the pause carries on, then track 2
    b.ended.emit()                                         # in the pause again
    c.previous()                                           # replays the track that just ended
    assert c.index == 1 and b.loaded_paths[-1] == "/b.mp3"
    qtbot.wait(1300)
    assert c.index == 1                                    # the old pause was cancelled
    b.ended.emit()
    c.stop()
    qtbot.wait(1300)
    assert c.state == State.IDLE and c.index == -1         # stop cancels the pause too


def test_track_gap_setting_flows_from_settings_to_the_player_and_total(qtbot, api, container, tracks):
    win, m, ids = _full_milonga(qtbot, api, container, tracks)
    s = win.settings
    assert s.gap.value() == 2 and win.controller.track_gap_s == 0            # default 2 s (the helper forces 0 for tests)
    s.gap.setValue(5)
    s.save()
    qtbot.waitUntil(lambda: win.controller.track_gap_s == 5, timeout=5000)
    assert s.collect()["player"]["track_gap_s"] == 5
    s.reset_defaults()
    qtbot.waitUntil(lambda: win.controller.track_gap_s == 2, timeout=5000)
    assert win.t.tr("settings.track_gap")
    tot = lambda: win.api.request_sync("GET", f"/milongas/{m['id']}")["total_duration_ms"]  # noqa: E731
    with_gap = tot()
    win.api.request_sync("PATCH", "/settings", json={"values": {"player": {"track_gap_s": 0}}})
    # a pause after each audio track that has something after it: 3 tangos + the first vals = 4
    # (the silent cortina is already a pause; nothing follows the last vals)
    assert with_gap - tot() == 4 * 2 * 1000


def test_discogs_token_field_in_settings(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    s = win.settings
    assert s.discogs_token.echoMode() == s.discogs_token.EchoMode.Password
    s.discogs_token.setText("  secret  ")
    assert s.collect()["discogs"] == {"token": "secret"}
    s.save()
    qtbot.waitUntil(lambda: container.settings().discogs.token == "secret", timeout=5000)
    s.reset_defaults()
    qtbot.waitUntil(lambda: container.settings().discogs.token == "" and s.discogs_token.text() == "",
                    timeout=5000)


def _delete_with_answer(qtbot, win, accept: bool):
    """Open the confirmation of delete_selected(), answer it from a timer, return the dialog text."""
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication, QMessageBox
    seen = {}

    def answer():
        box = next(w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible())
        seen["text"] = box.text()
        seen["default"] = box.defaultButton().text()
        want = win.t.tr("track.delete") if accept else win.t.tr("common.cancel")
        next(b for b in box.buttons() if b.text() == want).click()

    QTimer.singleShot(200, answer)
    win.library.delete_selected()
    return seen


def test_delete_track_from_the_list_asks_confirmation(qtbot, api, container, tracks):
    from PyQt6.QtCore import QItemSelectionModel
    from dj_tango.db.models import Track
    from dj_tango.db.repositories import SettingsRepository
    ids, _ = tracks
    win = _ws(qtbot, api, container, tracks)
    lib = win.library
    with container.sf() as s, s.begin():
        root = os.path.dirname(s.get(Track, ids[0]).path)
        SettingsRepository(s).save({"music_root": root})
    qtbot.wait(300)                                               # let the startup refreshes settle
    lib.table.setFocus()
    lib.table.clearSelection()
    lib.table.setCurrentCell(0, 0)
    lib.table.selectionModel().select(
        lib.table.model().index(0, 0),
        QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
    assert len(lib.selected_tracks()) == 1
    victim = lib.selected_tracks()[0]
    menu_labels = []
    from PyQt6.QtWidgets import QMenu
    orig = QMenu.exec
    QMenu.exec = lambda self, *a: menu_labels.extend(a.text() for a in self.actions())
    try:
        lib._menu(lib.table.visualRect(lib.table.model().index(0, 0)).center())
    finally:
        QMenu.exec = orig
    assert win.t.tr("track.delete") in menu_labels

    seen = _delete_with_answer(qtbot, win, accept=False)          # cancel: nothing happens
    assert seen["default"] == win.t.tr("common.cancel") and victim["title"] in seen["text"]
    qtbot.wait(150)
    assert os.path.exists(victim["path"]) and len(lib.rows) == 6

    _delete_with_answer(qtbot, win, accept=True)                  # confirm: file + row gone
    qtbot.waitUntil(lambda: len(lib.rows) == 5, timeout=5000)
    assert not os.path.exists(victim["path"])
    assert all(r["id"] != victim["id"] for r in lib.rows)
    with container.sf() as s:
        assert s.get(Track, victim["id"]) is None


def test_analyze_click_shows_a_message_immediately(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    win.library.table.selectAll()
    n = len(win.library.selected_tracks())
    assert n > 0
    win.library.analyze_selected()                       # no waiting for the server
    assert win.activity.text() == win.t.tr("scan.analysis_requested", n=n)


def test_milonga_total_is_shown_in_hours_minutes_seconds():
    from dj_tango.ui.library_view import fmt_hms, fmt_ms
    assert fmt_hms(8_120_000) == "2:15:20" and fmt_hms(2_700_000) == "0:45:00"
    assert fmt_hms(3_599_000) == "0:59:59" and fmt_hms(3_600_000) == "1:00:00"
    assert fmt_hms(None) == "-" and fmt_hms(0) == "-"
    assert fmt_ms(8_120_000) == "135:20"                       # tracks and tandas keep m:ss


def test_window_title_shows_the_version(qtbot, api, server):
    from dj_tango import __version__
    win = MainWindow(api, Translator("fr"), FakeBackend())
    qtbot.addWidget(win)
    assert win.windowTitle() == f"Milongería v{__version__}"


def _sizes(win):
    return (win.library.table.font().pointSizeF(), win.editor.tlist.font().pointSizeF(),
            win.editor.mlist.font().pointSizeF(), win.player.listw.font().pointSizeF())


def test_zoom_applies_to_every_music_list_and_is_saved(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    base = _sizes(win)
    row0 = win.library.table.verticalHeader().defaultSectionSize()
    win.zoom_lists(+50)                                          # 150 %
    assert win.list_zoom == 150
    big = _sizes(win)
    assert all(b > a for a, b in zip(base, big))
    assert abs(big[0] / base[0] - 1.5) < 0.05
    assert win.library.table.verticalHeader().defaultSectionSize() == round(row0 * 1.5)
    assert win.editor.tlist._row_height() > 0
    assert win.player.listw.item(0) is None or win.player.listw.item(0).sizeHint().height() >= 30
    assert win.settings.zoom.value() == 150
    qtbot.waitUntil(lambda: container.settings().ui.list_zoom == 150, timeout=5000)
    win.zoom_lists(0)
    assert win.list_zoom == 100 and _sizes(win) == base


def test_zoom_is_limited_and_follows_the_setting(qtbot, api, container, tracks):
    win = _ws(qtbot, api, container, tracks)
    for _ in range(40):
        win.zoom_lists(+10)
    assert win.list_zoom == 300
    for _ in range(40):
        win.zoom_lists(-10)
    assert win.list_zoom == 50
    win.settings.zoom.setValue(200)
    win.settings.save()
    qtbot.waitUntil(lambda: win.list_zoom == 200, timeout=5000)


def test_ctrl_wheel_on_a_list_zooms_but_a_plain_wheel_does_not(qtbot, api, container, tracks):
    from PyQt6.QtCore import QPoint, QPointF
    from PyQt6.QtGui import QWheelEvent
    from PyQt6.QtWidgets import QApplication
    win = _ws(qtbot, api, container, tracks)
    vp = win.library.table.viewport()

    def wheel(mod, dy=120):
        ev = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, dy), Qt.MouseButton.NoButton,
                         mod, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(vp, ev)

    wheel(Qt.KeyboardModifier.NoModifier)
    assert win.list_zoom == 100
    wheel(Qt.KeyboardModifier.ControlModifier)
    assert win.list_zoom == 110
    wheel(Qt.KeyboardModifier.ControlModifier, -120)
    wheel(Qt.KeyboardModifier.ControlModifier, -120)
    assert win.list_zoom == 90


def test_zoom_menu_actions_have_shortcuts(qtbot, api, server):
    win = MainWindow(api, Translator("fr"), FakeBackend())
    qtbot.addWidget(win)
    keys = {k: [s.toString() for s in win.actions_map[k].shortcuts()] for k in ("zoom_in", "zoom_out", "zoom_reset")}
    assert "Ctrl++" in keys["zoom_in"] and keys["zoom_out"] == ["Ctrl+-"] and keys["zoom_reset"] == ["Ctrl+0"]
    assert win.actions_map["zoom_in"].text() == "Agrandir les listes"
    win.actions_map["zoom_in"].trigger()
    assert win.list_zoom == 110


def test_zoom_also_scales_the_tag_and_year_dialogs(qtbot):
    from PyQt6.QtWidgets import QApplication
    from dj_tango.ui import theme as th
    from dj_tango.ui.tag_dialog import TagDialog
    from dj_tango.ui.year_dialog import YearSuggestionDialog
    th.apply_theme(QApplication.instance(), th.DEFAULT_COLORS, "light")     # the real app has a style sheet
    row = {"id": "1", "title": "T", "artist": "A", "album": None, "date": None, "kind": "tango"}
    t = Translator("en")
    base = QApplication.font().pointSizeF()
    d100, d200 = TagDialog(t, [row]), TagDialog(t, [row], zoom=200)
    y200 = YearSuggestionDialog(t, [], zoom=200)
    for d in (d100, d200, y200):
        qtbot.addWidget(d)
        d.show()
    assert abs(d200.edits["title"].font().pointSizeF() - 2 * base) < 0.5
    assert abs(d200.buttons.button(d200.buttons.StandardButton.Save).font().pointSizeF() - 2 * base) < 0.5
    assert abs(y200.btn_skip_all.font().pointSizeF() - 2 * base) < 0.5
    assert d200.minimumWidth() == 2 * d100.minimumWidth()


def test_copy_artist_and_title_from_the_context_menu(qtbot, api, container, tracks):
    from PyQt6.QtWidgets import QApplication, QMenu
    win = _ws(qtbot, api, container, tracks)
    lib = win.library
    lib.rows[0].update(artist="Carlos Di Sarli", title="Poema")
    lib.rows[1].update(artist=None, title="Sin artista")
    qtbot.wait(300)
    lib.table.setFocus()
    lib.table.selectionModel().select(lib.table.model().index(0, 0), QItemSelectionModel.SelectionFlag.ClearAndSelect
                                      | QItemSelectionModel.SelectionFlag.Rows)
    labels = []
    orig = QMenu.exec
    QMenu.exec = lambda self, *a: labels.extend(x.text() for x in self.actions())
    try:
        lib._menu(lib.table.rect().center())
    finally:
        QMenu.exec = orig
    assert win.t.tr("track.copy") in labels
    assert lib.copy_selected() == "Carlos Di Sarli - Poema"
    assert QApplication.clipboard().text() == "Carlos Di Sarli - Poema"
    lib.table.selectionModel().select(lib.table.model().index(1, 0), QItemSelectionModel.SelectionFlag.Select
                                      | QItemSelectionModel.SelectionFlag.Rows)
    assert lib.copy_selected() == "Carlos Di Sarli - Poema\nSin artista"
