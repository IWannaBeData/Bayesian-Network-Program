"""The Inspector: everything about the selected node, arrow, submodel, or the network itself."""
from __future__ import annotations

import html

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton, QRadioButton, QScrollArea,
                               QTabWidget, QVBoxLayout, QWidget)

from ..core import analysis as A
from ..core import definitions as D
from ..core import flow as F
from ..core import ranking as RK
from ..core import review as R
from ..core import timesteps as TS
from ..core.model import CHANCE, DECISION, STATUSES, UTILITY, ModelError
from . import theme as T
from .charts import DistributionChart, pct
from . import charts as CH
from .document import settings
from .knowledge import BasisRow, PatientValues, StandingNote, TypePicker, ValueRow, risk_words
from .definition import DefinitionEditor, StatesEditor
from .motion import quiet_states
from .infotabs import FiguresTab, NotesTab, SourcesTab, TextBox
from .onepaper import LinkRows, NodeNumber, select_paper
from .relation import RelationTab
from .response import ResponsePanel
from .widgets import (ColorButton, FlowLayout, Fold, bus, clear_layout, discard, HelpButton, NumberEdit, button, fmt, heading, hint, line, link, reading, row,
                      run_dialog, tool)

KIND_NAMES = {CHANCE: "Chance node", DECISION: "Decision node", UTILITY: "Utility node"}


def scrolled(widget: QWidget) -> QScrollArea:
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setWidget(widget)            # (in a very narrow panel it scrolls sideways too)
    return sa


def soft_evidence_dialog(doc, nid: str, parent=None) -> bool:
    """Ask for uncertain evidence on a node. Returns True when set."""
    n = doc.net.nodes[nid]
    dlg = QDialog(parent)
    dlg.setWindowTitle(f"Uncertain evidence: {n.name}")
    lay = QVBoxLayout(dlg)
    lay.addWidget(row(QLabel("Weight of each state"), HelpButton("soft"), None))
    lay.addWidget(hint("80 and 20: four times more likely under the first."))
    form = QFormLayout()
    cur = doc.net.evidence.get(nid, {})
    like = cur.get("likelihood") if cur.get("kind") == "soft" else None
    edits = []
    for i, s in enumerate(n.states):
        e = NumberEdit(False, width=90)
        e.set_value(like[i] * 100 if like else 100.0 / n.n, 3)
        form.addRow(s.label or s.name, e)
        edits.append(e)
    lay.addLayout(form)
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    lay.addWidget(bb)
    if run_dialog(dlg) != QDialog.DialogCode.Accepted:
        return False
    vals = []
    for e in edits:
        e._commit()
        vals.append(max(0.0, e.value() or 0.0))
    if sum(vals) <= 0:
        doc.message.emit("Uncertain evidence needs at least one weight above zero.")
        return False
    top = max(vals)
    doc.set_evidence(nid, "soft", [v / top for v in vals])
    return True


class StateButtons(QWidget):
    """One button per state, and one for "not known": the plainest way to say what is the case."""

    MANY = 8            # with more states than this, a drop-down list instead

    def __init__(self, page):
        super().__init__()
        self.page = page
        self._shape = None
        self.buttons = []           # (button, state name or None)
        self.combo = None
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 2)
        self.lay.setSpacing(4)
        self.refresh()

    def _pick(self, state):
        page = self.page
        if state is None:
            if page.nid in page.doc.net.evidence:
                page.doc.set_evidence(page.nid, None)
        else:
            page.doc.set_evidence(page.nid, "hard", state)
        self.refresh()

    def _build(self, n):
        clear_layout(self.lay)
        self.buttons, self.combo = [], None
        none = "Unknown" if n.kind == CHANCE else "Not chosen"
        if any((s.label or s.name).strip().lower() == none.lower() for s in n.states):
            none = "Nothing entered"
        items = [(s.label or s.name, s.name) for s in n.states] + [(none, None)]
        if n.n > self.MANY:
            self.combo = QComboBox()
            for text, state in items[-1:] + items[:-1]:
                self.combo.addItem(text, state)
            self.combo.activated.connect(lambda i: self._pick(self.combo.itemData(i)))
            self.lay.addWidget(self.combo)
        else:
            box = QWidget()
            fl = FlowLayout(box, 5)
            for text, state in items:
                b = QPushButton(text.replace("&", "&&"))
                b.setCheckable(True)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setToolTip(f"{n.name} is {text}" if state is not None else "Take back what you entered here")
                b.clicked.connect(lambda _on=False, st=state: self._pick(st))
                fl.addWidget(b)
                self.buttons.append((b, state))
            self.lay.addWidget(box)
        self.note = hint("")
        self.lay.addWidget(self.note)

    def refresh(self):
        n = self.page.node
        if n is None:
            return
        shape = (n.kind, tuple((s.name, s.label) for s in n.states))
        if shape != self._shape:
            self._shape = shape
            self._build(n)
        ev = self.page.doc.net.evidence.get(self.page.nid) or {}
        kind = ev.get("kind", "hard") if ev else ""
        state = ev.get("state") if kind in ("hard", "do") else None
        color = T.INTERVENE if kind == "do" else T.EVIDENCE
        for b, st in self.buttons:
            on = (st == state) if kind != "soft" else False
            b.setChecked(on)
            b.setStyleSheet(f"QPushButton {{ background: {color}; color: {T.ON_ACCENT}; border: 1px solid {color}; font-weight: 600; }}"
                            if on and st is not None else "")
        if self.combo is not None:
            self.combo.setCurrentIndex(max(0, self.combo.findData(state)) if kind != "soft" else -1)
        text = ""
        if kind == "do":
            text = "Set from outside: its causes stay put."
        elif kind == "soft":
            total = sum(ev.get("likelihood") or []) or 1
            text = "Not certain: " + " / ".join(fmt(v * 100 / total, 3) for v in ev.get("likelihood") or [])
        self.note.setText(text)
        self.note.setVisible(bool(text))


# ------------------------------------------------------------------ node page

