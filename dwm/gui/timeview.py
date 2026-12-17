"""Time steps: the settings, which nodes change, findings at a chosen step, and the answer as a curve."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QGuiApplication, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QHeaderView, QLabel, QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ..core import timesteps as TS
from ..core.engine import Engine
from ..core.model import CHANCE, ModelError
from . import theme as T
from .charts import ChartWidget, _ticks, pct, tick_pct
from .widgets import Fold, HelpButton, NumberEdit, button, hint, link, natural_key, reading, row

LIST_LIMIT = 3000       # above this many nodes the pickers list only the nodes that change


class TimeChart(ChartWidget):
    """One line per state: the chance of that state at each step."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.labels, self.series, self.xlabel = [], [], ""
        self.setMinimumHeight(190)

    def set_data(self, labels, series, xlabel="", title=""):
        """labels: the text under each step; series: [(name, [value per step])]."""
        self.labels, self.series, self.xlabel, self.title = list(labels), list(series), xlabel, title
        self.update()

    def sizeHint(self):
        return QSize(420, 230)

    def paint(self, p, r):
        f = T.font(8.5)
        p.setFont(f)
        if not self.series or not self.labels:
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "Pick a node and click Calculate to see how it changes step by step")
            return
        top = r.top() + (20 if self.title else 4)
        if self.title:
            p.setFont(T.font(9, True))
            p.setPen(T.qc(T.TEXT))
            p.drawText(QRectF(r.left(), r.top(), r.width(), 18), Qt.AlignmentFlag.AlignLeft, self.title)
            p.setFont(f)
        legend_w = min(150.0, r.width() * 0.3)
        plot = QRectF(r.left() + 46, top, r.width() - 58 - legend_w, r.bottom() - top - 36)
        vals = [v for _n, ys in self.series for v in ys if v == v]
        lo, hi = (min(vals), max(vals)) if vals else (0.0, 1.0)
        pad = max(0.01, (hi - lo) * 0.1)
        lo, hi = max(0.0, lo - pad), min(1.0, hi + pad)
        if hi - lo < 1e-9:
            hi = lo + 0.01
        n = len(self.labels)

        def P(i, y):
            x = plot.left() + (plot.width() * i / (n - 1) if n > 1 else plot.width() / 2)
            return QPointF(x, plot.bottom() - (y - lo) / (hi - lo) * plot.height())
        for t in _ticks(lo, hi, 4):
            p.setPen(QPen(T.qc(T.GRID), 1))
            p.drawLine(P(0, t), QPointF(plot.right(), P(0, t).y()))
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(QRectF(r.left(), P(0, t).y() - 8, 42, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, tick_pct(t))
        every = max(1, math.ceil(n / max(1, int(plot.width() // 58))))
        p.setPen(T.qc(T.TEXT_3))
        for i in range(0, n, every):
            p.drawText(QRectF(P(i, lo).x() - 40, plot.bottom() + 3, 80, 14), Qt.AlignmentFlag.AlignCenter, self.labels[i])
        if self.xlabel:
            p.drawText(QRectF(plot.left(), plot.bottom() + 18, plot.width(), 14), Qt.AlignmentFlag.AlignCenter, self.xlabel)
        for k, (name, ys) in enumerate(self.series):
            col = T.qc(T.SERIES[k % len(T.SERIES)])
            path = QPainterPath()
            started = False
            for i, y in enumerate(ys):
                if y != y:
                    started = False
                    continue
                pt = P(i, y)
                if started:
                    path.lineTo(pt)
                else:
                    path.moveTo(pt)
                    started = True
            p.setPen(QPen(col, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            if n <= 60:
                p.setBrush(col)
                for i, y in enumerate(ys):
                    if y == y:
                        pt = P(i, y)
                        p.drawEllipse(pt, 2.6, 2.6)
                        self._hit.append((QRectF(pt.x() - 6, pt.y() - 6, 12, 12), i, f"{name}, {self.labels[i]}: {pct(y)}"))
            ly = top + 4 + k * 17
            if ly < r.bottom() - 12:
                p.setPen(QPen(col, 3))
                p.drawLine(QPointF(plot.right() + 14, ly + 7), QPointF(plot.right() + 30, ly + 7))
                p.setPen(T.qc(T.TEXT_2))
                text = p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, int(legend_w - 36))
                p.drawText(QRectF(plot.right() + 35, ly, legend_w - 36, 15), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


def _busy(fn):
    QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        return fn()
    finally:
        QGuiApplication.restoreOverrideCursor()


def toggle_changes(doc, nid: str, on: bool) -> bool:
    """Mark a node as having a value at every step (or once for the whole run)."""
    n = doc.net.nodes.get(nid)
    if n is None or n.later_of:
        return False
    if not on and nid in TS.twins(doc.net):
        doc.message.emit(f"{n.name} has a next-step copy, so it changes over time. Delete the copy first.")
        return False
    if (n.time == "each") == bool(on):
        return False
    n.time = "each" if on else ""
    doc.net.touch_structure()
    doc.commit("Changes over time" if on else "Fixed over time", "structure")
    return True


def add_later_copy(doc, nid: str) -> str | None:
    """Add the next-step copy of a node; switches time on with three steps when it was off."""
    net = doc.net
    try:
        new = TS.add_later_copy(net, nid)
    except ModelError as e:
        doc.message.emit(str(e))
        return None
    if TS.time_settings(net)["steps"] == 0:
        TS.set_time_settings(net, steps=3)
    doc.commit("Add next-step copy", "structure")
    return new


class TimeDialog(QDialog):
    """Analyze > Time steps."""

    def __init__(self, doc, parent=None, node_id: str | None = None, open_network=None):
        super().__init__(parent)
        self.doc = doc
        self.open_network = open_network
        self.setWindowTitle("Time steps")
        self.setMinimumSize(720, 620)
        self._loading = True
        self._last = None           # (node id, labels, rows) of the curve shown
        outer = QVBoxLayout(self)
        outer.setSpacing(8)
        outer.addWidget(row(reading("Draw the network once as “now and later”. The app repeats it over as many steps as you "
                                    "ask for and shows how each node changes."), HelpButton("time"), spacing=4))
        t = TS.time_settings(doc.net)
        self.steps = QSpinBox()
        self.steps.setRange(0, TS.MAX_STEPS)
        self.steps.setSpecialValueText("Off")
        self.steps.setValue(t["steps"])
        self.steps.setToolTip("How many steps to work out, counting the start as step 0. Off: the network has no time.")
        self.length = QDoubleSpinBox()
        self.length.setDecimals(4)
        self.length.setRange(0.0001, 1e9)
        self.length.setValue(t["step"])
        self.length.setToolTip("How long one step is. Any length works: 1, 0.5, 15…")
        self.unit = QComboBox()
        self.unit.setEditable(True)
        self.unit.addItems(TS.UNITS)
        self.unit.setCurrentText(t["unit"])
        self.unit.setMinimumWidth(150)
        self.unit.lineEdit().setPlaceholderText("unit: days, years…")
        self.unit.setToolTip("The unit of a step. Pick one or type your own. Leave empty to count plain steps.")
        self.steps.editingFinished.connect(self._save_settings)
        self.length.editingFinished.connect(self._save_settings)
        self.unit.activated.connect(lambda _i: self._save_settings())
        self.unit.lineEdit().editingFinished.connect(self._save_settings)
        outer.addWidget(row(QLabel("Steps"), self.steps, 14, QLabel("each"), self.length, self.unit, None))
        self.step_note = hint("")
        outer.addWidget(self.step_note)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        form = QVBoxLayout(inner)
        form.setContentsMargins(0, 0, 6, 0)
        form.setSpacing(4)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

        # ---- 1. which nodes change
        self.f_nodes = Fold("1. Which nodes change", True, summary=self._nodes_summary)
        form.addWidget(self.f_nodes)
        self.node = QComboBox()
        self.node.setMinimumWidth(200)
        self.node.activated.connect(lambda _i: self._node_picked())
        self.changes = QCheckBox("Has a value at every step")
        self.changes.setToolTip("Off: one value for the whole run (a fixed trait). On: a value at each step.\n"
                                "A node that depends on a changing node changes too, without ticking this.")
        self.changes.toggled.connect(self._toggle_changes)
        self.copy_btn = button("Add its next-step copy", self._add_copy,
                               tip="Adds a node that stands for this one a step later, with an arrow from now to later.\n"
                                   "Its table says how the value carries over: the chance of each state given the state before.")
        self.f_nodes.add(row(QLabel("Node"), self.node, self.changes, self.copy_btn, None))
        self.node_note = hint("")
        self.f_nodes.add(self.node_note)

        # ---- 2. findings at a chosen step
        self.f_find = Fold("2. Findings at a chosen step", bool(t["findings"]), summary=self._find_summary)
        form.addWidget(self.f_find)
        self.f_find.add(hint("A finding entered on the canvas counts at the start (step 0), or for the whole run on a fixed node. "
                             "Add findings at later steps here."))
        self.find_node = QComboBox()
        self.find_node.setMinimumWidth(160)
        self.find_node.activated.connect(lambda _i: self._fill_find_states())
        self.find_step = QSpinBox()
        self.find_step.setRange(0, max(0, t["steps"] - 1))
        self.find_state = QComboBox()
        self.find_kind = QComboBox()
        self.find_kind.addItem("observed", "hard")
        self.find_kind.addItem("set by intervention", "do")
        self.f_find.add(row(self.find_node, QLabel("at step"), self.find_step, QLabel("is"), self.find_state, self.find_kind,
                            button("Add", self._add_finding), None))
        self.findings = QTableWidget(0, 4)
        self.findings.setHorizontalHeaderLabels(["Node", "Step", "State", ""])
        self.findings.verticalHeader().hide()
        self.findings.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.findings.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.findings.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.findings.setFixedHeight(120)
        self.f_find.add(self.findings)
        self.f_find.add(row(link("Remove the selected finding", self._remove_finding), None))

        # ---- 3. rate to chance
        self.f_rate = Fold("3. From a rate to a chance per step", False,
                           summary=lambda: "chance = 1 − e^(−rate × step length)")
        form.addWidget(self.f_rate)
        self.rate = NumberEdit(False, "rate", 90)
        self.rate.setToolTip("How often it happens per one unit of time, for example 0.02 per year")
        self.rate_out = QLabel("")
        self.rate_out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.rate.textChanged.connect(lambda _t: self._rate())
        self.f_rate.add(row(QLabel("Rate per unit of time"), self.rate, self.rate_out, None))
        self.old_p = NumberEdit(True, "chance", 90)
        self.old_len = NumberEdit(False, "length", 70)
        self.rescale_out = QLabel("")
        self.rescale_out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.old_p.textChanged.connect(lambda _t: self._rate())
        self.old_len.textChanged.connect(lambda _t: self._rate())
        self.f_rate.add(row(QLabel("Or a chance of"), self.old_p, QLabel("per step of length"), self.old_len, self.rescale_out, None))
        self.f_rate.add(hint("Both assume the thing happens at a steady rate. The tables are yours: changing the step length "
                             "does not rewrite them, so use this to work out the numbers for the new length."))

        # ---- 4. the answer
        self.f_out = Fold("4. How a node changes", True)
        form.addWidget(self.f_out)
        self.target = QComboBox()
        self.target.setMinimumWidth(260)
        self.f_out.add(row(QLabel("Node"), self.target, button("Calculate", self.calculate, primary=True), None))
        self.chart = TimeChart()
        self.f_out.add(self.chart)
        self.table = QTableWidget(0, 0)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setFixedHeight(130)
        self.f_out.add(self.table)
        self.out_note = hint("")
        self.f_out.add(self.out_note)
        self.f_out.add(row(link("Copy the numbers", self._copy, "Copy the table, ready to paste into a spreadsheet"),
                           link("Open the written-out network", self._open_unrolled,
                                "Every step as its own node, in a new window. Save or export that to use it in another program."),
                           None, spacing=12))
        form.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        outer.addWidget(bb)
        self._loading = False
        self.reload(node_id)

    # ---- filling
    def _names(self, ids):
        net = self.doc.net
        return sorted(((net.nodes[i].name, i) for i in ids), key=lambda x: natural_key(x[0]))

    def reload(self, keep: str | None = None):
        net = self.doc.net
        self._loading = True
        t = TS.time_settings(net)
        ch = TS.changing(net)
        later = set(TS.twins(net).values())
        keep = keep or self.node.currentData()
        keep_t = self.target.currentData()
        keep_f = self.find_node.currentData()
        ids = [n.id for n in net.nodes.values() if n.kind == CHANCE and n.id not in later]
        if len(ids) > LIST_LIMIT:
            ids = [i for i in ids if i in ch or i == keep]
        self.node.clear()
        for name, i in self._names(ids):
            self.node.addItem(name, i)
        if keep and self.node.findData(keep) >= 0:
            self.node.setCurrentIndex(self.node.findData(keep))
        shown = [i for i in ids if i in ch] or ids
        for combo, k in ((self.target, keep_t or keep), (self.find_node, keep_f)):
            combo.clear()
            for name, i in self._names(shown if combo is self.target else ids):
                combo.addItem(name + ("" if i in ch else "  (fixed)"), i)
            if k and combo.findData(k) >= 0:
                combo.setCurrentIndex(combo.findData(k))
        self.find_step.setRange(0, max(0, t["steps"] - 1))
        self._fill_find_states()
        self.findings.setRowCount(len(t["findings"]))
        for r_, f in enumerate(t["findings"]):
            n = net.nodes.get(f.get("node"))
            self.findings.setItem(r_, 0, QTableWidgetItem(n.name if n is not None else str(f.get("node"))))
            when = f"{f.get('step')}  ({TS.step_label(net, int(f.get('step', 0)))})"
            if not 0 <= int(f.get("step", 0) or 0) < max(1, t["steps"]):
                when += "  (after the last step, not used)"
            self.findings.setItem(r_, 1, QTableWidgetItem(when))
            self.findings.setItem(r_, 2, QTableWidgetItem(str(f.get("state"))))
            self.findings.setItem(r_, 3, QTableWidgetItem("set by intervention" if f.get("kind") == "do" else "observed"))
        if t["steps"]:
            last = TS.step_label(net, t["steps"] - 1)
            span = (f"{t['steps']} steps: from {TS.step_label(net, 0)} to {last}." if t["steps"] > 1
                    else f"1 step: {TS.step_label(net, 0)} only.")
            self.step_note.setText(f"{span} {len(ch)} node{'s change' if len(ch) != 1 else ' changes'}, "
                                   f"{len(later)} {'carry their' if len(later) != 1 else 'carries its'} value to the next step.")
        else:
            self.step_note.setText("Time is off. Set the number of steps to switch it on; the network itself is not changed.")
        self._loading = False
        self._node_picked()
        self._rate()
        for fo in (self.f_nodes, self.f_find, self.f_rate):
            fo.refresh_summary()

    def _nodes_summary(self):
        net = self.doc.net
        return f"{len(TS.changing(net))} change, {len(TS.twins(net))} carry over"

    def _find_summary(self):
        n = len(TS.time_settings(self.doc.net)["findings"])
        t = TS.time_settings(self.doc.net)
        late = sum(1 for f in t["findings"] if not 0 <= int(f.get("step", 0) or 0) < max(1, t["steps"]))
        text = f"{n} finding{'s' if n != 1 else ''} at chosen steps" if n else "none"
        return text + (f" ({late} after the last step, not used)" if late else "")

    def _node_picked(self):
        net = self.doc.net
        nid = self.node.currentData()
        n = net.nodes.get(nid) if nid else None
        self._loading = True
        tw = TS.twins(net)
        ch = TS.changing(net)
        self.changes.setEnabled(n is not None)
        self.copy_btn.setEnabled(n is not None and nid not in tw)
        self.changes.setChecked(bool(n is not None and (n.time == "each" or nid in tw)))
        if n is None:
            self.node_note.setText("Add a chance node first.")
        elif nid in tw:
            self.node_note.setText(f"{n.name} carries over: “{net.nodes[tw[nid]].name}” holds the chance of each state given the "
                                   "state one step before. Fill in that node's table like any other. Arrows into the copy from "
                                   "other nodes mean their value one step earlier.")
        elif n.time == "each":
            self.node_note.setText(f"{n.name} has a fresh value at every step, from its own table. Add its next-step copy if its "
                                   "value should depend on the step before.")
        elif nid in ch:
            self.node_note.setText(f"{n.name} changes because a node it depends on changes.")
        else:
            self.node_note.setText(f"{n.name} is fixed: one value for the whole run.")
        self._loading = False

    # ---- changing things
    def _save_settings(self):
        if self._loading:
            return
        net = self.doc.net
        t = TS.time_settings(net)
        new = (self.steps.value(), float(self.length.value()), " ".join(self.unit.currentText().split()))
        if new == (t["steps"], t["step"], t["unit"]):
            return
        TS.set_time_settings(net, steps=new[0], step=new[1], unit=new[2])
        self.doc.commit("Time steps", "structure")
        self.reload()

    def _flush(self) -> bool:
        """Take what is typed in the boxes at the top right now (a link does not take the focus
        away from a box, so its edit would otherwise still be waiting). True when it changed something."""
        self.steps.interpretText()
        self.length.interpretText()
        before = dict(TS.time_settings(self.doc.net))
        self._save_settings()
        after = TS.time_settings(self.doc.net)
        return any(before[k] != after[k] for k in ("steps", "step", "unit"))

    def _toggle_changes(self, on):
        if self._loading:
            return
        nid = self.node.currentData()
        if nid:
            toggle_changes(self.doc, nid, on)
            self.reload(nid)

    def _add_copy(self):
        nid = self.node.currentData()
        if nid and add_later_copy(self.doc, nid):
            self.steps.setValue(TS.time_settings(self.doc.net)["steps"])
            self.reload(nid)

    def _fill_find_states(self):
        n = self.doc.net.nodes.get(self.find_node.currentData() or "")
        self.find_state.clear()
        if n is not None:
            for s in n.states:
                self.find_state.addItem(s.label or s.name, s.name)

    def _add_finding(self):
        net = self.doc.net
        nid, state = self.find_node.currentData(), self.find_state.currentData()
        if not nid or state is None:
            return
        t = TS.time_settings(net)
        step = self.find_step.value()
        rest = [f for f in t["findings"] if not (f.get("node") == nid and int(f.get("step", 0)) == step)]
        rest.append({"node": nid, "step": step, "state": state, "kind": self.find_kind.currentData()})
        rest.sort(key=lambda f: (int(f.get("step", 0)), str(f.get("node"))))
        TS.set_time_settings(net, findings=rest)
        self.doc.commit("Finding at a step", "structure")
        self.reload()

    def _remove_finding(self):
        r_ = self.findings.currentRow()
        net = self.doc.net
        t = TS.time_settings(net)
        if not (0 <= r_ < len(t["findings"])):
            return
        del t["findings"][r_]
        TS.set_time_settings(net, findings=t["findings"])
        self.doc.commit("Remove finding at a step", "structure")
        self.reload()

    def _rate(self):
        net = self.doc.net
        t = TS.time_settings(net)
        try:
            v = float(self.rate.text().replace(",", ".")) if self.rate.text().strip() else None
        except ValueError:
            v = None
        if v is None or v < 0:
            self.rate_out.setText("")
        else:
            p = TS.rate_to_chance(v, t["step"])
            self.rate_out.setText(f"→ {p * 100:.6g}% per step{self._of_length(t)}")
        from ..core.measures import parse_number
        try:
            p0 = parse_number(self.old_p.text()) if self.old_p.text().strip() else None
            l0 = float(self.old_len.text().replace(",", ".")) if self.old_len.text().strip() else None
        except (ValueError, TypeError):
            p0 = l0 = None
        if p0 is None or l0 is None or not (0 <= p0 < 1) or l0 <= 0:
            self.rescale_out.setText("")
        else:
            self.rescale_out.setText(f"→ {TS.rescale_chance(p0, l0, t['step']) * 100:.6g}% per step{self._of_length(t)}")

    @staticmethod
    def _of_length(t) -> str:
        """" of 2 weeks" after "per step"; nothing when steps are plain steps of length 1."""
        if not t["unit"] and t["step"] == 1:
            return ""
        return f" of {t['step']:g} {t['unit'] or ('step' if t['step'] == 1 else 'steps')}"

    # ---- the answer
    def calculate(self):
        self._flush()
        net = self.doc.net
        nid = self.target.currentData()
        t = TS.time_settings(net)
        if not nid or nid not in net.nodes:
            self.out_note.setText("Pick a node first.")
            return
        if t["steps"] < 1:
            self.out_note.setText("Set the number of steps at the top first.")
            return

        def work():
            u, index = TS.unroll(net, light=True)
            ids = {index[(nid, s)] for s in range(t["steps"])}
            res = Engine(u).infer(targets=ids, scope="targets")
            return u, index, res
        try:
            u, index, res = _busy(work)
        except ModelError as e:
            self.out_note.setText(str(e))
            return
        if res.error:
            self.out_note.setText("The steps could not be calculated: " + res.error)
            return
        n = net.nodes[nid]
        rows = TS.curve(net, res, index, nid, t["steps"])
        labels = [TS.step_label(net, s).replace("step ", "") for s in range(t["steps"])]
        self.chart.set_data(labels, [(s.label or s.name, rows[i]) for i, s in enumerate(n.states)],
                            xlabel=t["unit"] or "step", title=n.name)
        self.table.setRowCount(n.n)
        self.table.setColumnCount(t["steps"])
        self.table.setHorizontalHeaderLabels(labels)
        self.table.setVerticalHeaderLabels([s.label or s.name for s in n.states])
        for i in range(n.n):
            for s in range(t["steps"]):
                it = QTableWidgetItem(pct(rows[i][s]))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(i, s, it)
        self._last = (nid, labels, rows)
        how = "exactly" if res.method == "exact" else f"by sampling ({res.samples:,} samples)"
        fixed = nid not in TS.changing(net)
        self.out_note.setText(f"Worked out {how} on {len(u.nodes):,} nodes ({TS.plural(t['steps'], 'step')})."
                              + (" This node is fixed, so the line shows what is known about it given the findings; it is the "
                                 "same at every step." if fixed else "")
                              + "".join(" " + x for x in TS.left_out(net)))

    def _copy(self):
        if self._flush() and self._last:
            self.calculate()              # the table on the clipboard is for the steps now in the boxes
        if not self._last:
            return
        nid, labels, rows = self._last
        n = self.doc.net.nodes.get(nid)
        if n is None:
            return
        lines = ["\t".join([n.name] + labels)]
        for i, s in enumerate(n.states):
            lines.append("\t".join([s.label or s.name] + [f"{v:.6g}" for v in rows[i]]))
        QGuiApplication.clipboard().setText("\n".join(lines))

    def _open_unrolled(self):
        self._flush()
        try:
            u, _index = _busy(lambda: TS.unroll(self.doc.net))
        except ModelError as e:
            self.out_note.setText(str(e))
            return
        if self.open_network is not None:
            w = self.open_network(u)
            self.accept()               # this dialog would keep the new window behind it
            if w is not None:
                w.raise_()
                w.activateWindow()
