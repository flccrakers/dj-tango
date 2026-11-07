"""Centered placeholder (icon, title, hint, optional action) shown instead of an empty list."""
from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from dj_tango.ui import theme


def _glyph(color: str, size: int = 44) -> QPixmap:
    """Vinyl-record glyph: ring + centre dot."""
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color))
    pen.setWidthF(size * 0.07)
    p.setPen(pen)
    p.drawEllipse(QRectF(size * 0.1, size * 0.1, size * 1.8, size * 1.8))
    p.drawEllipse(QRectF(size * 0.55, size * 0.55, size * 0.9 + size * 0.1, size * 0.9 + size * 0.1))
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(size * 0.9, size * 0.9, size * 0.2 + size * 0.2, size * 0.2 + size * 0.2))
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


class EmptyState(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("emptyState")
        self.icon = QLabel()
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title = QLabel()
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title.setWordWrap(True)
        self.title.setProperty("emptyTitle", True)
        self.hint = QLabel()
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setWordWrap(True)
        self.hint.setProperty("dim", True)
        self.button = QPushButton()
        theme.set_role(self.button, "primary")
        self.button.hide()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(theme.SP_XL, theme.SP_XL, theme.SP_XL, theme.SP_XL)
        lay.setSpacing(theme.SP_S)
        lay.addStretch(2)
        lay.addWidget(self.icon)
        lay.addSpacing(theme.SP_S)
        lay.addWidget(self.title)
        lay.addWidget(self.hint)
        lay.addSpacing(theme.SP_M)
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(3)
        self._glyph()

    def set_texts(self, title: str, hint: str, action: str = "") -> None:
        self.title.setText(title)
        self.hint.setText(hint)
        self.button.setText(action)
        self.button.setVisible(bool(action))

    def _glyph(self) -> None:
        self.icon.setPixmap(_glyph(self.palette().color(self.palette().ColorRole.PlaceholderText).name()))

    def changeEvent(self, e) -> None:  # noqa: N802
        super().changeEvent(e)
        if e.type() in (e.Type.PaletteChange, e.Type.StyleChange):
            self._glyph()
