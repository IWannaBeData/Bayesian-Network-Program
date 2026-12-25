"""What the network knows and does not know, on the pages of the Inspector: where a number stands, what an answer rests
on, entering an exact value (hemoglobin = 9.5), the values an equation needs, how many papers there are and
whether they agree, and the list of gaps."""
from __future__ import annotations

import html
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ..core import agree as AG
from ..core import definitions as D
from ..core import gaps as G
from ..core import medical as MD
from ..core.model import CHANCE, DEF_EXPR, GENERAL_TYPES
from . import theme as T
from .charts import pct
from .panels import Panel, make_table
from .widgets import FlowLayout, HelpButton, bus, button, clear_layout, fmt, hint, link, reading, row, warn

BASIS_NAMES = [("", "Not said"), (G.REPORTED, "Reported in a study"), (G.WORKED_OUT, "Worked out from studies"),
               (G.GUESS, "A guess"), (G.NOT_KNOWN, "Not known")]


def show(w: QWidget, on: bool):
    """Show or hide a part of a page. While it is still being made it has no parent, and showing it then would open it
    as a window of its own for an instant; it is shown with its page anyway."""
    if not on or w.parentWidget() is not None or w.isVisible():
        w.setVisible(on)


def _name(net, nid) -> str:
    return net.nodes[nid].name if nid in net.nodes else str(nid)


def number_in(text: str):
    """The number typed in a box ("9.5", "9,5", "1,200", "9.5 g/dL"), or None."""
    t = str(text or "").strip().replace("\u2212", "-")
    if re.match(r"^[-+]?\d+,\d{1,2}(?!\d)", t):
        t = t.replace(",", ".", 1)                  # a decimal comma
    m = re.match(r"^[-+]?(\d[\d,]*\.?\d*|\.\d+)(e[-+]?\d+)?", t, re.I)
    try:
        return float(m.group(0).replace(",", "")) if m else None
    except ValueError:
        return None


def outside(n, value) -> str:
    """A warning when a value lies outside what the study behind the node covered, else ""."""
    span = n.studied()
    if span is None or value is None or span[0] <= value <= span[1]:
        return ""
    unit = f" {n.unit}" if n.unit else ""
    return (f"{value:g}{unit} is outside the values {'studied' if n.studied_range else 'this node covers'} "
            f"({span[0]:g} to {span[1]:g}{unit}), so what follows from it is a stretch.")


def risk_words(p: float) -> str:
    """0.231 -> "23.1%, about 1 in 4, odds 0.3" """
    if p != p:
        return "–"
    out = pct(p, 1)
    if 0 < p < 0.5:
        k = 1 / p
        out += f", about 1 in {k:,.0f}" if k >= 2.5 else ", nearly 1 in 2"
    if 0 < p < 1:
        out += f", odds {fmt(p / (1 - p), 3)}"
    return out


class ValueBox(QWidget):
    """A box for the exact number of a node whose states are numbers or ranges."""

    def __init__(self, doc, nid: str, parent=None, width: int = 96):
        super().__init__(parent)
        self.doc, self.nid = doc, nid
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        self.edit = QLineEdit()
        self.edit.setFixedWidth(width)
        self.edit.setAccessibleName("Exact value")
        self.edit.returnPressed.connect(self.enter)
        self.edit.editingFinished.connect(self.enter)
        self.unit = QLabel()
        self.unit.setProperty("role", "hint")
        lay.addWidget(self.edit)
        lay.addWidget(self.unit)
        self.refresh()

    @property
    def node(self):
        return self.doc.net.nodes.get(self.nid)

    def shown(self) -> str:
        v = (self.doc.net.evidence.get(self.nid) or {}).get("value")
        return "" if v is None else f"{v:.10g}"

    def enter(self):
        text = self.edit.text().strip()
        if self.node is None or text == self.shown():
            return
        if not text:
            self.doc.set_value(self.nid, None)
            return
        v = number_in(text)
        if v is None:
            self.doc.message.emit(f"“{text}” is not a number.")
            self.edit.setText(self.shown())
            return
        self.edit.setText(f"{v:.10g}")
        if self.edit.text() != self.shown():
            self.doc.set_value(self.nid, v)

    def refresh(self):
        n = self.node
        if n is None:
            return
        self.unit.setText(n.unit)
        self.unit.setVisible(bool(n.unit))
        span = n.studied()
        self.edit.setPlaceholderText(f"{span[0]:g} to {span[1]:g}" if span else "number")
        self.edit.setToolTip("Type the exact value and press Enter. Equations below this node use the number itself.\n"
                             "Empty the box to take it back.")
        if not self.edit.hasFocus() or not self.edit.isModified() or self.shown():
            self.edit.setText(self.shown())


