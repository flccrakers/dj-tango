"""Pick the right year (and optionally the artist) among the Discogs suggestions of each track."""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from dj_tango.ui import theme

SKIP = "skip"


class YearSuggestionDialog(QDialog):
    def __init__(self, tr, items: list[dict], parent: QWidget | None = None, zoom: int = 100):
        super().__init__(parent)
        theme.zoom_widget(self, zoom)                      # same zoom as the music lists
        self.t, self.items = tr, items
        tt = tr.tr
        self.setWindowTitle(tt("year.title"))
        self.setMinimumSize(round(720 * zoom / 100), round(420 * zoom / 100))
        self.combos: list[QComboBox] = []
        self.artist_checks: list[QCheckBox] = []

        body = QVBoxLayout()
        body.setSpacing(10)
        for it in items:
            frame = QFrame()
            frame.setFrameShape(QFrame.Shape.StyledPanel)
            lay = QVBoxLayout(frame)
            head = QLabel(f"<b>{_esc(it.get('title') or '')}</b> - {_esc(it.get('artist') or '-')}")
            lay.addWidget(head)
            combo = QComboBox()
            combo.addItem(tt("year.skip"), SKIP)
            for c in it["candidates"]:
                mark = tt("year.same_artist") if c.get("same_artist") else ""
                combo.addItem(f"{c['year']}  -  {c['artist'] or '?'} - {c['title']}  "
                              f"({int(c['score'] * 100)} %){mark}", c)
            if it["candidates"]:
                combo.setCurrentIndex(1)
            check = QCheckBox(tt("year.replace_artist"))
            lay.addWidget(combo)
            lay.addWidget(check)
            self.combos.append(combo)
            self.artist_checks.append(check)
            body.addWidget(frame)
        body.addStretch(1)
        holder = QWidget()
        holder.setLayout(body)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.btn_skip_all = buttons.addButton(tt("year.skip_all"), QDialogButtonBox.ButtonRole.DestructiveRole)
        self.btn_skip_all.clicked.connect(self.skip_all)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root = QVBoxLayout(self)
        hint = QLabel(tt("year.hint"))
        hint.setWordWrap(True)
        root.addWidget(hint)
        root.addWidget(scroll, 1)
        root.addWidget(buttons)

    def skip_all(self) -> None:
        """Ignore every suggestion: all dates stay as they are, the suggestions are forgotten."""
        for combo in self.combos:
            combo.setCurrentIndex(0)
        self.accept()

    def decisions(self) -> tuple[list[dict], list[str]]:
        """-> (changes to apply: [{id, changes}], ids to dismiss). Cancelling the dialog keeps all pending."""
        apply, dismiss = [], []
        for it, combo, check in zip(self.items, self.combos, self.artist_checks):
            choice = combo.currentData()
            if choice == SKIP or choice is None:
                dismiss.append(it["id"])
                continue
            changes = {"date": str(choice["year"])}
            if check.isChecked() and choice.get("artist"):
                changes["artist"] = choice["artist"]
            apply.append({"id": it["id"], "changes": changes})
        return apply, dismiss


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
