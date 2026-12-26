"""Design system: tokens, QPalette, Fusion style and a semantic stylesheet.

Track kinds are driven by Qt dynamic properties (trackKind, selected).
"""
from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QPalette
from PyQt6.QtWidgets import QApplication, QWidget

DEFAULT_COLORS = {"tango": "#D65A4A", "vals": "#4C8DCC", "milonga": "#C89B3C", "cortina": "#737B87"}
SELECTION = "#E8D7A8"       # selected tanda / playing row (kept light: contrast with ON_SELECTION)
ON_SELECTION = "#000000"    # text drawn on SELECTION
NEUTRAL = "#777777"         # kind without a configured colour
ACCENT = "#C89B3C"          # tango gold

# Spacing grid (px) and corner radii: use these instead of ad-hoc numbers.
SP_XS, SP_S, SP_M, SP_L, SP_XL = 4, 8, 12, 16, 24
RADIUS_S, RADIUS_M = 6, 10
KIND_ICONS = {"tango": "\u266a", "vals": "\u2663", "milonga": "\u266b", "cortina": "\u25cb"}


def kind_color(colors: dict[str, str] | None, kind: str) -> str:
    """Configured colour of a track kind (user settings > defaults > neutral grey)."""
    return (colors or {}).get(kind) or DEFAULT_COLORS.get(kind, NEUTRAL)


def tint(color: str, alpha: int) -> QColor:
    """`color` with an alpha (0-255): soft row backgrounds that follow light and dark themes."""
    c = QColor(color)
    c.setAlpha(alpha)
    return c


def luminance(hex_color: str) -> float:
    c = QColor(hex_color)

    def ch(v: float) -> float:
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * ch(c.redF()) + 0.7152 * ch(c.greenF()) + 0.0722 * ch(c.blueF())