class NodePage(QWidget):
    def __init__(self, insp, nid: str):
        super().__init__()
        self.insp = insp
        self.doc = insp.doc
        self.nid = nid
        n = self.node
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QWidget()
        hl = QVBoxLayout(head)
        hl.setContentsMargins(12, 10, 12, 8)
        hl.setSpacing(5)
        self.name = QLineEdit(n.name)
        self.name.setProperty("role", "title")
        self.name.setToolTip("The node's name. Click to rename.")
        self.name.editingFinished.connect(self._rename)
        hl.addWidget(self.name)
        self.ident = QLineEdit(n.id)
        self.ident.setFont(T.font(8.5, mono=True))
        self.ident.setFixedWidth(170)
        self.ident.setToolTip("The identifier used in formulas, the console and exported code.\nLetters, digits and underscores.")
        self.ident.editingFinished.connect(self._reident)
        kind = QLabel("" if n.kind == CHANCE else KIND_NAMES[n.kind])
        kind.setProperty("role", "hint")
        self.kind_of_thing = None
        if n.kind == CHANCE:
            self.kind_of_thing = TypePicker(self.doc, lambda: self.doc.net.nodes.get(self.nid))
            self.kind_of_thing.setMinimumWidth(120)
        hl.addWidget(row(self.kind_of_thing or kind, None, spacing=5))
        lay.addWidget(head)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        lay.addWidget(self.tabs, 1)

        # numbers tab
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(12, 8, 12, 12)
        bl.setSpacing(6)
        self.chart = None
        self.util_label = None
        if n.kind != UTILITY:
            bl.addWidget(heading("Evidence" if n.kind == CHANCE else "Choice", "evidence",
                                 extra=[link("More…", self._more_evidence, "Uncertain evidence, or setting it from outside "
                                             "(an intervention)")] if n.kind == CHANCE else None))
            self.known = StateButtons(self)
            bl.addWidget(self.known)
            self.value = ValueRow(self.doc, nid)
            bl.addWidget(self.value)
            self.chart = DistributionChart()
            self.chart.clicked.connect(lambda i: self.doc.toggle_evidence(self.nid, i))
            bl.addWidget(self.chart)
            self.stands = StandingNote(self.doc, nid, self.insp.select_node.emit, self.insp.select_arc.emit, self._enter_number)
            bl.addWidget(self.stands)
            self.patient_fold = self._fold("inputs", "Type the values it depends on",
                                           True, self._patient_summary, "values")
            self.patient = PatientValues(self.doc, nid)
            self.patient_fold.add(self.patient)
            bl.addWidget(self.patient_fold)
            self.still = hint("")
            self.still_fix = link("Fix this…", self._fix_still)
            self.still_row = row(self.still, self.still_fix, spacing=6)
            self.still_row.layout().setStretch(0, 1)
            self.still_row.hide()
            self._still = None
            bl.addWidget(self.still_row)
            self.util_label = reading("")
            self.util_label.hide()
            bl.addWidget(self.util_label)
            if n.kind == CHANCE:
                self.number = NodeNumber(self.doc, nid, self._new_paper, lambda: self.tabs.setCurrentWidget(self.sources))
                self.defn = self.number.defn
                bl.addWidget(line())
                bl.addWidget(self.number)
        else:
            self.states = None
            self.known = self.value = self.stands = self.patient = self.patient_fold = None
            self.still_row = None
            self.change_fold = None
            self.util_label = reading("")
            bl.addWidget(self.util_label)
        if n.kind != CHANCE:
            self.number = self.about = None
            self.defn = DefinitionEditor(self.doc, nid)
            bl.addWidget(self.defn)
        else:
            self.about_fold = self._fold("about", "In words", False, lambda: self.about.text(), None)
            self.about = reading("")
            self.about.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.about_fold.add(self.about)
            bl.addWidget(self.about_fold)
        self.up_fold = self._fold("up", "What changes it", True, lambda: self._links_summary(True), "arrow")
        self.up = LinkRows(self.doc, nid, True, insp.show_arc)
        self.up_fold.add(self.up)
        self.down_fold = self._fold("down", "What it changes", True, lambda: self._links_summary(False), "arrow")
        self.down = LinkRows(self.doc, nid, False, insp.show_arc)
        self.down_fold.add(self.down)
        bl.addWidget(self.up_fold)
        bl.addWidget(self.down_fold)
        if n.kind != UTILITY:
            # what the findings changed: asked for, not always in view
            self.change_fold = self._fold("change", "Before and after", False, self._change_summary, "evidence")
            self.change_text = reading("")
            self.change_text.setTextFormat(Qt.TextFormat.RichText)
            self.change_fold.add(self.change_text)
            bl.addWidget(self.change_fold)
        self.graph_fold = self._fold("graph", "Graph", False, lambda: "how each cause moves it", "response")
        self.response = ResponsePanel(self.doc, nid)
        self.graph_fold.add(self.response)
        bl.addWidget(self.graph_fold)
        bl.addStretch(1)
        self.tabs.addTab(scrolled(body), "Numbers")

        resolver = lambda: self.doc.net.nodes.get(self.nid)
        self.sources = SourcesTab(self.doc, resolver, node_id=nid, open_arc=insp.show_arc)
        self.figures = FiguresTab(self.doc, resolver)
        self.notes = NotesTab(self.doc, resolver, node_fields=True)
        self.tabs.addTab(self.sources, "Papers")

        # what is set once: states, order of the parents, where the number stands, the identifier
        setup = QWidget()
        sl = QVBoxLayout(setup)
        sl.setContentsMargins(12, 8, 12, 12)
        sl.setSpacing(6)
        if n.kind != UTILITY:
            fo = self._fold("states", "States", True,
                            lambda: ", ".join(s.label or s.name for s in self.node.states) if self.node else "", "node")
            self.states = StatesEditor(self.doc, nid)
            fo.add(self.states)
            sl.addWidget(fo)
        self.parents_head = self._fold("parents", "Parents", False, self._parents_summary, "arrow")
        sl.addWidget(self.parents_head)
        self.parents = QListWidget()
        self.parents.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.parents.itemDoubleClicked.connect(lambda it: self.insp.select_node.emit(it.data(Qt.ItemDataRole.UserRole)))
        self.parents.setToolTip("Double-click to go to a parent")
        self.parents_tools = row(tool("up", "Move up (changes the order of the table's columns)", lambda: self._move_parent(-1), size=15),
                                 tool("down", "Move down", lambda: self._move_parent(1), size=15), None,
                                 link("Open the arrow", self._open_parent_arrow,
                                      "Sources, notes and settings of the arrow from the selected parent"),
                                 link("Go to parent", self._goto_parent), spacing=2)
        self.parents_head.add(self.parents)
        self.parents_head.add(self.parents_tools)
        self.basis = BasisRow(self.doc, nid)
        sl.addWidget(self.basis)
        sl.addWidget(row(QLabel("Identifier"), self.ident, HelpButton("code"), None, spacing=5))
        sl.addStretch(1)

        # look tab
        look = QWidget()
        fl = QFormLayout(look)
        fl.setContentsMargins(12, 12, 12, 12)
        fl.setVerticalSpacing(9)
        self.display = QComboBox()
        for label, v in (("Default", ""), ("Bars", "bars"), ("Pie", "pie"), ("Name only", "name")):
            self.display.addItem(label, v)
        self.display.activated.connect(lambda _i: self._look("display", self.display.currentData()))
        fl.addRow(row(QLabel("Show as"), HelpButton("display"), None, spacing=3), self.display)
        self.color = ColorButton()
        self.color.changed.connect(lambda c: self._look("color", c))
        fl.addRow("Color", self.color)
        self.width = QDoubleSpinBox()
        self.width.setRange(0, 600)
        self.width.setSingleStep(10)
        self.width.setSpecialValueText("Automatic")
        self.width.setSuffix(" px")
        self.width.editingFinished.connect(lambda: self._look("w", self.width.value()))
        fl.addRow("Width", self.width)
        self.target = QCheckBox("Target")
        self.target.toggled.connect(lambda on: self._look("target", on))
        self.watch = QCheckBox("Watch")
        self.watch.toggled.connect(lambda on: self._look("watch", on))
        fl.addRow(row(self.target, HelpButton("target"), None, spacing=3))
        fl.addRow(self.watch)
        self.more = more_tabs(self.tabs, [(self.figures, "Figures"), (self.notes, "Notes"), (scrolled(setup), "Setup"), (look, "Look")])
        self.refresh_all()

    @property
    def node(self):
        return self.doc.net.nodes.get(self.nid)

    def _new_paper(self):
        """Write down a new paper for this node's own number, and use it."""
        add_and_use(self.doc, ("node", self.nid), self.sources, self)

    def _links_summary(self, up: bool) -> str:
        i = 1 if up else 0
        net = self.doc.net
        return ", ".join(net.nodes[a.key[1 - i]].name for a in net.arcs_of(self.nid) if a.key[i] == self.nid and not a.maybe)

    def _enter_number(self):
        """Open the numbers and put the cursor in the first box that takes one."""
        self.tabs.setCurrentIndex(0)
        QTimer.singleShot(0, self._to_numbers)

    def _to_numbers(self):
        area = self.tabs.widget(0)
        if self.number is not None and self.number.edit is not None and not self.number.other.is_open():
            area.ensureWidgetVisible(self.number, 0, 60)
            self.number.edit.setFocus()
            return
        area.ensureWidgetVisible(self.defn, 0, 60)
        view = self.defn.table
        if view is not None:
            view.setFocus()
            view.setCurrentIndex(view.model().index(0, max(0, view.model().columnCount() - self.node.n)))
        else:
            box = next((e for e in self.defn.findChildren(QLineEdit) if e.isVisible()), None)
            if box is not None:
                box.setFocus()

    def _patient_summary(self) -> str:
        n = self.node
        m = self.doc.marginal(self.nid) if n is not None else None
        if m is None or not len(m) or m[0] != m[0]:
            return ""
        s = n.states[0]
        return f"{s.label or s.name}: {risk_words(float(m[0]))}"

    def _refresh_knowledge(self):
        if self.stands is None:
            return
        self.value.refresh()
        self.stands.refresh()
        if self.about is not None:
            text = " ".join((self.node.description or "").split()) if self.node is not None else ""
            self.about.setText(text)
            self.about_fold.setVisible(bool(text))
            self.about_fold.refresh_summary()
        fits = PatientValues.fits(self.doc.net, self.node)
        self.patient_fold.setVisible(fits)
        if fits:
            self.patient.refresh()
            self.patient_fold.refresh_summary()

    # ---- parts that open when asked for
    def _fold(self, key: str, title: str, open_: bool, summary, topic=None) -> Fold:
        """A part of the page that is one line until it is clicked. Whether it is open is remembered for
        every node, so the page keeps the shape the user gave it."""
        st = settings()
        was = st.value(f"inspector_open/{key}", None)
        if was is not None:
            open_ = str(was).lower() in ("1", "true")
        fo = Fold(title, open_, topic=topic, summary=summary)
        fo.body.setContentsMargins(0, 0, 0, 4)
        fo.toggled.connect(lambda on, k=key: settings().setValue(f"inspector_open/{k}", "1" if on else "0"))
        if not hasattr(self, "folds"):
            self.folds = {}
        self.folds[key] = fo
        return fo

    def _parents_summary(self) -> str:
        n = self.node
        if n is None:
            return ""
        net = self.doc.net
        return ", ".join(net.nodes[p].name for p in n.parents if p in net.nodes)

    def _change_rows(self):
        n = self.node
        marg = self.doc.marginal(self.nid)
        base = self.doc.baseline(self.nid)
        if n is None or marg is None or base is None or len(marg) != n.n or len(base) != n.n:
            return []
        return [(s.label or s.name, float(base[i]), float(marg[i])) for i, s in enumerate(n.states)]

    def _change_summary(self) -> str:
        rows = self._change_rows()
        if not rows:
            return ""
        # of two states that move alike, the one that says "yes"
        quiet = {n.label or n.name for n in (self.node.states[i] for i in quiet_states(self.node))}
        name, was, now = max(rows, key=lambda r: (round(abs(r[2] - r[1]), 9), r[0] not in quiet))
        if was != was or now != now:
            return "not known"
        if abs(now - was) < 5e-5:
            return "no change"
        return f"{name} {pct(was)} → {pct(now)}"

    def _refresh_change(self):
        fo = self.change_fold
        if fo is None:
            return
        rows = self._change_rows()
        fo.setVisible(bool(rows))
        self._refresh_still(rows)
        if not rows:
            return
        cells = "".join(
            f"<tr><td style='padding-right:14px'>{html.escape(name)}</td><td align='right' style='padding-right:14px'>"
            f"{pct(was)}</td><td align='right' style='padding-right:14px'><b>{pct(now)}</b></td>"
            f"<td align='right'>{'' if was != was or now != now else f'{(now - was) * 100:+.{max(1, CH.DECIMALS)}f} points'}</td></tr>"
            for name, was, now in rows)
        self.change_text.setText("<table cellspacing='0' cellpadding='2'><tr><td></td><td align='right' "
                                 "style='padding-right:14px'>before</td><td align='right' style='padding-right:14px'>now</td>"
                                 "<td align='right'>change</td></tr>" + cells + "</table>")
        fo.refresh_summary()

    def _refresh_still(self, rows):
        """One finding is entered and this node did not move: say why, in one line, with a way to fix it."""
        self._still = None
        ev = self.doc.net.evidence
        if rows and len(ev) == 1 and self.nid not in ev and not self.doc.stale and \
                all(was == was and now == now and abs(now - was) < 1e-9 for _n, was, now in rows):
            src = next(iter(ev))
            if src in self.doc.net.nodes and not self.doc.net.nodes[src].kind == UTILITY:
                self._still = F.why_still(self.doc.net, src, self.nid)
        self.still_row.setVisible(self._still is not None)
        if self._still is not None:
            self.still.setText(self._still["text"])
            self.still_fix.setVisible(self._still["arrow"] is not None)

    def _fix_still(self):
        if self._still is not None and self._still["arrow"] is not None:
            self.insp.fix_arrow.emit(self._still["arrow"])

    # ---- refreshing
    def refresh_all(self):
        n = self.node
        if n is None:
            return
        for box, text in ((self.name, n.name), (self.ident, n.id)):
            if not box.hasFocus():
                box.setText(text)
                box.setCursorPosition(0)            # a long name shows its beginning
        self.refresh_parents()
        self.refresh_evidence()
        self.refresh_results()
        self.refresh_titles()
        self.refresh_look()

    def refresh_titles(self):
        k = self.sources.total()
        self.tabs.setTabText(1, f"Papers {k}" if k else "Papers")
        self.more.setTabText(0, f"Figures {self.figures.count()}" if self.figures.count() else "Figures")

    def refresh_look(self):
        n = self.node
        for w in (self.display, self.color, self.width, self.target, self.watch):
            w.blockSignals(True)
        self.display.setCurrentIndex(max(0, self.display.findData(n.display)))
        self.color.set_color(n.color)
        self.width.setValue(n.w or 0)
        self.target.setChecked(n.target)
        self.watch.setChecked(n.watch)
        for w in (self.display, self.color, self.width, self.target, self.watch):
            w.blockSignals(False)

    def refresh_parents(self):
        n = self.node
        net = self.doc.net
        self.parents.clear()
        for pid in n.parents:
            it = QListWidgetItem(net.nodes[pid].name)
            it.setData(Qt.ItemDataRole.UserRole, pid)
            it.setToolTip(pid)
            self.parents.addItem(it)
        has = bool(n.parents)
        self.parents.setFixedHeight(min(5, max(1, len(n.parents))) * 25 + 8)
        self.parents_head.setVisible(has)
        for rows, fo in ((self.up, self.up_fold), (self.down, self.down_fold)):
            rows.build()
            fo.setVisible(bool(rows.count))
        self.graph_fold.setVisible(has and n.kind == CHANCE)
        for fo in self.folds.values():
            fo.refresh_summary()
        self.parents_tools.setVisible(len(n.parents) > 1)

    def refresh_evidence(self):
        if self.known is not None:
            self.known.refresh()

    def _more_evidence(self):
        """What few people need: setting a node from outside, and evidence that is not certain."""
        n = self.node
        m = QMenu(self)
        m.setToolTipsVisible(True)
        ev = self.doc.net.evidence.get(self.nid) or {}
        sub = m.addMenu("Set it from outside (intervention)")
        for i, s in enumerate(n.states):
            act = sub.addAction(s.label or s.name, lambda s=s: self.doc.set_evidence(self.nid, "do", s.name))
            act.setCheckable(True)
            act.setChecked(ev.get("kind") == "do" and ev.get("state") == s.name)
        act = m.addAction("Not certain: give each state a weight…", lambda: soft_evidence_dialog(self.doc, self.nid, self))
        act.setCheckable(True)
        act.setChecked(ev.get("kind") == "soft")
        m.addSeparator()
        m.addAction("What is the difference?", lambda: bus.guide.emit("do"))
        m.exec(QCursor.pos())

    def refresh_results(self):
        n = self.node
        if n is None:
            return
        doc = self.doc
        self._refresh_knowledge()
        self.response.refresh()
        self._refresh_change()
        if self.chart is not None:
            marg = doc.marginal(self.nid)
            ev = doc.net.evidence.get(self.nid)
            observed = None
            if ev and ev.get("kind", "hard") != "soft":
                try:
                    observed = n.state_index(ev.get("state"))
                except ModelError:
                    observed = None
            if marg is None or len(marg) != n.n:
                vals = [float("nan")] * n.n
            else:
                vals = [float(x) for x in marg]
            base = doc.baseline(self.nid)
            band = doc.band(self.nid)
            se = doc.se(self.nid)
            self.chart.se = [float(x) for x in se] if se is not None else None
            self.chart.quiet = quiet_states(n)
            self.chart.observed_color = T.INTERVENE if ev and ev.get("kind") == "do" else T.EVIDENCE
            self.chart.set_data([s.label or s.name for s in n.states], [("", vals, T.BAR)],
                                prior=[float(x) for x in base] if base is not None and len(base) == n.n else None,
                                band=([float(x) for x in band["lo"]], [float(x) for x in band["hi"]]) if band else None,
                                observed=observed)
            self.chart.setFixedHeight(self.chart.sizeHint().height())
        if n.kind == DECISION:
            eu = doc.utilities.get(self.nid)
            if eu:
                best = max(eu, key=lambda k: eu[k] if eu[k] == eu[k] else -1e300)
                text = "Expected utility: " + ",  ".join(f"{k}: {fmt(v, 4)}" for k, v in eu.items())
                text += f".  Best: <b>{best}</b>."
                self.util_label.setText(text)
                self.util_label.show()
            else:
                self.util_label.hide()
        elif n.kind == UTILITY and self.util_label is not None:
            self.util_label.setText("Scores outcomes for a decision.")

    # ---- actions
    def _rename(self):
        n = self.node
        if n is None:
            return
        text = self.name.text().strip()
        if text and text != n.name:
            self.doc.rename_node(self.nid, text)

    def _reident(self):
        n = self.node
        if n is None:
            return
        text = self.ident.text().strip()
        if text and text != n.id:
            self.doc.set_node_id(self.nid, text)
        self.ident.setText(self.nid)

    def _picked_parent(self):
        it = self.parents.currentItem() or (self.parents.item(0) if self.parents.count() == 1 else None)
        return it.data(Qt.ItemDataRole.UserRole) if it is not None else None

    def _open_parent_arrow(self):
        pid = self._picked_parent()
        if pid is None:
            self.doc.message.emit("Click a parent in the list first.")
            return
        self.insp.show_arc((pid, self.nid))

    def _goto_parent(self):
        pid = self._picked_parent()
        if pid is None:
            self.doc.message.emit("Click a parent in the list first.")
            return
        self.insp.select_node.emit(pid)

    def _move_parent(self, d):
        n = self.node
        r = self.parents.currentRow()
        if r < 0 or not (0 <= r + d < len(n.parents)):
            return
        order = list(n.parents)
        order[r], order[r + d] = order[r + d], order[r]
        try:
            self.doc.net.reorder_parents(self.nid, order)
        except ModelError as e:
            self.doc.message.emit(str(e))
            return
        self.doc.commit("Reorder parents", "structure")
        self.parents.setCurrentRow(r + d)

    def _look(self, attr, value):
        n = self.node
        if n is None or getattr(n, attr) == value:
            return
        setattr(n, attr, value)
        self.doc.commit("Change look", "look", origin=self)

    def on_changed(self, kind, origin):
        n = self.node
        if n is None:
            return
        self.basis.refresh()
        if self.number is not None and kind in ("info", "all", "structure", "params") and (origin is None or (
                origin is not self.defn.sub and (self.defn.table is None or origin is not self.defn.table.m))):
            self.number.build()
        if kind in ("info", "params"):
            self.up.build()
            self.down.build()
        if self.kind_of_thing is not None:
            self.kind_of_thing.refresh()
        if kind in ("structure", "all"):
            if origin is not self.states and self.states is not None:
                self.states.build()
            self.defn.build()
            self.sources.build()         # its arrows may have come or gone
            self.response.refresh()
            self.refresh_all()
            for t in (self.figures, self.notes):
                if kind == "all":
                    t.build()
        elif kind == "params":
            self.defn.refresh(origin)
        elif kind == "evidence":
            self.refresh_evidence()
        elif kind == "info":
            for t in (self.sources, self.figures, self.notes):
                if origin is not t:
                    t.build()
            self.refresh_titles()
            if self.defn.table is not None and origin is not self.defn.table.m:
                self.defn.table.viewport().update()
        elif kind == "look":
            if origin is not self:
                self.refresh_look()


