"""The number of a node and the number of an arrow, each from one selected paper or from a guess.

With a paper selected the panel shows what that paper gives and nothing else. Without one, the boxes to type in are there."""
from __future__ import annotations

import html
import importlib.util

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QHBoxLayout, QLabel, QRadioButton, QSizePolicy, QVBoxLayout,
                               QWidget)

from ..core import definitions as D
from ..core import flow as F
from ..core import gaps as G
from ..core import linknumbers as K
from ..core import onepaper as P
from ..core import overlap as O
from ..core import rules as RU
from ..core.model import CHANCE, DEF_EFFECTS, DEF_EXPR, DEF_TABLE, ModelError
from ..core.ranking import is_retracted, ranked
from . import theme as T
from .arrownumbers import open_arrow_numbers, pct_text
from .charts import num, pct
from .definition import DefinitionEditor, IntervalFields
from .rulesview import RuleRows
from .tables import CptView
from .widgets import ElidedLabel, Fold, HelpButton, NumberEdit, button, clear_layout, hint, link, reading, row, tool, warn

LISTED = 15             # papers in the picker; the rest are behind "All papers"
RATIO = {"odds": "Odds ratio", "risk": "Relative risk"}


def can_graph() -> bool:
    return importlib.util.find_spec("dwm.gui.graph") is not None


def show_graph(doc, nid: str, parent_id=None, parent=None):
    from .graph import open_graph
    return open_graph(doc, nid, parent_id=parent_id, parent=parent)


def range_text(lo, hi, show=num) -> str:
    return "" if lo is None or hi is None else f"{show(lo)} to {show(hi)}"


def big(value: str, unit: str = "", span: str = "") -> QLabel:
    """The number itself, large, with what it is beside it."""
    lab = QLabel(f"<span style='font-size:19pt; font-weight:600; color:{T.TEXT}'>{html.escape(value)}</span>"
                 + (f"<span style='color:{T.TEXT_2}'>&nbsp;&nbsp;{html.escape(unit)}</span>" if unit else "")
                 + (f"<br><span style='color:{T.TEXT_2}'>{html.escape(span)}</span>" if span else ""))
    lab.setObjectName("bigNumber")
    lab.setTextFormat(Qt.TextFormat.RichText)
    lab.setWordWrap(True)
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lab


def paper_line(s) -> str:
    """How a paper reads in the list: its name and the number it gives."""
    if s.equation:
        return f"{s.label()}   an equation"
    kind = K.kind_of(s.measure)
    if kind in ("chance", "sensitivity", "specificity"):
        v = K.share(s)[0]
        return f"{s.label()}   {'' if kind == 'chance' else kind + ' '}{pct(v)}" if v is not None else s.label()
    word = {"odds": "OR", "risk": "RR"}.get(kind, "")
    return f"{s.label()}   {word} {s.value}".rstrip() if word and s.value else s.label()


