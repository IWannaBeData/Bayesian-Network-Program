"""Colors, fonts, icons and the application style sheet."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

# palette ---------------------------------------------------------------------
BG = "#F4F5F7"            # window background
PANEL = "#FFFFFF"
CANVAS = "#FAFAFB"
BORDER = "#DADEE4"
BORDER_STRONG = "#C3C9D2"
TEXT = "#1E2329"
TEXT_2 = "#5A6472"
TEXT_3 = "#8A93A0"
ACCENT = "#2B66D9"
ACCENT_SOFT = "#E7EEFC"
ACCENT_DARK = "#1F4FB0"
EVIDENCE = "#C8780F"      # observed
EVIDENCE_SOFT = "#FBF0DE"
INTERVENE = "#7A56CF"     # set by intervention
INTERVENE_SOFT = "#EFEAFB"
GOOD = "#2A9461"
BAD = "#CF4436"
WARN = "#B7791F"
TRACK = "#ECEEF2"
BAR = "#5B8DEF"
BAR_PRIOR = "#9AA4B2"
GRID = "#E6E9EE"
SELECT = "#2B66D9"

DOT = "#DCE0E6"           # the dots of the canvas grid

# choices under View > Look: (accent, its pale tint, its dark shade, bar color)
ACCENTS = {
    "blue": ("Blue", "#2B66D9", "#E7EEFC", "#1F4FB0", "#5B8DEF"),
    "teal": ("Teal", "#0E8A86", "#DDF2F1", "#0A6966", "#3FB3AD"),
    "green": ("Green", "#2C8A55", "#E1F2E8", "#1E6A40", "#5DB382"),
    "purple": ("Violet", "#5B5BD6", "#E9E9FB", "#4343AD", "#8585E8"),
    "rose": ("Rose", "#BF3F6C", "#FAE6ED", "#972F54", "#DB7397"),
    "graphite": ("Graphite", "#3F4A5A", "#E6E9EE", "#2B3440", "#70809A"),
}
# (name, canvas color, dot color)
CANVASES = {
    "default": ("Light gray", "#FAFAFB", "#DCE0E6"),
    "white": ("White", "#FFFFFF", "#DDE1E7"),
    "paper": ("Paper", "#FBF8F1", "#E4DDCC"),
    "mist": ("Mist blue", "#F1F5FA", "#CED8E6"),
}


def set_look(accent: str | None = None, canvas: str | None = None) -> None:
    """Switch the accent color and the canvas color. Everything painted by the program reads these values
    when it paints, so open windows follow at their next repaint."""
    global ACCENT, ACCENT_SOFT, ACCENT_DARK, BAR, SELECT, CANVAS, DOT
    if accent in ACCENTS:
        _name, ACCENT, ACCENT_SOFT, ACCENT_DARK, BAR = ACCENTS[accent]
        SELECT = ACCENT
    if canvas in CANVASES:
        _name, CANVAS, DOT = CANVASES[canvas]


SERIES = ["#4C78A8", "#E0803A", "#59A14F", "#B6586B", "#7B66B5", "#3E9A99", "#B8962E", "#7A8794",
          "#D37295", "#8CD17D"]

FONT_FAMILIES = ["Segoe UI", "Inter", "Noto Sans", "DejaVu Sans", "Arial"]
MONO_FAMILIES = ["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Courier New"]


def font(size: float = 9.0, bold: bool = False, mono: bool = False) -> QFont:
    f = QFont()
    f.setFamilies(MONO_FAMILIES if mono else FONT_FAMILIES)
    f.setPointSizeF(size)
    if bold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


def qc(hex_: str, alpha: int | None = None) -> QColor:
    c = QColor(hex_)
    if alpha is not None:
        c.setAlpha(alpha)
    return c


def mix(a: str, b: str, t: float) -> QColor:
    ca, cb = QColor(a), QColor(b)
    return QColor(int(ca.red() + (cb.red() - ca.red()) * t), int(ca.green() + (cb.green() - ca.green()) * t),
                  int(ca.blue() + (cb.blue() - ca.blue()) * t))


def heat(t: float) -> QColor:
    """0..1 -> pale to strong blue (for heat maps)."""
    t = max(0.0, min(1.0, t))
    return mix("#F2F5FA", ACCENT, t)


def diverging(t: float) -> QColor:
    """-1..1 -> red / white / green."""
    t = max(-1.0, min(1.0, t))
    return mix("#FFFFFF", GOOD if t > 0 else BAD, abs(t) * 0.85)


# icons -----------------------------------------------------------------------
_I = {
    "new": '<path d="M6 3h8l5 5v13H6z"/><path d="M14 3v5h5"/><path d="M12 12v6M9 15h6"/>',
    "open": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "save": '<path d="M5 3h11l3 3v15H5z"/><path d="M8 3v6h7V3"/><path d="M8 21v-7h8v7"/>',
    "undo": '<path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>',
    "redo": '<path d="M15 14l5-5-5-5"/><path d="M20 9H10a6 6 0 0 0 0 12h3"/>',
    "pointer": '<path d="M5 3l14 7-6.5 2L10 19z"/>',
    "chance": '<ellipse cx="12" cy="12" rx="9" ry="6"/>',
    "decision": '<rect x="4" y="6" width="16" height="12" rx="1"/>',
    "utility": '<path d="M7.5 5h9l4.5 7-4.5 7h-9L3 12z"/>',
    "arrow": '<path d="M5 19L19 5"/><path d="M10 5h9v9"/>',
    "submodel": '<rect x="3" y="8" width="14" height="12" rx="2"/><path d="M7 8V6a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-2"/>',
    "note": '<path d="M5 4h14v11l-5 5H5z"/><path d="M14 20v-5h5"/>',
    "bars": '<path d="M4 6h10M4 12h16M4 18h7"/>',
    "pie": '<circle cx="12" cy="12" r="9"/><path d="M12 3v9l7.5 5"/>',
    "names": '<rect x="3" y="8" width="18" height="8" rx="4"/>',
    "strength": '<path d="M4 6h16" stroke-width="1"/><path d="M4 12h16" stroke-width="2.4"/><path d="M4 18h16" stroke-width="4"/>',
    "fit": '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    "zoomin": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M8 11h6M11 8v6"/>',
    "zoomout": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M8 11h6"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>',
    "target": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
    "eye": '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "help": '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.6 2.2c-.7.4-1.1 1-1.1 1.8"/><path d="M12 17h.01"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "minus": '<path d="M5 12h14"/>',
    "trash": '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
    "up": '<path d="M6 15l6-6 6 6"/>',
    "down": '<path d="M6 9l6 6 6-6"/>',
    "right": '<path d="M9 6l6 6-6 6"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    "image": '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M21 16l-5-5-9 9"/>',
    "quote": '<path d="M5 17c2 0 3-1.5 3-4V7H4v6h3M15 17c2 0 3-1.5 3-4V7h-4v6h3"/>',
    "play": '<path d="M7 4l13 8-13 8z"/>',
    "pause": '<path d="M8 5v14M16 5v14"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="1.5"/>',
    "layout": '<rect x="9" y="3" width="6" height="5" rx="1"/><rect x="3" y="16" width="6" height="5" rx="1"/><rect x="15" y="16" width="6" height="5" rx="1"/><path d="M12 8v4M6 16v-2h12v2"/>',
    "clear": '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>',
    "lock": '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    "paste": '<rect x="6" y="5" width="12" height="16" rx="2"/><path d="M9 5V3h6v2M9 11h6M9 15h4"/>',
    "export": '<path d="M12 15V3M7 8l5-5 5 5"/><path d="M5 14v6h14v-6"/>',
    "import": '<path d="M12 3v12M7 10l5 5 5-5"/><path d="M5 14v6h14v-6"/>',
    "book": '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 21a2 2 0 0 1 2-2h13v2z"/>',
    "terminal": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M13 15h4"/>',
    "chart": '<path d="M4 20V4M4 20h16"/><path d="M8 16v-5M12 16V8M16 16v-3"/>',
    "flask": '<path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3"/><path d="M7.5 15h9"/>',
    "sliders": '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
    "list": '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>',
    "edit": '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13 7l4 4"/>',
    "tag": '<path d="M3 12V4h8l10 10-8 8z"/><circle cx="7.5" cy="8.5" r="1.2"/>',
    "check": '<path d="M5 12l5 5 9-10"/>',
    "x": '<path d="M6 6l12 12M18 6L6 18"/>',
    "question": '<path d="M9 9a3 3 0 1 1 4.5 2.6c-1 .6-1.5 1.2-1.5 2.4"/><path d="M12 18h.01"/>',
    "scenario": '<rect x="4" y="4" width="16" height="5" rx="1"/><rect x="4" y="11" width="16" height="5" rx="1"/><path d="M4 20h10"/>',
    "impact": '<path d="M4 20h16"/><rect x="5" y="12" width="3" height="8"/><rect x="10.5" y="7" width="3" height="5"/><rect x="16" y="9" width="3" height="11"/>',
    "data": '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
    "library": '<path d="M5 4v16M9 4v16M13 5l5 14M4 20h16"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6"/><path d="M12 7.5h.01"/>',
    "home": '<path d="M4 11l8-7 8 7v9h-5v-6H9v6H4z"/>',
    "focus": '<circle cx="12" cy="12" r="3"/><path d="M12 3v4M12 17v4M3 12h4M17 12h4"/>',
    "reverse": '<path d="M4 8h13l-3-3M20 16H7l3 3"/>',
    "camera": '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
    "star": '<path d="M12 3l2.7 5.6 6.1.8-4.5 4.3 1.1 6.1L12 16.9 6.6 19.8l1.1-6.1L3.2 9.4l6.1-.8z"/>',
    "grid": '<path d="M4 4h16v16H4zM4 10h16M4 15h16M10 4v16M15 4v16"/>',
    "expand": '<path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/>',
    "path": '<circle cx="5" cy="6" r="2"/><circle cx="19" cy="18" r="2"/><path d="M7 6h6a3 3 0 0 1 0 6h-2a3 3 0 0 0 0 6h6"/>',
}

_icon_cache: dict = {}


def icon(name: str, color: str = TEXT_2, size: int = 18) -> QIcon:
    key = (name, color, size)
    if key in _icon_cache:
        return _icon_cache[key]
    body = _I.get(name, _I["help"])
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
    ic = QIcon()
    for scale in (1, 2):
        pm = QPixmap(size * scale, size * scale)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, size * scale, size * scale))
        p.end()
        pm.setDevicePixelRatio(scale)
        ic.addPixmap(pm)
    _icon_cache[key] = ic
    return ic


def app_icon() -> QIcon:
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
           '<rect width="64" height="64" rx="14" fill="#2B66D9"/>'
           '<g stroke="#fff" stroke-width="3.2" stroke-linecap="round" fill="none">'
           '<path d="M20 20L32 34M44 20L32 34M32 34V46"/></g>'
           '<circle cx="20" cy="18" r="6.5" fill="#fff"/><circle cx="44" cy="18" r="6.5" fill="#fff"/>'
           '<circle cx="32" cy="34" r="6.5" fill="#FFD68A"/><circle cx="32" cy="48" r="6.5" fill="#fff"/></svg>')
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(s, s)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, s, s))
        p.end()
        ic.addPixmap(pm)
    return ic


# style sheet -------------------------------------------------------------------
def _asset_dir() -> str:
    """Small arrow / tick pictures the style sheet refers to (Qt style sheets need files)."""
    import os
    import tempfile
    d = os.path.join(tempfile.gettempdir(), "OpenSourceBayesianNetwork", "theme")
    os.makedirs(d, exist_ok=True)
    shapes = {
        "down": (TEXT_2, '<path d="M6 9l6 6 6-6"/>'),
        "up": (TEXT_2, '<path d="M6 15l6-6 6 6"/>'),
        "check": ("#FFFFFF", '<path d="M5 12.5l4.5 4.5L19 7.5"/>'),
        "right": (TEXT_3, '<path d="M9 6l6 6-6 6"/>'),
    }
    for name, (color, body) in shapes.items():
        path = os.path.join(d, name + ".svg")
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" '
               f'stroke="{color}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(svg)
        except OSError:
            pass
    return d.replace("\\", "/")


def stylesheet() -> str:
    A = _asset_dir()
    return f"""
