"""Small shared widgets: help buttons, headings, tag chips, color swatches, number fields."""
from __future__ import annotations

import math
import re

from PySide6.QtCore import QObject, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QColorDialog, QCompleter, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel,
                               QLayout, QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget, QWidgetAction, QGridLayout)

from ..core import measures as M
from . import theme as T


class _Bus(QObject):
    """Application-wide signals, so any widget can open the guide or post a status line."""
    guide = Signal(str)          # topic id
    status = Signal(str)
    goto = Signal(object)        # ("node", id) | ("arc", parent, child) | ("sub", id) | ("net",): show that thing


bus = _Bus()


def beep():
    """The system's "that did not work" sound."""
    QApplication.beep()


class HelpButton(QToolButton):
    """The small "?" that opens the guide page for whatever it sits next to."""

    def __init__(self, topic: str, tip: str = "", parent=None):
        super().__init__(parent)
        self.topic = topic
        self.setIcon(T.icon("question", T.TEXT_3, 15))
        self.setIconSize(QSize(15, 15))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip((tip + "\n" if tip else "") + "Click for an explanation with an example")
        self.setStyleSheet("QToolButton { border: 0; padding: 2px; background: transparent; }"
                           f"QToolButton:hover {{ background: {T.TRACK}; border-radius: 9px; }}")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.clicked.connect(lambda: bus.guide.emit(self.topic))


def heading(text: str, topic: str | None = None, role: str = "section", extra: list | None = None) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lab = QLabel(text)
    lab.setProperty("role", role)
    lay.addWidget(lab)
    if topic:
        lay.addWidget(HelpButton(topic))
    lay.addStretch(1)
    for e in extra or []:
        lay.addWidget(e)
    w.label = lab
    return w


