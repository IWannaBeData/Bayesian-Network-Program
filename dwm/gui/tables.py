"""The probability table editor: one row per combination of the parents, one column per state."""
from __future__ import annotations

import math
import re

import numpy as np
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHeaderView, QLabel, QLineEdit, QMenu, QStackedWidget, QStyle, QStyledItemDelegate,
                               QTableView, QToolTip, QVBoxLayout, QWidget)

from ..core import definitions as D
from ..core import gaps as G
from ..core import measures as M
from ..core.model import CHANCE, DEF_TABLE, UTILITY, ModelError, Source
from . import theme as T
from .widgets import HelpButton, NumberEdit, beep, fmt, hint, reading, row

_NUM = re.compile(r"(?:\d+\.?\d*|\.\d+)(?:[eE]-?\d+)?\s*%?")
_FRAC = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*$")

VALUE_ROLE = Qt.ItemDataRole.UserRole
CI_ROLE = Qt.ItemDataRole.UserRole + 1
KIND_ROLE = Qt.ItemDataRole.UserRole + 2


_LEVEL = re.compile(r"\b(?:9[059]|80)(?:\.\d+)?\s*%?\s*-?\s*(?:c\.?i\.?|cri|confidence\s+intervals?|credible\s+intervals?|intervals?)\b\s*[:=]?", re.I)
_PM = re.compile(r"^(.*?)(?:±|\+\s*/\s*-|\+-)(.*)$")
CELL_HELP = "Type 0.1, 10% or 12/120. With a 95% interval: 0.10 (0.07-0.14)."


def _as_probs(toks: list[str]) -> list[list[float]]:
    """The ways a run of number tokens can be read as probabilities, most likely first."""
    raw = [float(t.rstrip("% \t")) for t in toks]
    pct = ["%" in t for t in toks]
    ways = []
    if any(pct) or any(v > 1 for v in raw):
        ways.append([v / 100 for v in raw])                       # everything is a percentage
        ways.append([v / 100 if (q or v > 1) else v for v, q in zip(raw, pct)])   # mixed: 90% (0.8-0.95)
    else:
        ways.append(raw)
    return [w for w in ways if all(0 <= v <= 1 for v in w)]


def read_cell(text: str):
    """What a typed cell means -> ((value, lo, hi), "") or (None, why it was not understood).

    Understands 0.28, 28%, 12/40, 0.28 (0.21-0.36), 28% (95% CI 21% to 36%), 0.28 [0.21, 0.36] and 0.28 ± 0.07.
    lo and hi are None when no interval was typed."""
    s = (text or "").strip()
    if not s:
        return None, "The cell is empty. " + CELL_HELP
    if re.match(r"^\s*[-−]\s*[\d.]", s):
        return None, "A probability cannot be negative."
    if s.count(",") == 1 and "." not in s and not re.search(r"[(\[±]", s):
        s = s.replace(",", ".")          # decimal comma
    m = _FRAC.match(s)
    if m:
        e, t = float(m.group(1)), float(m.group(2))
        if t <= 0:
            return None, "The total in a fraction must be above zero."
        if e > t:
            return None, f"{fmt(e)} out of {fmt(t)} is more than all of them."
        ci = M.wilson_interval(e, t)
        return (e / t, ci[0], ci[1]), ""
    m = _PM.match(s)
    if m:
        a, b = _NUM.findall(m.group(1)), _NUM.findall(m.group(2))
        if len(a) != 1 or len(b) != 1:
            return None, "With ± type one value and one margin, like 0.30 ± 0.05."
        for v, h in _as_probs([a[0], b[0]]):
            return (v, max(0.0, v - h), min(1.0, v + h)), ""
        return None, "A probability lies between 0 and 1 (or 0% and 100%)."
    toks = _NUM.findall(_LEVEL.sub(" ", s))          # a "95% CI" label is not one of the numbers
    if not toks:
        return None, "That is not a number. " + CELL_HELP
    if len(toks) == 2:
        return None, "Two numbers: type the value first and then both ends of its interval, like 0.10 (0.07-0.14)."
    if len(toks) > 3:
        return None, "Too many numbers for one cell. " + CELL_HELP
    ways = _as_probs(toks)
    if not ways:
        return None, "A probability lies between 0 and 1 (or 0% and 100%)."
    if len(toks) == 1:
        return (ways[0][0], None, None), ""
    for v, lo, hi in ways:
        lo, hi = min(lo, hi), max(lo, hi)
        if lo <= v <= hi:
            return (v, lo, hi), ""
    v, lo, hi = ways[0]
    lo, hi = min(lo, hi), max(lo, hi)
    return None, f"The value {fmt(v)} is outside its interval {fmt(lo)} to {fmt(hi)}. Type the value first, then the interval."


def parse_cell(text: str):
    """'0.28', '28%', '0.28 (0.21-0.36)', '12/40' -> (value, lo, hi); lo/hi None without an interval."""
    return read_cell(text)[0]


