"""Working with data files: update the tables from new cases, test the model against cases,
score a file, generate cases, and the most-likely-explanation readout."""
from __future__ import annotations

import os

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QProgressBar, QSpinBox,
                               QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import learn as L
from ..core.model import CHANCE, DEF_TABLE, UTILITY, ModelError
from ..io import tabular
from . import theme as T
from .charts import CalibrationChart, num, pct
from .document import settings
from .panels import TargetPicker, cell, make_table
from .widgets import HelpButton, natural_key, button, fmt, heading, hint, link, reading, row, warn

DATA_FILTER = "Spreadsheets (*.csv *.tsv *.txt *.xlsx);;All files (*)"


class DataFile(QWidget):
    """Pick a data file and match its columns to nodes."""

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.header, self.rows = [], []
        self.path = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.path_label = QLineEdit()
        self.path_label.setReadOnly(True)
        self.path_label.setPlaceholderText("A spreadsheet with one row per case and one column per node (.csv or .xlsx)")
        self.sheet = QComboBox()
        self.sheet.setVisible(False)
        self.sheet.activated.connect(lambda _i: self._load())
        lay.addWidget(row(self.path_label, self.sheet, button("Choose file…", self.choose)))
        self.summary = QLabel()
        self.summary.setProperty("role", "hint")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Column in the file", "Node", "Values understood"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(27)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setMinimumHeight(170)
        lay.addWidget(self.table)
        self.on_change = None

    def choose(self):
        st = settings()
        path, _ = QFileDialog.getOpenFileName(self, "Choose a data file", st.value("data_dir", ""), DATA_FILTER)
        if not path:
            return
        st.setValue("data_dir", os.path.dirname(path))
        self.set_path(path)

    def set_path(self, path):
        self.path = path
        self.path_label.setText(path)
        self.sheet.clear()
        if path.lower().endswith((".xlsx", ".xlsm")):
            try:
                self.sheet.addItems(tabular.xlsx_sheets(path))
            except Exception as e:      # noqa: BLE001
                self.summary.setText(f"Could not read the file: {e}")
                return
            self.sheet.setVisible(self.sheet.count() > 1)
        else:
            self.sheet.setVisible(False)
        self._load()

    def _load(self):
        try:
            self.header, self.rows = L.read_table(self.path, self.sheet.currentText() or None)
        except Exception as e:      # noqa: BLE001
            self.header, self.rows = [], []
            self.summary.setText(f"Could not read the file: {e}")
            return
        net = self.doc.net
        auto = L.match_columns(net, self.header)
        self.table.setRowCount(len(self.header))
        self.boxes = []
        nodes = sorted((n for n in net.nodes.values() if n.kind != UTILITY), key=lambda n: natural_key(n.name))
        for i, h in enumerate(self.header):
            self.table.setItem(i, 0, QTableWidgetItem(h))
            box = QComboBox()
            box.addItem("(not used)", None)
            for n in nodes:
                box.addItem(f"{n.name}  [{n.id}]", n.id)
            j = box.findData(auto.get(i))
            box.setCurrentIndex(max(0, j))
            box.activated.connect(lambda _i: self._update())
            self.table.setCellWidget(i, 1, box)
            self.boxes.append(box)
            self.table.setItem(i, 2, QTableWidgetItem(""))
        self._update()

    def mapping(self) -> dict:
        out = {}
        seen = set()
        for i, box in enumerate(getattr(self, "boxes", [])):
            nid = box.currentData()
            if nid and nid not in seen:
                out[i] = nid
                seen.add(nid)
        return out

    def _update(self):
        net = self.doc.net
        mp = self.mapping()
        for i in range(len(self.header)):
            nid = mp.get(i)
            it = self.table.item(i, 2)
            if nid is None:
                it.setText("")
                continue
            node = net.nodes[nid]
            vals = [r[i] if i < len(r) else "" for r in self.rows]
            enc = [L.encode_value(node, v) for v in vals[:5000]]
            ok = sum(1 for e in enc if e >= 0)
            blank = sum(1 for v in vals[:5000] if str(v).strip().lower() in L.MISSING)
            bad = len(enc) - ok - blank
            text = f"{ok:,} of {len(enc):,}"
            if blank:
                text += f", {blank:,} blank"
            if bad:
                examples = sorted({str(v) for v, e in zip(vals[:5000], enc) if e < 0 and str(v).strip().lower() not in L.MISSING})[:3]
                text += f", {bad:,} not recognized (e.g. {', '.join(examples)})"
                it.setForeground(QColor(T.BAD))
            else:
                it.setForeground(QColor(T.TEXT_2))
            it.setText(text)
            it.setToolTip(f"The node's states are: {', '.join(node.state_names)}. Cells must use these names "
                          "(yes/no, true/false, 1/0 also work for two-state nodes).")
        self.summary.setText(f"{len(self.rows):,} cases, {len(self.header)} columns, {len(mp)} matched to nodes. "
                             "Columns are matched by node name or identifier; change any match in the Node column.")
        if self.on_change:
            self.on_change()

    def data(self):
        if not self.rows:
            return {}
        return L.encode(self.doc.net, self.header, self.rows, self.mapping())


