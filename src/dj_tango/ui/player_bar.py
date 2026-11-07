"""Always-visible two-row player bar (icons drawn with QPainter, theme-aware).

Row 1: title + artist on the far left, characteristics on the far right.
Row 2: transport buttons (fixed place), time, progress, mute and volume.
"""
from __future__ import annotations

import os

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFontMetrics, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import (
    QHBoxLayout, QVBoxLayout, QLabel, QSizePolicy, QSlider, QToolButton, QWidget,
)

from dj_tango.ui import theme
from dj_tango.ui.library_view import fmt_ms
from dj_tango.ui.player import PlayerController, State

ICON_PX = 22


def make_icon(name: str, color: str, size: int = ICON_PX) -> QIcon:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    u = size * 2 / 24            # 24x24 design grid

    def poly(*pts: tuple[float, float]) -> None:
        p.drawPolygon(QPolygonF([QPointF(x * u, y * u) for x, y in pts]))

    def rect(x: float, y: float, w: float, h: float) -> None:
        p.drawRect(QRectF(x * u, y * u, w * u, h * u))

    if name == "play":
        poly((7, 4), (20, 12), (7, 20))
    elif name == "pause":
        rect(6, 4, 4, 16)
        rect(14, 4, 4, 16)
    elif name == "stop":
        rect(6, 6, 12, 12)
    elif name == "next":
        poly((5, 5), (15, 12), (5, 19))
        rect(16, 5, 3, 14)
    elif name == "prev":
        poly((19, 5), (9, 12), (19, 19))
        rect(5, 5, 3, 14)
    elif name in ("volume", "mute"):
        poly((3, 9), (8, 9), (13, 4), (13, 20), (8, 15), (3, 15))
        p.setBrush(Qt.BrushStyle.NoBrush)
        pen = QPen(QColor(color))
        pen.setWidthF(2 * u / 1.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        if name == "volume":
            p.drawArc(QRectF(9 * u, 8 * u, 8 * u, 8 * u), -50 * 16, 100 * 16)
            p.drawArc(QRectF(8 * u, 4.5 * u, 15 * u, 15 * u), -50 * 16, 100 * 16)
        else:
            p.drawLine(QPointF(16 * u, 9 * u), QPointF(22 * u, 15 * u))
            p.drawLine(QPointF(22 * u, 9 * u), QPointF(16 * u, 15 * u))
    p.end()
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


class ElidedLabel(QLabel):
    """Single-line label that elides instead of growing the window."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._full = ""
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

    def set_full_text(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self.updateGeometry()
        self._elide()

    def sizeHint(self) -> QSize:  # noqa: N802
        # ask for the full text width; the layout shrinks us (eliding) only when space is short
        w = QFontMetrics(self.font()).horizontalAdvance(self._full) + 4
        return QSize(w, super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(60, super().minimumSizeHint().height())

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        self._elide()

    def _elide(self) -> None:
        fm = QFontMetrics(self.font())
        self.setText(fm.elidedText(self._full, Qt.TextElideMode.ElideRight, max(10, self.width())))


class SeekSlider(QSlider):
    """Click anywhere on the groove to jump there."""

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton and self.maximum() > 0:
            x = e.position().x()
            span = self.maximum() - self.minimum()
            self.setValue(int(self.minimum() + span * x / max(1, self.width())))
            self.sliderMoved.emit(self.value())
        super().mousePressEvent(e)


class PlayerBar(QWidget):
    def __init__(self, tr, controller: PlayerController, parent: QWidget | None = None):
        super().__init__(parent)
        self.t, self.ctl = tr, controller
        self._dragging = False
        self.setObjectName("playerBar")
        self.setFixedHeight(76)

        self.kind_badge = QLabel()
        self.kind_badge.setFixedWidth(28)
        self.kind_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title = ElidedLabel()
        f = self.title.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() + 1)
        self.title.setFont(f)
        self.artist = ElidedLabel()
        self.b_prev, self.b_play, self.b_stop, self.b_next, self.b_mute = (
            self._button() for _ in range(5))
        self.cur = QLabel("0:00")
        self.tot = QLabel("0:00")
        for lb in (self.cur, self.tot):
            lb.setMinimumWidth(40)
            lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.seek = SeekSlider(Qt.Orientation.Horizontal)
        self.seek.setRange(0, 0)
        self.seek.setMinimumWidth(120)
        self.seek.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.meta = QLabel()          # BPM | key | format | state
        for lb in (self.artist, self.meta, self.cur, self.tot):
            lb.setProperty("dim", True)          # secondary text, see theme
        self.meta.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.meta.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        for b in (self.b_prev, self.b_play, self.b_stop, self.b_next, self.b_mute):
            b.setFixedSize(36, 32)     # constant size: buttons never move or resize
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(int(controller.volume * 100))
        self.volume.setFixedWidth(90)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 4, 10, 4)
        root.setSpacing(2)
        top = QHBoxLayout()                     # row 1: name left, characteristics right
        top.setSpacing(6)
        top.addWidget(self.kind_badge)
        top.addWidget(self.title)
        top.addWidget(self.artist)
        top.addStretch(1)
        top.addWidget(self.meta)
        bottom = QHBoxLayout()                  # row 2: controls, always at the same place
        bottom.setSpacing(6)
        for b in (self.b_prev, self.b_play, self.b_stop, self.b_next):
            bottom.addWidget(b)
        bottom.addSpacing(8)
        bottom.addWidget(self.cur)
        bottom.addWidget(self.seek, 1)
        bottom.addWidget(self.tot)
        bottom.addSpacing(8)
        bottom.addWidget(self.b_mute)
        bottom.addWidget(self.volume)
        root.addLayout(top)
        root.addLayout(bottom)

        self.b_prev.clicked.connect(self.ctl.previous)
        self.b_play.clicked.connect(self._toggle)
        self.b_stop.clicked.connect(self.ctl.stop)
        self.b_next.clicked.connect(self.ctl.next)
        self.b_mute.clicked.connect(lambda: self.ctl.set_muted(not self.ctl.muted))
        self.volume.valueChanged.connect(lambda v: self.ctl.set_volume(v / 100))
        self.seek.sliderPressed.connect(lambda: setattr(self, "_dragging", True))
        self.seek.sliderReleased.connect(self._seek_released)
        self.seek.sliderMoved.connect(lambda v: self.cur.setText(fmt_ms(v)))
        self.ctl.state_changed.connect(lambda _s: self.refresh())
        self.ctl.item_changed.connect(lambda _i: self.refresh())
        self.ctl.progress.connect(self._progress)
        self.ctl.volume_changed.connect(self._volume_changed)
        self.t.language_changed.connect(lambda _: self.retranslate())
        self.retranslate()

    def _button(self) -> QToolButton:
        b = QToolButton()
        b.setIconSize(QSize(ICON_PX, ICON_PX))
        b.setAutoRaise(True)
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        return b

    # -- theme ------------------------------------------------------------------------
    def icon_color(self) -> str:
        return self.palette().color(self.foregroundRole()).name()

    def changeEvent(self, e) -> None:  # noqa: N802
        super().changeEvent(e)
        if e.type() in (e.Type.PaletteChange, e.Type.StyleChange):
            self._icons()

    def _icons(self) -> None:
        c = self.icon_color()
        playing = self.ctl.state in (State.PLAYING, State.FADING)
        self.b_play.setIcon(make_icon("pause" if playing else "play", c))
        self.b_prev.setIcon(make_icon("prev", c))
        self.b_stop.setIcon(make_icon("stop", c))
        self.b_next.setIcon(make_icon("next", c))
        self.b_mute.setIcon(make_icon("mute" if self.ctl.muted or self.ctl.volume == 0 else "volume", c))

    def retranslate(self) -> None:
        tr = self.t.tr
        for b, key in ((self.b_prev, "prev"), (self.b_stop, "stop"), (self.b_next, "next")):
            b.setToolTip(tr("player." + key))
            b.setAccessibleName(tr("player." + key))
        self.seek.setAccessibleName(tr("player.seek"))
        self.volume.setAccessibleName(tr("player.volume"))
        self.volume.setToolTip(tr("player.volume"))
        self.refresh()

    # -- state -------------------------------------------------------------------------
    def _toggle(self) -> None:
        st = self.ctl.state
        if st in (State.PLAYING, State.FADING):
            self.ctl.pause()
        else:
            self.ctl.play()

    def _seek_released(self) -> None:
        self._dragging = False
        self.ctl.seek(self.seek.value())

    def _progress(self, pos: int, dur: int) -> None:
        self.seek.setMaximum(max(dur, 0))
        self.tot.setText(fmt_ms(dur) if dur else "0:00")
        if not self._dragging:
            self.seek.setValue(min(pos, dur) if dur else 0)
            self.cur.setText(fmt_ms(pos) if pos else "0:00")

    def _volume_changed(self, v: float, muted: bool) -> None:
        if self.volume.value() != int(v * 100):
            self.volume.blockSignals(True)
            self.volume.setValue(int(v * 100))
            self.volume.blockSignals(False)
        self.b_mute.setToolTip(self.t.tr("player.unmute" if muted else "player.mute"))
        self.b_mute.setAccessibleName(self.b_mute.toolTip())
        self._icons()

    def refresh(self) -> None:
        tr = self.t.tr
        st, it = self.ctl.state, self.ctl.current
        playing = st in (State.PLAYING, State.FADING)
        self.b_play.setToolTip(tr("player.pause" if playing else "player.play"))
        self.b_play.setAccessibleName(self.b_play.toolTip())
        self.b_play.setEnabled(bool(self.ctl.queue))
        self.b_prev.setEnabled(it is not None and st not in (State.IDLE, State.ENDED, State.ERROR))
        self.b_stop.setEnabled(st not in (State.IDLE,))
        self.b_next.setEnabled(st in (State.PLAYING, State.PAUSED, State.FADING)
                               and self.ctl.upcoming is not None)
        self.seek.setEnabled(bool(it and it.path) and st not in (State.IDLE, State.ENDED, State.ERROR))
        if it:
            self.title.set_full_text(it.title or it.label)
            self.artist.set_full_text(it.artist)
            theme.set_kind(self.kind_badge, it.kind)
            self.kind_badge.setText(theme.KIND_ICONS.get(it.kind, ""))
            self.kind_badge.setToolTip(tr("kind." + it.kind))
            bits = []
            if it.bpm:
                bits.append(f"{it.bpm:.0f} BPM")
            if it.key:
                bits.append(it.key)
            if it.path:
                ext = os.path.splitext(it.path)[1].lstrip(".").upper()
                if ext:
                    bits.append(ext)
            bits.append(tr("player.state." + st.value))
            self.meta.setText("  |  ".join(bits))
        else:
            self.title.set_full_text(tr("player.no_track"))
            self.artist.set_full_text("")
            theme.set_kind(self.kind_badge, "")
            self.kind_badge.setText("")
            self.kind_badge.setToolTip("")
            self.meta.setText(tr("player.state." + st.value))
            self.seek.setValue(0)
        self._icons()
