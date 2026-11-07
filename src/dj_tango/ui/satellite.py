"""Public display ("satellite"): a big, dark, high-contrast screen for the ballroom."""
from __future__ import annotations

from PyQt6.QtCore import QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PyQt6.QtWidgets import QApplication, QWidget

from dj_tango.ui import theme
from dj_tango.ui.keep_awake import KeepAwake
from dj_tango.ui.satellite_model import DASH, SatelliteInfo, compute, fmt_remaining

BG = "#000000"
FG = "#FFFFFF"
DIM = "#C9CED6"                 # secondary text: still > 12:1 on black
FONT = "DejaVu Sans"            # fallback only: the window uses the system UI font (see SatelliteWindow.family)
CARD = theme.DARK.surface       # raised surface for the "next tanda" card
TRACK = theme.DARK.surface_alt  # empty part of the progress bar


MIN_CONTRAST = 7.0              # AAA: readable from the back of a dark ballroom


def readable_on_black(color: str) -> str:
    """The style colour, lightened just enough to reach AAA contrast on the black background."""
    c = QColor(color)
    if not c.isValid():
        return FG
    for _ in range(40):
        if theme.contrast_ratio(c.name(), BG) >= MIN_CONTRAST:
            break
        c = c.lighter(108)
    return c.name() if theme.contrast_ratio(c.name(), BG) >= MIN_CONTRAST else FG


def _make_font(family: str, px: int, bold: bool, weight: QFont.Weight | None, tabular: bool) -> QFont:
    f = QFont(family)
    f.setPixelSize(px)
    f.setBold(bold)
    if weight is not None:
        f.setWeight(weight)
    if tabular:                                   # equal-width digits: the clock never "dances"
        try:
            f.setFeature(QFont.Tag("tnum"), 1)
        except (AttributeError, TypeError):       # Qt < 6.7
            pass
    return f


def fit_font(text: str, family: str, bold: bool, width: int, height: int,
             max_px: int, min_px: int = 14, wrap: bool = False, weight: QFont.Weight | None = None,
             tabular: bool = False) -> tuple[QFont, QRect]:
    """Largest font (px) such that `text` fits in width x height (wrapped over several lines if asked)."""
    lo, hi, best = min_px, max(min_px, max_px), min_px
    flags = Qt.TextFlag.TextWordWrap if wrap else 0
    while lo <= hi:
        mid = (lo + hi) // 2
        f = _make_font(family, mid, bold, weight, tabular)
        r = QFontMetrics(f).boundingRect(QRect(0, 0, max(1, width), 100000),
                                         int(Qt.AlignmentFlag.AlignCenter) | int(flags), text or " ")
        if r.width() <= width and r.height() <= height:
            best, lo = mid, mid + 1
        else:
            hi = mid - 1
    f = _make_font(family, best, bold, weight, tabular)
    return f, QFontMetrics(f).boundingRect(QRect(0, 0, max(1, width), 100000),
                                           int(Qt.AlignmentFlag.AlignCenter) | int(flags), text or " ")


