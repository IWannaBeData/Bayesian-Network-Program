"""Dialogs that appear while drawing arrows: a link that would run both ways, and a node that is getting
too many parents for a table."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QRadioButton, QVBoxLayout

from ..core import review as R
from ..core import timesteps as TS
from ..core.model import CHANCE, DEF_EFFECTS, DEF_NOISY, DEF_TABLE, ModelError
from .widgets import HelpButton, hint, reading, row

GUARD_AT = 6        # parents at which a table node is offered a shorter way to be filled in


class TwoWayDialog(QDialog):
    """A wants to point at B, but B already leads to A. Four ways to say what is meant."""

    def __init__(self, net, src: str, target: str, parent=None):
        super().__init__(parent)
        self.net, self.src, self.target = net, src, target
        a, b = net.nodes[src].name, net.nodes[target].name
        self.setWindowTitle("These two already connect the other way")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.setSpacing(3)
        lay.addWidget(row(reading(f"{b} already leads to {a}, so an arrow from {a} back to {b} would close a loop, and a "
                                  "network cannot calculate around a loop. Pick what you mean:"), HelpButton("twoway"), spacing=4))
        self.options = {}

        def option(code, title, text, enabled=True):
            rb = QRadioButton(title)
            rb.setEnabled(enabled)
            self.options[code] = rb
            lay.addWidget(rb)
            lab = hint(text)
            lab.setContentsMargins(22, 0, 0, 4)
            lab.setEnabled(enabled)
            lay.addWidget(lab)
            return rb
        option("reference", "Keep it as a reference-only arrow",
               f"The arrow {a} → {b} is drawn and holds its studies and notes, and changes no result. "
               "Use it to record that papers report this direction too.").setChecked(True)
        option("one", "One direction is enough",
               f"Nothing is added. The arrow that exists already works both ways for questions: knowing {a} changes the "
               f"chance of {b} and knowing {b} changes the chance of {a}.")
        option("shared", "Something else drives both (a shared cause)",
               f"Adds a new node that points at both {a} and {b}. Use it when the two go together because of a third thing.")
        self.cause_name = QLineEdit(f"Shared cause of {a} and {b}")
        self.cause_name.setToolTip("Name of the new node")
        w = row(QLabel("Its name"), self.cause_name)
        w.setContentsMargins(22, 0, 0, 4)
        lay.addWidget(w)
        ok_time = net.nodes[target].kind == CHANCE and not net.nodes[target].later_of and not net.nodes[src].later_of
        option("time", "Each affects the other later (time steps)",
               f"{a} now affects {b} one step later. Adds “{b} (next step)” with arrows from {b} and from {a}, and "
               "switches time steps on. Analyze → Time steps shows the result as a curve.", ok_time)
        self.options["shared"].toggled.connect(self.cause_name.setEnabled)
        self.cause_name.setEnabled(False)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def choice(self) -> str:
        for code, rb in self.options.items():
            if rb.isChecked():
                return code
        return "one"

    def apply(self, doc) -> str:
        """Do what was picked. Returns the id of a node that was added ("" when none was)."""
        net = doc.net
        code = self.choice()
        try:
            if code == "reference":
                doc.add_arc(self.src, self.target, used=False)
            elif code == "shared":
                nid = R.add_shared_cause(net, self.src, self.target, self.cause_name.text())
                doc.commit("Add shared cause", "structure")
                return nid
            elif code == "time":
                new = TS.add_later_copy(net, self.target)
                net.add_arc(self.src, new)
                if TS.time_settings(net)["steps"] == 0:
                    TS.set_time_settings(net, steps=3)
                doc.commit("Add next-step copy", "structure")
                return new
        except ModelError as e:
            doc.message.emit(str(e))
        return ""


class ManyParentsDialog(QDialog):
    """A table node reaches six parents: offer a way to fill it in with one number per parent."""

    def __init__(self, net, nid: str, parent=None):
        super().__init__(parent)
        self.net, self.nid = net, nid
        n = net.nodes[nid]
        rows = 1
        for p in n.parents:
            rows *= net.nodes[p].n
        self.setWindowTitle(f"{n.name} has {len(n.parents)} parents")
        self.setMinimumWidth(540)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(row(reading(f"The table of {n.name} now has {rows:,} rows, one for every combination of its "
                                  f"{len(n.parents)} parents, and each further parent doubles it or more. "
                                  "Studies rarely give numbers for every combination. Pick how to fill it in:"),
                          HelpButton("manyparents"), spacing=4))
        self.options = {}
        two = n.n == 2

        def option(code, title, text, enabled=True):
            rb = QRadioButton(title)
            rb.setEnabled(enabled)
            self.options[code] = rb
            lay.addWidget(rb)
            lab = hint(text)
            lab.setContentsMargins(22, 0, 0, 4)
            lay.addWidget(lab)
            return rb
        option(DEF_EFFECTS, "Risk factors: one ratio per parent",
               "A baseline chance, and for each parent how much it multiplies the odds or the risk (an odds ratio or "
               "relative risk, as studies report them). The current table is converted as closely as possible.", two)
        option(DEF_NOISY, "Independent causes: one chance per parent",
               "Each parent can bring the result about on its own with its own chance, plus a chance that it happens "
               "with no cause listed (noisy-OR).")
        option(DEF_TABLE, f"Keep the full table ({rows:,} rows)",
               "Every combination keeps its own row. You can still switch later in the Inspector.")
        self.options[DEF_EFFECTS if two else DEF_NOISY].setChecked(True)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def choice(self) -> str:
        for code, rb in self.options.items():
            if rb.isChecked():
                return code
        return DEF_TABLE

    def apply(self, doc):
        code = self.choice()
        if code == DEF_TABLE:
            return
        try:
            doc.net.set_def_type(self.nid, code)
        except ModelError as e:
            doc.message.emit(str(e))
            return
        doc.commit("Change how the node is filled in", "structure")


def wants_guard(net, child_id: str) -> bool:
    """True right when a table node reaches the guard's number of parents."""
    n = net.nodes.get(child_id)
    return bool(n is not None and n.kind == CHANCE and n.def_type == DEF_TABLE and len(n.parents) == GUARD_AT)
