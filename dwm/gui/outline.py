"""Side panels and overlays of the main window: the outline tree, the saved-node library,
the minimap, the search / command palette and the welcome screen."""
from __future__ import annotations

import json
import os
import time

from PySide6.QtCore import QEvent, QEventLoop, QMimeData, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QLineEdit, QListWidget, QStyle, QStyledItemDelegate, QListWidgetItem, QToolButton,
                               QMenu, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..core import find as FD
from ..core.model import CHANCE, DECISION, UTILITY
from .. import APP_NAME, FULL_NAME
from . import theme as T
from .signs import LOW
from .document import CLIP_MIME, app_data_dir
from .knowledge import outside
from .widgets import HelpButton, natural_key, ask_text, button, hint, row

ID_ROLE = Qt.ItemDataRole.UserRole
KIND_ROLE = Qt.ItemDataRole.UserRole + 1

LAZY_NODES = 5000       # from this many nodes on, a section's nodes are listed when the section is opened
LIST_LIMIT = 3000       # at most this many nodes are listed in one place of the outline


# ------------------------------------------------------------------ outline

class OutlinePanel(QWidget):
    node_chosen = Signal(str)
    submodel_chosen = Signal(str)
    node_menu = Signal(str, object)

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(lambda _t: self.rebuild())
        lay.addWidget(self.filter)
        self.kind = QComboBox()             # shown once something says what type it is
        self.kind.setToolTip("Show one evidence type only")
        self.kind.activated.connect(lambda _i: self._timer.start())
        self.kind.hide()
        lay.addWidget(self.kind)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemExpanded.connect(self._expanded)
        self._pending = {}          # section id -> (item, its nodes) not listed yet (large networks)
        self._ev_marks = None
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.tree, 1)
        self.count = QLabel()
        self.count.setProperty("role", "hint")
        lay.addWidget(self.count)
        self._items = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self.rebuild)
        doc.changed.connect(self._changed)

    def _changed(self, kind, origin):
        if origin == "canvas-move":
            return
        if kind in ("structure", "all", "look", "info"):
            self._timer.start()
        elif kind == "evidence":
            self.update_marks()

    def _icon(self, n):
        ev = self.doc.net.evidence.get(n.id)
        col = T.TEXT_2
        if ev:
            col = T.INTERVENE if ev.get("kind") == "do" else T.EVIDENCE
        elif n.target:
            col = T.ACCENT
        name = "target" if n.target and not ev else {CHANCE: "chance", DECISION: "decision", UTILITY: "utility"}[n.kind]
        return T.icon(name, col, 15)

    def rebuild(self):
        net = self.doc.net
        words = self.filter.text().lower().split()
        only = self._fill_kinds()
        expanded = {it.data(0, ID_ROLE) for it in self._all_items() if it.data(0, KIND_ROLE) == "sub" and it.isExpanded()}
        first = not self._items and not self._pending
        lazy = len(net.nodes) >= LAZY_NODES
        self.tree.setUpdatesEnabled(False)
        self.tree.blockSignals(True)
        self.tree.clear()
        self._items = {}
        self._pending = {}

        def match(n):
            if only is not None and not (n.evidence_type.lower() == only or only == "\0" and self._weak(n.id)):
                return False
            if not words:
                return True
            blob = f"{n.name} {n.id} {' '.join(n.tags)} {n.status} {n.icd10} {n.evidence_type}".lower()
            return all(w in blob for w in words)
        kids: dict[str, list] = {}
        for s in net.submodels.values():
            kids.setdefault(s.parent, []).append(s)
        by_sub: dict[str, list] = {}
        shown = 0
        for n in net.nodes.values():
            if match(n):
                by_sub.setdefault(n.submodel, []).append(n)
                shown += 1
        opened = []

        def add(parent_item, sub_id):
            total = 0
            for s in sorted(kids.get(sub_id, []), key=lambda s: natural_key(s.name)):
                it = QTreeWidgetItem([s.name])
                it.setData(0, ID_ROLE, s.id)
                it.setData(0, KIND_ROLE, "sub")
                it.setIcon(0, T.icon("submodel", s.color or T.TEXT_2, 15))
                f = it.font(0)
                f.setBold(True)
                it.setFont(0, f)
                cnt = add(it, s.id)
                if cnt == 0 and (words or only is not None):
                    continue
                it.setText(0, f"{s.name}  ({cnt})")
                (parent_item.addChild(it) if parent_item is not None else self.tree.addTopLevelItem(it))
                if bool(words) or s.id in expanded or (first and len(net.nodes) <= 60):
                    opened.append(it)
                total += cnt
            mine = by_sub.get(sub_id, [])
            if lazy and parent_item is not None and mine:
                self._pending[sub_id] = (parent_item, mine)     # listed when the section is opened
                parent_item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
                return total + len(mine)
            self._list_nodes(parent_item, mine)
            return total + len(mine)
        add(None, "")
        self.tree.blockSignals(False)
        for it in opened:
            self._expanded(it)
            it.setExpanded(True)
        self.tree.setUpdatesEnabled(True)
        self._ev_marks = {nid: ev.get("kind", "hard") for nid, ev in net.evidence.items()}
        total = len(net.nodes)
        self.count.setText(f"{shown:,} of {total:,} nodes" if words or only is not None else f"{total:,} node{'s' if total != 1 else ''}"
                           + (f" in {len(net.submodels)} section{'s' if len(net.submodels) != 1 else ''}" if net.submodels else ""))

    def _weak(self, nid) -> bool:
        return self.doc.standing(nid) in ("unknown", "guess")

    def _fill_kinds(self) -> str | None:
        """The evidence types there are, with how many nodes each has. -> the chosen one in small letters, or None."""
        counts: dict[str, int] = {}
        names: dict[str, str] = {}
        for n in self.doc.net.nodes.values():
            t = n.evidence_type.strip()
            if t:
                names.setdefault(t.lower(), t)
                counts[t.lower()] = counts.get(t.lower(), 0) + 1
        was = self.kind.currentData()
        self.kind.blockSignals(True)
        self.kind.clear()
        self.kind.addItem("Every evidence type", None)
        for t in sorted(counts):
            self.kind.addItem(f"{names[t]} ({counts[t]:,})", t)
        self.kind.addItem("Not known or a guess", "\0")
        i = self.kind.findData(was)
        self.kind.setCurrentIndex(max(0, i))
        self.kind.blockSignals(False)
        self.kind.setVisible(bool(counts))
        return self.kind.currentData() if counts else None

    def _list_nodes(self, parent_item, nodes):
        nodes = sorted(nodes, key=lambda n: natural_key(n.name))
        more = len(nodes) - LIST_LIMIT
        for n in nodes[:LIST_LIMIT]:
            it = QTreeWidgetItem([n.name])
            it.setData(0, ID_ROLE, n.id)
            it.setData(0, KIND_ROLE, "node")
            it.setIcon(0, self._icon(n))
            tip = n.id + (f"\n{n.evidence_type}" if n.evidence_type else "") + (f"\n{n.description}" if n.description else "") + (f"\nTags: {', '.join(n.tags)}" if n.tags else "")
            it.setToolTip(0, tip)
            (parent_item.addChild(it) if parent_item is not None else self.tree.addTopLevelItem(it))
            self._items[n.id] = it
        if more > 0:
            it = QTreeWidgetItem([f"… and {more:,} more. Type in the filter above to find a node."])
            it.setData(0, KIND_ROLE, "more")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            (parent_item.addChild(it) if parent_item is not None else self.tree.addTopLevelItem(it))

    def _expanded(self, it):
        """List a section's nodes the first time it is opened (large networks)."""
        if it is None or it.data(0, KIND_ROLE) != "sub":
            return
        entry = self._pending.pop(it.data(0, ID_ROLE), None)
        if entry is not None:
            self._list_nodes(entry[0], entry[1])

    def _all_items(self):
        out = []
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop()
            out.append(it)
            stack.extend(it.child(i) for i in range(it.childCount()))
        return out

    def update_marks(self):
        """Refresh the icons of the nodes whose finding changed (not of every node)."""
        net = self.doc.net
        now = {nid: ev.get("kind", "hard") for nid, ev in net.evidence.items()}
        old = self._ev_marks
        self._ev_marks = now
        ids = self._items.keys() if old is None else {i for i in set(now) | set(old) if now.get(i) != old.get(i)}
        for nid in ids:
            n = net.nodes.get(nid)
            it = self._items.get(nid)
            if n is not None and it is not None:
                it.setIcon(0, self._icon(n))

    def reveal(self, nid):
        if nid is None:
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(None)
            self.tree.clearSelection()
            self.tree.blockSignals(False)
            return
        it = self._items.get(nid)
        if it is None and self._pending:              # its section has not been opened yet
            n = self.doc.net.nodes.get(nid)
            if n is not None and n.submodel in self._pending:
                self._expanded(self._pending[n.submodel][0])
                it = self._items.get(nid)
        if it is not None:
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(it)
            self.tree.scrollToItem(it)
            self.tree.blockSignals(False)

    def _clicked(self, it, _col):
        if it.data(0, KIND_ROLE) == "node":
            self.node_chosen.emit(it.data(0, ID_ROLE))
        else:
            self.submodel_chosen.emit(it.data(0, ID_ROLE))

    def _menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is not None and it.data(0, KIND_ROLE) == "node":
            self.node_chosen.emit(it.data(0, ID_ROLE))
            self.node_menu.emit(it.data(0, ID_ROLE), self.tree.viewport().mapToGlobal(pos))


