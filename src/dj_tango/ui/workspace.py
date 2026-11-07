"""One page: library on the left, collapsible milonga editor on the right."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QPushButton, QSplitter, QWidget

from dj_tango.ui.editor_view import EditorView
from dj_tango.ui.library_view import LibraryView

MIN_EDITOR_W = 380


class Workspace(QWidget):
    def __init__(self, api, tr, parent: QWidget | None = None):
        super().__init__(parent)
        self.t = tr
        self.library = LibraryView(api, tr)
        self.editor = EditorView(api, tr, self.library.selected_tracks)
        self.toggle = QPushButton()
        self.toggle.setCheckable(True)
        self.toggle.setChecked(True)
        self.toggle.setAccessibleName("toggle milonga editor")
        self.library.add_footer_widget(self.toggle)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.library)
        self.splitter.addWidget(self.editor)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        self.editor.setMinimumWidth(MIN_EDITOR_W)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.splitter)
        self._saved_sizes: list[int] | None = None
        self.toggle.toggled.connect(self.set_editor_visible)
        self.t.language_changed.connect(lambda _: self.retranslate())
        self.retranslate()

    def editor_visible(self) -> bool:
        return not self.editor.isHidden()

    def set_editor_visible(self, visible: bool) -> None:
        if visible == self.editor_visible():
            self._sync_button()
            return
        if not visible:
            self._saved_sizes = self.splitter.sizes()          # remember the user's split
        self.editor.setVisible(visible)
        if visible and self._saved_sizes and sum(self._saved_sizes) > 0:
            self.splitter.setSizes(self._saved_sizes)
        self._sync_button()

    def _sync_button(self) -> None:
        self.toggle.blockSignals(True)
        self.toggle.setChecked(self.editor_visible())
        self.toggle.blockSignals(False)
        self.retranslate()

    def toggle_editor(self) -> None:
        self.set_editor_visible(not self.editor_visible())

    def retranslate(self) -> None:
        key = "workspace.hide" if self.editor_visible() else "workspace.show"
        self.toggle.setText(self.t.tr(key))
        self.toggle.setToolTip(self.t.tr(key) + "  (Ctrl+E)")