# ------------------------------------------------------------------ arrow page

def more_tabs(tabs: QTabWidget, pages) -> QTabWidget:
    """The last tab of a page: what few people need every day, each on a page of its own."""
    more = QTabWidget()
    more.setDocumentMode(True)
    for w, title in pages:
        more.addTab(w, title)
    tabs.addTab(more, "More")
    return more


def add_and_use(doc, where, sources: SourcesTab, parent=None):
    """The form for a new paper, asking only for what fits here; the paper is then the one in use."""
    s = sources.add_for(where)
    if s is not None:
        select_paper(doc, where, s, parent)


class ArcPage(QWidget):
    def __init__(self, insp, key):
        super().__init__()
        self.insp = insp
        self.doc = insp.doc
        self.key = tuple(key)
        net = self.doc.net
        a = self.arc
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QWidget()
        hl = QVBoxLayout(head)
        hl.setContentsMargins(12, 10, 12, 8)
        hl.setSpacing(6)
        title = QLabel(f"{net.nodes[a.parent].name}  →  {net.nodes[a.child].name}")
        title.setProperty("role", "title")
        title.setWordWrap(True)
        hl.addWidget(title)
        title.setTextFormat(Qt.TextFormat.RichText)         # each name opens its node
        title.setText("  →  ".join(f"<a href='{i}' style='color:{T.TEXT}; text-decoration:none'>{html.escape(net.nodes[k].name)}</a>"
                                  for i, k in enumerate(self.key)))
        title.setToolTip("Click a name to open that node")
        title.linkActivated.connect(lambda i: insp.select_node.emit(self.key[int(i)]))
        self.used = QCheckBox("In the calculation")
        self.used.setToolTip("Off: the arrow is kept for reference only. It holds sources and notes but changes no result.")
        self.used.toggled.connect(self._set_used)
        lay.addWidget(head)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        lay.addWidget(self.tabs, 1)
        resolver = lambda: self.doc.net.arcs.get(self.key)
        self.sources = SourcesTab(self.doc, resolver)
        self.figures = FiguresTab(self.doc, resolver)
        self.notes = NotesTab(self.doc, resolver, describe=False)
        self.relation = RelationTab(self.doc, self.key, self._new_paper, lambda: self.tabs.setCurrentWidget(self.sources),
                                    insp.select_node.emit, self._set_used)
        self.tabs.addTab(self.relation, "Effect")
        self.tabs.addTab(self.sources, "Papers")
        look = QWidget()
        fl = QFormLayout(look)
        fl.setContentsMargins(12, 12, 12, 12)
        fl.setVerticalSpacing(9)
        fl.addRow(row(self.used, HelpButton("reference"), None, spacing=3))
        self.label = QLineEdit()
        self.label.setToolTip("Text shown on the arrow. Leave empty to show the reported measure of its first source.")
        self.label.editingFinished.connect(lambda: self._look("label", self.label.text().strip()))
        fl.addRow(row(QLabel("Label"), HelpButton("strength"), None, spacing=3), self.label)
        self.width = QDoubleSpinBox()
        self.width.setRange(0, 12)
        self.width.setSingleStep(0.5)
        self.width.setSpecialValueText("Automatic")
        self.width.editingFinished.connect(lambda: self._look("width", self.width.value()))
        fl.addRow("Thickness", self.width)
        self.color = ColorButton()
        self.color.changed.connect(lambda c: self._look("color", c))
        fl.addRow("Color", self.color)
        self.style = QComboBox()
        for lab, v in (("Solid", ""), ("Dashed", "dash"), ("Dotted", "dot")):
            self.style.addItem(lab, v)
        self.style.activated.connect(lambda _i: self._look("style", self.style.currentData()))
        fl.addRow("Line", self.style)
        fl.addRow(line())
        fl.addRow(row(button("Reverse arrow", self._reverse, tip="Turn the arrow around and recompute both tables so every answer stays the same"),
                      button("Delete", lambda: self.doc.delete(arcs=[self.key])), None))
        self.more = more_tabs(self.tabs, [(self.figures, "Figures"), (self.notes, "Notes"), (scrolled(self.relation.words), "In words"),
                                          (look, "Arrow")])
        self.refresh_all()

    @property
    def arc(self):
        return self.doc.net.arcs.get(self.key)

    def refresh_all(self):
        a = self.arc
        if a is None:
            return
        net = self.doc.net
        for w in (self.used, self.label, self.width, self.color, self.style):
            w.blockSignals(True)
        self.used.setChecked(a.used)
        if not self.label.hasFocus():
            self.label.setText(a.label)
        auto = a.auto_label(net) if not a.label else ""
        self.label.setPlaceholderText(auto or "Automatic")
        self.width.setValue(a.width or 0)
        self.color.set_color(a.color)
        self.style.setCurrentIndex(max(0, self.style.findData(a.style)))
        for w in (self.used, self.label, self.width, self.color, self.style):
            w.blockSignals(False)
        self.relation.number.refresh_rules()
        k = self.sources.count()
        self.tabs.setTabText(1, f"Papers {k}" if k else "Papers")
        self.more.setTabText(0, f"Figures {self.figures.count()}" if self.figures.count() else "Figures")

    def _new_paper(self):
        """Write down a new paper for this arrow's number, and use it."""
        add_and_use(self.doc, ("arc",) + self.key, self.sources, self)

    def _set_used(self, on):
        a = self.arc
        if a is None or a.used == on:
            return
        try:
            self.doc.net.set_arc_used(a.parent, a.child, on)
        except ModelError as e:
            self.doc.message.emit(str(e))
            self.refresh_all()
            return
        self.doc.commit("Use arrow in calculation" if on else "Make arrow reference-only", "structure")

    def _look(self, attr, value):
        a = self.arc
        if a is None or getattr(a, attr) == value:
            return
        setattr(a, attr, value)
        self.doc.commit("Change arrow look", "look", origin=self)

    def _reverse(self):
        a = self.arc
        if a is None:
            return
        try:
            A.reverse_arc(self.doc.net, a.parent, a.child)
        except ModelError as e:
            self.doc.message.emit(str(e))
            return
        new_key = (self.key[1], self.key[0])
        self.doc.commit("Reverse arrow", "structure")
        self.insp.select_arc.emit(new_key)

    def on_changed(self, kind, origin):
        if self.arc is None:
            return
        if kind == "info" or kind == "all":
            for t in (self.sources, self.figures, self.notes):
                if origin is not t:
                    t.build()
        if origin is not self.relation:
            if kind in ("info", "all", "structure"):
                self.relation.build()
            elif kind == "params":
                self.relation.build_model()
        self.refresh_all()