def hint(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setProperty("role", "hint")
    lab.setWordWrap(True)
    return lab


def reading(text: str = "") -> QLabel:
    lab = QLabel(text)
    lab.setProperty("role", "reading")
    lab.setWordWrap(True)
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lab


def warn(text: str = "") -> QLabel:
    lab = QLabel(text)
    lab.setProperty("role", "warn")
    lab.setWordWrap(True)
    return lab


def line() -> QFrame:
    f = QFrame()
    f.setProperty("role", "line")
    f.setFixedHeight(1)
    return f


def no_flag(slot):
    """Buttons and menu entries send a "checked" flag along. A command that can take something of its own (a title, a node) would
    get the flag in its place, so it never reaches the command."""
    return lambda _checked=False, f=slot: f()


def tool(icon: str, tip: str, slot=None, checkable: bool = False, text: str = "", size: int = 17) -> QToolButton:
    b = QToolButton()
    b.setIcon(T.icon(icon, T.TEXT_2, size))
    b.setIconSize(QSize(size, size))
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    if text:
        b.setText(text)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        b.setProperty("text-button", "true")
    if slot is not None:
        (b.toggled if checkable else b.clicked).connect(slot if checkable else no_flag(slot))
    return b


def show_words(buttons, on: bool):
    """The commands of a tool bar with their words beside the signs, or the signs alone."""
    style = Qt.ToolButtonStyle.ToolButtonTextBesideIcon if on else Qt.ToolButtonStyle.ToolButtonIconOnly
    for b in buttons:
        b.setToolButtonStyle(style)


def button(text: str, slot=None, primary: bool = False, icon: str = "", tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if primary:
        b.setProperty("primary", "true")
    if icon:
        b.setIcon(T.icon(icon, T.ON_ACCENT if primary else T.TEXT_2, 15))
    if tip:
        b.setToolTip(tip)
    if slot is not None:
        b.clicked.connect(no_flag(slot))
    return b


def link(text: str, slot=None, tip: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setProperty("flat-link", "true")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    if tip:
        b.setToolTip(tip)
    if slot is not None:
        b.clicked.connect(no_flag(slot))
    return b


def row(*widgets, spacing: int = 6, stretch_last: bool = False, margins=(0, 0, 0, 0)) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    for x in widgets:
        if x is None:
            lay.addStretch(1)
        elif isinstance(x, int):
            lay.addSpacing(x)
        elif isinstance(x, str):
            lay.addWidget(QLabel(x))
        else:
            lay.addWidget(x)
    if stretch_last:
        lay.addStretch(1)
    return w


def column(*widgets, spacing: int = 6, margins=(0, 0, 0, 0)) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    for x in widgets:
        if x is None:
            lay.addStretch(1)
        elif isinstance(x, int):
            lay.addSpacing(x)
        elif isinstance(x, str):
            lay.addWidget(QLabel(x))
        else:
            lay.addWidget(x)
    return w


_LIMBO = None


def discard(w):
    """Take a widget out of the window for good. It is handed to a holder that is never shown until it is
    deleted: a widget without any parent would be a window of its own for that moment, which on Windows can
    take the focus away from the program for an instant and close a menu that has just opened."""
    global _LIMBO
    try:
        if _LIMBO is None or _LIMBO.parent() is not None:
            _LIMBO = QWidget()
    except RuntimeError:
        _LIMBO = QWidget()
    w.hide()
    w.setParent(_LIMBO)
    w.deleteLater()


def clear_layout(lay):
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            discard(w)
        elif item.layout() is not None:
            clear_layout(item.layout())


def run_dialog(dlg) -> int:
    """Show a dialog and wait for its answer, then let Qt free it. A dialog that belongs to a window otherwise lives
    as long as the window does, so a long session would keep every dialog it ever opened."""
    try:
        return dlg.exec()
    finally:
        try:
            dlg.deleteLater()           # freed once this answer has been handled
        except RuntimeError:
            pass


def confirm(parent, title: str, text: str, yes: str = "OK") -> bool:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon(QMessageBox.Icon.NoIcon)
    b = box.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
    run_dialog(box)
    return box.clickedButton() is b


def info(parent, title: str, text: str, detail: str = "", more: str = ""):
    """A plain message. `more` stays behind a Show Details button."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    if detail:
        box.setInformativeText(detail)
    if more:
        box.setDetailedText(more)
    box.setIcon(QMessageBox.Icon.NoIcon)
    run_dialog(box)


def ask_text(parent, title: str, label: str, text: str = "", multiline: bool = False, placeholder: str = "") -> str | None:
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    lay = QVBoxLayout(dlg)
    lab = QLabel(label)
    lab.setWordWrap(True)
    lay.addWidget(lab)
    if multiline:
        ed = QPlainTextEdit(text)
        ed.setPlaceholderText(placeholder)
        ed.setMinimumSize(460, 200)
    else:
        ed = QLineEdit(text)
        ed.setPlaceholderText(placeholder)
        ed.setMinimumWidth(340)
        ed.selectAll()
    lay.addWidget(ed)
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    lay.addWidget(bb)
    if run_dialog(dlg) != QDialog.DialogCode.Accepted:
        return None
    return ed.toPlainText() if multiline else ed.text()


# ------------------------------------------------------------------ flow layout + chips

class FlowLayout(QLayout):
    def __init__(self, parent=None, spacing: int = 5):
        super().__init__(parent)
        self._items = []
        self._sp = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._do(QRect(0, 0, w, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        return s

    def _do(self, rect, test):
        x, y, h = rect.x(), rect.y(), 0
        for it in self._items:
            hint_ = it.sizeHint()
            if x + hint_.width() > rect.right() + 1 and h > 0:
                x = rect.x()
                y += h + self._sp
                h = 0
            if not test:
                it.setGeometry(QRect(QPoint(x, y), hint_))
            x += hint_.width() + self._sp
            h = max(h, hint_.height())
        return y + h - rect.y()


class Chip(QFrame):
    removed = Signal(str)
    clicked = Signal(str)

    def __init__(self, text: str, color: str = "", removable: bool = True):
        super().__init__()
        self.text = text
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 2, 4 if removable else 8, 2)
        lay.setSpacing(3)
        col = color or T.TEXT_2
        bg = T.mix(col, T.PANEL, 0.86).name()
        self.setStyleSheet(f"Chip {{ background: {bg}; border-radius: 9px; }} QLabel {{ color: {T.mix(col, T.TEXT, 0.35).name()}; }}")
        lay.addWidget(QLabel(text))
        if removable:
            x = QToolButton()
            x.setIcon(T.icon("x", T.TEXT_2, 11))
            x.setIconSize(QSize(11, 11))
            x.setStyleSheet("QToolButton { border: 0; padding: 1px; background: transparent; }")
            x.setToolTip("Remove")
            x.clicked.connect(lambda: self.removed.emit(self.text))
            lay.addWidget(x)

    def mousePressEvent(self, ev):
        self.clicked.emit(self.text)


class TagBar(QWidget):
    """Tags shown as chips, with a field to add one."""
    changed = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tags: list[str] = []
        self.colors = lambda t: ""
        self.choices: list[str] = []
        self.flow = FlowLayout(self)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Add tag")
        self.edit.setFixedWidth(96)
        self.edit.setStyleSheet(f"QLineEdit {{ border: 1px dashed {T.BORDER_STRONG}; border-radius: 9px; padding: 1px 8px; }}")
        self.edit.returnPressed.connect(self._add)

    def set_tags(self, tags, colors=None, choices=None):
        self.tags = list(tags)
        if colors is not None:
            self.colors = colors
        if choices is not None:
            self.choices = list(choices)
            comp = QCompleter(self.choices, self.edit)
            comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            self.edit.setCompleter(comp)
        while self.flow.count():
            it = self.flow.takeAt(0)
            if it.widget() is not self.edit:
                it.widget().hide()
                it.widget().deleteLater()
        for t in self.tags:
            c = Chip(t, self.colors(t))
            c.removed.connect(self._remove)
            self.flow.addWidget(c)
        self.flow.addWidget(self.edit)
        self.edit.setParent(self)
        self.edit.show()
        self.updateGeometry()

    def _add(self):
        t = self.edit.text().strip()
        self.edit.clear()
        if t and t not in self.tags:
            self.tags.append(t)
            self.set_tags(self.tags)
            self.changed.emit(list(self.tags))

    def _remove(self, t):
        if t in self.tags:
            self.tags.remove(t)
            self.set_tags(self.tags)
            self.changed.emit(list(self.tags))


class ColorButton(QToolButton):
    """A color swatch. "" means automatic."""
    changed = Signal(str)

    def __init__(self, color: str = "", allow_auto: bool = True, parent=None):
        super().__init__(parent)
        self.color = color
        self.allow_auto = allow_auto
        self.setFixedSize(34, 24)
        self.setToolTip("Color")
        self.clicked.connect(self._menu)

    def set_color(self, c: str):
        self.color = c or ""
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(2, 2, -2, -2)
        p.setPen(QPen(QColor(T.BORDER_STRONG), 1))
        if self.color:
            p.setBrush(QColor(self.color))
            p.drawRoundedRect(r, 5, 5)
        else:
            p.setBrush(QColor(T.PANEL))
            p.drawRoundedRect(r, 5, 5)
            p.setPen(QPen(QColor(T.TEXT_3), 1))
            p.setFont(T.font(7))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "auto")

    def _menu(self):
        m = QMenu(self)
        holder = QWidget()
        g = QGridLayout(holder)
        g.setContentsMargins(6, 6, 6, 6)
        g.setSpacing(4)
        cols = T.SERIES + ["#C8780F", "#CF4436", "#2A9461", "#2B66D9", "#1E2329", "#8A93A0"]
        for i, c in enumerate(cols):
            b = QToolButton()
            b.setFixedSize(22, 22)
            b.setStyleSheet(f"QToolButton {{ background: {c}; border: 1px solid {T.BORDER_STRONG}; border-radius: 4px; }}")
            b.clicked.connect(lambda _=False, c=c: (m.close(), self._pick(c)))
            g.addWidget(b, i // 8, i % 8)
        act = QWidgetAction(m)
        act.setDefaultWidget(holder)
        m.addAction(act)
        m.addSeparator()
        if self.allow_auto:
            m.addAction("Automatic", lambda: self._pick(""))
        m.addAction("Other color…", self._custom)
        m.exec(self.mapToGlobal(QPoint(0, self.height())))

    def _custom(self):
        c = QColorDialog.getColor(QColor(self.color or T.ACCENT), self, "Color")
        if c.isValid():
            self._pick(c.name())

    def _pick(self, c):
        self.color = c
        self.update()
        self.changed.emit(c)


class NumberEdit(QLineEdit):
    """A field for one number. Accepts 0.28, 28%, 1,234. Emits committed(value or None)."""
    committed = Signal(object)

    def __init__(self, probability: bool = False, placeholder: str = "", width: int = 70, parent=None):
        super().__init__(parent)
        self.probability = probability
        self._value = None
        self._width = width
        self.setPlaceholderText(placeholder)
        if width:
            self.setFixedWidth(width)
        self.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.editingFinished.connect(self._commit)

    def value(self):
        return self._value

    def set_value(self, v, digits: int = 4):
        self._value = None if v is None else float(v)
        if v is not None and 0 < abs(float(v)) < 0.01:      # a small number keeps three figures: 0.00537, not 0.0054
            digits = max(digits, 2 - math.floor(math.log10(abs(float(v)))))
        self.blockSignals(True)
        self.setText("" if v is None else fmt(v, digits))
        self.blockSignals(False)
        if self._width:
            self.setFixedWidth(max(self._width, self.fontMetrics().horizontalAdvance(self.text()) + 18))
        self._shown = self.text()
        self._mark(False)

    def _mark(self, bad):
        self.setProperty("invalid", "true" if bad else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def _commit(self):
        t = self.text().strip()
        if self.text() == getattr(self, "_shown", None):
            return          # only passed through: the shown text is rounded and must not replace the exact number
        if not t:
            v = None
        else:
            v = M.parse_probability(t) if self.probability else M.parse_number(t)
            if v is None or (self.probability and not (0 <= v <= 1)):
                self._mark(True)
                return
        self._mark(False)
        self._shown = self.text()
        if v != self._value:
            self._value = v
            self.committed.emit(v)


_NUM_RE = re.compile(r"(\d+)")


def natural_key(text: str):
    """Sort key that puts "Section 2" before "Section 10"."""
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in _NUM_RE.split(str(text).lower()) if p != ""]


def fmt(v, digits: int = 4) -> str:
    """A number as people write it: no trailing zeros, no scientific notation for ordinary sizes."""
    if v is None:
        return ""
    v = float(v)
    if v != v:
        return ""
    if v == 0:
        return "0"
    a = abs(v)
    if a < 1e-4 or a >= 1e7:
        return f"{v:.3g}"
    s = f"{v:.{digits}f}" if a < 1 else f"{v:.{max(0, digits - 1)}g}" if a < 1000 else f"{v:.2f}"
    if "e" in s:                 # 100 at two significant digits would print as 1e+02
        s = f"{v:.0f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


class Fold(QWidget):
    """A section that opens and closes when its title is clicked. Closed, it shows one line saying
    what is inside, so a long form stays short until a part of it is wanted."""
    toggled = Signal(bool)

    def __init__(self, title: str, open_: bool = True, topic: str | None = None, extra: list | None = None,
                 summary=None, parent=None):
        super().__init__(parent)
        self._summary = summary             # callable -> text shown while closed
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(4)
        self.button = QToolButton()
        self.button.setText(title)
        self.button.setCheckable(True)
        self.button.setChecked(open_)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.setArrowType(Qt.ArrowType.DownArrow if open_ else Qt.ArrowType.RightArrow)
        self.button.setAutoRaise(True)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setStyleSheet(f"QToolButton {{ border: none; background: transparent; font-weight: 600; "
                                  f"color: {T.TEXT}; padding: 3px 2px; }}")
        self.button.setToolTip("Click to open or close this part")
        self.button.toggled.connect(self.set_open)
        head.addWidget(self.button)
        if topic:
            head.addWidget(HelpButton(topic))
        self.summary = ElidedLabel("")
        self.summary.setProperty("role", "hint")
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head.addWidget(self.summary, 1)
        for e in extra or []:
            head.addWidget(e)
        lay.addLayout(head)
        self.content = QWidget()
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(18, 0, 0, 4)
        self.body.setSpacing(6)
        lay.addWidget(self.content)
        self.content.setVisible(open_)
        self.refresh_summary()

    def is_open(self) -> bool:
        return self.button.isChecked()

    def set_open(self, on: bool):
        on = bool(on)
        if self.button.isChecked() != on:
            self.button.blockSignals(True)
            self.button.setChecked(on)
            self.button.blockSignals(False)
        self.button.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.content.setVisible(on)
        self.refresh_summary()
        self.toggled.emit(on)

    def refresh_summary(self):
        text = ""
        if not self.is_open() and self._summary is not None:
            try:
                text = self._summary() or ""
            except Exception:       # noqa: BLE001
                text = ""
        self.summary.setFullText(text)

    def add(self, w):
        self.body.addWidget(w)
        return w


class Card(QFrame):
    def __init__(self, parent=None, padding: int = 10, spacing: int = 6):
        super().__init__(parent)
        self.setProperty("role", "card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(padding, padding, padding, padding)
        self.lay.setSpacing(spacing)

    def add(self, w):
        self.lay.addWidget(w)
        return w


class ElidedLabel(QLabel):
    def __init__(self, text: str = "", parent=None, pad: int = 2):
        super().__init__(parent)
        self._full = text
        self._pad = pad             # width its style takes from the text
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setFullText(self, text):
        self._full = text
        self._elide()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._elide()

    def _elide(self):
        fm = QFontMetrics(self.font())
        super().setText(fm.elidedText(self._full, Qt.TextElideMode.ElideRight, max(10, self.width() - self._pad)))
        self.setToolTip(self._full)
