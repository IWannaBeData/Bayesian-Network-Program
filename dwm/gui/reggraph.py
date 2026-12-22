"""The graph beside "Build a regression": the equation being typed, with the person's own data points and a fitted line.

It is the ordinary graph window at work on a small copy of the node and its parents, so nothing in the network changes
until the equation is used."""
from __future__ import annotations

import copy

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QSizePolicy, QSplitter

from ..core.model import CHANCE, DEF_EXPR, DEF_TABLE, Arc, Network, Node
from .document import Document
from .graph import GraphWindow


class Draft(Document):
    """The node and its parents, with the parents' chances as the network shows them now. It calculates nothing."""

    def __init__(self, doc, nid: str):
        net = Network("Draft")
        net.settings = {**doc.net.settings, "show_bands": False}
        n = doc.net.nodes[nid]
        self.known = {}
        for pid in n.parents:
            p = _bare(doc.net.nodes[pid])
            p.parents, p.def_type, p.kind = [], DEF_TABLE, CHANCE
            net.nodes[pid] = p
            m = doc.marginal(pid)
            self.known[pid] = None if m is None else m.copy()
            if pid in doc.net.evidence:
                net.evidence[pid] = copy.deepcopy(doc.net.evidence[pid])
        c = _bare(n)
        c.basis = ""
        net.nodes[nid] = c
        for pid in n.parents:
            net.arcs[pid, nid] = Arc(pid, nid)
        net.touch_structure()
        super().__init__(net)

    def recompute(self, keep_precise: bool = False):
        pass

    def marginal(self, nid: str):
        return self.known.get(nid)


def _bare(n) -> Node:
    d = n.to_dict()
    for k in ("sources", "attachments", "submodel"):
        d.pop(k, None)
    return Node.from_dict(copy.deepcopy(d))


class RegressionGraph(GraphWindow):
    """The graph and the table of points as a part of the regression form."""
    taken = Signal(dict, float, bool)       # my line: its spec, its scatter (0: none), were points read off the equation

    def __init__(self, doc, nid: str, parent=None):
        self.draft = Draft(doc, nid)
        super().__init__(self.draft, nid, None, parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setWindowFlags(Qt.WindowType.Widget)
        self.layout().setContentsMargins(6, 0, 0, 0)
        split = self.findChild(QSplitter)
        split.setOrientation(Qt.Orientation.Vertical)
        split.setSizes([330, 250])
        self.chart.setMinimumSize(360, 230)
        self.table.setMinimumHeight(110)
        self.setMinimumWidth(430)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def show_equation(self, text: str):
        """Draw this equation. The points stay as they are."""
        n = self.node
        if n is None or self.gone or n.def_type == DEF_EXPR and n.expression == text:
            return
        n.def_type, n.expression = DEF_EXPR, text
        n.table = n.table_lo = n.table_hi = None
        n.noisy = n.effects = None
        n.invalidate()
        self.draft.net.touch_structure()
        self._later()

    def points(self) -> dict:
        """The points typed here, as the node keeps them."""
        return copy.deepcopy(self.node.graph_data or {})

    # ---- where it differs from the window
    def _read_equation(self, n, p):
        super()._read_equation(n, p)
        self.equation.hide()                # the form shows it

    def _say_fit(self):
        super()._say_fit()
        self.use.setEnabled(self.spec() is not None)
        self.use.setText("Use my line")

    def _use(self):
        spec = self.spec()
        if spec is None:
            return
        made = any(p.get("from") == "equation" for p in self.data["points"])
        sd = self.fit.get("sd") if spec["kind"] == "linear" and not self.fit["bars"] else None
        self.taken.emit(spec, float(sd or 0.0), made)

    def _history(self, what):
        n = self.node
        text = n.expression if n is not None and n.def_type == DEF_EXPR else ""
        super()._history(what)              # points go back; the equation is the form's
        if text:
            self.show_equation(text)

    def reject(self):
        if not self._cancel_drag():
            self.window().reject()