class SatelliteWindow(QWidget):
    closed = pyqtSignal()

    def __init__(self, ctl, tr, colors: dict[str, str] | None = None, parent: QWidget | None = None):
        super().__init__(parent, Qt.WindowType.Window)
        self.ctl, self.t = ctl, tr
        app = QApplication.instance()
        self.family = app.font().family() if app is not None else FONT       # system UI font
        self.colors = {**theme.DEFAULT_COLORS, **(colors or {})}
        self.info = SatelliteInfo()
        self.milonga_name = ""
        self.last_rect = QRect()
        self.setWindowTitle(tr.tr("satellite.title"))
        self.setObjectName("satellite")
        self.setStyleSheet(f"#satellite {{ background: {BG}; }}")
        self.setCursor(Qt.CursorShape.BlankCursor)
        self.setMinimumSize(320, 240)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._tick = QTimer(self)
        self._tick.setInterval(250)                          # remaining time moves smoothly
        self._tick.timeout.connect(self.refresh)
        for sig in (ctl.state_changed, ctl.item_changed, ctl.queue_changed):
            sig.connect(lambda *_: self.refresh())
        ctl.progress.connect(lambda *_: self._on_progress())
        self.t.language_changed.connect(lambda _c: self.update())
        self._last_rem: str | None = None
        self.refresh()

    # -- data ---------------------------------------------------------------------------------
    def refresh(self) -> None:
        self.info = compute(self.ctl, self.milonga_name)
        self.update()

    def _on_progress(self) -> None:
        rem = fmt_remaining(compute(self.ctl).remaining_ms)
        if rem != self._last_rem:                            # repaint only when the shown time changes
            self._last_rem = rem
            self.refresh()

    def set_colors(self, colors: dict[str, str]) -> None:
        self.colors = {**theme.DEFAULT_COLORS, **colors}
        self.update()

    def set_milonga_name(self, name: str) -> None:
        self.milonga_name = name
        self.refresh()

    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        self._tick.start()
        self.refresh()

    def hideEvent(self, e) -> None:  # noqa: N802
        self._tick.stop()
        super().hideEvent(e)

    def closeEvent(self, e) -> None:  # noqa: N802
        self._tick.stop()
        super().closeEvent(e)
        self.closed.emit()

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() in (Qt.Key.Key_Escape, Qt.Key.Key_F11):
            self.close()
            return
        super().keyPressEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:  # noqa: N802
        self.close()

    # -- texts ------------------------------------------------------------------------------------
    def kind_label(self, kind: str) -> str:
        return self.t.tr("kind." + kind).upper() if kind else ""

    def current_kind_text(self) -> str:
        i = self.info
        if not i.active or not i.kind:
            return ""
        if i.in_tanda and i.kind != "cortina":
            return f"{self.kind_label(i.kind)} {i.tanda_pos}/{i.tanda_size}"
        return self.kind_label(i.kind)

    def left_text(self) -> str:
        i = self.info
        if not i.active or not i.in_tanda or i.kind == "cortina":
            return ""
        n = i.tracks_left
        return self.t.tr("satellite.left_one" if n == 1 else "satellite.left_many", n=n) if n \
            else self.t.tr("satellite.last")

    def next_title_text(self) -> str:
        i = self.info
        if not i.active or not i.in_tanda:
            return ""
        if not i.next_kind:
            return self.t.tr("satellite.end")
        return f"{self.t.tr('satellite.next')} : {self.kind_label(i.next_kind)}"

    def next_artists_text(self) -> str:
        i = self.info
        if not i.active or not i.in_tanda or not i.next_kind:
            return ""
        return " \u2022 ".join(i.next_artists) if len(i.next_artists) > 1 else (i.next_artists[0] if i.next_artists else "")

    # -- painting ----------------------------------------------------------------------------------
    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(1280, 720)

    def paintEvent(self, e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(BG))
        m = max(16, int(min(w, h) * 0.04))                     # outer margin
        i = self.info
        top_h = int((h - 2 * m) * 0.64)
        bot_top = m + top_h
        self._paint_top(p, QRect(m, m, w - 2 * m, top_h), i)
        self._paint_bottom(p, QRect(m, bot_top + m // 2, w - 2 * m, h - bot_top - m - m // 2), i)
        p.end()

    def _text(self, p: QPainter, rect: QRect, text: str, color: str, bold: bool, max_frac: float,
              wrap: bool = False, min_px: int = 14, vcenter: bool = False,
              weight: QFont.Weight | None = None, fit_text: str | None = None, tabular: bool = False) -> int:
        """Draw centred, auto-sized text in `rect`; returns the height used.

        `fit_text` sizes the font on another string (e.g. "88:88" for a clock) so the size stays constant;
        `self.last_rect` keeps the box the text really occupies."""
        if not text:
            return 0
        f, br = fit_font(fit_text or text, self.family, bold, rect.width(), rect.height(),
                         int(max_frac * self.height()), min_px, wrap, weight, tabular)
        if fit_text:
            br = QFontMetrics(f).boundingRect(QRect(0, 0, max(1, rect.width()), 100000),
                                              int(Qt.AlignmentFlag.AlignCenter), text)
        p.setFont(f)
        p.setPen(QColor(color))
        flags = int(Qt.AlignmentFlag.AlignHCenter) | int(Qt.AlignmentFlag.AlignTop) \
            | (int(Qt.TextFlag.TextWordWrap) if wrap else 0)
        top = rect.top() + (max(0, rect.height() - br.height()) // 2 if vcenter else 0)
        self.last_rect = QRect(rect.center().x() - br.width() // 2, top, br.width(), br.height())
        p.drawText(QRect(rect.left(), top, rect.width(), br.height() + 4), flags, text)
        return br.height()

    def _paint_top(self, p: QPainter, r: QRect, i: SatelliteInfo) -> None:
        if not i.active:
            self._text(p, QRect(r.left(), r.top(), r.width(), r.height()), self.milonga_name or self.t.tr("satellite.idle"),
                       FG, True, 0.14, wrap=True, vcenter=True)
            return
        # fixed blocks (share of the top zone): the layout never jumps when a title wraps
        H = r.height()
        blocks = {"artist": 0.15, "title": 0.31, "time": 0.22, "kind": 0.17, "left": 0.12}
        gap = int(H * 0.0075)
        y = r.top()

        def box(name: str) -> QRect:
            nonlocal y
            h = int(H * blocks[name])
            rect = QRect(r.left(), y, r.width(), h)
            y += h + gap
            return rect

        a_rect, t_rect, tm_rect, k_rect, l_rect = (box(n) for n in ("artist", "title", "time", "kind", "left"))
        if i.artist:
            self._text(p, a_rect, i.artist, DIM, False, 0.12, wrap=True, vcenter=True,
                       weight=QFont.Weight.Medium)
        else:                                          # no artist: the title takes both blocks
            t_rect = QRect(t_rect.left(), a_rect.top(), t_rect.width(), t_rect.bottom() - a_rect.top())
        self._text(p, t_rect, i.title or DASH, FG, True, 0.19, wrap=True, vcenter=True,
                   weight=QFont.Weight.Bold)
        bar_h = max(4, self.height() // 120)
        has_bar = i.progress is not None
        clock = QRect(tm_rect.left(), tm_rect.top(), tm_rect.width(),
                      tm_rect.height() - (bar_h * 5 if has_bar else 0))
        self._text(p, clock, ("\u23f8 " if i.paused else "") + fmt_remaining(i.remaining_ms), FG, True, 0.16,
                   vcenter=True, weight=QFont.Weight.Normal, fit_text="88:88", tabular=True)
        if has_bar:
            self._paint_progress(p, QRect(tm_rect.left(), tm_rect.bottom() - bar_h * 2, tm_rect.width(), bar_h),
                                 i.progress, readable_on_black(self.colors.get(i.kind, FG)))
        kind_text = self.current_kind_text()
        if kind_text:
            col = readable_on_black(self.colors.get(i.kind, FG))
            pad = int(k_rect.height() * 0.1)
            self._text(p, k_rect.adjusted(0, pad, 0, -pad), kind_text, col, True, 0.085, vcenter=True,
                       weight=QFont.Weight.DemiBold)
            self._pill(p, self.last_rect, col)
        left = self.left_text()
        if left:
            self._text(p, l_rect, left, FG, True, 0.06, vcenter=True)

    def _pill(self, p: QPainter, text_rect: QRect, color: str) -> None:
        """Rounded outline around the tanda type (colour + text + outline: never colour alone)."""
        px = int(text_rect.height() * 0.55)
        py = int(text_rect.height() * 0.12)
        r = text_rect.adjusted(-px, -py, px, py)
        pen = QPen(QColor(color))
        pen.setWidth(max(2, self.height() // 270))
        p.save()
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.restore()

    def _paint_progress(self, p: QPainter, area: QRect, fraction: float, color: str) -> None:
        """Slim rounded progress bar, centred, 44 % of the width."""
        w = int(area.width() * 0.44)
        track = QRect(area.center().x() - w // 2, area.top(), w, area.height())
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(TRACK))
        p.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        done = int(track.width() * min(1.0, max(0.0, fraction)))
        if done > 0:
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRect(track.left(), track.top(), max(done, track.height()), track.height()),
                              track.height() / 2, track.height() / 2)
        p.restore()

    def _paint_bottom(self, p: QPainter, r: QRect, i: SatelliteInfo) -> None:
        head = self.next_title_text()
        if not head:
            return
        names = self.next_artists_text()
        p.save()                                        # raised rounded card instead of a hard separator
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(CARD))
        radius = min(r.height() * 0.14, r.width() * 0.03)
        p.drawRoundedRect(r, radius, radius)
        p.restore()
        inner = r.adjusted(int(radius), int(radius * 0.6), -int(radius), -int(radius * 0.6))
        gap = inner.height() // 20
        used = self._text(p, QRect(inner.left(), inner.top(), inner.width(), int(inner.height() * 0.48)), head,
                          readable_on_black(self.colors.get(i.next_kind, FG)), True, 0.13,
                          weight=QFont.Weight.DemiBold)
        if names:
            self._text(p, QRect(inner.left(), inner.top() + used + gap, inner.width(), inner.height() - used - gap),
                       names, FG, False, 0.12, wrap=True, weight=QFont.Weight.Medium)


class SatelliteManager:
    """Owns the satellite window: opens it on the right screen and follows screens plugged/unplugged."""

    def __init__(self, main_window, ctl, tr):
        from PyQt6.QtWidgets import QApplication

        self.main, self.ctl, self.t = main_window, ctl, tr
        self.screen_choice = "auto"
        self.fullscreen = True
        self.colors: dict[str, str] = {}
        self.milonga_name = ""
        self.win: SatelliteWindow | None = None
        self.keep_awake = KeepAwake()                   # no auto-lock / screensaver while the display is open
        app = QApplication.instance()
        if app is not None:
            app.screenAdded.connect(lambda _s: self._screens_changed())
            app.screenRemoved.connect(lambda _s: self._screens_changed())

    # -- state ---------------------------------------------------------------------------------------
    def is_open(self) -> bool:
        return self.win is not None and self.win.isVisible()

    def configure(self, choice: str, fullscreen: bool) -> None:
        changed = (choice, fullscreen) != (self.screen_choice, self.fullscreen)
        self.screen_choice, self.fullscreen = choice or "auto", fullscreen
        if changed and self.is_open():
            self._place()

    def set_colors(self, colors: dict[str, str]) -> None:
        self.colors = colors
        if self.win:
            self.win.set_colors(colors)

    def set_milonga_name(self, name: str) -> None:
        self.milonga_name = name
        if self.win:
            self.win.set_milonga_name(name)

    # -- screens -----------------------------------------------------------------------------------------
    def target(self):
        """(ScreenInfo, QScreen) the satellite should be on right now, or (None, None)."""
        from PyQt6.QtWidgets import QApplication

        from dj_tango.ui import screens as S

        infos = S.list_screens()
        cur = None
        handle = self.main.windowHandle()
        if handle is not None and handle.screen() is not None:
            cur = QApplication.instance().screens().index(handle.screen()) \
                if handle.screen() in QApplication.instance().screens() else None
        info = S.pick_screen(infos, self.screen_choice, current_index=cur)
        if info is None:
            return None, None
        return info, QApplication.instance().screens()[info.index]

    def _place(self) -> None:
        if self.win is None:
            return
        info, qscreen = self.target()
        if qscreen is None:
            return
        geo = qscreen.geometry()
        if self.win.isFullScreen():
            self.win.showNormal()                       # leave fullscreen before moving to another screen
        handle = self.win.windowHandle()
        if handle is not None:
            handle.setScreen(qscreen)
        self.win.setGeometry(geo.x() + 40, geo.y() + 40, min(1280, geo.width() - 80),
                             min(720, geo.height() - 80)) if not self.fullscreen else self.win.setGeometry(geo)
        if self.fullscreen:
            self.win.showFullScreen()
        else:
            self.win.show()

    def _screens_changed(self) -> None:
        if self.is_open():
            self._place()                               # a screen appeared/disappeared: re-pick it

    # -- open / close ---------------------------------------------------------------------------------------
    def open(self) -> bool:
        if self.win is None:
            self.win = SatelliteWindow(self.ctl, self.t, self.colors)
            self.win.closed.connect(self._on_closed)
        self.win.set_milonga_name(self.milonga_name)
        self.win.show()
        self.keep_awake.acquire()
        self._place()
        self.win.raise_()
        self.win.activateWindow()
        return True

    def close(self) -> None:
        if self.win is not None and self.win.isVisible():
            self.win.close()

    def toggle(self) -> bool:
        if self.is_open():
            self.close()
            return False
        return self.open()

    def _on_closed(self) -> None:
        self.keep_awake.release()
        self.on_closed()

    def on_closed(self) -> None:         # replaced by the main window to refresh its button
        pass