# ------------------------------------------------------------------ submodel page

class SubmodelPage(QWidget):
    def __init__(self, insp, sid):
        super().__init__()
        self.insp = insp
        self.doc = insp.doc
        self.sid = sid
        s = self.sub
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QWidget()
        hl = QVBoxLayout(head)
        hl.setContentsMargins(12, 10, 12, 8)
        hl.setSpacing(6)
        self.name = QLineEdit(s.name)
        self.name.setProperty("role", "title")
        self.name.editingFinished.connect(self._rename)
        hl.addWidget(self.name)
        self.color = ColorButton(s.color)
        self.color.changed.connect(self._color)
        self.count = QLabel()
        self.count.setProperty("role", "hint")
        hl.addWidget(row(self.count, HelpButton("submodels"), None, QLabel("Color"), self.color,
                         button("Open", lambda: insp.open_submodel.emit(self.sid)), spacing=6))
        lay.addWidget(head)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        resolver = lambda: self.doc.net.submodels.get(self.sid)
        self.notes = NotesTab(self.doc, resolver)
        self.sources = SourcesTab(self.doc, resolver)
        self.figures = FiguresTab(self.doc, resolver)
        self.tabs.addTab(self.notes, "Notes")
        self.tabs.addTab(self.sources, "Sources")
        self.tabs.addTab(self.figures, "Figures")
        lay.addWidget(self.tabs, 1)
        self.refresh_all()

    @property
    def sub(self):
        return self.doc.net.submodels.get(self.sid)

    def refresh_all(self):
        s = self.sub
        if s is None:
            return
        net = self.doc.net
        if not self.name.hasFocus():
            self.name.setText(s.name)
            self.name.setCursorPosition(0)
        self.color.set_color(s.color)
        deep = len(net.nodes_in(self.sid, deep=True))
        subs = len(net.submodel_descendants(self.sid))
        self.count.setText(f"Section · {deep} node{'s' if deep != 1 else ''}" + (f" · {subs} section{'s' if subs != 1 else ''}" if subs else ""))

    def _rename(self):
        s = self.sub
        t = self.name.text().strip()
        if s is not None and t and t != s.name:
            s.name = t
            self.doc.commit("Rename section", "look", origin=self)

    def _color(self, c):
        s = self.sub
        if s is not None and s.color != c:
            s.color = c
            self.doc.commit("Change color", "look", origin=self)

    def on_changed(self, kind, origin):
        if self.sub is None:
            return
        if kind in ("info", "all"):
            for t in (self.sources, self.figures, self.notes):
                if origin is not t:
                    t.build()
        self.refresh_all()


