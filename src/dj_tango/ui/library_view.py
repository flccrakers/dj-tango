from __future__ import annotations

from PyQt6.QtCore import QItemSelection, QItemSelectionModel, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QHeaderView, QGridLayout, QSizePolicy, QMenu, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QFrame, QMessageBox, QStackedWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from dj_tango.ui import theme
from dj_tango.ui.empty_state import EmptyState
from dj_tango.ui.dnd import TrackTable
from dj_tango.ui.tag_dialog import TagDialog

MAX_ROWS = 20000   # the whole library is shown at once; the API caps a single page here
COLS = ["title", "artist", "date", "kind", "bpm", "energy", "key", "duration", "lead", "trail", "status"]
KIND_COL = COLS.index("kind")
COL_WIDTHS = [220, 150, 90, 130, 70, 70, 60, 80, 80, 80, 100]
# columns by decreasing importance: the less important ones hide first when the table is narrow
COL_PRIORITY = ["title", "kind", "artist", "bpm", "duration", "date", "energy", "key", "status", "lead", "trail"]
TITLE_MIN_W = 180


def fmt_silence(ms: int | None) -> str:
    """Seconds with one decimal; '-' when the track has not been analysed yet."""
    return "-" if ms is None else f"{ms / 1000:.1f} s"


def fmt_ms(ms: int | None) -> str:
    if not ms:
        return "-"
    s = ms // 1000
    return f"{s // 60}:{s % 60:02d}"


def year_of(date: str | None) -> str:
    """Year part ('1945') of a tag date such as '1945', '1945-03' or '1945-03-21'."""
    return (date or "")[:4] if (date or "")[:4].isdigit() else ""


def fmt_hms(ms: int | None) -> str:
    """Hours:minutes:seconds ('2:15:20'), for long durations such as a whole milonga."""
    if not ms:
        return "-"
    s = ms // 1000
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


