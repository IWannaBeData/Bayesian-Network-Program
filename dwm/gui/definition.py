"""Editors for how a node gets its numbers: table, independent causes, risk factors, formula; and its states."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QListWidget, QListWidgetItem, QPlainTextEdit, QRadioButton,
                               QSizePolicy, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from ..core import definitions as D
from ..core import gaps as G
from ..core import onepaper as P
from ..core.model import CHANCE, DECISION, DEF_EFFECTS, DEF_EXPR, DEF_NOISY, DEF_TABLE, UTILITY, ModelError
from . import theme as T
from .tables import CptView, MeasureDialog
from .widgets import FlowLayout, HelpButton, NumberEdit, beep, button, clear_layout, fmt, hint, link, row, run_dialog, tool, warn

TYPE_INFO = {
    DEF_TABLE: ("Table", "table", "One number for every combination of the parents."),
    DEF_NOISY: ("Independent causes", "noisy", "One number per cause: how often it alone produces the effect."),
    DEF_EFFECTS: ("Risk factors", "effects", "A baseline risk and the reported odds ratio or relative risk of each factor."),
    DEF_EXPR: ("Equation", "formula", "One equation instead of a table: a regression, or any formula of the parents."),
}


def parse_state_number(text: str):
    """'3' -> (3, None); '5.7 to 6.4', '5.7-6.4', '5.7–6.4' -> (5.7, 6.4); anything else -> None."""
    import re
    t = text.strip().replace("–", "-").replace(" to ", "..")
    m = re.match(r"^(-?\d+(?:\.\d+)?)\s*(?:\.\.|-|,)\s*(-?\d+(?:\.\d+)?)$", t)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        return (min(a, b), max(a, b))
    m = re.match(r"^(-?\d+(?:\.\d+)?)$", t)
    if m:
        return (float(m.group(1)), None)
    return None


def _lab(text, role="", tip=""):
    lab = QLabel(text)
    if role:
        lab.setProperty("role", role)
    if tip:
        lab.setToolTip(tip)
    return lab


class _Base(QWidget):
    """Shared plumbing: access to the node and committing a change."""

    def __init__(self, doc, nid):
        super().__init__()
        self.doc = doc
        self.nid = nid

    @property
    def node(self):
        return self.doc.net.nodes.get(self.nid)

    def commit(self, label, kind="params"):
        n = self.node
        if n is not None:
            self.doc.net.touch_params(n)
        self.doc.commit(label, kind, origin=self, merge=True)


class IntervalFields(QWidget):
    """The low and high end of a 95% interval next to a number.

    store(lo, hi) is called with both ends once they make sense, and with (None, None) when the interval is removed.
    current() gives the number the interval belongs to; say(text) tells the user why an entry was refused."""

    def __init__(self, prob: bool, ci, store, current, say):
        super().__init__()
        self.prob, self.store, self.current, self.say = prob, store, current, say
        self.lo, self.hi = NumberEdit(prob, "low", 50), NumberEdit(prob, "high", 50)
        self.lo.setToolTip("Low end of the 95% interval (optional)")
        self.hi.setToolTip("High end of the 95% interval (optional)")
        self.lo.set_value(ci[0])
        self.hi.set_value(ci[1])
        self.had = ci[0] is not None and ci[1] is not None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        lay.addWidget(self.lo)
        lay.addWidget(_lab("–", "hint"))
        lay.addWidget(self.hi)
        lay.addStretch(1)
        self.lo.committed.connect(self._changed)
        self.hi.committed.connect(self._changed)

    def _changed(self, _v=None):
        a, b = self.lo.value(), self.hi.value()
        self.lo._mark(False)
        self.hi._mark(False)
        if a is None or b is None:
            # one end alone is not an interval yet: wait for the other, and drop a stored one that lost an end
            if self.had:
                self.had = False
                self.store(None, None)
            return
        v = self.current()
        why = ""
        if b <= a:
            why = "The low end of an interval must be below its high end."
        elif not self.prob and a <= 0:
            why = "A ratio and both ends of its interval must be above zero."
        elif v is not None and not (a - 1e-12 <= v <= b + 1e-12):
            why = f"The number {fmt(v)} lies outside the interval {fmt(a)} to {fmt(b)}."
        if why:
            self.lo._mark(True)
            self.hi._mark(True)
            beep()
            self.say(why)
            return
        self.had = True
        self.store(a, b)


# ------------------------------------------------------------------ independent causes (noisy-OR / MAX)

class NoisyEditor(_Base):
    def __init__(self, doc, nid):
        super().__init__(doc, nid)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(5)
        self.build()

    def build(self):
        clear_layout(self.grid)
        n = self.node
        net = self.doc.net
        if n is None:
            return
        d = n.noisy or D.default_noisy(net, n)
        n.noisy = d
        g = self.grid
        k = n.n
        binary = k == 2
        first = n.states[0].name
        r = 0
        heads = ["Cause", "when"]
        tips = ["", "The state of the cause this row is about"]
        if binary:
            heads += [f"gives {first}", "95% interval"]
            tips += [f"If this were the only cause present, how often would {n.name} be {first}?",
                     "Optional: how uncertain the number is"]
        else:
            heads += [s.name for s in n.states[:-1]]
            tips += [f"If this were the only cause present, the chance of {s.name}" for s in n.states[:-1]]
        for c, h in enumerate(heads):
            g.addWidget(_lab(h, "hint", tips[c]), r, c)
        r += 1
        # background row
        g.addWidget(_lab("Background", tip="The chance when none of the listed causes is present (the leak)."), r, 0)
        g.addWidget(_lab("none", "hint", "When none of the listed causes is present"), r, 1)
        leak = list(d.get("leak") or [0.0] * (k - 1) + [1.0])
        for j in range(k - 1):
            e = NumberEdit(True, width=64)
            e.set_value(leak[j])
            e.committed.connect(lambda v, j=j: self._set_leak(j, v))
            g.addWidget(e, r, 2 + j)
        if binary:
            ci = d.get("leak_ci") or [None, None]
            g.addWidget(IntervalFields(True, ci, self._set_leak_ci, lambda: float((self.node.noisy.get("leak") or [0.0])[0]),
                                       self.doc.message.emit), r, 3)
        r += 1
        if not n.parents:
            g.addWidget(hint("No parents yet. Draw an arrow into it."), r, 0, 1, 4)
            r += 1
        for pid in n.parents:
            p = net.nodes[pid]
            for si, st in enumerate(p.states[i] for i in D.noisy_levels(net, n, pid)):
                g.addWidget(_lab(p.name if si == 0 else "", tip=p.description), r, 0)
                g.addWidget(_lab(st.label or st.name, "hint"), r, 1)
                vec = D.noisy_strength(net, n, pid, st.name)
                for j in range(k - 1):
                    e = NumberEdit(True, width=64)
                    e.set_value(float(vec[j]))
                    e.committed.connect(lambda v, pid=pid, s=st.name, j=j: self._set_strength(pid, s, j, v))
                    g.addWidget(e, r, 2 + j)
                if binary:
                    ci = (d.get("ci", {}).get(pid) or {}).get(st.name) or [None, None]
                    g.addWidget(IntervalFields(
                        True, ci, lambda lo, hi, pid=pid, s=st.name: self._set_ci(pid, s, lo, hi),
                        lambda pid=pid, s=st.name: float(D.noisy_strength(self.doc.net, self.node, pid, s)[0]),
                        self.doc.message.emit), r, 3)
                r += 1
        g.setColumnStretch(0, 1)
        g.setRowStretch(r, 1)

    def _vec(self, cur, j, v):
        vec = list(cur)
        vec[j] = 0.0 if v is None else float(v)
        rest = 1.0 - sum(vec[:-1])
        if rest < -1e-9:
            beep()
            vec[j] = max(0.0, vec[j] + rest)
            rest = 0.0
        vec[-1] = D.leftover(1.0 - rest)
        return vec

    def _set_leak(self, j, v):
        d = self.node.noisy
        d["leak"] = self._vec(d.get("leak") or [0.0] * (self.node.n - 1) + [1.0], j, v)
        self.commit("Edit background chance")

    def _set_strength(self, pid, st, j, v):
        n = self.node
        cur = D.noisy_strength(self.doc.net, n, pid, st)
        n.noisy.setdefault("strengths", {}).setdefault(pid, {})[st] = self._vec(cur, j, v)
        self.commit("Edit cause strength")

    def _set_leak_ci(self, lo, hi):
        d = self.node.noisy
        old = d.get("leak_ci")
        if lo is None or hi is None or hi <= lo:
            d.pop("leak_ci", None)
        else:
            d["leak_ci"] = [lo, hi]
        if d.get("leak_ci") != old:
            self.commit("Edit interval")

    def _set_ci(self, pid, st, lo, hi):
        d = self.node.noisy
        old = (d.get("ci", {}).get(pid) or {}).get(st)
        if lo is None or hi is None or hi <= lo:
            if old is None:
                return
            d["ci"][pid].pop(st, None)
            if not d["ci"][pid]:
                d["ci"].pop(pid)
        else:
            if old == [lo, hi]:
                return
            d.setdefault("ci", {}).setdefault(pid, {})[st] = [lo, hi]
        self.commit("Edit interval")


# ------------------------------------------------------------------ risk factors (OR / RR)

class EffectsEditor(_Base):
    def __init__(self, doc, nid):
        super().__init__(doc, nid)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(8)
        self.build()

    def build(self):
        clear_layout(self.lay)
        n = self.node
        net = self.doc.net
        if n is None:
            return
        d = n.effects or D.default_effects(net, n)
        n.effects = d
        k = n.n
        binary = k == 2
        scale = d.get("scale", "odds")
        self.rb_odds = QRadioButton("Odds ratios (OR)")
        self.rb_risk = QRadioButton("Relative risks (RR, HR)")
        (self.rb_odds if scale == "odds" else self.rb_risk).setChecked(True)
        self.rb_odds.toggled.connect(self._scale)
        self.lay.addWidget(row(_lab("Ratios are", "hint"), self.rb_odds, self.rb_risk, None))
        grid_w = QWidget()
        g = QGridLayout(grid_w)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(5)
        g.setVerticalSpacing(5)
        r = 0
        word = "OR" if scale == "odds" else "RR"
        heads = ["Factor", "ref.", "level"] + ([word, "95% interval"] if binary else [f"{word}: {s.name}" for s in n.states[:-1]])
        tips = ["", "The level every ratio of this factor is compared with", "The level this row's ratio is for"]
        for c, h in enumerate(heads):
            g.addWidget(_lab(h, "hint", tips[c] if c < len(tips) else ""), r, c)
        r += 1
        base = list(d.get("baseline") or D.default_effects(net, n)["baseline"])
        g.addWidget(_lab("Baseline risk", tip="The chance of the outcome when every factor is at its reference level."), r, 0)
        g.addWidget(_lab("all at ref.", "hint", "Every factor at its reference level"), r, 1, 1, 2)
        for j in range(k - 1):
            none = binary and n.basis == G.NOT_KNOWN        # what stands there is only a stand-in
            e = NumberEdit(True, "?" if none else "", width=64)
            e.set_value(None if none else base[j])
            e.committed.connect(lambda v, j=j: self._set_base(j, v))
            g.addWidget(e, r, 3 + j)
        if binary:
            ci = d.get("baseline_ci") or [None, None]
            g.addWidget(IntervalFields(True, ci, self._set_base_ci,
                                       lambda: float((self.node.effects.get("baseline") or [0.0])[0]),
                                       self.doc.message.emit), r, 4)
        r += 1
        if not n.parents:
            g.addWidget(hint("No parents yet. Draw an arrow into it."),
                        r, 0, 1, 5)
            r += 1
        for pid in n.parents:
            p = net.nodes[pid]
            ref = D.effects_ref_index(net, n, pid)
            refbox = QComboBox()
            for s in p.states:
                refbox.addItem(s.label or s.name, s.name)
            refbox.setCurrentIndex(ref)
            refbox.setMaximumWidth(76)
            refbox.setToolTip("The level every ratio of this factor is compared with")
            refbox.activated.connect(lambda _i, pid=pid, box=refbox: self._set_ref(pid, box.currentData()))
            firstrow = True
            for si, st in enumerate(p.states):
                if si == ref:
                    continue
                who = _lab(p.name if firstrow else "", tip=p.description)
                who.setWordWrap(True)               # the numbers of a long list stay in view
                who.setMinimumWidth(84)
                g.addWidget(who, r, 0)
                if firstrow:
                    g.addWidget(refbox, r, 1)
                level = _lab(st.label or st.name, "hint")
                level.setWordWrap(len(st.label or st.name) > 8)
                g.addWidget(level, r, 2)
                f = (d.get("factors", {}).get(pid) or {}).get(st.name) or {}
                vs = np.atleast_1d(np.array(f.get("v", [1.0] * (k - 1)), dtype=float))
                if len(vs) != k - 1:
                    vs = np.resize(vs, k - 1)
                arc = net.arcs.get((pid, n.id))
                none = f.get("v") is None and arc is not None and arc.basis == G.NOT_KNOWN
                for j in range(k - 1):
                    e = NumberEdit(False, "?" if none else "", width=64)
                    e.set_value(None if none else float(vs[j]))
                    e.committed.connect(lambda v, pid=pid, s=st.name, j=j: self._set_factor(pid, s, j, v))
                    g.addWidget(e, r, 3 + j)
                if binary:
                    lo = f.get("lo")
                    hi = f.get("hi")
                    ci = [None if lo is None else float(np.atleast_1d(lo)[0]), None if hi is None else float(np.atleast_1d(hi)[0])]
                    g.addWidget(IntervalFields(
                        False, ci, lambda a, b, pid=pid, s=st.name: self._set_factor_ci(pid, s, a, b),
                        lambda pid=pid, s=st.name: float(np.atleast_1d(self._factor(pid, s)["v"])[0]),
                        self.doc.message.emit), r, 4)
                firstrow = False
                r += 1
        g.setColumnStretch(0, 1)
        self.lay.addWidget(grid_w)
        self.lay.addStretch(1)

    def _scale(self, _on=None):
        new = "odds" if self.rb_odds.isChecked() else "risk"
        if self.node.effects.get("scale", "odds") != new:
            self.node.effects["scale"] = new
            self.commit("Change ratio scale")
            if self.node.effects.get("scale") != new:   # in a network made from a page of the Playground the papers decide
                self.doc.message.emit(f"{self.node.name} keeps {'relative risks' if new == 'odds' else 'odds ratios'}: that is what fits the papers "
                                      "its numbers come from.")
            QTimer.singleShot(0, self.build)

    def _set_base(self, j, v):
        n = self.node
        base = list(n.effects.get("baseline") or D.default_effects(self.doc.net, n)["baseline"])
        base[j] = 0.0 if v is None else float(v)
        rest = D.leftover(sum(base[:-1]))
        if rest <= 0:
            beep()
            return
        base[-1] = rest
        n.effects["baseline"] = base
        if n.basis == G.NOT_KNOWN and v is not None:
            n.basis = ""                        # also when it is the very number that stood in for it
        self.commit("Edit baseline risk")

    def _set_base_ci(self, lo, hi):
        d = self.node.effects
        old = d.get("baseline_ci")
        if lo is None or hi is None or hi <= lo:
            d.pop("baseline_ci", None)
        else:
            d["baseline_ci"] = [lo, hi]
        if d.get("baseline_ci") != old:
            self.commit("Edit interval")

    def _set_ref(self, pid, name):
        self.node.effects.setdefault("ref", {})[pid] = name
        self.commit("Change reference level")
        QTimer.singleShot(0, self.build)

    def _factor(self, pid, st):
        n = self.node
        fs = n.effects.setdefault("factors", {}).setdefault(pid, {})
        f = fs.get(st)
        if not isinstance(f, dict):
            f = {"v": [1.0] * (n.n - 1)}
            fs[st] = f
        v = list(np.atleast_1d(np.array(f.get("v", [1.0] * (n.n - 1)), dtype=float)))
        if len(v) != n.n - 1:
            v = list(np.resize(np.array(v), n.n - 1))
        f["v"] = v
        return f

    def _set_factor(self, pid, st, j, v):
        if v is not None and v <= 0:
            beep()
            return
        f = self._factor(pid, st)
        was, f["v"][j] = f["v"][j], 1.0 if v is None else float(v)
        where = ("arc", pid, self.nid)
        if f["v"][j] != was and P.selected(self.doc.net, where):
            P.drop(self.doc.net, where)         # it is not the paper's number any more
        self.commit("Edit ratio")

    def _set_factor_ci(self, pid, st, lo, hi):
        f = self._factor(pid, st)
        old = (f.get("lo"), f.get("hi"))
        if lo is None or hi is None or hi <= lo or lo <= 0:
            f.pop("lo", None)
            f.pop("hi", None)
        else:
            f["lo"], f["hi"] = [lo], [hi]
        if (f.get("lo"), f.get("hi")) != old:
            self.commit("Edit interval")


# ------------------------------------------------------------------ formula

class FormulaEditor(_Base):
    def __init__(self, doc, nid):
        super().__init__(doc, nid)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(row(button("Build a regression…", self._regression,
                                 tip="Type an intercept and one number per parent; the equation is written for you.\nLinear first; logistic is the other choice."),
                          None, HelpButton("regression")))
        self.edit = QPlainTextEdit()
        self.edit.setFont(T.font(9.5, mono=True))
        self.edit.setFixedHeight(84)
        self.edit.setPlaceholderText("for example  clip(0.05 + 0.30*late_delivery + 0.001*distance)")
        lay.addWidget(self.edit)
        self.status = QLabel()
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.parents_row = QWidget()
        self.parents_lay = FlowLayout(self.parents_row, 4)
        lay.addWidget(self.parents_row)
        lay.addWidget(_lab("Functions (click to insert)", "hint"))
        self.funcs = QListWidget()
        self.funcs.setFixedHeight(128)
        self.funcs.setWordWrap(True)
        self.funcs.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for sig, text in D.FUNCTION_HELP:
            it = QListWidgetItem(f"{sig}\n{text}")
            it.setData(Qt.ItemDataRole.UserRole, sig)
            it.setToolTip(text)
            self.funcs.addItem(it)
        self.funcs.itemClicked.connect(lambda it: self._insert(it.data(Qt.ItemDataRole.UserRole).split("  or  ")[0]))
        lay.addWidget(self.funcs)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(450)
        self.timer.timeout.connect(self._apply)
        self.edit.textChanged.connect(self.timer.start)
        self.build()

    def build(self):
        n = self.node
        if n is None:
            return
        if self.edit.toPlainText() != n.expression:
            self.edit.blockSignals(True)
            self.edit.setPlainText(n.expression)
            self.edit.blockSignals(False)
        clear_layout(self.parents_lay)
        if n.parents:
            self.parents_lay.addWidget(_lab("Parents:", "hint"))
            for pid in n.parents[:12]:
                self.parents_lay.addWidget(link(pid, lambda _=False, pid=pid: self._insert(pid),
                                                f"{self.doc.net.nodes[pid].name}: click to insert its identifier"))
        self._check()

    def _insert(self, text):
        self.edit.insertPlainText(text)
        self.edit.setFocus()

    def _regression(self):
        from .response import RegressionDialog
        self.timer.stop()
        self._apply()
        run_dialog(RegressionDialog(self.doc, self.nid, self))

    def _check(self):
        n = self.node
        try:
            D.compile_expression(n.expression)
            if D.cpt_size(self.doc.net, n) <= 20000:
                D.full_cpt(self.doc.net, n)
            self.status.setText("✓ The formula works.")
            self.status.setStyleSheet(f"color: {T.GOOD};")
            return True
        except Exception as e:      # noqa: BLE001 - shown to the user
            msg = str(e)
            if msg.startswith(n.id + ": "):
                msg = msg[len(n.id) + 2:]
            self.status.setText(msg[:1].upper() + msg[1:])
            self.status.setStyleSheet(f"color: {T.BAD};")
            return False

    def _apply(self):
        n = self.node
        if n is None:
            return
        text = self.edit.toPlainText().strip()
        if text == n.expression:
            return
        n.expression = text
        self.doc.net.touch_params(n)
        self._check()
        self.doc.commit("Edit formula", "params", origin=self, merge=True)


# ------------------------------------------------------------------ the definition editor

class DefinitionEditor(QWidget):
    """Everything about a node's numbers, switching between the four ways to give them."""

    def __init__(self, doc, nid, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.nid = nid
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(7)
        self.table = None
        self.preview = None
        self.sub = None
        self.build()

    @property
    def node(self):
        return self.doc.net.nodes.get(self.nid)

    def build(self):
        clear_layout(self.lay)
        self.table = self.preview = self.sub = None
        n = self.node
        if n is None:
            return
        if n.kind == DECISION:
            self.lay.addWidget(hint("A choice, so no probabilities. Connect it to a utility node."))
            return
        if n.kind == UTILITY:
            self.lay.addWidget(hint("Any scale. Higher is better."))
            self.table = CptView(self.doc, self.nid, True)
            self._fit(self.table)
            self.lay.addWidget(self.table)
            return
        seg = QWidget()
        hb = QHBoxLayout(seg)
        hb.setContentsMargins(0, 0, 0, 0)
        hb.setSpacing(0)
        self.group = QButtonGroup(self)
        for i, t in enumerate((DEF_TABLE, DEF_NOISY, DEF_EFFECTS, DEF_EXPR)):
            b = QToolButton()
            b.setText(TYPE_INFO[t][0])
            b.setCheckable(True)
            b.setChecked(n.def_type == t)
            b.setToolTip(TYPE_INFO[t][2])
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            left = "border-top-left-radius: 5px; border-bottom-left-radius: 5px;" if i == 0 else "border-left: 0;"
            right = "border-top-right-radius: 5px; border-bottom-right-radius: 5px;" if i == 3 else ""
            b.setStyleSheet(f"QToolButton {{ border: 1px solid {T.BORDER_STRONG}; border-radius: 0; {left} {right} padding: 5px 4px; background: {T.PANEL}; }}"
                            f"QToolButton:checked {{ background: {T.ACCENT_SOFT}; color: {T.ACCENT_DARK}; font-weight: 600; }}"
                            f"QToolButton:hover:!checked {{ background: {T.BG}; }}")
            b.clicked.connect(lambda _=False, t=t: self._set_type(t))
            self.group.addButton(b)
            hb.addWidget(b)
        self.lay.addWidget(seg)
        title, topic, text = TYPE_INFO[n.def_type]
        seg.layout().addWidget(HelpButton(topic, text))
        if n.def_type == DEF_TABLE:
            tools = row(link("From a reported measure…", self._measure, "Fill in from sensitivity/specificity, counts, an OR or an RR"),
                        None, link("Normalize", lambda: self.table.m.normalize(), "Rescale every row to add up to 100%"))
            self.lay.addWidget(tools)
            self.table = CptView(self.doc, self.nid, True)
            self.table.measure_requested.connect(self._measure)
            self._fit(self.table)
            self.lay.addWidget(self.table)
            self.lay.addWidget(hint("0.1   10%   12/120   0.10 (0.07-0.14)"))
        else:
            self.sub = {DEF_NOISY: NoisyEditor, DEF_EFFECTS: EffectsEditor, DEF_EXPR: FormulaEditor}[n.def_type](self.doc, self.nid)
            self.lay.addWidget(self.sub)
            size = 1
            for pid in n.parents:
                size *= self.doc.net.nodes[pid].n
            if size <= 4096:
                self.lay.addWidget(_lab("Resulting table", "section", "What the definition above works out to, for checking"))
                self.preview = CptView(self.doc, self.nid, False)
                self._fit(self.preview, 8)
                self.lay.addWidget(self.preview)
            else:
                self.lay.addWidget(hint(f"Full table: {size:,} rows, not shown"))
        self.problem = warn("")
        self.lay.addWidget(self.problem)
        self._validate()

    def _fit(self, view, max_rows=12):
        view.setFixedHeight(view.ideal_height(max_rows) + 14)

    def _validate(self):
        n = self.node
        if n is None or n.kind != CHANCE or not hasattr(self, "problem"):
            return
        msgs = D.validate(self.doc.net, n)
        self.problem.setVisible(bool(msgs))
        self.problem.setText(" ".join(m.replace("column", "row") for m in msgs))

    def _set_type(self, t):
        n = self.node
        if n is None or n.def_type == t:
            return
        try:
            self.doc.net.set_def_type(self.nid, t)
        except ModelError as e:             # a table that no computer can hold
            self.doc.message.emit(str(e))
            self.refresh()
            return
        self.doc.commit("Change how the node is defined", "structure", origin=None)

    def _measure(self):
        r = 0
        if self.table is not None and self.table.currentIndex().isValid():
            r = self.table.currentIndex().row()
        run_dialog(MeasureDialog(self.doc, self.nid, r, self))

    def refresh(self, origin=None):
        """Called when the document changed. Keeps focus when the change came from one of our own editors."""
        n = self.node
        if n is None:
            return
        mine = origin is not None and (origin is self.sub or (self.table is not None and origin is self.table.m))
        if mine:
            if self.preview is not None:
                self.preview.reload()
            if isinstance(self.sub, FormulaEditor):
                pass
            self._validate()
            return
        self.build()


# ------------------------------------------------------------------ states

class StatesEditor(QWidget):
    def __init__(self, doc, nid, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.nid = nid
        self._loading = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        self.tw = QTableWidget(0, 2)
        self.tw.setHorizontalHeaderLabels(["State", "Number or range"])
        self.tw.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tw.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tw.verticalHeader().hide()
        self.tw.verticalHeader().setDefaultSectionSize(25)
        self.tw.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tw.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tw.itemChanged.connect(self._item_changed)
        lay.addWidget(self.tw)
        self.ordered = QCheckBox("States form a scale, most first")
        self.ordered.toggled.connect(self._ordered)
        btns = row(tool("plus", "Add a state", self._add, size=15), tool("minus", "Remove the selected state", self._remove, size=15),
                   tool("up", "Move up", lambda: self._move(-1), size=15), tool("down", "Move down", lambda: self._move(1), size=15),
                   None, HelpButton("ordered"), spacing=2)
        lay.addWidget(btns)
        lay.addWidget(self.ordered)
        self.build()

    @property
    def node(self):
        return self.doc.net.nodes.get(self.nid)

    def build(self):
        n = self.node
        if n is None:
            return
        self._loading = True
        self.tw.setRowCount(n.n)
        for i, s in enumerate(n.states):
            self.tw.setItem(i, 0, QTableWidgetItem(s.name))
            if s.lo is not None and s.hi is not None:
                t = f"{fmt(s.lo)} to {fmt(s.hi)}"
            elif s.value is not None:
                t = fmt(s.value)
            else:
                t = ""
            self.tw.setItem(i, 1, QTableWidgetItem(t))
        self.tw.setFixedHeight(self.tw.horizontalHeader().sizeHint().height() + 25 * max(1, min(n.n, 8)) + 6)
        self.ordered.blockSignals(True)
        self.ordered.setChecked(n.ordered)
        self.ordered.blockSignals(False)
        self._loading = False
        if StatesEditor._type_name_of is not None and StatesEditor._type_name_of[0] == self.nid:
            QTimer.singleShot(0, self._open_new_name)

    def _item_changed(self, item):
        if self._loading:
            return
        n = self.node
        i = item.row()
        if i >= n.n:
            return
        text = item.text().strip()
        try:
            if item.column() == 0:
                if not text or text == n.states[i].name:
                    self.build()
                    return
                self.doc.net.rename_state(self.nid, i, text)
                self.doc.commit("Rename state", "structure", origin=self)
            else:
                s = n.states[i]
                rng = parse_state_number(text)
                if rng is None:
                    s.value = s.lo = s.hi = None
                elif rng[1] is None:
                    s.value, s.lo, s.hi = rng[0], None, None
                else:
                    s.lo, s.hi, s.value = rng[0], rng[1], None
                self.doc.net.touch_params(n)
                self.doc.commit("Edit state value", "params", origin=self)
        except ModelError as e:
            self.doc.message.emit(str(e))
        self.build()

    def _row(self):
        r = self.tw.currentRow()
        return r if r >= 0 else None

    _type_name_of = None      # (node id, state index): the state just added, whose name opens for typing

    def _add(self):
        try:
            n = self.node
            at = self.doc.net.add_state(self.nid, None, None)   # at the end, or before the state the others leave over to
            StatesEditor._type_name_of = (self.nid, at)
            self.doc.commit("Add state", "structure", origin=None)
        except ModelError as e:
            StatesEditor._type_name_of = None
            self.doc.message.emit(str(e))

    def _open_new_name(self):
        """The panel may have been rebuilt by the change; whichever editor shows this node opens the new name."""
        want = StatesEditor._type_name_of
        if want is None or want[0] != self.nid:
            return
        row = want[1]
        try:
            if not self.isVisible() or not (0 <= row < self.tw.rowCount()):
                return
        except RuntimeError:            # this editor was replaced by a newer one
            return
        StatesEditor._type_name_of = None
        item = self.tw.item(row, 0)
        if item is None:
            return
        self.tw.setCurrentItem(item)
        self.tw.scrollToItem(item)
        self.tw.editItem(item)

    def _remove(self):
        r = self._row()
        n = self.node
        if r is None:
            return
        if n.n <= 2:
            self.doc.message.emit("A node needs at least two states.")
            return
        try:
            self.doc.net.remove_state(self.nid, r)
            self.doc.commit("Remove state", "structure", origin=None)
        except ModelError as e:
            self.doc.message.emit(str(e))

    def _move(self, d):
        r = self._row()
        n = self.node
        if r is None or not (0 <= r + d < n.n):
            return
        try:
            self.doc.net.move_state(self.nid, r, r + d)
            self.doc.commit("Reorder states", "structure", origin=None)
            self.tw.selectRow(r + d)
        except ModelError as e:
            self.doc.message.emit(str(e))

    def _ordered(self, on):
        n = self.node
        n.ordered = on
        self.doc.net.touch_params(n)
        self.doc.commit("Change scale setting", "params", origin=self)