class ValueRow(QWidget):
    """"Exact value [9.5] g/dL" on a node's page."""

    def __init__(self, doc, nid: str):
        super().__init__()
        self.box = ValueBox(doc, nid)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 2)
        lay.setSpacing(3)
        lay.addWidget(row(QLabel("Exact value"), self.box, None, HelpButton("values")))
        self.warn = warn("")
        lay.addWidget(self.warn)
        self.refresh()

    def refresh(self):
        n = self.box.node
        if n is None:
            return
        show(self, n.kind == CHANCE and n.measured())
        self.box.refresh()
        text = outside(n, (self.box.doc.net.evidence.get(n.id) or {}).get("value"))
        self.warn.setText(text)
        self.warn.setVisible(bool(text))


class PatientValues(QWidget):
    """The things a node depends on, each with a place to enter it, and what follows: risk, odds, 1 in N."""

    def __init__(self, doc, nid: str):
        super().__init__()
        self.doc, self.nid = doc, nid
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 2)
        self.lay.setSpacing(5)
        self._shape = None
        self.inputs = {}
        self.build()

    @property
    def node(self):
        return self.doc.net.nodes.get(self.nid)

    @staticmethod
    def fits(net, n) -> bool:
        return n is not None and n.kind == CHANCE and bool(n.parents) and (
            n.def_type == DEF_EXPR or any(net.nodes[p].measured() for p in n.parents if p in net.nodes))

    def build(self):
        n, net = self.node, self.doc.net
        if n is None:
            return
        self._shape = self.shape()
        clear_layout(self.lay)
        self.inputs = {}
        grid_w = QWidget()
        g = QGridLayout(grid_w)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(4)
        g.setColumnStretch(1, 1)
        for i, pid in enumerate(n.parents):
            p = net.nodes[pid]
            lab = QLabel(p.name)
            lab.setWordWrap(True)
            g.addWidget(lab, i, 0)
            if p.measured():
                w = ValueBox(self.doc, pid)
            else:
                w = QComboBox()
                w.addItem("Not entered", None)
                for s in p.states:
                    w.addItem(s.label or s.name, s.name)
                w.setMinimumWidth(96)
                w.setAccessibleName(p.name)
                w.activated.connect(lambda _i, w=w, pid=pid: self._pick(pid, w.currentData()))
            self.inputs[pid] = w
            g.addWidget(w, i, 1, Qt.AlignmentFlag.AlignLeft)
        self.lay.addWidget(grid_w)
        self.answer = reading("")
        self.answer.setTextFormat(Qt.TextFormat.RichText)
        self.answer.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lay.addWidget(self.answer)
        self.warn = warn("")
        self.lay.addWidget(self.warn)
        self.refresh()

    def shape(self):
        n, net = self.node, self.doc.net
        return None if n is None else tuple(
            (p, net.nodes[p].name, net.nodes[p].unit, tuple((s.name, s.label, s.lo, s.hi, s.value) for s in net.nodes[p].states))
            for p in n.parents)

    def _pick(self, pid, state):
        self.doc.set_evidence(pid, None if state is None else "hard", state)

    def refresh(self):
        n, net = self.node, self.doc.net
        if n is None:
            return
        if self._shape != self.shape():
            self.build()
            return
        missing, warnings = [], []
        for pid, w in self.inputs.items():
            ev = net.evidence.get(pid) or {}
            if isinstance(w, ValueBox):
                w.refresh()
                t = outside(net.nodes[pid], ev.get("value"))
                if t:
                    warnings.append(t)
            else:
                w.setCurrentIndex(max(0, w.findData(ev.get("state") if ev.get("kind", "hard") != "soft" else None)))
            if not ev:
                missing.append(net.nodes[pid].name)
        m = self.doc.marginal(self.nid)
        if m is None or len(m) != n.n or m[0] != m[0]:
            self.answer.setText(("Enter " + html.escape(", ".join(missing)) + " to see the answer.") if missing
                                else "The answer is not known: see above for what it waits for.")
        else:
            show = [(n.states[0], float(m[0]))] if n.n == 2 else [(s, float(x)) for s, x in zip(n.states, m)]
            text = "<br>".join(f"{html.escape(n.name)} = {html.escape(s.label or s.name)}: <b>{html.escape(risk_words(p))}</b>"
                               for s, p in show)
            if missing:
                text += f"<br><span style='color:{T.TEXT_2}'>Averaged over {html.escape(', '.join(missing))}, not entered.</span>"
            else:
                worked = self.worked()
                if self.number is not None:     # the number itself says more than a row of 0% and 100%
                    text = f"{html.escape(n.name)} = <b>{self.number:.4g}{html.escape(' ' + n.unit if n.unit else '')}</b>"
                if worked:
                    text += f"<br><span style='color:{T.TEXT_2}'>{html.escape(worked)}</span>"
            self.answer.setText(text)
        self.warn.setText(" ".join(warnings))
        self.warn.setVisible(bool(warnings))

    def worked(self) -> str:
        """The equation with the entered numbers in place of the names."""
        n, net = self.node, self.doc.net
        self.number = None              # what an equation for a measurement gives, such as 8.96 %
        if n.def_type != DEF_EXPR or not n.expression or len(n.expression) > 400 or "\n" in n.expression.strip():
            return ""
        values, numbers = {}, {}
        for pid in n.parents:
            ev = net.evidence.get(pid) or {}
            v = ev.get("value")
            if v is None and ev.get("kind", "hard") != "soft" and ev.get("state") is not None:
                nums = net.nodes[pid].state_values()
                if nums is None:
                    return ""
                v = float(nums[net.nodes[pid].state_index(ev["state"])])
            if v is None:
                return ""
            numbers[pid], values[pid] = v, f"{v:g}" if v >= 0 else f"({v:g})"
        self.number = D.expression_number(net, n, numbers)
        return "Worked out as " + re.sub(r"[A-Za-z_]\w*", lambda t: values.get(t.group(0), t.group(0)), n.expression.strip())