# ------------------------------------------------------------------ saved nodes

class LibraryPanel(QWidget):
    insert_requested = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        lay.addWidget(row(hint("Saved for reuse"), HelpButton("nodelib"), spacing=2))
        self.list = _DragList(self)
        self.list.itemDoubleClicked.connect(lambda it: self.insert_requested.emit(self.entries[self.list.row(it)]["payload"]))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.list, 1)
        lay.addWidget(hint("Drag onto the canvas"))
        self.entries = []
        self.load()

    @staticmethod
    def path():
        return os.path.join(app_data_dir(), "saved_nodes.json")

    def load(self):
        try:
            with open(self.path(), encoding="utf-8") as f:
                self.entries = json.load(f)
        except (OSError, ValueError):
            self.entries = []
        self.list.clear()
        for e in self.entries:
            n = len(e["payload"].get("nodes", []))
            it = QListWidgetItem(T.icon("star", T.WARN, 15), e["name"] + (f"  ({n} nodes)" if n > 1 else ""))
            it.setToolTip(", ".join(d.get("name", d["id"]) for d in e["payload"].get("nodes", [])[:12]))
            self.list.addItem(it)

    def _write(self):
        try:
            with open(self.path(), "w", encoding="utf-8") as f:
                json.dump(self.entries, f)
        except OSError:
            pass

    def add(self, name: str, payload: dict):
        self.entries.insert(0, {"name": name, "payload": payload, "saved": time.strftime("%Y-%m-%d %H:%M")})
        self._write()
        self.load()

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        if it is None:
            return
        i = self.list.row(it)
        m = QMenu(self)
        m.addAction("Insert", lambda: self.insert_requested.emit(self.entries[i]["payload"]))
        m.addAction("Rename…", lambda: self._rename(i))
        m.addAction("Remove from library", lambda: self._remove(i))
        m.exec(self.list.mapToGlobal(pos))

    def _rename(self, i):
        t = ask_text(self, "Rename", "Name in the library:", self.entries[i]["name"])
        if t and t.strip():
            self.entries[i]["name"] = t.strip()
            self._write()
            self.load()

    def _remove(self, i):
        del self.entries[i]
        self._write()
        self.load()


