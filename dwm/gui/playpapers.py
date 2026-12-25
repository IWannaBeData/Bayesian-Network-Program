"""The list beside the page of the Playground: the connections a file has papers on. A tick puts one on the page and takes it
off again; nothing goes there by itself. Below it stand the papers of the chosen connection, side by side, so that one sees
how far they agree, and which one gives the number when the real ones come in."""
from __future__ import annotations

import html
import math
import os

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QFrame, QLabel, QLineEdit, QListView, QScrollArea, QSplitter, QStyledItemDelegate, QVBoxLayout, QWidget

from ..core import bring as BR
from ..core import ranking as RK
from ..core.logic import norm
from . import theme as T
from .playcard import color_of, plural
from .widgets import ElidedLabel, button, column, link, row

LINE, HEADING = 24, 28
WIDE = 330


def stamp(path: str) -> tuple | None:
    """Tells whether a file was changed since it was read."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def facts(s) -> str:
    """What kind of study it is, how large, and what it adjusted for, in the words of the file: those may be a list ("age, sex") as
    well as a remark ("nothing", "differs per study"), and a size may be "2,310 adults"."""
    size = " ".join(s.n.split())
    held = " ".join(s.adjustment.split())
    return " · ".join(t for t in (s.study_type.strip(), size if any(c.isalpha() for c in size) or not size else f"N = {size}",
                                  f"adjusted for: {held}" if held else "") if t)


def about(s) -> str:
    """Under the pointer: whom it looked at, what it compared, the small line in full and its own words. Rich text, because only
    that wraps."""
    quote, against = " ".join(s.quote.split()), s.comparator.strip()
    lines = (s.population.strip(), f"Compared with: {against}" if against else "", facts(s),
             f"“{quote[:400]}{'…' if len(quote) > 400 else ''}”" if quote else "", "Click to see everything about it")
    return f"<qt>{'<br>'.join(html.escape(t) for t in lines if t)}</qt>"


class _Offers(QAbstractListModel):
    """Rows: ("head", text, offers) or ("offer", words, offer)."""

    def __init__(self):
        super().__init__()
        self.rows = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and index.row() < len(self.rows):
            what, words, x = self.rows[index.row()]
            if role == Qt.ItemDataRole.DisplayRole:
                return words
            if role == Qt.ItemDataRole.ToolTipRole and what == "offer":
                return f"{x.a} → {x.b}\n{plural(x.papers, 'paper')}, {x.numbers:,} with a number an arrow can take" + (f"\n{x.line}" if x.line else "")
        return None

    def fill(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class _Paint(QStyledItemDelegate):
    def sizeHint(self, _option, index):
        return QSize(80, HEADING if index.model().rows[index.row()][0] == "head" else LINE)

    def paint(self, p, option, index):
        lst = self.parent()
        what, words, x = index.model().rows[index.row()]
        r = QRect(option.rect)
        state = lst.owner.ticked(x) if what == "offer" else lst.owner.all_ticked(x)
        here = what == "offer" and x is lst.owner.chosen
        if here or index.row() == lst.over:
            p.fillRect(r, T.qc(T.ACCENT_SOFT if here else T.ROW_HOVER))
        self._box(p, QRect(r.x() + 7, r.center().y() - 6, 13, 13), state)
        left = r.x() + 28
        right = r.right() - 8
        if what == "head":
            p.setFont(T.font(8.5, True))
            p.setPen(T.qc(T.TEXT_2))
            p.drawText(QRect(left, r.y(), right - left, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       QFontMetrics(p.font()).elidedText(words, Qt.TextElideMode.ElideRight, right - left))
            return
        p.fillRect(QRect(left, r.y() + 5, 3, r.height() - 10), color_of(x.type))
        left += 9
        p.setFont(T.font(9))
        fm = QFontMetrics(p.font())
        count = f"{x.papers:,}"
        w = fm.horizontalAdvance(count) + 6
        p.setPen(T.qc(T.TEXT_3))
        p.drawText(QRect(right - w, r.y(), w, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, count)
        p.setPen(T.qc(T.TEXT))
        p.drawText(QRect(left, r.y(), right - w - left, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(words, Qt.TextElideMode.ElideRight, right - w - left))

    @staticmethod
    def _box(p, r: QRect, state):
        """state: True, False, or None for some of them."""
        p.save()
        p.setPen(QPen(T.qc(T.ACCENT_DARK if state else T.BORDER_STRONG), 1))
        p.setBrush(T.qc(T.ACCENT if state else T.PANEL))
        p.drawRect(r.adjusted(0, 0, -1, -1))
        if state:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(T.qc(T.ON_ACCENT), 1.8))
            x, y = r.x(), r.y()
            p.drawLine(x + 3, y + 6, x + 5, y + 9)
            p.drawLine(x + 5, y + 9, x + 10, y + 3)
        elif state is None:
            p.fillRect(r.adjusted(3, 5, -3, -5), T.qc(T.ACCENT))
        p.restore()


class OfferList(QListView):
    def __init__(self, owner):
        super().__init__()
        self.owner, self.over = owner, -1
        self.setObjectName("playOffers")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSelectionMode(QListView.SelectionMode.NoSelection)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.model_ = _Offers()
        self.setModel(self.model_)
        self.setItemDelegate(_Paint(self))

    def mouseMoveEvent(self, ev):
        at = self.indexAt(ev.position().toPoint())
        over = at.row() if at.isValid() else -1
        if over != self.over:
            self.over = over
            self.setCursor(Qt.CursorShape.PointingHandCursor if over >= 0 else Qt.CursorShape.ArrowCursor)
            self.viewport().update()

    def leaveEvent(self, ev):
        self.over = -1
        self.viewport().update()
        super().leaveEvent(ev)

    def mousePressEvent(self, ev):
        ev.accept()

    def mouseDoubleClickEvent(self, ev):
        ev.accept()

    def mouseReleaseEvent(self, ev):
        at = self.indexAt(ev.position().toPoint())
        if ev.button() != Qt.MouseButton.LeftButton or not at.isValid():
            return
        what, _words, x = self.model_.rows[at.row()]
        if what == "head":
            if ev.position().x() <= 28:
                self.owner.tick_all(x)
        elif ev.position().x() <= 26:
            self.owner.tick(x)
        else:
            self.owner.choose(x, True)


class Studies(QWidget):
    """The papers of one connection, one under the other on a common scale: a dot for the number, a line for its 95% interval,
    and an upright line at 1, where nothing changes."""
    TALL = 60

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.papers, self.over, self.at_mark = [], -1, False
        self.setMouseTracking(True)

    def fill(self, papers: list):
        """papers: [Source], the most important first"""
        self.papers = papers
        self.over = -1
        low, high = 0.8, 1.25
        for s in papers:
            if BR.usable(s):
                v = [x for x in s.number() if x and x > 0]
                low, high = min(low, *v), max(high, *v)
        self.span = math.log(max(low, 0.02)) - 0.05, math.log(min(high, 50.0)) + 0.05
        self.setFixedHeight(max(1, self.TALL * len(papers)))
        self.update()

    def _x(self, v: float, left: float, wide: float) -> float:
        a, b = self.span
        return left + wide * min(1.0, max(0.0, (math.log(max(v, 1e-6)) - a) / (b - a)))

    def paintEvent(self, ev):
        p = QPainter(self)
        used = self.owner.used_paper()
        left, wide = 32.0, self.width() - 32.0 - 12.0
        for k, s in enumerate(self.papers):
            y = k * self.TALL
            if y > ev.rect().bottom() or y + self.TALL < ev.rect().top():
                continue
            if k == self.over:
                p.fillRect(0, y, self.width(), self.TALL, T.qc(T.ROW_HOVER))
            ok = BR.usable(s)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            if ok:                                          # which one gives the number
                on = s is used
                p.setPen(QPen(T.qc(T.ACCENT if on or k == self.over and self.at_mark else T.BORDER_STRONG), 1.4))
                p.setBrush(T.qc(T.PANEL))
                p.drawEllipse(QRectF(10, y + 9, 12, 12))
                if on:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(T.qc(T.ACCENT))
                    p.drawEllipse(QRectF(13, y + 12, 6, 6))
            p.setFont(T.font(9, True))
            fm = QFontMetrics(p.font())
            number = s.short() or "no number"
            w = min(fm.horizontalAdvance(number) + 2, int(wide * 0.62))
            p.setPen(T.qc(T.TEXT if ok else T.TEXT_3))
            p.drawText(QRectF(left + wide - w, y + 5, w, 20), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       fm.elidedText(number, Qt.TextElideMode.ElideRight, w))
            p.setFont(T.font(9))
            fm = QFontMetrics(p.font())
            p.setPen(T.qc(T.TEXT))
            p.drawText(QRectF(left, y + 5, wide - w - 8, 20), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm.elidedText(s.label(), Qt.TextElideMode.ElideRight, int(wide - w - 8)))
            if ok:
                one = self._x(1.0, left, wide)
                p.setPen(QPen(T.qc(T.BORDER_STRONG), 1))
                p.drawLine(int(one), y + 25, int(one), y + 38)
                v, lo, hi = s.number()
                p.setPen(QPen(T.qc(T.ACCENT_DARK if s is used else T.TEXT_2), 1.6))
                if lo and hi and 0 < lo <= hi:
                    p.drawLine(int(self._x(lo, left, wide)), y + 32, int(self._x(hi, left, wide)), y + 32)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.qc(T.ACCENT_DARK if s is used else T.TEXT_2))
                p.drawEllipse(QRectF(self._x(v, left, wide) - 3.5, y + 28.5, 7, 7))
            else:                                           # there is no dot, and in its place stands why
                p.setFont(T.font(8.5))
                p.setPen(T.qc(T.TEXT_2))
                p.drawText(QRectF(left, y + 22, wide, 18), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                           QFontMetrics(p.font()).elidedText("Cannot be used: " + BR.why_not(s), Qt.TextElideMode.ElideRight, int(wide)))
            p.setFont(T.font(8.5))
            fm = QFontMetrics(p.font())
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(QRectF(left, y + 38, wide, 18), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm.elidedText(facts(s), Qt.TextElideMode.ElideRight, int(wide)))
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            p.setPen(QPen(T.qc(T.BORDER), 1))
            p.drawLine(int(left), y + self.TALL - 1, self.width() - 12, y + self.TALL - 1)

    def _at(self, pos) -> int:
        k = int(pos.y() // self.TALL)
        return k if 0 <= k < len(self.papers) and pos.y() >= 0 else -1

    def mouseMoveEvent(self, ev):
        k = self._at(ev.position())
        mark = k >= 0 and ev.position().x() < 28 and BR.usable(self.papers[k])
        if (k, mark) != (self.over, self.at_mark):
            self.over, self.at_mark = k, mark
            self.setCursor(Qt.CursorShape.PointingHandCursor if k >= 0 else Qt.CursorShape.ArrowCursor)
            s = self.papers[k] if k >= 0 else None
            self.setToolTip("" if s is None else "Use the number of this paper" if mark else about(s))
            self.update()

    def leaveEvent(self, ev):
        self.over = -1
        self.update()
        super().leaveEvent(ev)

    def mouseReleaseEvent(self, ev):
        k = self._at(ev.position())
        if k < 0 or ev.button() != Qt.MouseButton.LeftButton:
            return
        s = self.papers[k]
        if ev.position().x() < 28 and BR.usable(s):
            self.owner.use_paper(s)
        else:
            self.owner.open_paper(s)


class PaperList(QFrame):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.net, self.path = None, ""
        self.offers, self.by_pair, self.chosen = [], {}, None
        self._state = (None, {})
        self.setObjectName("playPapers")
        self.setStyleSheet(f"#playPapers {{ background: {T.PANEL}; border-right: 1px solid {T.BORDER}; }}")
        self.setFixedWidth(WIDE)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 1, 0)                  # the line on the right
        lay.setSpacing(0)
        self.file = ElidedLabel("")
        self.file.setStyleSheet("font-weight: 600;")
        self.b_change = link("Another file…", self.ask_file, "A workbook or a network with papers on its connections")
        lay.addWidget(row(self.file, self.b_change, margins=(10, 7, 6, 4)))
        lay.itemAt(0).widget().layout().setStretch(0, 1)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find a connection")
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(self.fill)
        lay.addWidget(row(self.find, margins=(10, 0, 10, 6)))
        self.list = OfferList(self)
        self.studies = Studies(self)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("playStudies")
        inner.setStyleSheet(f"#playStudies {{ background: {T.PANEL}; }}")
        il = QVBoxLayout(inner)
        il.setContentsMargins(0, 0, 0, 0)
        il.addWidget(self.studies)
        il.addStretch(1)
        area.setWidget(inner)
        area.setFrameShape(QFrame.Shape.NoFrame)
        self.title = QLabel()
        self.title.setWordWrap(True)
        self.title.setStyleSheet("font-weight: 600;")
        self.about = QLabel()
        self.about.setWordWrap(True)
        self.about.setStyleSheet(f"color: {T.TEXT_2};")
        self.lower = column(row(column(self.title, self.about, spacing=2), margins=(10, 8, 10, 6)), area, spacing=0)
        self.lower.layout().setStretch(1, 1)
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.split.addWidget(self.list)
        self.split.addWidget(self.lower)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        self.split.setChildrenCollapsible(False)
        lay.addWidget(self.split, 1)
        self.start = column(None, QLabel("Pick connections from a file of papers"), 4,
                            row(None, button("Open a file…", self.ask_file, primary=True), None), None, margins=(16, 0, 16, 0))
        self.start.layout().itemAt(1).widget().setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.start.layout().itemAt(1).widget().setWordWrap(True)
        lay.addWidget(self.start, 1)
        self.lower.hide()
        self.refresh()
        self.hide()

    # ------------------------------------------------------------ the file
    def ask_file(self):
        path = self.view.ask_file("Open a file with papers")
        if path:
            self.view.load_papers(path)

    def use(self, net, path: str = ""):
        """Show what this network has papers on; None: nothing."""
        self.net, self.path, self.stamp = net, path, stamp(path)
        self.offers = BR.offers(net) if net is not None else []
        self.by_pair = {(norm(o.a), norm(o.b)): o for o in self.offers}
        self.choose(None)
        self.refresh()

    def refresh(self):
        some = bool(self.offers)
        name = os.path.splitext(os.path.basename(self.path))[0] if self.path else self.net.name if self.net is not None else ""
        self.file.setFullText(name or "Papers")
        for w in (self.find, self.split, self.b_change):
            (w.parentWidget() if w is self.find else w).setVisible(some)
        self.start.setVisible(not some)
        self.fill()

    def fill(self, *_):
        words = norm(self.find.text()).split()
        one_end = len({norm(o.b) for o in self.offers}) == 1
        rows, last = [], None
        for o in self.offers:
            key = norm(f"{o.a} {o.b} {o.kind} {o.type}")
            if not all(w in key for w in words):
                continue
            head = " · ".join(t for t in (o.kind, o.type or "No type") if t)
            if head != last:
                last = head
                rows.append(("head", head, []))
                at = rows[-1][2]
            at.append(o)
            rows.append(("offer", o.a if one_end else f"{o.a} → {o.b}", o))
        self.list.model_.fill(rows)
        self.list.over = -1
        self.changed()

    # ------------------------------------------------------------ what is on the page
    def changed(self):
        """The page changed: look again which connections are on it."""
        self._state = (None, {})
        self.list.viewport().update()
        self.studies.update()

    def link_of(self, o) -> int:
        page = self.view.page
        if self._state[0] != page.rev:
            self._state = (page.rev, {})
        got = self._state[1].get(id(o))
        if got is None:
            a, b = page.find(o.a), page.find(o.b)
            got = self._state[1][id(o)] = page.link(a, b) if a >= 0 and b >= 0 else -1
        return got

    def ticked(self, o) -> bool:
        return self.link_of(o) >= 0

    def all_ticked(self, offers):
        on = sum(1 for o in offers if self.ticked(o))
        return True if on == len(offers) else None if on else False

    def tick(self, o):
        if self.ticked(o):
            self.view.drop_offers([o])
        else:
            self.view.add_offers([o])
        self.choose(o)

    def tick_all(self, offers):
        if self.all_ticked(offers):
            self.view.drop_offers(offers)
        else:
            self.view.add_offers([o for o in offers if not self.ticked(o)])

    # ------------------------------------------------------------ the papers of one of them
    def choose(self, o, show: bool = False):
        self.chosen = o
        self.lower.setVisible(o is not None)
        if o is not None:
            arc = self.net.arcs.get(o.where)
            papers = RK.ranked(arc.sources, self.net) if arc is not None else []
            self.title.setText(f"{o.a} → {o.b}")
            self.about.setText(o.line)
            self.about.setVisible(bool(o.line))
            self.studies.fill(papers)
            if show and self.link_of(o) >= 0:
                self.view.go_link(self.link_of(o))
        self.list.viewport().update()

    def offer_of(self, ln: int):
        """What the file has on an arrow of the page, or None."""
        page = self.view.page
        return self.by_pair.get((norm(page.names[int(page.a[ln])]), norm(page.names[int(page.b[ln])])))

    def follow(self, ln: int):
        """An arrow was selected on the page: show its papers."""
        o = self.offer_of(ln)
        if o is not None and o is not self.chosen:
            self.choose(o)
            for k, r in enumerate(self.list.model_.rows):
                if r[2] is o:
                    self.list.scrollTo(self.list.model_.index(k))
                    break

    def used_paper(self, o=None):
        """The paper that gives the number of a connection: the one that was picked, else the first with a usable number."""
        o = o or self.chosen
        arc = self.net.arcs.get(o.where) if o is not None and self.net is not None else None
        if arc is None:
            return None
        key = self.view.picks().get((norm(o.a), norm(o.b)))
        papers = RK.ranked(arc.sources, self.net)
        mine = next((s for s in papers if BR.paper_key(s) == key), None) if key else None
        return mine or next((s for s in papers if s.used and BR.usable(s)), None) or next((s for s in papers if BR.usable(s)), None)

    def use_paper(self, s):
        self.view.pick(self.chosen, BR.paper_key(s))
        self.studies.update()

    def open_paper(self, s):
        self.view.open_paper(s, self.net, self.net.arcs.get(self.chosen.where) if self.chosen is not None else None,
                             f"{self.chosen.a} → {self.chosen.b}" if self.chosen is not None else "")