class StandingNote(QWidget):
    """Says that an answer is not known, a guess, or assumes something, what it waits for, and offers the way out."""

    def __init__(self, doc, nid: str, go, go_arc, enter):
        super().__init__()
        self.doc, self.nid, self.go, self.go_arc, self.enter = doc, nid, go, go_arc, enter
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 2)
        self.lay.setSpacing(4)
        self.kind = "known"
        self._said = None

    def refresh(self):
        doc, net = self.doc, self.doc.net
        n = net.nodes.get(self.nid)
        if n is None or n.kind != CHANCE:
            show(self, False)
            return
        self.kind = doc.standing(self.nid)
        own = n.basis if n.basis in (G.NOT_KNOWN, G.GUESS) else ""
        if self.kind == "known" and not own:
            self._said = None
            show(self, False)
            return
        rests = G.rests_on(net, self.nid) if self.kind != "known" else {G.UNKNOWN: [], G.GUESS: [], G.ASSUMES: [], G.OPEN: []}
        said = (self.kind, own, n.basis_note, n.name, tuple((k, tuple(v)) for k, v in rests.items()),
                net.struct_rev, net.param_rev, net.evid_rev)
        if said == self._said:
            return
        self._said = said
        clear_layout(self.lay)
        name = n.name
        if self.kind == G.UNKNOWN:
            others = [i for i in rests[G.UNKNOWN] if i != self.nid]
            if G.is_input(net, n):
                self.lay.addWidget(self._lead("Not entered yet", "Type or pick its value above. An equation reads it.", calm=True))
                show(self, True)
                return
            if own == G.NOT_KNOWN:
                self.lay.addWidget(self._lead("Not known", G.what_number(net, n)))
                if others:
                    self._links("It also waits for", others)
            else:
                self.lay.addWidget(self._lead("Not known", f"{name} rests on numbers nobody has given yet."))
                self._links("It waits for", others, rests[G.OPEN])
            if not doc.heavy() and len(rests[G.UNKNOWN]) <= 4:
                b = G.bounds(net, self.nid)
                if b and b[0][1] - b[0][0] < 0.98:
                    s = n.states[0]
                    self.lay.addWidget(hint(f"Whatever the missing numbers are, {name} = {s.label or s.name} lies between "
                                            f"{pct(b[0][0])} and {pct(b[0][1])}."))
        elif self.kind == G.GUESS:
            self.lay.addWidget(self._lead("Rests on a guess", n.basis_note if own else ""))
            self._links("The guess is in", [i for i in rests[G.GUESS] if i != self.nid])
        elif self.kind == G.ASSUMES:
            if rests[G.ASSUMES]:
                it = "it" if len(rests[G.ASSUMES]) == 1 else "them"
                self.lay.addWidget(self._lead("Assumes: " + G.some([G.assumed_words(net, i) for i in rests[G.ASSUMES]]),
                                              f"Nobody gave a rate for {it}. Set {it} to see the difference."))
                self._links("Go to", rests[G.ASSUMES])
            if rests[G.OPEN]:
                self.lay.addWidget(self._lead("Leaves out: " + G.some([G.arrow_name(net, k) for k in rests[G.OPEN]]),
                                              f"Nobody gave a number for {'it' if len(rests[G.OPEN]) == 1 else 'them'} yet."))
                self._links("Go to", [], rests[G.OPEN])
        elif own == G.GUESS:
            self.lay.addWidget(self._lead("Its number is a guess", n.basis_note))
        elif own == G.NOT_KNOWN:
            text = "You entered it, so nothing waits for that now." if self.nid in net.evidence else \
                G.what_number(net, n) + " With what you entered it is not needed."
            self.lay.addWidget(self._lead("Something is missing", text))
        if own == G.NOT_KNOWN:
            even = "50/50 is right" if n.n == 2 else "All equally likely is right"
            box = QWidget()
            fl = FlowLayout(box, 6)
            fl.addWidget(button("Enter its number", self.enter, tip="Go to the place where this node's numbers are typed"))
            left, rows = G.even_rows(net, n)
            if left:
                even = even if left == rows else "50/50 is right for the empty rows" if n.n == 2 else "Even is right for the empty rows"
                fl.addWidget(link(even, lambda: self.doc.set_basis(self.nid, ""),
                                  "Use this when the states really are equally likely, such as a coin"))
            self.lay.addWidget(box)
        show(self, True)

    def _lead(self, head: str, text: str, calm: bool = False) -> QLabel:
        lab = QLabel(f"<b>{html.escape(head)}.</b>" + (f" {html.escape(text)}" if text else ""))
        lab.setObjectName("standingNote")
        lab.setWordWrap(True)
        col = T.ACCENT if calm else T.BAD if self.kind == G.UNKNOWN else T.WARN if self.kind in (G.GUESS, G.ASSUMES) else T.BORDER_STRONG
        lab.setStyleSheet(f"QLabel#standingNote {{ border-left: 3px solid {col}; padding: 2px 0 2px 8px; }}")
        return lab

    def _links(self, text: str, ids, arrows=()):
        if not ids and not arrows:
            return
        box = QWidget()
        fl = FlowLayout(box, 6)
        fl.addWidget(hint(text + ":"))
        for i in ids[:6]:
            fl.addWidget(link(_name(self.doc.net, i), lambda _=False, i=i: self.go(i), "Go to this node"))
        for k in arrows[:max(0, 6 - len(ids))]:
            fl.addWidget(link(G.arrow_name(self.doc.net, k), lambda _=False, k=k: self.go_arc(k), "Go to this arrow"))
        if len(ids) + len(arrows) > 6:
            fl.addWidget(hint(f"and {len(ids) + len(arrows) - 6} more"))
        self.lay.addWidget(box)


