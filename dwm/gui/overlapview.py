"""The double-counting check: a list of the arrows whose number may be in the network twice, what each paper says about it,
and what can be done. Run it and the network lights up. Nothing changes until a button that changes something is pressed."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QComboBox, QDialog, QGridLayout, QHeaderView, QLabel, QLineEdit, QScrollArea, QSplitter, QVBoxLayout,
                               QWidget)

from ..core import overlap as O
from ..core.model import ModelError, Source
from . import theme as T
from .charts import num
from .widgets import HelpButton, NumberEdit, button, clear_layout, hint, link, reading, row, run_dialog, warn

STATUS = {O.NO: "Not accounted for", O.UNSURE: "Can't tell", O.YES: "Accounted for"}


def status_color(s: str) -> str:
    return {O.NO: T.BAD, O.UNSURE: T.WARN, O.YES: T.GOOD}[s]


def _names(items, limit: int = 3) -> str:
    items = list(items)
    if len(items) > limit:
        return ", ".join(items[:limit - 1]) + f" and {len(items) - limit + 1} more"
    return " and ".join([", ".join(items[:-1]), items[-1]] if len(items) > 1 else items)


def _choice(net, ids, changed) -> QComboBox:
    box = QComboBox()
    for i in ids:
        box.addItem(net.nodes[i].name, i)
    box.currentIndexChanged.connect(changed)
    return box


class _Form(QDialog):
    """A small question with a line for what went wrong. `work` does it and raises ModelError when it cannot."""

    def __init__(self, title: str, yes: str, work, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        self.work, self.said = work, ""
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(18, 16, 18, 14)
        self.lay.setSpacing(10)
        self.bad = warn("")
        self.bad.hide()
        self.paper = QLineEdit()
        self.paper.setPlaceholderText("Which paper says so (empty: a guess)")
        self.end = row(None, button("Cancel", self.reject), button(yes, self.go, primary=True))

    def finish(self):
        self.lay.addWidget(self.paper)
        self.lay.addWidget(self.bad)
        self.lay.addWidget(self.end)

    def value(self, box: NumberEdit):
        box._commit()
        return box.value()

    def go(self):
        try:
            self.said = self.work(self)
        except ModelError as e:
            self.bad.setText(str(e))
            self.bad.show()
            return
        self.accept()


class GroupsDialog(_Form):
    """A paper that compares people with one, with the other and with both to people with neither."""

    def __init__(self, net, a: str, others: list, child: str, parent=None):
        super().__init__("One paper for both together", "Use these numbers", self._do, parent)
        self.net, self.a, self.child = net, a, child
        na, nc = net.nodes[a].name, net.nodes[child].name
        self.other = _choice(net, others, self._words)
        if len(others) > 1:
            self.lay.addWidget(row(QLabel(f"{na} and"), self.other, None))
        self.lay.addWidget(reading(f"What does the paper say about {nc} in each group, compared with people who have neither?"))
        box = QWidget()
        g = QGridLayout(box)
        g.setContentsMargins(0, 0, 0, 0)
        g.setColumnStretch(0, 1)
        self.kind = QComboBox()
        self.kind.addItem("odds ratio", "odds")
        self.kind.addItem("relative risk or hazard ratio", "risk")
        self.kind.setCurrentIndex(self.kind.findData((net.nodes[child].effects or {}).get("scale", "odds")))
        self.boxes, self.names = {}, {}
        for i, (k, text) in enumerate((("a", f"Only {na}"), ("b", ""), ("both", "Both"))):
            lab = QLabel(text)
            lab.setWordWrap(True)
            self.names[k] = lab
            self.boxes[k] = NumberEdit(False, "e.g. 2.4", 80)
            g.addWidget(lab, i, 0)
            g.addWidget(self.boxes[k], i, 1)
        self.lay.addWidget(row(QLabel("The numbers are"), self.kind, None))
        self.lay.addWidget(box)
        self.lay.addWidget(hint(f"A new box says which group somebody is in. It takes the place of the two arrows into {nc}; their papers stay, for reference."))
        self.finish()
        self._words()

    @property
    def b(self) -> str:
        return self.other.currentData()

    def _words(self, *_a):
        self.names["b"].setText(f"Only {self.net.nodes[self.b].name}")

    def _do(self, _f):
        v = {k: self.value(b) for k, b in self.boxes.items()}
        if None in v.values():
            raise ModelError("Fill in all three numbers.")
        kind, cite = self.kind.currentData(), self.paper.text().strip()
        src = Source(citation=cite, measure="OR" if kind == "odds" else "RR", value=f"{v['both']:g}",
                     notes=f"Only {self.net.nodes[self.a].name}: {v['a']:g}. Only {self.net.nodes[self.b].name}: {v['b']:g}. Both: {v['both']:g}.") if cite else None
        O.groups(self.net, self.a, self.b, self.child, v["a"], v["b"], v["both"], kind, src)
        return "The two arrows are now one box with a number for each group."


class TogetherDialog(_Form):
    """Of those with one, how many have the other?"""

    def __init__(self, net, a: str, others: list, parent=None):
        super().__init__("How often they go together", "Use this", self._do, parent)
        self.net, self.a = net, a
        self.lay.addWidget(reading("A paper or a survey may say how many of those with one also have the other."))
        self.other = _choice(net, others, self._words)
        if len(others) > 1:
            self.lay.addWidget(row(QLabel(f"{net.nodes[a].name} and"), self.other, None))
        self.first = QComboBox()
        self.first.addItems(["", ""])
        self.first.currentIndexChanged.connect(self._words)
        self.share = NumberEdit(True, "e.g. 60%", 80)
        self.also = QLabel("")
        self.also.setWordWrap(True)
        self.lay.addWidget(row(QLabel("Of those with"), self.first, None))
        self.lay.addWidget(row(self.share, self.also, None))
        self.lay.addWidget(hint("The dotted line becomes an arrow with this number. How common each of the two is stays the same."))
        self.finish()
        self._words()

    def _words(self, *_a):
        pair = self.a, self.other.currentData()
        for i, x in enumerate(pair):
            self.first.setItemText(i, self.net.nodes[x].name)
        self.also.setText(f"also have {self.net.nodes[pair[1 - self.first.currentIndex()]].name}")

    def _do(self, _f):
        v = self.value(self.share)
        if v is None:
            raise ModelError("Type the share, for example 60%.")
        cite = self.paper.text().strip()
        src = Source(citation=cite, measure="Proportion", value=f"{v * 100:g}%") if cite else None
        pair = self.a, self.other.currentData()
        i = self.first.currentIndex()
        return O.together(self.net, pair[i], pair[1 - i], v, src)


class CrossDialog(QDialog):
    """The other ways alone give more than the paper: whose word counts?"""

    def __init__(self, text: str, left: float, parent=None):
        super().__init__(parent)
        self.setWindowTitle("More than the paper's number")
        self.setMinimumWidth(430)
        self.choice = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        lay.addWidget(reading(text + " Either all of it goes through the others, or the papers contradict each other."))
        lay.addWidget(row(None, button("Leave it", self.reject), button("Use what is left", lambda: self._pick("keep"),
                                                                       tip="The arrow gets this number, so that the network gives the paper's number"),
                          button("No effect of its own", lambda: self._pick("drop"), primary=True,
                                 tip="All of it goes through the other nodes")))

    def _pick(self, what):
        self.choice = what
        self.accept()


class OverlapView(QWidget):
    open_arc = Signal(object)
    select_node = Signal(str)
    highlight = Signal(object, object)      # (nodes, arrows) to light up on the network; (None, None) for nothing

    def __init__(self, doc, make_table, cell, parent=None):
        super().__init__(parent)
        self.doc, self.cell = doc, cell
        self.found: list[O.Finding] = []
        self.key = None
        self.busy = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.head = reading("")
        self.b_run = button("Run the check", self.run, primary=True, tip="Looks at every arrow. It changes nothing.")
        lay.addWidget(row(self.b_run, self.head, HelpButton("overlap"), stretch_last=False))
        self.b_run.parentWidget().layout().setStretch(1, 1)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.table = make_table(["Is it counted twice?", "Arrow", "Also counted through", "Paper", "Network"], 2)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(1, 210)
        self.table.itemSelectionChanged.connect(self._picked)
        self.table.cellDoubleClicked.connect(lambda _r, _c: self._go())
        split.addWidget(self.table)
        side = QWidget()
        self.side = QVBoxLayout(side)
        self.side.setContentsMargins(10, 0, 0, 0)
        self.side.setSpacing(7)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(side)
        area.setMinimumWidth(290)
        split.addWidget(area)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([640, 380])
        split.setChildrenCollapsible(False)
        lay.addWidget(split, 1)
        self.clear()

    # ---- running it
    def clear(self):
        self.found, self.key = [], None
        self.table.setRowCount(0)
        clear_layout(self.side)
        self.head.setText("Finds what may be in the network twice: once in a paper's number and once along another way.")

    def refresh(self):
        if self.key is not None and not self.busy and self.key != self._rev():
            self.head.setText("The network changed. Run the check again.")

    def _rev(self):
        net = self.doc.net
        return id(net), net.struct_rev, net.param_rev

    def run(self, keep=None, said: str = ""):
        net = self.doc.net
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.found = O.check(net)
        except Exception as e:      # noqa: BLE001
            self.clear()
            self.head.setText(f"The check could not run: {e}")
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.key = self._rev()
        self.head.setText((said + " " if said else "") + O.summary(self.found))
        self._fill()
        at = next((i for i, f in enumerate(self.found) if keep is not None and f.key == keep), None)
        if at is not None:
            self.table.selectRow(at)
        else:
            self._light(None)

    def _fill(self):
        net = self.doc.net
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.setRowCount(len(self.found))
        for i, f in enumerate(self.found):
            c = net.nodes[f.child].name
            if f.kind == "limit":
                arrow, through = c, "all its causes together pass 100%" if f.status != O.YES else "every cause has its own chance"
            else:
                arrow = f"{net.nodes[f.parent].name} → {c}"
                through = _names([net.nodes[t.node].name for t in f.ties]) if f.ties else ""
            tip = O.explain(net, f)
            show = lambda v: "" if v is None else num(v)
            for col, it in enumerate((self.cell(STATUS[f.status], color=status_color(f.status), bold=f.status == O.NO, tip=tip),
                                      self.cell(arrow, tip=tip), self.cell(through, tip=tip), self.cell(show(f.paper), True, tip=tip),
                                      self.cell(show(f.network), True, tip=tip))):
                self.table.setItem(i, col, it)
        self.table.blockSignals(False)
        clear_layout(self.side)
        if self.found:
            self.side.addWidget(hint("Click a line to see why and what can be done."))
        self.side.addStretch(1)

    # ---- one line
    def current(self) -> O.Finding | None:
        r = self.table.currentRow()
        return self.found[r] if 0 <= r < len(self.found) and self.table.selectedItems() else None

    def _light(self, f):
        """The line that is picked, or everything that is not accounted for (then whatever cannot be told)."""
        some = [f] if f is not None else ([x for x in self.found if x.status == O.NO] or [x for x in self.found if x.status == O.UNSURE])
        arcs = {k for x in some for k in x.arrows() if k in self.doc.net.arcs}
        nodes = {i for k in arcs for i in k} | {x.child for x in some}
        for x in some:
            if x.kind == "limit":
                arcs |= {(p, x.child) for p in self.doc.net.nodes[x.child].parents}
                nodes |= set(self.doc.net.nodes[x.child].parents)
        self.highlight.emit(nodes or None, arcs if nodes else None)

    def _picked(self):
        f = self.current()
        clear_layout(self.side)
        if f is None:
            self.side.addStretch(1)
            return
        net = self.doc.net
        if self.key != self._rev():
            self.head.setText("The network changed. Run the check again.")
            self.side.addStretch(1)
            return
        self._light(f)
        text = QLabel(O.explain(net, f))
        text.setTextFormat(Qt.TextFormat.PlainText)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        for b in self._ways(f):
            self.side.addWidget(row(b, None))
        self.side.addWidget(text)
        if f.cannot and f.status != O.YES:
            self.side.addWidget(hint(f.cannot))
        if f.parent:
            self.side.addWidget(row(link("Open the arrow and its paper", self._go), None))
        self.side.addStretch(1)

    def _ways(self, f) -> list:
        """What can be done about it, the best first: a paper's own number for both together, else taking it out."""
        net, out = self.doc.net, []
        if f.kind == "limit":
            if f.fix == "own":
                out.append(button("Give every cause its own chance", lambda: self._do(f, "Give every cause its own chance", lambda: O.own_chance(net, f.child)),
                                  primary=True, tip="One cause alone gives the same as before. Together they stay below 100%."))
            elif (net.nodes[f.child].effects or {}).get("combine") == "own":
                out.append(button("Multiply them again", lambda: self._do(f, "Multiply the relative risks", lambda: O.own_chance(net, f.child, False))))
            return out
        a = net.arcs.get(f.key)
        if a is None:
            return out
        open_ = [t for t in f.ties if t.status != O.YES and net.nodes[t.node].n == 2 and net.nodes[f.parent].n == 2]
        if open_ and not O._fits(net, f.child):
            out.append(button("One paper has both…", lambda: self._groups(f, [t.node for t in open_]),
                              tip="The best way: a paper that reports those with only one, only the other, and both"))
        if f.fix == "subtract":
            out.append(button("Take it out of the arrow", lambda: self._subtract(f), primary=True,
                              tip="The arrow keeps only what does not go through the others, so that the network gives the paper's number once"))
        loose = [t.node for t in open_ if t.how == O.MAYBE]
        if loose:
            out.append(button("Say how often they go together…", lambda: self._together(f, loose),
                              tip="With that number the network knows about the overlap, and it can be taken out"))
        if a.overlap.get("paper"):
            out.append(button("Put the paper's number back", lambda: self._do(f, "Put the paper's number back", lambda: O.put_back(net, *f.key))))
        return out

    def _go(self):
        f = self.current()
        if f is not None:
            self.open_arc.emit(f.key) if f.parent else self.select_node.emit(f.child)

    # ---- doing it
    def _do(self, f, label: str, work):
        if self.key != self._rev():
            self.head.setText("The network changed. Run the check again.")
            return
        try:
            said = work()
        except ModelError as e:
            self.key = self._rev()          # it was tried and put back: the network is as it was
            self.head.setText(str(e))
            return
        self._done(f, label, said)

    def _done(self, f, label, said):
        self.busy = True
        try:
            self.doc.commit(label, "structure")
        finally:
            self.busy = False
        QTimer.singleShot(0, lambda: self.run(f.key, f"{said} Ctrl+Z takes it back."))

    def _subtract(self, f):
        net = self.doc.net
        if self.key != self._rev():
            self.head.setText("The network changed. Run the check again.")
            return
        try:
            said = O.subtract(net, *f.key)
        except O.Crosses as e:
            self.key = self._rev()
            dlg = CrossDialog(str(e), e.left, self)
            if not run_dialog(dlg) or not dlg.choice:
                return
            self._do(f, "Take out what is counted twice", lambda: O.subtract(net, *f.key, dlg.choice))
            return
        except ModelError as e:
            self.key = self._rev()          # it was tried and put back: the network is as it was
            self.head.setText(str(e))
            return
        self._done(f, "Take out what is counted twice", said)

    def _groups(self, f, others):
        dlg = GroupsDialog(self.doc.net, f.parent, others, f.child, self)
        if run_dialog(dlg):
            self._done(f, "Use one paper for both together", dlg.said)

    def _together(self, f, others):
        dlg = TogetherDialog(self.doc.net, f.parent, others, self)
        if run_dialog(dlg):
            self._done(f, "Say how often they go together", dlg.said)
