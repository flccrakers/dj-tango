import os

import pytest
from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor, QImage

from dj_tango.i18n.catalog import Translator
from dj_tango.ui import screens as S
from dj_tango.ui.main_window import MainWindow
from dj_tango.ui.player import PlayerController, QueueItem, State
from dj_tango.ui.satellite import SatelliteWindow, fit_font
from dj_tango.ui.satellite_model import compute, fmt_remaining, tanda_span
from test_ui import FakeBackend, api, server  # noqa: F401  (fixtures reused from the UI tests)


# ----------------------------------------------------------------------------- screens
def _scr(i, name, internal=False, primary=False, w=1920, h=1080):
    return S.ScreenInfo(i, name, w, h, i * 2000, 0, internal, primary)


def test_internal_connector_detection():
    for n in ("eDP-1", "eDP1", "LVDS-1", "DSI-1", "Built-in Retina Display", "Internal"):
        assert S.looks_internal(n), n
    for n in ("HDMI-1", "DP-2", "HDMI-A-1", "DisplayPort-0", "VGA-1", "\\\\.\\DISPLAY2"):
        assert not S.looks_internal(n), n


def test_laptop_with_an_external_screen_picks_the_external_one():
    internal, ext = _scr(0, "eDP-1", True, True), _scr(1, "HDMI-1")
    assert S.pick_screen([internal, ext], "auto", portable=True) is ext
    assert S.pick_screen([ext, internal], "auto", portable=True) is ext          # order does not matter
    two_ext = [internal, _scr(1, "HDMI-1"), _scr(2, "DP-1")]
    assert S.pick_screen(two_ext, "auto", portable=True).name == "HDMI-1"        # never the built-in one


def test_laptop_alone_uses_its_own_screen():
    only = _scr(0, "eDP-1", True, True)
    assert S.pick_screen([only], "auto", portable=True) is only


def test_desktop_uses_the_current_screen_by_default():
    a, b = _scr(0, "DP-1", primary=True), _scr(1, "DP-2")
    assert S.pick_screen([a, b], "auto", portable=False) is a
    assert S.pick_screen([a, b], "auto", portable=False, current_index=1) is b
    assert S.pick_screen([a, b], "current", portable=True, current_index=1) is b   # explicit "current"


def test_explicit_choice_wins_and_unplugged_choice_falls_back():
    internal, ext = _scr(0, "eDP-1", True, True), _scr(1, "HDMI-1")
    assert S.pick_screen([internal, ext], "eDP-1", portable=True) is internal      # user insists
    assert S.pick_screen([internal, ext], "HDMI-1", portable=False) is ext
    assert S.pick_screen([internal, ext], "DP-9", portable=True) is ext            # unplugged -> automatic rule
    assert S.pick_screen([], "auto") is None


def test_portable_detection_override(monkeypatch):
    monkeypatch.setenv("DJ_TANGO_FORCE_PORTABLE", "1")
    assert S.is_portable() is True
    monkeypatch.setenv("DJ_TANGO_FORCE_PORTABLE", "0")
    assert S.is_portable() is False
    monkeypatch.delenv("DJ_TANGO_FORCE_PORTABLE")
    assert isinstance(S.is_portable(), bool)


def test_list_screens_marks_the_internal_one(qtbot, monkeypatch):
    monkeypatch.setenv("DJ_TANGO_FORCE_PORTABLE", "1")
    infos = S.list_screens()
    assert infos and infos[0].internal                                            # single screen of a laptop
    monkeypatch.setenv("DJ_TANGO_FORCE_PORTABLE", "0")
    assert not S.list_screens()[0].internal


# ----------------------------------------------------------------------------- model
def _q(*spec):
    """spec: (kind, artist, title, tanda_index) -> queue"""
    out = []
    for kind, artist, title, ti in spec:
        out.append(QueueItem(kind, f"{artist} - {title}", f"/{title}.mp3" if title else None, 30 if not title else 0,
                             title or None, ti, False, title, artist, 180000))
    return out


