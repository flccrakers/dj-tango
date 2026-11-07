"""Left navigation sidebar (icon + label), driving the stacked pages of the main window."""
from __future__ import annotations


from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import QButtonGroup, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from dj_tango.ui import theme

ICON_PX = 20
FULL_W, COMPACT_W = 176, 56      # icon + label, or icons only when the window is narrow


def nav_icon(name: str, color: str, size: int = ICON_PX) -> QIcon:
    """Thin-stroke icons on a 24x24 grid: library, player, settings."""
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    u = size * 2 / 24
    pen = QPen(QColor(color))
    pen.setWidthF(1.7 * u)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    if name == "library":                      # music note
        p.drawLine(QPointF(9 * u, 18 * u), QPointF(9 * u, 5 * u))
        p.drawLine(QPointF(9 * u, 5 * u), QPointF(19 * u, 3 * u))
        p.drawLine(QPointF(19 * u, 3 * u), QPointF(19 * u, 16 * u))
        p.drawEllipse(QRectF(4.5 * u, 15.5 * u, 5 * u, 5 * u))
        p.drawEllipse(QRectF(14.5 * u, 13.5 * u, 5 * u, 5 * u))
    elif name == "player":                     # play in a circle
        p.drawEllipse(QRectF(3 * u, 3 * u, 18 * u, 18 * u))
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(10 * u, 8 * u), QPointF(16 * u, 12 * u), QPointF(10 * u, 16 * u)]))
    elif name == "settings":                   # sliders
        for y, x in ((7, 9), (12, 15), (17, 8)):
            p.drawLine(QPointF(4 * u, y * u), QPointF(20 * u, y * u))
            p.setBrush(QColor(theme.tokens("dark" if QColor(color).lightness() > 128 else "light").window))
            p.drawEllipse(QRectF((x - 2.2) * u, (y - 2.2) * u, 4.4 * u, 4.4 * u))
    p.end()
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


class Sidebar(QWidget):
    selected = pyqtSignal(int)

    ICONS = ("library", "player", "settings")

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(COMPACT_W)
        self.setMaximumWidth(FULL_W)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self._labels: list[str] = [""] * 3
        self._compact = False
        self.buttons: list[QPushButton] = []
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(theme.SP_M, theme.SP_L, theme.SP_M, theme.SP_L)
        lay.setSpacing(theme.SP_XS)
        for i, name in enumerate(self.ICONS):
            b = QPushButton()
            b.setCheckable(True)
            b.setFlat(True)
            b.setIconSize(QSize(ICON_PX, ICON_PX))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            b.setProperty("navIcon", name)
            self._group.addButton(b, i)
            self.buttons.append(b)
            lay.addWidget(b)
        lay.addStretch(1)
        self.buttons[0].setChecked(True)
        self._group.idClicked.connect(self.selected)
        self._icons()

    def set_current(self, i: int) -> None:
        if 0 <= i < len(self.buttons):
            self.buttons[i].setChecked(True)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(FULL_W, 200)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(COMPACT_W, 100)

    def set_labels(self, labels: list[str], shortcuts: list[str]) -> None:
        self._labels = list(labels)
        for b, text, sc in zip(self.buttons, labels, shortcuts):
            b.setToolTip(f"{text}  ({sc})")
            b.setAccessibleName(text)
        self._apply_compact()

    def _apply_compact(self) -> None:
        compact = self.width() < 120
        self._compact = compact
        for b, text in zip(self.buttons, self._labels):
            b.setText("" if compact else text)
        self.layout().setContentsMargins(*(((theme.SP_S,) * 2 + (theme.SP_S,) * 2) if compact
                                           else (theme.SP_M, theme.SP_L, theme.SP_M, theme.SP_L)))

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        if (self.width() < 120) != self._compact:
            self._apply_compact()

    def _icons(self) -> None:
        c = self.palette().color(self.foregroundRole()).name()
        for b in self.buttons:
            b.setIcon(nav_icon(b.property("navIcon"), c))

    def changeEvent(self, e) -> None:  # noqa: N802
        super().changeEvent(e)
        if e.type() in (e.Type.PaletteChange, e.Type.StyleChange):
            self._icons()