def _busy(fn):
    QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        return fn()
    finally:
        QGuiApplication.restoreOverrideCursor()


# ------------------------------------------------------------------ update from data

class UpdateDialog(QDialog):
    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.proposal = None
        self.setWindowTitle("Update from new population data")
        self.resize(920, 700)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(row(QLabel("Blend new cases into the tables. Nothing changes until you click Apply."), HelpButton("update"), None))
        self.file = DataFile(doc)
        self.file.on_change = self._invalidate
        lay.addWidget(self.file)
        self.weight = QDoubleSpinBox()
        self.weight.setRange(0.0, 1e6)
        self.weight.setDecimals(1)
        self.weight.setValue(20.0)
        self.weight.setToolTip("How many cases the existing numbers are worth. Higher: the tables move less.\n"
                               "0 replaces the tables with what the data shows.")
        self.weight.valueChanged.connect(lambda _v: self._invalidate())
        self.incomplete = QCheckBox("Also use rows with blanks")
        self.incomplete.setChecked(True)
        self.incomplete.setToolTip("Blanks are filled in proportion to what the model expects (expectation-maximization).")
        self.incomplete.toggled.connect(lambda _v: self._invalidate())
        self.keep_verified = QCheckBox("Leave verified nodes unticked")
        self.keep_verified.setChecked(True)
        self.keep_verified.setToolTip("Nodes whose status is “verified” start unticked, so numbers you have reviewed "
                                      "are not changed unless you tick them yourself.")
        self.keep_verified.toggled.connect(lambda _v: self._retick())
        lay.addWidget(row(QLabel("Existing numbers count as"), self.weight, QLabel("earlier cases"), 16, self.incomplete,
                          self.keep_verified, None, button("Work out the changes", self.compute, primary=True)))
        # what was selected in the window when the dialog opened, for "only the selection"
        self.selection, self.section = set(), ""
        try:
            nodes, _arcs, subs, _notes = parent.scene.selected()
            self.selection = set(nodes)
            for s in subs:
                self.selection |= {n.id for n in doc.net.nodes_in(s, deep=True)}
            self.section = parent.scene.ctx.submodel
        except Exception:       # noqa: BLE001
            pass
        self.reading = reading("Choose a file, check the matches, then click “Work out the changes”.")
        lay.addWidget(self.reading)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.nodes = QListWidget()
        self.nodes.currentItemChanged.connect(lambda cur, _p: self._show(cur))
        split.addWidget(self.nodes)
        self.detail = make_table(["Situation", "State", "Now", "Proposed", "Change", "Cases"], 0)
        split.addWidget(self.detail)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        split.setSizes([300, 600])
        self.nodes.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nodes.setTextElideMode(Qt.TextElideMode.ElideRight)
        lay.addWidget(split, 1)
        self.apply_btn = button("Apply the ticked changes", self.apply, primary=True)
        self.apply_btn.setEnabled(False)
        scope = [link("Tick all", lambda: self._tick(True)), link("Untick all", lambda: self._tick(False))]
        if self.selection:
            scope.append(link(f"Only the {len(self.selection)} selected", lambda: self._tick_only(self.selection),
                              "Tick only the nodes that were selected in the window (or are inside the selected sections)"))
        if self.section and self.section in doc.net.submodels:
            inside = {n.id for n in doc.net.nodes_in(self.section, deep=True)}
            scope.append(link(f"Only “{doc.net.submodels[self.section].name}”", lambda: self._tick_only(inside),
                              "Tick only the nodes of the section that is open in the window"))
        lay.addWidget(row(*scope, None, button("Close", self.reject), self.apply_btn))

    def _invalidate(self):
        self.proposal = None
        self.nodes.clear()
        self.detail.setRowCount(0)
        self.apply_btn.setEnabled(False)

    def compute(self):
        data = self.file.data()
        if not data:
            self.reading.setText("Choose a file first, and make sure at least one column is matched to a node.")
            return
        net = self.doc.net
        try:
            prop = _busy(lambda: L.update_from_data(net, data, prior_weight=self.weight.value(),
                                                    use_incomplete=self.incomplete.isChecked()))
        except Exception as e:      # noqa: BLE001
            self.reading.setText(f"Could not work out the changes: {e}")
            return
        self.proposal = prop
        self.nodes.clear()
        changed = 0
        for nid, p in prop.items():
            if nid.startswith("_"):
                continue
            n = net.nodes[nid]
            delta = float(np.abs(np.array(p["new"]) - np.array(p["old"])).max())
            it = QListWidgetItem(f"{n.name}   ·   {fmt(delta * 100, 3)} pts")
            it.setToolTip(f"{n.name}: the largest change to any number is {fmt(delta * 100, 3)} percentage points, "
                          f"from {fmt(p['n'], 4)} cases")
            it.setData(Qt.ItemDataRole.UserRole, nid)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setData(Qt.ItemDataRole.UserRole + 1, bool(delta > 1e-9 and p["n"] > 0))
            self.nodes.addItem(it)
            changed += delta > 1e-9
        self._retick()
        skipped = prop.get("_skipped", [])
        text = f"{prop.get('_rows', 0):,} cases read. {changed} table{'s' if changed != 1 else ''} would change."
        if skipped:
            names = ", ".join(net.nodes[i].name for i in skipped[:6]) + ("…" if len(skipped) > 6 else "")
            text += f" Skipped because they are not plain tables: {names}."
        fit = L.family_fit(net, data, prop)
        if fit is not None and abs(fit[1] - fit[0]) > 5e-5:
            text += (f" Fit to this file: the tables gave each recorded value a typical probability of {pct(fit[0], 1)}; "
                     f"with all the changes, {pct(fit[1], 1)}.")
        held = sum(1 for i in range(self.nodes.count())
                   if net.nodes[self.nodes.item(i).data(Qt.ItemDataRole.UserRole)].status == "verified"
                   and self.nodes.item(i).data(Qt.ItemDataRole.UserRole + 1))
        if held and self.keep_verified.isChecked():
            text += f" {held} verified node{'s are' if held != 1 else ' is'} left unticked."
        text += " Click a node to review its numbers, untick any you do not want, then Apply."
        self.reading.setText(text)
        self.apply_btn.setEnabled(self.nodes.count() > 0)
        if self.nodes.count():
            self.nodes.setCurrentRow(0)

    def _show(self, item):
        self.detail.setRowCount(0)
        if item is None or self.proposal is None:
            return
        nid = item.data(Qt.ItemDataRole.UserRole)
        net = self.doc.net
        n = net.nodes[nid]
        p = self.proposal[nid]
        old, new, counts = np.array(p["old"]), np.array(p["new"]), np.array(p["counts"])
        parents = [net.nodes[x] for x in n.parents]
        cards = tuple(x.n for x in parents)
        nrows = int(np.prod(cards)) if cards else 1
        shown = min(nrows, 400)
        self.detail.setRowCount(shown * n.n)
        r = 0
        for k in range(shown):
            cfg = tuple(int(x) for x in np.unravel_index(k, cards)) if cards else ()
            cond = ", ".join(f"{pp.name} = {pp.states[i].name}" for pp, i in zip(parents, cfg)) or "(no parents)"
            for j, s in enumerate(n.states):
                o, w, c = float(old[cfg + (j,)]), float(new[cfg + (j,)]), float(counts[cfg + (j,)])
                d = w - o
                self.detail.setItem(r, 0, cell(cond if j == 0 else ""))
                self.detail.setItem(r, 1, cell(s.name))
                self.detail.setItem(r, 2, cell(pct(o, 2), True))
                self.detail.setItem(r, 3, cell(pct(w, 2), True, bold=abs(d) > 0.0005))
                self.detail.setItem(r, 4, cell(("+" if d >= 0 else "−") + fmt(abs(d) * 100, 3) + " pts", True,
                                               color=T.TEXT_3 if abs(d) < 0.0005 else (T.GOOD if d > 0 else T.BAD)))
                self.detail.setItem(r, 5, cell(fmt(c, 4), True))
                r += 1

    def _retick(self):
        """Tick every node that would change, except verified ones when they are being protected."""
        net = self.doc.net
        for i in range(self.nodes.count()):
            it = self.nodes.item(i)
            nid = it.data(Qt.ItemDataRole.UserRole)
            on = bool(it.data(Qt.ItemDataRole.UserRole + 1))
            if on and self.keep_verified.isChecked() and nid in net.nodes and net.nodes[nid].status == "verified":
                on = False
            it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def _tick_only(self, ids):
        for i in range(self.nodes.count()):
            it = self.nodes.item(i)
            on = it.data(Qt.ItemDataRole.UserRole) in ids and bool(it.data(Qt.ItemDataRole.UserRole + 1))
            it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def _tick(self, on):
        for i in range(self.nodes.count()):
            self.nodes.item(i).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def apply(self):
        if self.proposal is None:
            return
        ids = [self.nodes.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.nodes.count())
               if self.nodes.item(i).checkState() == Qt.CheckState.Checked]
        if not ids:
            self.reading.setText("Nothing is ticked.")
            return
        L.apply_update(self.doc.net, self.proposal, ids)
        self.doc.commit("Update from data", "params")
        self.doc.message.emit(f"Updated {len(ids)} table{'s' if len(ids) != 1 else ''} from data. Undo (Ctrl+Z) reverses it.")
        self.accept()