class CptModel(QAbstractTableModel):
    """Presents a node's table. Editable for table nodes and utility nodes; a read-only preview otherwise."""
    edited = Signal()

    def __init__(self, doc, nid: str, editable: bool = True, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.nid = nid
        self.editable = editable
        self.percent = False
        self.error = ""
        self.problem = ""            # why the last typed entry was refused
        self._table = None
        self.reload()

    # ---- shape
    @property
    def node(self):
        return self.doc.net.nodes.get(self.nid)

    def reload(self):
        self.beginResetModel()
        n = self.node
        self.error = ""
        self._table = None
        self.cards = ()
        self.parents = []
        self.nstates = 0
        # What the table shows is copied here, so a view that still holds this model while the node changes (for a
        # moment, before it is rebuilt) shows the old table whole instead of reaching for states that are gone.
        self._kind, self._name, self._snames, self._slabels = None, "", [], []
        self._pids, self._pnames, self._pstates, self._plabels = [], [], [], []
        self._lo = self._hi = None
        if n is not None:
            net = self.doc.net
            self.parents = [net.nodes[p] for p in n.parents if p in net.nodes]
            self.cards = tuple(p.n for p in self.parents)
            self.nstates = n.n if n.kind == CHANCE else 1
            self._kind, self._name = n.kind, n.name
            self._snames = [s.name for s in n.states]
            self._slabels = [s.label or s.name for s in n.states]
            self._pids = [p.id for p in self.parents]
            self._pnames = [p.name for p in self.parents]
            self._pstates = [[s.name for s in p.states] for p in self.parents]
            self._plabels = [[s.label or s.name for s in p.states] for p in self.parents]
            if n.kind == CHANCE and n.def_type == DEF_TABLE:
                self._lo, self._hi = n.table_lo, n.table_hi
            try:
                if n.kind == CHANCE:
                    self._table = n.table if n.def_type == DEF_TABLE else D.full_cpt(net, n)
                elif n.kind == UTILITY:
                    self._table = n.table
            except ModelError as e:
                self.error = str(e)
            except Exception as e:       # noqa: BLE001
                self.error = str(e)
        self.nrows = int(np.prod(self.cards)) if self.cards else 1
        if self._table is None:
            self.nrows = 0
        self.endResetModel()

    def _current(self) -> bool:
        """True while the node still has the shape this model was loaded with (same kind, states and parents)."""
        n = self.node
        if n is None or n.kind != self._kind:
            return False
        if n.kind == CHANCE and n.n != self.nstates:
            return False
        net = self.doc.net
        pids = [p for p in n.parents if p in net.nodes]
        return pids == self._pids and tuple(net.nodes[p].n for p in pids) == self.cards

    def _stale(self) -> bool:
        """Before a change is written through this model: if the node changed shape meanwhile, reload instead."""
        if self._current():
            return False
        self.reload()
        return True

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self.nrows

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.parents) + self.nstates

    def cfg(self, r: int) -> tuple:
        return tuple(int(x) for x in np.unravel_index(r, self.cards)) if self.cards else ()

    def is_value_col(self, c: int) -> bool:
        return c >= len(self.parents)

    # ---- data
    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal:
            return None
        P = len(self.parents)
        if self._kind is None or not 0 <= section < P + self.nstates:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            if section < P:
                return self._pnames[section]
            if self._kind == UTILITY:
                return "Value"
            return self._slabels[section - P]
        if role == Qt.ItemDataRole.ToolTipRole:
            if section < P:
                return f"Parent: {self._pnames[section]}"
            if self._kind == UTILITY:
                return "The score of this combination (any scale, higher is better)"
            return f"Chance that {self._name} is {self._snames[section - P]} in the situation on the left"
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter) if section < P else int(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def _value(self, r, j):
        idx = self.cfg(r)
        if self._kind == UTILITY:
            return float(self._table[idx]) if idx else float(self._table)
        return float(self._table[idx + (j,)])

    def _ci(self, r, j):
        lo_t, hi_t = self._lo, self._hi
        if lo_t is None or hi_t is None or self._table is None or lo_t.shape != self._table.shape or hi_t.shape != lo_t.shape:
            return None
        idx = self.cfg(r) + (j,)
        lo, hi = lo_t[idx], hi_t[idx]
        if np.isnan(lo) or np.isnan(hi):
            return None
        return float(lo), float(hi)

    def row_ok(self, r) -> bool:
        if self._kind != CHANCE:
            return True
        return abs(float(self._table[self.cfg(r)].sum()) - 1.0) < 1e-6

    def text(self, v: float) -> str:
        if self._kind == UTILITY:
            return fmt(v, 4)
        if self.percent:
            return fmt(v * 100, 3) + "%"
        return fmt(v, 5)

    def _blank(self, r: int) -> bool:
        """Is this a row nobody gave a number for?"""
        n = self.node
        if n is None or n.basis != G.NOT_KNOWN or n.kind != CHANCE or not self._current():
            return False
        key = (self.doc.net.param_rev, self.doc.net.struct_rev)
        if getattr(self, "_blank_key", None) != key:
            self._blank_key, self._blank_rows = key, G.blank_rows(self.doc.net, n)
        return self._blank_rows is not None and r < len(self._blank_rows) and bool(self._blank_rows[r])

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or self._table is None:
            return None
        r, c = index.row(), index.column()
        P = len(self.parents)
        if not (0 <= r < self.nrows and 0 <= c < P + self.nstates):
            return None
        if c < P:
            if role == Qt.ItemDataRole.DisplayRole:
                return self._plabels[c][self.cfg(r)[c]]
            if role == KIND_ROLE:
                # "repeat" when the same as the row above (drawn lighter, so blocks read as groups)
                if r > 0 and self.cfg(r - 1)[:c + 1] == self.cfg(r)[:c + 1]:
                    return "repeat"
                return "parent"
            return None
        j = c - P
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole, VALUE_ROLE, KIND_ROLE, Qt.ItemDataRole.ToolTipRole) \
                and self._blank(r):
            return {Qt.ItemDataRole.DisplayRole: "not known", Qt.ItemDataRole.EditRole: "", VALUE_ROLE: None, KIND_ROLE: "blank",
                    Qt.ItemDataRole.ToolTipRole: "Nobody has given this number yet. Type it here."}[role]
        if role == Qt.ItemDataRole.DisplayRole:
            return self.text(self._value(r, j))
        if role == Qt.ItemDataRole.EditRole:
            v = self._value(r, j)
            ci = self._ci(r, j)
            if ci:
                return f"{fmt(v, 5)} ({fmt(ci[0], 5)}-{fmt(ci[1], 5)})"
            return fmt(v, 6)
        if role == VALUE_ROLE:
            return self._value(r, j)
        if role == CI_ROLE:
            return self._ci(r, j)
        if role == KIND_ROLE:
            if self._kind == UTILITY:
                return "utility"
            return "value" if self.row_ok(r) else "bad"
        if role == Qt.ItemDataRole.ToolTipRole:
            n = self.node
            if self._kind == UTILITY or n is None:
                return None
            cond = ", ".join(f"{name} = {states[i]}" for name, states, i in zip(self._pnames, self._pstates, self.cfg(r)))
            tip = f"P({self._name} = {self._snames[j]}" + (f" | {cond})" if cond else ")") + f" = {self.text(self._value(r, j))}"
            ci = self._ci(r, j)
            if ci:
                tip += f"\n95% interval {fmt(ci[0], 4)} to {fmt(ci[1], 4)}"
            uid = n.param_sources.get(f"{r}:{j}") if self._current() else None
            src = n.source_by_uid(uid) if uid else None
            if src:
                tip += f"\nFrom: {src.label()} {src.short()}"
            if not self.row_ok(r):
                tip += f"\nThis row adds up to {fmt(float(self._table[self.cfg(r)].sum()) * 100, 3)}%, not 100%"
            return tip
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def flags(self, index):
        f = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if self.editable and self.is_value_col(index.column()):
            f |= Qt.ItemFlag.ItemIsEditable
        return f

    # ---- editing
    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if role != Qt.ItemDataRole.EditRole or not self.editable or not self.is_value_col(index.column()):
            return False
        if self._stale():
            return False
        if self._apply(index.row(), index.column() - len(self.parents), str(value)):
            self._commit()
            return True
        return False

    def _apply(self, r: int, j: int, text: str) -> bool:
        n = self.node
        idx = self.cfg(r)
        self.problem = ""
        if n.kind == UTILITY:
            v = M.parse_number(text)
            if v is None:
                self.problem = "That is not a number."
                return False
            if idx:
                n.table[idx] = v
            else:
                n.table = np.array(float(v))
                self._table = n.table
            return True
        parsed, self.problem = read_cell(text)
        if parsed is None:
            return False
        v, lo, hi = parsed
        rowv = n.table[idx].copy() if idx else n.table.copy()
        rowv[j] = v
        k = n.n
        other = None
        if k == 2:
            other = 1 - j
            rowv[other] = 1 - v
        elif k > 2 and j != k - 1:
            rest = 1 - (rowv.sum() - rowv[k - 1])
            if rest >= -1e-12:
                rowv[k - 1] = max(0.0, rest)
                other = k - 1
        if idx:
            n.table[idx] = rowv
        else:
            n.table[...] = rowv
        if lo is not None:
            if n.table_lo is None or n.table_lo.shape != n.table.shape:
                n.table_lo = np.full(n.table.shape, np.nan)
                n.table_hi = np.full(n.table.shape, np.nan)
            n.table_lo[idx + (j,)] = lo
            n.table_hi[idx + (j,)] = hi
            if other is not None:
                n.table_lo[idx + (other,)] = np.nan
                n.table_hi[idx + (other,)] = np.nan
        elif n.table_lo is not None and n.table_lo.shape == n.table.shape:
            cur_lo, cur_hi = n.table_lo[idx + (j,)], n.table_hi[idx + (j,)]
            if not np.isnan(cur_lo) and not (cur_lo <= v <= cur_hi):
                n.table_lo[idx + (j,)] = np.nan
                n.table_hi[idx + (j,)] = np.nan
        return True

    def _commit(self):
        n = self.node
        self.doc.net.touch_params(n)
        self._table = n.table
        if n.kind == CHANCE and n.def_type == DEF_TABLE:
            self._lo, self._hi = n.table_lo, n.table_hi
        if self.nrows:
            self.dataChanged.emit(self.index(0, 0), self.index(self.nrows - 1, self.columnCount() - 1))
        self.doc.commit("Edit table", "params", origin=self, merge=True)
        self.edited.emit()

    def set_block(self, r0: int, c0: int, rows: list[list[str]]) -> int:
        """Paste a block of text cells starting at (r0, c0). Returns the number of cells set."""
        if self._stale():
            return 0
        P = len(self.parents)
        done = 0
        for dr, cells in enumerate(rows):
            for dc, t in enumerate(cells):
                r, c = r0 + dr, c0 + dc
                if r < self.nrows and P <= c < self.columnCount() and t.strip():
                    if self._apply(r, c - P, t):
                        done += 1
        if done:
            self._commit()
        return done

    def normalize(self, rows=None):
        if self._stale():
            return
        n = self.node
        if n.kind != CHANCE or n.def_type != DEF_TABLE:
            return
        from ..core.model import normalize_rows
        if rows is None:
            n.table = normalize_rows(n.table)
        else:
            for r in rows:
                idx = self.cfg(r)
                if idx:
                    n.table[idx] = normalize_rows(n.table[idx])
                else:
                    n.table = normalize_rows(n.table)
        self._commit()

    def fill(self, rows, values):
        if self._stale():
            return
        n = self.node
        for r in rows:
            idx = self.cfg(r)
            if idx:
                n.table[idx] = values
            else:
                n.table[...] = values
        self._commit()

    def randomize(self, rows):
        """Put random probabilities (adding up to 100%) in the given rows: a quick way to get a table that is
        clearly a placeholder, or to try the network with arbitrary numbers."""
        if self._stale():
            return
        n = self.node
        rng = np.random.default_rng()
        for r in rows:
            v = rng.dirichlet(np.ones(n.n))
            idx = self.cfg(r)
            if idx:
                n.table[idx] = v
            else:
                n.table[...] = v
        self._commit()

    def clear_intervals(self):
        if self._stale():
            return
        n = self.node
        n.table_lo = n.table_hi = None
        self._commit()

    def link_source(self, cells, uid: str | None):
        if self._stale():
            return
        n = self.node
        for r, j in cells:
            key = f"{r}:{j}"
            if uid:
                n.param_sources[key] = uid
                s = n.source_by_uid(uid)
                if s is not None:
                    s.used = True
            else:
                n.param_sources.pop(key, None)
        self.doc.commit("Link number to source", "info", origin=self)
        if self.nrows:
            self.dataChanged.emit(self.index(0, 0), self.index(self.nrows - 1, self.columnCount() - 1))


