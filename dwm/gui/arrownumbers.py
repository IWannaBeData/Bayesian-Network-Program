"""The short form that gives an arrow its numbers: how common the child is without the parent, and how much the
parent changes that. It opens after an arrow is drawn, from the arrow's page, from the message that says why
nothing moved, and from "Use this number" on a study."""
from __future__ import annotations

import math

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QRadioButton,
                               QVBoxLayout)

from ..core import definitions as D
from ..core import linknumbers as K
from ..core import measures as M
from ..core import onepaper as P
from ..core.model import CHANCE, ModelError
from ..core.ranking import correction_state
from . import theme as T
from .charts import EffectBars, pct
from .document import settings
from .widgets import HelpButton, NumberEdit, hint, reading, row, warn

ASK_KEY = "ask_arrow_numbers"       # "0": do not open the form when an arrow is drawn


def asks_when_drawn() -> bool:
    return str(settings().value(ASK_KEY, "1")).lower() not in ("0", "false")


def state_text(node, i: int) -> str:
    s = node.states[i]
    return s.label or s.name


class ArrowNumbersDialog(QDialog):
    """parent -> child, with the numbers typed here or taken from one study on the arrow (`source`)."""

    KINDS = [("chance", "Chance with it"), ("odds", "Odds ratio"), ("risk", "Relative risk")]

    def __init__(self, doc, key, source=None, drawn=False, parent=None):
        super().__init__(parent)
        self.doc, self.key, self.source = doc, tuple(key), source
        net = doc.net
        p, c = net.nodes[key[0]], net.nodes[key[1]]
        self.absent = D.absent_state(p)
        self.levels = [i for i in range(p.n) if i != self.absent]
        self.yes = K.outcome(net, key[1])
        self.others = K.other_causes(net, *self.key)
        self.setWindowTitle(f"{p.name} → {c.name}")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        if source is not None:
            lay.addWidget(row(reading(f"{source.short()}   {source.label()}"),
                              HelpButton("usenumber"), spacing=4))
            bad = correction_state(source.corrections)
            if bad == "Retracted":
                lay.addWidget(warn("RETRACTED: normally not used."))
            elif bad in ("Corrected", "Expression of concern"):
                lay.addWidget(warn(f"{bad}: check that the number still stands."))
        g = QGridLayout()
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(7)
        out = state_text(c, self.yes)
        what = c.name if out.lower() in ("yes", "present", "true", "positive", "1") else f"{c.name} = {out}"
        self.what = what
        without = f"{p.name}: {state_text(p, self.absent)}"
        head = QLabel(what)
        head.setProperty("role", "title")
        head.setWordWrap(True)
        lay.addWidget(row(head, HelpButton("arrownumbers"), None, spacing=4))
        self.base_label = QLabel(without)
        self.base_label.setToolTip(f"How common {what} is when {p.name} is {state_text(p, self.absent)}")
        self.base_label.setWordWrap(True)
        g.addWidget(self.base_label, 0, 0, 1, 2)
        self.base = NumberEdit(True, "e.g. 8%", 90)
        now = K.starting_chance(net, key[1])
        self.base.set_value(now)
        if now is not None:
            self.base.setText(pct_text(now))
            self.base._shown = self.base.text()
        g.addWidget(self.base, 0, 2)
        self.without = QRadioButton(f"% of {without}")
        self.overall = QRadioButton("% of population")
        self.overall.setToolTip("Studies often report how common something is in the whole population. The chance without "
                                f"{p.name} is then worked out so that the whole still comes to this number.")
        self.without.setChecked(True)
        self.scope = row(None, self.without, self.overall, spacing=12)
        self.prior = None               # the shares of the parent's states, worked out once when needed
        if self.others or p.kind != CHANCE:
            self.scope.hide()
        g.addWidget(self.scope, 1, 0, 1, 3)
        self.kind = QComboBox()
        for code, text in self.KINDS:
            self.kind.addItem(text, code)
        self.kind.setToolTip("What you know: the chance itself, or how many times higher it is.")
        self.kind.setCurrentIndex(1)
        q = QLabel(p.name if len(self.levels) > 1 else f"{p.name}: {state_text(p, self.levels[0])}")
        g.addWidget(q, 2, 0)
        g.addWidget(self.kind, 2, 1)
        self.edits = {}                 # parent state index -> (value, low, high)
        r = 2 if len(self.levels) == 1 else 3
        self.level = None
        if source is not None and len(self.levels) > 1:
            self.level = QComboBox()                # one study, one number: say which state it is about
            for i in self.levels:
                self.level.addItem(state_text(p, i), i)
            g.addWidget(QLabel("for"), 3, 0, Qt.AlignmentFlag.AlignRight)
            g.addWidget(self.level, 3, 1)
            r = 2
        shown = [self.levels[0]] if source is not None else self.levels
        for i in shown:
            if len(self.levels) > 1 and source is None:
                g.addWidget(QLabel(state_text(p, i)), r, 0, 1, 2, Qt.AlignmentFlag.AlignRight)
            e = NumberEdit(False, "e.g. 2.5", 90)
            g.addWidget(e, r, 2)
            self.edits[i] = [e, None, None]
            r += 1
        r = max(r, 4)
        self.range_label = QLabel("95% interval (optional)")
        self.range_label.setStyleSheet(f"color: {T.TEXT_2};")
        i = shown[0]
        self.edits[i][1], self.edits[i][2] = NumberEdit(False, "low", 62), NumberEdit(False, "high", 62)
        g.addWidget(self.range_label, r, 0)
        self.range_box = row(self.edits[i][1], QLabel("–"), self.edits[i][2], spacing=5)
        g.addWidget(self.range_box, r, 1, 1, 2, Qt.AlignmentFlag.AlignRight)
        self.single = len(shown) == 1
        g.setColumnStretch(0, 1)
        lay.addLayout(g)
        self.preview = reading("")
        self.preview.hide()                 # only for what is wrong; the answer itself is drawn
        self.bars = EffectBars()
        lay.addWidget(self.bars)
        lay.addWidget(self.preview)
        self.ask = QCheckBox("Ask for every new arrow")
        self.ask.setChecked(asks_when_drawn())
        self.ask.toggled.connect(lambda on: settings().setValue(ASK_KEY, "1" if on else "0"))
        if not drawn:
            self.ask.hide()
        lay.addWidget(self.ask)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setProperty("primary", "true")
        self.ok.setDefault(True)
        self.ok.setText("Use this number" if source is not None else "Use")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Not now" if drawn else "Cancel")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        if source is not None:
            v, lo, hi = source.number()
            self.kind.setCurrentIndex(self.kind.findData(K.kind_of(source.measure)))
            self.kind.setEnabled(False)
            for e, x in zip(self.edits[i], (v, lo, hi)):
                e.set_value(x, 6)
                e.setReadOnly(True)
                e.setToolTip("As the study reports it. Change it on the study itself.")
        else:
            self._from_model()
        self.kind.currentIndexChanged.connect(lambda _i: self._kind_changed())
        for e in [self.base] + [x for es in self.edits.values() for x in es if x is not None]:
            e.textChanged.connect(lambda _t: self._refresh())
        self.overall.toggled.connect(lambda _on: self._refresh())
        self._kind_changed()
        (self.base if self.base.text() == "" else self.edits[i][0]).setFocus()

    # ---- what is typed
    def _from_model(self):
        """Ratios the arrow already has are shown, so opening the form again changes nothing by itself."""
        c = self.doc.net.nodes[self.key[1]]
        if c.def_type != "effects" or not c.effects:
            return
        fs = (c.effects.get("factors") or {}).get(self.key[0]) or {}
        if not fs or self.yes == 1:
            return
        p = self.doc.net.nodes[self.key[0]]
        self.kind.setCurrentIndex(self.kind.findData(c.effects.get("scale", "odds")))
        for i, es in self.edits.items():
            f = fs.get(p.states[i].name)
            if isinstance(f, dict) and f.get("v"):
                for e, k in zip(es, ("v", "lo", "hi")):
                    if e is not None and f.get(k):
                        e.set_value(f[k][0], 6)

    @staticmethod
    def _read(e, chance: bool):
        """(number or None, is what is typed all right?)"""
        t = e.text().strip()
        if not t:
            return None, True
        if t == getattr(e, "_shown", None) and e.value() is not None:
            return e.value(), True
        v = M.parse_probability(t) if chance else M.parse_number(t)
        if v is None or (chance and not 0 <= v <= 1) or (not chance and v <= 0):
            return None, False
        return v, True

    def _kind_changed(self):
        chance = self.kind.currentData() == "chance"
        for es in self.edits.values():
            es[0].setPlaceholderText("e.g. 20%" if chance else "e.g. 2.5")
        ranges = self.single and not chance
        self.range_label.setVisible(ranges)
        self.range_box.setVisible(ranges)
        self.overall.setEnabled(not chance)
        if chance:
            self.without.setChecked(True)
        self._refresh()

    def answers(self):
        """-> (kind, base, {state name: (v, lo, hi)}, overall), or a sentence saying what is missing."""
        p = self.doc.net.nodes[self.key[0]]
        kind = self.kind.currentData()
        chance = kind == "chance"
        base, ok = self._read(self.base, True)
        if not ok:
            return "The first number is a chance: 8% or 0.08"
        got = {}
        for i, es in self.edits.items():
            vals = []
            for e in es:
                v, ok = (None, True) if e is None or (chance and e is not es[0]) else self._read(e, chance)
                if not ok:
                    return "The second number is a chance: 20% or 0.2" if chance else "A ratio is a number above zero: 2.5"
                vals.append(v)
            if vals[0] is not None:
                at = self.level.currentData() if self.level is not None else i
                if (vals[1] is None) != (vals[2] is None):
                    return "Give both ends of the interval"
                if vals[1] is not None and not vals[1] <= vals[0] <= vals[2]:
                    return "The value must lie inside the interval"
                got[p.states[at].name] = tuple(vals)
        if base is None or not got:
            return ""
        if not chance and not 0 < base < 1:
            return "With a ratio, the first number must be above 0% and below 100%"
        return kind, base, got, self.overall.isChecked() and not self.others

    def _refresh(self):
        a = self.answers()
        p = self.doc.net.nodes[self.key[0]]
        if isinstance(a, str):
            base = self._read(self.base, True)[0]
            half = [(f"{p.name}: {state_text(p, i)}", math.nan) for i in self.edits if self.level is None]
            if not a and base is not None and half and not self.overall.isChecked():        # the first bar already stands
                self._say("", half + [(f"{p.name}: {state_text(p, self.absent)}", base)])
                self.ok.setEnabled(False)
            else:
                self._say(a, [])
            return
        kind, base, got, overall = a
        net = self.doc.net
        p = net.nodes[self.key[0]]
        try:
            if overall:
                if self.prior is None:
                    self.prior = K.shares_of(net, self.key[0])
                base = K.chance_without(net, self.key[0], got, kind, base, self.prior)
            bars = []
            parts = [f"{pct(base)} when {p.name} is {state_text(p, self.absent)}"]
            for st, (v, _lo, _hi) in got.items():
                x = v if kind == "chance" else M.apply_or(base, v) if kind == "odds" else base * v
                if x > 1 + 1e-12:
                    raise ModelError("That passes 100%. Try an odds ratio, or a lower first number.")
                bars.append((f"{p.name}: {state_text(p, p.state_index(st))}", min(1.0, x)))
                parts.append(f"{pct(min(1.0, x))} when it is {state_text(p, p.state_index(st))}")
        except ModelError as e:
            self._say(str(e), [])
            return
        bars.append((f"{p.name}: {state_text(p, self.absent)}", base))
        extra = " (with none of its other causes present)" if self.others else ""
        self._say(f"So {self.what} is {', '.join(parts)}{extra}.", bars)

    def _say(self, text: str, bars: list):
        """The answer as bars, or, without bars, what is still wrong in words."""
        self.preview.setText(text)
        self.preview.setVisible(bool(text) and not bars)
        self.bars.set_rows(bars, text)
        self.bars.setVisible(bool(bars))
        self.ok.setEnabled(bool(bars))

    # ---- doing it
    def _let_go(self, net) -> bool:
        """A typed number is nobody's paper. It counts as a guess where there was a paper or a guess before."""
        a = net.arcs[self.key]
        self._was_guess = a.basis == "guess" or bool(P.selected(net, ("arc",) + self.key))
        return True

    def apply(self) -> bool:
        """Put the numbers into the network. False when something was in the way (and was said)."""
        a = self.answers()
        if isinstance(a, str):
            return False
        kind, base, got, overall = a
        net = self.doc.net
        if self.key not in net.arcs:
            self.doc.message.emit("That arrow is no longer there.")
            return False
        try:
            if self.source is not None:
                s = net.arcs[self.key].source_by_uid(self.source.uid)
                if s is None:
                    self.doc.message.emit("That study is no longer there.")
                    return False
                said = K.use_study(net, ("arc",) + self.key, s, base, overall, next(iter(got)))
            elif self._let_go(net) and kind == "chance":
                said = K.set_chances(net, *self.key, {k: v[0] for k, v in got.items()}, base)
            else:
                said = K.set_ratio(net, *self.key, got, kind, base, overall)
        except ModelError as e:
            self.doc.message.emit(str(e))
            return False
        if self.source is None and self._was_guess:
            P.drop(net, ("arc",) + self.key)
        self.doc.commit("Use a study's number" if self.source is not None else "Set the arrow's numbers", "structure")
        if said:
            self.doc.message.emit(" ".join(said))
        return True


