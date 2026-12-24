"""Test accuracy: the network against one or more tables of real people, side by side (core/accuracy.py does the work)."""
from __future__ import annotations

import os

from PySide6.QtCore import QRectF, QSize, Qt, QThread, Signal
from PySide6.QtGui import QFontMetricsF, QPen, QPolygonF
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QProgressBar, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import accuracy as A
from ..core import medical as MD
from ..core import patients as P
from ..core import together as G
from ..core.model import CHANCE
from . import theme as T
from .charts import ChartWidget, _elide, pct, tick_pct
from .document import settings, start_folder
from .panels import cell, make_table
from .pairchart import PairChart
from .personchart import PersonChart
from .widgets import HelpButton, button, hint, info, link, natural_key, reading, row, run_dialog

FILES = "Tables (*.csv *.tsv *.txt *.xlsx *.xlsm *.csv.gz *.tsv.gz);;All files (*)"
MOST = 4            # things known about each person when the program chooses
ALL = "*"           # the row of every data set together
SOME = 2000         # people asked for in each data set, unless everybody is wanted
MOST_PICKED = 7     # and at most this many when the person does: every one of them doubles the number of groups


class Job(QThread):
    """Runs work(tell, stopped) beside the window; tell(x) reaches the window as `step`."""
    step = Signal(object)
    ended = Signal(str)

    def __init__(self, work, parent=None):
        super().__init__(parent)
        self.work = work
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        text = ""
        try:
            self.work(self.step.emit, lambda: self._stop)
        except InterruptedError:
            text = "Stopped."
        except Exception as e:      # noqa: BLE001 - shown in the window instead of ending the program
            text = f"Could not finish: {e}"
        self.ended.emit(text)


def _nice_top(x: float) -> float:
    for t in (0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.8, 1.0):
        if x <= t:
            return t
    return 1.0