* {{ outline: 0; }}
QWidget {{ color: {TEXT}; font-size: 9pt; }}
QMainWindow, QDialog {{ background: {BG}; }}
QMenuBar {{ background: {PANEL}; border-bottom: 1px solid {BORDER}; padding: 2px 4px; }}
QMenuBar::item {{ padding: 5px 10px; border-radius: 4px; background: transparent; }}
QMenuBar::item:selected {{ background: {TRACK}; }}
QMenu {{ background: {PANEL}; border: 1px solid {BORDER_STRONG}; padding: 5px; border-radius: 6px; }}
QMenu::item {{ padding: 6px 26px 6px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {ACCENT_SOFT}; color: {TEXT}; }}
QMenu::item:disabled {{ color: {TEXT_3}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 5px 8px; }}
QMenu::icon {{ padding-left: 8px; }}
QToolBar {{ background: {PANEL}; border: 0; border-bottom: 1px solid {BORDER}; padding: 4px 8px; spacing: 2px; }}
QToolBar::separator {{ width: 1px; background: {BORDER}; margin: 5px 7px; }}
QToolButton {{ border: 1px solid transparent; border-radius: 5px; padding: 5px; background: transparent; }}
QToolButton:hover {{ background: {TRACK}; }}
QToolButton:pressed {{ background: {BORDER}; }}
QToolButton:checked {{ background: {ACCENT_SOFT}; border-color: #C5D6F7; }}
QToolButton[text-button="true"] {{ padding: 5px 9px; }}
QToolButton::menu-indicator {{ image: none; }}
QDockWidget {{ titlebar-close-icon: none; font-weight: 600; color: {TEXT_2}; }}
QDockWidget::title {{ background: {BG}; padding: 7px 10px; border-bottom: 1px solid {BORDER}; text-align: left; }}
QMainWindow::separator {{ background: {BORDER}; width: 1px; height: 1px; }}
QMainWindow::separator:hover {{ background: {ACCENT}; }}
QTabWidget::pane {{ border: 0; border-top: 1px solid {BORDER}; background: {PANEL}; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ padding: 7px 12px; margin: 0 1px; color: {TEXT_2}; border: 0; border-bottom: 2px solid transparent;
               background: transparent; }}
QTabBar::tab:hover {{ color: {TEXT}; }}
QTabBar::tab:selected {{ color: {ACCENT_DARK}; border-bottom: 2px solid {ACCENT}; font-weight: 600; }}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {PANEL}; border: 1px solid {BORDER_STRONG}; border-radius: 5px; padding: 4px 7px;
    selection-background-color: {ACCENT}; selection-color: white; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {ACCENT}; }}
