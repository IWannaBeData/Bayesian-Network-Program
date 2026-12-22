"""When an arrow's number depends on something else: the lines on the arrow's page that say so, with the one that counts
now marked, and the short form that adds one. The rules themselves are in core/rules.py."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QCompleter, QDialog, QDialogButtonBox, QGridLayout, QLabel, QSizePolicy, QVBoxLayout,
                               QWidget)

from ..core import definitions as D
from ..core import linknumbers as K
from ..core import rules as R
from ..core.model import CHANCE, DEF_EFFECTS, DEF_TABLE, UTILITY, ModelError
from . import theme as T
from .arrownumbers import ArrowNumbersDialog
from .charts import EffectBars
from .widgets import HelpButton, NumberEdit, clear_layout, hint, link, reading, row, tool

FORMS = [(R.ONLY, "Counts only when"), (R.INSTEAD, "Another number when"), (R.TOGETHER, "One number for both, together with"),
         (R.EITHER, "One number for either or both, with"), (R.TIMES, "Multiplied further when")]
TIPS = {R.ONLY: "The number was measured only in one group. In everybody else the arrow has no effect.",
        R.INSTEAD: "The ratio is different in one group.",
        R.TOGETHER: "A ratio for having both, against having neither. It takes the place of the two separate ratios.",
        R.EITHER: "A ratio for having at least one of them, against having neither.",
        R.TIMES: "An interaction term: it is multiplied on top of the arrow's own ratio."}


def fits(net, parent: str, child: str) -> bool:
    """Can the number of this arrow depend on another node?"""
    a, c = net.arcs.get((parent, child)), net.nodes.get(child)
    return a is not None and c is not None and a.used and c.kind == CHANCE and not K.why_not(net, parent, child) \
        and c.def_type in (DEF_EFFECTS, DEF_TABLE) and K.starting_chance(net, child) is not None


class RuleRows(QWidget):
    """One line for every number of this arrow that holds only in some situations."""

    def __init__(self, doc, key, parent=None):
        super().__init__(parent)
        self.doc, self.key = doc, tuple(key)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(3)
        self.shown = None
        self.add = None

    def build(self):
        net = self.doc.net
        p, c = self.key
        ok = self.key in net.arcs and net.arcs[self.key].used and not net.arcs[self.key].maybe
        mine = R.of_arrow(net, p, c) if ok else []
        how, on = self.doc.at_work(p, c) if mine else ("own", [])
        others = [R.words(net, net.nodes[c], r) for _i, r in R.decides(net, p, c)] if ok else []
        lines = []
        for i, r in mine:
            s = R.source_of(net, c, r)
            why = D.rule_problem(net, net.nodes[c], r)
            lines.append((i, R.words(net, net.nodes[c], r, p), s.label() if s is not None else "" if R.no_effect(r) else "no paper yet",
                          i in on, why, str(r.get("note") or "")))
        shown = (tuple(lines), how, tuple(others), ok and fits(net, p, c), T.ACCENT)
        if shown == self.shown:
            return                          # (this runs after every calculation)
        self.shown = shown
        clear_layout(self.lay)
        self.add = None
        for i, text, paper, now, why, said in lines:
            lab = QLabel(text)
            lab.setWordWrap(True)
            lab.setTextFormat(Qt.TextFormat.PlainText)
            lab.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            lab.setStyleSheet(f"color: {T.ACCENT}; font-weight: 600;" if now else f"color: {T.TEXT if not why else T.BAD};")
            lab.setToolTip("\n".join(x for x in (f"Not used: {why}." if why else "This is the one that counts now." if now else "", said) if x))
            w = row(lab, tool("edit", "Change it", lambda _=False, i=i: self._open(i), size=14),
                    tool("x", "Remove it", lambda _=False, i=i: self._remove(i), size=14), spacing=4)
            w.layout().setStretch(0, 1)
            self.lay.addWidget(w)
            small = "  ·  ".join(x for x in ("counts now" if now else "", "not used" if why else "", paper) if x)
            if small:
                self.lay.addWidget(hint(small))
        if how == "open":
            asked = [q for _i, r in mine for q in r["when"] if q != p]
            waits = [net.nodes[q].name for q in dict.fromkeys(asked) if q in net.nodes and q not in self.doc.net.evidence]
            self.lay.addWidget(hint(f"Which number counts depends on {', '.join(waits)}. Until that is set, they are weighed by how likely each is."
                                    if waits else "Which number counts is not settled yet."))
        elif mine and how == "own":
            self.lay.addWidget(hint("None of these fits what is set now, so the arrow's general number counts."))
        for t in others:
            self.lay.addWidget(hint(f"Decides a number: {t}"))
        if shown[3]:
            self.add = link("Depends on another node…", lambda: self._open(None),
                            "The number counts only in some situations, or is another one there")
            self.lay.addWidget(row(self.add, HelpButton("depends"), None, spacing=3))

    def _open(self, at):
        return open_rule(self.doc, self.key, at, self)

    def _remove(self, i):
        net = self.doc.net
        if not any(k == i for k, _r in R.of_arrow(net, *self.key)):
            return
        R.remove(net, self.key[1], i)
        self.doc.commit("Remove a number that depends on something", "structure")


class RuleDialog(QDialog):
    """parent -> child: "counts only when", "another number when", "one number for both"."""

    def __init__(self, doc, key, at=None, parent=None):
        super().__init__(parent)
        self.doc, self.key, self.at = doc, tuple(key), at
        net = doc.net
        p, c = net.nodes[self.key[0]], net.nodes[self.key[1]]
        self.old = c.effects["rules"][at] if at is not None else None
        self.setWindowTitle(f"{p.name} → {c.name}")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        head = QLabel(f"{p.name} → {c.name}")
        head.setProperty("role", "title")
        head.setWordWrap(True)
        lay.addWidget(row(head, HelpButton("depends"), None, spacing=4))
        self.form = QComboBox()
        for code, text in FORMS:
            self.form.addItem(text, code)
            self.form.setItemData(self.form.count() - 1, TIPS[code], Qt.ItemDataRole.ToolTipRole)
        lay.addWidget(self.form)
        self.conds_box = QWidget()
        self.conds_lay = QVBoxLayout(self.conds_box)
        self.conds_lay.setContentsMargins(0, 0, 0, 0)
        self.conds_lay.setSpacing(5)
        lay.addWidget(self.conds_box)
        self.conds = []                     # (node box, state box, the row)
        self.more = link("and…", lambda: (self._add_cond(), self._refresh()), "Add another condition; all of them must hold")
        lay.addWidget(row(self.more, None))
        g = QGridLayout()
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(7)
        self.level = QComboBox()
        self.level.addItem("every state", "")
        ref = D.effects_ref_index(net, c, p.id) if c.def_type == DEF_EFFECTS else D.absent_state(p)
        for i, s in enumerate(p.states):
            if i != ref:
                self.level.addItem(s.label or s.name, s.name)
        self.level_label = QLabel(f"{p.name}:")
        g.addWidget(self.level_label, 0, 0)
        g.addWidget(self.level, 0, 1)
        self.kind = QComboBox()
        self.kind.addItem("Odds ratio", "odds")
        self.kind.addItem("Relative risk", "risk")
        self.value, self.lo, self.hi = NumberEdit(False, "e.g. 2.5", 90), NumberEdit(False, "low", 62), NumberEdit(False, "high", 62)
        g.addWidget(self.kind, 1, 0)
        g.addWidget(self.value, 1, 1)
        self.range_label = QLabel("95% interval (optional)")
        self.range_label.setStyleSheet(f"color: {T.TEXT_2};")
        g.addWidget(self.range_label, 2, 0)
        self.range_box = row(self.lo, QLabel("–"), self.hi, None, spacing=5)
        g.addWidget(self.range_box, 2, 1)
        g.addWidget(QLabel("Paper"), 3, 0)
        self.paper = QComboBox()
        self.paper.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.paper.setMinimumContentsLength(18)
        self.paper.addItem("No paper yet", "")
        for h in [net.arcs[self.key]] + [a for k, a in net.arcs.items() if k[1] == c.id and k != self.key]:
            for s in h.sources[:200]:
                self.paper.addItem(f"{s.label()}   {s.short()}".rstrip(), s.uid)
        self.paper.setToolTip("The paper that says so. Papers are added on the arrow, under Papers.")
        g.addWidget(self.paper, 3, 1)
        g.setColumnStretch(1, 1)
        lay.addLayout(g)
        self.bars = EffectBars()
        lay.addWidget(self.bars)
        self.says = reading("")
        lay.addWidget(self.says)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText("Use")
        self.ok.setProperty("primary", "true")
        self.ok.setDefault(True)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.names = self._choices()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self._refresh)
        self.kind.setCurrentIndex(self.kind.findData((c.effects or {}).get("scale", "odds") if c.def_type == DEF_EFFECTS else "odds"))
        self._from_rule() if self.old is not None else self._add_cond()
        self.form.currentIndexChanged.connect(lambda _i: self._refresh())
        for b in (self.kind, self.level):
            b.currentIndexChanged.connect(lambda _i: self._refresh())
        self.paper.activated.connect(lambda _i: self._take_paper())
        for e in (self.value, self.lo, self.hi):
            e.textChanged.connect(lambda _t: self.timer.start())
        self._refresh()

    # ---- the nodes it may depend on
    def _choices(self) -> list[tuple[str, str]]:
        """(name, id): the other causes first, then everything that does not come after the child."""
        net = self.doc.net
        c = self.key[1]
        near = [i for i in net.nodes[c].parents if i != self.key[0]]
        after = net.descendants({c}) | {c, self.key[0], *near}
        far = sorted((i for i, n in net.nodes.items() if i not in after and n.kind != UTILITY and not n.later_of), key=lambda i: net.nodes[i].name.lower())
        return [(net.nodes[i].name, i) for i in near + far]

    def _add_cond(self, node: str = "", states=None):
        net = self.doc.net
        nb, sb = QComboBox(), QComboBox()
        nb.setEditable(True)                    # a long list is searched by typing
        nb.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        nb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        nb.setMinimumContentsLength(20)
        for name, i in self.names:
            nb.addItem(name, i)
        comp = nb.completer()
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        comp.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        nb.lineEdit().setPlaceholderText("Choose a node")
        nb.setCurrentIndex(nb.findData(node) if node else -1)
        w = row(nb, QLabel("is"), sb, spacing=6)
        w.layout().setStretch(0, 1)
        self.conds_lay.addWidget(w)
        self.conds.append((nb, sb, w))

        def fill(_i=0, want=None):
            sb.blockSignals(True)
            sb.clear()
            n = net.nodes.get(nb.currentData() or "")
            if n is not None:
                for s in n.states:
                    sb.addItem(s.label or s.name, [s.name])
                if want and len(want) > 1:
                    sb.addItem(" or ".join(want), list(want))
                    sb.setCurrentIndex(sb.count() - 1)
                else:
                    sb.setCurrentIndex(n.state_index(want[0]) if want else K.present_state(net, n.id))
            sb.blockSignals(False)
        nb.currentIndexChanged.connect(lambda _i: (fill(), self._refresh()))
        nb.lineEdit().editingFinished.connect(lambda: self._typed_name(nb))
        sb.currentIndexChanged.connect(lambda _i: self._refresh())
        fill(want=states)

    def _typed_name(self, box):
        i = box.findText(box.currentText().strip(), Qt.MatchFlag.MatchFixedString)
        box.setCurrentIndex(i)
        if i < 0:
            box.lineEdit().clear()

    def _from_rule(self):
        net, r = self.doc.net, self.old
        p, c = self.key
        kind = R.kind_of(r)
        self.form.setCurrentIndex(self.form.findData(kind))
        for q, states in r["when"].items():
            if q != p:
                self._add_cond(q, R.elsewhere(net, q, states) if kind == R.ONLY and len(r["when"]) == 2 else states)
        mine = r["when"].get(p, [])
        self.level.setCurrentIndex(max(0, self.level.findData(mine[0])) if len(mine) == 1 else 0)
        got = R.ratios(net, net.nodes[c], r)
        if got and kind != R.ONLY:
            for e, x in zip((self.value, self.lo, self.hi), got[0]):
                e.set_value(x, 6)
                e._shown = e.text()
        self.paper.setCurrentIndex(max(0, self.paper.findData(r.get("source", ""))))

    def _take_paper(self):
        """A paper that gives a ratio fills in its number, where none was typed."""
        s = R.source_of(self.doc.net, self.key[1], {"source": self.paper.currentData()})
        kind = K.kind_of(s.measure) if s is not None else ""
        if kind in ("odds", "risk") and not self.value.text().strip() and s.number()[0]:
            self.kind.setCurrentIndex(self.kind.findData(kind))
            for e, x in zip((self.value, self.lo, self.hi), s.number()):
                e.set_value(x, 6)
        self._refresh()

    # ---- what is typed
    def rule(self) -> dict | str:
        """The rule, or what is still missing in words ("" when nothing was typed yet). Raises ModelError."""
        net = self.doc.net
        kind = self.form.currentData()
        when = {}
        for nb, sb, _w in self.conds[:1] if kind == R.ONLY else self.conds:
            i = nb.currentData()
            if not i or nb.currentText().strip() != nb.itemText(nb.currentIndex()):
                if len(self.conds) == 1 or nb is self.conds[0][0]:
                    return "" if not when else "Choose a node"
                continue
            if i in when:
                return f"{net.nodes[i].name} is there twice"
            when[i] = sb.currentData()
        vals = (None, None, None)
        if kind != R.ONLY:
            vals = []
            for e in (self.value, self.lo, self.hi):
                v, ok = ArrowNumbersDialog._read(e, False)
                if not ok:
                    return "A ratio is a number above zero: 2.5"
                vals.append(v)
            if vals[0] is None:
                return ""
            if (vals[1] is None) != (vals[2] is None):
                return "Give both ends of the interval"
            if vals[1] is not None and not vals[1] <= vals[0] <= vals[2]:
                return "The value must lie inside the interval"
            vals = R.on_scale(net, self.key[1], self.kind.currentData(), vals, kind == R.TIMES)
        level = self.level.currentData() if net.nodes[self.key[0]].n > 2 else None
        return R.make(net, kind, *self.key, when, *vals, level=level or None, source=self.paper.currentData() or "",
                      note=(self.old or {}).get("note", ""))

    def _refresh(self):
        self.timer.stop()
        kind = self.form.currentData()
        self.form.setToolTip(TIPS[kind])
        for i, (_nb, _sb, w) in enumerate(self.conds):
            w.setVisible(i == 0 or kind != R.ONLY)
        self.more.setVisible(kind != R.ONLY and len(self.conds) < 4)
        for w in (self.kind, self.value, self.range_label, self.range_box):
            w.setVisible(kind != R.ONLY)
        many = self.doc.net.nodes[self.key[0]].n > 2
        self.level.setVisible(many)
        self.level_label.setVisible(many)
        net = self.doc.net
        bars, text = [], ""
        try:
            r = self.rule()
            if isinstance(r, str):
                text = r
            else:
                trial = net.copy()
                extra = R.add(trial, self.key[1], r, self.at)
                c = trial.nodes[self.key[1]]
                bars = [(t, v) for t, v, _on in R.combinations(trial, c.id, r)]
                text = " ".join([R.words(trial, c, r, self.key[0]) + ".", *extra])
        except ModelError as e:
            text = str(e)
            bars = []
        self.bars.set_rows(bars, f"{net.nodes[self.key[1]].name}, with none of its other causes present")
        self.bars.setVisible(bool(bars))
        self.says.setText(text)
        self.says.setVisible(bool(text))
        self.ok.setEnabled(bool(bars))

    def apply(self) -> bool:
        net = self.doc.net
        if self.key not in net.arcs:
            self.doc.message.emit("That arrow is no longer there.")
            return False
        try:
            r = self.rule()
            if isinstance(r, str):
                return False
            now = (net.nodes[self.key[1]].effects or {}).get("rules") or []
            if self.at is not None and (self.at >= len(now) or now[self.at] != self.old):
                self.doc.message.emit("That number was changed meanwhile.")
                return False
            said = R.add(net, self.key[1], r, self.at)
        except ModelError as e:
            self.doc.message.emit(str(e))
            return False
        self.doc.commit("Make a number depend on something", "structure")
        if said:
            self.doc.message.emit(" ".join(said))
        return True


def open_rule(doc, key, at=None, parent=None):
    key = tuple(key)
    if key not in doc.net.arcs or not fits(doc.net, *key) and at is None:
        return None
    dlg = RuleDialog(doc, key, at, parent)
    dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dlg.accepted.connect(dlg.apply)
    dlg.open()
    return dlg
