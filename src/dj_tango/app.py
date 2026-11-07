"""Composition: embedded FastAPI server + PyQt6 UI in the same process."""
from __future__ import annotations

import sys
from pathlib import Path

from dj_tango.bootstrap import build_container
from dj_tango.server import EmbeddedServer


def run() -> int:
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QApplication

    from dj_tango.i18n.catalog import translator
    from dj_tango.ui.api_client import ApiClient
    from dj_tango.ui.main_window import MainWindow
    from dj_tango.ui.player import QtBackend

    container = build_container()
    server = EmbeddedServer(container)
    state = server.start()
    app = QApplication(sys.argv)
    app.setApplicationName("Tango Milonga Manager")
    app.setDesktopFileName("tango-milonga-manager")
    icon_path = Path(__file__).parent / "ui" / "resources" / "dj-tango.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    translator.set_language(container.settings().language)
    from dj_tango.ui import theme
    theme.setup_fonts(app)
    theme.apply_theme(app, theme.DEFAULT_COLORS, container.settings().theme)   # styled from first paint
    api = ApiClient(state.port, state.token)
    win = MainWindow(api, translator, QtBackend())
    win.show()
    win.start()
    code = 0
    try:
        code = app.exec()
    finally:  # watcher, server and audio tasks stop before QApplication is destroyed
        api.wait_done(3000)
        server.stop()
        container.shutdown()
    return code