# ------------------------------------------------------------------ network page (nothing selected)

class NetworkPage(QWidget):
    def __init__(self, insp):
        super().__init__()
        self.insp = insp
        self.doc = insp.doc
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QWidget()
        hl = QVBoxLayout(head)
        hl.setContentsMargins(12, 10, 12, 8)
        hl.setSpacing(5)
        self.name = QLineEdit(self.doc.net.name)
        self.name.setCursorPosition(0)          # a long title shows its beginning
        self.name.setProperty("role", "title")
        self.name.editingFinished.connect(self._rename)
        hl.addWidget(self.name)
        lay.addWidget(head)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        over = QWidget()
        ol = QVBoxLayout(over)
        ol.setContentsMargins(12, 10, 12, 12)
        ol.setSpacing(8)
        self.stats = QLabel()
        self.stats.setWordWrap(True)
        self.stats.setTextFormat(Qt.TextFormat.RichText)
        ol.addWidget(self.stats)
        ol.addWidget(heading("Things to check", extra=[link("Refresh", lambda: self.refresh_checks(True))]))
        self.checks = QListWidget()
        self.checks.setWordWrap(True)
        self.checks.setResizeMode(QListWidget.ResizeMode.Adjust)             # re-wrap when the panel is resized
        self.checks.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.checks.setFrameShape(QListWidget.Shape.NoFrame)
        self.checks.setStyleSheet("QListWidget { background: transparent; border: none; }")
        self.checks.itemClicked.connect(self._check_clicked)
        ol.addWidget(self.checks, 1)
        self.tabs.addTab(over, "Overview")
        resolver = lambda: self.doc.net
        self.notes = NotesTab(self.doc, resolver)
        self.sources = SourcesTab(self.doc, resolver)
        self.figures = FiguresTab(self.doc, resolver)
        self.tabs.addTab(self.notes, "Notes")
        self.tabs.addTab(self.sources, "Sources")
        self.tabs.addTab(self.figures, "Figures")
        lay.addWidget(self.tabs, 1)
        self.refresh_all(True)

    def refresh_all(self, checks: bool = False, now: bool = False):
        net = self.doc.net
        if not self.name.hasFocus():
            self.name.setText(net.name)
            self.name.setCursorPosition(0)
        if self.doc.heavy() and not now:
            # counting the sources of a very large network takes a moment: do it once things are quiet
            if getattr(self, "_quiet", None) is None:
                self._quiet = QTimer(self)
                self._quiet.setSingleShot(True)
                self._quiet.setInterval(700)
                self._quiet.timeout.connect(lambda: self.isVisible() and self.refresh_all(now=True))
            self._want_checks = getattr(self, "_want_checks", False) or checks
            if self.stats.text():
                self._quiet.start()
                return
        checks = checks or getattr(self, "_want_checks", False)
        self._want_checks = False
        nodes = list(net.nodes.values())
        used = sum(1 for a in net.arcs.values() if a.used)
        maybe = sum(1 for a in net.arcs.values() if a.maybe)
        ref = len(net.arcs) - used - maybe
        holders = nodes + list(net.arcs.values()) + list(net.submodels.values()) + [net]
        nsrc = sum(len(h.sources) for h in holders)
        nfig = sum(len(h.attachments) for h in holders)
        by_status = {}
        for n in nodes:
            by_status[n.status or "not set"] = by_status.get(n.status or "not set", 0) + 1
        rows = [("Nodes", f"{len(nodes):,}"), ("Arrows", f"{used:,}" + (f" (+ {ref:,} reference-only)" if ref else "")),
                ("Maybe connected", f"{maybe:,}"),
                ("Sections", f"{len(net.submodels):,}"), ("Sources", f"{nsrc:,}"), ("Figures and files", f"{nfig:,}"),
                ("Evidence", f"{len(net.evidence):,}")]
        rows = rows[:2] + [x for x in rows[2:] if x[1] != "0"]
        if any(k != "not set" for k in by_status):
            rows.append(("Status", ", ".join(f"{v} {k}" for k, v in by_status.items())))
        r = self.doc.results
        if r is not None and not r.error:
            rows.append(("Calculation", "exact" if r.method == "exact" else ("exact for targets" if r.method == "mixed" else "sampled")))
        self.stats.setText("<table cellspacing='0' cellpadding='3'>" + "".join(
            f"<tr><td style='color:{T.TEXT_2}'>{a}&nbsp;&nbsp;</td><td><b>{b}</b></td></tr>" for a, b in rows) + "</table>")
        if checks:
            self.refresh_checks(asked=False)

    def refresh_checks(self, asked: bool = True):
        net = self.doc.net
        self.checks.clear()
        if not asked and self.doc.heavy():
            it = QListWidgetItem("Large network: click Refresh to check it.")
            it.setForeground(T.qc(T.TEXT_2))
            self.checks.addItem(it)
            return
        items = []
        for n in net.nodes.values():
            if len(items) > 300:
                break
            if n.kind == CHANCE:
                try:
                    for msg in D.validate(net, n):
                        items.append((n.id, f"{n.name}: {msg.replace('column', 'row')}", T.BAD))
                except Exception as e:      # noqa: BLE001
                    items.append((n.id, f"{n.name}: {e}", T.BAD))
        for nid, msg in TS.problems(net):
            items.append((nid, msg, T.BAD))
        for nid, msg in R.double_counting(net, 40):
            items.append((nid, msg, T.WARN))

        def group(members, line, more, col, limit=6):
            for n in members[:limit]:
                items.append((n.id, line(n), col))
            if len(members) > limit:
                items.append(("", f"… and {len(members) - limit:,} more {more}", col))

        for n in net.nodes.values():
            if n.kind == CHANCE and len(items) < 400:
                for msg in D.cautions(net, n):
                    items.append((n.id, f"{n.name}: {msg}", T.WARN))
        holders = [(n.id, n.name, n) for n in net.nodes.values()] + [
            (("arc", a.parent, a.child), f"{net.nodes[a.parent].name} → {net.nodes[a.child].name}", a) for a in net.arcs.values()]
        for where, name, h in holders:
            for s in h.sources:
                if RK.is_retracted(s):
                    items.append((where, f"{name}: “{s.label()}” is RETRACTED" + (" and marked as used in the model." if s.used else "."),
                                  T.BAD if s.used else T.WARN))
        flat = F.flat_arrows(net)
        for p, c in flat[:12]:
            items.append((("arc", p, c), f"{net.nodes[p].name} → {net.nodes[c].name} has no effect yet", T.WARN))
        if len(flat) > 12:
            items.append(("", f"… and {len(flat) - 12:,} more arrows without effect", T.WARN))

        review = [n for n in net.nodes.values() if n.status == "needs review"]
        group(review, lambda n: f"{n.name}: needs review", "to review", T.WARN)
        connected = {i for a in net.arcs.values() if not a.maybe for i in a.key}
        lonely = [n for n in net.nodes.values() if n.id not in connected]
        if len(net.nodes) > 1:
            group(lonely, lambda n: f"{n.name}: not connected", "not connected", T.WARN)
        backed = {a.child for a in net.arcs.values() if a.sources and not a.maybe}
        nosrc = [n for n in net.nodes.values() if n.kind == CHANCE and not n.sources and n.id not in backed]
        if nosrc and len(nosrc) < len(net.nodes):
            group(nosrc, lambda n: f"{n.name}: no source", "without a source", T.TEXT_3)
        if not items:
            it = QListWidgetItem("✓  All good")
            it.setForeground(T.qc(T.GOOD))
            self.checks.addItem(it)
        for nid, text, col in items:
            it = QListWidgetItem(text.split("\n")[0])
            if "\n" in text:
                it.setToolTip(text.split("\n", 1)[1])          # the line says what, the tip says why
            it.setData(Qt.ItemDataRole.UserRole, nid)
            it.setForeground(T.qc(col if col != T.TEXT_3 else T.TEXT_2))
            self.checks.addItem(it)

    def _check_clicked(self, it):
        where = it.data(Qt.ItemDataRole.UserRole)
        if isinstance(where, (tuple, list)):
            self.insp.show_arc(tuple(where[1:]))
        elif where:
            self.insp.select_node.emit(where)

    def _rename(self):
        t = self.name.text().strip()
        if t and t != self.doc.net.name:
            self.doc.net.name = t
            self.doc.commit("Rename network", "info", origin=self)

    def on_changed(self, kind, origin):
        if kind in ("info", "all"):
            for t in (self.sources, self.figures, self.notes):
                if origin is not t:
                    t.build()
        self.refresh_all(kind in ("structure", "all") or (kind == "params" and len(self.doc.net.nodes) < 400))


