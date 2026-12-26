from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QColorDialog, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QCheckBox, QSpinBox, QVBoxLayout, QWidget,
)

from dj_tango.config import ZOOM_MAX, ZOOM_MIN, ZOOM_STEP
from dj_tango.i18n.catalog import LANGUAGES
from dj_tango.ui import screens as screens_mod
from dj_tango.ui import theme

NATIVE = {"fr": "Français", "en": "English", "es": "Español", "it": "Italiano", "de": "Deutsch"}


class SettingsView(QWidget):
    settings_applied = pyqtSignal(dict)
    message = pyqtSignal(str)
    saving = pyqtSignal()               # the user validates the form: a pending wheel-zoom save is void

    def __init__(self, api, tr, parent: QWidget | None = None):
        super().__init__(parent)
        self.api, self.t = api, tr
        self.current: dict = {}
        self.root = QLineEdit()
        self.btn_browse = QPushButton()
        self.lang, self.theme = QComboBox(), QComboBox()
        for c in LANGUAGES:
            self.lang.addItem(NATIVE[c], c)
        self.cortina, self.fade, self.gap = QSpinBox(), QSpinBox(), QSpinBox()
        self.gap.setRange(0, 30)
        self.cortina.setRange(0, 600)
        self.fade.setRange(0, 30)
        self.workers, self.debounce = QSpinBox(), QSpinBox()
        self.workers.setRange(1, 8)
        self.debounce.setRange(100, 5000)
        self.debounce.setSingleStep(100)
        self.zoom = QSpinBox()
        self.zoom.setRange(ZOOM_MIN, ZOOM_MAX)
        self.zoom.setSingleStep(ZOOM_STEP)
        self.zoom.setSuffix(" %")
        self.discogs_token = QLineEdit()
        self.discogs_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.sat_screen = QComboBox()
        self.sat_full = QCheckBox()
        self.color_btns: dict[str, QPushButton] = {}
        self.colors: dict[str, str] = dict(theme.DEFAULT_COLORS)
        self.labels: dict[str, QLabel] = {}
        self.btn_save, self.btn_reset = QPushButton(), QPushButton()
        theme.set_role(self.btn_save, "primary")

        form = QFormLayout()
        row = QHBoxLayout()
        row.addWidget(self.root, 1)
        row.addWidget(self.btn_browse)

        def add(key: str, widget) -> None:
            lbl = QLabel()
            self.labels[key] = lbl
            form.addRow(lbl, widget)

        w = QWidget()
        w.setLayout(row)
        add("settings.music_root", w)
        add("settings.language", self.lang)
        add("settings.theme", self.theme)
        add("settings.cortina", self.cortina)
        add("settings.fadeout", self.fade)
        add("settings.track_gap", self.gap)
        add("settings.workers", self.workers)
        add("settings.debounce", self.debounce)
        add("settings.list_zoom", self.zoom)
        add("settings.discogs_token", self.discogs_token)
        add("settings.satellite_screen", self.sat_screen)
        add("settings.satellite_full", self.sat_full)
        for kind in theme.DEFAULT_COLORS:
            b = QPushButton()
            b.clicked.connect(lambda _=False, k=kind: self._pick(k))
            self.color_btns[kind] = b
            lbl = QLabel()
            self.labels["kind." + kind] = lbl
            form.addRow(lbl, b)
        btns = QHBoxLayout()
        btns.addWidget(self.btn_save)
        btns.addWidget(self.btn_reset)
        form.setVerticalSpacing(theme.SP_M)
        form.setHorizontalSpacing(theme.SP_L)
        btns.setSpacing(theme.SP_S)
        column = QVBoxLayout()                          # readable width: the form never stretches edge to edge
        column.setSpacing(theme.SP_L)
        column.addLayout(form)
        column.addLayout(btns)
        column.addStretch(1)
        holder = QWidget()
        holder.setMaximumWidth(720)
        holder.setLayout(column)
        column.setContentsMargins(0, 0, 0, 0)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(theme.SP_XL, theme.SP_XL, theme.SP_XL, theme.SP_XL)
        lay.addStretch(1)
        lay.addWidget(holder, 100)
        lay.addStretch(1)

        self.btn_browse.clicked.connect(self._browse)
        self.fill_screens()
        self.btn_save.clicked.connect(self.save)
        self.btn_reset.clicked.connect(self.reset_defaults)
        self.t.language_changed.connect(lambda _: self.retranslate())
        self.retranslate()

    def retranslate(self) -> None:
        tr = self.t.tr
        for key, lbl in self.labels.items():
            lbl.setText(tr(key))
        self.btn_browse.setText(tr("settings.browse"))
        self.discogs_token.setPlaceholderText(tr("settings.discogs_hint"))
        self.sat_full.setText(tr("settings.satellite_full_text"))
        self.fill_screens()
        self.btn_save.setText(tr("settings.save"))
        self.btn_reset.setText(tr("settings.reset"))
        i = self.theme.currentIndex()
        self.theme.clear()
        for k in ("system", "light", "dark"):
            self.theme.addItem(tr("settings.theme." + k), k)
        self.theme.setCurrentIndex(max(i, 0))

    def fill_screens(self, wanted: str | None = None) -> None:
        """List the connected screens (called again when one is plugged or unplugged)."""
        wanted = wanted if wanted is not None else (self.sat_screen.currentData() or "auto")
        tr = self.t.tr
        self.sat_screen.blockSignals(True)
        self.sat_screen.clear()
        self.sat_screen.addItem(tr("settings.satellite_auto"), "auto")
        self.sat_screen.addItem(tr("settings.satellite_current"), "current")
        for info in screens_mod.list_screens():
            tag = f" ({tr('settings.screen_builtin')})" if info.internal else ""
            self.sat_screen.addItem(info.label() + tag, info.key)
        i = self.sat_screen.findData(wanted)
        if i < 0 and wanted not in ("auto", "current"):        # saved screen not connected right now
            self.sat_screen.addItem(f"{wanted} ({tr('settings.screen_absent')})", wanted)
            i = self.sat_screen.count() - 1
        self.sat_screen.setCurrentIndex(max(i, 0))
        self.sat_screen.blockSignals(False)

    def _paint(self, kind: str) -> None:
        col = self.colors[kind]
        b = self.color_btns[kind]
        b.setText(f"{theme.KIND_ICONS[kind]} {col}  ({self.t.tr('kind.' + kind)})")
        b.setStyleSheet(f"background:{col}; color:{theme.readable_text(col)}; border:none; border-radius:6px; padding:7px;")

    def _pick(self, kind: str) -> None:
        c = QColorDialog.getColor(QColor(self.colors[kind]), self)
        if c.isValid():
            self.colors[kind] = c.name().upper()
            self._paint(kind)

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, self.t.tr("settings.music_root"), self.root.text())
        if d:
            self.root.setText(d)

    def load(self) -> None:
        self.api.get("/settings", on_success=lambda d: self.populate(d["settings"]),
                     on_error=lambda e: self.message.emit(e.message))

    def populate(self, s: dict) -> None:
        self.current = s
        self.root.setText(s.get("music_root") or "")
        self.lang.setCurrentIndex(max(0, self.lang.findData(s["language"])))
        self.theme.setCurrentIndex(max(0, self.theme.findData(s["theme"])))
        self.cortina.setValue(s["cortina"]["duration_s"])
        self.fade.setValue(s["player"]["fadeout_s"])
        self.gap.setValue(s["player"]["track_gap_s"])
        self.workers.setValue(s["audio"]["max_workers"])
        self.debounce.setValue(s["watcher"]["debounce_ms"])
        self.zoom.setValue(s.get("ui", {}).get("list_zoom", 100))
        self.discogs_token.setText(s.get("discogs", {}).get("token", ""))
        sat = s.get("satellite", {"screen": "auto", "fullscreen": True})
        self.fill_screens(sat["screen"])
        self.sat_full.setChecked(sat["fullscreen"])
        self.colors = dict(s["colors"])
        for k in self.colors:
            self._paint(k)
        self.settings_applied.emit(s)

    def collect(self) -> dict:
        v: dict = {"language": self.lang.currentData(), "theme": self.theme.currentData(),
                   "colors": dict(self.colors), "cortina": {"duration_s": self.cortina.value()},
                   "player": {"fadeout_s": self.fade.value(), "track_gap_s": self.gap.value()},
                   "audio": {"max_workers": self.workers.value()},
                   "watcher": {"debounce_ms": self.debounce.value()},
                   "ui": {"list_zoom": self.zoom.value()},
                   "discogs": {"token": self.discogs_token.text().strip()},
                   "satellite": {"screen": self.sat_screen.currentData() or "auto",
                                 "fullscreen": self.sat_full.isChecked()}}
        root = self.root.text().strip()
        if root != (self.current.get("music_root") or ""):
            v["music_root"] = root or None
        return v

    def save(self) -> None:
        self.saving.emit()
        self._send({"values": self.collect()})

    def reset_defaults(self) -> None:
        self.saving.emit()
        keys = ["language", "theme", "colors", "cortina", "player", "audio", "watcher", "satellite", "discogs", "ui"]
        self._send({"values": {}, "reset": keys})

    def _send(self, body: dict) -> None:
        def ok(d: dict) -> None:
            self.populate(d["settings"])
            self.message.emit(self.t.tr("settings.rescan" if d["rescan_triggered"] else "settings.saved"))

        self.api.patch("/settings", json=body, on_success=ok,
                       on_error=lambda e: self.message.emit(self.t.tr("error.generic", message=e.message)))