# ------------------------------------------------------------------ test against cases

class TestDialog(QDialog):
    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.setWindowTitle("Test the model against cases")
        self.resize(940, 720)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(row(QLabel("Hide the target in each case, predict it from the other columns, and compare with the truth."),
                          HelpButton("test"), None))
        self.file = DataFile(doc)
        lay.addWidget(self.file)
        self.picker = TargetPicker(doc, "Predict")
        lay.addWidget(row(self.picker, None, button("Run the test", self.run, primary=True)))
        self.reading = reading("Choose a file with a column for the target, then run the test.")
        lay.addWidget(self.reading)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.calib = CalibrationChart()
        split.addWidget(self.calib)
        self.conf = make_table(["True state"], 0)
        split.addWidget(self.conf)
        lay.addWidget(split, 1)
        lay.addWidget(row(None, button("Close", self.reject)))

    def run(self):
        data = self.file.data()
        nid, st = self.picker.current()
        if not data or nid is None:
            self.reading.setText("Choose a file first.")
            return
        net = self.doc.net
        try:
            res = _busy(lambda: L.score_cases(net, data, nid, st))
        except Exception as e:      # noqa: BLE001
            self.reading.setText(f"Could not run the test: {e}")
            return
        t = net.nodes[nid]
        auc = res["auc"]
        if auc != auc:
            auc_text = "AUC cannot be computed because the cases contain only one outcome"
        else:
            word = "no better than chance" if auc < 0.6 else "fair" if auc < 0.7 else "good" if auc < 0.8 else "very good" if auc < 0.9 else "excellent"
            auc_text = f"AUC {fmt(auc, 3)} ({word} at ranking cases)"
        self.reading.setText(f"<b>{res['n']:,} cases.</b> Accuracy {pct(res['accuracy'])}: the most likely state was the true one that often. "
                             f"{auc_text}. Brier score {fmt(res['brier'], 3)} and log loss {fmt(res['log_loss'], 3)} (lower is better for both).")
        self.calib.set_data(res["calibration"], title=f"Calibration for {t.name} = {res['state']}")
        states = res["states"]
        self.conf.setColumnCount(1 + len(states))
        self.conf.setHorizontalHeaderLabels(["True state ↓ / predicted →"] + states)
        self.conf.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.conf.setRowCount(len(states))
        m = res["confusion"]
        for i, s in enumerate(states):
            self.conf.setItem(i, 0, cell(s, bold=True))
            for j in range(len(states)):
                self.conf.setItem(i, 1 + j, cell(f"{int(m[i, j]):,}", True, color=T.GOOD if i == j else (T.BAD if m[i, j] else T.TEXT_3)))


