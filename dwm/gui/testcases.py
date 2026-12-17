"""Scenarios as test cases: the answers a scenario is expected to give, and running them all."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QHeaderView, QLabel, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from ..core import review as R
from ..core.measures import parse_number
from ..core.model import CHANCE
from . import theme as T
from .charts import pct
from .widgets import HelpButton, NumberEdit, button, hint, link, natural_key, reading, row

LIST_LIMIT = 3000


def _busy(fn):
    QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        return fn()
    finally:
        QGuiApplication.restoreOverrideCursor()


def _item(text, right=False, color=None, tip=""):
    it = QTableWidgetItem(str(text))
    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    if right:
        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    if color:
        it.setForeground(QColor(color))
    if tip:
        it.setToolTip(tip)
    return it


def points(text):
    """The allowed difference as typed, in percentage points ("0.5", "0.5%", "0.5 points") -> a share (0.005), or None."""
    t = str(text or "").lower().replace("±", "").replace("%", "").replace("points", "").replace("point", "")
    t = t.replace("pts", "").replace(",", ".").strip()
    try:
        v = float(t)
    except ValueError:
        return None
    return v / 100.0 if 0 <= v <= 100 else None


def points_text(tol) -> str:
    v = float(tol) * 100
    return f"{v:.4g} point{'' if abs(v - 1) < 1e-12 else 's'}"


def verdict(ok) -> tuple[str, str]:
    """(word, colour) for a comparison: passed, failed or cannot tell."""
    if ok is True:
        return "pass", T.GOOD
    if ok is False:
        return "FAIL", T.BAD
    return "unsure", T.WARN


class ExpectDialog(QDialog):
    """The answers one scenario should give."""

    def __init__(self, doc, case, parent=None):
        super().__init__(parent)
        self.doc, self.case = doc, case
        self.rows = [dict(e) for e in case.expect]
        self.setWindowTitle(f"Expected answers: {case.name}")
        self.setMinimumSize(640, 440)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(row(reading("With this scenario's findings entered, these are the answers the model should give. "
                                  "“Run all tests” then tells you whether it still does after you change the model."),
                          HelpButton("testcases"), spacing=4))
        net = doc.net
        self.node = QComboBox()
        self.node.setMinimumWidth(220)
        ids = [n.id for n in net.nodes.values() if n.kind == CHANCE]
        if len(ids) > LIST_LIMIT:
            keep = {e.get("node") for e in self.rows}
            ids = [i for i in ids if net.nodes[i].target or net.nodes[i].watch or i in keep or i in case.evidence]
        for name, i in sorted(((net.nodes[i].name, i) for i in ids), key=lambda x: natural_key(x[0])):
            self.node.addItem(name, i)
        self.node.activated.connect(lambda _i: self._fill_states())
        self.state = QComboBox()
        self.value = NumberEdit(True, "chance", 80)
        self.value.setToolTip("The chance this state should have: 0.25 or 25%")
        self.tol = NumberEdit(False, "points", 70)
        self.tol.setToolTip("How far the answer may be from it and still pass, in percentage points.\n"
                            "With 0.5, an expected 12.2% passes anywhere from 11.7% to 12.7%.")
        self.tol.set_value(R.DEFAULT_TOLERANCE * 100, 4)
        lay.addWidget(row(self.node, QLabel("is"), self.state, None))
        lay.addWidget(row(QLabel("with chance"), self.value, QLabel("±"), self.tol, QLabel("percentage points allowed"),
                          button("Add", self._add), None))
        lay.addWidget(row(link("Fill in from the model as it is now", self._from_now,
                               "Adds the targets and watched nodes with the answers the model gives today for this scenario.\n"
                               "Do this once you trust the answers; the test then guards them."),
                          link("Remove the selected row", self._remove), None, spacing=14))
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Node", "State", "Expected", "± allowed", "Now", ""])
        self.lost = None
        if case.lost and case.expect:
            self.lost = hint("This scenario lost a finding when its node was deleted: " + ", ".join(case.lost)
                             + ". Check that the answers below are still what you expect for the scenario as it is "
                             "now, then press OK to confirm them.")
            lay.addWidget(self.lost)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._edited)
        lay.addWidget(self.table, 1)
        lay.addWidget(hint("Double-click an expected chance or its allowance to change it. Chances can be typed as 0.25 or 25%; "
                           "the allowance is in percentage points (0.5 means half a point either way)."))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._fill_states()
        self._fill()

    def _fill_states(self):
        n = self.doc.net.nodes.get(self.node.currentData() or "")
        self.state.clear()
        if n is not None:
            for s in n.states:
                self.state.addItem(s.label or s.name, s.name)

    def _check(self):
        from ..core.model import Case
        tmp = Case(self.case.name, dict(self.case.evidence), expect=[dict(e) for e in self.rows])
        return _busy(lambda: R.check_case(self.doc.net, tmp))

    def _fill(self):
        net = self.doc.net
        got = self._check() if self.rows else []
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.rows))
        for i, e in enumerate(self.rows):
            n = net.nodes.get(e.get("node"))
            res = got[i] if i < len(got) else {}
            self.table.setItem(i, 0, _item(n.name if n is not None else f"{e.get('node')} (gone)"))
            self.table.setItem(i, 1, _item(e.get("state", "")))
            for c, key in ((2, "value"), (3, "tol")):
                it = QTableWidgetItem(pct(float(e.get(key, 0.0)), 4) if key == "value" else points_text(e.get(key, 0.0)))
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(i, c, it)
            word, col = verdict(res.get("ok"))
            self.table.setItem(i, 4, _item(pct(res["got"], 4) if res.get("got") is not None else "", True))
            self.table.setItem(i, 5, _item(word, color=col, tip=res.get("why", "")))
        self.table.blockSignals(False)

    def _edited(self, it):
        r_, c = it.row(), it.column()
        if c not in (2, 3) or not (0 <= r_ < len(self.rows)):
            return
        if c == 3:
            v = points(it.text())
        else:
            try:
                v = parse_number(it.text())
            except (ValueError, TypeError):
                v = None
            if v is not None and "%" not in it.text() and v > 1:
                v = v / 100.0               # 25 typed for 25%
        if v is not None and 0 <= v <= 1:
            self.rows[r_]["value" if c == 2 else "tol"] = float(v)
        self._fill()

    def _add(self):
        nid, state = self.node.currentData(), self.state.currentData()
        v = self.value.value()
        if not nid or state is None or v is None or not (0 <= v <= 1):
            self.value.setFocus()
            return
        tol = points(self.tol.text())
        self.rows = [e for e in self.rows if not (e.get("node") == nid and e.get("state") == state)]
        self.rows.append({"node": nid, "state": state, "value": float(v),
                          "tol": float(tol) if tol is not None else R.DEFAULT_TOLERANCE})
        self.value.set_value(None)
        self._fill()

    def _remove(self):
        r_ = self.table.currentRow()
        if 0 <= r_ < len(self.rows):
            del self.rows[r_]
            self._fill()

    def _from_now(self):
        net = self.doc.net
        ids = [n.id for n in net.nodes.values() if n.target] + [n.id for n in net.nodes.values() if n.watch and not n.target]
        ids = [i for i in ids if i not in self.case.evidence]
        if not ids:
            ids = [n.id for n in net.nodes.values() if n.kind == CHANCE and n.id not in self.case.evidence][:12]
        if not ids:
            return
        ev = {k: v for k, v in self.case.evidence.items() if k in net.nodes}
        res = _busy(lambda: net.engine().infer(ev, targets=set(ids), scope="targets"))
        if res.error:
            self.doc.message.emit(res.error)
            return
        have = {(e.get("node"), e.get("state")) for e in self.rows}
        for e in R.expect_from_result(net, res, ids):
            if (e["node"], e["state"]) not in have:
                self.rows.append(e)
        self._fill()

    def result_rows(self) -> list:
        return [dict(e) for e in self.rows]


class TestRunDialog(QDialog):
    """Every scenario with expected answers, run and compared."""

    def __init__(self, doc, results, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Test cases")
        self.setMinimumSize(720, 460)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        net = doc.net
        rows = [(c, r) for c, rs in results for r in rs]
        bad = sum(1 for _c, r in rows if r["ok"] is False)
        unsure = sum(1 for _c, r in rows if r["ok"] is None)
        good = len(rows) - bad - unsure
        text = f"{good} of {len(rows)} expected answers pass"
        if bad:
            text += f", {bad} fail"
        if unsure:
            text += f", {unsure} cannot be told from a sampled answer (use Analyze → Calculate until precise, or allow more)"
        self.summary = reading(text + ".")
        lay.addWidget(row(self.summary, HelpButton("testcases"), spacing=4))
        t = QTableWidget(len(rows), 7)
        t.setHorizontalHeaderLabels(["Scenario", "Node", "State", "Expected", "Got", "Difference", ""])
        t.verticalHeader().hide()
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for i, (c, r) in enumerate(rows):
            n = net.nodes.get(r["node"])
            word, col = verdict(r["ok"])
            t.setItem(i, 0, _item(c.name))
            t.setItem(i, 1, _item(n.name if n is not None else str(r["node"])))
            t.setItem(i, 2, _item(r["state"]))
            t.setItem(i, 3, _item(f"{pct(r['value'], 4)} ± {points_text(r['tol'])}", True))
            t.setItem(i, 4, _item(pct(r["got"], 4) if r["got"] is not None else "", True))
            t.setItem(i, 5, _item(f"{(r['got'] - r['value']) * 100:+.3f} points" if r["got"] is not None else "", True))
            t.setItem(i, 6, _item(word + (f": {r['why']}" if r["why"] else ""), color=col))
        t.resizeColumnsToContents()
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table = t
        lay.addWidget(t, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