class LibraryView(QWidget):
    selection_changed = pyqtSignal(list)   # list[dict] of selected tracks
    track_activated = pyqtSignal(dict)     # double-click on a track
    tracks_updated = pyqtSignal(list)      # rows edited (list[dict])
    analysis_requested = pyqtSignal(int)    # n tracks sent to analysis
    tracks_deleted = pyqtSignal(list)      # ids removed from disk and database
    message = pyqtSignal(str)
    scan_requested = pyqtSignal()

    def __init__(self, api, tr, parent: QWidget | None = None):
        super().__init__(parent)
        self.api, self.t = api, tr
        self.colors: dict[str, str] = dict(theme.DEFAULT_COLORS)
        self.total, self.rows = 0, []
        self._scanning = False
        self._color_cache: dict[str, QIcon] = {}

        self.search = QLineEdit()
        self.search.setAccessibleName("search")
        self.kind = QComboBox()
        self.analyzed = QComboBox()
        self.bpm_min, self.bpm_max = QDoubleSpinBox(), QDoubleSpinBox()
        for sb in (self.bpm_min, self.bpm_max):
            sb.setRange(0, 400)
            sb.setSpecialValueText("-")
        self.btn_analyze = QPushButton()
        self.btn_edit = QPushButton()
        self.btn_scan = QPushButton()
        theme.set_role(self.btn_scan, "primary")
        self.table = TrackTable(0, len(COLS))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for c, w in enumerate(COL_WIDTHS):
            hh.resizeSection(c, w)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)      # title takes the room left
        hh.setMinimumSectionSize(48)
        hh.setSectionsClickable(True)                      # click a header: sort, click again: reverse
        hh.setSortIndicatorShown(True)
        hh.setSortIndicatorClearable(True)                 # third click: back to the order of addition
        hh.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        hh.sortIndicatorChanged.connect(lambda *_: self.refresh())
        self.table.viewport().installEventFilter(self)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.zoom = 100
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        self.count_lbl = QLabel()

        top = QGridLayout()                       # wraps on two rows so the list can stay narrow
        self.btn_filters = QPushButton()                       # search stays visible, filters fold away
        self.btn_filters.setCheckable(True)
        self.btn_filters.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.filter_panel = QWidget()
        fl = QGridLayout(self.filter_panel)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(theme.SP_S)
        fl.addWidget(self.kind, 0, 0)
        fl.addWidget(self.analyzed, 0, 1)
        fl.addWidget(self.bpm_min, 0, 2)
        fl.addWidget(self.bpm_max, 0, 3)
        for c in range(4):
            fl.setColumnStretch(c, 1)
        self.filter_panel.setVisible(False)
        top.addWidget(self.search, 0, 0, 1, 3)
        top.addWidget(self.btn_filters, 0, 3)
        top.addWidget(self.filter_panel, 1, 0, 1, 4)
        top.addWidget(self.btn_edit, 2, 0, 1, 2)
        top.addWidget(self.btn_analyze, 2, 2, 1, 2)
        for w in (self.search, self.kind, self.analyzed, self.bpm_min, self.bpm_max):
            w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            w.setMinimumWidth(40)
        for c in range(4):
            top.setColumnStretch(c, 1)
        bottom = self.bottom = QHBoxLayout()
        bottom.addWidget(self.count_lbl, 1, Qt.AlignmentFlag.AlignLeft)
        bottom.addWidget(self.btn_scan)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(theme.SP_M, theme.SP_L, theme.SP_M, theme.SP_L)
        lay.setSpacing(theme.SP_M)
        top.setSpacing(theme.SP_S)
        lay.addLayout(top)
        self.empty = EmptyState()
        self.empty.button.clicked.connect(self.scan_requested.emit)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.table)
        self.stack.addWidget(self.empty)
        lay.addWidget(self.stack, 1)
        lay.addLayout(bottom)

        self._debounce = QTimer(self, singleShot=True, interval=300)
        self._debounce.timeout.connect(self._filters_changed)
        self.search.textChanged.connect(lambda _: self._debounce.start())
        self.kind.currentIndexChanged.connect(self._filters_changed)
        self.analyzed.currentIndexChanged.connect(self._filters_changed)
        self.bpm_min.editingFinished.connect(self._filters_changed)
        self.bpm_max.editingFinished.connect(self._filters_changed)
        self.btn_filters.toggled.connect(self.filter_panel.setVisible)
        self.btn_analyze.clicked.connect(self.analyze_selected)
        self.btn_edit.clicked.connect(self.edit_selected)
        self.btn_scan.clicked.connect(self.scan_requested.emit)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        QShortcut(QKeySequence("F2"), self.table, activated=self.edit_selected,
                  context=Qt.ShortcutContext.WidgetShortcut)
        self.table.cellDoubleClicked.connect(self._double_clicked)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.t.language_changed.connect(lambda _: self.retranslate())
        self.retranslate()

    def eventFilter(self, obj, e) -> bool:  # noqa: N802
        if obj is self.table.viewport() and e.type() == e.Type.Resize:
            self._fit_columns(e.size().width())
        return super().eventFilter(obj, e)

    def _scaled(self, n: int) -> int:
        return round(n * self.zoom / 100)

    def _col_w(self, name: str) -> int:
        return self._scaled(COL_WIDTHS[COLS.index(name)])

    def set_zoom(self, pct: int) -> None:
        """Scale the text, the row height and the column widths of the table."""
        self.zoom = pct
        f = theme.zoomed_font(pct)
        self.table.setFont(f)
        self.table.horizontalHeader().setFont(f)
        self.table.verticalHeader().setDefaultSectionSize(self._scaled(32))
        hh = self.table.horizontalHeader()
        hh.setMinimumSectionSize(self._scaled(48))
        for c, w in enumerate(COL_WIDTHS):
            if c:                                           # the title column stretches
                hh.resizeSection(c, self._scaled(w))
        self._fit_columns()

    def _fit_columns(self, width: int | None = None) -> None:
        """Show as many columns as fit (most important first); the title always stays."""
        width = self.table.viewport().width() if width is None else width
        used = self._scaled(TITLE_MIN_W)
        visible = {"title"}
        for name in COL_PRIORITY[1:]:
            w = self._col_w(name)
            if used + w <= width:
                used += w
                visible.add(name)
        for i, name in enumerate(COLS):
            self.table.setColumnHidden(i, name not in visible)

    def set_scanning(self, on: bool) -> None:
        self._scanning = on
        self.btn_scan.setEnabled(not on)               # one scan at a time
        self.btn_scan.setText(self.t.tr("scan.running" if on else "scan.button"))
        if hasattr(self, "empty"):
            self.empty.button.setEnabled(not on)

    def add_footer_widget(self, w: QWidget) -> None:
        """Room for a widget at the right of the footer (used by the workspace toggle)."""
        self.bottom.addWidget(w)

    def retranslate(self) -> None:
        tr = self.t.tr
        self.search.setPlaceholderText(tr("library.search"))
        k, a = self.kind.currentIndex(), self.analyzed.currentIndex()
        self.kind.blockSignals(True)
        self.analyzed.blockSignals(True)
        self.kind.clear()
        self.kind.addItem(tr("kind.all"), None)
        for kd in ("tango", "vals", "milonga", "cortina"):
            self.kind.addItem(f"{theme.KIND_ICONS[kd]} {tr('kind.' + kd)}", kd)
        self.analyzed.clear()
        for key, val in (("any", None), ("yes", True), ("no", False)):
            self.analyzed.addItem(tr(f"library.analyzed.{key}"), val)
        self.kind.setCurrentIndex(max(k, 0))
        self.analyzed.setCurrentIndex(max(a, 0))
        self.kind.blockSignals(False)
        self.analyzed.blockSignals(False)
        self.bpm_min.setPrefix(tr("library.bpm_min") + " ")
        self.bpm_max.setPrefix(tr("library.bpm_max") + " ")
        self.btn_filters.setText(tr("library.filters"))
        self.btn_analyze.setText(tr("track.analyze"))
        self.btn_edit.setText(tr("tags.edit_button"))
        self.set_scanning(self._scanning)
        self._sync_edit_button()
        self.table.setHorizontalHeaderLabels([tr("track.col." + c) for c in COLS])
        self._fill()

    # -- data ----------------------------------------------------------------------
    def params(self) -> dict:
        p: dict = {"page": 1, "page_size": MAX_ROWS}
        if self.search.text().strip():
            p["query"] = self.search.text().strip()
        if self.kind.currentData():
            p["kind"] = self.kind.currentData()
        if self.analyzed.currentData() is not None:
            p["analyzed"] = str(self.analyzed.currentData()).lower()
        if self.bpm_min.value() > 0:
            p["bpm_min"] = self.bpm_min.value()
        if self.bpm_max.value() > 0:
            p["bpm_max"] = self.bpm_max.value()
        hh = self.table.horizontalHeader()
        if 0 <= hh.sortIndicatorSection() < len(COLS):
            p["sort"] = COLS[hh.sortIndicatorSection()]
            p["order"] = "desc" if hh.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder else "asc"
        return p

    def _filters_changed(self) -> None:
        active = any((self.kind.currentData(), self.analyzed.currentData() is not None,
                      self.bpm_min.value() > 0, self.bpm_max.value() > 0))
        self.btn_filters.setProperty("active", active)          # gold dot-style hint when filters apply
        self.btn_filters.style().unpolish(self.btn_filters)
        self.btn_filters.style().polish(self.btn_filters)
        self.refresh()

    def refresh(self) -> None:
        self.api.get("/tracks", params=self.params(), on_success=self._loaded)

    def _loaded(self, data: dict) -> None:
        self.rows, self.total = data["items"], data["total"]
        self._fill()

    def _status_text(self, r: dict) -> str:
        key = "missing" if r["missing"] else ("analyzed" if r["analyzed_at"] else "pending")
        return self.t.tr("track.status." + key)

    def _fill(self) -> None:
        tr = self.t.tr
        sel = {r["id"] for r in self.selected_tracks()}
        tbl = self.table
        tbl.setUpdatesEnabled(False)          # one repaint for the whole list, not one per cell
        tbl.blockSignals(True)
        tbl.clearSelection()
        tbl.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            vals = [r["title"] or "", r["artist"] or "", r.get("date") or "-",
                    f"{theme.KIND_ICONS[r['kind']]} {tr('kind.' + r['kind'])}",
                    f"{r['bpm']:.0f}" if r["bpm"] else "-",
                    f"{r['energy']:.2f}" if r["energy"] is not None else "-",
                    r["key"] or "-", fmt_ms(r["duration_ms"]),
                    fmt_silence(r.get("leading_silence_ms")), fmt_silence(r.get("trailing_silence_ms")),
                    self._status_text(r)]
            for j, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if j == KIND_COL:  # kind cell: colour + label + icon (never colour alone)
                    it.setIcon(self._kind_dot(r["kind"]))
                it.setData(Qt.ItemDataRole.UserRole, r["id"])
                tbl.setItem(i, j, it)
        if sel:                                # restore the selection in a single operation
            selection = QItemSelection()
            last = len(COLS) - 1
            for i, r in enumerate(self.rows):
                if r["id"] in sel:
                    selection.select(tbl.model().index(i, 0), tbl.model().index(i, last))
            tbl.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.Select)
        tbl.blockSignals(False)
        tbl.setUpdatesEnabled(True)
        shown = len(self.rows)
        self.count_lbl.setText(tr("library.count", n=shown) if shown >= self.total
                               else tr("library.count_partial", shown=shown, total=self.total))
        self._sync_edit_button()
        self._sync_empty()

    def _has_filters(self) -> bool:
        return bool(self.search.text().strip() or self.kind.currentData() or
                    self.analyzed.currentData() is not None or self.bpm_min.value() > 0 or self.bpm_max.value() > 0)

    def _sync_empty(self) -> None:
        """Empty library -> invitation to scan; no match for the filters -> short hint."""
        tr = self.t.tr
        if self.rows:
            self.stack.setCurrentWidget(self.table)
            return
        if self._has_filters():
            self.empty.set_texts(tr("empty.results.title"), tr("empty.results.hint"))
        else:
            self.empty.set_texts(tr("empty.library.title"), tr("empty.library.hint"),
                                 tr("empty.library.action"))
        self.empty.button.setEnabled(not self._scanning)
        self.stack.setCurrentWidget(self.empty)

    def _kind_dot(self, kind: str) -> QIcon:
        """Small round colour marker (cached per kind); the text label always accompanies it."""
        cache = self._color_cache
        if kind not in cache:
            pm = QPixmap(28, 28)
            pm.setDevicePixelRatio(2)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setBrush(QColor(theme.kind_color(self.colors, kind)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(2, 2, 10, 10)
            p.end()
            cache[kind] = QIcon(pm)
        return cache[kind]

    def _selection_changed(self) -> None:
        self._sync_edit_button()
        self.selection_changed.emit(self.selected_tracks())

    def _sync_edit_button(self) -> None:
        self.btn_edit.setEnabled(bool(self.selected_tracks()))

    def _menu(self, pos) -> None:
        if not self.selected_tracks():
            return
        m = QMenu(self)
        m.addAction(self.t.tr("tags.edit_button"), self.edit_selected)
        m.addAction(self.t.tr("track.analyze"), self.analyze_selected)
        m.addAction(self.t.tr("track.copy"), self.copy_selected)
        m.addAction(self.t.tr("track.copy_artist"), lambda: self.copy_field("artist"))
        m.addAction(self.t.tr("track.copy_title"), lambda: self.copy_field("title"))
        m.addSeparator()
        m.addAction(self.t.tr("track.delete"), self.delete_selected)
        m.exec(self.table.viewport().mapToGlobal(pos))

    def copy_selected(self) -> str:
        """Put 'Artist - Title' on the clipboard (one line per selected track)."""
        lines = [" - ".join(x for x in (r.get("artist"), r.get("title")) if x) for r in self.selected_tracks()]
        text = "\n".join(line for line in lines if line)
        if text:
            QApplication.clipboard().setText(text)
            self.message.emit(self.t.tr("track.copied", n=len(lines)))
        return text

    def copy_field(self, field: str) -> str:
        """Put the artist or title (one line per selected track) on the clipboard."""
        text = "\n".join(v for r in self.selected_tracks() if (v := r.get(field)))
        if text:
            QApplication.clipboard().setText(text)
            self.message.emit(self.t.tr("track.copied", n=len(text.splitlines())))
        return text

    def edit_selected(self) -> None:
        rows = self.selected_tracks()
        if not rows:
            return
        dlg = TagDialog(self.t, rows, self, zoom=self.zoom)
        if dlg.exec():
            self.save_tags([r["id"] for r in rows], dlg.changes())

    def save_tags(self, ids: list[str], changes: dict) -> None:
        """PATCH the tags; refresh the list from the answer, report per-track failures."""
        if not changes:
            return
        body = {"ids": ids, "changes": changes}

        def ok(rep: dict) -> None:
            updated = {t["id"]: t for t in rep["tracks"]}
            self.rows = [updated.get(r["id"], r) for r in self.rows]
            self._fill()
            self.tracks_updated.emit(list(updated.values()))
            if rep["failed"]:
                reasons = sorted({self.t.tr("tags.reason." + f["reason"]) for f in rep["failed"]})
                self.message.emit(self.t.tr("tags.partial", ok=len(updated), failed=len(rep["failed"]),
                                            reasons=", ".join(reasons)))
            else:
                self.message.emit(self.t.tr("tags.saved", n=len(updated)))

        self.api.patch("/tracks", json=body, on_success=ok,
                       on_error=lambda e: self.message.emit(self.t.tr("error.generic", message=e.message)))

    def _double_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self.rows):
            self.track_activated.emit(self.rows[row])

    def selected_tracks(self) -> list[dict]:
        idx = {i.row() for i in self.table.selectedIndexes()}
        return [self.rows[i] for i in sorted(idx) if i < len(self.rows)]

    def delete_selected(self) -> None:
        rows = self.selected_tracks()
        if not rows:
            return
        tr = self.t.tr
        if len(rows) == 1:
            r = rows[0]
            text = tr("track.delete.confirm_one", title=r.get("title") or "", artist=r.get("artist") or "-")
        else:
            text = tr("track.delete.confirm_many", n=len(rows))
        box = QMessageBox(QMessageBox.Icon.Warning, tr("track.delete.title"), text,
                          QMessageBox.StandardButton.NoButton, self)
        yes = box.addButton(tr("track.delete"), QMessageBox.ButtonRole.DestructiveRole)
        no = box.addButton(tr("common.cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(no)
        box.exec()
        if box.clickedButton() is not yes:
            return
        ids = [r["id"] for r in rows]

        def ok(rep: dict) -> None:
            gone = set(rep["deleted"])
            self.rows = [r for r in self.rows if r["id"] not in gone]
            self._fill()
            self._sync_empty()
            self.tracks_deleted.emit(list(gone))
            if rep["failed"]:
                self.message.emit(tr("track.delete.partial", ok=len(gone), failed=len(rep["failed"])))
            else:
                self.message.emit(tr("track.delete.done", n=len(gone)))

        self.api.post("/tracks/delete", json={"ids": ids}, on_success=ok,
                      on_error=lambda e: self.message.emit(tr("error.generic", message=e.message)))

    def analyze_selected(self) -> None:
        rows = self.selected_tracks()
        if not rows:
            return
        self.message.emit(self.t.tr("scan.analysis_requested", n=len(rows)))   # instant feedback
        self.analysis_requested.emit(len(rows))
        for r in rows:
            self.api.post(f"/tracks/{r['id']}/analyze")

    def set_colors(self, colors: dict[str, str]) -> None:
        self.colors = {**theme.DEFAULT_COLORS, **colors}
        self._color_cache = {}
        self._fill()