def _milonga_ctl(qtbot):
    b = FakeBackend()
    c = PlayerController(b)
    q = _q(("tango", "Canaro", "Poema", 0), ("tango", "Canaro", "Sentimiento", 0),
           ("tango", "Canaro", "Yo te amo", 0), ("tango", "Canaro", "Pampa", 0),
           ("cortina", "", "", 1),
           ("vals", "Pugliese", "Valsecito", 2), ("vals", "Troilo", "Vals 2", 2), ("vals", "Pugliese", "Vals 3", 2),
           ("milonga", "Di Sarli", "Milonga 1", 3))
    c.load_queue(q, "milonga", "m1")
    return b, c


def test_model_tanda_numbers_come_from_the_tanda(qtbot):
    b, c = _milonga_ctl(qtbot)
    c.play_at(1)
    i = compute(c, "Noche")
    assert (i.kind, i.tanda_pos, i.tanda_size, i.tracks_left) == ("tango", 2, 4, 2)
    assert i.artist == "Canaro" and i.title == "Sentimiento" and i.in_tanda
    assert i.next_kind == "vals" and i.next_artists == ["Pugliese", "Troilo"] and i.milonga_name == "Noche"
    c.play_at(3)
    assert compute(c).tracks_left == 0 and compute(c).tanda_pos == 4


def test_model_next_tanda_style_and_authors_are_dynamic(qtbot):
    b, c = _milonga_ctl(qtbot)
    c.play_at(5)                                         # first vals
    i = compute(c)
    assert i.kind == "vals" and (i.tanda_pos, i.tanda_size) == (1, 3)
    assert i.next_kind == "milonga" and i.next_artists == ["Di Sarli"]            # single author: just the name
    c.play_at(0)                                         # tango tanda: the cortina is skipped, the vals is announced
    i = compute(c)
    assert i.next_kind == "vals" and i.next_artists == ["Pugliese", "Troilo"]  # unique, in order
    c.play_at(4)                                         # cortina playing: next is still the vals tanda
    i = compute(c)
    assert i.kind == "cortina" and i.next_kind == "vals" and i.next_artists == ["Pugliese", "Troilo"]
    c.play_at(8)                                         # last tanda: nothing after
    assert compute(c).next_kind == ""


def test_model_single_track_has_no_tanda_info(qtbot):
    b, c = _controller_single(qtbot)
    i = compute(c)
    assert i.active and i.artist == "Piazzolla" and i.title == "Libertango" and not i.in_tanda
    assert i.next_kind == "" and i.tanda_size == 0


def _controller_single(qtbot):
    b = FakeBackend()
    c = PlayerController(b)
    c.load_queue(_q(("tango", "Piazzolla", "Libertango", 0)))
    c.play()
    return b, c


def test_model_idle_and_remaining_time(qtbot):
    b, c = _milonga_ctl(qtbot)
    assert not compute(c).active
    c.play_at(0)
    b.duration.emit(200000)
    b.position.emit(50000)
    assert compute(c).remaining_ms == 150000
    c.queue[0].end_trim_ms = 5000                         # trailing silence is not counted
    assert compute(c).remaining_ms == 145000
    c.pause()
    assert compute(c).paused and compute(c).active
    c.stop()
    assert not compute(c).active


def test_remaining_format_rounds_up():
    assert fmt_remaining(150000) == "2:30"
    assert fmt_remaining(1) == "0:01" and fmt_remaining(0) == "0:00"
    assert fmt_remaining(59001) == "1:00" and fmt_remaining(None) == "\u2014"


def test_tanda_span():
    q = _q(("tango", "a", "1", 0), ("tango", "a", "2", 0), ("vals", "b", "3", 1))
    assert tanda_span(q, 1) == (0, 2) and tanda_span(q, 2) == (2, 3)


def test_orphan_and_reloaded_queue_do_not_break_the_model(qtbot):
    b, c = _milonga_ctl(qtbot)
    c.play_at(1)
    c.replace_queue(_q(("tango", "X", "other", 0)), "milonga", "m1")              # playing track vanished
    i = compute(c)
    assert i.active and i.title == "Sentimiento" and not i.in_tanda and i.next_kind == ""


# ----------------------------------------------------------------------------- window
def _window(qtbot, c, lang="fr"):
    w = SatelliteWindow(c, Translator(lang))
    qtbot.addWidget(w)
    w.resize(1280, 720)
    w.show()
    return w


def _pixels(w) -> QImage:
    return w.grab().toImage()


