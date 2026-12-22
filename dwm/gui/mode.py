"""The question before a workbook is imported or exported: medical mode or not, and what that sorts the nodes into."""
from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QDialog, QGridLayout, QLabel, QVBoxLayout, QWidget

from ..core import medical as MD
from . import signs as S
from . import theme as T
from .widgets import button, clear_layout, hint, row, run_dialog

TIP = "Sorts the nodes the way a visit note is laid out: demographics, signs, lab work, medications…"


class ModeDialog(QDialog):
    def __init__(self, net, title: str, yes: str, parent=None):
        super().__init__(parent)
        self.net = net
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        self.switch = QCheckBox("Medical mode")
        self.switch.setToolTip(TIP)
        self.switch.setFont(T.font(10.5, True))
        self.switch.setChecked(MD.is_on(net))
        self.switch.toggled.connect(self._list)
        lay.addWidget(self.switch)
        lay.addWidget(hint(TIP))
        box = QWidget()
        self.grid = QGridLayout(box)
        self.grid.setContentsMargins(0, 4, 0, 4)
        self.grid.setHorizontalSpacing(9)
        self.grid.setColumnStretch(1, 1)
        lay.addWidget(box)
        lay.addStretch(1)
        lay.addWidget(row(None, button("Cancel", self.reject), button(yes, self.accept, primary=True)))
        self._list()

    def medical(self) -> bool:
        return self.switch.isChecked()

    def _list(self, *_a):
        """How many nodes each type gets."""
        clear_layout(self.grid)
        for i, (t, k) in enumerate(MD.counts(self.net, self.medical())[:20]):
            if t in S.TYPES:
                pic = QLabel()
                pic.setPixmap(S.type_icon(t, 16).pixmap(16, 16))
                self.grid.addWidget(pic, i, 0)
            self.grid.addWidget(QLabel(t or "No type yet"), i, 1)
            self.grid.addWidget(QLabel(f"{k:,}"), i, 2)


def ask_mode(net, title: str, yes: str, parent=None) -> bool | None:
    """True for medical mode, False for not, None when the person changed their mind."""
    dlg = ModeDialog(net, title, yes, parent)
    return dlg.medical() if run_dialog(dlg) else None