# ------------------------------------------------------------------ score a file

class BatchDialog(QDialog):
    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.setWindowTitle("Score a file of cases")
        self.resize(860, 640)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(row(QLabel("For every row, enter its values as evidence and write out the probabilities of the nodes you tick."),
                          HelpButton("batch"), None))
        self.file = DataFile(doc)
        lay.addWidget(self.file)
        lay.addWidget(heading("Nodes to write out"))
        self.targets = QListWidget()
        for n in sorted(doc.net.nodes.values(), key=lambda n: (not n.target, natural_key(n.name))):
            if n.kind != CHANCE:
                continue
            it = QListWidgetItem(n.name)
            it.setData(Qt.ItemDataRole.UserRole, n.id)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if n.target else Qt.CheckState.Unchecked)
            self.targets.addItem(it)
        lay.addWidget(self.targets, 1)
        self.status = QLabel()
        self.status.setProperty("role", "hint")
        lay.addWidget(row(self.status, None, button("Close", self.reject), button("Score and save…", self.run, primary=True)))

    def run(self):
        data = self.file.data()
        ids = [self.targets.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.targets.count())
               if self.targets.item(i).checkState() == Qt.CheckState.Checked]
        if not data or not ids:
            self.status.setText("Choose a file and tick at least one node.")
            return
        base = os.path.splitext(self.file.path)[0] + " scored.csv"
        path, _ = QFileDialog.getSaveFileName(self, "Save the scored cases", base, "CSV (*.csv)")
        if not path:
            return
        try:
            header, out = _busy(lambda: L.batch_infer(self.doc.net, data, ids))
            rows = [list(src) + [fmt(v, 6) for v in res] for src, res in zip(self.file.rows, out)]
            L.write_table(path, list(self.file.header) + header, rows)
        except Exception as e:      # noqa: BLE001
            self.status.setText(f"Could not score the file: {e}")
            return
        self.status.setText(f"Wrote {len(out):,} rows to {os.path.basename(path)}.")