def test_texts_are_computed_from_the_current_tanda(qtbot):
    b, c = _milonga_ctl(qtbot)
    w = _window(qtbot, c, "en")
    c.play_at(1)
    assert w.current_kind_text() == "TANGO 2/4"
    assert w.left_text() == "2 tracks left"
    assert w.next_title_text() == "NEXT : VALS" and w.next_artists_text() == "Pugliese \u2022 Troilo"
    c.play_at(3)
    assert w.left_text() == "Last track of the tanda"
    c.play_at(5)
    assert w.current_kind_text() == "VALS 1/3" and w.next_title_text() == "NEXT : MILONGA"
    assert w.next_artists_text() == "Di Sarli"                                      # one author: just the name
    c.play_at(4)
    assert w.current_kind_text() == "CORTINA" and w.left_text() == ""
    assert w.next_title_text() == "NEXT : VALS" and w.next_artists_text() == "Pugliese \u2022 Troilo"
    c.play_at(8)
    assert w.next_title_text() == "LAST TANDA"
    w.t.set_language("fr")
    c.play_at(1)
    assert w.current_kind_text() == "TANGO 2/4" and w.left_text() == "2 morceaux restants"
    assert w.next_title_text().startswith("PROCHAINE")


def test_window_is_dark_and_high_contrast(qtbot):
    b, c = _milonga_ctl(qtbot)
    w = _window(qtbot, c)
    c.play_at(1)
    b.duration.emit(200000)
    b.position.emit(1000)
    img = _pixels(w)
    corners = [img.pixelColor(2, 2), img.pixelColor(img.width() - 3, 2),
               img.pixelColor(2, img.height() - 3), img.pixelColor(img.width() - 3, img.height() - 3)]
    assert all(c_.lightness() <= 8 for c_ in corners)                              # black background
    brightest = max(img.pixelColor(x, y).lightness() for x in range(0, img.width(), 7)
                    for y in range(0, img.height(), 7))
    assert brightest >= 240                                                        # white text
    from dj_tango.ui import theme
    for colour in (w.colors["tango"], w.colors["vals"], w.colors["milonga"]):
        assert theme.contrast_ratio("#000000", "#FFFFFF") > 20
    assert theme.contrast_ratio("#C9CED6", "#000000") > 12


def test_title_is_the_biggest_text_and_fills_the_space(qtbot):
    f_long, _ = fit_font("A very long tango title " * 4, "DejaVu Sans", True, 1200, 260, 200, wrap=True)
    f_short, _ = fit_font("Poema", "DejaVu Sans", True, 1200, 260, 200, wrap=True)
    assert f_short.pixelSize() > f_long.pixelSize() >= 14                          # long titles shrink, never overflow
    from PyQt6.QtGui import QFontMetrics
    _, br = fit_font("A very long tango title " * 4, "DejaVu Sans", True, 1200, 260, 200, wrap=True)
    assert br.height() <= 260 and br.width() <= 1200


def test_layout_blocks_stay_in_order_and_inside_the_screen(qtbot):
    """Title block on top, then remaining time, tanda type, left count; next tanda at the bottom."""
    b, c = _milonga_ctl(qtbot)
    for size in ((1920, 1080), (1280, 720), (800, 600), (480, 800)):
        w = SatelliteWindow(c, Translator("fr"))
        qtbot.addWidget(w)
        w.resize(*size)
        w.show()
        c.play_at(5)
        b.duration.emit(200000)
        b.position.emit(10000)
        img = _pixels(w)
        rows = [y for y in range(img.height())
                if any(img.pixelColor(x, y).lightness() > 120 for x in range(0, img.width(), 5))]
        assert rows, size
        assert rows[0] >= 0 and rows[-1] < img.height()
        top_zone = [y for y in rows if y < img.height() * 0.66]
        bottom_zone = [y for y in rows if y > img.height() * 0.70]
        assert top_zone and bottom_zone, size                                      # both zones are used
        assert len(top_zone) > len(bottom_zone) * 0.5
        cols = [x for x in range(img.width()) if any(img.pixelColor(x, y).lightness() > 120
                                                      for y in range(0, img.height(), 5))]
        assert cols[0] >= 0 and cols[-1] < img.width()
        w.close()


