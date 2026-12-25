"""What stands beside the page of the Playground: a field that knows the names on the page, a list that stays quick with
tens of thousands of rows, and the card for what is selected (a node, an arrow, a group, or several of them).

The card is made once and only filled again. Nothing in it shows a number unless the real ones were brought in."""
from __future__ import annotations

import re

import numpy as np
from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFrame, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QSizePolicy,
                               QStyledItemDelegate, QVBoxLayout, QWidget)

from ..core import medical as MD
from ..core.logic import read_text
from . import signs as SG
from . import theme as T
from .widgets import ask_text, link, row, tool

LINE = 24                   # a row in a list
CARD = 292                  # how wide the card is
FEW = 6                     # so many arrows without a number are named at once, more when one asks for them


def color_of(kind: str) -> QColor:
    known = SG._BY_LOWER.get(kind.lower())
    return T.qc(SG.type_color(known)) if known else T.qc(T.SECTION if kind else T.BORDER_STRONG)


def swatch(kind: str) -> QPixmap:
    pm = QPixmap(4, 14)
    pm.fill(color_of(kind))
    return pm


def plural(k: int, word: str) -> str:
    return f"{k:,} {word}{'' if k == 1 else 's'}"


def folded(text: str, fm: QFontMetrics, wide: int) -> str:
    """The same words in lines that are no wider than this: a button does not break its own."""
    out = []
    for line in text.split("\n"):
        now = ""
        for word in line.split():
            longer = f"{now} {word}".strip()
            if now and fm.horizontalAdvance(longer) > wide:
                out.append(now)
                longer = word
            now = longer
        out.append(now)
    return "\n".join(out)


# ------------------------------------------------------------------ typing a name

class Choices(QListWidget):
    """What the letters typed so far could mean, under the field they are typed in. The field keeps the keyboard."""

    def __init__(self, view):
        super().__init__(view)
        self.setObjectName("playChoices")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setIconSize(QSize(4, 14))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.field = None
        self.rows = []
        self.itemPressed.connect(self._pressed)
        self.itemEntered.connect(self.setCurrentItem)
        self.hide()

    def offer(self, field, rows: list):
        """rows: [(what, its value, words, type)]"""
        self.field, self.rows = field, rows
        self.clear()
        if not rows:
            self.hide()
            return
        for what, _value, words, kind in rows:
            it = QListWidgetItem(words)
            if what == "node":
                it.setIcon(swatch(kind))
            self.addItem(it)
        self.setCurrentRow(0)
        w = max(field.width(), 230)
        h = self.sizeHintForRow(0) * len(rows) + 2 * self.frameWidth() + 2
        at = field.mapTo(self.parentWidget(), QPoint(0, field.height() + 2))
        if at.y() + h > self.parentWidget().height() - 4:
            at = field.mapTo(self.parentWidget(), QPoint(0, -h - 2))
        self.setGeometry(max(0, min(at.x(), self.parentWidget().width() - w - 4)), max(0, at.y()), w, h)
        self.show()
        self.raise_()

    def shows(self, field) -> bool:
        return self.isVisible() and self.field is field and bool(self.rows)

    def step(self, by: int):
        self.setCurrentRow((self.currentRow() + by) % len(self.rows))

    def current(self) -> tuple | None:
        return self.rows[self.currentRow()] if 0 <= self.currentRow() < len(self.rows) else None

    def _pressed(self, item):
        k, field = self.row(item), self.field
        if field is not None and 0 <= k < len(self.rows):
            field.take(self.rows[k])


