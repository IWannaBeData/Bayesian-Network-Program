"""The analysis panels along the bottom: Watch, What to ask next, Sensitivity, Evidence impact,
Scenarios and the Console."""
from __future__ import annotations

import code
import contextlib
import io
import math
import sys
import traceback

import numpy as np
from PySide6.QtCore import QRectF, Qt, QSize, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QTextCursor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPlainTextEdit, QScrollArea, QSplitter, QStackedWidget, QStyledItemDelegate, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import analysis as A
from ..core import review as R
from ..core.model import CHANCE, DECISION, Case, ModelError
from . import theme as T
from .motion import quiet_states
from .overlapview import OverlapView
from .charts import CurveChart, DistributionChart, TornadoChart, WaterfallChart, num, pct, sampled_note
from .widgets import (Card, ElidedLabel, FlowLayout, HelpButton, natural_key, NumberEdit, ask_text, button, fmt, hint, link, reading,
                      row, run_dialog, tool)

BAR_ROLE = Qt.ItemDataRole.UserRole + 5        # (lo, hi, color) drawn as a bar behind the text, 0..1 scale


class BarDelegate(QStyledItemDelegate):
    """Draws an optional range bar in a table cell."""

    def paint(self, p, option, index):
        bar = index.data(BAR_ROLE)
        if bar:
            lo, hi, col = bar
            r = QRectF(option.rect).adjusted(6, 7, -6, -7)
            p.save()
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.TRACK))
            p.drawRoundedRect(r, 3, 3)
            p.setBrush(QColor(col))
            x0 = r.left() + r.width() * max(0.0, min(1.0, lo))
            x1 = r.left() + r.width() * max(0.0, min(1.0, hi))
            p.drawRoundedRect(QRectF(x0, r.top(), max(2.0, x1 - x0), r.height()), 3, 3)
            mark = index.data(BAR_ROLE + 1)
            if mark is not None:
                mx = r.left() + r.width() * mark
                p.setPen(QPen(QColor(T.TEXT), 1.4))
                p.drawLine(int(mx), int(r.top() - 3), int(mx), int(r.bottom() + 3))
            p.restore()
            return
        super().paint(p, option, index)


def make_table(headers, stretch: int = 0) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().hide()
    t.verticalHeader().setDefaultSectionSize(26)
    t.setShowGrid(False)
    t.setAlternatingRowColors(True)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.horizontalHeader().setHighlightSections(False)
    t.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    for c in range(len(headers)):
        t.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch if c == stretch else QHeaderView.ResizeMode.ResizeToContents)
    t.setItemDelegate(BarDelegate(t))
    return t


def cell(text, align_right=False, data=None, tip="", color=None, bold=False):
    it = QTableWidgetItem(str(text))
    if align_right:
        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    if data is not None:
        it.setData(Qt.ItemDataRole.UserRole, data)
    if tip:
        it.setToolTip(tip)
    if color:
        it.setForeground(QColor(color))
    if bold:
        f = it.font()
        f.setBold(True)
        it.setFont(f)
    return it


class Panel(QWidget):
    """Base for a panel that recomputes when it is visible and the results changed."""
    select_node = Signal(str)

    def __init__(self, doc):
        super().__init__()
        self.doc = doc
        self._stale = True
        doc.resultsChanged.connect(self._mark)
        doc.changed.connect(self._changed)

    def _changed(self, kind, origin):
        if kind in ("structure", "all", "look", "info"):
            self.structure_changed()
        self._mark()

    def structure_changed(self):
        pass

    def minimumSizeHint(self):
        # A panel's widest row must not decide how narrow the whole window can get (it made the
        # window wider than a laptop screen); below its natural width a row is squeezed instead.
        hint_ = super().minimumSizeHint()
        return QSize(min(hint_.width(), 420), hint_.height())

    def _mark(self):
        self._stale = True
        if self.isVisible():
            QTimer.singleShot(0, self._refresh_if_stale)

    def _refresh_if_stale(self):
        if self._stale and self.isVisible():
            self._stale = False
            try:
                self.refresh()
            except ModelError as e:
                self.doc.message.emit(str(e))

    def showEvent(self, ev):
        super().showEvent(ev)
        QTimer.singleShot(0, self._refresh_if_stale)

    def refresh(self):
        pass


PICKER_LIMIT = 3000     # above this many nodes a node picker lists only the marked nodes