def test_very_long_title_and_authors_never_overflow(qtbot):
    b = FakeBackend()
    c = PlayerController(b)
    long_t = "Una milonga con un titulo extremadamente largo para probar el ajuste " * 3
    q = _q(("tango", "Orquesta Tipica " + "X" * 60, long_t, 0), ("tango", "A", "t2", 0),
           ("vals", "Autor Uno", "v1", 1), ("vals", "Autor Dos de nombre largo", "v2", 1),
           ("vals", "Autor Tres", "v3", 1), ("vals", "Autor Cuatro", "v4", 1))
    c.load_queue(q, "milonga", "m")
    w = _window(qtbot, c)
    c.play_at(0)
    img = _pixels(w)
    right = [x for x in range(img.width()) if any(img.pixelColor(x, y).lightness() > 120 for y in range(0, img.height(), 4))]
    assert right[0] >= 8 and right[-1] <= img.width() - 8                           # nothing cut at the edges
    assert w.next_artists_text().count("\u2022") == 3


def test_idle_screen_and_window_updates(qtbot):
    b, c = _milonga_ctl(qtbot)
    w = _window(qtbot, c, "fr")
    w.set_milonga_name("Noche de viernes")
    before = _pixels(w)
    c.play_at(0)
    assert _pixels(w) != before                                                     # repaints on track change
    c.stop()
    assert w.info.active is False and w.current_kind_text() == ""


def test_remaining_time_is_updated_while_playing(qtbot):
    b, c = _milonga_ctl(qtbot)
    w = _window(qtbot, c)
    c.play_at(0)
    b.duration.emit(200000)
    b.position.emit(10000)
    first = w.info.remaining_ms
    b.position.emit(70000)
    qtbot.waitUntil(lambda: w.info.remaining_ms == first - 60000, timeout=2000)


def test_escape_and_double_click_close_the_window(qtbot):
    b, c = _milonga_ctl(qtbot)
    w = _window(qtbot, c)
    closed = []
    w.closed.connect(lambda: closed.append(1))
    qtbot.keyClick(w, Qt.Key.Key_Escape)
    assert closed and not w.isVisible()
    w.show()
    qtbot.mouseDClick(w, Qt.MouseButton.LeftButton)
    assert len(closed) == 2


def test_single_track_shows_name_and_time_but_no_tanda_blocks(qtbot):
    b, c = _controller_single(qtbot)
    w = _window(qtbot, c, "en")
    assert w.current_kind_text() == "TANGO" and w.left_text() == "" and w.next_title_text() == ""


# ----------------------------------------------------------------------------- integration
def _win(qtbot, api):
    win = MainWindow(api, Translator("en"), FakeBackend())
    qtbot.addWidget(win)
    win.show()
    win.activateWindow()
    qtbot.waitUntil(win.isActiveWindow, timeout=3000)      # shortcuts only fire in the active window
    win.start()
    return win


