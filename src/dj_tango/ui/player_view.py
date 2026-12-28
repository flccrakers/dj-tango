"""Milonga playback tab: the whole milonga as a list, the playing track highlighted."""
from __future__ import annotations

import os

from PyQt6.QtCore import QSize, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QFont
from PyQt6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
    QVBoxLayout, QWidget,
)

from dj_tango.ui import theme
from dj_tango.ui.library_view import fmt_ms, year_of
from dj_tango.ui.player import ACTIVE, PlayerController, QueueItem, State, end_trim, start_offset

ROLE_INDEX = Qt.ItemDataRole.UserRole          # queue index, -1 for a tanda header
ROLE_TEXT = Qt.ItemDataRole.UserRole + 1       # the row text without the "playing" marker
ROLE_KIND = Qt.ItemDataRole.UserRole + 2


def build_queue(milonga: dict, tracks: dict[str, dict], cortina_s: int) -> list[QueueItem]:
    """Flat play order of a milonga. Tracks missing from the library stay in the list but are
    marked not playable, so the list always shows the complete milonga."""
    items: list[QueueItem] = []
    for ti, ta in enumerate(milonga["tandas"]):
        ids = ta["track_ids"]
        if not ids:
            if ta["kind"] == "cortina":               # silent cortina: a timed gap
                items.append(QueueItem("cortina", ta["label"] or "", None,
                                       ta["duration_ms"] // 1000 or cortina_s, tanda_index=ti,
                                       is_tanda_last=True))
            continue                                   # an empty tango/vals tanda plays nothing
        for i, tid in enumerate(ids):
            t = tracks.get(tid)
            last = i == len(ids) - 1
            if not t or t["missing"]:
                items.append(QueueItem(ta["kind"], tid, "", 0, tid, ti, last, tid, "", 0, None, None,
                                       playable=False))
                continue
            label = " - ".join(x for x in (t["artist"], t["title"]) if x) or os.path.basename(t["path"])
            items.append(QueueItem(ta["kind"], label, t["path"], 0, tid, ti, last,
                                   t["title"] or os.path.basename(t["path"]), t["artist"] or "",
                                   t["duration_ms"] or 0, t["bpm"], t["key"],
                                   start_ms=start_offset(t), end_trim_ms=end_trim(t, start_offset(t)),
                                   year=year_of(t.get("date"))))
    return items


class PlaylistList(QListWidget):
    """Playlist whose double-click is reported even without any selection mode."""

    row_activated = pyqtSignal(object)

    def mouseDoubleClickEvent(self, e) -> None:  # noqa: N802
        item = self.itemAt(e.position().toPoint())
        if item is not None and e.button() == Qt.MouseButton.LeftButton:
            self.row_activated.emit(item)
            e.accept()
            return
        super().mouseDoubleClickEvent(e)