class PaperPicker(QWidget):
    """Where this number comes from: a paper, a guess, or nobody knows. The cross lets a selected paper go."""

    def __init__(self, doc, where, new_paper, all_papers, after=None, parent=None):
        super().__init__(parent)
        self.doc, self.where = doc, tuple(where)
        self.new_paper, self.all_papers, self.after = new_paper, all_papers, after
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.box = QComboBox()
        self.box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.box.setMinimumContentsLength(16)
        self.box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.box.setToolTip("Where this number comes from. Pick another paper, or guess.")
        self.box.wheelEvent = lambda ev: ev.ignore()        # scrolling the page must not change a number
        self.box.activated.connect(self._chosen)
        lay.addWidget(self.box, 1)
        self.off = tool("x", "Deselect this paper. The number stays, as a guess you can change.", self.deselect, size=14)
        lay.addWidget(self.off)
        self.build()

    def holder(self):
        return P.holder(self.doc.net, self.where)

    def build(self):
        h, net = self.holder(), self.doc.net
        if h is None:
            return
        self.box.blockSignals(True)
        self.box.clear()
        got = P.selected(net, self.where)
        items = P.choices(net, self.where)
        for s in got:
            self.box.addItem(paper_line(s), ("paper", s.uid))
        for s in [s for s in items if s not in got][:LISTED]:
            self.box.addItem(paper_line(s), ("paper", s.uid))
        if self.box.count():
            self.box.insertSeparator(self.box.count())
        now = 0
        read = P.cited(net, self.where[1]) if self.where[0] == "node" and h.basis != G.NOT_KNOWN else None
        if not got:
            if read is not None:
                now = self._add(read.label(), ("stay", ""))
            elif h.basis == G.WORKED_OUT:
                now = self._add("Worked out", ("stay", ""))
            elif h.basis in (G.REPORTED, ""):
                now = self._add("No paper selected", ("stay", ""))
        guess = self._add("Just a guess", ("guess", ""))
        if h.basis == G.GUESS and not got and read is None:
            now = guess
        if self.where[0] == "node" and not h.parents or h.basis == G.NOT_KNOWN:
            unknown = self._add("Not known", ("unknown", ""))
            if h.basis == G.NOT_KNOWN and not got:
                now = unknown
        self._add("New paper…", ("new", ""))
        n = len(h.sources)
        if n:
            self._add(f"All papers ({n})…", ("all", ""))
        for i in range(self.box.count()):
            self.box.setItemData(i, self.box.itemText(i), Qt.ItemDataRole.ToolTipRole)
        self.box.setCurrentIndex(now)
        self.box.blockSignals(False)
        self.off.setVisible(bool(got) or read is not None)

    def _add(self, text, data) -> int:
        self.box.addItem(text, data)
        return self.box.count() - 1

    def _chosen(self, _i):
        what = self.box.currentData()
        h = self.holder()
        if h is None or not what:
            return
        kind, uid = what
        if kind == "paper":
            s = h.source_by_uid(uid)
            if s is not None and s not in P.selected(self.doc.net, self.where):
                select_paper(self.doc, self.where, s, self)
        elif kind == "guess":
            self.deselect()
        elif kind == "unknown":
            if P.drop(self.doc.net, self.where, G.NOT_KNOWN):
                self.doc.commit("Mark as not known", "structure")
        elif kind == "new":
            self.new_paper()
        elif kind == "all":
            self.all_papers()
        if self.holder() is not None:
            QTimer.singleShot(0, self._again)

    def _again(self):
        try:
            self.build()
        except RuntimeError:                # the page went away meanwhile
            pass

    def deselect(self):
        if P.drop(self.doc.net, self.where):
            self.doc.commit("Deselect the paper", "structure")
        if self.after is not None:
            self.after()


def select_paper(doc, where, source, parent=None) -> bool:
    """Let a study give the number. Asks only for what the study does not say. False when nothing changed (yet)."""
    net = doc.net
    where = tuple(where)
    if where[0] == "arc" and K.kind_of(source.measure) in ("odds", "risk") and not P.by_equation(net, where[2]):
        if net.nodes[where[1]].n != 2 or K.starting_chance(net, where[2]) is None or not net.arcs[where[1:]].used \
                and net.nodes[where[2]].basis == G.NOT_KNOWN:
            open_arrow_numbers(doc, where[1:], source, parent=parent)
            return False
    try:
        said = P.pick(net, where, source)
    except ModelError as e:
        doc.message.emit(str(e))
        return False
    doc.commit("Select a paper", "structure")
    doc.message.emit(" ".join([f"{source.label()} is now used. Ctrl+Z takes it back."] + said
                              + (["This paper is marked as RETRACTED."] if is_retracted(source) else [])))
    return True


def equation_label(net, nid: str) -> QLabel:
    """The equation as people read it: names, not identifiers."""
    n = net.nodes[nid]
    lab = QLabel(f"{n.name} = {D.ids_to_names(net, n.expression)}")
    lab.setObjectName("equation")
    lab.setWordWrap(True)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    lab.setStyleSheet(f"QLabel#equation {{ background: {T.PANEL}; border: 1px solid {T.BORDER}; border-radius: 6px; padding: 8px; }}")
    return lab


def _paper_note(s) -> str:
    return "  ·  ".join(x for x in (s.population, f"N = {s.n}" if s.n else "", s.location) if x)


