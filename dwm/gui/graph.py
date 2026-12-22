"""The graph window of an equation: its curve, and a small table of data points with error bars that can be typed,
pasted or dragged, with a line fitted through them."""
from __future__ import annotations

import bisect
import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (QAbstractItemDelegate, QAbstractItemView, QComboBox, QDialog, QFrame, QHBoxLayout, QHeaderView,
                               QLabel, QMenu, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import analysis as A
from ..core import definitions as D
from ..core import fitdata as F
from ..core import onepaper
from ..core.model import CHANCE, DEF_EXPR, ModelError
from . import theme as T
from .charts import ChartWidget, _ticks, pct, tick_pct
from .widgets import HelpButton, beep, button, fmt, heading, hint, link, row

FIT = T.SERIES[1]


def value_text(v, chance: bool) -> str:
    if v is None:
        return ""
    return fmt(v * 100, 4) + "%" if chance else fmt(v, 5)


class DataChart(ChartWidget):
    """An equation's curve with data points over it, drawn like a figure on paper. Points and the ends of their error
    bars can be dragged; a double-click on an empty spot adds a point."""
    picked = Signal(int)                    # a point was pressed
    moved = Signal(int, str, float, float)  # point, "y" (the point itself), "lo" or "hi", new x, new y; while dragging
    dropped = Signal(int)
    added = Signal(float, float)
    pointed = Signal(object)                # x under the mouse, or None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.chance = True
        self.xlabel = self.ylabel = ""
        self.curve = None                   # (xs, ys) of the equation
        self.dots = []                      # (x, y) of the equation, one per state, where it has no curve
        self.here = None                    # (x, y) of the value this parent is set to now
        self.names = None                   # [(x, name)] where X stands for named states
        self.points = []
        self.fit = None
        self.sel = -1
        self.view = None                    # x low, x high, y low, y high
        self.hold = None                    # what is being dragged: (point, part)
        self.over = None
        self.setMinimumSize(380, 300)
        self.setAccessibleName("Graph")

    def sizeHint(self):
        return QSize(560, 440)

    # ---- scales
    def frame_all(self):
        """Choose the axes so that everything shows."""
        xs, ys = [], []
        if self.curve:
            xs += self.curve[0]
            ys += [y for y in self.curve[1] if y == y]
        for x, y in self.dots:
            xs.append(x)
            ys.append(y)
        if self.names:
            xs += [x for x, _n in self.names]
        for p in self.points:
            if F.drawable(p, self.chance):
                xs.append(p["x"])
                ys.append(p["y"])
                if F.has_bar(p, self.chance):
                    ys += [p["lo"], p["hi"]]
        ys = [y for y in ys if y == y]
        xa, xb = (min(xs), max(xs)) if xs else (0.0, 1.0)
        ya, yb = (min(ys), max(ys)) if ys else (0.0, 1.0)
        pad = (xb - xa) * (0.25 if self.names else 0.04) or max(1.0, abs(xa) * 0.1)
        xa, xb = xa - pad, xb + pad
        if self.chance:
            ya, yb = 0.0, 1.0 if yb > 0.6 else max(yb * 1.15, 0.02)
        else:
            pad = (yb - ya) * 0.08 or max(1.0, abs(yb) * 0.1)
            ya, yb = ya - pad, yb + pad
        self.view = (xa, xb, ya, yb)

    def plot(self, r=None) -> QRectF:
        r = r or QRectF(self.rect()).adjusted(10, 8, -10, -8)
        return QRectF(r.left() + 58, r.top() + 26, max(20.0, r.width() - 72), max(20.0, r.height() - 72))

    def to_px(self, x, y, q=None) -> QPointF:
        q = q or self.plot()
        xa, xb, ya, yb = self.view
        far = 1e5                           # a point far outside stays a number the painter can take
        px = q.left() + (x - xa) / (xb - xa) * q.width()
        py = q.bottom() - (y - ya) / (yb - ya) * q.height()
        return QPointF(max(-far, min(far, px)), max(-far, min(far, py)))

    def to_value(self, pos):
        q = self.plot()
        xa, xb, ya, yb = self.view
        x = xa + (pos.x() - q.left()) / q.width() * (xb - xa)
        y = ya + (q.bottom() - pos.y()) / q.height() * (yb - ya)
        return x, y

    def rounded(self, x, y):
        """A dragged value without digits finer than the picture shows."""
        def r(v, a, b):
            step = 10 ** math.floor(math.log10((b - a) / 200))
            return round(round(v / step) * step, 12)
        xa, xb, ya, yb = self.view
        x, y = r(x, xa, xb), r(y, ya, yb)
        if self.names:
            x = min((v for v, _n in self.names), key=lambda v: abs(v - x))
        return x, (min(1.0, max(0.0, y)) if self.chance else y)

    # ---- painting
    def paint(self, p, r):
        if self.view is None:
            self.frame_all()
        p.setFont(T.font(9))
        fm = p.fontMetrics()
        q = self.plot(r)
        xa, xb, ya, yb = self.view
        px = lambda x, y: self.to_px(x, y, q)
        ink = QPen(T.qc(T.TEXT_2), 1.2)
        p.setPen(ink)
        p.drawLine(q.bottomLeft(), q.bottomRight())
        p.drawLine(q.topLeft(), q.bottomLeft())
        left = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        for t in _ticks(ya, yb, 5):
            y = px(xa, t).y()
            p.setPen(ink)
            p.drawLine(QPointF(q.left() - 4, y), QPointF(q.left(), y))
            p.setPen(T.qc(T.TEXT_2))
            p.drawText(QRectF(r.left(), y - 8, 51, 16), left, tick_pct(t) if self.chance else fmt(t, 4))
        marks = self.names or [(t, fmt(t, 5)) for t in _ticks(xa, xb, max(2, int(q.width() // 90)))]
        for t, name in marks:
            x = px(t, ya).x()
            p.setPen(ink)
            p.drawLine(QPointF(x, q.bottom()), QPointF(x, q.bottom() + 4))
            w = q.width() / len(marks) if self.names else 86
            p.setPen(T.qc(T.TEXT_2))
            p.drawText(QRectF(x - w / 2, q.bottom() + 6, w, 15), Qt.AlignmentFlag.AlignCenter,
                       fm.elidedText(name, Qt.TextElideMode.ElideRight, int(w)))
        p.setPen(T.qc(T.TEXT))
        p.drawText(QRectF(q.left(), q.bottom() + 24, q.width(), 16), Qt.AlignmentFlag.AlignCenter,
                   fm.elidedText(self.xlabel, Qt.TextElideMode.ElideRight, int(q.width())))
        self._key(p, fm, q, r)
        p.save()
        p.setClipRect(q.adjusted(-1, -7, 7, 7))
        fitted = self.fit if self.fit and self.fit.get("ok") else None
        if fitted:
            xs = [xa + (xb - xa) * i / 120 for i in range(121)]
            ys, lo, hi = fitted["at"](xs)
            if lo is not None:
                band = QPainterPath(px(xs[0], float(lo[0])))
                for x, v in list(zip(xs, lo))[1:]:
                    band.lineTo(px(x, float(v)))
                for x, v in reversed(list(zip(xs, hi))):
                    band.lineTo(px(x, float(v)))
                p.fillPath(band, T.qc(FIT, 34))
            self._line(p, px, xs, ys, QPen(T.qc(FIT), 1.8, Qt.PenStyle.DashLine))
        if self.curve:
            self._line(p, px, *self.curve, QPen(T.qc(T.ACCENT), 2.0))
        p.setPen(QPen(T.qc(T.ACCENT), 1.6))
        p.setBrush(T.qc(T.ACCENT_SOFT))
        for x, y in self.dots:
            c = px(x, y)
            p.drawRect(QRectF(c.x() - 4, c.y() - 4, 8, 8))
        if self.here:
            c = px(*self.here)
            p.setPen(QPen(T.qc(T.EVIDENCE), 1.4))
            p.setBrush(T.qc(T.SET_BAR))
            p.drawPolygon([QPointF(c.x(), c.y() - 6), QPointF(c.x() + 6, c.y()), QPointF(c.x(), c.y() + 6), QPointF(c.x() - 6, c.y())])
        if self.over is not None and not self.hold and xa <= self.over <= xb:
            p.setPen(QPen(T.qc(T.TEXT_3, 120), 1, Qt.PenStyle.DotLine))
            x = px(self.over, ya).x()
            p.drawLine(QPointF(x, q.top()), QPointF(x, q.bottom()))
        for i, pt in enumerate(self.points):
            if not F.drawable(pt, self.chance):
                continue
            c = px(pt["x"], pt["y"])
            col = T.qc(T.ACCENT_DARK if i == self.sel else T.TEXT)
            if F.has_bar(pt, self.chance):
                a, b = px(pt["x"], pt["lo"]), px(pt["x"], pt["hi"])
                p.setPen(QPen(col, 1.3))
                p.drawLine(a, b)
                for e in (a, b):
                    p.drawLine(QPointF(e.x() - 4, e.y()), QPointF(e.x() + 4, e.y()))
            p.setPen(QPen(col, 1.3))
            p.setBrush(T.qc(T.PANEL) if pt.get("from") == "equation" else col)
            p.drawEllipse(c, 4, 4)
            if i == self.sel:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(T.qc(T.ACCENT), 1.4))
                p.drawEllipse(c, 7.5, 7.5)
        p.restore()
        if not self.curve and not self.dots and not any(F.drawable(pt, self.chance) for pt in self.points):
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(q, Qt.AlignmentFlag.AlignCenter, "Nothing to draw yet")

    @staticmethod
    def _line(p, px, xs, ys, pen):
        path, on = QPainterPath(), False
        for x, y in zip(xs, ys):
            if y != y:
                on = False
                continue
            c = px(x, float(y))
            path.lineTo(c) if on else path.moveTo(c)
            on = True
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    def _key(self, p, fm, q, r):
        """What is on the Y axis, and which line is which."""
        parts = []
        if self.curve or self.dots:
            parts.append(("Equation", "line" if self.curve else "square"))
        if self.here:
            parts.append(("Set now", "set"))
        kinds = {pt.get("from") == "equation" for pt in self.points if F.drawable(pt, self.chance)}
        if False in kinds:
            parts.append(("Your points", "dot"))
        if True in kinds:
            parts.append(("Read off the equation", "ring"))
        if self.fit and self.fit.get("ok"):
            parts.append(("Your line", "dash"))
        x = r.right()
        for text, kind in reversed(parts):
            w = fm.horizontalAdvance(text) + 2
            x -= w
            p.setPen(T.qc(T.TEXT_2))
            p.drawText(QRectF(x, r.top(), w, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
            x -= 24
            y = r.top() + 8
            if kind in ("line", "dash"):
                p.setPen(QPen(T.qc(T.ACCENT if kind == "line" else FIT), 2, Qt.PenStyle.SolidLine if kind == "line" else Qt.PenStyle.DashLine))
                p.drawLine(QPointF(x, y), QPointF(x + 19, y))
            elif kind == "square":
                p.setPen(QPen(T.qc(T.ACCENT), 1.6))
                p.setBrush(T.qc(T.ACCENT_SOFT))
                p.drawRect(QRectF(x + 8, y - 4, 8, 8))
            elif kind == "set":
                p.setPen(QPen(T.qc(T.EVIDENCE), 1.4))
                p.setBrush(T.qc(T.SET_BAR))
                p.drawPolygon([QPointF(x + 13, y - 5), QPointF(x + 18, y), QPointF(x + 13, y + 5), QPointF(x + 8, y)])
            else:
                p.setPen(QPen(T.qc(T.TEXT), 1.3))
                p.setBrush(T.qc(T.TEXT) if kind == "dot" else T.qc(T.PANEL))
                p.drawEllipse(QPointF(x + 13, y), 4, 4)
            x -= 14
        room = x - r.left()
        if room > 40:
            p.setPen(T.qc(T.TEXT))
            p.drawText(QRectF(r.left(), r.top(), room, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(self.ylabel, Qt.TextElideMode.ElideRight, int(room)))

    # ---- the mouse
    def under(self, pos):
        """(point, part) under the mouse: a point before the ends of the bars, the nearest first."""
        best = None
        if self.view is None:
            return None
        q = self.plot()
        for i, pt in enumerate(self.points):
            if not F.drawable(pt, self.chance):
                continue
            parts = [("y", pt["y"], 9.0)]
            if F.has_bar(pt, self.chance):
                parts += [("lo", pt["lo"], 6.0), ("hi", pt["hi"], 6.0)]
            for part, y, reach in parts:
                c = self.to_px(pt["x"], y, q)
                d = math.hypot(c.x() - pos.x(), c.y() - pos.y())
                if d <= reach and (best is None or (part != "y", d) < best[0]):
                    best = ((part != "y", d), (i, part))
        return best[1] if best else None

    def mousePressEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        hit = self.under(ev.position())
        if hit:
            self.hold, self._from, self._went = hit, ev.position(), False
            self.sel = hit[0]
            self.picked.emit(hit[0])
        self.update()

    def mouseMoveEvent(self, ev):
        if self.hold and not ev.buttons() & Qt.MouseButton.LeftButton:
            self.let_go()                   # the release went to another window
        if self.hold:
            if not self._went and (ev.position() - self._from).manhattanLength() < 4:
                return
            self._went = True
            self.over = None                # the guide line comes back with the next move of the mouse
            i, part = self.hold
            q = self.plot()
            pos = QPointF(min(max(ev.position().x(), q.left()), q.right()), min(max(ev.position().y(), q.top()), q.bottom()))
            self.moved.emit(i, part, *self.rounded(*self.to_value(pos)))
            return
        hit = self.under(ev.position())
        self.setCursor(Qt.CursorShape.SizeVerCursor if hit and hit[1] != "y" else
                       Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
        inside = self.view is not None and self.plot().contains(ev.position())
        self.over = self.to_value(ev.position())[0] if inside else None
        if hit:
            self.over = self.points[hit[0]]["x"]
        elif inside and self.names:
            self.over = self.rounded(self.over, 0.0)[0]
        self.pointed.emit(self.over)
        self.update()

    def let_go(self):
        hold, self.hold = self.hold, None
        if hold and self._went:
            self.dropped.emit(hold[0])
        self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self.let_go()

    def leaveEvent(self, ev):
        self.over = None
        self.pointed.emit(None)
        self.update()

    def mouseDoubleClickEvent(self, ev):
        ev.accept()
        if ev.button() != Qt.MouseButton.LeftButton or self.view is None:
            return
        if self.under(ev.position()) is None and self.plot().contains(ev.position()):
            self.added.emit(*self.rounded(*self.to_value(ev.position())))


class PointTable(QTableWidget):
    """A few columns of numbers that behave as in a spreadsheet: type, Enter goes down, copy, paste, Delete."""
    wiped = Signal(list)                    # cells to empty
    pasted = Signal(str)

    def __init__(self, parent=None):
        super().__init__(0, 4, parent)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ContiguousSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.AnyKeyPressed
                             | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.horizontalHeader().setHighlightSections(False)
        self.verticalHeader().setDefaultSectionSize(24)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.setMinimumHeight(150)
        self.setAccessibleName("Data points")

    def closeEditor(self, editor, how):
        down = how == QAbstractItemDelegate.EndEditHint.SubmitModelCache
        super().closeEditor(editor, QAbstractItemDelegate.EndEditHint.NoHint if down else how)
        if down:
            self.step_down()

    def step_down(self):
        r, c = self.currentRow(), max(0, self.currentColumn())
        if r + 1 < self.rowCount():
            self.setCurrentCell(r + 1, c)

    def cells(self):
        return sorted({(i.row(), i.column()) for i in self.selectedIndexes()})

    def keyPressEvent(self, ev):
        if self.state() == QAbstractItemView.State.EditingState:
            super().keyPressEvent(ev)       # the open cell passes its Enter on; closeEditor goes down once
        elif ev.matches(QKeySequence.StandardKey.Copy):
            self.copy()
        elif ev.matches(QKeySequence.StandardKey.Cut):
            self.copy()
            self.wiped.emit(self.cells())
        elif ev.matches(QKeySequence.StandardKey.Paste):
            self.paste()
        elif ev.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.wiped.emit(self.cells())
        elif ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.step_down()
        else:
            super().keyPressEvent(ev)

    def copy(self):
        by_row: dict = {}
        for r, c in self.cells():
            it = self.item(r, c)
            by_row.setdefault(r, {})[c] = it.data(Qt.ItemDataRole.UserRole) if it is not None else ""
        if not by_row:
            return
        cols = sorted({c for v in by_row.values() for c in v})
        QGuiApplication.clipboard().setText("\n".join("\t".join(v.get(c) or "" for c in cols) for _r, v in sorted(by_row.items())))

    def paste(self):
        text = QGuiApplication.clipboard().text()
        if text.strip():
            self.pasted.emit(text)
        else:
            beep()

    def contextMenuEvent(self, ev):
        m = QMenu(self)
        m.addAction("Copy", self.copy)
        m.addAction("Paste", self.paste)
        m.addAction("Empty these cells", lambda: self.wiped.emit(self.cells()))
        m.exec(ev.globalPos())


class GraphWindow(QDialog):
    """The curve of one node along one of its parents, beside a table of data points."""

    def __init__(self, doc, nid: str, pid: str | None = None, parent=None):
        super().__init__(parent)
        self.doc, self.nid = doc, nid
        self.gone = False
        self.data = {"points": [], "bars": "95", "line": ""}
        self.fit = None
        self.why = ""                       # why there is no equation to draw
        self.said = ""                      # the last thing to say about a paste or a refused cell
        self._filling = False
        self._before = None                 # the points as they were when a drag began
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.resize(980, 600)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        self.pick = QComboBox()
        self.pick.setAccessibleName("Parent on the X axis")
        self.pick.activated.connect(self._other_parent)
        self.pick_label = QLabel("Along")
        self.pick_row = row(self.pick_label, self.pick, None)
        lay.addWidget(self.pick_row)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        lay.addWidget(split, 1)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(5)
        self.chart = DataChart()
        self.chart.picked.connect(self._chart_picked)
        self.chart.moved.connect(self._chart_moved)
        self.chart.dropped.connect(self._chart_dropped)
        self.chart.added.connect(self._chart_added)
        self.chart.pointed.connect(self._say_at)
        box = QFrame()
        box.setObjectName("graphbox")
        box.setStyleSheet(f"QFrame#graphbox {{ border: 1px solid {T.BORDER}; background: {T.PANEL}; }}")
        bl = QVBoxLayout(box)
        bl.setContentsMargins(1, 1, 1, 1)
        bl.addWidget(self.chart)
        ll.addWidget(box, 1)
        self.readout = QLabel(" ")
        self.readout.setAccessibleName("Values under the mouse")
        ll.addWidget(self.readout)
        self.equation = QLabel()
        self.equation.setWordWrap(True)
        self.equation.setTextFormat(Qt.TextFormat.PlainText)        # a name may hold < or &
        self.equation.setFont(T.font(9, mono=True))
        self.equation.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ll.addWidget(self.equation)
        self.note = hint("")
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        ll.addWidget(self.note)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 0, 0, 0)
        rl.setSpacing(6)
        rl.addWidget(heading("Your data points", "graph"))
        self.table = PointTable()
        self.table.itemChanged.connect(self._typed)
        self.table.pasted.connect(self._pasted)
        self.table.wiped.connect(self._wiped)
        self.table.currentCellChanged.connect(self._row_picked)
        rl.addWidget(self.table, 1)
        self.from_eq = link("Fill in from the equation", lambda _=False: self._from_equation(),
                            "Puts seven points of the equation into the table, to play with. They are drawn as open\n"
                            "circles, because nobody measured them.")
        self.clear = link("Empty the table", lambda _=False: self._empty())
        rl.addWidget(row(self.from_eq, None, self.clear))
        self.bars = QComboBox()
        self.bars.addItem("95% interval", "95")
        self.bars.addItem("standard error", "se")
        self.bars.setToolTip("What Low and High stand for in your source. A standard deviation is not a standard error:\n"
                             "divide it by the square root of the number of cases first.")
        self.bars.activated.connect(lambda _i: self._option("bars", self.bars.currentData()))
        self.bars_row = row(QLabel("Low and High are a"), self.bars, None)
        rl.addWidget(self.bars_row)
        self.line = QComboBox()
        self.line.addItem("straight line", "straight")
        self.line.addItem("S-curve (logistic)", "s")
        self.line.activated.connect(lambda _i: self._option("line", self.line.currentData()))
        self.line_row = row(QLabel("Fit a"), self.line, None)
        rl.addWidget(self.line_row)
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        rl.addWidget(self.result)
        self.problem = QLabel()
        self.problem.setWordWrap(True)
        rl.addWidget(self.problem)
        self.use = button("Use my line in the node", self._use)
        rl.addWidget(row(self.use, None))
        right.setMinimumWidth(300)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        split.setSizes([620, 330])

        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)         # Enter belongs to the table
        for keys, what in ((QKeySequence.StandardKey.Undo, "undo"), (QKeySequence.StandardKey.Redo, "redo")):
            QShortcut(QKeySequence(keys), self, lambda what=what: self._history(what))
        self._soon = QTimer(self)
        self._soon.setSingleShot(True)
        self._soon.setInterval(0)
        self._soon.timeout.connect(self.refresh)
        self._want = pid
        doc.changed.connect(self._doc_changed)
        doc.resultsChanged.connect(self._later)
        doc.nodeRenamed.connect(self._renamed)
        doc.loaded.connect(self.close)
        self.finished.connect(self._closed)
        self.refresh()

    # ---- staying in step with the network
    def _closed(self, *_a):
        if self.gone:
            return
        self.gone = True
        self._soon.stop()
        for sig, slot in ((self.doc.changed, self._doc_changed), (self.doc.resultsChanged, self._later),
                          (self.doc.nodeRenamed, self._renamed), (self.doc.loaded, self.close)):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        windows = _windows(self.doc)
        for k in [k for k, w in windows.items() if w is self]:
            del windows[k]

    def _doc_changed(self, _kind, origin):
        if origin is not self:
            self._later()

    def _later(self):
        if not self.gone:
            self._soon.start()

    def _renamed(self, old, new):
        if self.nid == old:
            self.nid = new
            windows = _windows(self.doc)
            if windows.get(old) is self:
                windows[new] = windows.pop(old)
        if self._want == old:
            self._want = new

    def _history(self, what):
        self._cancel_drag()
        getattr(self.doc, what)()

    @property
    def node(self):
        return self.doc.net.nodes.get(self.nid)

    def refresh(self):
        """Read everything again from the network."""
        if self.gone or self.chart.hold:
            return
        n = self.node
        if n is None or n.kind != CHANCE or not n.parents:
            self.close()
            return
        net = self.doc.net
        if self._want not in n.parents:
            self._want = next((q for q in n.parents if net.nodes[q].measured()), n.parents[0])     # a curve, if there is one
        shown = [(self.pick.itemData(i), self.pick.itemText(i)) for i in range(self.pick.count())]
        now = [(q, net.nodes[q].name) for q in n.parents]
        if shown != now:
            self.pick.clear()
            for q, name in now:
                self.pick.addItem(name, q)
        self.pick.setCurrentIndex(n.parents.index(self._want))
        self.pick_row.setVisible(len(now) > 1)
        p = net.nodes[self._want]
        self.setWindowTitle(f"{n.name} by {p.name}")
        self._read_equation(n, p)
        data = F.stored(n, p.id)
        if (data["points"], p.id, self.chart.chance) != (F.tidy(self.data["points"]), getattr(self, "_table_for", None),
                                                         getattr(self, "_table_chance", None)):
            self.data = data
            self._fill_table()
        self.data = {**data, "points": self.data["points"]}
        self._redraw()

    def _read_equation(self, n, p):
        """The curve of the node along this parent, from its own definition, with the other parents as they are now."""
        c, net = self.chart, self.doc.net
        c.curve, c.dots, c.here, self.why = None, [], None, ""
        held = []
        c.chance = n.n == 2 and not D.two_ranges(n)
        self.plottable = n.n == 2 or n.state_values() is not None
        first = n.states[0].label or n.states[0].name
        unit = f" ({n.unit})" if n.unit else ""
        c.ylabel = f"Chance of {n.name} = {first}" if c.chance else n.name + unit
        c.xlabel = p.name + (f" ({p.unit})" if p.unit else "")
        numbers = p.state_values()
        named = numbers is None or (p.n == 2 and not p.measured())
        xs = [D._state_number(p, i, numbers) for i in range(p.n)]
        c.names = [(x, s.label or s.name) for x, s in zip(xs, p.states)] if named else None
        self.can_fit = self.plottable and (numbers is not None or p.n == 2)
        if n.basis == "not known":
            self.why = "The node's own numbers are not known yet."
        elif not self.plottable:
            self.why = f"{n.name} has {n.n} states without numbers, so there is no single line to draw."
        else:
            try:
                weights = {q: self.doc.marginal(q) for q in n.parents}
                typed = {q: e["value"] for q, e in net.evidence.items()
                         if q in n.parents and e.get("kind", "hard") != "soft" and e.get("value") is not None}
                res = A.response(net, n.id, p.id, weights=weights, numbers=typed)
                held = res["held"]
                if res["curve"] and not named:
                    c.curve = (list(res["curve"]["x"]), list(res["curve"]["y"]))
                else:
                    ys = res["dist"][:, 0] if c.chance else res["expected"]
                    c.dots = [(x, float(y)) for x, y in zip(xs, ys)]
            except Exception as e:      # noqa: BLE001 - shown to the user
                self.why = "The equation could not be worked out: " + str(e)
        at = (net.evidence.get(p.id) or {}).get("value")
        if at is not None and c.curve and c.curve[0][0] <= at <= c.curve[0][-1]:
            c.here = (float(at), self._along(float(at)))
        self.equation.setText(f"{n.name} = {D.ids_to_names(net, n.expression)}" if n.def_type == DEF_EXPR else "")
        self.equation.setVisible(n.def_type == DEF_EXPR)
        bits = [self.why] if self.why else []
        free = len(n.parents) - 1 - len(held)
        if free > 0 and not self.why:
            bits.append("The other parent is averaged at its current chances." if free == 1 else
                        f"The other {free} parents are averaged at their current chances.")
        if held:
            bits.append("Not known how common, so kept at: " + ", ".join(f"{net.nodes[q].name} = {s}" for q, s in held)
                        + ". Set them in the network to see another case.")
        self.note.setText(" ".join(bits))
        self.note.setVisible(bool(bits))

    def _other_parent(self, _i):
        self._want = self.pick.currentData()
        self.said = ""
        self.chart.sel = -1
        self.refresh()

    # ---- the table
    def _x_text(self, x):
        for v, name in self.chart.names or ():
            if x is not None and abs(v - x) < 1e-9:
                return name
        return value_text(x, False)

    def _text(self, k, v):
        return self._x_text(v) if k == "x" else value_text(v, self.chart.chance)

    def _exact(self, k, v):
        """What copying a cell gives: every digit."""
        if v is None:
            return ""
        if k == "x" and self.chart.names:
            return self._x_text(v)
        return repr(v)[:-2] if repr(v).endswith(".0") else repr(v)

    def _fill_table(self):
        self._table_for, self._table_chance = self._want, self.chart.chance
        t, pts = self.table, self.data["points"]
        rows = max(12, len(pts) + 4)
        self._filling = True
        try:
            unit = "%" if self.chart.chance else ""
            t.setHorizontalHeaderLabels(["X", "Y" + (f" ({unit})" if unit else ""), "Low", "High"])
            for c, tip in enumerate((self.chart.xlabel, self.chart.ylabel, "Low end of the error bar (optional). ±5 also works.",
                                     "High end of the error bar (optional). ±5 also works.")):
                t.horizontalHeaderItem(c).setToolTip(tip)
            t.setRowCount(rows)
            for r in range(rows):
                self._fill_row(r)
        finally:
            self._filling = False

    def _fill_row(self, r):
        pts = self.data["points"]
        p = pts[r] if r < len(pts) else {}
        was, self._filling = self._filling, True
        for c, k in enumerate(F.KEYS):
            it = self.table.item(r, c)
            if it is None:
                it = QTableWidgetItem()
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, c, it)
            it.setText(self._text(k, p.get(k)))
            it.setData(Qt.ItemDataRole.UserRole, self._exact(k, p.get(k)))
        self._filling = was

    def _row(self, r) -> dict:
        """The point in this row, made if the table is shorter."""
        pts = self.data["points"]
        while len(pts) <= r:
            pts.append(dict.fromkeys(F.KEYS))
        return pts[r]

    def _names(self):
        return {name.lower(): x for x, name in self.chart.names or ()}

    def _typed(self, item):
        if self._filling:
            return
        r, c, text = item.row(), item.column(), item.text().strip()
        k, chance = F.KEYS[c], self.chart.chance
        pts = self.data["points"]
        now = pts[r] if r < len(pts) else {}
        if text == self._text(k, now.get(k)):
            self._fill_row(r)               # only passed through: the shown digits must not replace the exact number
            return
        new = {}
        if text:
            both = F.with_bar(text, chance) if k == "y" else None
            give = F.spread_of(text, chance, now.get("y")) if k in ("lo", "hi") else None
            if both:
                new = dict(zip(("y", "lo", "hi"), both))
            elif give is not None and now.get("y") is not None and F.ends(now["y"], give, chance):
                new = dict(zip(("lo", "hi"), F.ends(now["y"], give, chance)[1:]))
            else:
                v = self._names().get(text.lower()) if k == "x" else None
                v = F.cell(text, chance and k != "x") if v is None else v
                if v is None:
                    beep()
                    self._fill_row(r)
                    self.said = (f"“{text[:30]}” is not " + ("a chance between 0% and 100%." if chance and k != "x" and F.number(text)
                                                             else "a number."))
                    self._redraw(keep=True)
                    return
                new = {k: v}
        else:
            new = {k: None}
        p = self._row(r)
        p.update(new)
        if k == "y":
            p.pop("from", None)             # typed by hand: no longer read off the equation
        self.said = ""
        self._changed("Edit data points", rows=[r])

    def _pasted(self, text):
        t = self.table
        r0, c0 = t.cells()[0] if t.cells() else (max(0, t.currentRow()), max(0, t.currentColumn()))
        got = F.read_block(text, c0, self.chart.chance, self._names())
        if not got["rows"] or r0 + len(got["rows"]) > F.MAX_POINTS:
            beep()
            self.said = f"That is more than {F.MAX_POINTS:,} rows." if got["rows"] else "There are no numbers in what you copied."
            self._redraw(keep=True)
            return
        for i, new in enumerate(got["rows"]):
            p = self._row(r0 + i)
            p.update(new)
            if "y" in new:
                p.pop("from", None)
        if got["bars"]:
            self.data["bars"] = got["bars"]
        self.said = " ".join(b for b in (
            "The third column was read as ±" + (" one standard error." if got["bars"] == "se" else ".") if got["pm"] else "",
            "A standard deviation is not a standard error: divide it by the square root of the number of cases." if got["sd"] else "",
            f"{got['bad']} cell{'s' if got['bad'] != 1 else ''} could not be read and stayed empty." if got["bad"] else "") if b)
        self._changed("Paste data points")

    def _wiped(self, cells):
        pts = self.data["points"]
        hit = False
        for r, c in cells:
            if r < len(pts) and pts[r].get(F.KEYS[c]) is not None:
                pts[r][F.KEYS[c]] = None
                hit = True
        if hit:
            for p in pts:
                if F.empty(p):
                    p.pop("from", None)
            self.said = ""
            self._changed("Empty data points")

    def _empty(self):
        if self.data["points"]:
            self.data["points"] = []
            self.said = ""
            self.chart.sel = -1
            self._changed("Empty data points")

    def _from_equation(self):
        c = self.chart
        if c.curve:
            xs, ys = c.curve
            lo, hi = xs[0], xs[-1]
            at = sorted({min(range(len(xs)), key=lambda i: abs(xs[i] - (lo + (hi - lo) * k / 6))) for k in range(7)})
            new = [(xs[i], ys[i]) for i in at]
        else:
            new = c.dots
        new = [(x, y) for x, y in new if y == y]
        if not new:
            beep()
            return
        self.data["points"] = [{"x": float(x), "y": float(y), "lo": None, "hi": None, "from": "equation"} for x, y in new]
        self.said = ""
        self._changed("Fill in points from the equation")

    def _option(self, key, value):
        if self.data.get(key) != value:
            self.data[key] = value
            self._changed("Change the fit", rows=[])

    def _changed(self, label, rows=None):
        """Keep the points with the node, as one step to undo, and draw again."""
        self.data["points"] = F.tidy(self.data["points"])
        if rows is None or len(self.data["points"]) + 1 > self.table.rowCount():
            self._fill_table()
        else:
            for r in rows:
                self._fill_row(r)
        n = self.node
        if n is not None:
            F.store(n, self._want, self.data)
            self.doc.commit(label, "info", origin=self)
        self._redraw()

    def _row_picked(self, r, _c, _r, _c2):
        if not self._filling and self.chart.sel != r:
            self.chart.sel = r if r < len(self.data["points"]) else -1
            self.chart.update()

    # ---- the picture
    def _chart_picked(self, i):
        self._before = [dict(p) for p in self.data["points"]]
        self.table.setCurrentCell(i, 1)
        self.table.scrollToItem(self.table.item(i, 1))

    def _chart_moved(self, i, part, x, y):
        if self._before is None or i >= len(self.data["points"]):
            return
        p, was = self.data["points"][i], self._before[i]
        if part == "y":
            p["x"], p["y"] = x, y
            for k in ("lo", "hi"):          # the bar goes along with its point
                if was.get(k) is not None and was.get("y") is not None:
                    v = round(was[k] + y - was["y"], 12)
                    p[k] = min(1.0, max(0.0, v)) if self.chart.chance else v
        else:
            p[part] = min(y, p["y"]) if part == "lo" else max(y, p["y"])
        self._fill_row(i)
        self._fit_points()
        self.chart.update()
        bar = f"  ({self._text('lo', p['lo'])} to {self._text('hi', p['hi'])})" if F.has_bar(p, self.chart.chance) else ""
        self.readout.setText(f"{self._x_text(p['x'])}, {self._text('y', p['y'])}{bar}")

    def _chart_dropped(self, i):
        before, self._before = self._before, None
        if before is not None and before != self.data["points"]:
            self.said = ""
            self._changed("Move a data point", rows=[i])

    def _cancel_drag(self) -> bool:
        if not self.chart.hold:
            return False
        self.chart.hold = None
        if self._before is not None:
            self.data["points"], self._before = self._before, None
            self._fill_table()
            self._redraw()
        return True

    def reject(self):
        if not self._cancel_drag():         # Escape during a drag puts the point back
            super().reject()

    def _chart_added(self, x, y):
        self.data["points"] = F.tidy(self.data["points"]) + [{"x": x, "y": y, "lo": None, "hi": None}]
        self.said = ""
        i = len(self.data["points"]) - 1
        self._changed("Add a data point")
        self.table.setCurrentCell(i, 1)

    def _fit_points(self):
        c = self.chart
        self.fit = None
        if self.can_fit and any(F.drawable(p, c.chance) for p in self.data["points"]):
            self.fit = F.fit(self.data["points"], c.chance, self.shape(), self.data["bars"])
        c.fit = self.fit
        self._say_fit()

    def shape(self) -> str:
        """The kind of line: what was chosen, else straight where the node's equation is a straight
        line, else an S-curve, which never leaves 0% to 100%."""
        if not self.chart.chance:
            return "straight"
        if self.data["line"]:
            return self.data["line"]
        n = self.node
        spec = D.parse_regression(n.expression) if n is not None and n.def_type == DEF_EXPR else None
        return "straight" if spec and spec["kind"] == "additive" else "s"

    def _redraw(self, keep=False):
        c = self.chart
        c.points = self.data["points"]
        if c.sel >= len(c.points):
            c.sel = -1
        pts = self.data["points"]
        self.line_row.setVisible(c.chance and self.can_fit and bool(pts))
        self.line.setCurrentIndex(self.line.findData(self.shape()))
        self.bars_row.setVisible(any(p.get("lo") is not None or p.get("hi") is not None for p in pts))
        self.bars.setCurrentIndex(self.bars.findData(self.data["bars"]))
        self.from_eq.setVisible(not pts and bool(c.curve or c.dots))
        self.clear.setVisible(bool(pts))
        self._fit_points()
        c.frame_all()
        c.update()
        self._say_at(None)

    # ---- in words
    def _say_at(self, x):
        c = self.chart
        if x is None:
            self.readout.setText("Drag a point to move it. Double-click to add one." if c.points else
                                 "Type or paste points in the table, or double-click in the graph.")
            return
        bits = []
        if c.curve and c.curve[0][0] <= x <= c.curve[0][-1]:
            bits.append("equation " + self._short(self._along(x)))
        bits += ["equation " + self._short(y) for v, y in c.dots if abs(v - x) < 1e-9]
        if self.fit and self.fit["ok"]:
            y, lo, hi = self.fit["at"]([x])
            t = "your line " + self._short(y[0])
            bits.append(t + (f" ({self._short(lo[0])} to {self._short(hi[0])})" if lo is not None else ""))
        step = c.rounded(x, 0.0)[0]
        self.readout.setText(f"{c.xlabel} {self._x_text(step)}:  " + ",  ".join(bits) if bits else " ")

    def _along(self, x: float) -> float:
        """The equation's curve at x."""
        xs, ys = self.chart.curve
        j = min(max(1, bisect.bisect_left(xs, x)), len(xs) - 1)
        f = (x - xs[j - 1]) / ((xs[j] - xs[j - 1]) or 1.0)
        return ys[j - 1] + f * (ys[j] - ys[j - 1])

    def _short(self, v):
        if v != v:
            return "–"
        return pct(float(v)) if self.chart.chance else fmt(float(v), 4)

    def spec(self) -> dict | None:
        """My line as a regression the node can use, or None."""
        n, f = self.node, self.fit
        if n is None or not f or not f["ok"] or n.parents != [self._want] or not self.can_fit:
            return None
        kind = ("logistic" if f["line"] == "s" else "additive") if self.chart.chance else "linear"
        return {"kind": kind, "intercept": F.short(f["a"]), "terms": [{"parent": self._want, "state": None, "coef": F.short(f["b"])}]}

    def formula(self) -> str:
        """The equation text for my line. For a measured node the spread around the line comes from the node's present
        equation, else from the scatter of points without error bars, else there is none."""
        spec = self.spec()
        if spec is None:
            return ""
        n = self.node
        if spec["kind"] == "linear":
            old = D.parse_regression(n.expression) if n.def_type == DEF_EXPR else None
            sd = old.get("sd") if old and old["kind"] == "linear" else None
            if sd is None and n.def_type != DEF_EXPR and not self.fit["bars"]:
                sd = self.fit["sd"]
            if not sd or sd <= 1e-9:
                return D.regression_formula({**spec, "kind": "logistic"})[len("logistic("):-1]
            spec["sd"] = F.short(sd)
        return D.regression_formula(spec)

    def _say_fit(self):
        c, f, pts = self.chart, self.fit, self.data["points"]
        warn = [self.said] if self.said else []
        bad = [(i + 1, F.trouble(p, c.chance)) for i, p in enumerate(pts) if F.trouble(p, c.chance)]
        if bad:
            i, what = bad[0]
            warn.append(f"Row {i} {what}." + (f" So do {len(bad) - 1} more." if len(bad) > 1 and
                                             all(w == what for _i, w in bad) else f" {len(bad) - 1} more rows have a problem."
                                             if len(bad) > 1 else ""))
        text = ""
        if f and not f["ok"]:
            text = f["why"]
        elif f:
            def num(v, d=4):                # small numbers keep three figures: 0.00372
                d = max(d, 2 - math.floor(math.log10(abs(v)))) if 1e-4 <= abs(v) < 1 else d
                return fmt(v, d).replace("-", "\u2212")
            sign = "−" if f["b"] < 0 else "+"
            body = f"{num(f['a'])} {sign} {num(abs(f['b']))} × X"
            text = f"<b>Y = {body}</b>" if f["line"] == "straight" else f"<b>log odds = {body}</b>"
            bits = []
            if f["line"] == "s":
                times = lambda v: num(math.exp(max(-700, min(700, v))), 5)      # noqa: E731
                step = f"Odds × {times(f['b'])} per step of X"
                if f["b_ci"]:
                    step += f" (95% interval {times(f['b_ci'][0])} to {times(f['b_ci'][1])})"
                bits.append(step)
            elif f["b_ci"]:
                bits.append(f"Slope {num(f['b'])} (95% interval {num(f['b_ci'][0])} to {num(f['b_ci'][1])})")
            if f["b_ci"] is None:
                bits.append("Too few points for an interval")
            if f["r2"] is not None and f["n"] > 2:
                bits.append(f"R² {f['r2']:.2f}" if f["r2"] < 0.995 else f"R² {math.floor(f['r2'] * 1e4) / 1e4:g}")
            if f["weighted"]:
                bits.append("Points with short error bars count more")
            elif f["bars"]:
                bits.append(f"Only {f['bars']} of {f['n']} points have an error bar, so all points count the same")
            if f["scatter"]:
                bits.append("The interval also allows for scatter beyond the error bars")
            made = sum(1 for p in pts if p.get("from") == "equation" and F.drawable(p, c.chance))
            if made:
                bits.append(f"{'All' if made == f['n'] else made} {'points were' if made > 1 else 'point was'} read off the equation, not measured")
            if self.node is not None and len(self.node.parents) > 1:
                bits.append("This node has other parents too, so this line cannot replace its equation")
            text += "".join(f"<br>{b}" for b in bits)
        elif pts and not self.can_fit:
            text = "X has named states without an order, so no line is fitted."
        self.result.setText(text)
        self.result.setVisible(bool(text))
        self.problem.setText(" ".join(warn))
        self.problem.setStyleSheet(f"color: {T.WARN_TEXT};")
        self.problem.setVisible(bool(warn))
        n = self.node
        formula = self.formula()
        same = bool(formula) and n.def_type == DEF_EXPR and n.expression.strip() == formula
        self.use.setVisible(bool(f and f["ok"]))
        self.use.setEnabled(bool(formula) and not same)
        self.use.setText("The node uses this line" if same else "Use my line in the node")

    def _use(self):
        text = self.formula()
        n = self.node
        if not text or n is None:
            beep()
            return
        net = self.doc.net
        made = any(p.get("from") == "equation" for p in self.data["points"] if F.drawable(p, self.chart.chance))
        try:
            D.compile_expression(text)
            onepaper.drop(net, ("node", self.nid), basis="guess" if made else "worked out")
            if n.def_type != DEF_EXPR:
                net.set_def_type(self.nid, DEF_EXPR)
            n.expression = text
            net.touch_params(n)
        except ModelError as e:
            self.doc.message.emit(str(e))
            return
        self.doc.commit("Use my line", "structure")


def _windows(doc) -> dict:
    """The graph windows open for this network, by node."""
    if "_graph_windows" not in doc.__dict__:
        doc.__dict__["_graph_windows"] = {}
    return doc.__dict__["_graph_windows"]


def open_graph(doc, node_id: str, parent_id: str | None = None, parent=None):
    """Show the graph of a node along one of its parents. One window per node; a second call brings it forward."""
    n = doc.net.nodes.get(node_id)
    if n is None or n.kind != CHANCE or not n.parents:
        beep()
        return None
    win = _windows(doc).get(node_id)
    if win is None or win.gone:
        win = GraphWindow(doc, node_id, parent_id, parent)
        if win.gone:
            return None
        _windows(doc)[node_id] = win
    elif parent_id in n.parents and parent_id != win._want:
        win._want = parent_id
        win.refresh()
    win.show()
    win.raise_()
    win.activateWindow()
    return win