# ------------------------------------------------------------------ a bundle of arrows between sections

class BundlePage(QWidget):
    """Arrows that cross a section boundary are drawn as one line. This page lists the arrows inside it."""

    def __init__(self, insp, keys):
        super().__init__()
        self.insp = insp
        self.doc = insp.doc
        self.keys = [tuple(k) for k in keys]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        self.title = QLabel()
        self.title.setProperty("role", "title")
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        lay.addWidget(row(hint("Click one to open it"), HelpButton("submodels"), spacing=3))
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.itemClicked.connect(lambda it: self.insp.show_arc(it.data(Qt.ItemDataRole.UserRole), back=self.keys))
        lay.addWidget(self.list, 1)
        self.refresh_all()

    def refresh_all(self):
        net = self.doc.net
        self.keys = [k for k in self.keys if k in net.arcs]
        n = len(self.keys)
        self.title.setText(f"{n} arrow{'s' if n != 1 else ''} between sections")
        self.list.clear()
        for k in self.keys:
            a = net.arcs[k]
            text = f"{net.nodes[a.parent].name}  →  {net.nodes[a.child].name}"
            extra = []
            if not a.used:
                extra.append("reference only")
            lab = a.auto_label(net)
            if lab:
                extra.append(lab)
            if a.sources:
                extra.append(f"{len(a.sources)} source{'s' if len(a.sources) != 1 else ''}")
            it = QListWidgetItem(text + ("\n" + "  ·  ".join(extra) if extra else ""))
            it.setData(Qt.ItemDataRole.UserRole, k)
            self.list.addItem(it)

    def on_changed(self, kind, origin):
        if kind in ("structure", "info", "all"):
            self.refresh_all()