class NodeNumber(QWidget):
    """A node's own number: how common it is in the population (or its equation, when that is what a paper gives)."""

    def __init__(self, doc, nid: str, new_paper, all_papers, parent=None):
        super().__init__(parent)
        self.doc, self.nid = doc, nid
        self.new_paper, self.all_papers = new_paper, all_papers
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(6)
        self.title = QLabel("")
        self.title.setProperty("role", "section")
        self.lay.addWidget(row(self.title, HelpButton("onepaper"), None, spacing=3))
        self.picker = PaperPicker(doc, ("node", nid), new_paper, all_papers, after=self.focus)
        self.lay.addWidget(self.picker)
        self.box = QWidget()
        self.body = QVBoxLayout(self.box)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(6)
        self.lay.addWidget(self.box)
        self.other = Fold("Another way", False, summary=lambda: "a table, causes one by one, an equation")
        self.other.body.setContentsMargins(0, 0, 0, 4)
        self.defn = DefinitionEditor(doc, nid)
        self.other.add(self.defn)
        self.lay.addWidget(self.other)
        self.edit = self.view = self.match = None
        self.build()

    @property
    def node(self):
        return self.doc.net.nodes.get(self.nid)

    def rename(self, new: str):
        self.nid = new
        self.picker.where = ("node", new)

    def build(self):
        clear_layout(self.body)
        self.edit = self.view = self.match = None
        n, net = self.node, self.doc.net
        if n is None or n.kind != CHANCE:
            return
        self.picker.build()
        got = P.selected(net, ("node", self.nid))
        s = got[0] if got else None
        form = P.form(self.doc.net, self.nid)
        self.title.setText({"share": "How common it is", "equation": "Its equation", "table": "Its table"}.get(form)
                           or f"How common it is without {net.nodes[n.parents[0]].name}")
        typed_in = G.is_input(net, n)               # a value somebody types in, such as an age: it needs no table
        if typed_in:
            self.title.setText("How common each value is")
        if s is not None and is_retracted(s):
            self.body.addWidget(warn("This paper is RETRACTED."))
        # with a paper selected there is nothing to type and nothing else to pick
        self.other.setVisible(s is None and P.cited(net, self.nid) is None)
        if form in ("share", "without") and not typed_in:
            self._share(n, s, form == "without")
        elif form == "equation":
            self._equation(n, s)
        elif s is not None:
            self.view = CptView(self.doc, self.nid, False)
            self.view.setFixedHeight(self.view.ideal_height(8) + 14)
            self.body.addWidget(self.view)
        self._wide_open(s is None and form in ("table", "equation") and not typed_in)
        if s is not None and _paper_note(s):
            self.body.addWidget(hint(_paper_note(s)))

    def _wide_open(self, on: bool):
        """The full editors are there at once when they are the only place this node's numbers can be typed."""
        for w in (self.other.button, self.other.summary):
            w.setVisible(not on)
        if on and not self.other.is_open():
            self.other.set_open(True)
        self._forced = on

    def _share(self, n, s, without: bool = False):
        net = self.doc.net
        yes = K.outcome(net, n.id)
        tied = n.def_type == DEF_EFFECTS and any(F.matters(net, n.id, p) for p in n.parents)
        base = K.starting_chance(net, n.id) if n.basis != G.NOT_KNOWN else None
        name = n.states[yes].label or n.states[yes].name
        of = ("of those without it" if without else "of the population") + ("" if name.lower() in ("yes", "present", "true", "positive", "1") else f": {name}")
        if s is not None and (s.equation or K.kind_of(s.measure) != "chance" or K.share(s)[0] is None):
            if s.short() or not s.quote:
                self.body.addWidget(big(s.short() or "No number", ""))
            else:                           # the number stands in the sentence and nobody has filled it in
                self.body.addWidget(hint(f"“{s.quote if len(s.quote) < 240 else s.quote[:240] + '…'}”"))
            if base is not None:
                self.body.addWidget(hint(f"The network uses {pct(base)}" + (" without any of its causes." if tied else ".")))
            return
        if s is not None:
            v, lo, hi = K.share(s)
            self.body.addWidget(big(pct(v), of, f"95% interval {range_text(lo, hi, pct)}" if lo is not None and hi is not None else ""))
            if tied and base is not None:
                self.body.addWidget(hint(f"{pct(base, 2)} without any of its causes, so that everybody together comes to {pct(v)}."
                                         if self._matches(v) is not False else f"{pct(base, 2)} without any of its causes."))
                if self._matches(v) is False:
                    now = float(self.doc.marginal(self.nid)[yes])
                    self.match = button("Match the paper", lambda: select_paper(self.doc, ("node", self.nid), s, self),
                                        tip="Work out the chance without any cause again, so that the network shows the paper's number")
                    self.body.addWidget(row(hint(f"With its arrows the network shows {pct(now)}."), self.match, None))
            elif base is not None and abs(base - v) > 1e-6:
                self.match = button("Use it", lambda: select_paper(self.doc, ("node", self.nid), s, self))
                self.body.addWidget(row(hint(f"The network uses {pct(base)}."), self.match, None))
            return
        read = P.cited(net, n.id) if without and base is not None else None
        if read is not None:
            self.body.addWidget(big(pct(base), of, ""))
            self.body.addWidget(hint("From the paper on the arrow, which gives both numbers."))
            return
        now = base
        if tied:
            m = self.doc.marginal(self.nid)
            now = float(m[yes]) if m is not None and not self.doc.net.evidence and self.doc.standing(self.nid) != G.UNKNOWN else None
            if now is not None and now != now:
                now = None
        self.edit = NumberEdit(True, "e.g. 8%", 90)
        self.edit.set_value(now)
        if now is not None:
            self.edit.setText(pct_text(float(f"{now:.4g}")))
            self.edit._shown = self.edit.text()
        self.edit.committed.connect(self._typed)
        self.edit.setToolTip(f"How common {n.name} is {f'without {net.nodes[n.parents[0]].name}' if without else 'in the whole population'}: 8%, 0.08 or 12/150")
        self.body.addWidget(row(self.edit, QLabel(of), None, spacing=6))
        if tied and base is not None:
            self.body.addWidget(hint(f"{pct(base, 2)} without any of its causes."))

    def _matches(self, v):
        """Does the network, with nothing entered, show the paper's share? None when that cannot be told now."""
        n = self.node
        m = self.doc.marginal(self.nid)
        if self.doc.net.evidence or self.doc.stale or m is None or self.doc.standing(self.nid) == G.UNKNOWN:
            return None
        x = float(m[K.outcome(self.doc.net, n.id)])
        return None if x != x else abs(x - v) <= max(5e-4, 0.01 * v)

    def _typed(self, v):
        n = self.node
        if n is None or v is None:
            return
        net = self.doc.net
        said = n.basis if n.basis != G.NOT_KNOWN else G.GUESS
        try:
            P.set_share(net, n.id, v)
        except ModelError as e:
            self.doc.message.emit(str(e))
            QTimer.singleShot(0, self.build)
            return
        P.drop(net, ("node", n.id), said if said != G.REPORTED else "")
        self.doc.commit("Type how common it is", "structure")

    def _equation(self, n, s):
        self.body.addWidget(equation_label(self.doc.net, n.id)) if n.expression else None
        if can_graph() and n.parents and n.expression:
            self.graph = button("Show graph", lambda: show_graph(self.doc, self.nid, None, self.window()),
                                tip="Draw the equation, and lay data points with error bars beside it")
            self.body.addWidget(row(self.graph, None))

    def focus(self):
        """After a paper was let go: put the cursor where the number can be typed."""
        QTimer.singleShot(0, self._focus)

    def _focus(self):
        try:
            if self.edit is not None:
                self.edit.setFocus()
                self.edit.selectAll()
        except RuntimeError:
            pass