class BasisRow(QWidget):
    """"This number is: reported / worked out / a guess / not known", with a line for how."""

    def __init__(self, doc, nid: str):
        super().__init__()
        self.doc, self.nid = doc, nid
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(4)
        self.pick = QComboBox()
        for v, t in BASIS_NAMES:
            self.pick.addItem(t, v)
        self.pick.activated.connect(lambda _i: self.doc.set_basis(self.nid, self.pick.currentData()))
        lay.addWidget(row(QLabel("These numbers are"), self.pick, HelpButton("notknown"), None, spacing=5))
        self.note = QLineEdit()
        self.note.setPlaceholderText("How it was worked out or guessed")
        self.note.editingFinished.connect(self._noted)
        lay.addWidget(self.note)
        self.origin = hint("")
        lay.addWidget(self.origin)
        self.assume = QComboBox()
        self.assume.setToolTip("While nobody knows how common this is and you have not set it, the nodes below it are\n"
                               "worked out as if it were in this state, and they say so.")
        self.assume.activated.connect(self._assumed)
        self.assume_row = row(QLabel("Until it is set, assume"), self.assume, None, spacing=5)
        lay.addWidget(self.assume_row)
        self.refresh()

    def _noted(self):
        n = self.doc.net.nodes.get(self.nid)
        if n is not None:
            self.doc.set_basis(self.nid, n.basis, self.note.text().strip())

    def _assumed(self, _i):
        n = self.doc.net.nodes.get(self.nid)
        state = self.assume.currentData()
        if n is not None and n.reference != state:
            n.reference = state
            self.doc.net.touch_params(n)
            self.doc.commit("Change what is assumed", "params")

    def refresh(self):
        n = self.doc.net.nodes.get(self.nid)
        if n is None:
            return
        show(self, n.kind == CHANCE)
        self.assume_row.setVisible(n.basis == G.NOT_KNOWN and (not n.parents or G.bare(self.doc.net, n)) and bool(self.doc.net.children(n.id)))
        self.assume.clear()
        said, n.reference = n.reference, ""
        i = G.absent_level(self.doc.net, n)
        n.reference = said
        self.assume.addItem(f"{n.states[i].label or n.states[i].name} (automatic)" if i is not None else "nothing", "")
        for s in n.states:
            self.assume.addItem(s.label or s.name, s.name)
        self.assume.setCurrentIndex(max(0, self.assume.findData(said)))
        self.pick.setCurrentIndex(max(0, self.pick.findData(n.basis)))
        if not self.note.hasFocus():
            self.note.setText(n.basis_note)
            self.note.setCursorPosition(0)
            self.note.setToolTip(n.basis_note)
        self.note.setVisible(bool(n.basis_note) or n.basis in (G.GUESS, G.WORKED_OUT))
        self.origin.setText(f"From: {study_name(n, self.doc.net)}" if n.basis_from else "")
        self.origin.setVisible(bool(n.basis_from))