QLineEdit:disabled, QComboBox:disabled {{ background: {BG}; color: {TEXT_3}; }}
QLineEdit[invalid="true"] {{ border: 1px solid {BAD}; }}
QComboBox::drop-down {{ border: 0; width: 20px; }}
QComboBox::down-arrow {{ image: url("{A}/down.svg"); width: 11px; height: 11px; margin-right: 8px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
    border: 0; background: transparent; width: 18px; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{A}/up.svg"); width: 9px; height: 9px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{A}/down.svg"); width: 9px; height: 9px; }}
QLineEdit[role="title"] {{ font-size: 11.5pt; font-weight: 600; border: 1px solid transparent; padding: 3px 4px;
                           background: transparent; }}
QLineEdit[role="title"]:hover {{ border: 1px solid {BORDER}; }}
QLineEdit[role="title"]:focus {{ border: 1px solid {ACCENT}; background: {PANEL}; }}
QLabel[role="title"] {{ font-size: 11.5pt; font-weight: 600; }}
QComboBox QAbstractItemView {{ background: {PANEL}; border: 1px solid {BORDER_STRONG}; selection-background-color: {ACCENT_SOFT};
                               selection-color: {TEXT}; padding: 3px; }}
QPushButton {{ background: {PANEL}; border: 1px solid {BORDER_STRONG}; border-radius: 5px; padding: 5px 12px; }}
QPushButton:hover {{ background: {BG}; border-color: #AEB6C2; }}
QPushButton:pressed {{ background: {TRACK}; }}
QPushButton:disabled {{ color: {TEXT_3}; background: {BG}; }}
QPushButton[primary="true"] {{ background: {ACCENT}; color: white; border: 1px solid {ACCENT_DARK}; font-weight: 600; }}
QPushButton[primary="true"]:hover {{ background: {ACCENT_DARK}; }}
QPushButton[flat-link="true"] {{ border: 0; color: {ACCENT_DARK}; padding: 2px 4px; background: transparent; text-align: left; }}
QPushButton[flat-link="true"]:hover {{ text-decoration: underline; }}
QCheckBox, QRadioButton {{ spacing: 7px; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {BORDER_STRONG}; border-radius: 3px; background: {PANEL}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT_DARK}; image: url("{A}/check.svg"); }}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QTreeView, QListView, QTableView, QListWidget, QTreeWidget, QTableWidget {{
    background: {PANEL}; border: 1px solid {BORDER}; border-radius: 5px; alternate-background-color: #FAFBFC;
    selection-background-color: {ACCENT_SOFT}; selection-color: {TEXT}; gridline-color: {GRID}; }}
QTreeView::item, QListView::item, QListWidget::item, QTreeWidget::item {{ padding: 3px 4px; border-radius: 3px; }}
QTreeView::item:selected, QListView::item:selected, QListWidget::item:selected, QTreeWidget::item:selected {{
    background: {ACCENT_SOFT}; color: {TEXT}; }}
QTreeView::item:hover:!selected, QListWidget::item:hover:!selected {{ background: {BG}; }}
QHeaderView::section {{ background: {BG}; color: {TEXT_2}; border: 0; border-right: 1px solid {BORDER};
                        border-bottom: 1px solid {BORDER}; padding: 5px 7px; font-weight: 600; }}
QTableCornerButton::section {{ background: {BG}; border: 0; border-bottom: 1px solid {BORDER}; }}
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #C9CED6; border-radius: 4px; min-height: 28px; margin: 2px; }}
QScrollBar::handle:vertical:hover {{ background: #A9B0BB; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: #C9CED6; border-radius: 4px; min-width: 28px; margin: 2px; }}
QScrollBar::handle:horizontal:hover {{ background: #A9B0BB; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QStatusBar {{ background: {PANEL}; border-top: 1px solid {BORDER}; color: {TEXT_2}; }}
QStatusBar::item {{ border: 0; }}
QToolTip {{ background: #23272E; color: #F3F4F6; border: 0; padding: 6px 8px; border-radius: 4px; }}
QSplitter::handle {{ background: {BORDER}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}
QGroupBox {{ border: 1px solid {BORDER}; border-radius: 6px; margin-top: 10px; padding: 10px 8px 8px 8px; background: {PANEL}; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 9px; padding: 0 4px; color: {TEXT_2}; font-weight: 600; }}
QLabel[role="heading"] {{ font-size: 10.5pt; font-weight: 600; color: {TEXT}; }}
QLabel[role="section"] {{ font-weight: 600; color: {TEXT_2}; padding-top: 6px; }}
QLabel[role="hint"] {{ color: {TEXT_3}; }}
QLabel[role="reading"] {{ color: {TEXT}; background: {ACCENT_SOFT}; border-radius: 5px; padding: 7px 10px; }}
QLabel[role="warn"] {{ color: #7A4B00; background: {EVIDENCE_SOFT}; border-radius: 5px; padding: 7px 10px; }}
QFrame[role="card"] {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 7px; }}
QFrame[role="line"] {{ background: {BORDER}; max-height: 1px; min-height: 1px; border: 0; }}
QScrollArea {{ border: 0; background: transparent; }}
QProgressBar {{ border: 1px solid {BORDER}; border-radius: 4px; background: {TRACK}; height: 8px; text-align: center; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::groove:horizontal {{ height: 4px; background: {TRACK}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -6px 0; border-radius: 7px; background: {ACCENT}; }}
"""


def apply(app):
    app.setStyle("Fusion")
    try:        # the colors below are a light scheme; do not let a dark Windows setting mix into it
        app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    except Exception:       # noqa: BLE001  (older Qt)
        pass
    app.setFont(font(9))
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(BG))
    pal.setColor(QPalette.ColorRole.Base, QColor(PANEL))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#FAFBFC"))
    pal.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Button, QColor(PANEL))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(TEXT_3))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#23272E"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#F3F4F6"))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor("#A7AEB9"))
    pal.setColor(QPalette.ColorRole.Link, QColor(ACCENT_DARK))
    app.setPalette(pal)
    app.setStyleSheet(stylesheet())
    app.setWindowIcon(app_icon())