class PlayerView(QWidget):
    def __init__(self, api, tr, controller: PlayerController, parent: QWidget | None = None):
        super().__init__(parent)
        self.api, self.t, self.ctl = api, tr, controller
        self.milongas: list[dict] = []
        self.items: list[QueueItem] = []          # the milonga shown in the list
        self.tag: str | None = None
        self._token = 0                           # discards answers of an outdated (re)load
        self.message = lambda _m: None            # set by the main window (status bar)
        self.combo = QComboBox()
        self.btn_load = QPushButton()
        theme.set_role(self.btn_load, "primary")
        self.btn_satellite = QPushButton()
        self.btn_satellite.setCheckable(True)
        self.now = QLabel()
        self.now.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.now.setMinimumHeight(96)                      # "now playing" card, coloured by track kind
        self.now.setWordWrap(True)
        self.now.setProperty("nowCard", True)
        self.state_lbl, self.next_lbl, self.err = QLabel(), QLabel(), QLabel()
        self.state_lbl.setProperty("dim", True)
        self.next_lbl.setProperty("dim", True)
        self.err.setProperty("error", True)
        self.err.setWordWrap(True)
        self.listw = PlaylistList()
        self.listw.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.listw.setAccessibleName("milonga playlist")
        self.zoom = 100
        self.listw.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.b_fade = QPushButton()
        self.b_full = QPushButton()
        self.b_full.setCheckable(True)
        self.b_open, self.b_re = QPushButton(), QPushButton()
        self.b_open.hide()
        self.b_re.hide()
        self._last_error_item: QueueItem | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(theme.SP_L, theme.SP_L, theme.SP_L, theme.SP_L)
        lay.setSpacing(theme.SP_M)
        top = QHBoxLayout()
        top.setSpacing(theme.SP_S)
        top.addWidget(self.combo, 1)
        top.addWidget(self.btn_load)
        top.addWidget(self.btn_satellite)
        lay.addLayout(top)
        info = QHBoxLayout()
        info.setSpacing(theme.SP_S)
        info.addWidget(self.state_lbl)
        info.addStretch(1)
        info.addWidget(self.b_full)
        info.addWidget(self.b_fade)
        lay.addWidget(self.now)
        lay.addLayout(info)
        lay.addWidget(self.next_lbl)
        lay.addWidget(self.listw, 1)
        lay.addWidget(self.err)
        er = QHBoxLayout()
        er.addWidget(self.b_open)
        er.addWidget(self.b_re)
        lay.addLayout(er)

        self.btn_load.clicked.connect(self.load_selected)
        self.b_fade.clicked.connect(self.ctl.fade_out)
        self.b_full.clicked.connect(self.ctl.toggle_cortina_full)
        self.ctl.cortina_full_changed.connect(lambda _on: self._update())
        self.b_open.clicked.connect(self._open_file)
        self.b_re.clicked.connect(self._reanalyze)
        self.listw.row_activated.connect(self._double_clicked)
        self.ctl.state_changed.connect(lambda _s: self._update())
        self.ctl.item_changed.connect(lambda _i: self._update())
        self.ctl.queue_changed.connect(self._queue_changed)
        self.ctl.error.connect(self._on_error)
        self.t.language_changed.connect(lambda _: self.retranslate())
        self.retranslate()

    # -- text ------------------------------------------------------------------------------------
    def retranslate(self) -> None:
        tr = self.t.tr
        self.btn_load.setText(tr("player.reload" if self.items else "player.load"))
        self.set_satellite_open(self.btn_satellite.isChecked())
        self.b_fade.setText(tr("player.fade"))
        self.b_full.setText(tr("player.cortina_full"))
        self.b_full.setToolTip(tr("player.cortina_full.tip"))
        self.b_open.setText(tr("player.open_file"))
        self.b_re.setText(tr("player.reanalyze"))
        self._build_list()
        self._update()

    def set_satellite_open(self, on: bool) -> None:
        self.btn_satellite.blockSignals(True)
        self.btn_satellite.setChecked(on)
        self.btn_satellite.blockSignals(False)
        self.btn_satellite.setText(self.t.tr("satellite.close" if on else "satellite.open"))
        self.btn_satellite.setToolTip("Ctrl+Maj+S")

    # -- loading -----------------------------------------------------------------------------------
    def refresh_milongas(self) -> None:
        self.api.get("/milongas", on_success=self._loaded)

    def _loaded(self, data: list[dict]) -> None:
        self.milongas = data
        cur = self.combo.currentData()
        self.combo.blockSignals(True)
        self.combo.clear()
        for m in data:
            self.combo.addItem(m["name"], m["id"])
        self.combo.setCurrentIndex(max(self.combo.findData(cur), 0))
        self.combo.blockSignals(False)

    def load_selected(self) -> None:
        mid = self.combo.currentData()
        if mid:
            self.load_milonga_id(mid)

    def load_milonga_id(self, mid: str) -> None:
        """(Re)load from the server so edits made in the editor are taken into account."""
        self._token += 1
        token = self._token
        self.api.get(f"/milongas/{mid}", on_success=lambda m: self.load_milonga(m, token),
                     on_error=lambda e: self.message(self.t.tr("error.generic", message=e.message)))

    def load_milonga(self, m: dict, token: int | None = None) -> None:
        if token is None:
            self._token += 1
            token = self._token
        ids = sorted({t for ta in m["tandas"] for t in ta["track_ids"]})
        tracks: dict[str, dict] = {}
        answered: set[str] = set()

        def finish() -> None:
            if token != self._token or len(answered) < len(ids):
                return                                  # a newer (re)load superseded this one
            self._apply(m, build_queue(m, tracks, self.ctl.cortina_s))

        if not ids:
            finish()
            return

        def got(d: dict) -> None:
            tracks[d["id"]] = d
            answered.add(d["id"])
            finish()

        for tid in ids:
            self.api.get(f"/tracks/{tid}", on_success=got,
                         on_error=lambda _e, tid=tid: (answered.add(tid), finish()))

    def _apply(self, m: dict, queue: list[QueueItem]) -> None:
        """Show the milonga; never interrupt what is playing."""
        was_playing = self.ctl.state in ACTIVE
        self.tag = m["id"]
        self.items = queue
        if was_playing:
            kept = self.ctl.replace_queue(queue, "milonga", m["id"])
            if not kept:
                self.message(self.t.tr("player.reload_not_in"))
        else:
            self.ctl.load_queue(queue, "milonga", m["id"])
        self._build_list()
        self._update()
        self.btn_load.setText(self.t.tr("player.reload"))

    # -- the list -------------------------------------------------------------------------------------
    def _queue_changed(self) -> None:
        """The controller holds the truth: the list is always drawn from its queue."""
        if self.ctl.source == "milonga" and self.ctl.queue_tag == self.tag:
            self.items = self.ctl.queue
        self._build_list()

    def _build_list(self) -> None:
        tr = self.t.tr
        self.listw.clear()
        counters: dict[str, int] = {}
        last_tanda = None
        for idx, it in enumerate(self.items):
            if it.tanda_index != last_tanda:
                last_tanda = it.tanda_index
                counters[it.kind] = counters.get(it.kind, 0) + 1
                head = QListWidgetItem(f"{theme.KIND_ICONS[it.kind]} "
                                       f"{tr('tanda.label', kind=tr('kind.' + it.kind), n=counters[it.kind])}")
                head.setData(ROLE_INDEX, -1)
                head.setData(ROLE_KIND, it.kind)
                head.setFlags(Qt.ItemFlag.ItemIsEnabled)
                head.setSizeHint(QSize(0, round(34 * self.zoom / 100)))
                f = QFont(self.listw.font())
                f.setBold(True)
                head.setFont(f)
                self.listw.addItem(head)
            row = QListWidgetItem()
            row.setData(ROLE_INDEX, idx)
            row.setData(ROLE_KIND, it.kind)
            row.setSizeHint(QSize(0, round(30 * self.zoom / 100)))
            if it.path is None:
                text = tr("tanda.silent", s=it.silence_s)
            elif not it.playable:
                text = f"{it.label}  ({tr('track.status.missing')})"
            else:
                year = f" ({it.year})" if it.year else ""
                text = f"{it.label}{year}  [{fmt_ms(it.duration_ms)}]"
            row.setData(ROLE_TEXT, text)
            self.listw.addItem(row)
        self._highlight()

    def _highlight(self) -> None:
        """Playing row: selection colour, bold and a marker (never colour alone)."""
        cur_idx = self.ctl.index if (self.ctl.source == "milonga" and self.ctl.queue_tag == self.tag
                                     and not self.ctl._detached and self.ctl.state in ACTIVE) else -2
        scroll_to = None
        if cur_idx >= len(self.items):
            cur_idx = -2
        for r in range(self.listw.count()):
            it = self.listw.item(r)
            idx = it.data(ROLE_INDEX)
            kind = it.data(ROLE_KIND) or "tango"
            col = theme.kind_color(getattr(self.ctl, "colors_hint", None), kind)
            f = QFont(self.listw.font())
            if idx == -1:                               # tanda header
                f.setBold(True)
                it.setBackground(QColor(col))
                it.setForeground(QColor(theme.readable_text(col)))
                it.setFont(f)
                continue
            playing = idx == cur_idx
            base = it.data(ROLE_TEXT)
            if playing:
                f.setBold(True)
                it.setText(f"\u25b6 {base}")
                it.setBackground(QColor(theme.SELECTION))
                it.setForeground(QColor(theme.ON_SELECTION))
                scroll_to = it
            else:
                it.setText(f"    {base}")
                it.setBackground(theme.tint(col, 70))
                it.setForeground(self.listw.palette().color(self.listw.foregroundRole()))
                if 0 <= idx < len(self.items) and self.items[idx].playable is False:
                    f.setItalic(True)
            it.setFont(f)
        if scroll_to is not None:
            self.listw.scrollToItem(scroll_to, QAbstractItemView.ScrollHint.EnsureVisible)

    def set_zoom(self, pct: int) -> None:
        """Scale the playlist text and its row heights."""
        self.zoom = pct
        self.listw.setFont(theme.zoomed_font(pct))
        self._build_list()

    def set_colors(self, colors: dict[str, str]) -> None:
        self.ctl.colors_hint = {**theme.DEFAULT_COLORS, **colors}
        self._highlight()

    def row_of(self, queue_index: int) -> int:
        for r in range(self.listw.count()):
            if self.listw.item(r).data(ROLE_INDEX) == queue_index:
                return r
        return -1

    def _double_clicked(self, row: QListWidgetItem) -> None:
        idx = row.data(ROLE_INDEX)
        if idx is None or idx < 0:
            return                                      # a tanda header
        self.play_index(idx)

    def play_index(self, idx: int) -> None:
        """Start any track of the shown milonga and carry on with the rest from there."""
        if not 0 <= idx < len(self.items):
            return
        it = self.items[idx]
        if not it.playable:
            self.message(self.t.tr("track.status.missing"))
            return
        if not (self.ctl.source == "milonga" and self.ctl.queue_tag == self.tag
                and self.ctl.queue is self.items):
            self.ctl.load_queue(self.items, "milonga", self.tag)
        self.ctl.play_at(idx)

    # -- status -----------------------------------------------------------------------------------------
    def _update(self) -> None:
        tr = self.t.tr
        cur, nxt = self.ctl.current, self.ctl.upcoming
        st = self.ctl.state
        self.state_lbl.setText(tr("player.state." + st.value))
        self.b_full.setEnabled(self.ctl.cortina_playing)
        self.b_full.blockSignals(True)
        self.b_full.setChecked(self.ctl.cortina_full)
        self.b_full.blockSignals(False)
        if cur:
            self.now.setText(f"{theme.KIND_ICONS[cur.kind]} {tr('kind.' + cur.kind)}\n{cur.label}{f' ({cur.year})' if cur.year else ''}"
                             if cur.path or cur.kind else cur.label)
            theme.set_kind(self.now, cur.kind)
        else:
            self.now.setText(tr("player.nothing"))
            theme.set_kind(self.now, "")
        self.next_lbl.setText(f"{tr('player.upcoming')}: {nxt.label if nxt else tr('player.nothing')}")
        self.b_fade.setEnabled(st == State.PLAYING)
        self._highlight()
        if st != State.ERROR:
            self.err.clear()
            self.b_open.hide()
            self.b_re.hide()

    def _on_error(self, msg: str, item: QueueItem | None) -> None:
        self._last_error_item = item
        self.err.setText(f"{self.t.tr('player.error.codec')}\n({msg})")
        self.b_open.setVisible(bool(item and item.path))
        self.b_re.setVisible(bool(item and item.track_id))
        self._update()

    def _open_file(self) -> None:
        it = self._last_error_item
        if it and it.path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(it.path)))

    def _reanalyze(self) -> None:
        it = self._last_error_item
        if it and it.track_id:
            self.api.post(f"/tracks/{it.track_id}/analyze")