class _DragList(QListWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setDragEnabled(True)

    def mimeData(self, items):
        md = QMimeData()
        if items:
            payload = self.panel.entries[self.row(items[0])]["payload"]
            md.setData(CLIP_MIME, json.dumps(payload).encode("utf-8"))
        return md


# ------------------------------------------------------------------ minimap

class MiniMap(QWidget):
    """A small overview in a corner of the canvas. Click or drag to move the view.

    It stays closed until its button, beside the key, is pressed: open, it hides a part of the network."""
    toggled = Signal()

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.setFixedSize(190, 128)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Overview. Click or drag to move around.")
        self._bounds = QRectF()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._tick)
        self.enabled = False
        self.asked = False              # switched on by hand: then it also shows on a low canvas
        self._corner = (1, 1)           # right, bottom
        self.button = QToolButton(view)
        self.button.setObjectName("mapbutton")
        self.button.setText("Map")
        self.button.setCheckable(True)
        self.button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setToolTip("Overview map: part of the network is out of sight")
        self.button.setFixedSize(46, 24)
        self.button.clicked.connect(self.toggled)
        self.button.hide()
        self.hide()
        # bound methods, not lambdas: Qt drops these connections by itself when the map is destroyed with its window
        view.horizontalScrollBar().valueChanged.connect(self._kick)
        view.verticalScrollBar().valueChanged.connect(self._kick)
        view.zoom_changed.connect(self._kick)
        view.scene().changed.connect(self._kick)

    def _kick(self, *_args):
        try:
            self._timer.start()
        except RuntimeError:        # the window is closing and the timer is already gone
            pass

    def set_enabled(self, on: bool):
        self.enabled = bool(on)
        self._tick()

    def _tick(self):
        """The map only earns its space when part of the network is out of sight."""
        vp = self.view.viewport().size()
        room = vp.width() >= 2.5 * self.width() and vp.height() >= 2 * self.height()
        useful = room and self._something_hidden()
        self.button.setChecked(self.enabled)
        if useful != self.button.isVisibleTo(self.view):
            self.button.setVisible(useful)
        g = self.view.viewport().geometry()
        self.button.move(g.right() - self.button.width() - 12, g.top() + self.view.tall() - self.button.height() - 5)
        want = self.enabled and useful and (self.asked or self.view.tall() >= LOW)      # never cover a small canvas
        if want:
            self._settle()
            self.update()
        if want != self.isVisibleTo(self.view):
            self.setVisible(want)

    def _settle(self):
        """Into the corner where it hides the fewest nodes; it stays where it is unless another one is better."""
        g = self.view.viewport().geometry()
        boxes = [self.view.mapFromScene(i.sceneBoundingRect()).boundingRect().translated(g.topLeft()) for i in self._boxes()]

        def place(corner):
            return QRect(g.right() - self.width() - 12 if corner[0] else g.left() + 12,
                         g.bottom() - self.height() - 12 if corner[1] else g.top() + 12, self.width(), self.height())

        def hidden(corner):
            at = place(corner)
            return sum(at.intersects(b) for b in boxes)
        if not self.underMouse():               # not away from under a drag
            order = [self._corner] + [c for c in ((1, 1), (1, 0), (0, 1), (0, 0)) if c != self._corner]
            self._corner = min(order, key=hidden)
        self.move(place(self._corner).topLeft())

    def _something_hidden(self) -> bool:
        vis = self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        for it in self._boxes():
            if not vis.contains(it.sceneBoundingRect()):
                return True
        return False

    def place(self):
        self._tick()

    def _boxes(self):
        from .canvas import BoxItem
        return [i for i in self.view.scene().ctx.items.values() if isinstance(i, BoxItem)]

    def _map(self):
        items = self._boxes()
        r = QRectF()
        for it in items:
            r = r.united(it.sceneBoundingRect())
        vis = self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        r = r.united(vis) if not r.isNull() else vis
        r = r.adjusted(-30, -30, 30, 30)
        s = min((self.width() - 8) / max(1.0, r.width()), (self.height() - 8) / max(1.0, r.height()))
        ox = (self.width() - r.width() * s) / 2 - r.left() * s
        oy = (self.height() - r.height() * s) / 2 - r.top() * s
        return items, vis, s, ox, oy

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(T.BORDER_STRONG), 1))
        p.setBrush(T.qc(T.PANEL, 235))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        items, vis, s, ox, oy = self._map()
        net = self.view.scene().ctx.net
        p.setPen(Qt.PenStyle.NoPen)
        for it in items:
            r = it.sceneBoundingRect()
            rr = QRectF(r.left() * s + ox, r.top() * s + oy, max(2.0, r.width() * s), max(1.5, r.height() * s))
            nid = getattr(it, "nid", None)
            col = QColor(T.BAR_CALM)
            if nid is not None:
                e = net.evidence.get(nid)
                if e:
                    col = QColor(T.INTERVENE if e.get("kind") == "do" else T.EVIDENCE)
                elif net.nodes[nid].target:
                    col = QColor(T.ACCENT)
            else:
                col = QColor(T.SECTION)
            if it.isSelected():
                col = QColor(T.ACCENT_DARK)
            p.setBrush(col)
            p.drawRect(rr)
        p.setBrush(T.qc(T.ACCENT, 28))
        p.setPen(QPen(QColor(T.ACCENT), 1.2))
        p.drawRect(QRectF(vis.left() * s + ox, vis.top() * s + oy, vis.width() * s, vis.height() * s))

    def _go(self, pos):
        _, _, s, ox, oy = self._map()
        self.view.centerOn(QPointF((pos.x() - ox) / s, (pos.y() - oy) / s))

    def mousePressEvent(self, ev):
        self._go(ev.position())

    def mouseMoveEvent(self, ev):
        if ev.buttons() & Qt.MouseButton.LeftButton:
            self._go(ev.position())