class TargetPicker(QWidget):
    """Choose the node and state an analysis is about."""
    changed = Signal()

    def __init__(self, doc, label="Target"):
        super().__init__()
        self.doc = doc
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.node = QComboBox()
        self.node.setMinimumWidth(190)
        self.node.setMaxVisibleItems(24)
        self.state = QComboBox()
        self.state.setMinimumWidth(90)
        lay.addWidget(QLabel(label))
        lay.addWidget(self.node)
        lay.addWidget(QLabel("is"))
        lay.addWidget(self.state)
        self.node.activated.connect(self._node_picked)
        self.state.activated.connect(lambda _i: self.changed.emit())
        self.reload()

    def reload(self):
        net = self.doc.net
        cur, cur_state = self.current()
        self.node.blockSignals(True)
        self.node.clear()
        if len(net.nodes) > PICKER_LIMIT:
            # a list of every node of a very large network is of no use: offer the marked ones
            nodes = [n for n in net.nodes.values() if n.kind == CHANCE and
                     (n.target or n.watch or n.id in net.evidence or n.id == cur)]
            self.node.setToolTip("This network is large, so only targets, watched nodes and nodes with findings are "
                                 "listed. Mark a node as a target (T) or watch it (W) to list it here.")
        else:
            nodes = [n for n in net.nodes.values() if n.kind == CHANCE]
            self.node.setToolTip("")
        nodes.sort(key=lambda n: (not n.target, natural_key(n.name)))
        for n in nodes:
            self.node.addItem(("◎ " if n.target else "") + n.name, n.id)
        i = self.node.findData(cur) if cur else -1
        self.node.setCurrentIndex(i if i >= 0 else (0 if nodes else -1))
        self.node.blockSignals(False)
        self._fill_states(cur_state)

    def _fill_states(self, keep=None):
        net = self.doc.net
        nid = self.node.currentData()
        self.state.blockSignals(True)
        self.state.clear()
        if nid in net.nodes:
            for s in net.nodes[nid].states:
                self.state.addItem(s.label or s.name, s.name)
            i = self.state.findData(keep) if keep else 0
            self.state.setCurrentIndex(max(0, i))
        self.state.blockSignals(False)

    def _node_picked(self, _i):
        self._fill_states()
        self.changed.emit()

    def current(self):
        nid = self.node.currentData()
        if nid is None or nid not in self.doc.net.nodes:
            return None, None
        st = self.state.currentData()
        n = self.doc.net.nodes[nid]
        if st not in n.state_names:
            st = n.states[0].name if n.states else None
        return nid, st

    def set_node(self, nid):
        i = self.node.findData(nid)
        if i >= 0:
            self.node.setCurrentIndex(i)
            self._fill_states()
            self.changed.emit()


# ------------------------------------------------------------------ watch

class WatchCard(Card):
    def __init__(self, panel, nid):
        super().__init__(padding=8, spacing=2)
        self.panel = panel
        self.nid = nid
        self.setFixedWidth(250)
        n = panel.doc.net.nodes[nid]
        self.title = link(("◎ " if n.target else "") + n.name, lambda: panel.select_node.emit(self.nid), "Go to this node")
        self.title.setStyleSheet(f"QPushButton {{ font-weight: 600; color: {T.TEXT}; text-align: left; border: 0; background: transparent; }}")
        x = tool("x", "Remove from the watch list", lambda: panel.unwatch(self.nid), size=12)
        self.lay.addWidget(row(self.title, None, x, spacing=2))
        self.chart = DistributionChart()
        self.chart.clicked.connect(lambda i: panel.doc.toggle_evidence(self.nid, i))
        self.lay.addWidget(self.chart)
        self.note = QLabel()
        self.note.setProperty("role", "hint")
        self.note.setWordWrap(True)
        self.lay.addWidget(self.note)
        self.lay.addStretch(1)

    def refresh(self):
        doc = self.panel.doc
        n = doc.net.nodes.get(self.nid)
        if n is None:
            return
        if n.kind == DECISION:
            eu = doc.utilities.get(self.nid) or {}
            vals = [v for v in eu.values() if v == v]
            lo, hi = (min(vals), max(vals)) if vals else (0.0, 1.0)
            span = (hi - lo) or 1.0
            self.chart.set_data(list(eu.keys()), [("", [0.08 + 0.92 * (v - lo) / span if v == v else 0 for v in eu.values()], T.GOOD)])
            best = max(eu, key=lambda k: eu[k] if eu[k] == eu[k] else -1e300) if eu else ""
            self.note.setText("Expected utility: " + ", ".join(f"{k} {fmt(v, 4)}" for k, v in eu.items()) + (f". Best: {best}." if best else ""))
        else:
            marg = doc.marginal(self.nid)
            vals = [float(x) for x in marg] if marg is not None and len(marg) == n.n else [float("nan")] * n.n
            base = doc.baseline(self.nid)
            band = doc.band(self.nid)
            se = doc.se(self.nid)
            self.chart.se = [float(x) for x in se] if se is not None else None
            ev = doc.net.evidence.get(self.nid)
            observed = None
            if ev and ev.get("kind", "hard") != "soft" and ev.get("state") in n.state_names:
                observed = n.state_names.index(ev["state"])
            self.chart.quiet = quiet_states(n)
            self.chart.set_data([s.label or s.name for s in n.states], [("", vals, T.BAR)],
                                prior=[float(x) for x in base] if base is not None and len(base) == n.n else None,
                                band=([float(x) for x in band["lo"]], [float(x) for x in band["hi"]]) if band else None,
                                observed=observed)
            parts = []
            if ev:
                parts.append({"hard": "observed", "soft": "uncertain evidence", "do": "set by intervention"}[ev.get("kind", "hard")])
            elif base is not None and vals and vals[0] == vals[0]:
                d = vals[0] - float(base[0])
                if abs(d) >= 0.0005:
                    parts.append(f"{n.states[0].name}: {'up' if d > 0 else 'down'} {fmt(abs(d) * 100, 3)} points from {pct(float(base[0]))}")
            if band and vals:
                parts.append(f"95% band {pct(float(band['lo'][0]))} to {pct(float(band['hi'][0]))}")
            r = doc.results
            if r is not None and r.method != "exact" and self.nid not in r.exact_ids:
                parts.append(sampled_note(r, self.nid, n))
            if not ev and any(e.get("kind") == "do" for e in doc.net.evidence.values()):
                line = R.unclean_line(doc.net, targets={self.nid})      # arrows on the way that are not marked clean
                if line:
                    parts.append(line)
            self.note.setText(" · ".join(parts))
            self.note.setVisible(bool(parts))
        # a wrapped label inside a card of fixed width: its height is set from the text, since the
        # flow of cards asks for a size before the label knows how wide it will be
        m = self.lay.contentsMargins()
        inner = self.width() - m.left() - m.right()
        self.note.setFixedHeight(max(self.note.heightForWidth(inner), self.note.fontMetrics().lineSpacing()) + 2)
        self.chart.setFixedHeight(max(54, self.chart.sizeHint().height()))


