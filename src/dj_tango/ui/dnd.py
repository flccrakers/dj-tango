"""Drag and drop plumbing: tracks (library -> tanda) and tandas (re-ordering)."""
from __future__ import annotations

import json

from PyQt6.QtCore import QMimeData, QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QDrag, QFont, QFontMetrics, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView, QListWidget, QListWidgetItem, QMenu, QStyle, QStyledItemDelegate, QTableWidget,
)

from dj_tango.ui import theme

MIME_TRACKS = "application/x-dj-tango-tracks"
MIME_TANDA = "application/x-dj-tango-tanda"
MIME_ROW = "application/x-dj-tango-tanda-row"      # one track row dragged inside its tanda


def order_after_move(n: int, src: int, gap: int) -> list[int]:
    """Permutation for `POST /reorder` when tanda `src` is dropped into insertion gap `gap` (0..n).

    order[i] = current position of the tanda that ends up at position i."""
    order = list(range(n))
    order.pop(src)
    order.insert(gap - 1 if gap > src else gap, src)
    return order


class TrackTable(QTableWidget):
    """Library table: dragging rows carries the track ids."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)     # never removes the source rows

    def mimeTypes(self) -> list[str]:  # noqa: N802
        return [MIME_TRACKS]

    def mimeData(self, items) -> QMimeData:  # noqa: N802
        rows = sorted({it.row() for it in items})
        ids, seen = [], set()
        for r in rows:
            it = self.item(r, 0)
            tid = it.data(Qt.ItemDataRole.UserRole) if it else None
            if tid and tid not in seen:
                seen.add(tid)
                ids.append(tid)
        data = QMimeData()
        data.setData(MIME_TRACKS, json.dumps(ids).encode())
        data.setText("\n".join(self.item(r, 0).text() for r in rows if self.item(r, 0)))
        return data


ROLE_VIEW = Qt.ItemDataRole.UserRole + 1     # dict: {"header": str, "rows": [(track_id, text)], ...}
PAD = 3


class TandaDelegate(QStyledItemDelegate):
    """Draws a tanda as a header row + one row per track, each track with a remove cross."""

    def row_h(self, font: QFont) -> int:
        return QFontMetrics(font).height() + 8

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        v = index.data(ROLE_VIEW) or {"rows": []}
        n = 1 + len(v["rows"])
        return QSize(option.rect.width(), self.row_h(option.font) * n + 2 * PAD)

    @staticmethod
    def cross_rect(row: QRect) -> QRect:
        size = 14
        return QRect(row.right() - size - 8, row.center().y() - size // 2, size, size)

    def paint(self, p: QPainter, option, index) -> None:
        v = index.data(ROLE_VIEW) or {"header": "", "rows": []}
        bg = index.data(Qt.ItemDataRole.BackgroundRole)
        fg = index.data(Qt.ItemDataRole.ForegroundRole)
        bg = bg.color() if hasattr(bg, "color") else QColor(theme.NEUTRAL)
        fg = fg.color() if hasattr(fg, "color") else QColor(theme.ON_SELECTION)
        r = option.rect
        p.save()
        p.setClipRect(r)
        p.fillRect(r, bg)
        rh = self.row_h(option.font)
        bold = QFont(option.font)
        bold.setBold(True)
        top = r.top() + PAD

        def cross(row: QRect) -> None:
            c = self.cross_rect(row)
            pen = QPen(fg)
            pen.setWidth(2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(c.left() + 2, c.top() + 2, c.right() - 2, c.bottom() - 2)
            p.drawLine(c.right() - 2, c.top() + 2, c.left() + 2, c.bottom() - 2)

        head = QRect(r.left(), top, r.width(), rh)
        p.setFont(bold)
        p.setPen(fg)
        right_pad = 30 if v.get("header_track") else 8
        p.drawText(head.adjusted(8, 0, -right_pad, 0), Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(bold).elidedText(v["header"], Qt.TextElideMode.ElideRight,
                                                 head.width() - 8 - right_pad))
        if v.get("header_track"):
            cross(head)
        p.setFont(option.font)
        cur = v.get("current_row")
        for i, (tid, text) in enumerate(v["rows"]):
            row = QRect(r.left(), top + rh * (i + 1), r.width(), rh)
            if cur == i:
                hl = QColor(fg)
                hl.setAlpha(45)
                p.fillRect(row.adjusted(4, 1, -4, -1), hl)
            p.setPen(fg)
            removable = tid is not None
            right_pad = 30 if removable else 8
            p.drawText(row.adjusted(22, 0, -right_pad, 0), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(option.font).elidedText(text, Qt.TextElideMode.ElideRight,
                                                            row.width() - 22 - right_pad))
            if removable:
                cross(row)
        if option.state & QStyle.StateFlag.State_Selected:      # selection never relies on colour alone
            pen = QPen(QColor(theme.SELECTION))
            pen.setWidth(3)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r.adjusted(1, 1, -2, -2))
        p.restore()


class TandaList(QListWidget):
    """Tandas of the current milonga. Accepts tracks dropped on a tanda and re-orders tandas."""

    tracks_dropped = pyqtSignal(int, list)    # tanda position, track ids
    tanda_moved = pyqtSignal(int, int)        # source position, insertion gap (0..n)
    track_remove = pyqtSignal(int, str)       # tanda position, track id (cross, menu or Delete key)
    track_moved = pyqtSignal(int, str, int)   # tanda position, track id, insertion gap inside the tanda
    track_play = pyqtSignal(int, str)         # double-click on a track

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._drop_item: QListWidgetItem | None = None
        self._drop_gap: int | None = None
        self._current_row: tuple[int, str] | None = None     # (tanda position, track id)
        self._press_pos: QPoint | None = None
        self._row_gap: tuple[QListWidgetItem, int] | None = None
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setItemDelegate(TandaDelegate(self))
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.remove_text = "Remove"

    # -- what a drag from this list carries ------------------------------------------
    def mimeTypes(self) -> list[str]:  # noqa: N802
        return [MIME_TANDA, MIME_TRACKS, MIME_ROW]

    def mimeData(self, items) -> QMimeData:  # noqa: N802
        data = QMimeData()
        if items:
            data.setData(MIME_TANDA, json.dumps(items[0].data(Qt.ItemDataRole.UserRole)).encode())
        return data

    # -- rows inside a tanda --------------------------------------------------------------
    def _row_height(self) -> int:
        return QFontMetrics(self.font()).height() + 8

    def hit(self, p: QPoint) -> tuple[int, str, bool] | None:
        """Track under p as (tanda position, track id, on_cross, is_header) or None."""
        item = self.itemAt(p)
        if item is None:
            return None
        v = item.data(ROLE_VIEW) or {}
        rect = self.visualItemRect(item)
        idx = (p.y() - rect.top() - PAD) // self._row_height()
        pos = item.data(Qt.ItemDataRole.UserRole)
        if idx == 0 and v.get("header_track"):
            tid = v["header_track"]
        elif idx >= 1 and idx - 1 < len(v.get("rows", [])) and v["rows"][idx - 1][0] is not None:
            tid = v["rows"][idx - 1][0]
        else:
            return None
        row = QRect(rect.left(), rect.top() + PAD + self._row_height() * idx, rect.width(),
                    self._row_height())
        on_cross = TandaDelegate.cross_rect(row).adjusted(-6, -6, 6, 6).contains(p)
        return pos, tid, on_cross, idx == 0

    def row_rect(self, tanda_index: int, track_id: str) -> QRect | None:
        """Viewport rectangle of a track row (used by tests and keyboard helpers)."""
        item = self.item(tanda_index)
        v = item.data(ROLE_VIEW) or {}
        rect = self.visualItemRect(item)
        rh = self._row_height()
        if v.get("header_track") == track_id:
            return QRect(rect.left(), rect.top() + PAD, rect.width(), rh)
        for i, (tid, _t) in enumerate(v.get("rows", [])):
            if tid == track_id:
                return QRect(rect.left(), rect.top() + PAD + rh * (i + 1), rect.width(), rh)
        return None

    def cross_pos(self, tanda_index: int, track_id: str) -> QPoint:
        return TandaDelegate.cross_rect(self.row_rect(tanda_index, track_id)).center()

    def set_current_row(self, row: tuple[int, str] | None) -> None:
        self._current_row = row
        for i in range(self.count()):
            it = self.item(i)
            v = dict(it.data(ROLE_VIEW) or {})
            tid = None
            if row and it.data(Qt.ItemDataRole.UserRole) == row[0]:
                tid = row[1]
            v["current_row"] = next((k for k, (t, _x) in enumerate(v.get("rows", [])) if t == tid), None) \
                if tid else None
            it.setData(ROLE_VIEW, v)
        self.viewport().update()

    def current_row(self) -> tuple[int, str] | None:
        return self._current_row

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            h = self.hit(e.position().toPoint())
            if h and h[2]:                      # click on a cross: remove, never start a drag
                self.track_remove.emit(h[0], h[1])
                e.accept()
                return
            self.set_current_row((h[0], h[1]) if h else None)
            self._press_pos = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:  # noqa: N802
        h = self.hit(e.position().toPoint())
        if h and not h[2]:                      # a track (or a cortina header), not its cross
            self.track_play.emit(h[0], h[1])
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    def build_drag(self, press: QPoint) -> tuple[QMimeData, QPixmap, QPoint] | None:
        """Drag payload when the press is on a track row; None means "drag the whole tanda"."""
        h = self.hit(press)
        if h is None or h[2] or h[3]:           # nothing, a cross, or a header (tanda / cortina)
            return None
        rect = self.row_rect(h[0], h[1])
        if rect is None:
            return None
        data = QMimeData()
        data.setData(MIME_ROW, json.dumps({"tanda": h[0], "track": h[1]}).encode())
        pix = self.viewport().grab(rect)
        return data, pix, QPoint(press.x() - rect.left(), press.y() - rect.top())

    def startDrag(self, supported) -> None:  # noqa: N802
        built = self.build_drag(self._press_pos) if self._press_pos is not None else None
        if built is None:
            super().startDrag(supported)        # whole-tanda drag, as before
            return
        data, pix, hot = built
        drag = QDrag(self)
        drag.setMimeData(data)
        drag.setPixmap(pix)
        drag.setHotSpot(hot)
        drag.exec(Qt.DropAction.CopyAction, Qt.DropAction.CopyAction)

    def row_gap_at(self, item: QListWidgetItem, y: int) -> int:
        """Insertion gap (0..n) between the track rows of a tanda for vertical position y."""
        n = len((item.data(ROLE_VIEW) or {}).get("rows", []))
        rel = (y - self.visualItemRect(item).top() - PAD) / self._row_height() - 1
        return max(0, min(n, int(rel + 0.5)))

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self._current_row:
            self.track_remove.emit(*self._current_row)
            e.accept()
            return
        super().keyPressEvent(e)

    def _menu(self, pos: QPoint) -> None:
        h = self.hit(pos)
        if not h:
            return
        self.set_current_row((h[0], h[1]))
        m = QMenu(self)
        m.addAction(self.remove_text, lambda: self.track_remove.emit(h[0], h[1]))
        m.exec(self.viewport().mapToGlobal(pos))

    # -- geometry helpers --------------------------------------------------------------
    def gap_at(self, y: int) -> int:
        """Insertion gap under vertical position y (before the first item whose middle is below)."""
        for i in range(self.count()):
            if y < self.visualItemRect(self.item(i)).center().y():
                return i
        return self.count()

    def _item_at(self, p: QPoint) -> QListWidgetItem | None:
        return self.itemAt(p)

    def _clear_marks(self) -> None:
        if self._drop_item is not None or self._drop_gap is not None or self._row_gap is not None:
            self._drop_item = self._drop_gap = self._row_gap = None
            self.viewport().update()

    # -- drag events -----------------------------------------------------------------------
    def dragEnterEvent(self, e) -> None:  # noqa: N802
        md = e.mimeData()
        if md.hasFormat(MIME_TRACKS) or md.hasFormat(MIME_TANDA) or md.hasFormat(MIME_ROW):
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
        else:
            e.ignore()

    def dragMoveEvent(self, e) -> None:  # noqa: N802
        md, pos = e.mimeData(), e.position().toPoint()
        self._autoscroll(pos.y())
        self._drop_item = self._drop_gap = self._row_gap = None
        if md.hasFormat(MIME_ROW):
            src = json.loads(bytes(md.data(MIME_ROW)).decode())
            item = self._item_at(pos)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == src["tanda"]:
                self._row_gap = (item, self.row_gap_at(item, pos.y()))
                e.setDropAction(Qt.DropAction.CopyAction)
                e.accept()                      # only inside the tanda the track comes from
            else:
                e.ignore()
        elif md.hasFormat(MIME_TRACKS):
            item = self._item_at(pos)
            self._drop_item = item
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept() if item is not None else e.ignore()
        elif md.hasFormat(MIME_TANDA):
            self._drop_gap = self.gap_at(pos.y())
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
        else:
            e.ignore()
        self.viewport().update()

    def _autoscroll(self, y: int, margin: int = 24) -> None:
        """Scroll while dragging near the top/bottom edge (we handle the drag events ourselves)."""
        bar = self.verticalScrollBar()
        if y < margin:
            bar.setValue(bar.value() - bar.singleStep())
        elif y > self.viewport().height() - margin:
            bar.setValue(bar.value() + bar.singleStep())

    def dragLeaveEvent(self, e) -> None:  # noqa: N802
        self._clear_marks()
        super().dragLeaveEvent(e)

    def dropEvent(self, e) -> None:  # noqa: N802
        md, pos = e.mimeData(), e.position().toPoint()
        item = self._item_at(pos)
        gap = self.gap_at(pos.y())
        self._clear_marks()
        if md.hasFormat(MIME_ROW):
            src = json.loads(bytes(md.data(MIME_ROW)).decode())
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == src["tanda"]:
                e.setDropAction(Qt.DropAction.CopyAction)
                e.accept()
                self.track_moved.emit(src["tanda"], src["track"], self.row_gap_at(item, pos.y()))
                return
            e.ignore()
            return
        if md.hasFormat(MIME_TRACKS):
            ids = json.loads(bytes(md.data(MIME_TRACKS)).decode())
            if item is not None and ids:
                e.setDropAction(Qt.DropAction.CopyAction)
                e.accept()
                self.tracks_dropped.emit(item.data(Qt.ItemDataRole.UserRole), ids)
                return
        elif md.hasFormat(MIME_TANDA):
            src = json.loads(bytes(md.data(MIME_TANDA)).decode())
            # copy action: Qt must not delete the dragged row, the list is redrawn from the server
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
            self.tanda_moved.emit(int(src), gap)
            return
        e.ignore()

    # -- visual feedback ---------------------------------------------------------------------
    def paintEvent(self, e) -> None:  # noqa: N802
        super().paintEvent(e)
        if self._drop_item is None and self._drop_gap is None and self._row_gap is None:
            return
        p = QPainter(self.viewport())
        pen = QPen(QColor(theme.SELECTION))
        pen.setWidth(3)
        p.setPen(pen)
        if self._row_gap is not None:
            item, gap = self._row_gap
            y = self.visualItemRect(item).top() + PAD + self._row_height() * (1 + gap)
            p.drawLine(10, y, self.viewport().width() - 10, y)
        elif self._drop_item is not None:
            p.drawRect(self.visualItemRect(self._drop_item).adjusted(2, 2, -3, -3))
        elif self._drop_gap is not None:
            n = self.count()
            if n == 0:
                y = 2
            elif self._drop_gap >= n:
                y = self.visualItemRect(self.item(n - 1)).bottom()
            else:
                y = self.visualItemRect(self.item(self._drop_gap)).top()
            p.drawLine(0, y, self.viewport().width(), y)
        p.end()