# ------------------------------------------------------------------ search and commands

RIGHT_ROLE = Qt.ItemDataRole.UserRole + 31
BUTTONS_ROLE = Qt.ItemDataRole.UserRole + 32


class TwoLineDelegate(QStyledItemDelegate):
    """List rows with a title, an optional gray second line, and optional text on the right (a shortcut)."""

    def sizeHint(self, opt, idx):
        text = idx.data() or ""
        return QSize(200, 46 if "\n" in text else 30)

    def paint(self, p, opt, idx):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(opt.rect).adjusted(2, 1, -2, -1)
        if opt.state & QStyle.StateFlag.State_Selected:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.ACCENT_SOFT))
            p.drawRoundedRect(r, 5, 5)
        elif opt.state & QStyle.StateFlag.State_MouseOver:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.ROW_HOVER))
            p.drawRoundedRect(r, 5, 5)
        x = r.left() + 9
        icon = idx.data(Qt.ItemDataRole.DecorationRole)
        if icon is not None and not icon.isNull():
            icon.paint(p, int(x), int(r.center().y() - 8), 16, 16)
            x += 26
        right = idx.data(RIGHT_ROLE) or ""
        rw = 0
        if right:
            p.setFont(T.font(8.5))
            rw = p.fontMetrics().horizontalAdvance(right) + 14
            p.setPen(QColor(T.TEXT_3))
            p.drawText(QRectF(r.right() - rw, r.top(), rw - 8, r.height()),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, right)
        title, _, sub = (idx.data() or "").partition("\n")
        rw += int(idx.data(BUTTONS_ROLE) or 0)          # room for the state buttons that lie on top
        w = r.right() - x - rw - 6
        if sub:
            p.setFont(T.font(9.5, True))
            p.setPen(QColor(T.TEXT))
            fm = p.fontMetrics()
            p.drawText(QRectF(x, r.top() + 4, w, 19), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(title, Qt.TextElideMode.ElideRight, int(w)))
            p.setFont(T.font(8.5))
            p.setPen(QColor(T.TEXT_2))
            fm = p.fontMetrics()
            p.drawText(QRectF(x, r.top() + 22, w, 17), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(sub.replace("\n", " "), Qt.TextElideMode.ElideRight, int(w)))
        else:
            p.setFont(T.font(9.5))
            p.setPen(QColor(T.TEXT))
            fm = p.fontMetrics()
            p.drawText(QRectF(x, r.top(), w, r.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(title, Qt.TextElideMode.ElideRight, int(w)))
        p.restore()

class CommandPalette(QDialog):
    """Ctrl+K: find nodes, text inside them, and commands. "Diabetes yes" or "hemoglobin 9.5" enters it right away,
    and the first nodes found have a button for each of their states."""
    WITH_BUTTONS = 8

    def __init__(self, main):
        super().__init__(main, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.main = main
        self.setStyleSheet(f"QDialog {{ background: {T.PANEL}; border: 1px solid {T.BORDER_STRONG}; border-radius: 8px; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Find a node, or enter a finding: its name and a state or number")
        self.setObjectName("searchPanel")
        self.edit.setMinimumHeight(32)
        self._wait = QTimer(self)                   # on a very large network, search once typing pauses
        self._wait.setSingleShot(True)
        self._wait.setInterval(220)
        self._wait.timeout.connect(lambda: self._search(self.edit.text()))
        self.edit.textChanged.connect(self._typed)
        self.edit.installEventFilter(self)
        lay.addWidget(self.edit)
        self.list = QListWidget()
        self.list.itemClicked.connect(self._activate)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setItemDelegate(TwoLineDelegate(self.list))
        self.list.setMouseTracking(True)
        lay.addWidget(self.list)
        self.resize(580, 440)

    def open_at(self):
        g = self.main.geometry()
        self.move(g.center().x() - self.width() // 2, g.top() + 96)
        self.edit.clear()
        self._search("")
        self.show()
        self.edit.setFocus()

    def _typed(self, text):
        if len(self.main.doc.net.nodes) > 20000:
            self._wait.start()
        else:
            self._search(text)

    def eventFilter(self, obj, ev):
        if obj is self.edit and ev.type() == QEvent.Type.KeyPress:
            k = ev.key()
            if self._wait.isActive() and k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down, Qt.Key.Key_Up):
                self._wait.stop()
                self._search(self.edit.text())      # the list must match what is typed before it is used
            if k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                r = self.list.currentRow() + (1 if k == Qt.Key.Key_Down else -1)
                self.list.setCurrentRow(max(0, min(self.list.count() - 1, r)))
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                it = self.list.currentItem()
                if it is not None:
                    self._activate(it)
                return True
            if k == Qt.Key.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, ev)

    def _add(self, icon, text, sub, data, right=""):
        it = QListWidgetItem(icon, text + (f"\n{sub}" if sub else ""))
        it.setData(ID_ROLE, data)
        if right:
            it.setData(RIGHT_ROLE, right)
        self.list.addItem(it)

    def _search(self, text):
        net = self.main.doc.net
        q = text.lower().split()
        self.list.clear()
        n_hits = 0
        if q:
            self._offer(text)
            exact, deep = [], []
            for n in net.nodes.values():
                head = f"{n.name} {n.id} {n.icd10}".lower()
                if all(w in head for w in q):
                    exact.append(n)
                elif all(w in (head + " " + n.info_text().lower()) for w in q):
                    deep.append(n)
            exact.sort(key=lambda n: (not n.name.lower().startswith(q[0]), len(n.name)))
            for i, n in enumerate(exact[:40]):
                where = net.submodels[n.submodel].name if n.submodel in net.submodels else ""
                if n.evidence_type:
                    where = f"{where}  ·  {n.evidence_type}" if where else n.evidence_type
                self._add(T.icon("target" if n.target else "chance", T.ACCENT, 16), n.name, (where + "  ·  " if where else "") + n.id, ("node", n.id))
                if i < self.WITH_BUTTONS:
                    self._state_buttons(n)
            for n in deep[:25]:
                blob = n.info_text()
                i = blob.lower().find(q[0])
                snippet = ("…" if i > 30 else "") + blob[max(0, i - 30):i + 70].replace("\n", " ") + "…"
                self._add(T.icon("quote", T.TEXT_2, 16), n.name, "inside: " + snippet, ("node", n.id))
            for a in net.arcs.values():
                if n_hits > 25:
                    break
                blob = a.info_text()
                if blob and all(w in blob.lower() for w in q):
                    i = blob.lower().find(q[0])
                    self._add(T.icon("arrow", T.TEXT_2, 16), f"{net.nodes[a.parent].name} → {net.nodes[a.child].name}",
                              "inside: " + blob[max(0, i - 30):i + 70].replace("\n", " ") + "…", ("arc", a.key))
                    n_hits += 1
            for s in net.submodels.values():
                if all(w in s.name.lower() for w in q):
                    self._add(T.icon("submodel", T.TEXT_2, 16), s.name, "section", ("sub", s.id))
        cmds = self.main.commands()
        if q:
            import re as _re

            def whole_words(label):         # "r script" finds the R export before "…Python script, standalone"
                words = set(_re.findall(r"[a-z0-9]+", label.lower()))
                return -sum(1 for w in q if w.strip(":,.") in words)
            cmds = sorted(cmds, key=lambda c: whole_words(c[0]))
        for label, act in cmds:
            if not q or all(w in label.lower() for w in q):
                if not act.isEnabled():
                    continue
                sc = act.shortcut().toString()
                self._add(T.icon("play", T.TEXT_3, 14), label, "", ("cmd", act), sc)
                if not q and self.list.count() > 40:
                    break
        if self.list.count():
            self.list.setCurrentRow(0)

    def _offer(self, text):
        """What was typed can be a finding ("diabetes yes"), or several with commas between: offer to enter it."""
        phrases = FD.read(self.main.doc.net, text)
        if not phrases or not all(phrases):
            return
        icon = T.icon("play", T.EVIDENCE, 16)
        if len(phrases) > 1:
            best = [hits[0] for hits in phrases]
            self._add(icon, "Enter " + ", ".join(FD.words_for(h) for h in best), "Press Enter to set all of them", ("set", best))
            return
        for h in phrases[0]:
            n = h["node"]
            note = outside(n, h["value"]) if h["value"] is not None else ""
            self._add(icon, "Enter " + FD.words_for(h), note or n.description or n.id, ("set", [h]))

    def _state_buttons(self, n):
        """The states of a node found, each a click away from being entered."""
        if n.kind == UTILITY or not 0 < n.n <= 4:
            return
        ev = self.main.doc.net.evidence.get(n.id) or {}
        now = ev.get("state") if ev.get("kind", "hard") != "soft" else None
        w = QWidget()
        w.setObjectName("searchHit")
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(4)
        lay.addStretch(1)
        for s in n.states:
            b = QPushButton((s.label or s.name).replace("&", "&&"))
            b.setObjectName("searchState")
            b.setCheckable(True)
            b.setChecked(s.name == now)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(f"Take back {n.name} = {s.label or s.name}" if s.name == now else f"Enter {n.name} = {s.label or s.name}")
            b.clicked.connect(lambda _on=False, nid=n.id, st=s.name, off=s.name == now: self._set_state(nid, None if off else st))
            lay.addWidget(b)
        w.setStyleSheet("QWidget#searchHit { background: transparent; }")
        need = lay.sizeHint().width()
        if need > 330:
            w.deleteLater()                 # long state names: the page of the node is the place for them
            return
        it = self.list.item(self.list.count() - 1)
        it.setData(BUTTONS_ROLE, need)
        self.list.setItemWidget(it, w)

    def _set_state(self, nid, state):
        self.close()
        self.main.enter_finding(nid, state=state)

    def _activate(self, it):
        kind, data = it.data(ID_ROLE)
        self.close()
        # let the search box go from the screen before a slow jump starts (it stood there emptied meanwhile)
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        if kind == "node":
            self.main.go_to_node(data)
        elif kind == "set":
            for h in data:
                n = h["node"]
                self.main.enter_finding(n.id, state=None if h["state"] is None else n.states[h["state"]].name, value=h["value"])
        elif kind == "arc":
            self.main.go_to_arc(data)
        elif kind == "sub":
            self.main.enter_submodel(data)
        elif kind == "cmd":
            data.trigger()


# ------------------------------------------------------------------ welcome

class Welcome(QDialog):
    """Shown at start: new, open, the tour and recent files. Examples are in the Help menu."""

    def __init__(self, main, examples, recent):
        super().__init__(main)
        self.setWindowTitle(APP_NAME)
        self.choice = None
        self.setMinimumWidth(680)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(26, 24, 26, 22)
        lay.setSpacing(30)
        left = QVBoxLayout()
        left.setSpacing(8)
        logo = QLabel()
        logo.setPixmap(T.app_icon().pixmap(48, 48))
        left.addWidget(logo)
        t = QLabel(APP_NAME)
        t.setStyleSheet("font-size: 16pt; font-weight: 600;")
        left.addWidget(t)
        full = QLabel(FULL_NAME)
        full.setProperty("role", "hint")
        left.addWidget(full)
        left.addSpacing(10)
        b1 = button("New network", lambda: self._pick(("new", None)), primary=True)
        b2 = button("Open a file…", lambda: self._pick(("open", None)))
        b3 = button("Tour", lambda: self._pick(("tour", None)))
        for b in (b1, b2, b3):
            b.setMinimumHeight(32)
            left.addWidget(b)
        left.addStretch(1)
        lay.addLayout(left)
        right = QVBoxLayout()
        right.setSpacing(6)
        if recent:
            h = QLabel("Recent")
            h.setProperty("role", "section")
            right.addWidget(h)
            rl = QListWidget()
            rl.setItemDelegate(TwoLineDelegate(rl))
            rl.setMouseTracking(True)
            rl.setCursor(Qt.CursorShape.PointingHandCursor)
            rl.setMaximumHeight(min(4, len(recent)) * 46 + 8)
            for p in recent[:8]:
                it = QListWidgetItem(T.icon("open", T.TEXT_2, 15), os.path.basename(p) + "\n" + os.path.dirname(p))
                it.setToolTip(p)
                it.setData(ID_ROLE, p)
                rl.addItem(it)
            rl.itemClicked.connect(lambda it: self._pick(("file", it.data(ID_ROLE))))
            right.addWidget(rl)
        if recent:
            right.addStretch(1)
            lay.addLayout(right, 1)
        else:
            self.setMinimumWidth(360)

    def _pick(self, choice):
        self.choice = choice
        self.accept()