class NameField(QLineEdit):
    """A field for names. What is on the page is offered while one types; Enter takes the first line of what is offered.
    Several names go in at once with commas between them, and "A > B" says that A leads to B."""

    def __init__(self, view, words: str, on_text, on_node, tip: str = ""):
        super().__init__()
        self.view, self.on_text, self.on_node = view, on_text, on_node      # each gives True when it is done
        self.wish = 0                   # so wide it is where there is room
        self.setPlaceholderText(words)
        if tip:
            self.setToolTip(tip)
        self.textEdited.connect(self.offer)

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(max(hint.width(), self.wish), hint.height())

    def _part(self) -> tuple[str, str]:
        """(what stands before the name being typed, the letters of that name)"""
        text = self.text()[:self.cursorPosition()]
        if text.count('"') % 2:
            cut = text.rfind('"')
            return text[:cut], text[cut + 1:]
        cut = 0
        for m in re.finditer(r"[,;\t→]|[<>](?!\s*[=\d])", text):
            cut = m.end()
        return text[:cut], text[cut:].lstrip()

    def offer(self, *_):
        page, text = self.view.page, self.text()
        before, part = self._part()
        rows = []
        if text.strip():
            exact = page.find(part) if part else -1
            if before.strip():
                if not page.locked_all:
                    rows.append(("text", text, self._sum(text), ""))
            elif exact >= 0:
                rows.append(("node", exact, page.names[exact], page.type_of(exact)))
            elif not page.locked_all:
                rows.append(("text", text, f"Add “{part}”", ""))
            if part:
                rows += [("node", i, page.names[i], page.type_of(i)) for i in page.search(part, 9) if i != exact][:8]
        self.view.choices.offer(self, rows)

    def _sum(self, text: str) -> str:
        names, pairs = read_text(text)
        page = self.view.page
        new = sum(1 for t in names if page.find(t) < 0)
        parts = ([plural(new, "new node")] if new else []) + ([plural(len(pairs), "arrow")] if pairs else [])
        return "Add " + " and ".join(parts) if parts else f"Add {plural(len(names), 'name')}"

    def take(self, what: tuple):
        """A line of the list was chosen."""
        kind, value, words, _t = what
        before, _part = self._part()
        if kind == "node" and before.strip():               # finish this name; the rest of the line is still being typed
            name = f'"{words}"' if re.search(r'[,;<>→"]', words) else words
            after = self.text()[self.cursorPosition():]
            self.setText(before.rstrip() + " " + name + after)
            self.setCursorPosition(len(self.text()) - len(after))
            self.view.choices.hide()
            return
        self.view.choices.hide()
        if (self.on_node(value) if kind == "node" else self.on_text(value)):
            self.setText("")

    def paste_list(self) -> bool:
        """Several lines or columns from the clipboard are a list of names, not one long name."""
        text = QApplication.clipboard().text().strip()
        if "\n" not in text and "\t" not in text:
            return False
        self.view.choices.hide()
        if self.on_text(text):
            self.setText("")
        return True

    def enter(self):
        self.view.choices.hide()
        text = " ".join(self.text().split())
        if text:
            i = self.view.page.find(text)
            if (self.on_node(i) if i >= 0 else self.on_text(self.text())):
                self.setText("")

    def event(self, ev):
        if ev.type() == QEvent.Type.ShortcutOverride:       # nothing typed to take back: Ctrl+Z is about the page
            if ev.matches(QKeySequence.StandardKey.Undo) and not self.isUndoAvailable() \
                    or ev.matches(QKeySequence.StandardKey.Redo) and not self.isRedoAvailable():
                ev.ignore()
                return False
        if ev.type() == QEvent.Type.KeyPress and ev.key() == Qt.Key.Key_Tab and self.view.choices.shows(self):
            got = self.view.choices.current()
            if got is not None and got[0] == "node":
                self.take(got)
                return True
        return super().event(ev)

    def keyPressEvent(self, ev):
        k, c = ev.key(), self.view.choices
        if c.shows(self):
            if k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                c.step(1 if k == Qt.Key.Key_Down else -1)
                return
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and c.current() is not None:
                self.take(c.current())
                return
            if k == Qt.Key.Key_Escape:
                c.hide()
                return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.enter()
            return
        if k == Qt.Key.Key_Escape:
            if self.text():
                self.setText("")
            else:
                self.view.field.setFocus()
            return
        if ev.matches(QKeySequence.StandardKey.Paste) and self.paste_list():
            return
        super().keyPressEvent(ev)

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        if self.view.choices.field is self:
            self.view.choices.hide()


# ------------------------------------------------------------------ a list of names