class CptDelegate(QStyledItemDelegate):
    def paint(self, p: QPainter, option, index):
        kind = index.data(KIND_ROLE)
        r = QRectF(option.rect)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        p.save()
        if kind in ("parent", "repeat"):
            p.fillRect(r, QColor(T.BG))
            p.setPen(QColor(T.TEXT_3 if kind == "repeat" else T.TEXT_2))
            p.setFont(T.font(8.5, kind == "parent"))
            p.drawText(r.adjusted(8, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       p.fontMetrics().elidedText(str(index.data()), Qt.TextElideMode.ElideRight, int(r.width() - 12)))
        else:
            p.fillRect(r, QColor(T.ACCENT_SOFT if selected else T.PANEL))
            v = index.data(VALUE_ROLE)
            if kind in ("value", "bad") and v is not None and not math.isnan(v):
                bar = QRectF(r.left() + 1, r.bottom() - 4, max(0.0, (r.width() - 2) * min(1.0, max(0.0, v))), 3)
                p.fillRect(bar, QColor(T.BAD) if kind == "bad" else T.mix(T.BAR, "#FFFFFF", 0.5))
                ci = index.data(CI_ROLE)
                if ci:
                    x0 = r.left() + 1 + (r.width() - 2) * ci[0]
                    x1 = r.left() + 1 + (r.width() - 2) * ci[1]
                    p.setPen(QPen(QColor(T.TEXT_2), 1.2))
                    y = r.bottom() - 2.5
                    p.drawLine(int(x0), int(y), int(x1), int(y))
                    pc = bool(getattr(index.model(), "percent", False))
                    ci_text = (f"{fmt(ci[0] * 100, 3)}–{fmt(ci[1] * 100, 3)}%" if pc else f"{fmt(ci[0], 3)}–{fmt(ci[1], 3)}")
                    f9, f7 = QFontMetrics(T.font(9)), QFontMetrics(T.font(7))
                    if f7.horizontalAdvance(ci_text) + f9.horizontalAdvance(str(index.data())) + 20 <= r.width():
                        p.setPen(QColor(T.TEXT_3))
                        p.setFont(T.font(7))
                        p.drawText(r.adjusted(5, 1, -4, -5), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, ci_text)
            p.setPen(QColor(T.BAD if kind == "bad" else T.TEXT_3 if kind == "blank" else T.TEXT))
            p.setFont(T.font(9))
            p.drawText(r.adjusted(4, 0, -7, -3), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, str(index.data()))
        p.setPen(QColor(T.GRID))
        p.drawLine(r.bottomLeft(), r.bottomRight())
        p.drawLine(r.topRight(), r.bottomRight())
        if selected and option.state & QStyle.StateFlag.State_HasFocus:
            p.setPen(QPen(QColor(T.ACCENT), 1.4))
            p.drawRect(r.adjusted(1, 1, -1, -1))
        p.restore()

    def createEditor(self, parent, option, index):
        e = QLineEdit(parent)
        e.setAlignment(Qt.AlignmentFlag.AlignRight)
        e.setStyleSheet(f"QLineEdit {{ border: 1.5px solid {T.ACCENT}; border-radius: 0; padding: 0 5px; background: white; }}")
        return e

    def setEditorData(self, editor, index):
        editor.setText(str(index.data(Qt.ItemDataRole.EditRole)))
        editor.selectAll()

    def updateEditorGeometry(self, editor, option, index):
        """Give a long entry (a value with its interval) room: the box grows to the left over the parent columns."""
        r = option.rect
        need = editor.fontMetrics().horizontalAdvance(editor.text() or "") + 34
        w = max(r.width(), min(need, 230))
        x = max(0, r.right() + 1 - w)
        editor.setGeometry(x, r.top(), min(w, r.right() + 1 - x), r.height())

    def setModelData(self, editor, model, index):
        doc = getattr(model, "doc", None)
        typed = editor.text()
        if model.setData(index, typed):
            if doc is not None:
                # a refusal shown for the entry before this one no longer applies; a bare number above 1
                # was read as a percentage, and the user is told so
                one = _NUM.findall(typed)
                node = getattr(model, "node", None)
                if (len(one) == 1 and "%" not in typed and "/" not in typed and float(one[0]) > 1
                        and node is not None and node.kind == CHANCE):
                    doc.message.emit(f"{typed.strip()} was read as {typed.strip()}%. A number above 1 is taken as a "
                                     "percentage; type 0.5 or 50% for a half.")
                elif getattr(model, "_refused", ""):
                    doc.message.emit("")
            model._refused = ""
            return
        if True:
            beep()
            why = getattr(model, "problem", "") or "That entry was not understood."
            view = self.parent()
            if isinstance(view, QAbstractItemView):
                at = view.viewport().mapToGlobal(view.visualRect(index).bottomLeft())
                QToolTip.showText(at, why, view, view.visualRect(index), 6000)
            model._refused = why
            if doc is not None:
                doc.message.emit(why)

    def sizeHint(self, option, index):
        return QSize(84, 26)


class CptView(QTableView):
    """The table widget, with copy / paste, fill and source linking."""
    measure_requested = Signal()

    def __init__(self, doc, nid: str, editable: bool = True, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.m = CptModel(doc, nid, editable, self)
        self.setModel(self.m)
        self.setItemDelegate(CptDelegate(self))
        self.setShowGrid(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(26)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().setMinimumSectionSize(56)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.AnyKeyPressed
                             | QAbstractItemView.EditTrigger.EditKeyPressed | QAbstractItemView.EditTrigger.SelectedClicked)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setTabKeyNavigation(True)
        self.m.edited.connect(self._after_edit)
        self.size_columns()

    def _after_edit(self):
        """The first interval typed into a table makes its number columns wider, so both fit."""
        n = self.m.node
        has = n is not None and n.kind == CHANCE and n.def_type == DEF_TABLE and n.has_uncertainty()
        if has != getattr(self, "_has_ci", False):
            self.size_columns()

    def size_columns(self):
        P = len(self.m.parents)
        fm = self.fontMetrics()
        n = self.m.node
        has_ci = n is not None and n.kind == CHANCE and n.def_type == DEF_TABLE and n.has_uncertainty()
        self._has_ci = has_ci
        nat = []
        for c in range(self.m.columnCount()):
            title = str(self.m.headerData(c, Qt.Orientation.Horizontal) or "")
            w = fm.horizontalAdvance(title) + 26
            if c < P:
                w = max(w, max((fm.horizontalAdvance(s.label or s.name) for s in self.m.parents[c].states), default=30) + 22)
                nat.append(max(64, min(170, w)))
            else:
                nat.append(max(84, min(150, w)))
        self._natural = nat
        self._fit_columns()

    def _fit_columns(self):
        """Use spare width for the number columns, so a small table does not huddle on the left."""
        nat = getattr(self, "_natural", None)
        if not nat:
            return
        P = len(self.m.parents)
        n_val = len(nat) - P
        spare = self.viewport().width() - sum(nat) - 2
        extra = min(110, spare // n_val) if n_val > 0 and spare > 0 else 0
        for c, w in enumerate(nat):
            self.setColumnWidth(c, w + (extra if c >= P else 0))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit_columns()

    def reload(self):
        self.m.reload()
        self.size_columns()
        self.updateGeometry()

    def ideal_height(self, max_rows: int = 12) -> int:
        rows = min(self.m.nrows, max_rows)
        h = self.horizontalHeader().sizeHint().height() + rows * 26 + 4
        if self.m.nrows > max_rows:
            h += 4
        return h + (12 if self.horizontalScrollBar().isVisible() else 0)

    # ---- selection helpers
    def selected_value_cells(self):
        P = len(self.m.parents)
        return [(i.row(), i.column() - P) for i in self.selectedIndexes() if i.column() >= P]

    def selected_rows(self):
        return sorted({i.row() for i in self.selectedIndexes()})

    def keyPressEvent(self, ev):
        if ev.matches(QKeySequence.StandardKey.Copy):
            self.copy()
            return
        if ev.matches(QKeySequence.StandardKey.Paste):
            self.paste()
            return
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.state() != QAbstractItemView.State.EditingState:
            idx = self.currentIndex()
            if idx.isValid() and idx.row() + 1 < self.m.nrows:
                self.setCurrentIndex(self.m.index(idx.row() + 1, idx.column()))
            return
        super().keyPressEvent(ev)

    def copy(self):
        idxs = self.selectedIndexes()
        if not idxs:
            return
        r0, r1 = min(i.row() for i in idxs), max(i.row() for i in idxs)
        c0, c1 = min(i.column() for i in idxs), max(i.column() for i in idxs)
        lines = []
        P = len(self.m.parents)
        for r in range(r0, r1 + 1):
            cells = []
            for c in range(c0, c1 + 1):
                idx = self.m.index(r, c)
                cells.append(str(idx.data()) if c < P else fmt(idx.data(VALUE_ROLE), 8))
            lines.append("\t".join(cells))
        QGuiApplication.clipboard().setText("\n".join(lines))

    def paste(self):
        if not self.m.editable:
            return
        text = QGuiApplication.clipboard().text()
        if not text.strip():
            return
        rows = [ln.split("\t") for ln in text.replace("\r\n", "\n").rstrip("\n").split("\n")]
        idx = self.currentIndex()
        r0 = idx.row() if idx.isValid() else 0
        c0 = max(idx.column() if idx.isValid() else 0, len(self.m.parents))
        if len(rows) == 1 and len(rows[0]) == 1 and len(self.selectedIndexes()) > 1:
            if self.m._stale():
                return
            for i in self.selectedIndexes():
                if self.m.is_value_col(i.column()):
                    self.m._apply(i.row(), i.column() - len(self.m.parents), rows[0][0])
            self.m._commit()
            return
        self.m.set_block(r0, c0, rows)

    def contextMenuEvent(self, ev):
        m = QMenu(self)
        n = self.m.node
        m.addAction("Copy", self.copy)
        if self.m.editable:
            m.addAction("Paste", self.paste)
            if n is not None and n.kind == CHANCE:
                m.addSeparator()
                rows = self.selected_rows()
                m.addAction("Make selected rows add up to 100%", lambda: self.m.normalize(rows))
                m.addAction("Spread evenly in selected rows", lambda: self.m.fill(rows, np.full(n.n, 1.0 / n.n)))
                m.addAction("Random numbers in selected rows", lambda: self.m.randomize(rows))
                m.addAction("From a reported measure…", self.measure_requested.emit)
                cells = self.selected_value_cells()
                if cells and n.sources:
                    sm = m.addMenu("This number comes from")
                    for s in n.sources:
                        sm.addAction((s.label() + "  " + s.short()).strip(), lambda uid=s.uid: self.m.link_source(cells, uid))
                    sm.addSeparator()
                    sm.addAction("No source", lambda: self.m.link_source(cells, None))
                if n.table_lo is not None:
                    m.addAction("Remove all 95% intervals", self.m.clear_intervals)
        m.addSeparator()
        act = m.addAction("Show as percentages")
        act.setCheckable(True)
        act.setChecked(self.m.percent)
        act.toggled.connect(self.set_percent)
        m.exec(ev.globalPos())

    def set_percent(self, on: bool):
        self.m.percent = on
        self.viewport().update()


# ------------------------------------------------------------------ "from a reported measure"

class MeasureDialog(QDialog):
    """Fill a table from a number as a paper reports it. The reported number is kept as a source."""

    def __init__(self, doc, nid: str, row_hint: int = 0, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.nid = nid
        n = doc.net.nodes[nid]
        self.setWindowTitle(f"Fill in from a reported measure: {n.name}")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addWidget(row(QLabel("What does the paper report?"), HelpButton("measure"), None))
        self.kind = QComboBox()
        self.single_binary_parent = len(n.parents) == 1 and doc.net.nodes[n.parents[0]].n == 2 and n.n == 2
        self.kind.addItem("Events out of a total (for example 37 of 120)", "counts")
        self.kind.addItem("A percentage with its 95% interval", "percent")
        if self.single_binary_parent:
            self.kind.addItem("Sensitivity and specificity of a test", "senspec")
            self.kind.addItem("Likelihood ratios (LR+ and LR−)", "lr")
            self.kind.addItem("Odds ratio, with the risk in the unexposed", "or")
            self.kind.addItem("Relative risk, with the risk in the unexposed", "rr")
        lay.addWidget(self.kind)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack)
        self.rowbox = QComboBox()
        m = CptModel(doc, nid, False)
        for r in range(min(m.nrows, 512)):
            cond = ", ".join(f"{p.name} = {p.states[i].name}" for p, i in zip(m.parents, m.cfg(r)))
            self.rowbox.addItem(cond or "(no parents)", r)
        self.rowbox.setCurrentIndex(min(row_hint, self.rowbox.count() - 1))
        self.statebox = QComboBox()
        for s in n.states:
            self.statebox.addItem(s.name)

        def page(*rows_):
            w = QWidget()
            f = QFormLayout(w)
            f.setContentsMargins(0, 0, 0, 0)
            for a, b in rows_:
                f.addRow(a, b)
            self.stack.addWidget(w)
            return w
        self.e_events, self.e_total = NumberEdit(width=90), NumberEdit(width=90)
        self.p_val, self.p_lo, self.p_hi = NumberEdit(True, width=90), NumberEdit(True, width=90), NumberEdit(True, width=90)
        self.sens, self.spec = NumberEdit(True, width=90), NumberEdit(True, width=90)
        self.sens_lo, self.sens_hi = NumberEdit(True, "low", 70), NumberEdit(True, "high", 70)
        self.spec_lo, self.spec_hi = NumberEdit(True, "low", 70), NumberEdit(True, "high", 70)
        self.lrp, self.lrn = NumberEdit(width=90), NumberEdit(width=90)
        self.ratio, self.base = NumberEdit(width=90), NumberEdit(True, width=90)
        self.ratio2, self.base2 = NumberEdit(width=90), NumberEdit(True, width=90)
        where = row(QLabel("Row"), self.rowbox, QLabel("State"), self.statebox, None)
        self.where = where
        page(("Events", self.e_events), ("Total", self.e_total))
        page(("Value", self.p_val), ("95% interval", row(self.p_lo, "to", self.p_hi, None)))
        if self.single_binary_parent:
            par = doc.net.nodes[n.parents[0]]
            page((f"Sensitivity: {n.states[0].name} when {par.name} = {par.states[0].name}", self.sens),
                 ("95% interval", row(self.sens_lo, "to", self.sens_hi, None)),
                 (f"Specificity: {n.states[1].name} when {par.name} = {par.states[1].name}", self.spec),
                 ("95% interval", row(self.spec_lo, "to", self.spec_hi, None)))
            page(("LR+", self.lrp), ("LR−", self.lrn))
            page((f"Risk of {n.states[0].name} when {par.name} = {par.states[1].name}", self.base), ("Odds ratio", self.ratio))
            page((f"Risk of {n.states[0].name} when {par.name} = {par.states[1].name}", self.base2), ("Relative risk", self.ratio2))
        lay.addWidget(where)
        self.preview = reading("")
        lay.addWidget(self.preview)
        self.keep = QCheckBox("Also record the reported number as a source on this node")
        self.keep.setChecked(True)
        lay.addWidget(self.keep)
        self.cite = QLineEdit()
        self.cite.setPlaceholderText("Citation or paper ID (optional)")
        lay.addWidget(self.cite)
        lay.addWidget(hint("The reported number is stored as written. The table gets the probabilities it implies."))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Fill in")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        for e in (self.e_events, self.e_total, self.p_val, self.p_lo, self.p_hi, self.sens, self.spec, self.lrp, self.lrn,
                  self.ratio, self.base, self.ratio2, self.base2, self.sens_lo, self.sens_hi, self.spec_lo, self.spec_hi):
            e.textChanged.connect(lambda _t: self._update())
        self._kind_changed()

    def _kind_changed(self):
        self.stack.setCurrentIndex(self.kind.currentIndex())
        self.where.setVisible(self.kind.currentData() in ("counts", "percent"))
        self._update()

    @staticmethod
    def _num(edit, prob=False):
        t = edit.text().strip()
        if not t:
            return None
        return M.parse_probability(t) if prob else M.parse_number(t)

    def compute(self):
        """-> (list of (row, state, value, lo, hi), sources [(measure, value, lo, hi)], explanation) or None."""
        k = self.kind.currentData()
        r, j = self.rowbox.currentData() or 0, self.statebox.currentIndex()
        f3 = lambda x: fmt(x * 100, 3) + "%"
        if k == "counts":
            e, t = self._num(self.e_events), self._num(self.e_total)
            if e is None or t is None or t <= 0 or e > t or e < 0:
                return None
            lo, hi = M.wilson_interval(e, t)
            return ([(r, j, e / t, lo, hi)], [("Other", f"{fmt(e)}/{fmt(t)}", "", "")],
                    f"{fmt(e)} of {fmt(t)} is {f3(e / t)}, with a 95% interval of {f3(lo)} to {f3(hi)}.")
        if k == "percent":
            v, lo, hi = self._num(self.p_val, True), self._num(self.p_lo, True), self._num(self.p_hi, True)
            if v is None or not (0 <= v <= 1):
                return None
            if lo is None or hi is None or not (lo <= v <= hi):
                lo = hi = None
            return ([(r, j, v, lo, hi)], [("Prevalence", self.p_val.text(), self.p_lo.text(), self.p_hi.text())],
                    f"The cell becomes {f3(v)}" + (f" with a 95% interval of {f3(lo)} to {f3(hi)}." if lo is not None else "."))
        if k in ("senspec", "lr"):
            if k == "senspec":
                se, sp = self._num(self.sens, True), self._num(self.spec, True)
                srcs = [("Sensitivity", self.sens.text(), self.sens_lo.text(), self.sens_hi.text()),
                        ("Specificity", self.spec.text(), self.spec_lo.text(), self.spec_hi.text())]
            else:
                a, b = self._num(self.lrp), self._num(self.lrn)
                if a is None or b is None or a <= 1 or not (0 <= b < 1):
                    return None
                se, sp = M.sens_spec_from_lr(a, b)
                srcs = [("LR+", self.lrp.text(), "", ""), ("LR-", self.lrn.text(), "", "")]
            if se is None or sp is None or not (0 <= se <= 1) or not (0 <= sp <= 1):
                return None
            se_lo, se_hi = self._num(self.sens_lo, True), self._num(self.sens_hi, True)
            sp_lo, sp_hi = self._num(self.spec_lo, True), self._num(self.spec_hi, True)
            if k == "lr" or se_lo is None or se_hi is None or not (se_lo <= se <= se_hi):
                se_lo = se_hi = None
            if k == "lr" or sp_lo is None or sp_hi is None or not (sp_lo <= sp <= sp_hi):
                sp_lo = sp_hi = None
            return ([(0, 0, se, se_lo, se_hi), (1, 1, sp, sp_lo, sp_hi)], srcs,
                    f"Sensitivity {f3(se)}, specificity {f3(sp)}. False positives {f3(1 - sp)}, false negatives {f3(1 - se)}.")
        if k in ("or", "rr"):
            base = self._num(self.base if k == "or" else self.base2, True)
            ratio = self._num(self.ratio if k == "or" else self.ratio2)
            if base is None or ratio is None or not (0 < base < 1) or ratio <= 0:
                return None
            p1 = M.apply_or(base, ratio) if k == "or" else M.apply_rr(base, ratio)
            name = "OR" if k == "or" else "RR"
            return ([(0, 0, p1, None, None), (1, 0, base, None, None)],
                    [(name, (self.ratio if k == "or" else self.ratio2).text(), "", "")],
                    f"Without the factor {f3(base)}; with {name} {fmt(ratio)} the risk with it is {f3(p1)}. "
                    "To keep the ratio itself in the model, use the Risk factors definition instead.")
        return None

    def _update(self):
        res = self.compute()
        self.preview.setText(res[2] if res else "Fill in the numbers above to see what the table will get.")

    def _accept(self):
        res = self.compute()
        if res is None:
            beep()
            return
        cells, srcs, _ = res
        n = self.doc.net.nodes[self.nid]
        m = CptModel(self.doc, self.nid, True)
        uid = None
        if self.keep.isChecked():
            for measure, value, lo, hi in srcs:
                s = Source(citation=self.cite.text().strip(), measure=measure, value=value.strip(), ci_low=lo.strip(),
                           ci_high=hi.strip(), used=True)
                n.sources.append(s)
                uid = uid or s.uid
        for r, j, v, lo, hi in cells:
            text = fmt(v, 8) if lo is None else f"{fmt(v, 8)} ({fmt(lo, 8)}-{fmt(hi, 8)})"
            m._apply(r, j, text)
            if uid:
                n.param_sources[f"{r}:{j}"] = uid
        self.doc.net.touch_params(n)
        self.doc.commit("Fill in from a reported measure", "params")
        self.accept()