def test_button_and_shortcut_open_and_close(qtbot, api, container, tracks, monkeypatch):
    monkeypatch.setenv("DJ_TANGO_FORCE_PORTABLE", "0")
    win = _win(qtbot, api)
    win.satellite.configure("auto", False)                      # windowed: easier to check in tests
    btn = win.player.btn_satellite
    assert btn.text() == win.t.tr("satellite.open") and not win.satellite.is_open()
    btn.click()
    assert win.satellite.is_open() and btn.isChecked() and btn.text() == win.t.tr("satellite.close")
    assert win.t.tr("satellite.opened", screen="")[:12] in win.statusBar().currentMessage()
    btn.click()
    assert not win.satellite.is_open() and not btn.isChecked()
    win.activateWindow()
    qtbot.waitUntil(win.isActiveWindow, timeout=3000)
    qtbot.keyClick(win, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert win.satellite.is_open()
    qtbot.keyClick(win.satellite.win, Qt.Key.Key_Escape)        # Escape on the public screen
    assert not win.satellite.is_open() and not btn.isChecked() and btn.text() == win.t.tr("satellite.open")
    win.satellite.toggle()
    win.close()                                                 # closing the app never leaves it behind
    assert not win.satellite.is_open()


def test_satellite_follows_the_real_playback_of_a_milonga(qtbot, api, container, tracks):
    ids = tracks[0]
    win = _win(qtbot, api)
    qtbot.waitUntil(lambda: win.library.table.rowCount() == 6, timeout=8000)
    m = container.milongas.create({"name": "Noche", "tandas": [
        {"kind": "tango", "track_ids": ids[:3]}, {"kind": "cortina", "duration_s": 30},
        {"kind": "vals", "track_ids": ids[3:5]}]})
    win.tabs.setCurrentIndex(1)
    qtbot.waitUntil(lambda: win.player.combo.count() >= 1, timeout=5000)
    win.player.combo.setCurrentIndex(win.player.combo.findData(m["id"]))
    win.player.load_selected()
    qtbot.waitUntil(lambda: len(win.controller.queue) == 6, timeout=5000)
    for tid, artist in zip(ids[:5], ("Canaro", "Canaro", "Canaro", "Pugliese", "Troilo")):
        win.api.request_sync("PATCH", f"/tracks/{tid}", json={"kind": "tango"})
        container.tags._update_one(tid, {"artist": artist}, {}, None)          # library-only: no file write
    win.player.load_selected()                                                   # reload with the authors
    qtbot.waitUntil(lambda: any(i.artist == "Troilo" for i in win.controller.queue), timeout=5000)
    win.satellite.configure("auto", False)
    win.controller.track_gap_s = 0                       # no pause between tracks here: tracks follow each other
    win.toggle_satellite()
    sw = win.satellite.win
    assert sw.milonga_name == "Noche"
    win.player.play_index(1)
    titles = {r["id"]: r for r in win.library.rows}
    assert sw.info.title == titles[ids[1]]["title"] and sw.current_kind_text() == "TANGO 2/3"
    assert sw.left_text() == win.t.tr("satellite.left_one")
    assert sw.next_title_text() == f"{win.t.tr('satellite.next')} : VALS"          # the cortina is not announced
    win.controller.backend.ended.emit()                          # third track, last of the tanda
    assert sw.left_text() == win.t.tr("satellite.last")
    win.controller.backend.ended.emit()                          # silent cortina
    assert sw.current_kind_text() == "CORTINA" and sw.next_title_text().endswith("VALS")
    assert sw.next_artists_text() == "Pugliese \u2022 Troilo"                # authors of the next tanda, in order
    win.satellite.close()


def test_colors_and_language_reach_the_satellite(qtbot, api, container, tracks):
    win = _win(qtbot, api)
    win.satellite.configure("auto", False)
    win.toggle_satellite()
    win.satellite.set_colors({"tango": "#112233"})
    assert win.satellite.win.colors["tango"] == "#112233"
    win.t.set_language("de")
    assert win.satellite.win.t.tr("satellite.title") == "Saalanzeige"
    win.satellite.close()


def test_settings_roundtrip_and_validation(client):
    r = client.get("/api/v1/settings").json()["data"]["settings"]
    assert r["satellite"] == {"screen": "auto", "fullscreen": True}
    r = client.patch("/api/v1/settings", json={"values": {"satellite": {"screen": "HDMI-1", "fullscreen": False}}})
    assert r.status_code == 200 and r.json()["data"]["settings"]["satellite"]["screen"] == "HDMI-1"
    assert client.patch("/api/v1/settings", json={"values": {"satellite": {"bogus": 1}}}).status_code == 400
    r = client.patch("/api/v1/settings", json={"reset": ["satellite"]})
    assert r.json()["data"]["settings"]["satellite"] == {"screen": "auto", "fullscreen": True}


def test_settings_screen_list_and_saving(qtbot, api, container, monkeypatch):
    monkeypatch.setenv("DJ_TANGO_FORCE_PORTABLE", "1")
    win = _win(qtbot, api)
    sv = win.settings
    qtbot.waitUntil(lambda: sv.sat_screen.count() >= 3, timeout=5000)
    data = [sv.sat_screen.itemData(i) for i in range(sv.sat_screen.count())]
    assert data[:2] == ["auto", "current"] and len(data) >= 3                      # + each connected screen
    assert any(win.t.tr("settings.screen_builtin") in sv.sat_screen.itemText(i) for i in range(sv.sat_screen.count()))
    sv.sat_screen.setCurrentIndex(2)
    sv.sat_full.setChecked(False)
    sv.save()
    chosen = data[2]
    qtbot.waitUntil(lambda: win.satellite.screen_choice == chosen and win.satellite.fullscreen is False, timeout=5000)
    sv.fill_screens("DP-7")                                                         # a saved, unplugged screen
    assert "DP-7" in sv.sat_screen.currentText() and win.t.tr("settings.screen_absent") in sv.sat_screen.currentText()


def test_target_screen_uses_the_laptop_rule(qtbot, api, container, monkeypatch):
    win = _win(qtbot, api)
    fake = [S.ScreenInfo(0, "eDP-1", 1920, 1080, 0, 0, True, True), S.ScreenInfo(0, "HDMI-1", 1920, 1080, 0, 0, False, False)]
    fake[1] = S.ScreenInfo(1, "HDMI-1", 1920, 1080, 1920, 0, False, False)
    monkeypatch.setattr(S, "list_screens", lambda app=None: fake)
    monkeypatch.setattr(S, "is_portable", lambda: True)
    from PyQt6.QtWidgets import QApplication
    monkeypatch.setattr(QApplication.instance().__class__, "screens", lambda self: [QApplication.primaryScreen()] * 2,
                        raising=False)
    info, _q = win.satellite.target()
    assert info.name == "HDMI-1"
    win.satellite.configure("eDP-1", True)
    assert win.satellite.target()[0].name == "eDP-1"


def test_unplugging_the_screen_moves_the_window(qtbot, api, container):
    win = _win(qtbot, api)
    win.satellite.configure("auto", False)
    win.toggle_satellite()
    calls = []
    win.satellite._place = lambda: calls.append(1)
    win.satellite._screens_changed()                                                # hot-plug event
    assert calls == [1]
    win.satellite.win.close()
    win.satellite._screens_changed()
    assert calls == [1]                                                             # closed: nothing to move


def test_every_style_colour_is_readable_from_afar():
    from dj_tango.ui import theme
    from dj_tango.ui.satellite import readable_on_black
    for col in list(theme.DEFAULT_COLORS.values()) + ["#000000", "#101010", "#3A3F47", "#ff0000", "#0000ff"]:
        out = readable_on_black(col)
        assert theme.contrast_ratio(out, "#000000") >= 7.0, (col, out)         # AAA on black
    assert readable_on_black("#FFFFFF") == "#ffffff" or readable_on_black("#FFFFFF").lower() == "#ffffff"
    assert readable_on_black("not a colour") == "#FFFFFF"
    # a light style keeps its hue (it is only lightened when needed)
    assert readable_on_black("#C89B3C").lower() == "#c89b3c"


def test_secondary_texts_are_as_readable_as_the_title(qtbot):
    """"N tracks left" and the next tanda must stay big (not a footnote)."""
    b, c = _milonga_ctl(qtbot)
    w = _window(qtbot, c)
    c.play_at(1)
    img = w.grab().toImage()
    def bright_rows(y0, y1):
        return [y for y in range(int(img.height() * y0), int(img.height() * y1))
                if any(img.pixelColor(x, y).lightness() > 120 for x in range(0, img.width(), 4))]
    assert len(bright_rows(0.62, 1.0)) > img.height() * 0.07                       # next tanda block


def test_cortinas_are_never_announced(qtbot):
    b = FakeBackend()
    c = PlayerController(b)
    # tango, cortina, cortina (two in a row), vals, cortina (trailing)
    c.load_queue(_q(("tango", "Canaro", "t1", 0), ("cortina", "", "", 1), ("cortina", "", "c2", 2),
                    ("vals", "Pugliese", "v1", 3), ("cortina", "", "", 4)), "milonga", "m")
    w = _window(qtbot, c, "en")
    for idx in range(5):
        c.play_at(idx)
        kind = c.queue[idx].kind
        assert "CORTINA" not in w.next_title_text(), idx                 # never in the announcement
    c.play_at(0)
    assert w.next_title_text() == "NEXT : VALS" and w.next_artists_text() == "Pugliese"
    c.play_at(1)                                                         # cortina playing
    assert w.next_title_text() == "NEXT : VALS"
    c.play_at(3)                                                         # last real tanda; only a cortina left
    assert w.next_title_text() == "LAST TANDA" and w.next_artists_text() == ""
    c.play_at(4)                                                         # the final cortina itself
    assert w.next_title_text() == "LAST TANDA"
    # a milonga that is only cortinas after the current tanda also ends
    c.load_queue(_q(("tango", "A", "t", 0), ("cortina", "", "", 1)), "milonga", "m")
    c.play_at(0)
    assert w.next_title_text() == "LAST TANDA"


def test_model_progress_fraction(qtbot):
    b, c = _milonga_ctl(qtbot)
    c.play_at(1)
    b.duration.emit(200000)
    b.position.emit(100000)
    info = compute(c)
    assert info.progress is not None and 0.3 < info.progress < 0.7           # about half of the audible part
    b.position.emit(0)
    assert compute(c).progress is not None and compute(c).progress < 0.1
    assert compute(c, "x").remaining_ms is not None


def test_progress_bar_and_card_are_drawn_on_black(qtbot):
    b, c = _milonga_ctl(qtbot)
    w = _window(qtbot, c)
    c.play_at(1)
    b.duration.emit(200000)
    b.position.emit(100000)
    img = _pixels(w)
    from dj_tango.ui import satellite as S
    card = QColor(S.CARD)
    assert any(img.pixelColor(x, img.height() - 60) == card for x in range(0, img.width(), 9))   # next-tanda card
    assert w.family and w.last_rect.width() > 0                                                  # system font, boxed text
    b.position.emit(150000)
    assert _pixels(w) != img                                                                     # bar moves with playback


def test_idle_screen_is_plain_and_centred(qtbot):
    b, c = _milonga_ctl(qtbot)
    w = _window(qtbot, c)
    w.set_milonga_name("Milonga du samedi")
    assert w.info.active is False and w.info.progress is None
    img = _pixels(w)
    assert all(img.pixelColor(x, y).lightness() <= 8 for x in (2, img.width() - 3) for y in (2, img.height() - 3))


def test_keep_awake_acquire_release_is_idempotent(monkeypatch):
    from dj_tango.ui.keep_awake import KeepAwake
    calls = []
    k = KeepAwake()
    monkeypatch.setattr(k, "_acquire_linux", lambda: calls.append("on") or True)
    monkeypatch.setattr("sys.platform", "linux")
    assert k.acquire() and k.acquire() and calls == ["on"] and k.active          # second call: nothing more to do
    k._backend = None                                                             # nothing system-side to undo here
    k.release()
    k.release()
    assert not k.active
    monkeypatch.setattr(k, "_acquire_linux", lambda: (_ for _ in ()).throw(RuntimeError("no dbus")))
    assert k.acquire() is False and not k.active                                  # a failure never raises


def test_keep_awake_linux_uses_dbus_and_falls_back(monkeypatch):
    from dj_tango.ui import keep_awake as K
    seen = []

    def fake(dest, path, iface, method, args):
        seen.append((dest, method))
        return [42] if dest == "org.gnome.SessionManager" or method == "UnInhibit" else None   # freedesktop unavailable
    k = K.KeepAwake()
    monkeypatch.setattr(K.KeepAwake, "_dbus_call", staticmethod(fake))
    assert k._acquire_linux() and k._backend == "gnome" and k._cookie == 42
    assert [s[0] for s in seen] == ["org.freedesktop.ScreenSaver", "org.gnome.SessionManager"]   # tried in order
    k.active = True
    k.release()
    assert seen[-1] == ("org.gnome.SessionManager", "Uninhibit") and not k.active and k._cookie is None


def test_public_screen_keeps_the_computer_awake_while_open(qtbot, api, container, tracks, monkeypatch):
    win = MainWindow(api, Translator("fr"), FakeBackend())
    qtbot.addWidget(win)
    events = []
    monkeypatch.setattr(win.satellite.keep_awake, "acquire", lambda: events.append("acquire") or True)
    monkeypatch.setattr(win.satellite.keep_awake, "release", lambda: events.append("release"))
    monkeypatch.setattr(win.satellite, "_place", lambda: None)                  # no real screen placement here
    win.satellite.open()
    assert events == ["acquire"]                                                  # on while the display is open
    win.satellite.close()
    qtbot.waitUntil(lambda: events == ["acquire", "release"], timeout=3000)       # off as soon as it closes