# ------------------------------------------------------------------ several things selected

class MultiPage(QWidget):
    def __init__(self, insp, nodes, arcs, subs):
        super().__init__()
        self.insp = insp
        self.doc = insp.doc
        self.nodes = list(nodes)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(9)
        parts = []
        if nodes:
            parts.append(f"{len(nodes)} node{'s' if len(nodes) != 1 else ''}")
        if arcs:
            parts.append(f"{len(arcs)} arrow{'s' if len(arcs) != 1 else ''}")
        if subs:
            parts.append(f"{len(subs)} section{'s' if len(subs) != 1 else ''}")
        t = QLabel(" and ".join(parts) + " selected")
        t.setProperty("role", "title")
        t.setWordWrap(True)
        lay.addWidget(t)
        if self.nodes:
            form = QFormLayout()
            form.setVerticalSpacing(9)
            self.tag = QLineEdit()
            self.tag.setPlaceholderText("Type a tag and press Enter")
            self.tag.returnPressed.connect(self._add_tag)
            form.addRow("Add tag", self.tag)
            self.status = QComboBox()
            self.status.addItem("Leave as is", None)
            for s in STATUSES:
                self.status.addItem(s.capitalize() if s else "Not set", s)
            self.status.activated.connect(lambda _i: self._set("status", self.status.currentData()))
            form.addRow("Status", self.status)
            self.display = QComboBox()
            self.display.addItem("Leave as is", None)
            for label, v in (("Default", ""), ("Bars", "bars"), ("Pie", "pie"), ("Name only", "name")):
                self.display.addItem(label, v)
            self.display.activated.connect(lambda _i: self._set("display", self.display.currentData(), "look"))
            form.addRow("Show as", self.display)
            self.color = ColorButton()
            self.color.changed.connect(lambda c: self._set("color", c, "look"))
            form.addRow("Color", self.color)
            lay.addLayout(form)
            lay.addWidget(line())
            lay.addWidget(row(button("Group into section", lambda: insp.command.emit("group")),
                              button("Tidy these", lambda: insp.command.emit("layout")), None))
            if len(self.nodes) == 2:
                lay.addWidget(row(button("Show connection", lambda: insp.command.emit("path"),
                                         tip="Trace how information flows between the two nodes"), HelpButton("path"), None))
        lay.addStretch(1)

    def _each(self):
        return [self.doc.net.nodes[i] for i in self.nodes if i in self.doc.net.nodes]

    def _add_tag(self):
        t = self.tag.text().strip()
        self.tag.clear()
        if not t:
            return
        for n in self._each():
            if t not in n.tags:
                n.tags.append(t)
        self.doc.commit("Add tag", "info", origin=self)

    def _set(self, attr, value, kind="info"):
        if value is None:
            return
        for n in self._each():
            setattr(n, attr, value)
        self.doc.commit("Change selected nodes", kind, origin=self)

    def on_changed(self, kind, origin):
        pass


# ------------------------------------------------------------------ the inspector

class MaybePage(QWidget):
    """A tentative link: why somebody thinks so, what the papers say, and what came of it. Never a number."""

    def __init__(self, insp, key):
        super().__init__()
        self.insp, self.doc, self.key = insp, insp.doc, tuple(key)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QWidget()
        hl = QVBoxLayout(head)
        hl.setContentsMargins(12, 10, 12, 8)
        self.title = QLabel("")
        self.title.setProperty("role", "title")
        self.title.setWordWrap(True)
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.title.linkActivated.connect(lambda i: insp.select_node.emit(self.key[int(i)]))
        hl.addWidget(self.title)
        says = row(hint("Maybe connected. It changes no number."), HelpButton("maybe"), spacing=3)
        says.layout().setStretch(0, 1)
        hl.addWidget(says)
        lay.addWidget(head)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        lay.addWidget(self.tabs, 1)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(12, 8, 12, 12)
        bl.setSpacing(8)
        bl.addWidget(heading("Why"))
        self.why = TextBox(height=70, placeholder="Why these two may overlap")
        self.why.committed.connect(self._set_why)
        bl.addWidget(self.why)
        bl.addWidget(heading("What the papers say"))
        self.found = {}
        for code, text in (("", "Still to check"), ("connected", "Connected"), ("not connected", "Not connected")):
            b = QRadioButton(text)
            b.toggled.connect(lambda on, c=code: self._set_found(c) if on else None)
            self.found[code] = b
        bl.addWidget(row(*self.found.values(), None, spacing=12))
        bl.addWidget(heading("Make it an arrow"))
        self.arrows = [button("", lambda _=False, i=i: self._arrow(i)) for i in (0, 1)]
        for b in self.arrows:
            bl.addWidget(row(b, None))
        bl.addStretch(1)
        bl.addWidget(row(None, link("Delete", lambda: self.doc.delete(arcs=[self.key]), "Take the band away")))
        self.tabs.addTab(scrolled(body), "Link")
        resolver = lambda: self.doc.net.arcs.get(self.key)
        self.sources = SourcesTab(self.doc, resolver)
        self.figures = FiguresTab(self.doc, resolver)
        self.notes = NotesTab(self.doc, resolver, describe=False)
        self.tabs.addTab(self.sources, "Papers")
        self.more = more_tabs(self.tabs, [(self.figures, "Figures"), (self.notes, "Notes")])
        self.refresh_all()

    @property
    def arc(self):
        return self.doc.net.arcs.get(self.key)

    def refresh_all(self):
        a, net = self.arc, self.doc.net
        if a is None:
            return
        names = [net.nodes[i].name for i in self.key]
        self.title.setText("  –  ".join(f"<a href='{i}' style='color:{T.TEXT}; text-decoration:none'>{html.escape(x)}</a>"
                                       for i, x in enumerate(names)))
        self.why.set_text(a.description)
        for b in self.found.values():
            b.blockSignals(True)
        self.found[a.found].setChecked(True)
        for b in self.found.values():
            b.blockSignals(False)
        self.arrows[0].setText(f"{names[0]} → {names[1]}")
        self.arrows[1].setText(f"{names[1]} → {names[0]}")
        k = self.sources.count()
        self.tabs.setTabText(1, f"Papers {k}" if k else "Papers")

    def _set_why(self, text):
        a = self.arc
        if a is not None and a.description != text.strip():
            a.description = text.strip()
            self.doc.commit("Say why they may be connected", "info", origin=self)

    def _set_found(self, code):
        a = self.arc
        if a is not None and a.found != code:
            a.found = code
            self.doc.commit("Say what the papers show", "info", origin=self)

    def _arrow(self, i: int):
        p, c = self.key if i == 0 else self.key[::-1]
        if self.doc.add_arc(p, c) is not None:
            self.insp.select_arc.emit((p, c))

    def on_changed(self, kind, origin):
        if self.arc is None:
            return
        if kind in ("info", "all"):
            for t in (self.sources, self.figures, self.notes):
                if origin is not t:
                    t.build()
        self.refresh_all()