class AccuracyChart(ChartWidget):
    """Per group of people: the share that really has it (a dot with its 95% range) and what the network says (a diamond)."""
    ROW, HEAD = 34, 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sections, self.top, self.foot = [], 1.0, ""

    def set_test(self, net, t):
        self.sections, self.foot, self.title = [], "", ""
        if t is not None and t.compared:
            node = net.nodes[t.nid]
            what = node.name if node.n == 2 else f"{node.name}: {A.shown_state(node, t.state)}"
            self.title = f"{what}, {t.name}"
            split = t.factors[0] if len(t.factors) > 1 else None
            by = {}
            for g in t.compared:
                s = dict(g.known).get(split) if split else None
                by.setdefault(s, []).append((A.group_words(net, g.known, skip=(split,)) if g.known else "everybody", g))
            for s, rows in by.items():
                n = net.nodes[split] if split else None
                self.sections.append((f"{n.name}: {A.shown_state(n, s)}" if n else "", rows))
            self.top = _nice_top(max(max(g.high, g.network) for g in t.compared))
            small = len(t.groups) - len(t.compared)
            if small:
                self.foot = f"{small} smaller group{'s are' if small != 1 else ' is'} not drawn (fewer than {A.MIN_GROUP} people)"
        self.setMinimumHeight(self.tall())
        self.update()

    def tall(self) -> int:
        if not self.sections:
            return 40
        return 16 + 62 + sum((self.HEAD if h else 6) + self.ROW * len(r) for h, r in self.sections) + 24 + (18 if self.foot else 0)

    def sizeHint(self):
        return QSize(620, self.tall())

    def paint(self, p, r):
        if not self.sections:
            return
        f, bold = T.font(9), T.font(9, True)
        fm = QFontMetricsF(f)
        real, net = T.qc(T.TEXT), T.qc(T.ACCENT)
        p.setFont(T.font(10, True))
        p.setPen(T.qc(T.TEXT))
        p.drawText(QRectF(r.left(), r.top(), r.width(), 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   _elide(QFontMetricsF(T.font(10, True)), self.title, r.width()))
        # what the two marks are
        y = r.top() + 34
        x = r.left() + 14
        self._real(p, x, y, x - 10, x + 10)
        p.setFont(f)
        p.setPen(T.qc(T.TEXT_2))
        words = "Really (line: 95% range)"
        p.drawText(QPointF(x + 16, y + 4), words)
        x += 16 + fm.horizontalAdvance(words) + 30
        self._net(p, x, y)
        p.setPen(T.qc(T.TEXT_2))
        p.drawText(QPointF(x + 12, y + 4), "The network")
        names = [w for _h, rows in self.sections for w, _g in rows]
        label = min(r.width() * 0.45, max(fm.horizontalAdvance(w) for w in names) + 8)
        left, right = r.left() + label + 8, r.right() - 50
        wide = max(40.0, right - left)
        y0 = y = r.top() + 62
        bottom = y0 + sum((self.HEAD if h else 6) + self.ROW * len(rows) for h, rows in self.sections)
        for k in range(6):
            v = self.top * k / 5
            gx = left + wide * k / 5
            p.setPen(QPen(T.qc(T.GRID), 1))
            p.drawLine(QPointF(gx, y0 + 4), QPointF(gx, bottom))
            p.setPen(T.qc(T.TEXT_3))
            for ty in (y0 - 12, bottom + 3):
                p.drawText(QRectF(gx - 30, ty, 60, 16), Qt.AlignmentFlag.AlignCenter, tick_pct(v))
        at = lambda v: left + wide * min(1.0, v / self.top)         # noqa: E731
        for head, rows in self.sections:
            if head:
                p.setFont(bold)
                p.setPen(T.qc(T.TEXT))
                p.drawText(QRectF(r.left(), y + 6, r.width(), 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, head)
            y += self.HEAD if head else 6
            p.setFont(f)
            for words, g in rows:
                mid = y + self.ROW / 2
                p.setPen(T.qc(T.TEXT_2))
                p.drawText(QRectF(r.left(), y, label, self.ROW), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                           _elide(fm, words, label))
                self._real(p, at(g.real), mid - 7, at(g.low), at(g.high))
                p.setPen(real)
                p.drawText(QPointF(max(at(g.high), at(g.real) + 5) + 7, mid - 3), pct(g.real))
                self._net(p, at(g.network), mid + 8)
                p.setPen(net)
                p.drawText(QPointF(at(g.network) + 11, mid + 12), pct(g.network))
                tip = (f"{words}\n{g.people:,} people, {g.cases:,} have it\nReally {pct(g.real)} (95% range {pct(g.low)} to {pct(g.high)})\n"
                       f"The network says {pct(g.network)}")
                self._hit.append((QRectF(r.left(), y, r.width(), self.ROW), 0, tip))
                y += self.ROW
        if self.foot:
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(QRectF(r.left(), bottom + 20, r.width(), 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.foot)

    def _real(self, p, x, y, low, high):
        p.setPen(QPen(T.qc(T.TEXT), 2))
        p.drawLine(QPointF(low, y), QPointF(high, y))
        p.setPen(QPen(T.qc(T.PANEL), 1.2))
        p.setBrush(T.qc(T.TEXT))
        p.drawEllipse(QPointF(x, y), 5, 5)

    def _net(self, p, x, y):
        p.setPen(QPen(T.qc(T.PANEL), 1.2))
        p.setBrush(T.qc(T.ACCENT))
        p.drawPolygon(QPolygonF([QPointF(x, y - 6.5), QPointF(x + 6.5, y), QPointF(x, y + 6.5), QPointF(x - 6.5, y)]))


class ColumnsDialog(QDialog):
    """Which node each column of a table is about."""

    def __init__(self, net, table, mapping, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Columns of {table.name}")
        self.resize(620, 560)
        lay = QVBoxLayout(self)
        lay.addWidget(hint("A column is matched to the node with the same name. Choose a node for a column that has another name; "
                           "the choice counts for every data set with that column."))
        self.table = QTableWidget(len(table.header), 2)
        self.table.setHorizontalHeaderLabels(["Column in the file", "Node"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for c in (0, 1):
            self.table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)
        nodes = sorted((n for n in net.nodes.values() if n.kind == CHANCE), key=lambda n: natural_key(n.name))
        self.header, self.boxes, self.before = table.header, [], []
        for i, h in enumerate(table.header):
            it = QTableWidgetItem(h)
            some = [v for v in table.columns[i][1][:6] if str(v).strip()][:4]
            it.setToolTip("Values: " + ", ".join(some))
            self.table.setItem(i, 0, it)
            b = QComboBox()
            b.setMaxVisibleItems(24)
            b.addItem("(not used)", None)
            for n in nodes:
                b.addItem(n.name, (n.id, None))
                if n.n > 2:
                    for s in range(n.n):
                        b.addItem(f"{n.name}: {A.shown_state(n, s)}", (n.id, s))
            now = mapping.get(i)
            at = next((k for k in range(1, b.count()) if now is not None and tuple(b.itemData(k)) == tuple(now)), 0)
            b.setCurrentIndex(at)
            self.table.setCellWidget(i, 1, b)
            self.boxes.append(b)
            self.before.append(at)
        lay.addWidget(self.table, 1)
        lay.addWidget(row(None, button("Cancel", self.reject), button("OK", self.accept, primary=True)))

    def changed(self) -> dict:
        out = {}
        for h, b, was in zip(self.header, self.boxes, self.before):
            if b.currentIndex() != was:
                d = b.currentData()
                out[A._plain(h)] = tuple(d) if d else None
        return out


class KnownDialog(QDialog):
    """What is known about each person when the network is asked."""

    def __init__(self, net, nid, sets, chosen, parent=None, single=False, away=None, no=False):
        super().__init__(parent)
        self.single = single
        self.setWindowTitle("Known about each person")
        self.resize(460, 560)
        lay = QVBoxLayout(self)
        lay.addWidget(hint(f"The network is told these things about each person and asked for {net.nodes[nid].name}. "
                           + ("What is empty in the file stays unknown." if single else "People are put in groups by them.")))
        self.auto = QCheckBox("Everything, except what gives the answer away" if single else
                              f"Let the program choose (up to {MOST} that tell the most)")
        lay.addWidget(self.auto)
        self.no = QCheckBox("An empty cell counts as no, for nodes of the type " + MD.DIAGNOSES)
        self.no.setToolTip("Not for the outcome, and not for signs and laboratory tests: those stay unknown when nobody measured them")
        self.no.setChecked(no)
        self.no.setVisible(single)
        lay.addWidget(self.no)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Filter")
        self.find.textChanged.connect(self._filter)
        lay.addWidget(self.find)
        self.list = QListWidget()
        before = net.ancestors(nid)
        have = {}
        for p in sets:
            for i in p.data:
                if i != nid and i in net.nodes:
                    have[i] = have.get(i, 0) + 1
        for i in sorted(have, key=lambda i: (i not in before, natural_key(net.nodes[i].name))):
            k = have[i]
            it = QListWidgetItem(f"{net.nodes[i].name}  ({k} data set{'s' if k != 1 else ''})")
            it.setData(Qt.ItemDataRole.UserRole, i)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if chosen and i in chosen else Qt.CheckState.Unchecked)
            if single:
                if i in (away or {}):
                    it.setText(f"{it.text()}: gives the answer away")
                    it.setToolTip(away[i])
                    it.setForeground(T.qc(T.TEXT_3))
            elif i not in before:
                it.setToolTip("It does not come before the outcome in the network")
                it.setForeground(T.qc(T.TEXT_3))
            self.list.addItem(it)
        lay.addWidget(self.list, 1)
        self.said = hint("")
        lay.addWidget(self.said)
        self.ok = button("OK", self.accept, primary=True)
        lay.addWidget(row(None, button("Cancel", self.reject), self.ok))
        self.auto.setChecked(not chosen)
        self.auto.toggled.connect(self._show)
        self.list.itemChanged.connect(self._show)
        self._show()

    def _filter(self, text):
        for k in range(self.list.count()):
            it = self.list.item(k)
            it.setHidden(text.strip().lower() not in it.text().lower())

    def ticked(self) -> list:
        return [it.data(Qt.ItemDataRole.UserRole) for it in (self.list.item(k) for k in range(self.list.count()))
                if it.checkState() == Qt.CheckState.Checked]

    def _show(self, _x=None):
        own = not self.auto.isChecked()
        self.list.setEnabled(own)
        self.find.setEnabled(own)
        k = len(self.ticked())
        most = 10 ** 6 if self.single else MOST_PICKED
        self.ok.setEnabled(not own or 0 < k <= most)
        self.said.setText("" if not own else f"{k} ticked." if self.single else f"{k} ticked." + (f" At most {MOST_PICKED}, or the groups become too small." if k > MOST_PICKED
                          else " Data sets without one of them use the others." if k else " Tick at least one."))

    def choice(self):
        return None if self.auto.isChecked() else self.ticked()


OFF = "How far a dot of the calibration graph is from the diagonal, on average over the people, in percentage points"
SLOPE = ("The slope of the regression of what is real on what the network says. 1 is perfect. Below 1 the network is too sure of itself, "
         "above 1 it is not sure enough.")


PAIR_COLUMNS = [("Data set", ""), ("People", ""), ("Pairs", "Every two columns with enough people"),
                ("Fit", f"The odds ratios of the people and of the network are within a factor of {G.CLOSE:g}, or the difference moves hardly anybody"),
                ("Too weak", "They really go together, or avoid each other, more than in the network"),
                ("Too strong", "The network ties them together more than they really are"),
                ("Other way round", "They really go together and the network says they avoid each other, or the reverse")]


class AccuracyDialog(QDialog):
    COLUMNS = ["Data set", "People", "Really have it", "Network says", "Off by", "Ranking", "Groups in range"]
    TIPS = ["", "People with all the values the test needs", "The share that really has the outcome", "The average chance the network gives them",
            "How far the network is from the real share of a group, on average, in percentage points",
            "Take a person who has it and one who does not: how often the network gives the first the higher chance. 50% is a coin toss.",
            "In how many groups the network's answer lies inside the 95% range of the real share. In a very large data set the ranges are so "
            "narrow that a small difference already falls outside."]

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.home = parent if parent is not None else doc
        kept = getattr(self.home, "_accuracy_kept", None)
        if kept is None:
            kept = self.home._accuracy_kept = {"tables": [], "off": set(), "names": {}}
        kept.setdefault("single", True)
        kept.setdefault("pairs", False)         # what goes together; then "single" does not matter
        kept.setdefault("no", False)
        self.kept = kept                # the files stay open until the window of the network closes
        self.sets, self.results, self.factors, self.job, self.asked = {}, {}, None, None, None
        self.setWindowTitle("Test accuracy")
        self.resize(1080, 840)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(row(QLabel("Compare the network with real people. A data set has one row per person and one column per node, "
                                 "with the node's name on top."), HelpButton("test"), None))
        self.b_files = button("Add files…", self.add_files)
        self.b_folder = button("Add a folder…", self.add_folder)
        self.l_columns = link("Columns…", self.columns, "Which node each column of the selected data set is about")
        self.l_remove = link("Remove", self.remove, "Take the selected data set off the list. The file stays where it is.")
        lay.addWidget(row(self.b_files, self.b_folder, None, self.l_columns, self.l_remove))
        self.table = make_table(self.COLUMNS)
        for c, tip in enumerate(self.TIPS):
            if tip:
                self.table.horizontalHeaderItem(c).setToolTip(tip)
        self.table.setMinimumHeight(150)
        self.table.itemSelectionChanged.connect(self._show)
        self.table.itemChanged.connect(self._ticked)
        lay.addWidget(self.table, 3)
        self.mode = QComboBox()
        self.mode.addItem("Person by person", True)
        self.mode.addItem("Groups of similar people", False)
        self.mode.addItem("What goes together", "pairs")
        self.mode.setCurrentIndex(2 if kept["pairs"] else 0 if kept["single"] else 1)
        self.mode.setToolTip("Person by person: everything known about somebody is set, the outcome is left unknown, and the network's "
                             "chance is compared with what is real.\nGroups: people who share up to a few things are compared together.\n"
                             "What goes together: how often every two things are found in the same person, really and in the network.")
        self.mode.activated.connect(self._mode_picked)
        self.many = QComboBox()
        for text, k in ((f"{SOME:,} people each", SOME), ("10,000 people each", 10000), ("everybody", None)):
            self.many.addItem(text, k)
        self.many.setToolTip("Picked at random. Everybody can take long: the network is asked for every single person.")
        self.outcome = QComboBox()
        self.outcome.setMinimumWidth(260)
        self.outcome.setMaxVisibleItems(24)
        self.outcome.activated.connect(self._outcome_picked)
        self.l_known = link("Known about each person: the program chooses", self.known, "Choose what the network is told about each person")
        self.b_run = button("Run the test", self.run, primary=True)
        self.who = QComboBox()
        self.who.setMinimumWidth(200)
        self.who.setMaxVisibleItems(24)
        self.who.setToolTip("Test with everybody, or only with the people who have one value in one column")
        self.who.activated.connect(lambda _i: self._match())
        self.l_outcome = QLabel("Outcome")
        self.about = QComboBox()
        self.about.setMinimumWidth(260)
        self.about.setMaxVisibleItems(24)
        self.about.setToolTip("Show every pair, or only the pairs with one node")
        self.about.activated.connect(lambda _i: self._show())
        self.wrong = QCheckBox("Only what does not fit")
        self.wrong.setChecked(True)
        self.wrong.toggled.connect(lambda _on: self._show())
        lay.addWidget(row(self.l_outcome, self.outcome, QLabel("among"), self.who, None, self.b_run))
        lay.addWidget(row(QLabel("Test"), self.mode, self.many, self.l_known, self.about, self.wrong, None))
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.said = hint("")
        self.b_stop = button("Stop", self.stop)
        self.busy = row(self.bar, self.b_stop)
        lay.addWidget(self.busy)
        lay.addWidget(self.said)
        self.reading = reading("")
        lay.addWidget(self.reading)
        self.chart = AccuracyChart()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setWidget(self.chart)
        lay.addWidget(self.scroll, 4)
        self.pairs = PairChart()
        self.pair_scroll = QScrollArea()
        self.pair_scroll.setWidgetResizable(True)
        self.pair_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.pair_scroll.setWidget(self.pairs)
        lay.addWidget(self.pair_scroll, 5)
        self.persons = PersonChart()
        lay.addWidget(self.persons, 5)
        self.l_copy = link("Copy the picture", lambda: self._picture().copy_image())
        self.b_save = button("Save the results…", self.save)
        lay.addWidget(row(self.l_copy, None, self.b_save, button("Close", self.reject)))
        self._match()

    # ---- the data sets
    def add_files(self):
        st = settings()
        paths, _ = QFileDialog.getOpenFileNames(self, "Add data sets", start_folder("accuracy_dir" if st.value("accuracy_dir", "") else "data_dir"), FILES)
        if paths:
            st.setValue("accuracy_dir", os.path.dirname(paths[0]))
            self.load(paths)

    def add_folder(self):
        st = settings()
        folder = QFileDialog.getExistingDirectory(self, "Add every table in a folder", start_folder("accuracy_dir"))
        if not folder:
            return
        st.setValue("accuracy_dir", folder)
        paths = A.files_in(folder)
        if not paths:
            info(self, "No tables here", "There is no .csv or .xlsx file in this folder.", "Folders inside it are not searched.")
            return
        self.load(paths)

    def load(self, paths):
        have = {os.path.abspath(t.path) for t in self.kept["tables"]}
        paths = [p for p in dict.fromkeys(os.path.abspath(p) for p in paths) if p not in have]
        if not paths or self.job is not None:
            return
        bad = []

        def work(tell, stopped):
            for k, path in enumerate(paths):
                if stopped():
                    raise InterruptedError
                tell(("at", k, len(paths), f"Reading {os.path.basename(path)}"))
                try:
                    tell(("table", A.read(path, stopped)))
                except InterruptedError:
                    raise
                except Exception as e:      # noqa: BLE001 - one unreadable file does not stop the others
                    bad.append(f"{os.path.basename(path)}: {e}")

        def ended(text):
            self._match()
            self.said.setText(text or ("Could not read " + "; ".join(bad) if bad else self.said.text()))
        self._start(work, ended)

    def _mapping(self, t) -> dict:
        out = A.match(self.doc.net, t.header)
        names = self.kept["names"]
        for c, h in enumerate(t.header):
            k = A._plain(h)
            if k in names:
                if names[k] is None or names[k][0] not in self.doc.net.nodes:
                    out.pop(c, None)
                else:
                    for other in [o for o, to in out.items() if to[0] == names[k][0] and (to[1] is None or names[k][1] is None or to[1] == names[k][1])]:
                        out.pop(other)
                    out[c] = names[k]
        return out

    def _match(self):
        """The tables against the network's nodes; the results so far no longer hold."""
        self._who()
        self.sets = {t.path: self._people(t) for t in self.kept["tables"]}
        self.results, self.asked = {}, None
        self._outcomes()
        self._fill()

    def _people(self, t):
        p = A.people(self.doc.net, t, self._mapping(t))
        some = self.who.currentData()
        return A.only(p, t, *some) if some else p

    def _who(self):
        """Everybody, or some of the people. A network that says in its title whom it is about starts with these."""
        tables = self.kept["tables"]
        now = self.who.currentData() if self.who.count() > 1 else A.meant_for(self.doc.net.name, tables)
        self.who.clear()
        self.who.addItem("everybody", None)
        for h, v in A.choices(tables):
            self.who.addItem(f"{h}: {v}", (h, v))
        if now:
            k = next((k for k in range(1, self.who.count()) if A._plain(self.who.itemText(k)) == A._plain(f"{now[0]}: {now[1]}")), 0)
            self.who.setCurrentIndex(k)

    def _outcomes(self):
        net = self.doc.net
        now = self.outcome.currentData()
        can = A.outcomes(net, self.active())
        self.outcome.clear()
        for nid, k, _m in sorted(can, key=lambda x: natural_key(net.nodes[x[0]].name)):
            self.outcome.addItem(f"{net.nodes[nid].name}  ({k} data set{'s' if k != 1 else ''})", nid)
        ids = [x[0] for x in can]
        picked = []
        try:
            picked = self.parent().scene.selected()[0]
        except (AttributeError, IndexError):
            pass
        ends = [i for i in ids if (net.nodes[i].diagnostic_type or "") in (MD.DIAGNOSES, MD.COMPLICATIONS, MD.OUTCOMES)]
        first = next((i for i in [now, *picked, *[i for i in ids if net.nodes[i].target], *ends, *ids] if i in ids), None)
        self.outcome.setCurrentIndex(max(0, self.outcome.findData(first)) if ids else -1)
        if now is not None and self.outcome.currentData() != now:
            self.factors = None
        self._buttons()

    def active(self) -> list:
        return [self.sets[t.path] for t in self.kept["tables"] if t.path in self.sets and t.path not in self.kept["off"]]

    def _ticked(self, it):
        if it.column() != 0:
            return
        path = it.data(Qt.ItemDataRole.UserRole)
        (self.kept["off"].discard if it.checkState() == Qt.CheckState.Checked else self.kept["off"].add)(path)
        self._outcomes()

    def _selected(self):
        r = self.table.currentRow()
        it = self.table.item(r, 0) if r >= 0 else None
        path = it.data(Qt.ItemDataRole.UserRole) if it is not None else None
        return next((t for t in self.kept["tables"] if t.path == path), None)

    def columns(self):
        t = self._selected()
        if t is None:
            return
        dlg = ColumnsDialog(self.doc.net, t, self._mapping(t), self)
        if run_dialog(dlg) and dlg.changed():
            self.kept["names"].update(dlg.changed())
            self._match()

    def remove(self):
        t = self._selected()
        if t is not None:
            self.kept["tables"].remove(t)
            self.results.pop(t.path, None)
            self.sets.pop(t.path, None)
            self._outcomes()
            self._fill()

    # ---- the test
    def _picture(self):
        return self.pairs if self.kept["pairs"] else self.persons if self.kept["single"] else self.chart

    def _mode_picked(self, _i=0):
        mode = self.mode.currentData()
        now = (mode == "pairs", self.kept["single"] if mode == "pairs" else mode)
        if now != (self.kept["pairs"], self.kept["single"]):
            self.kept["pairs"], self.kept["single"] = now
            self.results, self.asked, self.factors = {}, None, None
            self._fill()

    def _away(self) -> dict:
        nid, out = self.outcome.currentData(), {}
        for p in self.active():
            if nid in p.data:
                out.update(P.giveaways(self.doc.net, p, nid, A.positive(self.doc.net.nodes[nid])))
        return out

    def _outcome_picked(self, _i):
        self.factors = None
        self._buttons()

    def known(self):
        nid = self.outcome.currentData()
        if nid is None:
            return
        single = self.kept["single"]
        dlg = KnownDialog(self.doc.net, nid, self.active(), self.factors, self, single, self._away() if single else None, self.kept["no"])
        if run_dialog(dlg):
            self.kept["no"] = dlg.no.isChecked()
            self.factors = dlg.choice()
            self._buttons()

    def _run_pairs(self):
        sets = [p for p in self.active() if p.n]
        if not sets or self.job is not None:
            return
        net = self.doc.net.copy()
        self.results, self.asked = {}, None
        self._fill()

        def work(tell, stopped):
            tell(("at", 0, 1, "Drawing people from the network"))
            drawn = G.Drawn(net, {i for p in sets for i in p.data})

            def progress(done, of):
                tell(("at", done / of, 1, f"Drawing people from the network: {done:,} of {of:,}"))
                return not stopped()
            drawn.counts(progress=progress)
            for k, p in enumerate(sets):
                tell(("at", k, len(sets), p.name))
                if stopped():
                    raise InterruptedError
                tell(("test", p.path, G.compare(net, p, drawn)))

        def ended(text):
            self.said.setText(text)
            together = G.pooled(list(self.results.values()))
            if together is not None:
                self.results[ALL] = together
            self._fill()
            if together is not None:
                self.table.setCurrentCell(0, 0)
        self._start(work, ended)

    def run(self):
        if self.kept["pairs"]:
            self._run_pairs()
            return
        nid = self.outcome.currentData()
        sets = [p for p in self.active() if nid in p.data and p.n]
        if nid is None or not sets or self.job is not None:
            return
        net = self.doc.net.copy()                   # the test goes on with this network, whatever is changed meanwhile
        allowed = self.factors
        self.results, self.asked = {}, nid
        self._fill()
        if self.kept["single"]:
            self._run_people(net, nid, sets, allowed)
            return

        def work(tell, stopped):
            ask = A.Asker(net)
            for k, p in enumerate(sets):
                def progress(j, of, k=k, p=p):
                    tell(("at", k + j / max(1, of), len(sets), f"{p.name}: group {j + 1} of {of}"))
                    return not stopped()
                tell(("at", k, len(sets), p.name))
                if stopped():
                    raise InterruptedError
                tell(("test", p.path, A.test(net, p, nid, ask=ask, most=MOST if allowed is None else MOST_PICKED, allowed=allowed,
                                             progress=progress)))

        def ended(text):
            self.said.setText(text)
            self._show()
        self._start(work, ended)

    def _run_people(self, net, nid, sets, allowed):
        most = self.many.currentData()
        no = [i for i, n in net.nodes.items() if self.kept["no"] and n.n == 2 and (n.diagnostic_type or "") in (MD.DIAGNOSES, MD.COMPLICATIONS)]

        def work(tell, stopped):
            crowd = P.Crowd(net, nid)
            for k, p in enumerate(sets):
                def progress(done, of, k=k, p=p):
                    tell(("at", k + done / max(1, of), len(sets), f"{p.name}: person {done:,} of {of:,}"))
                    return not stopped()
                tell(("at", k, len(sets), p.name))
                if stopped():
                    raise InterruptedError
                tell(("test", p.path, P.test_people(net, p, nid, crowd=crowd, most=most, allowed=allowed,
                                                    assume_no=[i for i in no if i in p.data], progress=progress)))

        def ended(text):
            self.said.setText(text)
            together = P.pooled(list(self.results.values()))
            if together is not None:
                self.results[ALL] = together
            self._fill()
            if together is not None:
                self.table.setCurrentCell(0, 0)
        self._start(work, ended)

    def _start(self, work, ended):
        self.job = Job(work, self)
        self.job.step.connect(self._step)
        self.job.ended.connect(lambda text: self._finish(text, ended))
        self.bar.setRange(0, 0)
        self._buttons()
        self.job.start()

    def _step(self, x):
        if x[0] == "at":
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(1000 * x[1] / max(1, x[2])))
            self.said.setText(x[3])
        elif x[0] == "table":
            self.kept["tables"].append(x[1])
        elif x[0] == "test":
            self.results[x[1]] = x[2]
            self._fill()

    def _finish(self, text, ended):
        job, self.job = self.job, None
        if job is not None:
            job.wait()
        self.said.setText("")
        ended(text)
        self._buttons()

    def stop(self):
        if self.job is not None:
            self.job.stop()
            self.said.setText("Stopping…")

    def done(self, r):
        if self.job is not None:
            self.job.ended.disconnect()
            self.job.step.disconnect()
            self.job.stop()
            self.job.wait()
            self.job = None
        super().done(r)

    # ---- showing it
    def _buttons(self):
        busy = self.job is not None
        pairs = self.kept["pairs"]
        ready = self.outcome.currentData() is not None if not pairs else any(p.n for p in self.active())
        for w in (self.l_outcome, self.outcome, self.l_known):
            w.setVisible(not pairs)
        for w in (self.about, self.wrong):
            w.setVisible(pairs and bool(self.results))
        for w in (self.b_files, self.b_folder, self.outcome, self.who, self.mode, self.many):
            w.setEnabled(not busy)
        self.table.setEnabled(True)
        self.b_run.setEnabled(not busy and ready)
        self.l_known.setEnabled(not busy and ready)
        one = not busy and self._selected() is not None
        self.l_columns.setEnabled(one)
        self.l_remove.setEnabled(one)
        self.busy.setVisible(busy)
        shown = bool(self.results)
        self.b_save.setEnabled(shown and not busy)
        single = self.kept["single"]
        self.many.setVisible(single and not pairs)
        self.l_copy.setEnabled(bool(self.pairs.rows) if pairs else self.persons.test is not None if single else bool(self.chart.sections))
        names = [self.doc.net.nodes[i].name for i in self.factors or () if i in self.doc.net.nodes]
        self.l_known.setText("Known about each person: " + (", ".join(names) if 0 < len(names) <= 3 else f"{len(names)} things you chose" if names
                                                            else "everything in the file" if single else "the program chooses"))

    def _fill(self):
        t = self.table
        at = self._selected()
        t.blockSignals(True)
        t.setRowCount(0)
        single, pairs = self.kept["single"], self.kept["pairs"]
        for c, (words, tip) in enumerate(zip(self.COLUMNS, self.TIPS)):
            if c == 6 and single:
                words, tip = "Slope", SLOPE
            elif c == 4 and single:
                tip = OFF
            if pairs:
                words, tip = PAIR_COLUMNS[c]
            t.horizontalHeaderItem(c).setText(words)
            t.horizontalHeaderItem(c).setToolTip(tip)
        points = lambda x: "–" if x != x else f"{100 * x:.1f}"        # noqa: E731
        for k, tab in enumerate(self.kept["tables"]):
            p = self.sets.get(tab.path)
            if p is None:
                p = self.sets[tab.path] = self._people(tab)
            res = self.results.get(tab.path)
            t.insertRow(k)
            it = cell(tab.name, data=tab.path, tip=tab.path)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Unchecked if tab.path in self.kept["off"] else Qt.CheckState.Checked)
            t.setItem(k, 0, it)
            if res is None:
                cells = [f"{p.n:,}", "nobody of this kind" if not p.n else f"{len(p.matched)} columns match" if p.matched else "no column matches", "", "", "", ""]
            elif pairs:
                cells = self._pair_cells(res)
            elif res.problem:
                cells = [f"{res.people:,}" if res.people else "", res.problem, "", "", "", ""]
            else:
                cells = [f"{res.people:,}", pct(res.real), pct(res.network), points(res.miss) + (" points" if res.miss == res.miss else ""),
                         "–" if res.ranking != res.ranking else f"{100 * res.ranking:.0f}%",
                         ("–" if res.line is None else f"{res.line.slope:.2f}") if single else
                         f"{sum(g.inside for g in res.compared)} of {len(res.compared)}"]
            plain = res is None or bool(res.problem)
            for c, text in enumerate(cells, 1):
                t.setItem(k, c, cell(text, c != 2 or not plain, tip=text if len(text) > 24 else "", color=T.TEXT_2 if plain else None))
            if plain:                               # a sentence runs on over the empty cells instead of widening its column
                t.setSpan(k, 2, 1, 5)
        keep = next((k for k, tab in enumerate(self.kept["tables"]) if at is not None and tab.path == at.path), 0 if self.kept["tables"] else -1)
        if keep >= 0 and (self.results.get(self.kept["tables"][keep].path) is None and len(self.results) == 1):
            path = next(iter(self.results))         # the first answer is shown as soon as it is there
            keep = next((k for k, tab in enumerate(self.kept["tables"]) if tab.path == path), keep)
        together = self.results.get(ALL)
        if together is not None:
            t.insertRow(0)
            cells = [together.name, *self._pair_cells(together)] if pairs else [together.name, f"{together.people:,}", pct(together.real), pct(together.network), points(together.miss) + " points",
                     "–" if together.ranking != together.ranking else f"{100 * together.ranking:.0f}%",
                     "–" if together.line is None else f"{together.line.slope:.2f}"]
            for c, text in enumerate(cells):
                it = cell(text, c > 0, data=ALL if c == 0 else None)
                f = it.font()
                f.setBold(True)
                it.setFont(f)
                t.setItem(0, c, it)
            keep += keep >= 0
        if keep >= 0:
            t.setCurrentCell(keep, 0)
        t.blockSignals(False)
        self._show()

    @staticmethod
    def _pair_cells(res) -> list:
        if res.problem:
            return [f"{res.people:,}", res.problem, "", "", "", ""]
        return [f"{res.people:,}", f"{len(res.pairs):,}", *(f"{res.count(v):,}" for v in (G.FITS, G.WEAK, G.STRONG, G.OPPOSITE))]

    def _abouts(self, net, res):
        """The nodes one can look at, the ones with the largest differences first."""
        at, far = self.about.currentData(), {}
        for x in res.pairs if res is not None else ():
            for i in (x.a, x.b):
                far[i] = far.get(i, 0.0) + (abs(x.gap) if x.verdict not in (G.FITS, G.UNSURE) else 0.0)
        self.about.clear()
        self.about.addItem("Every pair", None)
        for i in sorted(far, key=lambda i: (-far[i], net.nodes[i].name.lower())):
            self.about.addItem("Pairs with " + net.nodes[i].name, i)
        self.about.setCurrentIndex(max(0, self.about.findData(at)))

    def _show_pairs(self, net, res):
        good = res is not None and not res.problem and all(i in net.nodes for x in res.pairs for i in (x.a, x.b))
        self._abouts(net, res if good else None)
        shown, one = [], self.about.currentData()
        if good:
            shown = [x for x in res.pairs if (one is None or one in (x.a, x.b))
                     and (not self.wrong.isChecked() or x.verdict not in (G.FITS, G.UNSURE))]
        title = f"What goes together{' with ' + net.nodes[one].name if one else ''}, {res.name}" if good else ""
        self.pairs.set_pairs(net, title, shown)
        self.pair_scroll.setVisible(bool(shown))
        if good:
            fit, of = res.count(G.FITS), len(res.pairs)
            out = [f"<b>{fit:,} of {of:,} pairs go together in the network as they do in real people.</b>",
                   "The largest differences come first." if shown else "Nothing to show here."]
            loose = sum(x.verdict == G.WEAK and not x.linked and 1 / 1.1 < x.net_ratio < 1.1 for x in res.pairs)
            if loose:
                out.append(f"{loose:,} go together really while the network treats them as having nothing to do with each other: "
                           "then their effects can be counted twice.")
            small = [f"{words}: {', '.join(net.nodes[i].name for i in left if i in net.nodes)}." for words, left in (
                ("Left out, no frequency in the network", res.skipped), ("Left out, only asked of some people", res.partial)) if left]
            if res.same:
                small.append("Everybody here, also in the network: " + A.group_words(net, tuple(res.same.items())) + ".")
            self.reading.setText(" ".join(out) + (f" <span style='color:{T.TEXT_2}'>{' '.join(small)}</span>" if small else ""))
        return good

    def _show(self):
        net = self.doc.net
        tab = self._selected()
        single = self.kept["single"]
        first = self.table.item(self.table.currentRow(), 0) if self.table.currentRow() >= 0 else None
        together = first is not None and first.data(Qt.ItemDataRole.UserRole) == ALL
        res = self.results.get(ALL if together else tab.path if tab is not None else None)
        if self.kept["pairs"]:
            good, single = self._show_pairs(net, res), False
        else:
            self.pairs.set_pairs(net, "", [])
            self.pair_scroll.setVisible(False)
            good = res is not None and not res.problem and all(i in net.nodes for i in [res.nid, *(res.used if single else res.factors)])
        plain = good and not self.kept["pairs"]
        self.chart.set_test(net, res if plain and not single else None)
        self.scroll.setVisible(bool(self.chart.sections))
        self.persons.set_test(net, res if plain and single else None)
        self.persons.setVisible(self.persons.test is not None)
        if good and not plain:
            pass
        elif good:
            self.reading.setText(self._person_words(res) if single else self._words(res))
        elif res is not None:
            self.reading.setText(res.problem)
        elif tab is None:
            self.reading.setText("Add one or more data sets to begin. The values are the node's states, such as yes and no; an empty cell is not known.")
        else:
            p = self.sets[tab.path]
            odd = "; ".join(f"{h} ({', '.join(map(str, v))})" for h, v in list(p.unread.items())[:4])
            self.reading.setText((f"{len(p.matched)} of the {len(tab.header)} columns are nodes of this network." if p.matched else
                                  "No column has the name of a node of this network. Click “Columns…” to say what they are.")
                                 + (f" Some values are not states of their node: {odd}." if odd else ""))
        self.reading.setVisible(True)
        self._buttons()

    def _words(self, t) -> str:
        net = self.doc.net
        out = []
        if t.miss == t.miss:
            start = "In a group of similar people the network" if t.factors else "The network"
            out.append(f"<b>{start} is off by {100 * t.miss:.1f} points on average.</b>"
                       + (f" Giving everybody the average of this data set would be off by {100 * t.miss_same:.1f}." if t.factors else ""))
        else:
            out.append(f"<b>There are too few people to compare groups</b> (that takes {A.MIN_GROUP} people in a group).")
        if t.ranking == t.ranking and t.factors:
            out.append(f"Of one person who has it and one who does not, it gives the first the higher chance {100 * t.ranking:.0f} times in 100 "
                       "(50 is a coin toss).")
        names = [net.nodes[i].name for i in t.factors]
        out.append("Known about each person: " + (", ".join(names) if names else "nothing that differs between them") + "."
                   + (f" Everybody here: {A.group_words(net, t.same)}." if t.same and A.group_words(net, t.same) != "none of these" else ""))
        small = []
        if t.left_out:
            small.append(f"{t.left_out:,} people are left out because a value is missing or their group is tiny.")
        if t.weighted:
            small.append("The survey's own weights are used.")
        if t.fewest_draws is not None and t.fewest_draws < 400:
            small.append("Some of the network's answers are rough estimates here.")
        return " ".join(out) + (f" <span style='color:{T.TEXT_2}'>{' '.join(small)}</span>" if small else "")

    def _person_words(self, t) -> str:
        net, out = self.doc.net, []
        high = [b for b in t.counted if b.low >= 0.5] or t.counted[-1:]
        if high:
            b = high[-1]
            out.append(f"<b>Of the {b.people:,} people given {100 * b.low:.0f} to {100 * b.high:.0f}%, {pct(b.real)} really have it.</b>")
        if t.line is not None:
            lo, hi = t.line.slope_range
            out.append("The network is too sure of itself: high chances are too high, low ones too low." if hi < 1 else
                       "The network is not sure enough: high chances are too low, low ones too high." if lo > 1 else
                       "The chances are neither too sure nor too careful, as far as these people can tell.")
        if t.brier_same > 0:
            out.append(f"Squared error {t.brier:.3f}; giving everybody the average scores {t.brier_same:.3f}" +
                       (" (lower is better)." if t.brier < t.brier_same else ", which is better."))
        small = [f"About {t.known:.0f} things are known about each person."]
        if t.left_out and self.factors is None:
            names = [net.nodes[i].name for i in t.left_out if i in net.nodes]
            small.append("Not used, because they give the answer away: " + ", ".join(names) + ".")
        if t.people < t.of:
            small.append(f"{t.people:,} of {t.of:,} people, picked at random." if not t.impossible else f"{t.people:,} of {t.of:,} people.")
        if t.impossible:
            small.append(f"For {t.impossible:,} the network has no answer: it calls what is known about them impossible.")
        if t.weighted:
            small.append("The survey's own weights are used.")
        return " ".join(out) + f" <span style='color:{T.TEXT_2}'>{' '.join(small)}</span>"

    def save(self):
        tests = [self.results[k] for k in [ALL, *(t.path for t in self.kept["tables"])] if k in self.results]
        pairs = self.kept["pairs"]
        if not tests or not pairs and self.asked not in self.doc.net.nodes:
            return
        st = settings()
        name = f"Accuracy - {'what goes together' if pairs else self.doc.net.nodes[self.asked].name}.xlsx".replace("/", "-").replace(":", "-")
        path, _ = QFileDialog.getSaveFileName(self, "Save the results", os.path.join(start_folder("export_dir"), name), "Excel (*.xlsx)")
        if not path:
            return
        from ..io.tabular import write_xlsx
        if pairs:
            one, two = G.rows(self.doc.net, tests)
            sheets = [{"name": "Data sets", "rows": one, "widths": [44] + [14] * 7 + [70]},
                      {"name": "Pairs", "rows": two, "widths": [44, 34, 34, 12, 22] + [14] * 8 + [26] + [14] * 4}]
        elif self.kept["single"]:
            one, two, three = P.person_rows(self.doc.net, tests)
            sheets = [{"name": "Data sets", "rows": one, "widths": [44, 28] + [14] * 15 + [40]},
                      {"name": "Calibration", "rows": two, "widths": [44, 28] + [14] * 9},
                      {"name": "Columns used", "rows": three, "widths": [44, 40, 10, 60]}]
        else:
            one, two = A.report_rows(self.doc.net, tests)
            sheets = [{"name": "Data sets", "rows": one, "widths": [44, 28] + [14] * 9 + [50, 30, 12, 12, 40]},
                              {"name": "Groups", "rows": two, "widths": [44, 28, 70] + [14] * 7}]
        try:
            write_xlsx(path, sheets)
        except OSError as e:
            info(self, "Could not save the results", str(e))
            return
        self.said.setText(f"Saved {os.path.basename(path)}.")