def impact_words(src) -> str:
    """The journal's impact factor; an estimate always says that it is one."""
    if src.impact_factor:
        return f"impact factor {src.impact_factor}"
    return f"impact factor about {src.impact_estimate} (an estimate)" if src.impact_estimate else ""


def papers_text(holder, net) -> tuple[str, str]:
    """(one line on the papers and the one in use, the same with the studies that clash)."""
    info = AG.summary(holder, net)
    text = AG.line(info)
    if not text:
        return "", ""
    u = info["used"]
    if u is not None:
        text += f" In use: {u.label()}{' (' + u.short() + ')' if u.short() else ''}."
    elif info["top"] is not None and info["papers"] > 1:
        text += f" Ranked first: {info['top'].label()}. None is in use yet."
    more = []
    if info["why"]:
        more.append("Why this one: " + info["why"])
    for a, b in info["clashes"][:8]:
        more.append(f"{a.label()} ({a.short()}) against {b.label()} ({b.short()})")
    if len(info["clashes"]) > 8:
        more.append(f"and {len(info['clashes']) - 8} more pairs")
    return text, "\n".join(more)


def study_name(n, net) -> str:
    """The study a node's number comes from by its name, looked up on the node and its arrows; its ID when not there."""
    for h in [n] + net.arcs_of(n.id):
        s = h.source_by_uid(n.basis_from)
        if s is not None:
            return f"{s.label()}{' (' + s.short() + ')' if s.short() else ''}"
    return n.basis_from