def pct_text(v: float) -> str:
    """A chance as people type it, with enough digits to be the same number again."""
    return f"{v * 100:.6g}%"


def open_arrow_numbers(doc, key, source=None, drawn=False, parent=None):
    """Open the form without holding up the rest of the program. None (with a message) when a ratio does not fit."""
    if tuple(key) not in doc.net.arcs:
        return None
    why = K.why_not(doc.net, *key)
    if why:
        doc.message.emit(why)
        return None
    dlg = ArrowNumbersDialog(doc, key, source, drawn, parent)
    dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dlg.accepted.connect(dlg.apply)
    dlg.open()
    return dlg


def use_study(doc, where, source, parent=None):
    """The "Use this number" button. Asks only for what the study does not say."""
    if where[0] == "arc" and K.kind_of(source.measure) in ("odds", "risk") and not P.by_equation(doc.net, where[2]):
        return open_arrow_numbers(doc, where[1:], source, parent=parent)
    try:
        said = P.pick(doc.net, where, source)
    except ModelError as e:
        doc.message.emit(str(e))
        return None
    doc.commit("Use a study's number", "structure")
    n = doc.net.nodes[where[-1]]
    bad = correction_state(source.corrections)
    doc.message.emit(" ".join([f"{source.short()} is now used for {n.name}. Ctrl+Z takes it back."] + said +
                              (["This paper is marked as RETRACTED."] if bad == "Retracted" else [])))
    return None


def usable(source, where) -> bool:
    """Can the model take this study's number as it stands, where it is filed?"""
    kind = K.kind_of(source.measure)
    if source.number()[0] is None or where is None:
        return False
    return kind in ("odds", "risk", "sensitivity", "specificity") if where[0] == "arc" else kind == "chance" and where[0] == "node"
