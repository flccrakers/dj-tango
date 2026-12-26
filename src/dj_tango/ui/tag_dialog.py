"""Edit the tags of one or several tracks. Only changed fields are sent."""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout,
    QWidget,
)

from dj_tango.ui import theme

FIELDS = ("title", "artist", "album", "date")
KINDS = ("tango", "vals", "milonga", "cortina")


class TagDialog(QDialog):
    def __init__(self, tr, tracks: list[dict], parent: QWidget | None = None, zoom: int = 100):
        super().__init__(parent)
        theme.zoom_widget(self, zoom)                      # same zoom as the music lists
        self.t, self.tracks = tr, tracks
        self.multi = len(tracks) > 1
        tt = tr.tr
        self.setWindowTitle(tt("tags.edit_many", n=len(tracks)) if self.multi else tt("tags.edit"))
        self.setMinimumWidth(round(460 * zoom / 100))
        self.edits: dict[str, QLineEdit] = {}
        self.checks: dict[str, QCheckBox] = {}
        form = QFormLayout()
        for f in FIELDS:
            e = QLineEdit()
            e.setAccessibleName(tt("track.col." + ("artist" if f == "artist" else f))
                                if f != "album" else tt("tags.album"))
            e.setClearButtonEnabled(True)
            self.edits[f] = e
            if f == "title" and self.multi:
                e.setEnabled(False)
                e.setPlaceholderText(tt("tags.title_single_only"))
            label: QWidget | str = tt("track.col.title") if f == "title" else \
                tt("track.col.artist") if f == "artist" else \
                tt("tags.album") if f == "album" else tt("track.col.date")
            if self.multi and f != "title":
                cb = QCheckBox(label)           # tick = "apply this field to all"
                self.checks[f] = cb
                cb.toggled.connect(lambda on, ed=e: ed.setEnabled(on))
                e.setEnabled(False)
                form.addRow(cb, e)
            else:
                form.addRow(label, e)
        self.kind = QComboBox()
        for k in KINDS:
            self.kind.addItem(f"{theme.KIND_ICONS[k]} {tt('kind.' + k)}", k)
        self.kind_check = QCheckBox(tt("track.col.kind"))
        if self.multi:
            self.kind.setEnabled(False)
            self.kind_check.toggled.connect(self.kind.setEnabled)
            form.addRow(self.kind_check, self.kind)
        else:
            form.addRow(tt("track.col.kind"), self.kind)
        self.edits["date"].setPlaceholderText("YYYY, YYYY-MM, YYYY-MM-DD")

        self.hint = QLabel(tt("tags.computed_hint"))
        self.hint.setWordWrap(True)
        self.hint.setEnabled(False)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setProperty("trackKind", "tango")
        self.error.hide()
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText(tt("settings.save"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tt("common.cancel"))
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        if self.multi:
            lay.addWidget(QLabel(tt("tags.multi_hint", n=len(tracks))))
        lay.addLayout(form)
        lay.addWidget(self.hint)
        lay.addWidget(self.error)
        lay.addWidget(self.buttons)
        self._fill()

    def _fill(self) -> None:
        for f in FIELDS:
            vals = {(r.get(f) or "") for r in self.tracks}
            if len(vals) == 1:
                self.edits[f].setText(vals.pop())
            elif f != "title":
                self.edits[f].setPlaceholderText(self.t.tr("tags.mixed"))
        kinds = {r["kind"] for r in self.tracks}
        common_kind = next(iter(kinds)) if len(kinds) == 1 else None
        if common_kind:
            self.kind.setCurrentIndex(self.kind.findData(common_kind))
        self._original = {f: self.edits[f].text() for f in FIELDS}
        self._original_kind = common_kind

    def changes(self) -> dict:
        """Only what the user really changed (so untouched mixed values stay as they are)."""
        out: dict = {}
        for f in FIELDS:
            if self.multi:
                if f == "title" or not self.checks[f].isChecked():
                    continue
                out[f] = self.edits[f].text().strip()
            else:
                txt = self.edits[f].text().strip()
                if txt != self._original[f].strip():
                    out[f] = txt
        if self.multi:
            if self.kind_check.isChecked():
                out["kind"] = self.kind.currentData()
        elif self.kind.currentData() != self._original_kind:
            out["kind"] = self.kind.currentData()
        return out

    def _accept(self) -> None:
        ch = self.changes()
        if not ch:
            self.reject()
            return
        if not self.multi and "title" in ch and not ch["title"]:
            return self._show_error(self.t.tr("tags.title_required"))
        d = ch.get("date")
        if d:
            from dj_tango.audio.analyzer import clean_date
            if clean_date(d) is None or len(d) > 10:
                return self._show_error(self.t.tr("tags.date_invalid"))
        self.error.hide()
        self.accept()

    def _show_error(self, msg: str) -> None:
        self.error.setText(msg)
        self.error.show()
