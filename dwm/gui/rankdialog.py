"""Rank studies: which facts about a paper decide what comes first, and in what order."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QListWidget, QListWidgetItem, QVBoxLayout,
                               QWidget)

from ..core import ranking as RK
from .widgets import Fold, HelpButton, ask_text, hint, link, reading, row, tool


def summary(net) -> str:
    """"article type, then year, then citations" """
    order = RK.settings(net)["order"]
    return ", then ".join(RK.CRITERIA[k][0].lower() for k in order) if order else "the order they were added"


class RankDialog(QDialog):
    def __init__(self, net, parent=None):
        super().__init__(parent)
        self.net = net
        self.setWindowTitle("Rank studies")
        self.setMinimumWidth(460)
        st = RK.settings(net)
        lay = QVBoxLayout(self)
        lay.setSpacing(6)
        lay.addWidget(row(reading("Tick what counts, and put the most important at the top. Studies are compared by the first "
                                  "one; only a tie goes on to the next."), HelpButton("ranking"), spacing=4))
        self.criteria = self._list(150)
        for k in st["order"] + st["off"]:
            it = QListWidgetItem(f"{RK.CRITERIA[k][0]}   ({RK.CRITERIA[k][1]})")
            it.setData(Qt.ItemDataRole.UserRole, k)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled
                        | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if k in st["order"] else Qt.CheckState.Unchecked)
            self.criteria.addItem(it)
        lay.addWidget(row(self.criteria, self._arrows(self.criteria), spacing=2, stretch_last=False))
        self.types_fold = Fold("Article types, best first", False, summary=lambda: ", ".join(self.type_names()[:3]) + "…")
        self.types = self._list(190)
        self.types.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked)
        for t in st["types"]:
            self._add_type(t)
        self.types_fold.add(row(self.types, self._arrows(self.types), spacing=2))
        self.types_fold.add(row(link("Add a type…", self._new_type), link("Remove", self._remove_type), None))
        lay.addWidget(self.types_fold)
        self.types_fold.refresh_summary()
        lay.addWidget(hint("This only sorts the studies. It never changes a number in the model. A study that does not give a "
                           "fact comes after those that do. “My rank” on a study (1 = first) goes before all of this."))
        lay.addWidget(row(link("Back to the usual order", self._reset), None))
        lay.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _list(self, height):
        w = QListWidget()
        w.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        w.setDefaultDropAction(Qt.DropAction.MoveAction)
        w.setFixedHeight(height)
        w.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        w.setToolTip("Drag a line up or down, or use the arrows")
        return w

    def _arrows(self, w):
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(tool("up", "Move up", lambda: self._move(w, -1), size=16))
        lay.addWidget(tool("down", "Move down", lambda: self._move(w, 1), size=16))
        lay.addStretch(1)
        return box

    def _move(self, w, d):
        r = w.currentRow()
        if r < 0 or not 0 <= r + d < w.count():
            return
        it = w.takeItem(r)
        w.insertItem(r + d, it)
        w.setCurrentRow(r + d)

    def _add_type(self, text):
        it = QListWidgetItem(text)
        it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsEditable)
        self.types.addItem(it)
        return it

    def _new_type(self):
        t = ask_text(self, "Add an article type", "Name, as you write it on a study:", "")
        if t and t.strip():
            self.add_type(t.strip())

    def add_type(self, text):
        if text.lower() not in [t.lower() for t in self.type_names()]:
            self._add_type(text)
        self.types.setCurrentRow([t.lower() for t in self.type_names()].index(text.lower()))

    def _remove_type(self):
        if self.types.currentRow() >= 0:
            self.types.takeItem(self.types.currentRow())

    def type_names(self) -> list[str]:
        return [self.types.item(i).text().strip() for i in range(self.types.count()) if self.types.item(i).text().strip()]

    def order(self) -> list[str]:
        items = [self.criteria.item(i) for i in range(self.criteria.count())]
        return [it.data(Qt.ItemDataRole.UserRole) for it in items if it.checkState() == Qt.CheckState.Checked]

    def _reset(self):
        have = {self.criteria.item(i).data(Qt.ItemDataRole.UserRole): i for i in range(self.criteria.count())}
        want = [k for k in RK.DEFAULT_ORDER if k not in RK.DEFAULT_OFF] + [k for k in RK.CRITERIA if k in RK.DEFAULT_OFF
                                                                          or k not in RK.DEFAULT_ORDER]
        items = {k: self.criteria.item(i) for k, i in have.items()}
        for k in items:
            self.criteria.takeItem(self.criteria.row(items[k]))
        for k in want:
            self.criteria.addItem(items[k])
            items[k].setCheckState(Qt.CheckState.Unchecked if k in RK.DEFAULT_OFF else Qt.CheckState.Checked)
        self.types.clear()
        for t in RK.DEFAULT_TYPES:
            self._add_type(t)
        self.types_fold.refresh_summary()

    def apply(self) -> bool:
        """Store it in the network. False when nothing is different."""
        before = RK.settings(self.net)
        if before["order"] == self.order() and before["types"] == list(dict.fromkeys(self.type_names())):
            return False
        RK.set_settings(self.net, self.order(), self.type_names())
        return True