class WatchPanel(Panel):
    def __init__(self, doc):
        super().__init__(doc)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        self.head = QLabel()
        self.head.setProperty("role", "hint")
        self.head.setWordWrap(True)
        head_row = row(self.head, HelpButton("target"))
        head_row.layout().setStretch(0, 1)
        lay.addWidget(head_row)
        self.sa = QScrollArea()
        self.sa.setWidgetResizable(True)
        self.holder = QWidget()
        self.flow = FlowLayout(self.holder, spacing=8)
        self.sa.setWidget(self.holder)
        lay.addWidget(self.sa, 1)
        self.cards = {}
        self.structure_changed()

    def ids(self):
        net = self.doc.net
        out = [n.id for n in net.nodes.values() if n.target] + [n.id for n in net.nodes.values() if n.watch and not n.target]
        if self.doc.utilities:
            # expected values are worked out after a change, so for a moment they can still name a decision that was
            # just renamed or deleted
            out += [d for d in self.doc.utilities if d not in out and d in net.nodes]
        return out[:60]

    def structure_changed(self):
        ids = self.ids()
        if list(self.cards) != ids:
            while self.flow.count():
                it = self.flow.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()
            self.cards = {}
            for nid in ids:
                c = WatchCard(self, nid)
                self.cards[nid] = c
                self.flow.addWidget(c)
        else:
            for nid, c in self.cards.items():
                n = self.doc.net.nodes.get(nid)
                if n is not None:
                    c.title.setText(("◎ " if n.target else "") + n.name)
        if ids:
            self.head.setText("")
        else:
            self.head.setText("Select a node and press W to watch it, T for a target.")
        self._stale = True

    def unwatch(self, nid):
        n = self.doc.net.nodes.get(nid)
        if n is None:
            return
        n.target = False
        n.watch = False
        self.doc.commit("Stop watching", "look")

    def refresh(self):
        if list(self.cards) != self.ids():
            self.structure_changed()
        for c in self.cards.values():
            c.refresh()


# ------------------------------------------------------------------ what to ask next

class AskNextPanel(Panel):
    def __init__(self, doc):
        super().__init__(doc)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        self.picker = TargetPicker(doc, "To learn most about")
        self.picker.changed.connect(self._mark)
        lay.addWidget(row(self.picker, None, HelpButton("voi")))
        self.reading = reading("")
        lay.addWidget(self.reading)
        self.table = make_table(["Finding to get next", "Removes this much uncertainty", "Target could move to", "If the answer is…"], 3)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 220)
        self.table.setColumnWidth(1, 220)
        self.table.setColumnWidth(2, 220)
        self.table.cellClicked.connect(self._clicked)
        self.table.cellDoubleClicked.connect(self._clicked)
        lay.addWidget(self.table, 1)

    def structure_changed(self):
        self.picker.reload()

    def refresh(self):
        net = self.doc.net
        nid, st = self.picker.current()
        self.table.setRowCount(0)
        if nid is None:
            self.reading.setText("Add some nodes first.")
            return
        t = net.nodes[nid]
        if nid in net.evidence and net.evidence[nid].get("kind") != "soft":
            self.reading.setText(f"{t.name} is already known.")
            return
        r = self.doc.results
        if r is None or r.error:
            self.reading.setText("The network cannot be calculated right now.")
            return
        try:
            rows = A.value_of_information(net, nid, st)
        except Exception as e:      # noqa: BLE001
            self.reading.setText(f"Could not work this out: {e}")
            return
        marg = self.doc.marginal(nid)
        cur = float(marg[t.state_index(st)]) if marg is not None else float("nan")
        rows = [x for x in rows if x["mi"] > 1e-9][:200]
        if not rows:
            self.reading.setText(f"Nothing left would change {t.name}.")
            return
        top = rows[0]
        tn = net.nodes[top["node"]]
        self.reading.setText(f"Ask about <b>{tn.name}</b>:  {t.name} = {st}  {pct(cur)} → {pct(top['lo'])} to {pct(top['hi'])}")
        self.table.setRowCount(len(rows))
        for i, x in enumerate(rows):
            n = net.nodes[x["node"]]
            self.table.setItem(i, 0, cell(n.name, data=n.id, tip="Click to select this node"))
            it = cell("", tip=f"{fmt(x['share'] * 100, 3)}% of the remaining uncertainty ({fmt(x['mi'], 3)} bits)")
            it.setData(BAR_ROLE, (0.0, min(1.0, x["share"]), T.BAR))
            self.table.setItem(i, 1, it)
            it = cell("", tip=f"Now {pct(cur)}. After learning {n.name}: between {pct(x['lo'])} and {pct(x['hi'])}")
            it.setData(BAR_ROLE, (x["lo"], x["hi"], T.mix(T.BAR, T.PANEL, 0.35).name()))
            it.setData(BAR_ROLE + 1, cur)
            self.table.setItem(i, 2, it)
            parts = [f"{s}: {pct(v)}" for s, v in x["by_state"].items() if v is not None]
            self.table.setItem(i, 3, cell("   ".join(parts[:6]), tip="What the target becomes for each possible answer"))

    def _clicked(self, r, c):
        it = self.table.item(r, 0)
        if it is not None:
            self.select_node.emit(it.data(Qt.ItemDataRole.UserRole))