def arrows_text(n, net) -> str:
    """What the arrows of a node add: "With its arrows: 57 papers, 85 numbers. On 2 of 3 arrows the papers disagree." """
    arcs = [a for a in net.arcs_of(n.id) if a.sources]
    if not arcs:
        return ""
    every = [s for h in [n] + arcs for s in h.sources]
    papers, numbers = len(AG.papers(every)), len(every)
    text = ("With its arrows: " if n.sources else "On its arrows: ") + f"{papers:,} paper{'s' if papers != 1 else ''}"
    text += f", {numbers:,} numbers." if numbers != papers else "."
    clash = [a for a in arcs if AG.summary(a, net)["state"] == AG.DISAGREE]
    if clash:
        text += (" They disagree." if len(arcs) == 1 else f" On {len(clash)} of {len(arcs)} arrows the papers disagree.")
    return text


class PapersLine(QWidget):
    """"5 papers. They disagree. In use: Smith 2021 (OR 1.4)." On a node also what its arrows add."""

    def __init__(self, doc, resolver, open_=None):
        super().__init__()
        self.doc, self.resolver = doc, resolver
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.text = hint("")
        lay.addWidget(self.text, 1)
        if open_ is not None:
            lay.addWidget(link("See them", open_, "The studies, the one in use on top of the ranking you chose"),
                          0, Qt.AlignmentFlag.AlignTop)
        self.refresh()

    def refresh(self):
        h = self.resolver()
        text, more = papers_text(h, self.doc.net) if h is not None and h.sources else ("", "")
        if h is not None and hasattr(h, "parents"):
            text = "\n".join(t for t in (text, arrows_text(h, self.doc.net)) if t)
        self.text.setText(text)
        self.text.setToolTip(more)
        show(self, bool(text))


class TypePicker(QComboBox):
    """What kind of thing this is: a cause, a sign, a test, an outcome… Your own words are kept."""

    def __init__(self, doc, resolver):
        super().__init__()
        self.doc, self.resolver = doc, resolver
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._medical = None
        self.setToolTip("What kind of thing this is. Pick one or type your own. The Outline groups the nodes by it.")
        self.lineEdit().editingFinished.connect(self._set)
        self.activated.connect(lambda _i: self._set())
        self.refresh()

    def wheelEvent(self, ev):
        ev.ignore()                     # scrolling the page must not change the type

    def _set(self):
        h = self.resolver()
        text = self.currentText().strip()
        if h is None or text == MD.kind(h, bool(self._medical)):
            return
        if self._medical:
            h.diagnostic_type = MD.clean(text)      # empty: worked out again from what else is known of the node
        else:
            h.evidence_type = text
        self.doc.commit("Set type", "info")

    def refresh(self):
        h = self.resolver()
        medical = MD.is_on(self.doc.net)
        if medical != self._medical:
            self._medical = medical
            self.clear()
            self.addItems(["", *MD.TYPES] if medical else GENERAL_TYPES)
            for i, tip in enumerate(MD.TYPES.values() if medical else (), 1):
                self.setItemData(i, tip, Qt.ItemDataRole.ToolTipRole)
            self.lineEdit().setPlaceholderText("Type")
        if h is not None and not self.lineEdit().hasFocus():
            self.setCurrentText(MD.kind(h, medical))