# ------------------------------------------------------------------ generate cases

class GenerateDialog(QDialog):
    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.setWindowTitle("Generate cases")
        lay = QVBoxLayout(self)
        lay.setSpacing(9)
        lay.addWidget(row(QLabel("Draw simulated cases from the network as it stands."), HelpButton("batch"), None))
        self.count = QSpinBox()
        self.count.setRange(1, 5_000_000)
        self.count.setValue(1000)
        self.count.setGroupSeparatorShown(True)
        self.missing = QDoubleSpinBox()
        self.missing.setRange(0, 90)
        self.missing.setSuffix(" %")
        self.missing.setToolTip("Blank out this share of the cells at random, to imitate real data")
        self.seed = QLineEdit()
        self.seed.setPlaceholderText("any number, for repeatable output")
        lay.addWidget(row(QLabel("How many"), self.count, 14, QLabel("Blank cells"), self.missing, None))
        lay.addWidget(row(QLabel("Seed (optional)"), self.seed, None))
        lay.addWidget(hint("Evidence currently entered is ignored: cases are drawn from the whole population the model describes."))
        self.status = QLabel()
        self.status.setProperty("role", "hint")
        lay.addWidget(self.status)
        lay.addWidget(row(None, button("Close", self.reject), button("Generate and save…", self.run, primary=True)))

    def run(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save generated cases", f"{self.doc.net.name} cases.csv", "CSV (*.csv)")
        if not path:
            return
        seed = None
        if self.seed.text().strip().lstrip("-").isdigit():
            seed = abs(int(self.seed.text().strip()))
        try:
            header, rows = _busy(lambda: L.generate_cases(self.doc.net, self.count.value(), seed, self.missing.value() / 100))
            L.write_table(path, header, rows)
        except Exception as e:      # noqa: BLE001
            self.status.setText(f"Could not generate: {e}")
            return
        self.status.setText(f"Wrote {len(rows):,} cases to {os.path.basename(path)}.")


# ------------------------------------------------------------------ most likely explanation

class MpeDialog(QDialog):
    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.setWindowTitle("Most likely explanation")
        self.resize(560, 600)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(row(QLabel("The single most probable complete picture, given the evidence entered."), HelpButton("mpe"), None))
        self.reading = reading("")
        lay.addWidget(self.reading)
        self.table = make_table(["Node", "State in that picture", "Its own probability"], 0)
        self.table.cellClicked.connect(self._clicked)
        lay.addWidget(self.table, 1)
        self.selected = None
        lay.addWidget(row(None, button("Close", self.accept)))
        self.run()

    def run(self):
        net = self.doc.net
        try:
            states, logp = _busy(lambda: net.engine().mpe())
        except Exception as e:      # noqa: BLE001
            self.reading.setText(f"Could not work this out: {e}")
            return
        r = self.doc.results
        rows = []
        for nid, si in states.items():
            n = net.nodes.get(nid)
            if n is None or n.kind == UTILITY:
                continue
            name = n.states[si].name if isinstance(si, (int, np.integer)) else str(si)
            idx = n.state_names.index(name) if name in n.state_names else 0
            m = r.marginals.get(nid) if r is not None else None
            rows.append((n, name, float(m[idx]) if m is not None else float("nan"), nid in net.evidence))
        rows.sort(key=lambda x: (x[3], natural_key(x[0].name)))
        self.table.setRowCount(len(rows))
        for i, (n, name, p, obs) in enumerate(rows):
            self.table.setItem(i, 0, cell(n.name, data=n.id, color=T.EVIDENCE if obs else None))
            self.table.setItem(i, 1, cell(name + ("  (observed)" if obs else ""), bold=not obs))
            self.table.setItem(i, 2, cell(pct(p), True))
        import math
        ev = r.log_pe if r is not None else 0.0
        share = math.exp(logp - ev) if logp == logp else float("nan")
        self.reading.setText(f"Of everything that could be going on given your evidence, this exact combination has a probability of "
                             f"<b>{pct(share, 2)}</b>. It is the most likely single combination, but with many nodes even the most "
                             "likely one can be a small share of the total.")

    def _clicked(self, r, c):
        it = self.table.item(r, 0)
        if it is not None:
            self.selected = it.data(Qt.ItemDataRole.UserRole)