class LinkRows(QWidget):
    """What changes this node and what it changes: one line for each arrow, with its number. A click opens the arrow."""

    MANY = 8

    def __init__(self, doc, nid: str, up: bool, open_arc, parent=None):
        super().__init__(parent)
        self.doc, self.nid, self.up, self.open_arc = doc, nid, up, open_arc
        self.all = False
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(2)
        self.build()

    def build(self):
        clear_layout(self.lay)
        net = self.doc.net
        if self.nid not in net.nodes:
            return
        i = 1 if self.up else 0
        arcs = [a for a in net.arcs_of(self.nid) if a.key[i] == self.nid and not a.maybe]
        counted, noted = [a for a in arcs if a.used], [a for a in arcs if not a.used]
        self.rows = []
        shown = counted if self.all else counted[:self.MANY]
        for a in shown:
            self.lay.addWidget(self._line(a, 1 - i))
        rest = len(counted) - len(shown)
        if noted and self.all:
            self.lay.addWidget(hint("Not in the calculation:"))
            for a in noted:
                self.lay.addWidget(self._line(a, 1 - i))
        elif rest or noted:
            text = " and ".join(x for x in (f"{rest} more" if rest else "", f"{len(noted)} not in the calculation" if noted else "") if x)
            self.lay.addWidget(row(link(f"{text}…", self._more, "Show them all"), None))
        self.count = len(arcs)

    def _more(self):
        self.all = True
        QTimer.singleShot(0, self.build)

    def _line(self, a, other):
        net = self.doc.net
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        name = link(net.nodes[a.key[other]].name, lambda _=False, k=a.key: self.open_arc(k), "Open this arrow: its number and its papers")
        name.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        name.setMaximumWidth(210)
        text, bad = arrow_number(net, a)
        value = ElidedLabel(text)
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        value.setStyleSheet(f"color: {T.BAD if bad else T.TEXT_2};")
        h.addWidget(name)
        h.addWidget(value, 1)
        self.rows.append((a.key, text))
        return w


