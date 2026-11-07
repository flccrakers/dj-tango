from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt, QTimer
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import (
    QAbstractSpinBox, QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QTextEdit, QMainWindow, QSizePolicy, QTabWidget, QVBoxLayout, QWidget,
)

from dj_tango.ui import theme
from dj_tango.ui.player import PlayerController, QueueItem, end_trim, start_offset
from dj_tango.ui.player_bar import PlayerBar
from dj_tango.ui.player_view import PlayerView
from dj_tango.ui.satellite import SatelliteManager
from dj_tango.ui.scan_monitor import ScanMonitor
from dj_tango.ui.settings_view import SettingsView
from dj_tango.ui.sidebar import Sidebar
from dj_tango.ui.workspace import Workspace


class MainWindow(QMainWindow):
    def __init__(self, api, tr, backend):
        super().__init__()
        self.api, self.t = api, tr
        self.workspace = Workspace(api, tr)
        self.library, self.editor = self.workspace.library, self.workspace.editor
        self.controller = PlayerController(backend, parent=self)   # dies with the window, timers included
        self.player = PlayerView(api, tr, self.controller)
        self.settings = SettingsView(api, tr)
        self.tabs = QTabWidget()
        self.tabs.tabBar().hide()                     # navigation is the sidebar; tabs are the page stack
        self.tabs.setDocumentMode(True)
        self.sidebar = Sidebar()
        for w in (self.workspace, self.player, self.settings):
            self.tabs.addTab(w, "")
        self.bar = PlayerBar(tr, self.controller)
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self.sidebar)
        body.addWidget(self.tabs, 1)
        cl.addLayout(body, 1)
        cl.addWidget(self.bar)          # always visible, whatever the tab
        self.setCentralWidget(central)
        self.conn = QLabel()
        self.activity = QLabel()                      # live scan / analysis line, bottom of the window
        self.activity.setObjectName("activity")
        self.activity.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.statusBar().addWidget(self.activity, 1)
        self.statusBar().addPermanentWidget(self.conn)
        self.satellite = SatelliteManager(self, self.controller, tr)
        self.satellite.on_closed = self._satellite_closed
        self.scan = ScanMonitor(api, tr, self)
        self.scan.status.connect(self._activity)
        self.scan.scan_active.connect(self.library.set_scanning)
        self.scan.library_changed.connect(self._library_changed)
        self.library.scan_requested.connect(self.start_scan)
        self._conn_key = "status.connecting"
        self.theme_choice = "system"
        self.kind_colors: dict[str, str] = dict(theme.DEFAULT_COLORS)
        if QApplication.instance():
            theme.watch_system_theme(QApplication.instance(), lambda: (self.kind_colors, self.theme_choice))

        self.library.selection_changed.connect(self.editor.remember_tracks)
        self.library.track_activated.connect(self.play_from_list)
        self.editor.track_activated.connect(self.play_track)
        self.library.message.connect(lambda m: self.statusBar().showMessage(m, 6000))
        self.library.tracks_updated.connect(self.editor.remember_tracks)
        self.player.message = lambda m: self.statusBar().showMessage(m, 6000)
        self.player.btn_satellite.clicked.connect(self.toggle_satellite)
        self.controller.queue_changed.connect(self._sync_milonga_name)
        self.settings.settings_applied.connect(self.apply_settings)
        self.settings.message.connect(lambda m: self.statusBar().showMessage(m, 5000))
        self.editor.message.connect(lambda m: self.statusBar().showMessage(m, 5000))
        self.api.connection_changed.connect(self._online)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.tabs.currentChanged.connect(self.sidebar.set_current)
        self.sidebar.selected.connect(self.tabs.setCurrentIndex)
        self.t.language_changed.connect(lambda _: self.retranslate())
        self._build_menus()
        self._space_swallowed = False
        if QApplication.instance():
            QApplication.instance().installEventFilter(self)     # Space = play / pause (see eventFilter)
        self.resize(1280, 800)
        self.retranslate()

    def start(self) -> None:
        """Wait for /health, then load every screen."""
        self._health_tries = 0
        self._poll_health()

    def _poll_health(self) -> None:
        self.api.get("/health", on_success=self._ready, on_error=self._health_failed)

    def _health_failed(self, _e) -> None:
        self._set_conn("status.offline")
        self._health_tries += 1
        QTimer.singleShot(min(2000, 300 * self._health_tries), self._poll_health)

    def _ready(self, _d) -> None:
        self._set_conn("status.connected")
        self.scan.start()
        self.settings.load()
        self.library.refresh()
        self.editor.refresh_list()
        self.player.refresh_milongas()

    def _activity(self, text: str) -> None:
        self.activity.setText(text)
        self.activity.setToolTip(text)

    def _library_changed(self) -> None:
        """New or changed files: refresh the list (keeps the selection) and the milonga names."""
        self.library.refresh()

    def start_scan(self) -> None:
        """Button: rescan the music folder now."""
        self.library.set_scanning(True)

        def started(_d) -> None:
            self.scan.poll_soon()

        def failed(e) -> None:
            self.library.set_scanning(self.scan.active)
            msg = {"no_music_root": "scan.no_root", "scan_running": "scan.already",
                   "folder_not_found": "scan.folder_not_found"}.get(e.code)
            self.statusBar().showMessage(self.t.tr(msg) if msg else self.t.tr("error.generic", message=e.message), 8000)
            if e.code == "scan_running":
                self.scan.poll_soon()

        self.api.post("/library/scan", on_success=started, on_error=failed)

    def _set_conn(self, key: str) -> None:
        self._conn_key = key
        self.conn.setText(self.t.tr(key))

    def _online(self, ok: bool) -> None:
        self._set_conn("status.connected" if ok else "status.offline")

    def _tab_changed(self, i: int) -> None:
        if i == 1:
            self.player.refresh_milongas()
        elif i == 0:
            self.library.refresh()

    def _focus_search(self) -> None:
        self.tabs.setCurrentIndex(0)
        self.library.search.setFocus()

    def play_track(self, track: dict) -> None:
        """Double-click in the library or in a tanda: play that single track right away."""
        if self.controller.milonga_mode():             # a milonga is running: do not break it by mistake
            self.statusBar().showMessage(self.t.tr("player.milonga_busy"), 6000)
            return
        if track.get("missing"):
            self.statusBar().showMessage(self.t.tr("track.status.missing"), 5000)
            return
        self.controller.load_queue([self._queue_item(track)])
        self.controller.play()

    @staticmethod
    def _queue_item(track: dict) -> QueueItem:
        label = " - ".join(x for x in (track["artist"], track["title"]) if x) or track["path"]
        return QueueItem(track["kind"], label, track["path"], 0, track["id"], 0, True,
                         track["title"] or label, track["artist"] or "",
                         track["duration_ms"] or 0, track["bpm"], track["key"],
                         start_ms=start_offset(track), end_trim_ms=end_trim(track, start_offset(track)),
                         playable=not track.get("missing"))

    def play_from_list(self, track: dict) -> None:
        """Double-click in the library: play that track, and queue the rest of the list after it.

        The queue is the list as shown (current sort and filters), so Next goes to the following row,
        Previous to the one above, and playback carries on down the list. Missing files are skipped."""
        rows = self.library.rows
        idx = next((i for i, r in enumerate(rows) if r["id"] == track["id"]), None)
        if idx is None or len(rows) < 2:
            self.play_track(track)
            return
        if self.controller.milonga_mode():
            self.statusBar().showMessage(self.t.tr("player.milonga_busy"), 6000)
            return
        if track.get("missing"):
            self.statusBar().showMessage(self.t.tr("track.status.missing"), 5000)
            return
        self.controller.load_queue([self._queue_item(r) for r in rows])
        self.controller.play_at(idx)

    def toggle_satellite(self) -> None:
        """Open / close the public display on the screen chosen in the settings."""
        if self.satellite.toggle():
            info, _q = self.satellite.target()
            if info is not None:
                self.statusBar().showMessage(self.t.tr("satellite.opened", screen=info.name), 5000)
        self.player.set_satellite_open(self.satellite.is_open())

    def _satellite_closed(self) -> None:
        self.player.set_satellite_open(False)

    def _sync_milonga_name(self) -> None:
        name = ""
        if self.controller.source == "milonga":
            name = next((m["name"] for m in self.player.milongas if m["id"] == self.controller.queue_tag), "")
        self.satellite.set_milonga_name(name)

    def closeEvent(self, e) -> None:  # noqa: N802
        self.satellite.close()                       # never leave the public screen behind
        self.scan.stop()
        self.controller.stop()                       # no timer may fire once the window is gone
        super().closeEvent(e)

    def _toggle_editor(self) -> None:
        self.tabs.setCurrentIndex(0)
        self.workspace.toggle_editor()

    def _build_menus(self) -> None:
        """Menu bar; the actions own the keyboard shortcuts (one definition, shown next to each entry)."""
        mb = self.menuBar()
        mb.setNativeMenuBar(True)                       # real macOS menu bar; in-window elsewhere
        self.menu_file, self.menu_view, self.menu_play = mb.addMenu(""), mb.addMenu(""), mb.addMenu("")
        self.actions_map: dict[str, QAction] = {}

        def act(menu, key: str, shortcut: str, slot, tab: bool = False) -> QAction:
            a = QAction(self)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
                a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            a.triggered.connect(lambda _=False: slot())
            menu.addAction(a)
            self.addAction(a)                           # active even when the menu bar is hidden
            self.actions_map[key] = a
            return a

        act(self.menu_file, "scan", "", self.start_scan)
        self.menu_file.addSeparator()
        act(self.menu_file, "import", "", lambda: (self.tabs.setCurrentIndex(0), self.editor.import_milonga()))
        act(self.menu_file, "export", "", lambda: (self.tabs.setCurrentIndex(0), self.editor.export_milonga()))
        for i, k in enumerate(("library", "player", "settings")):
            act(self.menu_view, f"nav.{k}", f"Ctrl+{i + 1}", lambda i=i: self.tabs.setCurrentIndex(i))
        self.menu_view.addSeparator()
        act(self.menu_view, "search", "Ctrl+F", self._focus_search)
        act(self.menu_view, "editor", "Ctrl+E", self._toggle_editor)
        act(self.menu_view, "satellite", "Ctrl+Shift+S", self.toggle_satellite)
        act(self.menu_play, "playpause", "Ctrl+Space", self._toggle_play)
        act(self.menu_play, "prev", "", self.controller.previous)
        act(self.menu_play, "next", "", self.controller.next)
        act(self.menu_play, "fade", "", self.controller.fade_out)

    def eventFilter(self, obj, e) -> bool:  # noqa: N802
        """Space toggles play / pause while a track is playing or paused.

        It never steals the key from text entry (search, tag fields, spin boxes, editable combos), from open
        menus / drop-down lists, nor from dialogs: only this window and the public screen are concerned."""
        if e.type() not in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) or e.key() != Qt.Key.Key_Space:
            return False
        if e.type() == QEvent.Type.KeyRelease:               # the matching release of a key we handled
            swallowed, self._space_swallowed = self._space_swallowed, False
            return swallowed
        if e.modifiers() != Qt.KeyboardModifier.NoModifier or e.isAutoRepeat() or not self._space_is_playpause(obj):
            return False
        self._space_swallowed = True
        self._toggle_play()
        return True

    def _space_is_playpause(self, obj) -> bool:
        from dj_tango.ui.player import State
        if self.controller.state not in (State.PLAYING, State.PAUSED):
            return False                                     # nothing to pause / resume: Space keeps its usual job
        if not isinstance(obj, QWidget) or QApplication.activePopupWidget() is not None:
            return False
        sat = self.satellite.win
        if obj.window() is not self and not (sat is not None and obj.window() is sat):
            return False                                     # another window (modal dialog, other app window)
        if isinstance(obj, (QLineEdit, QAbstractSpinBox, QTextEdit, QPlainTextEdit)):
            return False
        return not (isinstance(obj, QComboBox) and obj.isEditable())

    def _toggle_play(self) -> None:
        from dj_tango.ui.player import State
        (self.controller.pause if self.controller.state == State.PLAYING else self.controller.play)()

    def retranslate(self) -> None:
        tr = self.t.tr
        self.setWindowTitle(tr("app.title"))
        for i, k in enumerate(("library", "player", "settings")):
            self.tabs.setTabText(i, tr("tab." + k))
        self.sidebar.set_labels([tr("nav." + k) for k in ("library", "player", "settings")],
                                [f"Ctrl+{i + 1}" for i in range(3)])
        self.conn.setText(tr(self._conn_key))
        self.menu_file.setTitle(tr("menu.file"))
        self.menu_view.setTitle(tr("menu.view"))
        self.menu_play.setTitle(tr("menu.playback"))
        labels = {"scan": "menu.scan", "import": "menu.import", "export": "menu.export",
                  "search": "menu.search", "editor": "menu.editor", "satellite": "menu.satellite",
                  "playpause": "menu.playpause", "prev": "menu.prev", "next": "menu.next", "fade": "menu.fade"}
        for k in ("library", "player", "settings"):
            labels["nav." + k] = "nav." + k
        for key, msg in labels.items():
            self.actions_map[key].setText(tr(msg))

    def apply_settings(self, s: dict) -> None:
        self.t.set_language(s["language"])
        self.library.set_colors(s["colors"])
        self.editor.set_colors(s["colors"])
        self.player.set_colors(s["colors"])
        self.controller.fadeout_s = s["player"]["fadeout_s"]
        self.controller.track_gap_s = s["player"]["track_gap_s"]
        self.controller.cortina_s = s["cortina"]["duration_s"]
        sat = s.get("satellite", {"screen": "auto", "fullscreen": True})
        self.satellite.configure(sat["screen"], sat["fullscreen"])
        self.satellite.set_colors(s["colors"])
        self.editor.cortina_default_s = s["cortina"]["duration_s"]
        self.theme_choice = s["theme"]
        self.kind_colors = s["colors"]
        app = QApplication.instance()
        if app:
            theme.apply_theme(app, s["colors"], s["theme"])