def contrast_ratio(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def readable_text(bg: str) -> str:
    """Black or white, whichever reaches the better contrast (AA = 4.5 target)."""
    return "#000000" if contrast_ratio(bg, "#000000") >= contrast_ratio(bg, "#FFFFFF") else "#FFFFFF"


@dataclass(frozen=True)
class Tokens:
    window: str        # window background
    surface: str       # tables, inputs, cards
    surface_alt: str   # alternate rows, hover
    text: str
    text_dim: str      # secondary text
    separator: str
    accent: str
    accent_text: str   # text drawn on the accent colour
    selection: str     # selected row background (tinted accent, keeps text readable)
    danger: str


DARK = Tokens("#1c1c1e", "#2c2c2e", "#343437", "#f2f2f7", "#98989f", "#3a3a3d",
              "#D8AC4E", "#1c1c1e", "#4a3f26", "#ff6b60")
LIGHT = Tokens("#f5f5f7", "#ffffff", "#f0f0f3", "#1d1d1f", "#6e6e73", "#d8d8dc",
               "#B88A2A", "#ffffff", "#f1e4c4", "#d70015")


def tokens(theme: str) -> Tokens:
    return DARK if theme == "dark" else LIGHT


_system_lightness: int | None = None


def capture_system_palette(app: QApplication) -> None:
    """Remember the OS palette once, before our own palette replaces it."""
    global _system_lightness
    if _system_lightness is None:
        _system_lightness = app.palette().color(QPalette.ColorRole.Window).lightness()


def resolve_theme(choice: str, app: QApplication) -> str:
    """'light' / 'dark' as chosen, or follow the OS colour scheme for 'system'."""
    capture_system_palette(app)
    if choice in ("light", "dark"):
        return choice
    scheme = app.styleHints().colorScheme()
    if scheme == Qt.ColorScheme.Dark:
        return "dark"
    if scheme == Qt.ColorScheme.Light:
        return "light"
    return "dark" if _system_lightness < 128 else "light"


def build_palette(theme: str) -> QPalette:
    t = tokens(theme)
    pal = QPalette()
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    for role, col in (
        (R.Window, t.window), (R.WindowText, t.text), (R.Base, t.surface), (R.AlternateBase, t.surface_alt),
        (R.Text, t.text), (R.Button, t.surface), (R.ButtonText, t.text), (R.ToolTipBase, t.surface),
        (R.ToolTipText, t.text), (R.Highlight, t.selection), (R.HighlightedText, t.text),
        (R.Link, t.accent), (R.PlaceholderText, t.text_dim), (R.BrightText, t.danger),
        (R.Light, t.surface_alt), (R.Mid, t.separator), (R.Dark, t.separator), (R.Shadow, "#000000"),
    ):
        pal.setColor(R(role), QColor(col))
    for role in (R.WindowText, R.Text, R.ButtonText):
        pal.setColor(G.Disabled, role, QColor(t.text_dim))
    return pal


def _arrow_urls(theme: str) -> tuple[str, str]:
    """Chevron PNGs (up, down) in the theme's dim colour, written once to a cache dir."""
    import tempfile
    from pathlib import Path

    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QImage, QPainter, QPen

    d = Path(tempfile.gettempdir()) / "dj-tango-ui"
    d.mkdir(exist_ok=True)
    urls = []
    for name, sign in (("up", -1), ("down", 1)):
        f = d / f"chevron-{name}-{theme}.png"
        if not f.exists():
            img = QImage(20, 20, QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            pen = QPen(QColor(tokens(theme).text_dim))
            pen.setWidthF(2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            y0, y1 = (12, 7) if sign < 0 else (7, 12)
            p.drawPolyline([QPointF(5, y0), QPointF(10, y1), QPointF(15, y0)])
            p.end()
            img.save(str(f))
        urls.append(f.as_posix())
    return urls[0], urls[1]


def build_stylesheet(colors: dict[str, str], theme: str) -> str:
    t = tokens(theme)
    up, down = _arrow_urls(theme)
    parts = [
        f"QToolTip {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.separator}; padding: 4px 6px; }}",
        f"QPushButton {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.separator};"
        f" border-radius: {RADIUS_S}px; padding: 5px 8px; min-height: 18px; }}",
        f'QPushButton[active="true"] {{ border-color: {t.accent}; color: {t.accent}; }}',
        f"QPushButton:hover {{ background: {t.surface_alt}; }}",
        f"QPushButton:pressed {{ background: {t.separator}; }}",
        f"QPushButton:checked {{ background: {t.selection}; border-color: {t.accent}; }}",
        f"QPushButton:disabled {{ color: {t.text_dim}; background: {t.window}; }}",
        f'QPushButton[role="primary"] {{ background: {t.accent}; color: {t.accent_text}; border-color: {t.accent}; font-weight: 600; }}',
        f'QPushButton[role="primary"]:hover {{ background: {t.accent}; border-color: {t.text}; }}',
        f'QPushButton[role="danger"] {{ color: {t.danger}; }}',
        f"QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ background: {t.surface}; color: {t.text};"
        f" border: 1px solid {t.separator}; border-radius: {RADIUS_S}px; padding: 4px 8px; min-height: 20px;"
        f" selection-background-color: {t.selection}; selection-color: {t.text}; }}",
        "QComboBox::drop-down { border: none; width: 24px; }",
        f"QComboBox::down-arrow {{ image: url({down}); width: 10px; height: 10px; }}",
        "QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right;"
        " width: 20px; border: none; background: transparent; }",
        "QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right;"
        " width: 20px; border: none; background: transparent; }",
        f"QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({up}); width: 9px; height: 9px; }}",
        f"QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({down}); width: 9px; height: 9px; }}",
        f"QComboBox QAbstractItemView {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.separator};"
        f" selection-background-color: {t.selection}; selection-color: {t.text}; outline: 0; }}",
        f"QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border: 1px solid {t.accent}; }}",
        f"QPushButton:focus {{ border: 1px solid {t.accent}; }}",
        f"QTableView, QListWidget {{ background: {t.surface}; alternate-background-color: {t.surface_alt};"
        f" color: {t.text}; border: 1px solid {t.separator}; border-radius: {RADIUS_S}px; outline: 0;"
        f" selection-background-color: {t.selection}; selection-color: {t.text}; gridline-color: transparent; }}",
        f"QTableView:focus, QListWidget:focus {{ border: 1px solid {t.accent}; }}",
        f"QHeaderView::section {{ background: {t.surface}; color: {t.text_dim}; border: none;"
        f" border-bottom: 1px solid {t.separator}; padding: 6px 8px; font-weight: 600; }}",
        f"QTableCornerButton::section {{ background: {t.surface}; border: none; }}",
        "QScrollBar:vertical { background: transparent; width: 12px; margin: 2px; }",
        "QScrollBar:horizontal { background: transparent; height: 12px; margin: 2px; }",
        f"QScrollBar::handle {{ background: {t.separator}; border-radius: 4px; min-height: 28px; min-width: 28px; }}",
        f"QScrollBar::handle:hover {{ background: {t.text_dim}; }}",
        "QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page "
        "{ background: none; border: none; width: 0; height: 0; }",
        f"QTabWidget::pane {{ border: none; border-top: 1px solid {t.separator}; }}",
        f"QTabBar::tab {{ background: transparent; color: {t.text_dim}; padding: 8px 16px; border: none;"
        f" border-bottom: 2px solid transparent; }}",
        f"QTabBar::tab:selected {{ color: {t.text}; border-bottom: 2px solid {t.accent}; font-weight: 600; }}",
        f"QTabBar::tab:hover:!selected {{ color: {t.text}; }}",
        f"QSlider::groove:horizontal {{ height: 4px; background: {t.separator}; border-radius: 2px; }}",
        f"QSlider::sub-page:horizontal {{ background: {t.accent}; border-radius: 2px; }}",
        f"QSlider::handle:horizontal {{ background: {t.text}; width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; }}",
        f"QSplitter::handle {{ background: {t.separator}; }}",
        "QSplitter::handle:horizontal { width: 1px; }",
        f"QFrame[frameShape=\"4\"] {{ color: {t.separator}; background: {t.separator}; max-height: 1px; border: none; }}",
        f"QStatusBar {{ background: {t.window}; color: {t.text_dim}; }}",
        "QStatusBar::item { border: none; }",
        f"QMenu {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.separator}; border-radius: {RADIUS_S}px; padding: 4px; }}",
        "QMenu::item { padding: 5px 20px; border-radius: 4px; }",
        f"QMenu::item:selected {{ background: {t.selection}; color: {t.text}; }}",
        f"QMenu::separator {{ height: 1px; background: {t.separator}; margin: 4px 8px; }}",
        f"QGroupBox {{ border: 1px solid {t.separator}; border-radius: {RADIUS_M}px; margin-top: 12px; padding: 12px; }}",
        f"QGroupBox::title {{ subcontrol-origin: margin; left: 12px; color: {t.text_dim}; }}",
        f"QCheckBox:focus {{ color: {t.accent}; }}",
        f"#sidebar {{ background: {t.surface}; border-right: 1px solid {t.separator}; }}",
        f"#sidebar QPushButton {{ background: transparent; border: none; border-radius: {RADIUS_S}px;"
        f" text-align: left; padding: 8px 12px; color: {t.text}; font-weight: 500; }}",
        f"#sidebar QPushButton:hover {{ background: {t.surface_alt}; }}",
        f"#sidebar QPushButton:checked {{ background: {t.selection}; font-weight: 700; }}",
        f"#playerBar {{ background: {t.surface}; border-top: 1px solid {t.separator}; }}",
        f"#playerBar QPushButton {{ border: none; background: transparent; border-radius: {RADIUS_S}px; padding: 0; }}",
        f'QLabel[dim="true"] {{ color: {t.text_dim}; }}',
        'QLabel[nowCard="true"] { font-size: 16pt; font-weight: 600; padding: 16px; }',
        f'QLabel[nowCard="true"][trackKind=""] {{ background: {t.surface}; color: {t.text_dim}; border: 1px dashed {t.separator}; font-weight: 400; }}',
        f'QLabel[error="true"] {{ color: {t.danger}; }}',
        'QListWidget { show-decoration-selected: 1; }',
        'QLabel[emptyTitle="true"] { font-size: 15pt; font-weight: 600; }',
        f'#playerBar QLabel[dim="true"] {{ color: {t.text_dim}; }}',
        f"#playerBar QToolButton {{ border: none; background: transparent; border-radius: {RADIUS_S}px; }}",
        f"#playerBar QToolButton:hover {{ background: {t.surface_alt}; }}",
        f"#playerBar QPushButton:hover {{ background: {t.surface_alt}; }}",
    ]
    for kind, col in {**DEFAULT_COLORS, **colors}.items():
        txt = readable_text(col)
        parts.append(f'*[trackKind="{kind}"] {{ background: {col}; color: {txt}; border-radius: {RADIUS_S}px; }}')
        parts.append(f'*[trackKind="{kind}"][selected="true"] '
                     f'{{ background: {SELECTION}; color: {ON_SELECTION}; border: 3px solid {col}; }}')
    return "\n".join(parts)


def apply_theme(app: QApplication, colors: dict[str, str], choice: str) -> str:
    theme = resolve_theme(choice, app)
    if app.style().objectName().lower() != "fusion":
        app.setStyle("Fusion")                      # identical rendering on every OS
    app.setPalette(build_palette(theme))
    app.setStyleSheet(build_stylesheet(colors, theme))
    return theme


def zoomed_font(pct: int) -> QFont:
    """The application font scaled by `pct` % (music lists zoom)."""
    f = QFont(QApplication.font())
    size = f.pointSizeF()
    if size > 0:
        f.setPointSizeF(max(5.0, size * pct / 100))
    return f


def zoom_widget(w, pct: int) -> None:
    """Scale the text of a whole window (dialog) like the lists.

    A font on the window is not enough once the application style sheet is active (inputs go back
    to the application font), so the size is also forced by a style sheet on the window itself."""
    f = zoomed_font(pct)
    w.setFont(f)
    if f.pointSizeF() > 0:
        w.setStyleSheet(f"QWidget {{ font-size: {f.pointSizeF():.1f}pt; }}")


def setup_fonts(app: QApplication) -> None:
    """System UI font at a comfortable size (San Francisco / Segoe UI / system sans)."""
    capture_system_palette(app)
    f = app.font()
    f.setPointSizeF(max(f.pointSizeF(), 10.5))
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(f)


def watch_system_theme(app: QApplication, get_state) -> None:
    """Re-apply the theme when the OS switches between light and dark (choice 'system' only).

    get_state() -> (colors, choice)."""
    def changed(*_):
        colors, choice = get_state()
        if choice == "system":
            apply_theme(app, colors, choice)
    app.styleHints().colorSchemeChanged.connect(changed)


def set_role(widget: QWidget, role: str) -> None:
    """Button role: 'primary' (accent), 'danger' (destructive) or '' (default)."""
    widget.setProperty("role", role)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def set_kind(widget: QWidget, kind: str, selected: bool = False) -> None:
    widget.setProperty("trackKind", kind)
    widget.setProperty("selected", selected)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