def arrow_number(net, a) -> tuple[str, bool]:
    """(the number of an arrow in a few words, is it missing or a guess)."""
    c = net.nodes[a.child]
    if c.kind != CHANCE:
        return "", False
    if not a.used:
        n = len(a.sources)
        return f"{n} paper{'s' if n != 1 else ''}" if n else "no number", False
    if a.basis == G.NOT_KNOWN:
        return "no number yet", True
    guess = " · guess" if a.basis == G.GUESS else ""
    if c.def_type == DEF_EXPR:
        return "in the equation" + guess, bool(guess)
    if F.matters(net, a.child, a.parent) is False:
        return "no number yet", True
    e = P.effect_of(net, a.parent, a.child)
    if e:
        word = "OR" if e[0]["kind"] == "odds" else "RR"
        vals = [x["v"] for x in e]
        text = f"{word} {num(vals[0])}" if len(vals) == 1 else f"{word} {num(min(vals))} to {num(max(vals))}"
        return text + (" · depends" if RU.of_arrow(net, a.parent, a.child) else "") + guess, bool(guess)
    if RU.of_arrow(net, a.parent, a.child) or RU.decides(net, a.parent, a.child):
        return "decides a number" + guess, bool(guess)
    p = net.nodes[a.parent]
    if c.def_type == DEF_TABLE and c.n == 2 and p.n == 2 and c.parents == [a.parent] and c.basis != G.NOT_KNOWN:
        yes, there, gone = K.outcome(net, c.id), K.present_state(net, p.id), D.absent_state(p)
        t = D.full_cpt(net, c)
        return f"{pct(float(t[gone, yes]))} → {pct(float(t[there, yes]))}{guess}", bool(guess)
    return "in its table" + guess, bool(guess)


