"""Regression in a node, and the picture of how one parent changes a node."""
from __future__ import annotations

import math

from PySide6.QtCore import QTimer, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QPainterPath, QPen
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QRadioButton, QVBoxLayout, QWidget)

from ..core import analysis as A
from ..core import definitions as D
from ..core import onepaper
from ..core.model import CHANCE, DEF_EXPR, ModelError
from . import theme as T
from .charts import ChartWidget, _ticks, num, pct, points, tick_pct
from .widgets import HelpButton, NumberEdit, beep, button, fmt, heading, hint, reading, row


class ResponseChart(ChartWidget):
    """A node's answer along the states of one parent: one line per series, and the equation's own curve if there is one."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.x_names, self.x_values = [], None
        self.series = []            # (name, [y per parent state], color)
        self.curve = None           # (xs, ys)
        self.prob = True
        self.xlabel = ""
        self.setFixedHeight(190)

    def set_data(self, x_names, x_values, series, curve=None, prob=True, xlabel=""):
        self.x_names, self.x_values, self.series, self.curve, self.prob, self.xlabel = (
            list(x_names), x_values, list(series), curve, prob, xlabel)
        self.update()

    def sizeHint(self):
        return QSize(320, 190)

    def _labels(self, fm, xpos, plot):
        """Which state names fit under the axis without touching: the first and the last, then those between.
        -> (middle, width, state) of each"""
        placed = []
        order = sorted(range(len(xpos)), key=lambda i: xpos[i])
        for i in order[:1] + order[-1:] + order[1:-1]:
            w = min(fm.horizontalAdvance(self.x_names[i]) + 4.0, max(60.0, plot.width() / len(xpos)))
            x = min(max(xpos[i], plot.left() - 30 + w / 2), plot.right() + 10 - w / 2)
            if all(abs(x - q) >= (w + v) / 2 + 4 for q, v, _j in placed):
                placed.append((x, w, i))
        return placed

    def paint(self, p, r):
        f = T.font(8.5)
        p.setFont(f)
        fm = p.fontMetrics()
        if not self.series or not self.x_names:
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "Nothing to draw yet")
            return
        legend = len(self.series) > 1
        top = r.top() + (18 if legend else 4)
        plot = QRectF(r.left() + 44, top, r.width() - 56, r.bottom() - top - 34)
        ys = [y for _n, vals, _c in self.series for y in vals if y == y]
        if self.curve:
            ys += [y for y in self.curve[1] if y == y]
        lo, hi = (min(ys), max(ys)) if ys else (0.0, 1.0)
        if self.prob:
            lo = 0.0
            hi = min(1.0, max(hi * 1.15, 0.02))
            if hi > 0.6:
                hi = 1.0
        else:
            pad = (hi - lo) * 0.12 or max(1.0, abs(hi) * 0.1)
            lo, hi = lo - pad, hi + pad
        numeric = self.x_values is not None and len(set(self.x_values)) == len(self.x_values) and len(self.x_values) > 1
        if numeric:
            xs_all = list(self.x_values) + (list(self.curve[0]) if self.curve else [])
            xa, xb = min(xs_all), max(xs_all)
            span = (xb - xa) or 1.0
            X = lambda v: plot.left() + 8 + (v - xa) / span * (plot.width() - 16)
            xpos = [X(v) for v in self.x_values]
        else:
            k = len(self.x_names)
            xpos = [plot.left() + plot.width() * (i + 0.5) / k for i in range(k)]
            X = None
        Y = lambda v: plot.bottom() - (v - lo) / ((hi - lo) or 1.0) * plot.height()
        for t in _ticks(lo, hi, 4):
            p.setPen(QPen(T.qc(T.GRID), 1))
            p.drawLine(QPointF(plot.left(), Y(t)), QPointF(plot.right(), Y(t)))
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(QRectF(r.left(), Y(t) - 8, 40, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       tick_pct(t) if self.prob else num(t))
        for x, w, i in self._labels(fm, xpos, plot):
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(QRectF(x - w / 2, plot.bottom() + 3, w, 14), Qt.AlignmentFlag.AlignCenter,
                       fm.elidedText(self.x_names[i], Qt.TextElideMode.ElideRight, math.ceil(w)))
        p.setPen(T.qc(T.TEXT_2))
        p.drawText(QRectF(plot.left(), plot.bottom() + 17, plot.width(), 15), Qt.AlignmentFlag.AlignCenter,
                   fm.elidedText(self.xlabel, Qt.TextElideMode.ElideRight, int(plot.width())))
        if self.curve and numeric:
            path = QPainterPath()
            for i, (x, y) in enumerate(zip(*self.curve)):
                pt = QPointF(X(x), Y(y))
                path.lineTo(pt) if i else path.moveTo(pt)
            p.setPen(QPen(T.qc(T.ACCENT, 110), 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        lx = plot.left()
        for name, vals, color in self.series:
            col = T.qc(color)
            pts = [QPointF(x, Y(v)) for x, v in zip(xpos, vals) if v == v]
            if not (self.curve and numeric and len(self.series) == 1):
                p.setPen(QPen(col, 1.8))
                for a, b in zip(pts, pts[1:]):
                    p.drawLine(a, b)
            p.setPen(QPen(T.qc(T.PANEL), 1.2))
            p.setBrush(col)
            for i, pt in enumerate(pts):
                p.drawEllipse(pt, 4, 4)
                v = vals[i]
                self._hit.append((QRectF(pt.x() - 9, pt.y() - 9, 18, 18), i,
                                  f"{self.xlabel} = {self.x_names[i]}\n{name}: {pct(v, 2) if self.prob else num(v, 4)}"))
            if legend:
                w = fm.horizontalAdvance(name) + 22
                if lx + w <= r.right():
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(col)
                    p.drawEllipse(QPointF(lx + 5, r.top() + 7), 3.5, 3.5)
                    p.setPen(T.qc(T.TEXT_2))
                    p.drawText(QRectF(lx + 12, r.top(), w, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
                    lx += w + 4


class ResponsePanel(QWidget):
    """Under a node's numbers: pick one of its parents and see how the node answers to each of that parent's states."""

    def __init__(self, doc, nid: str, parent=None):
        super().__init__(parent)
        self.doc, self.nid = doc, nid
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(6)
        self.head = heading("How a parent changes this node", "response")
        lay.addWidget(self.head)
        self.pick = QComboBox()
        self.pick.setToolTip("The parent to follow. The other parents are averaged at their current probabilities.")
        self.pick.activated.connect(lambda _i: self.refresh())
        lay.addWidget(self.pick)
        self.chart = ResponseChart()
        lay.addWidget(self.chart)
        self.text = reading("")
        lay.addWidget(self.text)
        self.note = hint("")
        lay.addWidget(self.note)
        self.refresh()

    def refresh(self):
        net = self.doc.net
        n = net.nodes.get(self.nid)
        show = n is not None and n.kind == CHANCE and bool(n.parents)
        # never shown before it sits in its page: on its own it would be a window for an instant
        if not show:
            self.hide()
        elif self.parent() is not None:
            self.show()
        if not show:
            return
        cur = self.pick.currentData()
        self.pick.blockSignals(True)
        self.pick.clear()
        for pid in n.parents:
            self.pick.addItem(net.nodes[pid].name, pid)
        i = self.pick.findData(cur)
        self.pick.setCurrentIndex(i if i >= 0 else 0)
        self.pick.blockSignals(False)
        self.pick.setVisible(len(n.parents) > 1)
        pid = self.pick.currentData()
        p = net.nodes[pid]
        self.chart.setVisible(n.basis != "not known")
        if n.basis == "not known":
            self.chart.set_data([], None, [])
            self.text.setText("Not known yet: some of its numbers are missing.")
            self.note.setText("")
            return
        try:
            weights = {q: self.doc.marginal(q) for q in n.parents}
            typed = {q: e["value"] for q, e in net.evidence.items()
                     if q in n.parents and e.get("kind", "hard") != "soft" and e.get("value") is not None}
            res = A.response(net, n.id, pid, weights=weights, numbers=typed)
        except Exception as e:      # noqa: BLE001 - shown to the user
            self.chart.set_data([], None, [])
            self.text.setText("This could not be worked out: " + str(e))
            self.note.setText("")
            return
        dist, exp = res["dist"], res["expected"]
        names = res["x_names"]
        curve = (res["curve"]["x"], res["curve"]["y"]) if res["curve"] else None
        chance = n.n == 2 and not D.two_ranges(n)
        if chance:
            first = n.states[0].label or n.states[0].name
            vals = [float(v) for v in dist[:, 0]]
            self.chart.set_data(names, res["x_values"], [(f"{n.name} = {first}", vals, T.ACCENT)], curve, True, p.name)
            what = f"the chance that {n.name} is {first}"
            show_v = lambda v: pct(v)
        elif exp is not None:
            vals = [float(v) for v in exp]
            self.chart.set_data(names, res["x_values"], [(f"Average {n.name}", vals, T.ACCENT)], curve, False, p.name)
            what = f"the average of {n.name}"
            show_v = lambda v: num(v, 4)
        else:
            series = [(s.label or s.name, [float(v) for v in dist[:, j]], T.SERIES[j % len(T.SERIES)])
                      for j, s in enumerate(n.states[:8])]
            self.chart.set_data(names, res["x_values"], series, None, True, p.name)
            vals = [float(v) for v in dist[:, 0]]
            what = f"the chance that {n.name} is {n.states[0].label or n.states[0].name}"
            show_v = lambda v: pct(v)
        a, b = vals[0], vals[-1]
        if max(vals) - min(vals) < 1e-9:
            self.text.setText(f"No difference: always {show_v(a)}")
        elif len(vals) == 2:
            change = points(abs(a - b) * 100) if (chance or exp is None) else num(abs(a - b), 3)
            self.text.setText(f"{names[0]} {show_v(a)}, {names[1]} {show_v(b)}: {change} {'higher' if a > b else 'lower' if a < b else 'apart'} with {names[0]}")
        else:
            k_hi = max(range(len(vals)), key=lambda i: vals[i])
            k_lo = min(range(len(vals)), key=lambda i: vals[i])
            self.text.setText(f"Across {p.name}, {what} runs from {show_v(vals[k_lo])} (at {names[k_lo]}) to "
                              f"{show_v(vals[k_hi])} (at {names[k_hi]}).")
        others = len(n.parents) - 1
        bits = []
        if others:
            free = others - len(res["held"])
        if others and free:
            bits.append(f"The other {'parent is' if free == 1 else str(free) + ' parents are'} averaged at "
                        f"{'its' if free == 1 else 'their'} current probabilities.")
        for q, s in res["held"] if others else ():
            bits.append(f"{net.nodes[q].name} is kept at “{s}”, because how common it is, is not known.")
        if curve:
            bits.append("The line follows the equation between the states; the dots are the states themselves.")
        self.note.setText(" ".join(bits))
        self.note.setVisible(bool(bits))


# ------------------------------------------------------------------ building a regression

class RegressionDialog(QDialog):
    """Fill in the coefficients of a regression; the node then works from that one equation instead of a table."""

    def __init__(self, doc, nid: str, parent=None):
        super().__init__(parent)
        self.doc, self.nid = doc, nid
        net = doc.net
        n = net.nodes[nid]
        self.setWindowTitle(f"Regression for {n.name}")
        self.graph = None
        self.taken = None       # (equation, basis) of a line fitted through the points, while it stands unchanged
        self.sides = QHBoxLayout(self)
        self.sides.setSpacing(10)
        form = QWidget()
        form.setMinimumWidth(598)
        self.sides.addWidget(form)
        lay = QVBoxLayout(form)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(9)
        vals = n.state_values()
        # a yes/no node starts with the straight-line form (each parent adds to the chance); logistic is the other choice
        chance = n.n == 2 and not D.two_ranges(n)
        self.kind = "additive" if chance else ("linear" if vals is not None else "")
        old = D.parse_regression(n.expression) if n.def_type == DEF_EXPR else None
        if old and chance and old.get("kind") in ("additive", "logistic"):
            self.kind = old["kind"]
        elif old and old.get("kind") != self.kind:
            old = None
        if old:
            old = D.plain_terms(net, n, old)
        self.first_name = ""
        self.terms = []         # (parent id, state or None, NumberEdit)
        self.ok_button = None
        if not self.kind:
            lay.addWidget(reading(f"{n.name} has {n.n} states without numbers. A regression needs either a yes/no node "
                                  "(logistic regression) or a node whose states are number ranges (linear regression). "
                                  "Give the states ranges under States, or use two states."))
            bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            bb.rejected.connect(self.reject)
            lay.addWidget(bb)
            return
        first = n.states[0].label or n.states[0].name
        self.first_name = first
        self.form_linear = self.form_logistic = None
        self.intro = None
        if chance:
            self.form_linear = QRadioButton("Linear: each parent adds to the chance")
            self.form_logistic = QRadioButton("Logistic: each parent multiplies the odds")
            self.form_linear.setToolTip("chance = intercept + coefficient × each parent. A coefficient of 0.10 adds ten "
                                        "percentage points. The simplest form to read.")
            self.form_logistic.setToolTip("chance = logistic(intercept + coefficient × each parent). Use it when a paper "
                                          "reports a logistic regression or odds ratios.")
            (self.form_linear if self.kind == "additive" else self.form_logistic).setChecked(True)
            lay.addWidget(row(self.form_linear, self.form_logistic, None, HelpButton("regression"), spacing=12))
            self.intro = reading("")
            lay.addWidget(self.intro)
        else:
            lay.addWidget(row(reading(f"Linear regression: {n.name} is spread around a line, "
                                      "average = intercept + coefficient × each parent, with the spread you give below."),
                              HelpButton("regression"), spacing=4))
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(6)
        self.as_or = QRadioButton("Odds ratios")
        self.as_b = QRadioButton("Coefficients")
        self.as_b.setChecked(True)
        r = 0
        self.scale_row = None
        if chance:
            self.scale_row = row(QLabel("I am typing"), self.as_b, self.as_or, None)
            g.addWidget(self.scale_row, r, 0, 1, 3)
            self.as_or.setToolTip("An odds ratio per unit of the parent, as papers often report it. The coefficient is its natural logarithm.")
            self.as_b.toggled.connect(self._switch_scale)
            r += 1
        g.addWidget(_small("Term"), r, 0)
        self.col_title = _small("Coefficient")
        g.addWidget(self.col_title, r, 1)
        g.addWidget(_small("What one step means"), r, 2)
        r += 1
        self.intercept = NumberEdit(False, width=90)
        g.addWidget(QLabel("Intercept"), r, 0)
        g.addWidget(self.intercept, r, 1)
        self.base = None
        self.base_row = self.zero_note = None
        if chance:
            self.base = NumberEdit(True, "or a chance", 90)
            self.base.setToolTip(f"Instead of an intercept: the chance of {first} when every term below is zero")
            self.base_row = row(_small("or the chance when every term is zero:"), self.base, None)
            self.zero_note = _small(f"the chance of {first} when every term is zero (0.05 is 5%)")
            cell = QWidget()
            cl = QVBoxLayout(cell)
            cl.setContentsMargins(0, 0, 0, 0)
            cl.addWidget(self.base_row)
            cl.addWidget(self.zero_note)
            g.addWidget(cell, r, 2)
            self.base.committed.connect(self._base_typed)
            self.intercept.committed.connect(self._intercept_typed)
        else:
            g.addWidget(_small(f"the average of {n.name} when every term is zero"), r, 2)
        r += 1
        coef = {(t["parent"], t.get("state")): t["coef"] for t in (old or {}).get("terms", [])}
        for pid in n.parents:
            p = net.nodes[pid]
            pv = p.state_values()
            if p.n == 2 or pv is not None:
                e = NumberEdit(False, width=90)
                e.set_value(coef.get((pid, None), 0.0), 6)
                if p.n == 2 and pv is None:
                    step = f"{p.states[0].label or p.states[0].name} against {p.states[1].label or p.states[1].name}"
                else:
                    step = "one more of its number (" + ", ".join(fmt(v, 4) for v in pv[:6]) + ("…" if len(pv) > 6 else "") + ")"
                g.addWidget(_name(p.name), r, 0)
                g.addWidget(e, r, 1)
                g.addWidget(_small(step), r, 2)
                self.terms.append((pid, None, e))
                r += 1
            else:
                ref = p.states[-1]
                for s in p.states[:-1]:
                    e = NumberEdit(False, width=90)
                    e.set_value(coef.get((pid, s.name), 0.0), 6)
                    g.addWidget(_name(f"{p.name} = {s.label or s.name}"), r, 0)
                    g.addWidget(e, r, 1)
                    g.addWidget(_small(f"against {ref.label or ref.name}"), r, 2)
                    self.terms.append((pid, s.name, e))
                    r += 1
        shown = {(pid, st) for pid, st, _e in self.terms}
        for (pid, st), c in coef.items():       # terms the lines above have no place for: kept, and shown as they are
            if (pid, st) not in shown and pid in net.nodes:
                e = NumberEdit(False, width=90)
                e.set_value(c, 6)
                g.addWidget(_name(f"{net.nodes[pid].name} = {st}" if st else net.nodes[pid].name), r, 0)
                g.addWidget(e, r, 1)
                g.addWidget(_small("added when it is in that state"), r, 2)
                self.terms.append((pid, st, e))
                r += 1
        self.sd = None
        if self.kind == "linear":
            self.sd = NumberEdit(False, width=90)
            self.sd.set_value((old or {}).get("sd", max(1e-6, float(vals.max() - vals.min()) / 6 or 1.0)))
            g.addWidget(QLabel("Spread"), r, 0)
            g.addWidget(self.sd, r, 1)
            g.addWidget(_small("standard deviation around the line"), r, 2)
            r += 1
        g.setColumnStretch(2, 1)
        lay.addLayout(g)
        self.intercept.set_value((old or {}).get("intercept", 0.0), 6)
        if self.base is not None and self.kind == "logistic":
            self._intercept_typed()
        if not n.parents:
            lay.addWidget(hint("No parents yet. Draw an arrow into it."))
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        self.preview.setFont(T.font(9.5, mono=True))
        self.preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.preview.setStyleSheet(f"background: {T.BG}; border: 1px solid {T.BORDER}; border-radius: 5px; padding: 7px;")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.preview.setMinimumHeight(64)
        lay.addWidget(_small("The equation the node will use"))
        lay.addWidget(self.preview)
        self.says = hint("")
        lay.addWidget(self.says)
        lay.addStretch(1)
        self.graph_button = button("Show graph", self._toggle_graph,
                                   tip="The equation as a curve while you type, with your own data points and error bars beside it")
        self.graph_button.setVisible(bool(n.parents))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_button = bb.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText("Use this equation")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        end = row(self.graph_button, None, spacing=8)
        end.layout().addWidget(bb)
        lay.addWidget(end)
        for _pid, _st, e in self.terms:
            e.textChanged.connect(lambda _t: self._update())
        for e in (self.intercept, self.sd, self.base):
            if e is not None:
                e.textChanged.connect(lambda _t: self._update())
        if self.form_linear is not None:
            self.form_linear.toggled.connect(self._switch_form)
            self._show_form()
        self._update()
        if n.parents and self.doc.net.settings.get("regression_graph", True) is not False:
            self._toggle_graph()

    # ---- the graph beside the form
    def _toggle_graph(self):
        on = self.graph is None or self.graph.isHidden()
        if on and self.graph is None:
            from .reggraph import RegressionGraph
            self.graph = RegressionGraph(self.doc, self.nid, self)
            self.graph.taken.connect(self._take_line)
            self.finished.connect(self.graph._closed)
            for b in self.graph.findChildren(QPushButton):
                b.setAutoDefault(False)
            self.sides.addWidget(self.graph, 1)
        self.graph.setVisible(on)
        self.graph_button.setText("Hide graph" if on else "Show graph")
        self.doc.net.settings["regression_graph"] = on
        self._draw()
        self.layout().activate()
        size, least = self.sizeHint(), self.minimumSizeHint()
        room = self.screen().availableSize()
        if on:
            self.resize(max(least.width(), min(1120, room.width() - 40)), max(least.height(), min(700, room.height() - 60)))
        else:
            self.setMinimumWidth(620)
            self.resize(620, size.height())

    def _draw(self):
        spec = self.spec()
        if self.graph is not None and not self.graph.isHidden() and spec is not None:
            self.graph.show_equation(D.regression_formula(spec))

    def _take_line(self, spec: dict, sd: float, made: bool):
        """The line fitted through the points becomes the equation in the form."""
        if self.form_linear is not None:
            self.as_b.setChecked(True)
            (self.form_logistic if spec["kind"] == "logistic" else self.form_linear).setChecked(True)
        for pid, st, e in self.terms:
            e.set_value(next((t["coef"] for t in spec["terms"] if t["parent"] == pid and st is None), 0.0), 6)
        self.intercept.set_value(spec["intercept"], 6)
        if self.sd is not None and sd > 0:
            self.sd.set_value(sd, 4)
        if self.kind == "logistic":
            self._intercept_typed()
        self._update()
        now = self.spec()
        self.taken = (D.regression_formula(now), "guess" if made else "worked out") if now else None

    # ---- linear or logistic (yes/no nodes)
    def _show_form(self):
        n = self.doc.net.nodes[self.nid]
        logistic = self.kind == "logistic"
        self.scale_row.setVisible(logistic)
        self.base_row.setVisible(logistic)
        self.zero_note.setVisible(not logistic)
        if logistic:
            self.intro.setText("score = intercept + coefficient × each parent,   chance = 1 / (1 + e^−score)")
            self.col_title.setText("Odds ratio" if self.as_or.isChecked() else "Coefficient")
        else:
            self.intro.setText("chance = intercept + coefficient × each parent   (0.10 adds 10 points)")
            self.col_title.setText("Adds to the chance")
        QTimer.singleShot(0, self._fit)

    def _fit(self):
        """Grow to what the form now shown needs (the logistic form has two more rows)."""
        shown = self.graph is not None and not self.graph.isHidden()
        need = (self.minimumSizeHint() if shown else self.sizeHint()).height()
        if self.height() < need:
            self.resize(self.width(), need)

    def _switch_form(self, _on=None):
        """Change between the two forms. The numbers are carried across so the node says nearly the same thing:
        the chance with every term at zero stays, and so does the chance with each single term one step up."""
        kind = "additive" if self.form_linear.isChecked() else "logistic"
        if kind == self.kind:
            return
        if self.kind == "logistic" and self.as_or.isChecked():
            self.as_b.setChecked(True)          # back to plain coefficients before leaving the logistic form
        b0 = self._read(self.intercept)
        coefs = [self._read(e) for _pid, _st, e in self.terms]
        self.kind = kind
        if b0 is not None:
            def sig(x):
                return 1 / (1 + math.exp(-x)) if x >= 0 else math.exp(x) / (1 + math.exp(x))

            def logit(q):
                q = min(1 - 1e-6, max(1e-6, q))
                return math.log(q / (1 - q))
            if kind == "additive":
                p0 = sig(b0)
                self.intercept.set_value(p0, 6)
                for (_pid, _st, e), c in zip(self.terms, coefs):
                    if c is not None:
                        e.set_value(sig(b0 + c) - p0, 6)
            else:
                l0 = logit(b0)
                self.intercept.set_value(l0, 6)
                for (_pid, _st, e), c in zip(self.terms, coefs):
                    if c is not None:
                        e.set_value(logit(b0 + c) - l0, 6)
        self._show_form()
        if kind == "logistic":
            self._intercept_typed()
        self._update()

    # ---- reading the fields as they stand (also while typing)
    @staticmethod
    def _read(edit):
        from ..core.measures import parse_number
        if edit.text() == getattr(edit, "_shown", None) and edit.value() is not None:
            return edit.value()         # untouched since it was filled in: the exact number, not the rounded text
        t = edit.text().strip()
        return None if not t else parse_number(t)

    def _coef(self, edit):
        v = self._read(edit)
        if v is None:
            return 0.0 if not edit.text().strip() else None
        if self.kind == "logistic" and self.as_or.isChecked():
            return math.log(v) if v > 0 else None
        return v

    def _switch_scale(self, _on=None):
        to_or = self.as_or.isChecked()
        self.col_title.setText("Odds ratio" if to_or else "Coefficient")
        for _pid, _st, e in self.terms:
            v = self._read(e)
            if v is None:
                continue
            if to_or:
                e.set_value(math.exp(v), 6)
            elif v > 0:
                e.set_value(math.log(v), 6)
        self._update()

    def _base_typed(self, _v=None):
        p = self.base.value()
        if p is not None and 0 < p < 1:
            self.intercept.set_value(math.log(p / (1 - p)), 6)
        self._update()

    def _intercept_typed(self, _v=None):
        b = self._read(self.intercept)
        if b is not None and self.base is not None:
            self.base.set_value(1 / (1 + math.exp(-b)), 4)
        self._update()

    def spec(self) -> dict | None:
        b0 = self._read(self.intercept)
        if b0 is None:
            b0 = 0.0 if not self.intercept.text().strip() else None
        if b0 is None:
            return None
        terms = []
        for pid, st, e in self.terms:
            c = self._coef(e)
            if c is None:
                return None
            if c != 0:
                terms.append({"parent": pid, "state": st, "coef": c})
        spec = {"kind": self.kind, "intercept": b0, "terms": terms}
        if self.kind == "linear":
            sd = self._read(self.sd)
            if sd is None or sd <= 0:
                return None
            spec["sd"] = sd
        return spec

    def _update(self):
        if self.ok_button is None:
            return
        spec = self.spec()
        self.ok_button.setEnabled(spec is not None)
        if spec is None:
            self.preview.setText("")
            self.says.setText("A number is missing or not above zero.")
            return
        self.preview.setText(D.regression_formula(spec))
        self._draw()
        n = self.doc.net.nodes[self.nid]
        if self.kind == "logistic":
            p0 = 1 / (1 + math.exp(-spec["intercept"]))
            self.says.setText(f"All terms zero: {pct(p0)}.  Coefficient 0.69 doubles the odds.")
        elif self.kind == "additive":
            p0 = min(1.0, max(0.0, spec["intercept"]))
            self.says.setText(f"All terms zero: {pct(p0)}")
        else:
            self.says.setText(f"All terms zero: average {num(spec['intercept'], 4)}")

    def _accept(self):
        spec = self.spec()
        if spec is None:
            beep()
            return
        net = self.doc.net
        n = net.nodes[self.nid]
        changed_type = n.def_type != DEF_EXPR
        try:
            if changed_type:
                net.set_def_type(self.nid, DEF_EXPR)
            n.expression = D.regression_formula(spec)
            if self.taken and self.taken[0] == n.expression:
                onepaper.drop(net, ("node", self.nid), basis=self.taken[1])
            net.touch_params(n)
            if self.graph is not None:
                n.graph_data = self.graph.points()
        except ModelError as e:
            self.doc.message.emit(str(e))
            return
        self.doc.commit("Build regression", "structure" if changed_type else "params")
        self.accept()


def _small(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setProperty("role", "hint")
    lab.setWordWrap(True)
    return lab


def _name(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    return lab
