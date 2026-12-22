"""What one arrow holds about its two nodes: how they relate, what the studies report, what the model uses."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QPen
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHeaderView, QLabel, QRadioButton, QScrollArea, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import flow as F
from ..core import linknumbers as K
from ..core import ranking as RK
from ..core import review as R
from ..core.model import CHANCE, RELATIONS, ModelError
from . import theme as T
from .charts import ChartWidget, num, pct
from .arrownumbers import open_arrow_numbers
from .infotabs import TextBox
from .widgets import ElidedLabel, ask_text, button, clear_layout, fmt, heading, hint, link, reading, row, warn

RATIO_MEASURES = {"or", "rr", "hr", "lr+", "lr-", "lr−", "irr", "pr", "smr", "odds ratio", "relative risk", "risk ratio",
                  "hazard ratio", "rate ratio", "likelihood ratio", "prevalence ratio"}


def is_ratio(measure: str) -> bool:
    m = (measure or "").strip().lower()
    return m in RATIO_MEASURES or m.endswith(" ratio")


def study_groups(sources) -> list:
    """Group the studies of one arrow by the measure they report, keeping the order they are given in.

    -> [(measure, [(source, value, low, high)])]; value/low/high are numbers or None when the text is not a number."""
    groups: dict[str, list] = {}
    for s in sources:
        v, lo, hi = s.number()
        groups.setdefault((s.measure or "").strip() or "No measure given", []).append((s, v, lo, hi))
    return list(groups.items())


class ForestPlot(ChartWidget):
    """One line per study: the reported value as a dot and its 95% interval as a line. Nothing is pooled or converted."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []          # (label, value, lo, hi, used, text)
        self.measure = ""
        self.log = False
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(), self.sizePolicy().verticalPolicy().Fixed)

    def set_data(self, measure: str, rows):
        self.measure = measure
        self.rows = [r for r in rows if r[1] is not None]
        self.log = is_ratio(measure) and all(r[1] > 0 and (r[2] is None or r[2] > 0) for r in self.rows)
        self.setFixedHeight(self.sizeHint().height())
        self.update()

    def sizeHint(self):
        return QSize(320, 16 + 22 * max(1, len(self.rows)) + 34)

    def paint(self, p, r):
        f = T.font(8.5)
        p.setFont(f)
        fm = p.fontMetrics()
        if not self.rows:
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "The reported values are not plain numbers, so there is nothing to draw")
            return
        lab_w = min(r.width() * 0.34, max(fm.horizontalAdvance(x[0]) for x in self.rows) + 8)
        txt_w = max(fm.horizontalAdvance(x[5]) for x in self.rows) + 8
        plot = QRectF(r.left() + lab_w, r.top() + 14, max(40.0, r.width() - lab_w - txt_w), 22 * len(self.rows))
        vals = [v for x in self.rows for v in (x[1], x[2], x[3]) if v is not None]
        lo, hi = min(vals), max(vals)
        ref = None
        if self.log:
            ref = 1.0
            lo, hi = min(lo, 1.0), max(hi, 1.0)
            a, b = math.log(lo), math.log(hi)
            pad = max(0.08, (b - a) * 0.08)
            a, b = a - pad, b + pad
            X = lambda v: plot.left() + (math.log(v) - a) / (b - a) * plot.width()
            ticks = [t for t in (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000) if a <= math.log(t) <= b]
            if len(ticks) > 6:
                ticks = [t for t in ticks if str(t)[0] in "1"] or ticks[::2]
        else:
            if lo >= 0 and hi <= 1:
                lo = 0.0
            pad = max(1e-9, (hi - lo) * 0.08) or 0.5
            a, b = (lo if lo == 0 else lo - pad), hi + pad
            if b <= a:
                b = a + 1.0
            X = lambda v: plot.left() + (v - a) / (b - a) * plot.width()
            step = 10 ** math.floor(math.log10((b - a) / 3)) if b > a else 1.0
            for mul in (1, 2, 5, 10):
                if (b - a) / (step * mul) <= 5:
                    step *= mul
                    break
            t0 = math.ceil(a / step) * step
            ticks = [round(t0 + i * step, 10) for i in range(int((b - t0) / step) + 1)]
        p.setFont(T.font(8, True))
        p.setPen(T.qc(T.TEXT_2))
        p.drawText(QRectF(r.left(), r.top() - 2, r.width(), 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"{self.measure}, as reported" + ("  (ratio scale)" if self.log else ""))
        p.setFont(f)
        for t in ticks:
            x = X(t)
            p.setPen(QPen(T.qc(T.GRID), 1))
            p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(QRectF(x - 24, plot.bottom() + 2, 48, 14), Qt.AlignmentFlag.AlignCenter, f"{t:g}")
        if ref is not None:
            p.setPen(QPen(T.qc(T.TEXT_3), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(X(ref), plot.top() - 2), QPointF(X(ref), plot.bottom()))
        for i, (label, v, l, h, used, text) in enumerate(self.rows):
            y = plot.top() + 22 * i + 11
            p.setPen(T.qc(T.TEXT if used else T.TEXT_2))
            p.drawText(QRectF(r.left(), y - 9, lab_w - 6, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(label, Qt.TextElideMode.ElideRight, int(lab_w - 6)))
            color = T.qc(T.ACCENT if used else T.BAR_PRIOR)
            if l is not None and h is not None:
                p.setPen(QPen(color, 1.6))
                x1, x2 = max(plot.left(), X(l)), min(plot.right(), X(h))
                p.drawLine(QPointF(x1, y), QPointF(x2, y))
                p.drawLine(QPointF(x1, y - 3), QPointF(x1, y + 3))
                p.drawLine(QPointF(x2, y - 3), QPointF(x2, y + 3))
            p.setPen(QPen(T.qc(T.PANEL), 1))
            p.setBrush(color)
            p.drawRect(QRectF(X(v) - 3.5, y - 3.5, 7, 7))
            p.setPen(T.qc(T.TEXT_2))
            p.drawText(QRectF(plot.right() + 6, y - 9, txt_w, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
            self._hit.append((QRectF(r.left(), y - 11, r.width(), 22), i,
                              f"{label}: {self.measure} {text}" + ("\nUsed in the model" if used else "")))


def arc_effect(doc, parent: str, child: str):
    """What the model gives for the child in each state of the parent (nothing else observed).

    -> (rows [(parent state, [P(child state)])], error text). Cached on the document per version of the network."""
    net = doc.net
    key = (net.struct_rev, net.param_rev, parent, child)
    cache = getattr(doc, "_arc_effect", None)
    if cache is not None and cache[0] == key:
        return cache[1]
    rows, err = [], ""
    try:
        eng = net.engine()
        for s in net.nodes[parent].states:
            r = eng.infer({parent: {"kind": "hard", "state": s.name}})
            if r.error:
                err = str(r.error)
                break
            rows.append((s.label or s.name, [float(x) for x in r[child]]))
    except Exception as e:      # noqa: BLE001
        err = str(e)
    out = (rows, err)
    doc._arc_effect = (key, out)
    return out


def direction_text(p, c, sign: int) -> str:
    """One plain sentence for the direction of an arrow, naming the states it is about."""
    if sign == 0:
        return "Whether it raises or lowers depends on the other parents."
    pv = p.state_values()
    hi = p.states[-1] if (pv is not None and pv[0] < pv[-1]) else p.states[0]
    hi_name = hi.label or hi.name
    cv = c.state_values()
    if cv is not None and c.n > 2:
        return f"{p.name} = {hi_name} goes with a {'higher' if sign > 0 else 'lower'} {c.name}."
    top = c.states[max(range(c.n), key=lambda i: cv[i])] if cv is not None else c.states[0]
    return f"{p.name} = {hi_name} makes {c.name} = {top.label or top.name} {'more' if sign > 0 else 'less'} likely."


class RelationTab(QWidget):
    """The arrow's own page: everything it holds about the two nodes it joins."""

    AUTO_LIMIT = 600        # above this many nodes the model read-out waits for a click

    def __init__(self, doc, key, add_study=None, show_sources=None, set_used=None, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.key = tuple(key)
        self.add_study, self.show_sources, self.set_used = add_study, show_sources, set_used
        self._loading = False
        self._asked = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(sa)
        w = QWidget()
        sa.setWidget(w)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(6)
        lay.addWidget(heading("What the model uses", "strength"))
        self.model = QWidget()
        self.model_lay = QVBoxLayout(self.model)
        self.model_lay.setContentsMargins(0, 0, 0, 0)
        self.model_lay.setSpacing(6)
        lay.addWidget(self.model)
        lay.addWidget(heading("How the two relate", "arrowinfo"))
        self.first, self.second = ElidedLabel(""), ElidedLabel("")
        for lab in (self.first, self.second):
            lab.setStyleSheet("font-weight: 600;")
        self.relation = QComboBox()
        self.relation.setEditable(True)
        self.relation.addItems(RELATIONS)
        self.relation.lineEdit().setPlaceholderText("choose or type, for example: causes")
        self.relation.setToolTip("In words, how the first node relates to the second. It is a note for readers; the numbers come from the tables.")
        self.relation.activated.connect(lambda _i: self._set_relation())
        self.relation.lineEdit().editingFinished.connect(self._set_relation)
        lay.addWidget(self.first)
        lay.addWidget(self.relation)
        lay.addWidget(self.second)
        self.description = TextBox(height=46, placeholder="The relationship in a sentence: how it works, when it holds")
        self.description.committed.connect(self._set_description)
        lay.addWidget(self.description)
        # ---- the arrow button: could something else explain this link?
        lay.addWidget(heading("Could something else explain this link?", "confounding"))
        self.conf = {}
        for code, text, tip in (
                ("", "Not set", "Nothing is claimed either way. The arrow works exactly the same for every question."),
                ("none", "No: clean", "You are confident that nothing else sits behind both nodes: changing the first really changes the second."),
                ("possible", "Maybe something else", "Something else may move both nodes, so part of this link may not be cause and effect.")):
            b = QRadioButton(text)
            b.setToolTip(tip + "\nThis mark never changes a number. It is listed with the answer when you set a node by intervention.")
            b.toggled.connect(lambda on, c=code: self._set_confounding(c) if on else None)
            self.conf[code] = b
        lay.addWidget(row(self.conf[""], self.conf["none"], self.conf["possible"], None, spacing=12))
        self.conf_more = row(link("Add the “something else” as a node…", self._add_shared_cause,
                                  "Add a node that points at both ends of this arrow, so the model itself holds the other explanation"), None)
        lay.addWidget(self.conf_more)
        self.studies_head = heading("What the studies report", "arrowinfo", extra=[
            link("Open the list", lambda: self.show_sources() if self.show_sources else None,
                 "Every detail of each study: citation, excerpt, pictures and files"),
            link("Add a study", lambda: self.add_study() if self.add_study else None,
                 "Add a study about these two nodes to this arrow")])
        lay.addWidget(self.studies_head)
        self.studies = QWidget()
        self.studies_lay = QVBoxLayout(self.studies)
        self.studies_lay.setContentsMargins(0, 0, 0, 0)
        self.studies_lay.setSpacing(6)
        lay.addWidget(self.studies)
        lay.addStretch(1)
        self.build()

    @property
    def arc(self):
        return self.doc.net.arcs.get(self.key)

    def build(self):
        a = self.arc
        if a is None:
            return
        net = self.doc.net
        self._loading = True
        self.first.setFullText(net.nodes[a.parent].name)
        self.second.setFullText(net.nodes[a.child].name)
        if not self.relation.lineEdit().hasFocus():
            self.relation.setCurrentText(a.relation)
        self.description.set_text(a.description)
        self.conf.get(a.confounding, self.conf[""]).setChecked(True)
        self.conf_more.setVisible(a.confounding == "possible")
        self._loading = False
        self.build_studies()
        self.build_model()

    # ---- words
    def _set_relation(self):
        a = self.arc
        t = " ".join(self.relation.currentText().split())
        if a is None or self._loading or a.relation == t:
            return
        a.relation = t
        self.doc.commit("Describe relationship", "info", origin=self)

    def _set_confounding(self, code):
        a = self.arc
        if a is None or self._loading or a.confounding == code:
            return
        a.confounding = code
        self.conf_more.setVisible(code == "possible")
        self.doc.commit("Mark arrow", "info", origin=self)

    def _add_shared_cause(self):
        a = self.arc
        if a is None:
            return
        net = self.doc.net
        name = ask_text(self, "Add the something else", "Name of the thing that may move both nodes:",
                        f"Shared cause of {net.nodes[a.parent].name} and {net.nodes[a.child].name}")
        if not name or not name.strip():
            return
        try:
            R.add_shared_cause(net, a.parent, a.child, name)
        except ModelError as e:
            self.doc.message.emit(str(e))
            return
        self.doc.commit("Add shared cause", "structure")

    def _set_description(self, text):
        a = self.arc
        if a is None or self._loading or a.description == text.strip():
            return
        a.description = text.strip()
        self.doc.commit("Describe relationship", "info", origin=self)

    # ---- studies
    def build_studies(self):
        clear_layout(self.studies_lay)
        a = self.arc
        if a is None:
            return
        if not a.sources:
            self.studies_lay.addWidget(hint("No study on this arrow yet. Add each study that reports on these two nodes: "
                                            "several studies can sit side by side here, each with its own number."))
            return
        used = sum(1 for s in a.sources if s.used)
        n = len(a.sources)
        text = f"{n} stud{'y' if n == 1 else 'ies'} on this arrow" + (f", {used} used for the model's numbers." if used else ". None is marked as used in the model.")
        self.studies_lay.addWidget(_caption(text))
        gone = [s for s in a.sources if RK.is_retracted(s)]
        if gone:
            self.studies_lay.addWidget(warn(("One study here is RETRACTED: " if len(gone) == 1 else f"{len(gone)} studies here are RETRACTED: ")
                                            + "; ".join(s.label() for s in gone[:4]) + ("…" if len(gone) > 4 else "") + "."))
        for measure, items in study_groups(RK.ranked(a.sources, self.doc.net)):
            rows = []
            for s, v, lo, hi in items:
                text = s.value + (f" ({s.ci_low}–{s.ci_high})" if s.ci_low or s.ci_high else "")
                rows.append((("RETRACTED: " if RK.is_retracted(s) else "") + s.label(), v, lo, hi, bool(s.used), text))
            plain = [r for r in rows if r[1] is not None]
            if plain:
                fp = ForestPlot()
                fp.set_data(measure, rows)
                self.studies_lay.addWidget(fp)
            rest = [r for r in rows if r[1] is None]
            if rest:
                self.studies_lay.addWidget(hint(f"{measure}: " + "; ".join(f"{r[0]} {r[5]}".strip() for r in rest)))
        self.studies_lay.addWidget(hint("Values are shown exactly as reported, most important first. Nothing is pooled or converted. To put one into "
                                        "the calculation, open the list and click “Use this number”."))

    # ---- the model
    def build_model(self):
        clear_layout(self.model_lay)
        a = self.arc
        if a is None:
            return
        net = self.doc.net
        p, c = net.nodes[a.parent], net.nodes[a.child]
        if not a.used:
            self.model_lay.addWidget(reading("Nothing: this arrow is for reference only. It records the relationship and its "
                                             "studies, and changes no result."))
            if self.set_used is not None:
                self.model_lay.addWidget(row(button("Use it in the calculation", lambda: self.set_used(True),
                                                    tip=f"Make {p.name} a parent of {c.name}, so its table gets a column for it"), None))
            return
        if c.kind != CHANCE:
            self.model_lay.addWidget(reading(f"{p.name} is an input to {c.name}."))
            return
        if not K.why_not(net, a.parent, a.child):
            flat = F.matters(net, a.child, a.parent) is False
            if flat:
                self.model_lay.addWidget(warn(f"This arrow has no effect yet: {c.name} has the same chances whatever {p.name} is."))
            self.model_lay.addWidget(row(button("Set the numbers…" if flat else "Change the numbers…",
                                                lambda: open_arrow_numbers(self.doc, self.key, parent=self), primary=flat,
                                                tip=f"Two numbers: how common {c.name} is without {p.name}, and how much {p.name} changes that"),
                                         None))
            if flat:
                return
        st, sign = self.doc.influences().get(self.key, (0.0, 0))
        word = "very weak" if st < 0.02 else "weak" if st < 0.1 else "moderate" if st < 0.3 else "strong" if st < 0.6 else "very strong"
        lab = reading(f"A {word} influence (strength {fmt(st, 2)} on a scale from 0 to 1). {direction_text(p, c, sign)}")
        lab.setToolTip("Strength is the average distance between the rows of the child's table for different states of this parent,\n"
                       "with every combination of the other parents counted equally. 0 means the parent changes nothing,\n"
                       "1 means it decides the child completely. It is what Arrow strength draws as thickness.")
        self.model_lay.addWidget(lab)
        if len(net.nodes) > self.AUTO_LIMIT and not self._asked:
            self.model_lay.addWidget(row(link("Work out the table for each state", self._ask,
                                              "On a network this large the table is worked out when you ask for it"), None))
            return
        rows, err = arc_effect(self.doc, a.parent, a.child)
        if err or not rows:
            if err:
                self.model_lay.addWidget(hint("The table could not be worked out: " + err))
            return
        t = QTableWidget(len(rows), c.n)
        t.setHorizontalHeaderLabels([s.label or s.name for s in c.states])
        t.setVerticalHeaderLabels([f"{p.name} = {name}" for name, _d in rows])
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        t.verticalHeader().setDefaultSectionSize(24)
        for i, (_name, dist) in enumerate(rows):
            for j, v in enumerate(dist):
                it = QTableWidgetItem(pct(v))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                t.setItem(i, j, it)
        t.setFixedHeight(t.horizontalHeader().sizeHint().height() + 24 * len(rows) + 4)
        t.setToolTip(f"What the model gives for {c.name} when {p.name} is known and nothing else is")
        self.model_lay.addWidget(_caption(f"{c.name}, when only {p.name} is known:"))
        self.model_lay.addWidget(t)
        if len(rows) == 2 and c.n == 2:
            p1, p0 = rows[0][1][0], rows[1][1][0]
            bits = [f"difference {fmt((p1 - p0) * 100, 3)} points"]
            if p0 > 0:
                bits.append(f"risk ratio {num(p1 / p0)}")
            if 0 < p0 < 1 and 0 < p1 < 1:
                bits.append(f"odds ratio {num((p1 / (1 - p1)) / (p0 / (1 - p0)))}")
            self.model_lay.addWidget(hint(f"So the model has, for {c.states[0].label or c.states[0].name} with "
                                          f"{p.name} = {rows[0][0]} against {rows[1][0]}: " + ", ".join(bits) +
                                          ". These are worked out from the model for comparison with the studies; they are not reported values."))

    def _ask(self):
        self._asked = True
        self.build_model()


def _caption(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setStyleSheet(f"color: {T.TEXT_2};")
    return lab