class ArrowNumber(QWidget):
    """An arrow's own number: how much the first node changes the second."""

    def __init__(self, doc, key, new_paper, all_papers, open_node, set_used, parent=None):
        super().__init__(parent)
        self.doc, self.key = doc, tuple(key)
        self.new_paper, self.all_papers, self.open_node, self.set_used = new_paper, all_papers, open_node, set_used
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(6)
        self.picker = PaperPicker(doc, ("arc",) + self.key, new_paper, all_papers)
        self.lay.addWidget(self.picker)
        self.box = QWidget()
        self.body = QVBoxLayout(self.box)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(6)
        self.lay.addWidget(self.box)
        self.rules = RuleRows(doc, self.key)
        self.lay.addWidget(self.rules)
        self.build()

    def refresh_rules(self):
        self.rules.build()

    def rename(self, key):
        self.key = tuple(key)
        self.rules.key = self.key
        self.picker.where = ("arc",) + self.key

    def build(self):
        clear_layout(self.body)
        net = self.doc.net
        a = net.arcs.get(self.key)
        self.rules.build()
        self.change = None
        if a is None or a.maybe:
            return
        p, c = net.nodes[a.parent], net.nodes[a.child]
        self.picker.build()
        got = P.selected(net, ("arc",) + self.key)
        # the numbers of an equation, of a decision or a score, or of a big table are not the arrow's own
        elsewhere = c.kind != CHANCE or c.def_type == DEF_EXPR and a.used or bool(K.why_not(net, *self.key)) and not got
        self.picker.setVisible(not elsewhere)
        if elsewhere:
            if c.kind != CHANCE:
                self.body.addWidget(reading(f"{p.name} is an input to {c.name}."))
                return
            if c.def_type == DEF_EXPR:
                eq = P.selected(net, ("node", c.id))
                self.body.addWidget(reading(f"{p.name} is part of the equation of {c.name}" + (f" ({eq[0].label()})." if eq else ".")))
                self.body.addWidget(equation_label(net, c.id))
                buttons = [button(f"Open {c.name}", lambda: self.open_node(c.id))]
                if can_graph():
                    buttons.insert(0, button("Show graph", lambda: show_graph(self.doc, c.id, p.id, self.window()),
                                             tip=f"{c.name} along {p.name}, with data points and error bars"))
                self.body.addWidget(row(*buttons, None))
                return
            self.body.addWidget(reading(f"The numbers are in the table of {c.name}: one row for each state of {p.name}."))
            self.body.addWidget(row(button(f"Open {c.name}", lambda: self.open_node(c.id)), None))
            if not a.used:
                self._unused()
            return
        for s in got:
            self._paper(net, s)
        if got:
            said = P.differs(net, ("arc",) + self.key)
            if said and a.used:
                left = bool(a.overlap.get("paper")) and O.in_force(net, *self.key)
                self.body.addWidget(hint(f"In the calculation: {said}" + (". That is what is left for this arrow; the rest goes through other nodes, and "
                                         "the whole network gives the paper's number." if left else ".")))
            if not a.used:
                self._unused(got[0])
            return
        if not a.used:
            self._unused()
            return
        flat = F.matters(net, a.child, a.parent) is False
        e = P.effect_of(net, *self.key)
        if flat:
            self.body.addWidget(warn("No number yet, so it changes nothing."))
        elif e:
            for x in e:
                level = p.states[p.state_index(x["level"])]
                many = f"{level.label or level.name}: " if p.n > 2 else ""
                self.body.addWidget(big(num(x["v"]), f"{many}{RATIO[x['kind']].lower()}",
                                        f"95% interval {range_text(x['lo'], x['hi'])}" if x["lo"] is not None and x["hi"] is not None else ""))
        elif RU.decides(net, *self.key):
            self.body.addWidget(reading("No number of its own."))
        if not K.why_not(net, *self.key):
            self.change = button("Type a number…" if flat else "Change it…", self._type, primary=flat,
                                 tip=f"How much {p.name} changes {c.name}: a ratio, or the chance with it")
            self.body.addWidget(row(self.change, None))

    def _unused(self, s=None):
        self.body.addWidget(reading("Not in the calculation: it changes no number."))
        if s is not None:
            self.body.addWidget(row(button("Use it", lambda: select_paper(self.doc, ("arc",) + self.key, s, self)), None))
        elif self.set_used is not None:
            self.change = button("Use the arrow", lambda: self.set_used(True))
            self.body.addWidget(row(self.change, None))

    def _type(self):
        open_arrow_numbers(self.doc, self.key, parent=self)

    def _paper(self, net, s):
        p, c = net.nodes[self.key[0]], net.nodes[self.key[1]]
        kind = K.kind_of(s.measure)
        if is_retracted(s):
            self.body.addWidget(warn("This paper is RETRACTED."))
        if kind in ("chance", "sensitivity", "specificity") and K.share(s)[0] is not None:
            v, lo, hi = K.share(s)
            level = p.states[K.present_state(net, p.id) if kind != "specificity" else D.absent_state(p)]
            what = {"chance": f"have {c.name} when {p.name} is {level.label or level.name}",
                    "sensitivity": f"sensitivity: {c.name} finds {p.name}",
                    "specificity": f"specificity: {c.name} is negative without {p.name}"}[kind]
            self.body.addWidget(big(pct(v), what, f"95% interval {range_text(lo, hi, pct)}" if lo is not None and hi is not None else ""))
        else:
            v, lo, hi = s.number()
            word = RATIO.get(kind, "")
            if kind == "risk" and K.like_rr(s.measure):
                word = "Hazard ratio" if any(x in s.measure.lower() for x in ("hr", "hazard")) else s.measure
            self.body.addWidget(big(num(v) if v is not None else s.value or "No number", (word or s.measure).lower() if word else s.measure,
                                    f"95% interval {range_text(lo, hi)}" if lo is not None and hi is not None else ""))
        if _paper_note(s):
            self.body.addWidget(hint(_paper_note(s)))