# ------------------------------------------------------------------ sensitivity

class SensitivityPanel(Panel):
    """Which numbers matter most, and whether one of them is counted twice."""

    def __init__(self, doc):
        super().__init__(doc)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(6)
        self.b_most = tool("chart", "Which numbers change the answer most", None, True, "Which numbers matter")
        self.b_twice = tool("path", "Is something in the network twice?", None, True, "Double counting")
        for b in (self.b_most, self.b_twice):
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.b_most.clicked.connect(lambda: self.show_overlap(False))
        self.b_twice.clicked.connect(lambda: self.show_overlap(True))
        outer.addWidget(row(self.b_most, self.b_twice, None, spacing=4))
        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)
        most = QWidget()
        self.pages.addWidget(most)
        self.overlap = OverlapView(doc, make_table, cell)
        self.overlap.select_node.connect(self.select_node)
        self.pages.addWidget(self.overlap)
        lay = QVBoxLayout(most)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.picker = TargetPicker(doc, "How sensitive is")
        self.picker.changed.connect(self.clear)
        self.goal = NumberEdit(True, "goal, e.g. 60%", 110)
        self.goal.returnPressed.connect(self.seek)
        lay.addWidget(row(self.picker, button("Run", self.run, primary=True), 14, QLabel("Goal seek"), self.goal,
                          button("Find", self.seek), HelpButton("goal"), None, HelpButton("sensitivity")))
        self.reading = reading("Pick a target and click Run.")
        lay.addWidget(self.reading)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.tornado = TornadoChart()
        self.tornado.clicked.connect(self._bar_clicked)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setWidget(self.tornado)
        split.addWidget(sa)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 0, 0, 0)
        rl.setSpacing(4)
        self.curve = CurveChart()
        self.curve.setMinimumHeight(96)
        rl.addWidget(self.curve, 1)
        self.detail = ElidedLabel()
        self.detail.setProperty("role", "hint")
        self.goto = link("Go to node", self._goto, "Select the node this number belongs to")
        self.detail_row = row(self.detail, self.goto)
        self.detail_row.layout().setStretch(0, 1)
        rl.addWidget(self.detail_row)
        self.results = make_table(["Number", "Now", "Needed"], 0)
        self.results.cellClicked.connect(lambda r, c: self.select_node.emit(self.results.item(r, 0).data(Qt.ItemDataRole.UserRole)))
        rl.addWidget(self.results, 1)
        right.setMinimumWidth(300)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([640, 400])
        split.setChildrenCollapsible(False)
        lay.addWidget(split, 1)
        self.rows = []
        self.current = None
        self.key = None
        self.clear()
        self.show_overlap(False)

    def show_overlap(self, on: bool, run: bool = False):
        self.pages.setCurrentIndex(1 if on else 0)
        self.b_most.setChecked(not on)
        self.b_twice.setChecked(on)
        if on and run:
            self.overlap.run()

    def structure_changed(self):
        self.picker.reload()

    def clear(self):
        self.rows = []
        self.current = None
        self.tornado.set_data([], 0.0)
        self.curve.hide()
        self.detail_row.hide()
        self.results.hide()
        self.key = None

    def refresh(self):
        self.overlap.refresh()
        net = self.doc.net
        if self.key is not None and self.key != (net.struct_rev, net.param_rev, net.evid_rev):
            self.reading.setText("The network changed. Click Run.")

    def run(self):
        net = self.doc.net
        nid, st = self.picker.current()
        if nid is None:
            return
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            rows = A.sensitivity(net, nid, st)
        except Exception as e:      # noqa: BLE001
            self.reading.setText(f"Could not run: {e}")
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.key = (net.struct_rev, net.param_rev, net.evid_rev)
        t = net.nodes[nid]
        rows = [r for r in rows if r["range"] > 1e-9]
        self.rows = rows
        if not rows:
            self.clear()
            if nid in net.evidence:
                self.reading.setText(f"{t.name} is observed, so no number can change it. Clear its evidence first.")
            else:
                self.reading.setText("No number in the model changes this result.")
            return
        f0 = rows[0]["f0"]
        top = rows[:18]
        self.tornado.set_data([(r["label"], r["f_lo"], r["f_hi"],
                                f"{r['label']}\nnow {num(r['value'])}; tried {num(r['lo'])} to {num(r['hi'])}"
                                f"{' (its 95% interval)' if r['has_ci'] else ''}\n"
                                f"result moves from {pct(r['f_lo'])} to {pct(r['f_hi'])}") for r in top], f0,
                              title=f"P({t.name} = {st}) now {pct(f0)}")
        self.tornado.setMinimumHeight(self.tornado.sizeHint().height())
        r0 = rows[0]
        self.reading.setText(f"The result depends most on <b>{r0['label']}</b>: varying it from {num(r0['lo'])} to {num(r0['hi'])} "
                             f"moves P({t.name} = {st}) between {pct(min(r0['f_lo'], r0['f_hi']))} and {pct(max(r0['f_lo'], r0['f_hi']))}. "
                             f"{len(rows)} numbers have some effect; the chart shows the top {len(top)}. Click a bar for its curve.")
        self.results.hide()
        self._show(0)

    def _bar_clicked(self, i):
        self._show(i)

    def _show(self, i):
        if not (0 <= i < len(self.rows)):
            return
        r = self.rows[i]
        self.current = r
        self.tornado.selected = i
        self.tornado.update()
        curve = A.sensitivity_curve(self.doc.net, r)
        if curve is not None:
            xs, ys = curve
            band = (r["lo"], r["hi"]) if r["has_ci"] else None
            self.curve.set_data(xs, ys, point=(r["value"], r["f0"]), xlabel=r["label"], ylabel="result", band=band)
            self.curve.show()
        else:
            self.curve.hide()
        self.detail.setFullText(f"Now {num(r['value'])}. A change of 0.01 moves the result {fmt(abs(r['deriv']) * 1.0, 3)} points."
                                if curve is not None else
                                f"Now {num(r['value'])}. Tried {num(r['lo'])} to {num(r['hi'])}: result {pct(r['f_lo'])} to {pct(r['f_hi'])}.")
        self.detail_row.show()

    def _goto(self):
        if self.current:
            self.select_node.emit(self.current["node"])

    def seek(self):
        net = self.doc.net
        nid, st = self.picker.current()
        self.goal._commit()
        g = self.goal.value()
        if nid is None or g is None:
            self.reading.setText("Type the value you want the result to reach, for example 60%, then click Find.")
            return
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            rows = A.goal_seek(net, nid, st, g)
        except Exception as e:      # noqa: BLE001
            self.reading.setText(f"Could not run: {e}")
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
        t = net.nodes[nid]
        self.curve.hide()
        self.detail_row.hide()
        self.results.show()
        self.results.setRowCount(len(rows[:60]))
        for i, r in enumerate(rows[:60]):
            self.results.setItem(i, 0, cell(r["label"], data=r["node"], tip="Click to go to this node"))
            self.results.setItem(i, 1, cell(num(r["value"]), True))
            self.results.setItem(i, 2, cell(num(r["needed"]), True, bold=True))
        if rows:
            r = rows[0]
            self.reading.setText(f"To make P({t.name} = {st}) equal {pct(g)}, the smallest single change is <b>{r['label']}</b> "
                                 f"from {num(r['value'])} to {num(r['needed'])}. {len(rows)} numbers could do it on their own; "
                                 "the list is sorted by the smallest change first.")
        else:
            self.reading.setText(f"No single table number can bring P({t.name} = {st}) to {pct(g)} on its own.")


