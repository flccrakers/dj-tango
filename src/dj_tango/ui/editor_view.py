from __future__ import annotations


from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QComboBox, QFileDialog, QGridLayout, QSizePolicy, QHBoxLayout, QInputDialog, QLabel, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from dj_tango.ui import theme
from dj_tango.ui.empty_state import EmptyState
from dj_tango.ui.dnd import ROLE_VIEW, TandaList, order_after_move
from dj_tango.ui.library_view import fmt_hms, fmt_ms, year_of

KINDS = ("tango", "vals", "milonga", "cortina")


def invert(order: list[int]) -> list[int]:
    inv = [0] * len(order)
    for new_pos, old_pos in enumerate(order):
        inv[old_pos] = new_pos
    return inv


class EditorView(QWidget):
    milonga_changed = pyqtSignal(dict)
    track_activated = pyqtSignal(dict)      # double-click on a track of a tanda: play it
    message = pyqtSignal(str)

    def __init__(self, api, tr, library_selection, parent: QWidget | None = None):
        super().__init__(parent)
        self.api, self.t = api, tr
        self.library_selection = library_selection   # callable -> list[dict]
        self.colors = dict(theme.DEFAULT_COLORS)
        self.milonga: dict | None = None
        self.titles: dict[str, str] = {}
        self._asked: set[str] = set()
        self._undo: list[int] | None = None
        self.cortina_default_s = 35        # length of a silent cortina (from the settings)

        self.mlist = QListWidget()
        self.zoom = 100
        self.btn_new, self.btn_del = QPushButton(), QPushButton()
        theme.set_role(self.btn_del, "danger")
        self.btn_import, self.btn_export = QPushButton(), QPushButton()
        self.status = QComboBox()
        self.total = QLabel()
        self.tlist = TandaList()
        self.tlist.setAccessibleName("tandas")
        self.kind_combo = QComboBox()
        self.btn_add, self.btn_rm = QPushButton(), QPushButton()
        self.btn_dup, self.btn_lock = QPushButton(), QPushButton()
        self.btn_tracks, self.btn_undo = QPushButton(), QPushButton()
        self.btn_undo.setEnabled(False)

        # milonga picker + actions on top, tandas below: the editor needs one column only
        self.mlist.setMaximumHeight(84)
        self.mlist.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(theme.SP_S, theme.SP_L, theme.SP_M, theme.SP_L)
        rl.setSpacing(theme.SP_S)
        rl.addWidget(self.mlist)
        acts = QGridLayout()
        acts.setSpacing(theme.SP_S)
        for i, b in enumerate((self.btn_new, self.btn_del, self.btn_import, self.btn_export)):
            acts.addWidget(b, i // 2, i % 2)              # 2 x 2: labels never get truncated
        for c in range(2):
            acts.setColumnStretch(c, 1)
        rl.addLayout(acts)
        head = QHBoxLayout()
        head.addWidget(self.status)
        head.addWidget(self.total, 1)
        rl.addLayout(head)
        self.empty = EmptyState()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.tlist)
        self.stack.addWidget(self.empty)
        rl.addWidget(self.stack, 1)
        bar = QGridLayout()
        bar.setSpacing(theme.SP_S)
        bar.addWidget(self.kind_combo, 0, 0)
        bar.addWidget(self.btn_add, 0, 1, 1, 2)
        bar.addWidget(self.btn_tracks, 1, 0, 1, 2)
        bar.addWidget(self.btn_undo, 1, 2)
        bar.addWidget(self.btn_rm, 2, 0)
        bar.addWidget(self.btn_dup, 2, 1)
        bar.addWidget(self.btn_lock, 2, 2)
        for col in range(3):
            bar.setColumnStretch(col, 1)
        rl.addLayout(bar)
        self.right_panel = right
        self.left_panel = self.mlist
        lay0 = QHBoxLayout(self)
        lay0.setContentsMargins(0, 0, 0, 0)
        lay0.addWidget(right)

        self.mlist.currentItemChanged.connect(self._select_milonga)
        self.btn_new.clicked.connect(self.create_milonga)
        self.btn_del.clicked.connect(self.delete_milonga)
        self.btn_export.clicked.connect(self.export_milonga)
        self.btn_import.clicked.connect(self.import_milonga)
        self.status.activated.connect(self._status_chosen)
        self.btn_add.clicked.connect(self.add_tanda)
        self.btn_rm.clicked.connect(self.remove_tanda)
        self.btn_dup.clicked.connect(self.duplicate_tanda)
        self.btn_lock.clicked.connect(self.toggle_lock)
        self.btn_tracks.clicked.connect(self.add_selected_tracks)
        self.btn_undo.clicked.connect(self.undo)
        self.tlist.tanda_moved.connect(self._tanda_moved)
        self.tlist.tracks_dropped.connect(self.add_tracks_to_tanda)
        self.tlist.track_remove.connect(self.remove_track)
        self.tlist.track_moved.connect(self.move_track)
        self.tlist.track_play.connect(self.play_track)
        self.t.language_changed.connect(lambda _: self.retranslate())
        self.retranslate()

    # -- text ------------------------------------------------------------------------
    def retranslate(self) -> None:
        tr = self.t.tr
        self.btn_new.setText(tr("milonga.create"))
        self.btn_del.setText(tr("milonga.delete"))
        self.btn_import.setText(tr("milonga.import"))
        self.btn_export.setText(tr("milonga.export"))
        self.btn_add.setText(tr("tanda.add"))
        self.btn_rm.setText(tr("tanda.remove"))
        self.btn_dup.setText(tr("tanda.duplicate"))
        self.btn_lock.setText(tr("tanda.lock"))
        self.btn_tracks.setText(tr("tanda.add_tracks"))
        self.btn_undo.setText(tr("milonga.undo"))
        cur = self.kind_combo.currentIndex()
        self.kind_combo.clear()
        for k in KINDS:
            self.kind_combo.addItem(f"{theme.KIND_ICONS[k]} {tr('kind.' + k)}", k)
        self.kind_combo.setCurrentIndex(max(cur, 0))
        self.status.blockSignals(True)
        self.status.clear()
        for s in ("draft", "ready", "archived"):
            self.status.addItem(tr("milonga.status." + s), s)
        self.status.blockSignals(False)
        self._render()

    # -- loading -----------------------------------------------------------------------
    def refresh_list(self, select_id: str | None = None) -> None:
        self.api.get("/milongas", on_success=lambda d: self._list_loaded(d, select_id),
                     on_error=self._error)

    def _list_loaded(self, data: list[dict], select_id: str | None) -> None:
        keep = select_id or (self.milonga or {}).get("id") or (data[0]["id"] if data else None)
        self.mlist.blockSignals(True)
        self.mlist.clear()
        row = -1
        for i, m in enumerate(data):
            it = QListWidgetItem(m["name"])
            it.setData(Qt.ItemDataRole.UserRole, m["id"])
            self.mlist.addItem(it)
            if m["id"] == keep:
                row = i
        self.mlist.blockSignals(False)
        if row >= 0:
            self.mlist.setCurrentRow(row)
            self.set_milonga(next(m for m in data if m["id"] == keep))
        else:
            self.set_milonga(None)

    def _select_milonga(self, item: QListWidgetItem | None) -> None:
        if item is None:
            return
        self._undo = None
        self.api.get(f"/milongas/{item.data(Qt.ItemDataRole.UserRole)}",
                     on_success=self.set_milonga, on_error=self._error)

    def set_milonga(self, m: dict | None) -> None:
        self.milonga = m
        self._render()
        if m:
            self.milonga_changed.emit(m)
            for ta in m["tandas"]:
                for tid in ta["track_ids"]:
                    if tid not in self.titles and tid not in self._asked:
                        self._asked.add(tid)
                        self.api.get(f"/tracks/{tid}", on_success=self._track_loaded)

    @staticmethod
    def _display(d: dict) -> str:
        """'Artist - Title (year)' for a track row."""
        text = " - ".join(x for x in (d["artist"], d["title"]) if x) or d["path"]
        year = year_of(d.get("date"))
        return f"{text} ({year})" if year else text

    def _track_loaded(self, d: dict) -> None:
        self.titles[d["id"]] = self._display(d)
        self._render()

    def remember_tracks(self, rows: list[dict]) -> None:
        for d in rows:
            self.titles[d["id"]] = self._display(d)

    # -- rendering -----------------------------------------------------------------------
    def _render(self) -> None:
        tr = self.t.tr
        self.tlist.blockSignals(True)
        self.tlist.clear()
        m = self.milonga
        has = m is not None
        for w in (self.btn_del, self.btn_export, self.btn_add, self.btn_rm, self.btn_dup,
                  self.btn_lock, self.btn_tracks, self.status):
            w.setEnabled(has)
        self.btn_undo.setEnabled(self._undo is not None)
        if not m:
            self.total.setText(tr("milonga.none"))
            self.empty.set_texts(tr("empty.tandas.title"), tr("empty.tandas.hint"))
            self.stack.setCurrentWidget(self.empty)
            self.tlist.blockSignals(False)
            return
        self.stack.setCurrentWidget(self.tlist)
        self.total.setText(tr("milonga.total", duration=fmt_hms(m["total_duration_ms"])))
        self.status.blockSignals(True)
        self.status.setCurrentIndex(max(0, self.status.findData(m["status"])))
        self.status.blockSignals(False)
        counters: dict[str, int] = {}
        keep_row = self.tlist.current_row()
        for ta in m["tandas"]:
            counters[ta["kind"]] = counters.get(ta["kind"], 0) + 1
            label = ta["label"] or tr("tanda.label", kind=tr("kind." + ta["kind"]), n=counters[ta["kind"]])
            names = [(t, self.titles.get(t, "...")) for t in ta["track_ids"]]
            flags = ([tr("tanda.locked")] if ta["locked"] else []) + \
                    ([tr("tanda.invalid")] if not ta["valid"] else [])
            head = f"{theme.KIND_ICONS[ta['kind']]} {label}"
            view: dict = {"rows": []}
            if ta["kind"] == "cortina" and names:
                head += f" - {names[0][1]}"             # the cortina is shown by its name
                view["header_track"] = names[0][0]
            elif ta["kind"] == "cortina":
                view["rows"] = [(None, tr("tanda.silent", s=ta["duration_ms"] // 1000))]
            elif names:
                view["rows"] = names
            else:
                view["rows"] = [(None, tr("tanda.empty"))]
            head += f" [{fmt_ms(ta['duration_ms'])}]"
            if flags:
                head += f" ({', '.join(flags)})"
            view["header"] = head
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, ta["position"])
            it.setData(ROLE_VIEW, view)
            col = ta["color"] or theme.kind_color(self.colors, ta["kind"])
            it.setBackground(QColor(col))
            it.setForeground(QColor(theme.readable_text(col)))
            it.setToolTip(head)
            self.tlist.addItem(it)
        self.tlist.remove_text = tr("tanda.remove_track")
        still = keep_row and any(keep_row[1] in ta["track_ids"] and ta["position"] == keep_row[0]
                                 for ta in m["tandas"])
        self.tlist.set_current_row(keep_row if still else None)
        self.tlist.blockSignals(False)

    # -- mutations -----------------------------------------------------------------------
    def _error(self, err) -> None:
        self.message.emit(self.t.tr("error.generic", message=getattr(err, "message", str(err))))
        self.refresh_list()

    def _tanda_in(self, ta: dict) -> dict:
        d = {"kind": ta["kind"], "label": ta["label"], "color": ta["color"],
             "track_ids": list(ta["track_ids"]), "locked": ta["locked"]}
        if not ta["track_ids"]:
            d["duration_s"] = ta["duration_ms"] // 1000
        return d

    def _patch_tandas(self, tandas: list[dict], allow_dup: bool = False) -> None:
        if not self.milonga:
            return
        self._undo = None
        self.api.patch(f"/milongas/{self.milonga['id']}",
                       json={"tandas": tandas, "allow_duplicates": allow_dup},
                       on_success=self.set_milonga, on_error=self._error)

    def _current_tandas(self) -> list[dict]:
        return [self._tanda_in(t) for t in (self.milonga or {}).get("tandas", [])]

    def selected_pos(self) -> int | None:
        it = self.tlist.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def create_milonga(self) -> None:
        name, ok = QInputDialog.getText(self, self.t.tr("milonga.create"), self.t.tr("milonga.name"),
                                        text=self.t.tr("milonga.new_name"))
        if ok and name.strip():
            self.create_named(name.strip())

    def create_named(self, name: str) -> None:
        self.api.post("/milongas", json={"name": name, "language": self.t.language},
                      on_success=lambda m: self.refresh_list(m["id"]), on_error=self._error)

    def delete_milonga(self) -> None:
        if not self.milonga:
            return
        if QMessageBox.question(self, self.t.tr("milonga.delete"),
                                self.t.tr("milonga.confirm_delete")) != QMessageBox.StandardButton.Yes:
            return
        mid = self.milonga["id"]
        self.milonga = None
        self.api.delete(f"/milongas/{mid}", on_success=lambda _: self.refresh_list(),
                        on_error=self._error)

    def add_tanda(self) -> None:
        kind = self.kind_combo.currentData()
        new = {"kind": kind, "label": None, "color": None, "track_ids": [], "locked": False}
        if kind == "cortina":
            new["duration_s"] = 35
        self._patch_tandas(self._current_tandas() + [new])

    def remove_tanda(self) -> None:
        pos = self.selected_pos()
        if pos is None:
            return
        ts = self._current_tandas()
        del ts[pos]
        self._patch_tandas(ts)

    def duplicate_tanda(self) -> None:
        pos = self.selected_pos()
        if pos is None:
            return
        ts = self._current_tandas()
        copy = dict(ts[pos], locked=False)
        ts.insert(pos + 1, copy)
        self._patch_tandas(ts, allow_dup=True)   # explicit user action = confirmation

    def toggle_lock(self) -> None:
        pos = self.selected_pos()
        if pos is None:
            return
        ts = self._current_tandas()
        ts[pos]["locked"] = not ts[pos]["locked"]
        self._patch_tandas(ts)

    def add_selected_tracks(self) -> None:
        pos = self.selected_pos()
        rows = self.library_selection()
        if pos is None or not rows:
            return
        self.remember_tracks(rows)
        self.add_tracks_to_tanda(pos, [r["id"] for r in rows])

    def add_tracks_to_tanda(self, pos: int, track_ids: list[str]) -> None:
        """Drag and drop or button: append tracks to a tanda; a cortina is replaced instead."""
        if not self.milonga or not 0 <= pos < len(self.milonga["tandas"]):
            return
        ts = self._current_tandas()
        tanda = ts[pos]
        if tanda["locked"]:
            self.message.emit(self.t.tr("tanda.locked_msg"))
            return
        new = [t for t in dict.fromkeys(track_ids) if t not in tanda["track_ids"]]
        if not new:
            return
        if tanda["kind"] == "cortina":                 # a cortina holds one track: the new one replaces it
            if len(new) > 1:
                self.message.emit(self.t.tr("tanda.partial", n=1, skipped=len(new) - 1))
            tanda["track_ids"] = new[:1]
            tanda.pop("duration_s", None)
            self._patch_tandas(ts)
            return
        room = 5 - len(tanda["track_ids"])
        if room <= 0:
            self.message.emit(self.t.tr("tanda.full"))
            return
        accepted = new[:room]
        if len(accepted) < len(new):
            self.message.emit(self.t.tr("tanda.partial", n=len(accepted), skipped=len(new) - len(accepted)))
        tanda["track_ids"] = tanda["track_ids"] + accepted
        tanda.pop("duration_s", None)
        self._patch_tandas(ts)

    def move_track(self, pos: int, track_id: str, gap: int) -> None:
        """Re-order the tracks of one tanda: `track_id` goes to insertion gap `gap` (0..n)."""
        if not self.milonga or not 0 <= pos < len(self.milonga["tandas"]):
            return
        ts = self._current_tandas()
        tanda = ts[pos]
        ids = tanda["track_ids"]
        if track_id not in ids:
            return
        if tanda["locked"]:
            self.message.emit(self.t.tr("tanda.locked_msg"))
            return
        src = ids.index(track_id)
        if gap in (src, src + 1):                       # dropped where it already is
            return
        tanda["track_ids"] = [ids[i] for i in order_after_move(len(ids), src, gap)]
        self._patch_tandas(ts)

    def play_track(self, pos: int, track_id: str) -> None:
        """Double-click on a track of a tanda: ask for fresh data, then hand it to the player."""
        if not self.milonga or not 0 <= pos < len(self.milonga["tandas"]):
            return
        kind = self.milonga["tandas"][pos]["kind"]       # badge shows the role in the milonga
        self.api.get(f"/tracks/{track_id}", on_success=lambda d: self.track_activated.emit({**d, "kind": kind}),
                     on_error=self._error)

    def remove_track(self, pos: int, track_id: str) -> None:
        """Take one track out of a tanda (cross, context menu or Delete key)."""
        if not self.milonga or not 0 <= pos < len(self.milonga["tandas"]):
            return
        ts = self._current_tandas()
        tanda = ts[pos]
        if track_id not in tanda["track_ids"]:
            return
        if tanda["locked"]:
            self.message.emit(self.t.tr("tanda.locked_msg"))
            return
        tanda["track_ids"] = [t for t in tanda["track_ids"] if t != track_id]
        if tanda["kind"] == "cortina" and not tanda["track_ids"]:
            tanda["duration_s"] = self.cortina_default_s      # back to a silent cortina
        self.tlist.set_current_row(None)
        self._patch_tandas(ts)

    def _status_chosen(self, _i: int) -> None:
        if self.milonga:
            self.api.patch(f"/milongas/{self.milonga['id']}", json={"status": self.status.currentData()},
                           on_success=self.set_milonga, on_error=self._error)

    # -- drag and drop -> permutation -> POST /reorder -------------------------------------
    def _tanda_moved(self, src: int, gap: int) -> None:
        """A tanda was dropped in insertion gap `gap`: turn it into a permutation for /reorder."""
        if not self.milonga:
            return
        n = len(self.milonga["tandas"])
        if not 0 <= src < n or gap in (src, src + 1):          # dropped where it already is
            return
        self.reorder(order_after_move(n, src, gap))

    def reorder(self, order: list[int]) -> None:
        if not self.milonga or order == sorted(order):
            return
        inverse = invert(order)

        def ok(m: dict) -> None:
            self._undo = inverse
            self.set_milonga(m)
            self.message.emit(self.t.tr("milonga.reordered"))

        self.api.post(f"/milongas/{self.milonga['id']}/reorder", json={"order": order},
                      on_success=ok, on_error=self._error)

    def undo(self) -> None:
        if self._undo is None or not self.milonga:
            return
        order, self._undo = self._undo, None
        self.api.post(f"/milongas/{self.milonga['id']}/reorder", json={"order": order},
                      on_success=self.set_milonga, on_error=self._error)

    # -- import / export -----------------------------------------------------------------------
    def export_milonga(self) -> None:
        if not self.milonga:
            return
        path, flt = QFileDialog.getSaveFileName(self, self.t.tr("milonga.export"), self.milonga["name"],
                                                "JSON (*.json);;M3U (*.m3u)")
        if path:
            self.export_to(path, "m3u" if path.lower().endswith((".m3u", ".m3u8")) else "json")

    def export_to(self, path: str, fmt: str) -> None:
        self.api.post(f"/milongas/{self.milonga['id']}/export", json={"format": fmt, "path": path},
                      on_error=self._error)

    def import_milonga(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self.t.tr("milonga.import"), "",
                                              "Milonga (*.json *.m3u *.m3u8)")
        if path:
            self.import_from(path, "m3u" if path.lower().endswith((".m3u", ".m3u8")) else "json")

    def import_from(self, path: str, fmt: str, mode: str = "merge", target: str | None = None) -> None:
        body = {"format": fmt, "path": path, "mode": mode}
        if target:
            body["target_id"] = target
        self.api.post("/import", json=body,
                      on_success=lambda r: self.refresh_list(r["milonga_id"]), on_error=self._error)

    def set_colors(self, colors: dict[str, str]) -> None:
        self.colors = {**theme.DEFAULT_COLORS, **colors}
        self._render()

    def set_zoom(self, pct: int) -> None:
        """Scale the text of the milonga list and of the tandas (row heights follow the font)."""
        self.zoom = pct
        f = theme.zoomed_font(pct)
        self.mlist.setFont(f)
        self.mlist.setMaximumHeight(round(84 * pct / 100))
        self.tlist.setFont(f)
        self.tlist.scheduleDelayedItemsLayout()
        self.tlist.viewport().update()