class Inspector(QWidget):
    select_node = Signal(str)
    select_arc = Signal(object)
    open_submodel = Signal(str)
    command = Signal(str)
    fix_arrow = Signal(object)          # (parent, child): give this arrow its numbers

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.page = None
        self.sel = ((), (), ())
        self._special = False       # a page that was opened directly, not through the canvas selection
        self.asleep = self.missed = False       # behind the Playground, where nobody sees it
        self._tab_memory = {}
        doc.changed.connect(self._changed)
        doc.resultsChanged.connect(self._results)
        doc.nodeRenamed.connect(self._renamed)
        self.show_selection((), (), ())

    def sleep(self, on: bool):
        """Out of sight it only notes that something changed, and catches up when it is back."""
        self.asleep = on
        if not on and self.missed:
            self.missed = False
            self.show_selection(*self.sel, force=True)

    def _renamed(self, old, new):
        if isinstance(self.page, NodePage) and self.page.nid == old:
            self.page.nid = new
            self.page.defn.nid = new
            if self.page.states is not None:
                self.page.states.nid = new
            if self.page.defn.table is not None:
                self.page.defn.table.m.nid = new
            if self.page.defn.preview is not None:
                self.page.defn.preview.m.nid = new
            if self.page.defn.sub is not None:
                self.page.defn.sub.nid = new
            if self.page.number is not None:
                self.page.number.rename(new)
            self.page.up.nid = self.page.down.nid = new
        if isinstance(self.page, MaybePage):
            self.page.key = tuple(new if i == old else i for i in self.page.key)
            self.page.refresh_all()
        if isinstance(self.page, ArcPage):
            k = self.page.key
            self.page.key = (new if k[0] == old else k[0], new if k[1] == old else k[1])
            self.page.relation.rename(self.page.key)
        if isinstance(self.page, MultiPage):
            self.page.nodes = [new if i == old else i for i in self.page.nodes]
        self.sel = (tuple(new if i == old else i for i in self.sel[0]),
                    tuple((new if a == old else a, new if b == old else b) for a, b in self.sel[1]), self.sel[2])

    def show_selection(self, nodes, arcs, subs, force: bool = False):
        net = self.doc.net
        nodes = tuple(i for i in nodes if i in net.nodes)
        arcs = tuple(tuple(k) for k in arcs if tuple(k) in net.arcs)
        subs = tuple(s for s in subs if s in net.submodels)
        sel = (nodes, arcs, subs)
        if sel == self.sel and self.page is not None and not force and not self._special:
            return
        self.sel = sel
        self._special = False
        self._drop_page()
        total = len(nodes) + len(arcs) + len(subs)
        if total == 0:
            self.page = NetworkPage(self)
        elif total == 1 and nodes:
            self.page = NodePage(self, nodes[0])
        elif total == 1 and arcs:
            self.page = (MaybePage if net.arcs[arcs[0]].maybe else ArcPage)(self, arcs[0])
        elif total == 1 and subs:
            self.page = SubmodelPage(self, subs[0])
        else:
            self.page = MultiPage(self, nodes, arcs, subs)
        tabs = getattr(self.page, "tabs", None)
        if tabs is not None:
            i = self._tab_memory.get(type(self.page).__name__, 0)
            if 0 <= i < tabs.count():
                tabs.setCurrentIndex(i)
        self.lay.addWidget(self.page)

    def _drop_page(self):
        if self.page is not None:
            tabs = getattr(self.page, "tabs", None)
            if tabs is not None:
                self._tab_memory[type(self.page).__name__] = tabs.currentIndex()
            self.lay.removeWidget(self.page)
            discard(self.page)
            self.page = None

    def show_bundle(self, keys):
        """The arrows inside one line between sections."""
        keys = [tuple(k) for k in keys if tuple(k) in self.doc.net.arcs]
        if not keys:
            self.show_selection((), (), (), force=True)
            return
        if len(keys) == 1:
            self.show_arc(keys[0])
            return
        self._drop_page()
        self.sel = ((), (), ())
        self._special = True
        self.page = BundlePage(self, keys)
        self.lay.addWidget(self.page)

    def show_arc(self, key, back=None):
        """Open one arrow's page even when the arrow is not drawn on its own in the current view."""
        key = tuple(key)
        if key not in self.doc.net.arcs:
            return
        self.show_selection((), (key,), (), force=True)
        self._special = True
        if back and isinstance(self.page, ArcPage):
            keys = list(back)
            b = link(f"‹  All {len(keys)} arrows on this line", lambda: self.show_bundle(keys))
            self.page.layout().insertWidget(0, row(b, None, margins=(8, 6, 8, 0)))

    def show_tab(self, title: str):
        """Bring up the page whose tab starts with `title`, also one under More."""
        tabs = getattr(self.page, "tabs", None)
        if tabs is None:
            return
        title = {"Sources": "Papers", "Relationship": "Effect"}.get(title, title)
        for holder in (tabs, getattr(self.page, "more", None)):
            for i in range(holder.count() if holder is not None else 0):
                if holder.tabText(i).startswith(title):
                    holder.setCurrentIndex(i)
                    if holder is not tabs:
                        tabs.setCurrentWidget(holder)
                    return

    def figures_tab(self):
        return getattr(self.page, "figures", None)

    def sources_tab(self):
        return getattr(self.page, "sources", None)

    def _changed(self, kind, origin):
        if self.asleep:
            self.missed = True
            return
        net = self.doc.net
        nodes, arcs, subs = self.sel
        gone = any(i not in net.nodes for i in nodes) or any(k not in net.arcs for k in arcs) or any(s not in net.submodels for s in subs)
        if isinstance(self.page, (ArcPage, MaybePage)) and self.page.key in net.arcs:       # a pale band became an arrow, or the reverse
            gone = gone or isinstance(self.page, MaybePage) != net.arcs[self.page.key].maybe
        if gone:
            self.show_selection(nodes, arcs, subs, force=True)
            return
        if self.page is not None:
            self.page.on_changed(kind, origin)

    def _results(self):
        if self.asleep:
            self.missed = True
        elif isinstance(self.page, NodePage):
            self.page.refresh_results()
        elif isinstance(self.page, (ArcPage, NetworkPage)):
            self.page.refresh_all()