# ------------------------------------------------------------------ evidence impact

class ImpactPanel(Panel):
    def __init__(self, doc):
        super().__init__(doc)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        self.picker = TargetPicker(doc, "What moved")
        self.picker.changed.connect(self._mark)
        lay.addWidget(row(self.picker, None, HelpButton("impact")))
        self.reading = reading("")
        lay.addWidget(self.reading)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.water = WaterfallChart()
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setWidget(self.water)
        split.addWidget(sa)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 0, 0, 0)
        rl.setSpacing(5)
        self.table = make_table(["Finding", "Without it", "Its effect", "Likelihood ratio"], 0)
        self.table.cellClicked.connect(lambda r, c: self.select_node.emit(self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)))
        rl.addWidget(self.table, 1)
        self.conflict = QLabel()
        self.conflict.setWordWrap(True)
        rl.addWidget(row(self.conflict, HelpButton("conflict"), spacing=3))
        right.setMinimumWidth(380)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        split.setSizes([520, 520])
        split.setChildrenCollapsible(False)
        lay.addWidget(split, 1)

    def structure_changed(self):
        self.picker.reload()

    def refresh(self):
        net = self.doc.net
        nid, st = self.picker.current()
        self.table.setRowCount(0)
        self.water.set_data([])
        self.conflict.setText("")
        if nid is None:
            self.reading.setText("Add some nodes first.")
            return
        t = net.nodes[nid]
        obs = {k: v for k, v in net.evidence.items() if k != nid}
        if not obs:
            self.reading.setText("No evidence yet. Double-click a state on a node.")
            return
        try:
            res = A.evidence_impact(net, nid, st)
            con = A.conflict(net)
        except Exception as e:      # noqa: BLE001
            self.reading.setText(f"Could not work this out: {e}")
            return
        f = res["findings"]
        self.water.set_data([(s["label"], s["p"]) for s in res["steps"]], title=f"P({t.name} = {st}) as findings were added")
        self.water.setMinimumHeight(self.water.sizeHint().height())
        self.table.setRowCount(len(f))
        for i, x in enumerate(f):
            self.table.setItem(i, 0, cell(x["label"], data=x["node"], tip="Click to go to this node"))
            self.table.setItem(i, 1, cell(pct(x["without"]), True, tip="The result if this one finding were removed and all others kept"))
            d = x["delta"]
            self.table.setItem(i, 2, cell(("+" if d >= 0 else "−") + fmt(abs(d) * 100, 3) + " pts", True,
                                          color=T.GOOD if d > 0.0005 else (T.BAD if d < -0.0005 else T.TEXT_2)))
            lr = x["lr"]
            self.table.setItem(i, 3, cell(num(lr) if lr == lr and not math.isinf(lr) else "–", True,
                                          tip="Above 1: the finding supports the target state. Below 1: it counts against it."))
        if f:
            top = f[0]
            known = res["prior"] == res["prior"] and top["delta"] == top["delta"]
            verb = "raised" if top["delta"] > 0 else "lowered"
            self.reading.setText(f"{t.name} = {st}:  {pct(res['prior'])} → <b>{pct(res['posterior'])}</b>.  Most from <b>{top['label']}</b> "
                                 f"({verb} it {fmt(abs(top['delta']) * 100, 3)} points).")
            if not known:
                self.reading.setText(f"{t.name} = {st}:  <b>{pct(res['posterior'])}</b>.  Without these findings it is not known, so what "
                                     "each one did cannot be told.")
        c = con["conflict"]
        if con["n"] >= 2:
            if c != c:
                self.conflict.setText("Whether the findings fit together cannot be told: how common some of them are is not known.")
            elif c > 1.0:
                self.conflict.setText(f"<span style='color:{T.BAD}'><b>The findings conflict</b></span> (score {fmt(c, 3)}): rare case, wrong finding, or model gap.")
            elif c > 0:
                self.conflict.setText(f"Mild tension between the findings (score {fmt(c, 3)}).")
            else:
                self.conflict.setText(f"The findings fit together (conflict score {fmt(c, 3)}).")
        else:
            self.conflict.setText("")