class _Rows(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.rows = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and index.row() < len(self.rows):
            r = self.rows[index.row()]
            if role == Qt.ItemDataRole.DisplayRole:
                return r[0]
            if role == Qt.ItemDataRole.ToolTipRole:
                return f"{r[0]}\n{r[6]}" if len(r) > 6 else r[0] + (f" · {r[2]}" if r[2] else "")
        return None

    def fill(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class _Paint(QStyledItemDelegate):
    def sizeHint(self, _option, _index):
        return QSize(60, LINE)

    def paint(self, p, option, index):
        name, kind, note, _key, sure, away = index.model().rows[index.row()][:6]
        r = QRect(option.rect)
        over = index.row() == self.parent().over
        if over:
            p.fillRect(r, T.qc(T.ROW_HOVER))
        if kind is not None:
            p.fillRect(QRect(r.x() + 2, r.y() + 5, 3, r.height() - 10), color_of(kind))
        right = r.right() - (20 if away else 4)
        p.setFont(T.font(9))
        fm = QFontMetrics(p.font())
        if note:
            w = min(fm.horizontalAdvance(note) + 2, max(20, (right - r.x()) * 6 // 10))
            p.setPen(T.qc(T.MISSING if note == "!" else T.TEXT_3))
            p.drawText(QRect(right - w, r.y(), w, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       fm.elidedText(note, Qt.TextElideMode.ElideRight, w))
            right -= w + 8
        left = r.x() + (11 if kind is not None else 4)
        p.setPen(T.qc(T.TEXT if sure else T.TEXT_2))
        p.drawText(QRect(left, r.y(), right - left, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(name, Qt.TextElideMode.ElideRight, right - left))
        if away and over:
            c = QPoint(r.right() - 9, r.center().y() + 1)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(T.qc(T.BAD if self.parent().at_cross else T.TEXT_2), 1.6))
            p.drawLine(c.x() - 3, c.y() - 3, c.x() + 3, c.y() + 3)
            p.drawLine(c.x() - 3, c.y() + 3, c.x() + 3, c.y() - 3)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)


class NameList(QListView):
    """Rows of (name, type or None, a word on the right, key, known, can be taken away, and perhaps why it is there). As high
    as its rows, up to `most`."""
    picked = Signal(object)
    dropped = Signal(object)
    pointed = Signal(object)

    def __init__(self, most: int = 9):
        super().__init__()
        self.most, self.over, self.at_cross = most, -1, False
        self.setObjectName("playNames")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSelectionMode(QListView.SelectionMode.NoSelection)
        self.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.model_ = _Rows()
        self.setModel(self.model_)
        self.setItemDelegate(_Paint(self))
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    @property
    def rows(self) -> list:
        return self.model_.rows

    def fill(self, rows: list):
        if rows != self.model_.rows:
            at = self.verticalScrollBar().value()
            self.model_.fill(rows)
            self.over = -1
            self.verticalScrollBar().setValue(at)
        self.fit()

    def fit(self, most: int | None = None):
        self.most = self.most if most is None else most
        self.setFixedHeight(LINE * min(self.most, len(self.rows)))
        self.setVisible(bool(self.rows))

    def mouseMoveEvent(self, ev):
        at = self.indexAt(ev.position().toPoint())
        over = at.row() if at.isValid() else -1
        cross = over >= 0 and self.rows[over][5] and ev.position().x() >= self.viewport().width() - 20
        if (over, cross) != (self.over, self.at_cross):
            if over != self.over:
                self.pointed.emit(self.rows[over][3] if over >= 0 else None)
            self.over, self.at_cross = over, cross
            self.setCursor(Qt.CursorShape.PointingHandCursor if over >= 0 else Qt.CursorShape.ArrowCursor)
            self.viewport().update()

    def leaveEvent(self, ev):
        if self.over >= 0:
            self.over = -1
            self.pointed.emit(None)
            self.viewport().update()
        super().leaveEvent(ev)

    def mousePressEvent(self, ev):
        ev.accept()

    def mouseReleaseEvent(self, ev):
        at = self.indexAt(ev.position().toPoint())
        if ev.button() == Qt.MouseButton.LeftButton and at.isValid():
            r = self.rows[at.row()]
            (self.dropped if r[5] and ev.position().x() >= self.viewport().width() - 20 else self.picked).emit(r[3])


class Side(QWidget):
    """A heading with a count, a field to add names, and the names."""

    def __init__(self, view, title: str, words: str, on_text, on_node, most: int = 9, color: str = ""):
        super().__init__()
        self.title = title
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(3)
        self.head = QLabel(title)
        self.head.setStyleSheet(f"font-weight: 600; color: {color or T.TEXT_2};")
        lay.addWidget(self.head)
        self.edit = NameField(view, words, on_text, on_node)
        lay.addWidget(self.edit)
        self.list = NameList(most)
        lay.addWidget(self.list)

    def fill(self, rows: list, open_: bool = True):
        self.head.setText(f"{self.title} ({len(rows):,})" if rows else self.title)
        self.edit.setVisible(open_)
        self.list.fill(rows)
        self.setVisible(open_ or bool(rows))


# ------------------------------------------------------------------ the card

class Details(QFrame):
    """What is selected, what it is connected with, and what can be done with it."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.setObjectName("playCard")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)     # the page under it need not be drawn for it
        self.setFixedWidth(CARD)
        self._filling = False
        self.what = None
        self.listed = False                                 # every arrow without a number is named
        self.pages = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 12)
        lay.setSpacing(0)
        for key, make in (("node", self._node_page), ("many", self._many_page), ("link", self._link_page), ("links", self._links_page),
                          ("group", self._group_page), ("told", self._told_page)):
            w = QWidget()
            w.lay = QVBoxLayout(w)
            w.lay.setContentsMargins(0, 0, 0, 0)
            w.lay.setSpacing(6)
            make(w)
            w.hide()
            lay.addWidget(w)
            self.pages[key] = w
        self.hide()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), T.qc(T.PANEL))
        p.setPen(QPen(T.qc(T.BORDER_STRONG), 1))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))

    # ------------------------------------------------------------ the parts
    def _title(self, done, words="Name") -> QLineEdit:
        e = _Title()
        e.setProperty("role", "title")
        e.setPlaceholderText(words)
        e.editingFinished.connect(done)
        return e

    def _words(self, *pairs) -> QWidget:
        """Small commands in one line."""
        out = []
        for name, text, slot, tip in pairs:
            b = link(text, slot, tip)
            setattr(self, name, b)
            out += [b, 4]
        return row(*out, None, spacing=2)

    def _kinds(self) -> QComboBox:
        c = QComboBox()
        c.setMaxVisibleItems(24)
        c.setIconSize(QSize(4, 14))
        c.activated.connect(lambda _i, c=c: self._set_type(c))
        return c

    def _node_page(self, w):
        v = self.view
        self.name = self._title(self._rename)
        self.b_lock = tool("lock", "Lock its name, its type and what leads to it", lambda: self.view.lock_nodes(), size=15)
        w.lay.addWidget(row(self.name, self.b_lock, spacing=2))
        self.kind = self._kinds()
        w.lay.addWidget(self.kind)
        self.states = NameList(7)                           # while the real numbers show: click one to suppose it
        self.states.setToolTip("Click one to suppose that this is what somebody has. Everything else follows.")
        self.states.picked.connect(lambda key: self.view.set_state(*key))
        w.lay.addWidget(self.states)
        self.chance = QLabel()
        self.chance.setWordWrap(True)
        self.chance.setTextFormat(Qt.TextFormat.RichText)
        self.chance.setStyleSheet(f"color: {T.TEXT_2};")
        self.chance.linkActivated.connect(lambda _t: self.view.leave())
        w.lay.addWidget(self.chance)
        self.causes = Side(v, "Leads to it", "Add what leads to it", lambda t: self._write(t, "left"), lambda i: self._join(i, "left"))
        self.effects = Side(v, "It leads to", "Add what it leads to", lambda t: self._write(t, "right"), lambda i: self._join(i, "right"))
        for s in (self.causes, self.effects):
            s.list.picked.connect(self._open_row)
            s.list.dropped.connect(self._drop_row)
            s.list.pointed.connect(v.point_at)
            w.lay.addWidget(s)
        self.sides = QLabel()                               # it is a confounder itself
        self.sides.setWordWrap(True)
        self.sides.setStyleSheet(f"color: {T.INTERVENE}; padding-top: 6px;")
        w.lay.addWidget(self.sides)
        w.lay.addWidget(self._words(("b_isolate", "Isolate", lambda: self.view.isolate(), "Only this node and what it is connected with  (Ctrl+I)"),
                                    ("b_delete", "Delete", lambda: self.view.delete(), "Delete it with its arrows  (Del)")))

    def _many_page(self, w):
        v = self.view
        self.many = _head()
        w.lay.addWidget(self.many)
        self.many_kind = self._kinds()
        w.lay.addWidget(self.many_kind)
        self.many_right = NameField(v, "They all lead to…", lambda t: self._write(t, "right"), lambda i: self._join(i, "right"))
        self.many_left = NameField(v, "Leads to all of them…", lambda t: self._write(t, "left"), lambda i: self._join(i, "left"))
        w.lay.addWidget(self.many_left)
        w.lay.addWidget(self.many_right)
        w.lay.addWidget(self._words(("b_group", "Group", lambda: self.view.group(), "A frame around them  (Ctrl+G)"),
                                    ("b_lock_many", "Lock", lambda: self.view.lock_nodes(), "Lock their names, types and what leads to them"),
                                    ("b_delete_many", "Delete", lambda: self.view.delete(), "Delete them with their arrows  (Del)")))

    def _switch(self, slot) -> QWidget:
        """Known or suspected."""
        g = QButtonGroup(self)
        g.setExclusive(True)
        out = []
        for text, sure, tip in (("Known", True, "A drawn-through arrow. It counts when the real numbers come in."),
                                ("Suspected", False, "A dashed arrow. It is kept, and never counts in a calculation.")):
            b = tool("", tip)
            b.setText(text)
            b.setCheckable(True)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            b.setProperty("text-button", "true")
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _on=False, s=sure: slot(s))
            g.addButton(b, int(sure))
            out.append(b)
        w = row(*out, spacing=2)
        w.group, (w.known, w.maybe) = g, out
        return w

    def _link_page(self, w):
        v = self.view
        self.end_a, self.end_b = link("", lambda: self._go("a")), link("", lambda: self._go("b"))
        for b in (self.end_a, self.end_b):
            b.setStyleSheet(f"QPushButton {{ font-weight: 600; font-size: 10.5pt; color: {T.TEXT}; border: 0; padding: 0; text-align: left; "
                            f"background: transparent; }} QPushButton:hover {{ color: {T.ACCENT_DARK}; }}")
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.leads = QLabel()
        self.leads.setStyleSheet(f"color: {T.TEXT_3};")
        w.lay.addWidget(self.end_a)
        w.lay.addWidget(self.leads)
        w.lay.addWidget(self.end_b)
        self.link_switch = self._switch(lambda sure: self.view.set_sure(sure))
        w.lay.addWidget(self.link_switch)
        self.paper = link("", self._show_paper)
        self.paper.setStyleSheet(f"QPushButton {{ border: 0; color: {T.ACCENT_DARK}; padding: 2px 0; background: transparent; text-align: left; }}")
        w.lay.addWidget(self.paper)
        self.b_give = link("Give it one", lambda: self.view.leave(), "Opens the network at this arrow")
        w.lay.addWidget(self.b_give, 0, Qt.AlignmentFlag.AlignLeft)
        self.known = Side(v, "Known confounders", "Add a known confounder", lambda t: self._third(t, True), lambda i: self._third(i, True), 6,
                          T.INTERVENE)
        self.maybe = Side(v, "Suspected confounders", "Add a suspected confounder", lambda t: self._third(t, False),
                          lambda i: self._third(i, False), 6, T.INTERVENE)
        for s in (self.known, self.maybe):
            s.list.picked.connect(self._flip_third)
            s.list.dropped.connect(self._drop_third)
            w.lay.addWidget(s)
        self.known.head.setToolTip("A third thing that leads to both, so it can make them go together: a filled triangle")
        self.maybe.head.setToolTip("Perhaps a third thing leads to both: a dashed triangle")
        self.could = QLabel("Could be one")
        self.could.setStyleSheet(f"font-weight: 600; color: {T.TEXT_2};")
        self.could.setContentsMargins(0, 6, 0, 0)
        self.could.setToolTip("It leads to both already, or papers on this connection adjusted for it. Click to add it as suspected.")
        w.lay.addWidget(self.could)
        self.ideas = NameList(5)
        self.ideas.picked.connect(lambda key: self._third([key[1]], False))
        w.lay.addWidget(self.ideas)
        self.leg = QLabel()
        self.leg.setWordWrap(True)
        self.leg.setTextFormat(Qt.TextFormat.RichText)
        self.leg.linkActivated.connect(lambda t: self.view.field.select(links=[int(t)]))
        w.lay.addWidget(self.leg)
        w.lay.addWidget(self._words(("b_turn", "Turn around", lambda: self.view.turn(), "Let the arrow point the other way"),
                                    ("b_remove", "Remove", lambda: self.view.delete(), "Take the arrow away  (Del)")))

    def _links_page(self, w):
        self.links_head = _head()
        w.lay.addWidget(self.links_head)
        self.links_switch = self._switch(lambda sure: self.view.set_sure(sure))
        w.lay.addWidget(self.links_switch)
        self.link_list = NameList(14)
        self.link_list.picked.connect(self._open_row)
        self.link_list.pointed.connect(self.view.point_at)
        w.lay.addWidget(self.link_list)
        w.lay.addWidget(self._words(("b_remove_all", "Remove", lambda: self.view.delete(), "Take these arrows away  (Del)")))

    def _group_page(self, w):
        self.group_name = self._title(self._rename_group)
        w.lay.addWidget(self.group_name)
        self.group_count = QLabel()
        self.group_count.setStyleSheet(f"color: {T.TEXT_3};")
        w.lay.addWidget(self.group_count)
        w.lay.addWidget(self._words(("b_fold", "Fold", lambda: self.view.fold(), "One box for the whole group"),
                                    ("b_members", "Select its nodes", lambda: self.view.select_members(), ""),
                                    ("b_ungroup", "Ungroup", lambda: self.view.ungroup(), "Take the frame away and keep its nodes  (Ctrl+Shift+G)")))

    def _told_page(self, w):
        """Nothing is selected and the real numbers are in: what came of it."""
        self.told = _head()
        self.told.setWordWrap(True)
        w.lay.addWidget(self.told)
        self.told_line = QLabel()
        self.told_line.setWordWrap(True)
        self.told_line.linkActivated.connect(lambda _t: self._all_missing())
        w.lay.addWidget(self.told_line)
        self.missing = NameList(12)
        self.missing.picked.connect(self._open_row)
        self.missing.pointed.connect(self.view.point_at)
        w.lay.addWidget(self.missing)
        self.told_more = QLabel()
        self.told_more.setWordWrap(True)
        self.told_more.setStyleSheet(f"color: {T.TEXT_2};")
        w.lay.addWidget(self.told_more)
        w.lay.addWidget(self._words(("b_clear", "Clear what is set", lambda: self.view.clear_set(), "Take back everything that was set"),
                                    ("b_look", "Look again", lambda: self.view.bring(), "Look in the file with the papers again for what is missing"),
                                    ("b_net", "Open the network", lambda: self.view.leave(), "The network with everything in it")))

    # ------------------------------------------------------------ filling it
    def show_what(self):
        """Fill the card for what is selected now."""
        f, page = self.view.field, self.view.page
        typing = QApplication.focusWidget()
        typing = typing if typing is not None and self.isAncestorOf(typing) else None
        ids, links, g = f.selected(), f.sel_links, f.sel_group
        what = ("group" if g >= 0 else "link" if len(links) == 1 and not len(ids) else "links" if links else
                "node" if len(ids) == 1 else "many" if len(ids) else "told" if self.view.numbers else None)
        self._filling = True
        try:
            self.what = what
            for key, w in self.pages.items():
                w.setVisible(key == what)
            if what is not None:
                getattr(self, "_fill_" + what)(page, ids, links, g)
        finally:
            self._filling = False
        self.setVisible(what is not None and f.trio is None and f.mode != "move")
        self.fit()
        if typing is not None and not typing.isVisible():
            f.setFocus()                                    # the keys are about the page again

    def fit(self):
        """As high as it needs to be, and no higher than the page: long lists give way."""
        if self.what is None:
            return
        room = self.view.stage.height() - 24
        lists = {"node": [self.causes.list, self.effects.list], "link": [self.known.list, self.maybe.list, self.ideas],
                 "links": [self.link_list], "told": [self.missing]}.get(self.what, [])
        for x in lists:
            x.fit(max(4, len(x.rows)) if self.what in ("node", "links", "told") else 6)
        over = self._tall() - room
        for x in sorted(lists, key=lambda x: -x.height()):
            if over <= 0:
                break
            keep = max(3, x.height() // LINE - int(np.ceil(over / LINE)))
            was = x.height()
            x.fit(min(keep, len(x.rows)))
            over -= was - x.height()
        stage, at = self.view.stage, self.view.mapTo(self.view.window(), QPoint(0, 0))
        high = max(40, min(room, self._tall()))
        x, y = stage.x() + self._side(high), stage.y() + 12
        x, y = x - (at.x() + x) % 4, y - (at.y() + y) % 4       # whole pixels of the screen at 125, 150 and 175 %, too
        self.resize(CARD, high + -high % 4)
        self.move(x, y)

    def _side(self, high: int) -> int:
        """How far from the left the card stands: on the right side of the page, or on the left one when it would hide there
        what is selected, or the answer when nothing is. It stays where it is while somebody types in it."""
        f, wide = self.view.field, self.view.stage.width()
        right, left = wide - CARD - 12, 12
        focus = self.window().focusWidget()
        if self.isVisible() and focus is not None and self.isAncestorOf(focus):
            return left if self.x() - self.view.stage.x() < wide / 2 - CARD / 2 else right
        places = f.places() if self.what != "told" else f.ends()

        def hides(x):
            card = QRectF(x - 6, 6, CARD + 12, high + 12)
            return sum(r.width() * r.height() for r in (card.intersected(q) for q in places) if not r.isEmpty())
        return left if right > left + CARD and hides(left) < hides(right) else right

    def _tall(self) -> int:
        """How high everything in it is now, worked out from the inside to the outside."""
        for w in (self.causes, self.effects, self.known, self.maybe, *self.pages.values(), self):
            w.layout().activate()
        return self.layout().totalHeightForWidth(CARD) if self.layout().hasHeightForWidth() else self.layout().totalSizeHint().height()

    def _fill_kinds(self, box: QComboBox, now: str | None):
        page = self.view.page
        names = [t for t in MD.TYPES] + sorted(t for t in page.kinds if t and t not in MD.TYPES)
        key = (tuple(names), T.PANEL)
        if getattr(box, "key", None) != key:
            box.key = key
            box.clear()
            for t in names:
                box.addItem(swatch(t), t, t)
            box.addItem("No type", "")
            box.addItem("Another type…", None)
        box.setCurrentIndex(-1 if now is None else box.findData(now) if now else box.count() - 2)
        box.setPlaceholderText("Different types" if now is None else "")

    def _free(self, i: int) -> bool:
        return not self.view.page.locked_all and not bool(self.view.page.locked[i])

    def _rows(self, links: np.ndarray, end: str, away) -> list:
        """A row for each arrow: the node at its other end."""
        page = self.view.page
        ends = getattr(page, end)[links]
        note = self.view.link_note
        kinds = page.kinds + [""]
        out = [(page.names[i], kinds[k], note(ln), ("link", ln), sure, away(i) if callable(away) else away)
               for ln, i, k, sure in zip(links.tolist(), ends.tolist(), page.kind[ends].tolist(), page.sure[links].tolist())]
        out.sort(key=lambda r: r[0].casefold())
        return out

    def _fill_node(self, page, ids, _links, _g):
        i = int(ids[0])
        free = self._free(i)
        if not self.name.hasFocus() or self.name.of != i:
            self.name.setText(page.names[i])
            self.name.setCursorPosition(0)
        self.name.of = i
        self.name.setReadOnly(not free)
        self._fill_kinds(self.kind, page.type_of(i))
        self.kind.setEnabled(free)
        self.b_lock.setVisible(not page.locked_all)
        self.b_lock.setIcon(T.icon("lock", T.ACCENT if page.locked[i] else T.BORDER_STRONG, 15))
        self.b_lock.setToolTip("Unlock it" if page.locked[i] else "Lock its name, its type and what leads to it")
        self.states.fill([(name, None, chance + ("  ✓" if on else ""), (i, k), True, False, "Click to take it back" if on else "Click to suppose it")
                          for k, (name, chance, on) in enumerate(self.view.states(i))])
        text, give = self.view.chance_line(i)
        self.chance.setText(_plain(text).replace("\n", "<br>") + (f" <a href='net' style='color: {T.ACCENT_DARK}'>Give it one</a>" if give else ""))
        self.chance.setVisible(bool(text))
        self.causes.fill(self._rows(page.in_links(i), "a", free), free)
        self.effects.fill(self._rows(page.out_links(i), "b", self._free), not page.locked_all)
        mine = [t for t in page.trios if t["on"] and t["c"] == i] if len(page.trios) < 5000 else []
        self.sides.setText("\n".join(_confounds(page, mine)))
        self.sides.setVisible(bool(mine))
        focus = self.view.field.focus
        self.b_isolate.setText("Show everything" if focus is not None and focus.center == i else "Isolate")
        self.b_delete.setVisible(free)

    def _fill_many(self, page, ids, _links, _g):
        self.many.setText(plural(len(ids), "node"))
        kinds = np.unique(page.kind[ids])
        self._fill_kinds(self.many_kind, page.type_of(int(ids[0])) if len(kinds) == 1 else None)
        free = not page.locked_all
        for w in (self.many_kind, self.many_left, self.many_right, self.b_lock_many, self.b_delete_many):
            w.setVisible(free)
        self.b_lock_many.setText("Unlock" if bool(page.locked[ids].all()) else "Lock")

    def _fill_link(self, page, _ids, links, _g):
        ln = int(links[0])
        a, b = int(page.a[ln]), int(page.b[ln])
        free = self._free(b)
        for w, i in ((self.end_a, a), (self.end_b, b)):
            w.setText(page.names[i])
            w.setToolTip(page.names[i])
        self.leads.setText("leads to" if page.sure[ln] else "is suspected to lead to")
        (self.link_switch.known if page.sure[ln] else self.link_switch.maybe).setChecked(True)
        self.link_switch.setVisible(free)
        text, tip, give = self.view.paper_line(ln)
        self.paper.setText(folded(text, self.paper.fontMetrics(), CARD - 30))
        self.paper.setToolTip(tip)
        self.paper.setVisible(bool(text))
        self.b_give.setVisible(give)
        third = {True: [], False: []}
        for k in page.trios_of(a, b):
            t = page.trios[k]
            third[t["sure"]].append((page.names[t["c"]], page.type_of(t["c"]), "", ("trio", k), t["sure"], not page.locked_all))
        for side, sure in ((self.known, True), (self.maybe, False)):
            side.fill(sorted(third[sure], key=lambda r: r[0].casefold()), not page.locked_all)
        ideas = self.view.ideas(a, b) if not page.locked_all else []
        self.ideas.fill([(name, page.type_of(page.find(name)) if page.find(name) >= 0 else None, why, ("idea", name), True, False)
                         for name, why in ideas])
        self.could.setVisible(bool(ideas))
        legs = [t for t in page.trios if t["on"] and t["c"] == a and b in (t["a"], t["b"])] if len(page.trios) < 5000 else []
        parts = []
        for t in legs[:3]:
            x, y = t["a"], t["b"]
            at = max(page.link(x, y), page.link(y, x))
            words = f"{_plain(page.names[x])} and {_plain(page.names[y])}"
            parts.append(f"{_plain(page.names[a])} is a {'known' if t['sure'] else 'suspected'} confounder of "
                         + (f"<a href='{at}' style='color: {T.INTERVENE}'>{words}</a>" if at >= 0 else words))
        self.leg.setText("<br>".join(parts))
        self.leg.setVisible(bool(parts))
        self.b_turn.setVisible(free)
        self.b_remove.setVisible(free)

    def _fill_links(self, page, _ids, links, _g):
        ls = np.array(links, dtype=np.int64)
        self.links_head.setText(plural(len(ls), "arrow"))
        sure = page.sure[ls]
        g = self.links_switch.group
        g.setExclusive(False)
        self.links_switch.known.setChecked(bool(sure.all()))
        self.links_switch.maybe.setChecked(not sure.any())
        g.setExclusive(True)
        self.links_switch.setVisible(not page.locked_all)
        some = ls[:20000]
        kinds = page.kinds + [""]
        self.link_list.fill([(f"{page.names[a]} → {page.names[b]}", kinds[k], self.view.link_note(ln), ("link", ln), s, False)
                             for ln, a, b, k, s in zip(some.tolist(), page.a[some].tolist(), page.b[some].tolist(),
                                                       page.kind[page.a[some]].tolist(), page.sure[some].tolist())])
        self.b_remove_all.setVisible(not page.locked_all)

    def _fill_group(self, page, _ids, _links, g):
        t = page.groups[g]
        if not self.group_name.hasFocus() or self.group_name.of != g:
            self.group_name.setText(t["name"])
        self.group_name.of = g
        self.group_count.setText(plural(len(page.members(g)), "node"))
        self.b_fold.setText("Open" if t["folded"] else "Fold")
        self.b_fold.setToolTip("Show its nodes" if t["folded"] else "One box for the whole group")

    def _fill_told(self, _page, _ids, _links, _g):
        head, line, rows, more, any_set, again = self.view.report_lines()
        self.told.setText(head)
        if len(rows) > FEW:                                 # so many are listed when one asks for them
            line = re.sub(r"the other [\d,]+|None of the [\d,]+ arrows", lambda m: f"<a href='them' style='color: {T.ACCENT_DARK}'>{m.group()}</a>", line)
        self.told_line.setText(line)
        self.told_line.setVisible(bool(line))
        self.missing.fill(rows if self.listed or len(rows) <= FEW else [])
        self.told_more.setText(more)
        self.told_more.setVisible(bool(more))
        self.b_clear.setVisible(any_set)
        self.b_look.setVisible(again)

    def _all_missing(self):
        self.listed = not self.listed
        self.show_what()

    # ------------------------------------------------------------ what is done in it
    def _rename(self):
        if self._filling or self.name.isReadOnly():
            return
        page, i, text = self.view.page, self.name.of, " ".join(self.name.text().split())
        if i is None or i >= page.n or not page.alive[i]:
            return
        if text and text != page.names[i]:
            self.view.field.do(page.rename, i, text)
        if self.name.of == i:                               # as it is now, whether the new name went in or not
            self.name.setText(page.names[i])

    def _rename_group(self):
        page, g = self.view.page, self.group_name.of
        text = " ".join(self.group_name.text().split())
        if self._filling or g is None or g >= len(page.groups) or not page.groups[g]["on"]:
            return
        if text and text != page.groups[g]["name"]:
            self.view.field.do(page.rename_group, g, text)
        self.group_name.setText(page.groups[g]["name"])

    def _set_type(self, box: QComboBox):
        ids, name = self.view.field.selected(), box.currentData()
        if name is None:                                    # one of their own
            name = ask_text(self.view, "Another type", "Name of the type", "")
            name = " ".join((name or "").split())
            if not name:
                self.show_what()
                return
        if len(ids):
            self.view.set_type(ids, name)

    def _write(self, text: str, side: str) -> bool:
        return self.view.write_beside(text, side)

    def _join(self, i: int, side: str) -> bool:
        return self.view.join(i, side)

    def _third(self, what, sure: bool) -> bool:
        """A confounder of the selected arrow: a node, or names."""
        links = self.view.field.sel_links
        return self.view.add_third(what, links[0], sure) if len(links) == 1 else False

    def _open_row(self, key):
        what, k = key
        if what == "link":
            self.view.field.select(links=[k])
            self.view.show_link(k)
        elif what == "node" and self.view.field.focus is not None:
            self.view.field.set_focus(k)
        elif what == "node":
            self.view.field.select([k])
            self.view.field.show_nodes([k])

    def _drop_row(self, key):
        self.view.drop_link(key[1])

    def _flip_third(self, key):
        page, k = self.view.page, key[1]
        if not page.locked_all:
            t = page.trios[k]
            self.view.field.do(page.confound, t["c"], t["a"], t["b"], not t["sure"])

    def _drop_third(self, key):
        self.view.field.do(self.view.page.drop_trio, key[1])

    def _go(self, end: str):
        links = self.view.field.sel_links
        if links:
            self._open_row(("node", int(getattr(self.view.page, end)[links[0]])))

    def _show_paper(self):
        links = self.view.field.sel_links
        if links:
            self.view.show_papers(links[0])


class _Title(QLineEdit):
    """A name that is read like a heading and can be typed over."""
    of = None

    def event(self, ev):
        if ev.type() == QEvent.Type.ShortcutOverride and (ev.matches(QKeySequence.StandardKey.Undo) and not self.isUndoAvailable()
                                                          or ev.matches(QKeySequence.StandardKey.Redo) and not self.isRedoAvailable()):
            ev.ignore()
            return False
        return super().event(ev)

    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape):
            if ev.key() == Qt.Key.Key_Escape:
                self.undo_all()
            self.clearFocus()                               # which finishes the editing
            return
        super().keyPressEvent(ev)

    def undo_all(self):
        while self.isUndoAvailable():
            self.undo()


def _confounds(page, trios: list, most: int = 4) -> list:
    """What a node is a confounder of, in few lines: pairs that share a node go together."""
    out = []
    for sure, word in ((True, "Known"), (False, "Suspected")):
        left = [(t["a"], t["b"]) for t in trios if t["sure"] == sure]
        while left:
            count = {}
            for pair in left:
                for i in pair:
                    count[i] = count.get(i, 0) + 1
            hub = max(count, key=lambda i: (count[i], any(i == b for _a, b in left)))
            others = [page.names[a if b == hub else b] for a, b in left if hub in (a, b)]
            left = [pair for pair in left if hub not in pair]
            some = ", ".join(others[:5]) + (f" and {len(others) - 5} more" if len(others) > 5 else "")
            out.append(f"{word} confounder of {some} and {page.names[hub]}" if len(others) == 1 else f"{word} confounder of {page.names[hub]} and each of: {some}")
    return out[:most] + ([f"and {len(out) - most} more"] if len(out) > most else [])


def _head() -> QLabel:
    lab = QLabel()
    lab.setStyleSheet("font-weight: 600; font-size: 10.5pt;")
    return lab


def _plain(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