# ------------------------------------------------------------------ the list of gaps

class GapsPanel(Panel):
    """Everything that is missing or uncertain, what matters most first. Click a line to go there."""
    open_arc = Signal(object)

    def __init__(self, doc):
        super().__init__(doc)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        self.kind = QComboBox()
        self.kind.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.kind.activated.connect(lambda _i: self._show())
        self.absent = QCheckBox("Leave out what has no number")
        self.absent.setToolTip("On: a node nobody has a rate for counts as absent until you set it, an arrow without a number changes nothing,\n"
                               "and the answers say so (*). Off: such an answer stays not known.")
        self.absent.clicked.connect(self._assume)
        lay.addWidget(row(QLabel("Show"), self.kind, None, self.absent, HelpButton("notknown")))
        self.head = reading("")
        lay.addWidget(self.head)
        self.table = make_table(["Where", "What is missing", "Kind", "Answers waiting"], 1)
        for c in (0, 2, 3):
            self.table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 200)
        self.table.setColumnWidth(2, 130)
        self.table.setColumnWidth(3, 110)
        self.table.setWordWrap(True)
        self.table.cellClicked.connect(self._clicked)
        lay.addWidget(self.table, 1)
        self.rows = []

    def refresh(self):
        self.rows = G.gaps(self.doc.net)
        self.absent.setChecked(self.doc.net.settings.get("assume_absent") is not False)
        counts = {}
        for g in self.rows:
            counts[g["kind"]] = counts.get(g["kind"], 0) + 1
        was = self.kind.currentData()
        self.kind.clear()
        self.kind.addItem(f"Everything ({len(self.rows):,})", None)
        for k, t in G.KINDS.items():
            if counts.get(k):
                self.kind.addItem(f"{t} ({counts[k]:,})", k)
        self.kind.setCurrentIndex(max(0, self.kind.findData(was)))
        blank = sum(1 for i in self.doc.net.nodes if self.doc.standing(i) == G.UNKNOWN)
        total = sum(1 for n in self.doc.net.nodes.values() if n.kind == CHANCE)
        if not self.rows:
            self.head.setText("The network is empty." if not total else "Nothing is missing. Type the values the equations ask for to see "
                              "their answers." if blank else "Nothing is missing.")
        elif blank:
            self.head.setText(f"{blank:,} of {total:,} answers are not known yet. Start at the top: the first lines unlock the most answers.")
        else:
            self.head.setText("Every node has an answer. These lines say what is still weak.")
        self._show()

    LIMIT = 2000

    def _show(self):
        k = self.kind.currentData()
        shown = [g for g in self.rows if k is None or g["kind"] == k][:self.LIMIT]
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(shown))
        colors = {"number": T.BAD, "guess": T.WARN}
        for i, g in enumerate(shown):
            for c, text in enumerate((g["name"], g["text"], G.KINDS[g["kind"]], "" if not g["blocks"] else f"{g['blocks']:,}")):
                it = QTableWidgetItem(text)
                it.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
                it.setToolTip(text)
                if c == 0:
                    it.setData(Qt.ItemDataRole.UserRole, list(g["where"]))
                if c == 2 and g["kind"] in colors:
                    it.setForeground(T.qc(colors[g["kind"]]))
                self.table.setItem(i, c, it)
        if len(shown) <= 300:                       # what is missing is a sentence: give it the lines it needs
            self.table.resizeRowsToContents()

    def _clicked(self, r, _c):
        it = self.table.item(r, 0)
        where = it.data(Qt.ItemDataRole.UserRole) if it is not None else None
        if not where:
            return
        if where[0] == "arc":
            self.open_arc.emit((where[1], where[2]))
        else:
            self.select_node.emit(where[1])

    def _assume(self, on: bool):
        self.doc.net.settings["assume_absent"] = bool(on)
        self.doc.net.touch_params()
        self.doc.commit("Change what counts as absent", "params")