# ------------------------------------------------------------------ scenarios

class ScenariosPanel(Panel):
    def __init__(self, doc):
        super().__init__(doc)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(10)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(5)
        ll.addWidget(row(button("Save current", self.save, icon="plus", tip="Save the evidence entered now as a scenario"),
                         button("Run all tests", self.run_tests,
                                tip="Run every scenario that has expected answers and say which still give them"),
                         None, HelpButton("scenarios")))
        self.test_marks: dict[str, str] = {}      # scenario uid -> result of the last test run
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda it: self.load(it.data(Qt.ItemDataRole.UserRole)))
        self.list.itemChanged.connect(lambda _it: self._mark())
        ll.addWidget(self.list, 1)
        ll.addWidget(row(link("Load", lambda: self._on_selected(self.load), "Replace the current evidence with this scenario (or double-click)"),
                         link("Update", lambda: self._on_selected(self.update), "Overwrite this scenario with the current evidence"),
                         link("Expected…", lambda: self._on_selected(self.expected),
                              "The answers this scenario should give. With them it becomes a test case."),
                         link("Rename", lambda: self._on_selected(self.rename)),
                         link("Delete", lambda: self._on_selected(self.delete)), None, spacing=6))
        left.setFixedWidth(270)
        lay.addWidget(left)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(5)
        self.reading = QLabel()
        self.reading.setProperty("role", "hint")
        self.reading.setWordWrap(True)
        rl.addWidget(self.reading)
        self.table = make_table(["Node"], 0)
        self.table.cellClicked.connect(self._cell)
        rl.addWidget(self.table, 1)
        lay.addWidget(right, 1)
        self.structure_changed()

    def structure_changed(self):
        ticked = {self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())
                  if self.list.item(i).checkState() == Qt.CheckState.Checked}
        self.list.blockSignals(True)
        self.list.clear()
        for c in self.doc.net.cases:
            text = f"{c.name}   ({len(c.evidence)} finding{'s' if len(c.evidence) != 1 else ''}"
            if c.expect:
                text += f", {len(c.expect)} expected"
            if c.expect and c.lost:
                text += ", a finding was deleted"
            text += ")"
            if c.expect and c.uid in self.test_marks:
                text = self.test_marks[c.uid] + "  " + text
            it = QListWidgetItem(text)
            it.setData(Qt.ItemDataRole.UserRole, c.uid)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if c.uid in ticked else Qt.CheckState.Unchecked)
            it.setToolTip(self._describe(c) + "\nTick to compare; double-click to load.")
            self.list.addItem(it)
        self.list.blockSignals(False)

    def _describe(self, c):
        net = self.doc.net
        parts = []
        for nid, e in c.evidence.items():
            n = net.nodes.get(nid)
            if n is None:
                continue
            k = e.get("kind", "hard")
            parts.append(f"{n.name} = {e.get('state')}" if k == "hard" else (f"{n.name} set to {e.get('state')}" if k == "do" else f"{n.name} (uncertain)"))
        return "; ".join(parts) or "No findings"

    def _case(self, uid):
        for c in self.doc.net.cases:
            if c.uid == uid:
                return c
        return None

    def _on_selected(self, fn):
        it = self.list.currentItem()
        if it is None:
            self.doc.message.emit("Select a scenario in the list first.")
            return
        fn(it.data(Qt.ItemDataRole.UserRole))

    def save(self):
        net = self.doc.net
        name = ask_text(self, "Save scenario", "Name for the evidence entered now:", f"Scenario {len(net.cases) + 1}")
        if not name:
            return
        import copy
        net.cases.append(Case(name.strip(), copy.deepcopy(net.evidence)))
        self.doc.commit("Save scenario", "info", origin=None)

    def load(self, uid):
        c = self._case(uid)
        if c is None:
            return
        import copy
        net = self.doc.net
        net.evidence = {k: copy.deepcopy(v) for k, v in c.evidence.items() if k in net.nodes}
        net.touch_evidence()
        self.doc.commit(f"Load scenario {c.name}", "evidence")

    def update(self, uid):
        c = self._case(uid)
        if c is None:
            return
        import copy
        c.evidence = copy.deepcopy(self.doc.net.evidence)
        self.doc.commit("Update scenario", "info")

    def _changed(self, kind, origin):
        if kind in ("structure", "params", "all") and self.test_marks:
            # the model is no longer the one the tests were run on: their marks say nothing now
            self.test_marks = {}
            self.structure_changed()
        super()._changed(kind, origin)

    def expected(self, uid):
        c = self._case(uid)
        if c is None:
            return
        from .testcases import ExpectDialog
        dlg = ExpectDialog(self.doc, c, self)
        if run_dialog(dlg) == QDialog.DialogCode.Accepted:
            rows = dlg.result_rows()
            if rows != c.expect or c.lost:
                c.expect = rows
                c.lost = []                 # looked at and confirmed: the scenario is a test case again
                self.test_marks.pop(c.uid, None)
                self.doc.commit("Expected answers", "info")

    def run_tests(self, show: bool = True):
        """Run every scenario with expected answers. Returns [(case, rows)]."""
        from ..core import review as RV
        from .testcases import TestRunDialog
        net = self.doc.net
        if not any(c.expect for c in net.cases):
            self.doc.message.emit("No scenario has expected answers yet. Select a scenario and click Expected… to add them.")
            return []
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            results = RV.check_all(net)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.test_marks = {}
        for c, rows in results:
            bad = sum(1 for r in rows if r["ok"] is False)
            unsure = sum(1 for r in rows if r["ok"] is None)
            self.test_marks[c.uid] = "✗" if bad else ("?" if unsure else "✓")
        self.structure_changed()
        if show:
            run_dialog(TestRunDialog(self.doc, results, self))
        return results

    def rename(self, uid):
        c = self._case(uid)
        if c is None:
            return
        name = ask_text(self, "Rename scenario", "New name:", c.name)
        if name and name.strip():
            c.name = name.strip()
            self.doc.commit("Rename scenario", "info")

    def delete(self, uid):
        c = self._case(uid)
        if c is None:
            return
        self.doc.net.cases.remove(c)
        self.doc.commit("Delete scenario", "info")

    def refresh(self):
        net = self.doc.net
        ticked = [self._case(self.list.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(self.list.count())
                  if self.list.item(i).checkState() == Qt.CheckState.Checked]
        ticked = [c for c in ticked if c is not None]
        nodes = [n for n in net.nodes.values() if n.target] + [n for n in net.nodes.values() if n.watch and not n.target]
        if not nodes:
            nodes = [n for n in net.nodes.values() if n.kind == CHANCE][:12]
        cols = [("Now", None)] + [(c.name, c) for c in ticked]
        self.table.setColumnCount(1 + len(cols))
        self.table.setHorizontalHeaderLabels(["Node (first state)"] + [c[0] for c in cols])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        results = []
        for label, c in cols:
            if c is None:
                results.append(self.doc.results.marginals if self.doc.results is not None and not self.doc.results.error else {})
            else:
                try:
                    r = net.engine().infer({k: v for k, v in c.evidence.items() if k in net.nodes})
                    results.append(r.marginals if not r.error else {})
                except Exception:       # noqa: BLE001
                    results.append({})
        self.table.setRowCount(len(nodes))
        for i, n in enumerate(nodes):
            self.table.setItem(i, 0, cell(f"{n.name} = {n.states[0].name}" if n.states else n.name, data=n.id))
            vals = []
            for j, res in enumerate(results):
                m = res.get(n.id)
                v = float(m[0]) if m is not None and len(m) else float("nan")
                vals.append(v)
                it = cell(pct(v), True)
                self.table.setItem(i, 1 + j, it)
            good = [v for v in vals if v == v]
            if len(good) > 1 and max(good) - min(good) > 0.0005:
                for j, v in enumerate(vals):
                    if v == max(good):
                        self.table.item(i, 1 + j).setForeground(QColor(T.GOOD))
                    elif v == min(good):
                        self.table.item(i, 1 + j).setForeground(QColor(T.BAD))
        if not net.cases:
            self.reading.setText("Enter evidence, then Save current.")
        elif not ticked:
            self.reading.setText("Tick scenarios to compare. Double-click to load.")
        else:
            self.reading.setText("Green: highest in the row. Red: lowest.")

    def _cell(self, r, c):
        it = self.table.item(r, 0)
        if it is not None and c == 0:
            self.select_node.emit(it.data(Qt.ItemDataRole.UserRole))


# ------------------------------------------------------------------ console

class ConsoleInput(QLineEdit):
    def __init__(self):
        super().__init__()
        self.history = []
        self.pos = 0
        self.setFont(T.font(9.5, mono=True))
        self.setPlaceholderText('Try:  net["late_delivery"].p("yes")     or     net.query("late_delivery", {"heavy_traffic": "yes"})')

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Up and self.history:
            self.pos = max(0, self.pos - 1)
            self.setText(self.history[self.pos])
        elif ev.key() == Qt.Key.Key_Down and self.history:
            self.pos = min(len(self.history), self.pos + 1)
            self.setText(self.history[self.pos] if self.pos < len(self.history) else "")
        else:
            super().keyPressEvent(ev)


class _Interpreter(code.InteractiveInterpreter):
    """A mistake typed into the console is shown in the console. Python hands it to sys.excepthook when a program has
    set one, and this program's hook reports errors of the program itself, so it is set aside while the message is
    printed."""

    def _plain(self, show, *a, **k):
        hook = sys.excepthook
        sys.excepthook = sys.__excepthook__
        try:
            show(*a, **k)
        finally:
            sys.excepthook = hook

    def showtraceback(self):
        self._plain(super().showtraceback)

    def showsyntaxerror(self, *a, **k):
        self._plain(super().showsyntaxerror, *a, **k)


class ConsolePanel(QWidget):
    select_node = Signal(str)

    def __init__(self, doc):
        super().__init__()
        self.doc = doc
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        self.out.setFont(T.font(9.5, mono=True))
        self.out.setMaximumBlockCount(4000)
        lay.addWidget(self.out, 1)
        self.input = ConsoleInput()
        self.input.returnPressed.connect(self._enter)
        lay.addWidget(row(QLabel(">>>"), self.input, button("Script…", self.script, tip="Write, save and run a longer script"),
                          HelpButton("code")))
        self.ns = {}
        self.interp = None
        self._buffer = []
        self._reset()
        doc.loaded.connect(self._reset)
        self.out.setPlainText("Python console. The open network is `net`. Nodes are called by their identifier.\n"
                              "  net[\"some_node\"].p(\"yes\")        probability now\n"
                              "  net[\"some_node\"].observe(\"yes\")  enter a finding    .clear() removes it\n"
                              "  net.query(\"target\", {\"a\": \"yes\"}, do={\"b\": \"no\"})\n"
                              "  net.what_to_ask_next(\"target\", top=5)\n"
                              "  nodes()  lists every identifier\n")

    def _reset(self):
        import dwm
        from ..core import analysis, measures
        self.ns = {"np": np, "dwm": dwm, "analysis": analysis, "measures": measures, "doc": self.doc,
                   "nodes": lambda: list(self.doc.net.nodes)}
        self.interp = _Interpreter(self.ns)

    def write(self, text, color=None):
        self.out.moveCursor(QTextCursor.MoveOperation.End)
        if color:
            fmt_ = self.out.currentCharFormat()
            old = fmt_.foreground()
            fmt_.setForeground(QColor(color))
            self.out.setCurrentCharFormat(fmt_)
            self.out.insertPlainText(text)
            fmt_.setForeground(old)
            self.out.setCurrentCharFormat(fmt_)
        else:
            self.out.insertPlainText(text)
        self.out.moveCursor(QTextCursor.MoveOperation.End)

    def run_source(self, src: str, echo: bool = True, mode: str = "single"):
        net = self.doc.net
        self.ns["net"] = net
        before = (net.struct_rev, net.param_rev, net.evid_rev)
        buf = io.StringIO()
        more = False
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            try:
                if mode == "exec":
                    exec(compile(src, "<script>", "exec"), self.ns)     # noqa: S102 - the user's own script
                else:
                    more = self.interp.runsource(src, "<console>", "single")
            except SystemExit:
                pass
            except Exception:       # noqa: BLE001
                traceback.print_exc(limit=3)
        text = buf.getvalue()
        if text:
            self.write(text if text.endswith("\n") else text + "\n", T.BAD if "Traceback" in text or "Error" in text.split("\n")[-2:][0] else None)
        after = (net.struct_rev, net.param_rev, net.evid_rev)
        if after != before:
            kind = "structure" if after[0] != before[0] else ("params" if after[1] != before[1] else "evidence")
            self.doc.commit("Console", kind, full=True)      # a script may have changed anything
        return more

    def _enter(self):
        line = self.input.text()
        self.input.clear()
        if line.strip():
            self.input.history.append(line)
        self.input.pos = len(self.input.history)
        self.write((">>> " if not self._buffer else "... ") + line + "\n", T.TEXT_3)
        self._buffer.append(line)
        more = self.run_source("\n".join(self._buffer))
        if not more:
            self._buffer = []

    def script(self):
        net = self.doc.net
        dlg = QDialog(self)
        dlg.setWindowTitle("Script")
        dlg.resize(720, 520)
        lay = QVBoxLayout(dlg)
        names = QComboBox()
        names.setEditable(True)
        names.addItems(sorted(net.scripts) or ["my script"])
        lay.addWidget(row(QLabel("Name"), names, None, hint("Scripts are saved inside the network file.")))
        ed = QPlainTextEdit()
        ed.setFont(T.font(9.5, mono=True))
        ed.setPlainText(net.scripts.get(names.currentText(), "# The open network is `net`.\nfor nid in net.nodes:\n    print(nid, net[nid].posterior)\n"))
        names.activated.connect(lambda _i: ed.setPlainText(net.scripts.get(names.currentText(), "")))
        lay.addWidget(ed, 1)

        def save():
            net.scripts[names.currentText().strip() or "my script"] = ed.toPlainText()
            self.doc.commit("Save script", "info")

        def run():
            save()
            self.write(f">>> run script “{names.currentText()}”\n", T.TEXT_3)
            self.run_source(ed.toPlainText(), mode="exec")
            dlg.accept()
        lay.addWidget(row(None, button("Save", save), button("Save and run", run, primary=True), button("Close", dlg.reject)))
        run_dialog(dlg)
