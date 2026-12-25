"""The network canvas: nodes, arrows, submodels and notes drawn on a zoomable scene."""
from __future__ import annotations

import math
import os

import numpy as np
from PySide6.QtCore import QLineF, QPointF, QRectF, QSizeF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QContextMenuEvent, QFontMetricsF, QImage, QPainter, QPainterPath, QPainterPathStroker,
                           QPen, QPolygonF)
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsItem, QGraphicsScene, QGraphicsTextItem, QGraphicsView, QStyle)

from ..core import agree as AG
from ..core import gaps as GP
from ..core import layout as LY
from ..core import medical as MD
from ..core import onepaper as P
from ..core import rules as RU
from ..core.model import CHANCE, DECISION, UTILITY, Arc, ModelError, Network, Node, Submodel, TextBox
from . import route as RT
from . import theme as T
from .charts import paint_pie, pct, num, plain
from .motion import Changes, quiet_states
from . import signs as S
from .trace import note
from .document import CLIP_MIME, Document

NODE_W = 178.0
ROW_H = 17.0
MAX_ROWS = 10
MANY_BANDS = 8          # with more "maybe connected" bands than this on the canvas they are drawn as thin lines
HANDLE_R = 5.0

_F_NAME = None
_F_STATE = None
_F_SMALL = None
_F_MARK = None


def _fonts():
    global _F_NAME, _F_STATE, _F_SMALL, _F_MARK
    if _F_NAME is None:
        _F_NAME = (T.font(9, True), QFontMetricsF(T.font(9, True)))
        _F_STATE = (T.font(8.25), QFontMetricsF(T.font(8.25)))
        _F_SMALL = (T.font(7.5), QFontMetricsF(T.font(7.5)))
        _F_MARK = (T.font(8, True), QFontMetricsF(T.font(8, True)))
    return _F_NAME, _F_STATE, _F_SMALL, _F_MARK


def _overlap(rects: np.ndarray, others: np.ndarray) -> np.ndarray:
    """Does each rectangle share ground with any of the others?"""
    a, b = rects[:, None, :], others[None, :, :]
    return ((a[..., 0] < b[..., 2]) & (a[..., 2] > b[..., 0]) & (a[..., 1] < b[..., 3]) & (a[..., 3] > b[..., 1])).any(axis=1)


def place_labels(arrows: list, boxes: list):
    """Give every arrow label a spot on its own arrow, on a level piece when one is long enough, where it covers no box
    and no other label and no other arrow runs through it. A label with no such spot shows only when its arrow is pointed
    at or selected."""
    arrows = [a for a in arrows if a.length >= 4]
    pieces = [(k, x1, y1, x2, y2) for k, a in enumerate(arrows) for (x1, y1), (x2, y2) in zip(a.pts, a.pts[1:])]
    owner = np.array([v[0] for v in pieces], dtype=int)
    lines = np.array([v[1:] for v in pieces], dtype=float).reshape(-1, 4)
    # the 9 px around a box are its margin; above it a change mark may stand
    solid = np.array([(r.left(), r.top(), r.right(), r.bottom())
                      for r in (it.sceneBoundingRect().adjusted(9, 0, -9, -9) for it in boxes)], dtype=float).reshape(-1, 4)
    waiting = []
    for k, a in enumerate(arrows):
        if a._label_rect.isNull():
            continue
        spots, x, y = a.label_spots()
        w, h = a._label_rect.width() / 2 + 1, a._label_rect.height() / 2 + 1        # a little air around the label
        rects = np.stack([x - w, y - h, x + w, y + h], axis=1)
        (tx, ty), (bx, by) = a.pts[-1], a.pts[-2]
        far = math.hypot(tx - bx, ty - by) or 1.0
        hx, hy = tx - (tx - bx) / far * 10, ty - (ty - by) / far * 10             # the arrow head
        tip = np.array([[min(tx, hx) - 2, min(ty, hy) - 2, max(tx, hx) + 2, max(ty, hy) + 2]])
        clear = ~_overlap(rects, solid) & ~_overlap(rects, tip)
        ok = clear & ~RT.hits(rects, lines[owner != k]).any(axis=1)
        waiting.append((int(ok.sum()), k, a, spots, rects, ok, clear))
    taken = np.empty((0, 4))
    for _n, _k, a, spots, rects, ok, clear in sorted(waiting, key=lambda v: v[:2]):     # the ones with the least choice come first
        good = np.flatnonzero(ok & ~_overlap(rects, taken))
        near = good if len(good) else np.flatnonzero(clear)      # while it is pointed at it lies over the other arrows
        a.put_label(spots[near[0]] if len(near) else 0.5, crowded=not len(good))
        if len(good):
            taken = np.vstack([taken, rects[good[0]]])


class Ctx:
    """What items need to know about the view they live in."""

    def __init__(self, doc: Document):
        self.doc = doc
        self.submodel = ""
        self.highlight_nodes: set | None = None
        self.highlight_arcs: set | None = None
        self.renaming = ""            # key of the box whose name is being typed in place (its own title is not drawn)
        self.highlight_plain = False        # True: highlighted arrows keep their own look instead of the accent color
        self.items: dict = {}
        self._studies: dict = {}            # see studies()
        self.trace = None                   # (arrows the selected node relies on, arrows that lead on from it)
        self.steps = None                   # {box: how many arrows away from the selected node}, None when no single node is selected
        self.changes = None                 # what the last edit did (motion.Changes, set by the scene)
        self.link_target = None             # the box an arrow being drawn would end on

    @property
    def net(self) -> Network:
        return self.doc.net

    def studies(self, holder) -> dict:
        """agree.summary of a node or an arrow, kept until something about the studies may have changed."""
        key = id(holder)
        got = self._studies.get(key)
        if got is None or got[0] is not holder:
            got = self._studies[key] = (holder, AG.summary(holder, self.net))
        return got[1]

    def disagree(self, holder) -> bool:
        return len(holder.sources) > 1 and self.studies(holder)["state"] == AG.DISAGREE

    def count_text(self, holder) -> str:
        """How many papers, and ≠ when they disagree."""
        if len(holder.sources) < 2:
            return str(len(holder.sources))
        return str(self.studies(holder)["papers"]) + (" ≠" if self.disagree(holder) else "")

    def away(self, key: str) -> int | None:
        """How many arrows a box is away from the selected node: 0 when nothing is to fade, None when nothing connects them."""
        if self.steps is None or self.highlight_nodes is not None or self.highlight_arcs is not None:
            return 0
        return self.steps.get(key)

    def setting(self, key, default=None):
        return self.doc.net.settings.get(key, default)

    @property
    def medical(self) -> bool:
        return MD.is_on(self.doc.net)

    def display_mode(self, node: Node) -> str:
        return node.display or self.setting("display", "bars")


# ------------------------------------------------------------------ base for boxes

class BoxItem(QGraphicsItem):
    """Common behavior of things arrows can attach to (nodes and submodels)."""

    @property
    def radius(self) -> float:
        return 2.0 if T.plain() else 8.0

    def __init__(self, ctx: Ctx):
        super().__init__()
        self.ctx = ctx
        self.arcs: list = []
        self.hover = False
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                      | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.setZValue(10)
        self._size = QSizeF(NODE_W, 40)
        self._press = None
        self._click = None              # (state row, where) of a press that may become a click on a state
        self._did_click = False

    def size(self) -> QSizeF:
        return self._size

    def box(self) -> QRectF:
        s = self._size
        return QRectF(-s.width() / 2, -s.height() / 2, s.width(), s.height())

    def boundingRect(self) -> QRectF:
        return self.box().adjusted(-12, -14, 12, 13)

    def shape(self):
        path = QPainterPath()
        path.addRoundedRect(self.box().adjusted(-HANDLE_R, -HANDLE_R, HANDLE_R, HANDLE_R), self.radius, self.radius)
        return path

    def place(self) -> tuple:
        """The box in scene coordinates: left, top, right, bottom."""
        c, w, h = self.pos(), self._size.width() / 2, self._size.height() / 2
        return c.x() - w, c.y() - h, c.x() + w, c.y() + h

    def handles(self):
        b = self.box()
        return [QPointF(0, b.top()), QPointF(b.right(), 0), QPointF(0, b.bottom()), QPointF(b.left(), 0)]

    def handle_at(self, pos: QPointF) -> bool:
        """True on the small dots at the middle of each edge. The zone reaches outward from the edge,
        and only a few pixels inward, so grabbing a node by its title still moves it."""
        if not any(QLineF(pos, h).length() <= HANDLE_R + 3 for h in self.handles()):
            return False
        return not self.box().adjusted(3.5, 3.5, -3.5, -3.5).contains(pos)

    def hoverEnterEvent(self, ev):
        self.hover = True
        self.update()
        self._update_bands()

    def hoverLeaveEvent(self, ev):
        self.hover = False
        self.update()
        self._update_bands()

    def _update_bands(self):
        for a in self.arcs:
            if isinstance(a, MaybeItem):
                a.update()

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self._update_bands()
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange and self.scene() is not None:
            sc = self.scene()
            if getattr(sc, "snap", False) and not getattr(sc, "_loading", False):
                g = 10.0
                return QPointF(round(value.x() / g) * g, round(value.y() / g) * g)
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self.store_position()
            for a in self.arcs:
                a.update_geometry()
            sc = self.scene()
            if sc is not None and not getattr(sc, "_loading", False):
                sc.moved = True
                if self.ctx.renaming and self.ctx.renaming == self.key():
                    sc.renaming_moved.emit()      # the name box being typed in rides along with its box
        return super().itemChange(change, value)

    def key(self) -> str:
        """The key of this box in Ctx.items: a node's id, or "@" and a section's id."""
        return ""

    def store_position(self):
        pass

    def paint_handles(self, p):
        if (self.hover or self.isSelected()) and self.scene() is not None and self.scene().tool in ("select", "arrow"):
            p.setPen(QPen(T.qc(T.PANEL), 1.4))
            p.setBrush(T.qc(T.ACCENT))
            for h in self.handles():
                p.drawEllipse(h, HANDLE_R - 1, HANDLE_R - 1)

    def dimmed(self) -> bool:
        return False

    def paint_ring(self, p, radius: float, lod: float = 1.0):
        """The ring that shines for a moment on a box that changed, and the one that says "the arrow ends here"."""
        if self.ctx.link_target is self:
            p.setPen(QPen(T.qc(T.ACCENT, 70), 7))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(self.box().adjusted(-3, -3, 3, 3), radius + 3, radius + 3)
        ch = self.ctx.changes
        g = ch.glow(self.key())
        if g <= 0.01:
            return
        c = ch.of(self.key())
        color = T.ACCENT if c is None else T.UP if c.up else T.DOWN
        k = min(4.0, 1.0 / max(lod, 0.05)) if lod < 1 else 1.0
        p.setBrush(Qt.BrushStyle.NoBrush)
        for w, a in ((5.0, 0.12), (2.0, 0.55)) if T.plain() else ((9.0, 0.16), (5.5, 0.22), (2.2, 0.75)):
            p.setPen(QPen(T.qc(color, int(255 * a * g)), w * k))
            p.drawRoundedRect(self.box().adjusted(-1.5, -1.5, 1.5, 1.5), radius + 1.5, radius + 1.5)

    def paint_corner(self, p, sign: str, color: str):
        """One small sign in the top right corner: "!" a number is missing here, "≈" a guess."""
        b = self.box()
        p.setFont(T.font(9.5, True))
        p.setPen(T.qc(color))
        p.drawText(QRectF(b.right() - 14, b.top() + 2, 11, 15), Qt.AlignmentFlag.AlignCenter, sign)

    def paint_mark(self, p, text: str, color: str, soft: str):
        """A small tab on the top edge of the box."""
        f, fm = _fonts()[3]
        b = self.box()
        w = fm.horizontalAdvance(text) + 12
        r = QRectF(b.right() - w - 8, b.top() - 12, w, 16)      # clear of the badges in the header
        round_ = 3 if T.plain() else 8
        p.setPen(QPen(T.mix(color, soft, 0.35), 1))
        p.setBrush(T.qc(soft))
        p.drawRoundedRect(r, round_, round_)
        p.setFont(f)
        p.setPen(T.qc(color))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)


# ------------------------------------------------------------------ node

class NodeItem(BoxItem):
    def __init__(self, ctx: Ctx, nid: str):
        super().__init__(ctx)
        self.nid = nid
        n = self.node
        self.setPos(n.x, n.y)
        self.relayout()

    @property
    def node(self) -> Node:
        return self.ctx.net.nodes[self.nid]

    def store_position(self):
        n = self.ctx.net.nodes.get(self.nid)
        if n is not None:
            n.x, n.y = self.pos().x(), self.pos().y()

    def dimmed(self):
        h = self.ctx.highlight_nodes
        return h is not None and self.nid not in h

    def key(self) -> str:
        return self.nid

    def name_rect(self) -> QRectF:
        """Where the name is written, in this item's coordinates. The in-place name editor uses the same spot."""
        b = self.box()
        n = self.node
        if n.kind == UTILITY:
            return b.adjusted(18, 2, -18, -2)
        k = self._type_width(n)
        return QRectF(b.left() + 11 + k, b.top() + 5, b.width() - 20 - k - self._badge_width(n), self.header_h - 8)

    def _type_width(self, n: Node) -> float:
        return 21.0 if n.kind != UTILITY and S.type_of(n, self.ctx.medical) else 0.0

    # ---- layout
    def relayout(self, arrows: bool = True):
        """Work out the size of the box. Its arrows follow, unless the caller sees to all arrows itself."""
        n = self.ctx.net.nodes.get(self.nid)
        if n is None:
            return
        (fn, fmn), (fs, fms), *_ = _fonts()
        mode = self.ctx.display_mode(n)
        if n.kind == UTILITY:
            mode = "name"
        w = max(n.w or 0.0, NODE_W if mode != "name" else 164.0)
        text_w = w - 20 - self._badge_width(n) - self._type_width(n)
        br = fmn.boundingRect(QRectF(0, 0, text_w, 1000), int(Qt.TextFlag.TextWordWrap), n.name)
        lines = 1 if br.height() <= fmn.height() + 2 else 2
        self.header_h = 12.0 + lines * fmn.height()
        self.mode = mode
        rows = min(n.n, MAX_ROWS)
        self.rows = rows
        if mode == "bars":
            h = self.header_h + rows * ROW_H + (ROW_H * 0.8 if n.n > MAX_ROWS else 0) + 7
        elif mode == "pie":
            h = self.header_h + 78
        else:
            h = self.header_h + (9 if n.kind != UTILITY else 2)
        if self._size != QSizeF(w, h):
            self.prepareGeometryChange()
            self._size = QSizeF(w, h)
        if arrows:
            for a in self.arcs:
                a.update_geometry()

    def _badge_width(self, n: Node) -> float:
        w = 0.0
        if n.sources:
            w += max(22.0, _fonts()[2][1].horizontalAdvance(self.ctx.count_text(n)) + 13)
        if n.attachments:
            w += 15
        if n.target:
            w += 15
        if self.nid not in self.ctx.net.evidence:           # the sign in the corner (see paint)
            basis = S.basis_in(self.ctx.net, n)
            if basis in (S.NOT_KNOWN, S.GUESS) or n.kind == CHANCE and basis != "input" and S.standing(self.ctx.doc, self.nid) == "unknown":
                w += 8
        return w

    def state_row_at(self, pos: QPointF) -> int:
        if self.mode != "bars":
            return -1
        b = self.box()
        y = pos.y() - (b.top() + self.header_h)
        if y < 0 or not (b.left() <= pos.x() <= b.right()):
            return -1
        i = int(y // ROW_H)
        return i if 0 <= i < self.rows else -1

    # ---- painting
    def paint(self, p: QPainter, option, widget=None):
        n = self.ctx.net.nodes.get(self.nid)
        if n is None:
            return
        doc = self.ctx.doc
        lod = option.levelOfDetailFromTransform(p.worldTransform())
        b = self.box()
        ev = doc.net.evidence.get(self.nid)
        kind = ev.get("kind", "hard") if ev else None
        marg = doc.marginal(self.nid)
        away = self.ctx.away(self.nid)
        dim = self.dimmed() or away != 0
        if dim:
            p.setOpacity(0.28 if self.dimmed() else 1.0 if self.hover else S.strength(away))
        border, edge = T.BORDER_STRONG, 1.0
        if away in (1, 2):                  # the closer to the selected node, the bolder
            border, edge = (T.TEXT, 2.2) if away == 1 else (T.TEXT_2, 1.4)
        header_bg = None
        basis = S.basis_in(self.ctx.net, n) if not kind else ""
        stand = S.standing(doc, self.nid) if n.kind == CHANCE and not kind else "known"
        # "!" where a number is missing: red on the box that lacks it, grey on one whose answer waits for it
        sign = ("!", T.MISSING) if basis == S.NOT_KNOWN else ("!", T.TEXT_3) if stand == "unknown" and basis != "input" \
            else ("≈", T.TEXT_3) if basis == S.GUESS else None
        if kind in ("hard", "soft"):
            border, header_bg = T.EVIDENCE, T.EVIDENCE_SOFT
        elif kind == "do":
            border, header_bg = T.INTERVENE, T.INTERVENE_SOFT
        fill = QColor(T.PANEL)
        heat = self.ctx.setting("heat", "")
        if heat and marg is not None and n.kind == CHANCE and not np.isnan(marg[0]):
            if heat == "prob":
                fill = T.heat(float(marg[0]) * 0.55)
            elif heat == "change":
                base = doc.baseline(self.nid)
                if base is not None:
                    fill = T.diverging(float(marg[0] - base[0]) * 3)
            elif heat == "target":
                shares = doc.target_shares()
                if shares is not None:
                    if shares.get("@target") == self.nid:
                        fill = T.qc(T.EVIDENCE_SOFT)
                    else:
                        fill = T.heat(min(1.0, max(0.0, shares.get(self.nid, 0.0)) ** 0.5) * 0.5)
        if heat == "tag" and n.tags:
            fill = T.mix(self.ctx.net.tag_color(n.tags[0]), T.PANEL, 0.74)
        if heat == "status":
            fill = {"verified": T.mix(T.GOOD, T.PANEL, 0.84), "needs review": T.qc(T.EVIDENCE_SOFT), "draft": T.qc(T.TRACK)}.get(
                n.status, QColor(T.PANEL))
        if n.color:
            fill = T.mix(n.color, T.PANEL, 0.82)
        radius = 2.0 if n.kind == DECISION else self.radius
        # simplified drawing when zoomed far out
        if lod < 0.32:
            p.setPen(QPen(T.qc(border), 1.0 / max(lod, 0.05)))
            col = fill
            if stand == "unknown":
                pass
            elif marg is not None and n.kind == CHANCE and not heat and not n.color and not np.isnan(marg[0]):
                col = T.heat(float(marg[0]) * 0.75)
            if header_bg:
                col = T.qc(header_bg)
            p.setBrush(col)
            moved = self.ctx.changes.of(self.nid)
            if moved is not None and not kind and stand != "unknown":
                p.setPen(QPen(T.qc(T.UP if moved.up else T.DOWN), 2.0 / max(lod, 0.05)))
            elif away == 1:
                p.setPen(QPen(T.qc(border), 1.6 / max(lod, 0.05)))
            p.drawRoundedRect(b, radius, radius)
            self.paint_ring(p, radius, lod)
            if lod > 0.13:
                f = T.font(9 / max(lod, 0.2) * 0.36, True)
                p.setFont(f)
                p.setPen(T.qc(T.TEXT))
                p.drawText(b.adjusted(6, 2, -6, -2), int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), n.name)
                if sign and sign[1] == T.MISSING:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(T.qc(T.MISSING))
                    p.drawEllipse(QPointF(b.right() - 2.6 / lod, b.top() + 2.6 / lod), 1.4 / lod, 1.4 / lod)
            if self.isSelected():
                p.setPen(QPen(T.qc(T.SELECT), 2.2 / max(lod, 0.05)))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(b.adjusted(-2, -2, 2, 2), radius + 2, radius + 2)
            return
        (fn, fmn), (fs, fms), (fsm, fmsm), _ = _fonts()
        self.paint_ring(p, radius, lod)
        # shadow + body
        if not T.plain():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(T.SHADOW, 18))
            p.drawRoundedRect(b.translated(0, 1.6), radius, radius)
        path = QPainterPath()
        if n.kind == UTILITY:
            k = min(16.0, b.height() / 2)
            path.addPolygon(QPolygonF([QPointF(b.left() + k, b.top()), QPointF(b.right() - k, b.top()),
                                       QPointF(b.right(), b.center().y()), QPointF(b.right() - k, b.bottom()),
                                       QPointF(b.left() + k, b.bottom()), QPointF(b.left(), b.center().y())]))
            path.closeSubpath()
        else:
            path.addRoundedRect(b, radius, radius)
        p.setBrush(fill)
        p.setPen(QPen(T.qc(border), max(edge, 1.5 if kind else 1.0), Qt.PenStyle.DashLine if kind == "soft" else Qt.PenStyle.SolidLine))
        p.drawPath(path)
        hdr = QRectF(b.left(), b.top(), b.width(), self.header_h)
        if header_bg and n.kind != UTILITY:
            p.save()
            p.setClipPath(path)
            p.fillRect(hdr, T.qc(header_bg))
            p.restore()
            p.setPen(QPen(T.qc(border), max(edge, 1.5), Qt.PenStyle.DashLine if kind == "soft" else Qt.PenStyle.SolidLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        # tag strip
        tag_col = self.ctx.net.tag_color(n.tags[0]) if n.tags else ("#3E9A99" if n.kind == DECISION else "")
        if tag_col and n.kind != UTILITY:
            p.save()
            p.setClipPath(path)
            p.fillRect(QRectF(b.left(), b.top(), 4, b.height()), T.qc(tag_col))
            p.restore()
        what = S.type_of(n, self.ctx.medical) if n.kind != UTILITY else ""
        if what:
            S.paint_type(p, QRectF(b.left() + 9, b.top() + self.header_h / 2 - 8, 17, 17), what)
        # name
        p.setFont(fn if away in (0, 1) else T.font(9))
        p.setPen(T.qc(T.TEXT))
        name_rect = self.name_rect()
        if self.ctx.renaming == self.nid:
            pass                              # the name is being typed in this very spot
        elif n.kind == UTILITY:
            p.drawText(name_rect, int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), n.name)
        else:
            p.drawText(name_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap),
                       _elide_lines(fmn, n.name, name_rect.width(), 2))
        if sign:
            self.paint_corner(p, *sign)
        # badges (right of the header)
        bx = b.right() - 8 - (8 if sign else 0)
        cy = b.top() + self.header_h / 2
        if n.target:
            bx -= 13
            p.setPen(QPen(T.qc(T.ACCENT), 1.3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(bx + 6, cy), 5.2, 5.2)
            p.setBrush(T.qc(T.ACCENT))
            p.drawEllipse(QPointF(bx + 6, cy), 1.8, 1.8)
            bx -= 2
        if n.attachments:
            bx -= 13
            r = QRectF(bx + 1, cy - 4.5, 11, 9)
            p.setPen(QPen(T.qc(T.TEXT_3), 1.1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, 1.5, 1.5)
            p.drawLine(QPointF(r.left() + 2, r.bottom() - 2), QPointF(r.left() + 5, r.top() + 4))
            p.drawLine(QPointF(r.left() + 5, r.top() + 4), QPointF(r.right() - 2, r.bottom() - 2))
            bx -= 2
        if n.sources:
            txt = self.ctx.count_text(n)
            clash = self.ctx.disagree(n)
            tw = fmsm.horizontalAdvance(txt) + 11
            bx -= tw
            r = QRectF(bx, cy - 7, tw, 14)
            p.setPen(QPen(T.qc(T.WARN), 1) if clash else QPen(Qt.PenStyle.NoPen))
            p.setBrush(T.qc(T.PANEL if clash else T.ACCENT_SOFT))
            p.drawRoundedRect(r, 7, 7)
            p.setFont(fsm)
            p.setPen(T.qc(T.WARN if clash else T.ACCENT_DARK))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, txt)
        if n.status and n.kind != UTILITY:
            col = {"verified": T.GOOD, "needs review": T.WARN, "draft": T.TEXT_3}.get(n.status, T.TEXT_3)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(col))
            p.drawEllipse(QPointF(b.right() - 6, b.bottom() - 6), 2.6, 2.6)
        # body
        body = QRectF(b.left(), b.top() + self.header_h, b.width(), b.height() - self.header_h)
        if n.kind == UTILITY:
            pass
        elif self.mode == "bars":
            self._paint_bars(p, n, body, marg, ev, kind, stand)
        elif self.mode == "pie":
            if stand == "unknown":              # an empty circle: there is no answer to divide
                p.setPen(QPen(T.qc(T.BORDER), 1))
                p.setBrush(T.qc(T.TRACK))
                d = min(body.height() - 12, 64.0)
                p.drawEllipse(QRectF(body.left() + 11, body.top() + 3, d, d))
            elif marg is not None and not np.isnan(marg[0]):
                p.save()
                paint_pie(p, body.adjusted(9, 2, -8, -6), n.state_names, [float(x) for x in marg], legend=True)
                p.restore()
        else:
            self._paint_compact(p, n, body, marg, kind, stand)
        if self.isSelected():
            p.setPen(QPen(T.qc(T.SELECT), 2.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            if n.kind == UTILITY:
                p.drawPath(path)
            else:
                p.drawRoundedRect(b.adjusted(-2.5, -2.5, 2.5, 2.5), radius + 2.5, radius + 2.5)
        moved = self.ctx.changes.of(self.nid)
        if moved is not None and not kind and stand != "unknown":          # (the node you set yourself shows that by its color)
            text = moved.text()
            if n.n > 2:
                s = n.states[moved.state]
                text += "  " + fsm_elide(s.label or s.name)
            self.paint_mark(p, text, T.UP if moved.up else T.DOWN, T.UP_SOFT if moved.up else T.DOWN_SOFT)
        if dim:
            p.setOpacity(1.0)
        self.paint_handles(p)

    def _paint_bars(self, p, n, body, marg, ev, kind, stand="known"):
        (fn, fmn), (fs, fms), (fsm, fmsm), _ = _fonts()
        doc = self.ctx.doc
        p.setFont(fs)
        label_w = min(body.width() * (0.42 if n.n < 4 else 0.52), max((fms.horizontalAdvance(s.label or s.name) for s in n.states[:self.rows]),
                                                default=30) + 4)
        from . import charts as CH
        val_w = fms.horizontalAdvance(("≈ " if stand == "guess" else "*" if stand == "assumes" else "") + "99." + "9" * max(1, CH.DECIMALS) + "%") + 5
        se = doc.se(self.nid)
        x0 = body.left() + 11 + label_w + 5
        w = body.right() - 8 - val_w - x0
        base = doc.baseline(self.nid)
        band = doc.band(self.nid)
        eu = doc.utilities.get(self.nid) if n.kind == DECISION else None
        eu_lo = eu_hi = 0.0
        if eu:
            vals = [v for v in eu.values() if not math.isnan(v)]
            if vals:
                eu_lo, eu_hi = min(vals + [0.0]), max(vals + [0.0])
        quiet = quiet_states(n)
        changes = self.ctx.changes
        if doc.stale and not kind:              # new answers are on their way: what is shown is from before
            p.setOpacity(p.opacity() * 0.45)
        obs_i = None
        if ev and kind != "soft":
            try:
                obs_i = n.state_index(ev.get("state"))
            except ModelError:
                obs_i = None
        for i in range(self.rows):
            s = n.states[i]
            ry = body.top() + i * ROW_H
            v = float(marg[i]) if marg is not None and i < len(marg) else float("nan")
            is_obs = obs_i == i
            if stand == "unknown":              # an empty bar and no number is better than a made-up one
                room = label_w
                p.setPen(T.qc(T.TEXT))
                p.drawText(QRectF(body.left() + 11, ry, room, ROW_H), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                           fms.elidedText(s.label or s.name, Qt.TextElideMode.ElideRight, room))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.qc(T.TRACK))
                p.drawRoundedRect(QRectF(x0, ry + 4.5, w, ROW_H - 9), 2, 2)
                continue
            p.setPen(T.qc((T.EVIDENCE if kind != "do" else T.INTERVENE) if is_obs else T.TEXT))
            p.drawText(QRectF(body.left() + 11, ry, label_w, ROW_H), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       fms.elidedText(s.label or s.name, Qt.TextElideMode.ElideRight, label_w))
            br = QRectF(x0, ry + 4.5, w, ROW_H - 9)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(T.TRACK))
            p.drawRoundedRect(br, 2, 2)
            if eu is not None:
                val = eu.get(s.name, float("nan"))
                best = not math.isnan(val) and val == max(x for x in eu.values() if not math.isnan(x))
                if not math.isnan(val) and eu_hi > eu_lo:
                    frac = (val - eu_lo) / (eu_hi - eu_lo)
                    p.setBrush(T.qc(T.GOOD if best else T.BAR_PRIOR))
                    p.drawRoundedRect(QRectF(br.left(), br.top(), max(1.5, br.width() * frac), br.height()), 2, 2)
                p.setPen(T.qc(T.GOOD if best else T.TEXT_2))
                p.drawText(QRectF(br.right() + 3, ry, val_w - 5, ROW_H), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, num(val))
                continue
            length = v if math.isnan(v) else changes.shown(self.nid, i, v)
            if not math.isnan(v) and (v > 0 or length > 0.002):
                col = T.BAR_CALM if i in quiet else T.BAR
                if is_obs:
                    col = T.SET_BAR if kind != "do" else T.INTERVENE
                p.setBrush(T.qc(col))
                filled = QRectF(br.left(), br.top(), max(1.5, br.width() * length), br.height())
                p.drawRoundedRect(filled, 2, 2)
                if stand == "guess":
                    p.setBrush(S.hatch(T.PANEL))
                    p.drawRoundedRect(filled, 2, 2)
            if base is not None and i < len(base) and not is_obs and abs(base[i] - v) > 0.004:
                px = br.left() + br.width() * float(base[i])
                p.setPen(QPen(T.qc(T.TEXT_3), 1.0))
                p.drawLine(QPointF(px, br.top() - 2), QPointF(px, br.bottom() + 2))
            if band is not None and not is_obs:
                off = 0.0 if math.isnan(v) or math.isnan(length) else length - v          # they ride on the end of a moving bar
                lo, hi = (max(0.0, min(1.0, float(band[k][i]) + off)) for k in ("lo", "hi"))
                if hi - lo > 0.003:
                    cyy = br.center().y()
                    p.setPen(QPen(T.qc(T.TEXT), 1.1))
                    p.drawLine(QPointF(br.left() + br.width() * lo, cyy), QPointF(br.left() + br.width() * hi, cyy))
                    for xx in (lo, hi):
                        p.drawLine(QPointF(br.left() + br.width() * xx, cyy - 3.0), QPointF(br.left() + br.width() * xx, cyy + 3.0))
            p.setPen(T.qc(T.TEXT_2 if not is_obs else (T.EVIDENCE if kind != "do" else T.INTERVENE)))
            p.drawText(QRectF(br.right() + 3, ry, val_w, ROW_H), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       ("≈ " if stand == "guess" and not math.isnan(v) else "")
                       + pct(v, short=True, se=float(se[i]) if se is not None and not is_obs else None)
                       + ("*" if stand == "assumes" and not math.isnan(v) else ""))
        if n.n > MAX_ROWS:
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(QRectF(body.left() + 11, body.top() + self.rows * ROW_H, body.width() - 20, ROW_H * 0.8),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"+ {n.n - MAX_ROWS} more states")

    def _paint_compact(self, p, n, body, marg, kind, stand="known"):
        (fn, fmn), (fs, fms), (fsm, fmsm), _ = _fonts()
        if stand == "unknown":
            r = QRectF(body.left() + 11, body.bottom() - 9, body.width() - 22 - 36, 3.5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(T.TRACK))
            p.drawRoundedRect(r, 1.7, 1.7)
            return
        if marg is None or n.kind != CHANCE or np.isnan(marg[0]):
            return
        v = float(marg[0])
        r = QRectF(body.left() + 11, body.bottom() - 9, body.width() - 22 - 36, 3.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.qc(T.TRACK))
        p.drawRoundedRect(r, 1.7, 1.7)
        p.setBrush(T.qc(T.SET_BAR if kind in ("hard", "soft") else (T.INTERVENE if kind == "do" else T.BAR)))
        p.drawRoundedRect(QRectF(r.left(), r.top(), max(1.5, r.width() * self.ctx.changes.shown(self.nid, 0, v)), r.height()), 1.7, 1.7)
        p.setFont(fsm)
        p.setPen(T.qc(T.TEXT_2))
        se = self.ctx.doc.se(self.nid)
        p.drawText(QRectF(r.right() + 3, r.top() - 6, 34, 14), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   ("≈" if stand == "guess" else "") + pct(v, short=True, se=float(se[0]) if se is not None else None)
                   + ("*" if stand == "assumes" else ""))

    # ---- interaction
    def mousePressEvent(self, ev):
        sc = self.scene()
        if ev.button() == Qt.MouseButton.LeftButton:
            if sc.tool == "arrow" or (sc.tool == "select" and self.handle_at(ev.pos())):
                sc.start_link(self, ev.scenePos())
                ev.accept()
                return
            self._press = ev.scenePos()
            self._did_click = False
            # A click that selects the node does only that, so picking a node up never enters a finding by accident.
            # On the node you are working with (the only one selected), a click on a state observes it.
            row = self.state_row_at(ev.pos()) if self.isSelected() and sc.tool == "select" and self.mode == "bars" \
                and ev.modifiers() == Qt.KeyboardModifier.NoModifier and len(sc.selectedItems()) == 1 else -1
            self._click = (row, ev.screenPos()) if row >= 0 and self.node.kind != UTILITY else None
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        super().mouseReleaseEvent(ev)
        if ev.button() == Qt.MouseButton.LeftButton:
            self._press = None
            click, self._click = self._click, None
            if click is not None and self.state_row_at(ev.pos()) == click[0] and \
                    (ev.screenPos() - click[1]).manhattanLength() < QApplication.startDragDistance():
                self._did_click = True
                self.ctx.doc.toggle_evidence(self.nid, click[0])

    def mouseDoubleClickEvent(self, ev):
        # A double-click on a state observes it whether or not the node was selected before (again to clear). When its
        # first click already did, the second one is not a second click. The name: double-click to rename.
        did, self._did_click = self._did_click, False
        b = self.box()
        if ev.pos().y() <= b.top() + self.header_h or self.mode != "bars":
            self.scene().request_rename.emit(self.nid)   # if the button stays down and drags, the name box rides along
        elif ev.button() == Qt.MouseButton.LeftButton:
            row = self.state_row_at(ev.pos())
            if row >= 0 and self.node.kind != UTILITY and not did:
                self.ctx.doc.toggle_evidence(self.nid, row)
        ev.accept()

    def contextMenuEvent(self, ev):
        if not self.isSelected():
            self.scene().clearSelection()
            self.setSelected(True)
        self.scene().node_menu.emit(self.nid, ev.screenPos())
        ev.accept()

    def hoverMoveEvent(self, ev):
        row = self.state_row_at(ev.pos())
        n = self.node
        if self.handle_at(ev.pos()) and self.scene().tool == "select":
            self.setCursor(Qt.CursorShape.CrossCursor)
            self.setToolTip("Drag to another node to draw an arrow")
        elif row >= 0:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            s = n.states[row]
            marg = self.ctx.doc.marginal(self.nid)
            tip = f"{n.name} = {s.label or s.name}"
            stand = S.standing(self.ctx.doc, self.nid) if n.kind == CHANCE else "known"
            if stand == "unknown":
                b = S.basis_in(self.ctx.net, n)
                tip += (": not entered yet" if b == "input" else ": not known" if b == S.NOT_KNOWN
                        else ": rests on a number that is not known")
            elif marg is not None and row < len(marg):
                se = self.ctx.doc.se(self.nid)
                tip += f": {pct(float(marg[row]), 2, se=float(se[row]) if se is not None else None)}"
                if se is not None and float(se[row]) > 0:
                    tip += f" ± {plain(float(se[row]) * 100)} points (sampled)"
            base = self.ctx.doc.baseline(self.nid) if stand != "unknown" else None
            if stand == "assumes":
                rests = GP.rests_on(self.ctx.net, self.nid)
                if who := [GP.assumed_words(self.ctx.net, i) for i in sorted(rests[GP.ASSUMES])]:
                    tip += f"\n* Assumes {GP.some(who, 6)}: how common that is is not known"
                if out := [GP.arrow_name(self.ctx.net, k) for k in rests[GP.OPEN]]:
                    tip += f"\n* Leaves out {GP.some(out, 6)}: no number yet"
            if stand == "guess":
                tip += "\nA guess, or worked out from one"
            if base is not None:
                tip += f"\nBefore evidence: {pct(float(base[row]), 2)}"
            band = self.ctx.doc.band(self.nid)
            if band is not None:
                tip += f"\n95% band: {pct(float(band['lo'][row]))} to {pct(float(band['hi'][row]))}"
            if s.description:
                tip += "\n" + s.description
            if n.kind != UTILITY:
                tip += "\nClick to say this is the case (again to take it back)" if self.isSelected() and \
                    len(self.scene().selectedItems()) == 1 else "\nDouble-click to say this is the case (again to take it back)"
            self.setToolTip(tip)
        else:
            self.unsetCursor()
            what = S.type_of(n, self.ctx.medical)
            tip = n.name + (f"\n{what}" if what else "") + f"\nIdentifier: {n.id}"
            if n.description:
                tip += "\n" + n.description
            if len(n.sources) > 1:
                tip += "\n" + AG.line(self.ctx.studies(n))
            if n.sources:
                tip += f"\n{len(n.sources)} source{'s' if len(n.sources) != 1 else ''}: " + "; ".join(
                    s.label() for s in n.sources[:3])
            self.setToolTip(tip)


def fsm_elide(text: str) -> str:
    """The name of a state, short enough for a mark."""
    return _fonts()[3][1].elidedText(text, Qt.TextElideMode.ElideRight, 70)


def _elide_lines(fm: QFontMetricsF, text: str, width: float, lines: int) -> str:
    """Wrap to at most `lines` lines, eliding the last one."""
    words = text.split()
    out, cur = [], ""
    for wd in words:
        trial = (cur + " " + wd).strip()
        if fm.horizontalAdvance(trial) <= width or not cur:
            cur = trial
        else:
            out.append(cur)
            cur = wd
            if len(out) == lines - 1:
                break
    rest = " ".join(words[len(" ".join(out).split()):]) if out else cur
    if len(out) == lines - 1 and out:
        out.append(fm.elidedText(rest, Qt.TextElideMode.ElideRight, width))
    else:
        out.append(fm.elidedText(cur, Qt.TextElideMode.ElideRight, width))
    return "\n".join(out[:lines])


# ------------------------------------------------------------------ submodel

class SubmodelItem(BoxItem):
    def __init__(self, ctx: Ctx, sid: str):
        super().__init__(ctx)
        self.sid = sid
        s = self.sub
        self.setPos(s.x, s.y)
        self._size = QSizeF(NODE_W, 62)
        self._count = None

    @property
    def sub(self) -> Submodel:
        return self.ctx.net.submodels[self.sid]

    def store_position(self):
        s = self.ctx.net.submodels.get(self.sid)
        if s is not None:
            s.x, s.y = self.pos().x(), self.pos().y()

    def counts(self):
        net = self.ctx.net
        subs = set(net.submodel_descendants(self.sid)) | {self.sid}
        nodes = [n for n in net.nodes.values() if n.submodel in subs]
        ev = sum(1 for n in nodes if n.id in net.evidence)
        return len(nodes), len(subs) - 1, ev

    def key(self) -> str:
        return "@" + self.sid

    def name_rect(self) -> QRectF:
        b = self.box()
        return QRectF(b.left() + 12, b.top() + 8, b.width() - 24, 20)

    def paint(self, p, option, widget=None):
        s = self.ctx.net.submodels.get(self.sid)
        if s is None:
            return
        (fn, fmn), (fs, fms), *_ = _fonts()
        p.setOpacity(1.0 if self.hover else S.strength(self.ctx.away("@" + self.sid)))
        b = self.box()
        lod = option.levelOfDetailFromTransform(p.worldTransform())
        col = s.color or T.SECTION
        p.setPen(QPen(T.qc(T.BORDER_STRONG), 1))
        if lod >= 0.32:
            for k in (2, 1):
                p.setBrush(T.qc(T.STACK))
                p.drawRoundedRect(b.translated(4.0 * k, -4.0 * k), 7, 7)
        p.setBrush(T.mix(col, T.PANEL, 0.88))
        p.setPen(QPen(T.qc(col), 1.1))
        p.drawRoundedRect(b, 7, 7)
        self.paint_ring(p, 7, lod)
        if lod < 0.13:
            return
        nn, ns, ev = self.counts()
        p.setFont(fn)
        p.setPen(T.qc(T.TEXT))
        if self.ctx.renaming != "@" + self.sid:
            p.drawText(self.name_rect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       fmn.elidedText(s.name, Qt.TextElideMode.ElideRight, b.width() - 24))
        p.setFont(fs)
        p.setPen(T.qc(T.TEXT_2))
        txt = f"{nn} node{'s' if nn != 1 else ''}" + (f", {ns} section{'s' if ns != 1 else ''}" if ns else "")
        p.drawText(QRectF(b.left() + 12, b.top() + 30, b.width() - 24, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)
        if ev:
            t = f"{ev} observed"
            tw = fms.horizontalAdvance(t) + 12
            r = QRectF(b.right() - tw - 8, b.top() + 31, tw, 16)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(T.EVIDENCE_SOFT))
            p.drawRoundedRect(r, 8, 8)
            p.setPen(T.qc(T.EVIDENCE))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, t)
        moved = self.ctx.changes.sections.get(self.sid) if not self.ctx.changes.hidden else None
        if moved is not None and lod >= 0.32:
            self.paint_mark(p, f"{moved[0]} changed", T.ACCENT_DARK, T.ACCENT_SOFT)
        if self.isSelected():
            p.setPen(QPen(T.qc(T.SELECT), 2.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(b.adjusted(-2.5, -2.5, 2.5, 2.5), 9.5, 9.5)

    def mousePressEvent(self, ev):
        self._press = ev.scenePos()
        super().mousePressEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        self.scene().open_submodel.emit(self.sid)
        ev.accept()

    def contextMenuEvent(self, ev):
        if not self.isSelected():
            self.scene().clearSelection()
            self.setSelected(True)
        self.scene().submodel_menu.emit(self.sid, ev.screenPos())
        ev.accept()

    def hoverMoveEvent(self, ev):
        s = self.sub
        self.setToolTip(f"{s.name}\nDouble-click to open" + (f"\n{s.description}" if s.description else ""))


# ------------------------------------------------------------------ arrows

def square_path(pts: list, radius: float = 3.0) -> QPainterPath:
    """A line through these points, its corners a touch rounded."""
    path = QPainterPath(pts[0])
    for a, m, b in zip(pts, pts[1:], pts[2:]):
        u, v = QLineF(m, a), QLineF(m, b)
        r = min(radius, u.length() / 2, v.length() / 2)
        if r < 0.5:
            path.lineTo(m)
        else:
            path.lineTo(u.pointAt(r / u.length()))
            path.quadTo(m, v.pointAt(r / v.length()))
    path.lineTo(pts[-1])
    return path


class ArcItem(QGraphicsItem):
    """One line between two boxes. Between a node and a submodel (or two submodels) it stands
    for every arrow that crosses that boundary."""

    def __init__(self, ctx: Ctx, src: BoxItem, dst: BoxItem, arcs: list[Arc]):
        super().__init__()
        self.ctx = ctx
        self.src, self.dst, self.arcs_ = src, dst, arcs
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setAcceptHoverEvents(True)
        self.setZValue(5)
        self.hover = False
        self.pts: list = [(0.0, 0.0), (0.0, 0.0)]       # the corners, from the box it leaves to the box it enters
        self.length = 0.0
        self.way = RT.Way()             # how it runs; the scene plans the arrows together (see plan_arrows)
        self._path = QPainterPath()
        self._shape = QPainterPath()
        self._label_rect = QRectF()
        self._crowded = False           # no free spot for the label
        self._label_at = 0.5
        self._line_shape = QPainterPath()
        self._drawn = None
        src.arcs.append(self)
        dst.arcs.append(self)

    @property
    def arc(self) -> Arc:
        return self.arcs_[0]

    @property
    def aggregated(self) -> bool:
        return len(self.arcs_) > 1 or not (isinstance(self.src, NodeItem) and isinstance(self.dst, NodeItem))

    def style(self):
        """(width, color, pen style)."""
        a = self.arc
        ctx = self.ctx
        width, color, pen = 1.4, T.qc(T.ARROW), Qt.PenStyle.SolidLine
        used = any(x.used for x in self.arcs_)
        if not used:
            pen, color = Qt.PenStyle.DashLine, T.qc(T.ARROW_REF)
        if not self.aggregated and a.used:
            if ctx.setting("show_strength", False):
                st, sign = ctx.doc.influences().get(a.key, (0.0, 0))
                mx = max((v[0] for v in ctx.doc.influences().values()), default=1.0) or 1.0
                width = 1.0 + 6.5 * (st / mx if ctx.setting("strength_normalize", True) else st)
                if ctx.setting("strength_color", True):
                    color = T.qc({1: T.GOOD, -1: T.BAD, 0: T.ARROW_MIXED}[sign]) if st > 1e-9 else T.qc(T.ARROW_NONE)
            if not a.sources and ctx.setting("dash_unsourced", False):
                pen = Qt.PenStyle.DashLine
        if self.aggregated:
            width = min(5.0, 1.4 + 0.5 * math.log2(max(1, len(self.arcs_))) * 1.6)
        if not self.aggregated:
            if a.width:
                width = float(a.width)
            if S.basis_of(a) == S.NOT_KNOWN:
                pen = Qt.PenStyle.DashLine
            elif S.basis_of(a) == S.GUESS:
                pen = Qt.PenStyle.DashLine
            if self._now() == "no effect now":
                color = T.qc(T.ARROW_NONE)
            if a.color:
                color = T.qc(a.color)
            if a.style == "dash":
                pen = Qt.PenStyle.DashLine
            elif a.style == "dot":
                pen = Qt.PenStyle.DotLine
            elif a.style == "solid":
                pen = Qt.PenStyle.SolidLine
        return width, color, pen

    def label(self) -> str:
        if self.aggregated:
            return str(len(self.arcs_)) if len(self.arcs_) > 1 else ""
        if S.basis_of(self.arc) == S.NOT_KNOWN:
            return "!"
        text = self.arc.auto_label(self.ctx.net) if self.ctx.setting("show_labels", True) else ""
        now = self._now()
        if now and not self.arc.label and self.ctx.setting("show_labels", True):
            return now
        if len(text) > 20 and not self.arc.label:       # "Pooled odds ratio … · 22 studies": the number and the count
            text = self._short_label()
        if self.ctx.disagree(self.arc) and self.ctx.setting("show_labels", True):
            text = f"{text} ≠".strip()
        return f"≈ {text}".strip() if S.basis_of(self.arc) == S.GUESS else text

    def _now(self) -> str:
        """What the arrow does with the findings as they are, when its number depends on something else; else ""."""
        a, net = self.arc, self.ctx.net
        if self.aggregated or not a.used or not RU.of_arrow(net, a.parent, a.child):
            return ""
        c = net.nodes[a.child]
        how, at = self.ctx.doc.at_work(a.parent, a.child)
        own = P.effect_of(net, a.parent, a.child)
        text = f"{'OR' if own[0]['kind'] == 'odds' else 'RR'} {own[0]['v']:.3g}" if len(own) == 1 else ""
        if how == "open":
            return f"{text} · depends".strip(" ·")
        rules = [c.effects["rules"][i] for i in at]
        if any(RU.no_effect(r) for r in rules):
            return "no effect now"
        said = [RU.value_text(net, c, r) for r in rules]
        if rules and not rules[0].get("times"):
            return f"{said[0]} now"
        return " ".join([text] + said).strip() + (" now" if rules else "")

    def _short_label(self) -> str:
        srcs = [s for s in self.arc.sources if s.short()]
        first = next((s for s in srcs if s.used), srcs[0])
        words = first.brief()
        if len(words) > 18:
            words = str(first.value or "").strip()[:12]
        k = len(self.arc.sources)
        return " ".join(t for t in (words, f"({k})" if words else f"{k} studies") if t) if k > 1 else words

    @property
    def p1(self) -> QPointF:
        return QPointF(*self.pts[0])

    @property
    def p2(self) -> QPointF:
        return QPointF(*self.pts[-1])

    def point(self, at: float) -> QPointF:
        """The point a share of the way along the arrow."""
        left = max(0.0, min(1.0, at)) * self.length
        for (x1, y1), (x2, y2) in zip(self.pts, self.pts[1:]):
            ln = abs(x2 - x1) + abs(y2 - y1)
            if left <= ln and ln > 0:
                return QPointF(x1 + (x2 - x1) * left / ln, y1 + (y2 - y1) * left / ln)
            left -= ln
        return self.p2

    def piece(self, a: float, b: float) -> list:
        """The corners of the part between two shares of the way."""
        out, gone = [self.point(a)], 0.0
        for (x1, y1), (x2, y2) in zip(self.pts, self.pts[1:]):
            gone += abs(x2 - x1) + abs(y2 - y1)
            if a * self.length < gone < b * self.length:
                out.append(QPointF(x2, y2))
        out.append(self.point(b))
        return out

    def label_spots(self) -> tuple:
        """Where the label could stand, best first: (shares of the way, x, y)."""
        w, found, gone, total = self._label_rect.width() / 2 + 3, [], 0.0, self.length or 1.0
        for k, ((x1, y1), (x2, y2)) in enumerate(zip(self.pts, self.pts[1:])):
            ln, level = abs(x2 - x1) + abs(y2 - y1), abs(y2 - y1) < 0.01
            room = ln / 2 - (w if level else 11.0)
            if ln > 0:
                n = max(2, min(25, int(ln // 6)))
                for u in np.linspace(0.06, 0.94, n) if room <= 0 else [0.5 + room / ln * d for d in np.linspace(-1, 1, n | 1)]:
                    off = abs(u - 0.5) * ln
                    found.append((room <= 0, not level, round(off, 3), k, u, (gone + ln * u) / total, x1 + (x2 - x1) * u, y1 + (y2 - y1) * u))
            gone += ln
        found.sort(key=lambda f: f[:5])
        return tuple(np.array([f[i] for f in found], dtype=float) for i in (5, 6, 7))

    def put_label(self, at: float, crowded: bool = False):
        """Move the label to a share of the way along the arrow."""
        m = self.point(float(at))
        r = QRectF(m.x() - self._label_rect.width() / 2, m.y() - 8, self._label_rect.width(), 16)
        self._label_at = float(at)
        if r == self._label_rect and crowded == self._crowded:
            return
        self.prepareGeometryChange()
        self._label_rect, self._crowded = r, crowded
        self._shape = QPainterPath(self._line_shape)
        if not crowded:
            self._shape.addRect(r)
        self.update()

    def _raise(self):
        """The arrow that is pointed at or selected lies over the others, so nothing runs through its label."""
        near = self.ctx.steps is not None and self.steps_away() == 1
        self.setZValue(6 if self.hover or self.isSelected() else 5.5 if near else 5)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self._raise()
        return super().itemChange(change, value)

    def update_geometry(self):
        pts = self.way.points(self.src.place(), self.dst.place())
        if len(pts) < 2:                # one box lies exactly on the other
            pts = [pts[0], pts[0]]
        lab = self.label()
        drawn = (pts, lab, _fonts()[2][0].key())
        if drawn == self._drawn:
            return                      # nothing moved: in a web of thousands of arrows this is what keeps an edit quick
        self.prepareGeometryChange()
        self._drawn = drawn
        self.pts = pts
        self.length = sum(abs(x2 - x1) + abs(y2 - y1) for (x1, y1), (x2, y2) in zip(pts, pts[1:]))
        self._path = square_path([QPointF(*q) for q in pts], 0)
        st = QPainterPathStroker()
        st.setWidth(16)          # generous, so an arrow is easy to click
        self._shape = self._line_shape = st.createStroke(self._path)
        if lab:
            self._label_rect = QRectF(0, 0, _fonts()[2][1].horizontalAdvance(lab) + 8, 16)
            self.put_label(self._label_at, self._crowded)
        else:
            self._label_rect = QRectF()
        sc = self.scene()
        if sc is not None and not getattr(sc, "_loading", False):
            sc.labels_later()

    def boundingRect(self):
        return self._shape.boundingRect().united(self._label_rect).adjusted(-8, -8, 8, 8)

    def shape(self):
        return self._shape

    def steps_away(self) -> int | None:
        """1 for the selected node's own arrows, 2 for the next ones, and so on."""
        ends = [self.ctx.away(b.key()) for b in (self.src, self.dst)]
        ends = [k for k in ends if k is not None]
        return min(ends) + 1 if ends else None

    def paint(self, p, option, widget=None):
        if self.length < 4:
            return
        width, color, pen = self.style()
        hl = self.ctx.highlight_arcs
        if hl is not None:
            if any(a.key in hl for a in self.arcs_):
                if not self.ctx.highlight_plain:
                    color, width = T.qc(T.ACCENT), max(width, 2.6)
            else:
                p.setOpacity(0.22)
        elif self.ctx.highlight_nodes is not None:
            p.setOpacity(0.22)
        tr = self.ctx.trace if hl is None and self.ctx.highlight_nodes is None else None
        if tr is not None:                  # one node is selected: what it relies on, what follows, and the rest
            step = self.steps_away()
            if any(a.key in tr[0] for a in self.arcs_):
                color = S.trace_color("up") if pen == Qt.PenStyle.SolidLine else color
            elif any(a.key in tr[1] for a in self.arcs_):
                color = S.trace_color("down") if pen == Qt.PenStyle.SolidLine else color
            if step == 1:
                width = max(width, 3.0)
            elif step == 2:
                width = max(width, 1.7)
            if not self.hover and not self.isSelected():
                p.setOpacity(S.strength(step) * (1.0 if step == 1 else 0.8))
        if self.isSelected():
            color = T.qc(T.SELECT)
            width = max(width, 2.2)
        elif self.hover:
            color = color.darker(125)
        seen = p.opacity()
        lod = option.levelOfDetailFromTransform(p.worldTransform())
        qp = QPen(color, width, pen, Qt.PenCapStyle.RoundCap)
        if pen == Qt.PenStyle.DashLine:
            qp.setDashPattern([5, 4])
        p.setPen(qp)
        p.setBrush(Qt.BrushStyle.NoBrush)
        ah = 6.5 + width * 1.5
        tip = self.p2
        last = QLineF(QPointF(*self.pts[-2]), tip)
        ang = math.atan2(last.dy(), last.dx())
        back = QPointF(tip.x() - math.cos(ang) * ah * 0.8, tip.y() - math.sin(ang) * ah * 0.8)
        p.drawPath(square_path([QPointF(*q) for q in self.pts[:-1]] + [back]))
        spark = self.ctx.changes.pulse(self)
        if spark is not None:
            at, k = spark
            p.setPen(QPen(T.qc(T.ACCENT, int(230 * k)), max(3.2, width + 1.4), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawPath(square_path(self.piece(max(0.0, at - 0.13), min(0.97, at + 0.13))))
        if lod > 0.18:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawPolygon(QPolygonF([tip,
                                     QPointF(tip.x() - math.cos(ang - 0.36) * ah, tip.y() - math.sin(ang - 0.36) * ah),
                                     QPointF(tip.x() - math.cos(ang + 0.36) * ah, tip.y() - math.sin(ang + 0.36) * ah)]))
        lab = self.label()
        far = tr is not None and (self.steps_away() or 9) > 2       # words far from the selected node would only be in the way
        if lab and lod > 0.45 and (not (self._crowded or far) or self.hover or self.isSelected()):
            (fsm, fmsm) = _fonts()[2]
            p.setFont(fsm)
            unknown = not self.aggregated and S.basis_of(self.arc) == S.NOT_KNOWN
            p.setOpacity(1.0)               # the line does not show through the words
            p.fillRect(self._label_rect, T.qc(T.CANVAS))
            faint = T.qc(T.SELECT) if self.isSelected() else T.mix(T.TEXT_2, T.CANVAS, 0.55) if seen < 1 else T.qc(T.TEXT_2)
            p.setPen(T.qc(T.MISSING) if unknown and seen == 1 else faint)
            p.drawText(self._label_rect, Qt.AlignmentFlag.AlignCenter, lab)
        p.setOpacity(1.0)

    def hoverEnterEvent(self, ev):
        self.hover = True
        if self.aggregated:
            tip = "\n".join(f"{self.ctx.net.nodes[a.parent].name} → {self.ctx.net.nodes[a.child].name}"
                            for a in self.arcs_[:12])
            if len(self.arcs_) > 12:
                tip += f"\n… and {len(self.arcs_) - 12} more"
        else:
            a = self.arc
            net = self.ctx.net
            tip = f"{net.nodes[a.parent].name} → {net.nodes[a.child].name}"
            if a.relation:
                tip = f"{net.nodes[a.parent].name} {a.relation} {net.nodes[a.child].name}"
            if a.description:
                tip += "\n" + a.description
            if S.basis_of(a) == S.NOT_KNOWN:
                tip += "\nHow strong is not known yet"
            elif not a.used:
                tip += "\nReference only (not used in the calculation)"
            else:
                st, sign = self.ctx.doc.influences().get(a.key, (0.0, 0))
                tip += f"\nStrength of influence: {st:.2f}" + {1: " (raises)", -1: " (lowers)", 0: ""}[sign]
            c = net.nodes[a.child]
            if a.used:
                on = self.ctx.doc.at_work(a.parent, a.child)[1] if RU.of_arrow(net, a.parent, a.child) else []
                for i, r in RU.of_arrow(net, a.parent, a.child):
                    tip += f"\n{RU.words(net, c, r, a.parent)}" + ("  (now)" if i in on else "")
                for _i, r in RU.decides(net, a.parent, a.child):
                    tip += f"\nDecides a number: {RU.words(net, c, r)}"
            if len(a.sources) > 1:
                tip += "\n" + AG.line(self.ctx.studies(a))
            if a.sources:
                tip += f"\n{len(a.sources)} stud{'y' if len(a.sources) == 1 else 'ies'}:"
            for s in a.sources[:6]:
                tip += f"\n  {s.label()}: {s.short()}" + ("  (used)" if s.used else "")
            if len(a.sources) > 6:
                tip += f"\n  … and {len(a.sources) - 6} more"
            tip += "\nClick to see everything this arrow holds"
        self.setToolTip(tip)
        self._raise()
        self.update()

    def hoverLeaveEvent(self, ev):
        self.hover = False
        self._raise()
        self.update()

    def contextMenuEvent(self, ev):
        if not self.isSelected():
            self.scene().clearSelection()
            self.setSelected(True)
        if not self.aggregated:
            self.scene().arc_menu.emit(self.arc.key, ev.screenPos())
        else:
            self.scene().bundle_menu.emit([a.key for a in self.arcs_], ev.screenPos())
        ev.accept()

    def mouseDoubleClickEvent(self, ev):
        if self.aggregated:
            target = self.dst if isinstance(self.dst, SubmodelItem) else self.src
            if isinstance(target, SubmodelItem):
                self.scene().open_submodel.emit(target.sid)
        ev.accept()


class MaybeItem(ArcItem):
    """"These two may be connected": a wide pale band, straight or slightly bent, under everything else. It has no head and
    no number, so it cannot be taken for an arrow."""

    def __init__(self, ctx: Ctx, src: BoxItem, dst: BoxItem, arcs: list[Arc]):
        super().__init__(ctx, src, dst, arcs)
        self.setZValue(1)

    def _raise(self):
        pass                            # it stays under the arrows

    def label(self) -> str:
        return ""

    def quiet(self) -> bool:
        """Among many bands only those of the box that is selected or pointed at have their full width."""
        sc, hl = self.scene(), self.ctx.highlight_arcs
        if sc is None or len(sc.maybes) <= MANY_BANDS or (hl is not None and any(a.key in hl for a in self.arcs_)):
            return False
        return not any(b.hover or b.isSelected() for b in (self.src, self.dst))

    def _curve(self, bow: float) -> list:
        """Points from the edge of one box to the edge of the other; `bow` is how far the middle stands aside."""
        a, b = self.src.place(), self.dst.place()
        ax, ay, bx, by = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        far = math.hypot(bx - ax, by - ay) or 1.0
        mx, my = (ax + bx) / 2 - (by - ay) / far * bow * 2, (ay + by) / 2 + (bx - ax) / far * bow * 2

        def at(t):
            u = 1 - t
            return u * u * ax + 2 * u * t * mx + t * t * bx, u * u * ay + 2 * u * t * my + t * t * by

        def leaves(box, lo, hi):
            """Where the curve crosses the edge of a box: inside at `lo`, outside at `hi`."""
            for _ in range(14):
                t = (lo + hi) / 2
                x, y = at(t)
                lo, hi = (t, hi) if box[0] < x < box[2] and box[1] < y < box[3] else (lo, t)
            return lo
        t0, t1 = leaves(a, 0.0, 0.5), leaves(b, 1.0, 0.5)
        return [at(t0 + (t1 - t0) * k / 24) for k in range(25)]

    def update_geometry(self):
        boxes = self.ctx.items
        pts = self._curve(0.0)
        if len(boxes) <= 150:           # bent aside when another box stands in the way
            solid = np.array([it.place() for it in boxes.values() if it is not self.src and it is not self.dst],
                             dtype=float).reshape(-1, 4) + np.array([-6, -6, 6, 6])
            best = None
            for bow in (0.0, 45.0, -45.0, 90.0, -90.0, 140.0, -140.0, 200.0, -200.0, 300.0, -300.0):
                line = self._curve(bow)
                through = int(RT.hits(solid, np.array([(*p, *q) for p, q in zip(line, line[1:])])).any(axis=1).sum())
                if best is None or through < best:
                    best, pts = through, line
                if not through:
                    break
        if pts == self._drawn:
            return
        self.prepareGeometryChange()
        self._drawn = self.pts = pts
        self.length = sum(math.hypot(x2 - x1, y2 - y1) for (x1, y1), (x2, y2) in zip(pts, pts[1:]))
        self._path = square_path([QPointF(*q) for q in pts], 0)
        st = QPainterPathStroker()
        st.setWidth(16)
        self._shape = self._line_shape = st.createStroke(self._path)

    def paint(self, p, option, widget=None):
        if self.length < 4:
            return
        hl, nodes = self.ctx.highlight_arcs, self.ctx.highlight_nodes
        if (hl is not None and not any(a.key in hl for a in self.arcs_)) or (hl is None and nodes is not None):
            p.setOpacity(0.3)
        elif self.ctx.steps is not None and not self.hover and not self.isSelected():
            p.setOpacity(S.strength(self.steps_away()))
        color, wide = S.maybe_color(), 7.0
        if self.isSelected():
            color = T.mix(T.SELECT, T.CANVAS, 0.45)
        elif self.hover:
            color = T.mix(T.ARROW_REF, T.CANVAS, 0.25)
        elif self.quiet():
            color, wide = T.mix(T.ARROW_REF, T.CANVAS, 0.62), 2.0
        p.setPen(QPen(color, wide, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(self._path)
        p.setOpacity(1.0)

    def hoverEnterEvent(self, ev):
        self.hover = True
        net = self.ctx.net
        said = {"connected": "Checked: they are connected", "not connected": "Checked: no connection found"}
        lines = []
        for a in self.arcs_[:12]:
            lines.append(f"{net.nodes[a.parent].name} and {net.nodes[a.child].name} may be connected")
            if a.description:
                lines.append(a.description)
            lines.append(said.get(a.found, "Still to check") + ". It changes no number.")
        self.setToolTip("\n".join(lines))
        self.update()


# ------------------------------------------------------------------ notes

class GroupsItem(QGraphicsItem):
    """A light frame with a name around boxes of the same type that stand together (Network > Group by type)."""
    PAD, HEAD = 13.0, 25.0

    def __init__(self, ctx: Ctx):
        super().__init__()
        self.ctx = ctx
        self.frames: list = []          # (rectangle, type)
        self._was = None
        self.setZValue(-100)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def boundingRect(self):
        r = QRectF()
        for f, _t in self.frames:
            r = r.united(f)
        return r.adjusted(-2, -2, 2, 2) if self.frames else r

    def shape(self):
        return QPainterPath()           # a click goes through to the canvas

    def update_geometry(self):
        net, on = self.ctx.net, self.ctx.setting("by_type", False)
        boxes = {}
        if on and len(self.ctx.items) <= LY.GROUP_LIMIT:
            medical = self.ctx.medical
            for k, it in self.ctx.items.items():
                n = net.nodes.get(k)
                left, top, right, bottom = it.place()
                boxes[k] = (QRectF(left, top, right - left, bottom - top), MD.kind(n, medical) if n is not None else "")
        now = [(k, r.getRect(), t) for k, (r, t) in boxes.items()]
        if now == self._was:
            return
        self._was = now
        frames = []
        for t, members in LY.clusters(net, {k: (r.center().x(), r.center().y(), r.height()) for k, (r, _t) in boxes.items()},
                                      {k: t for k, (_r, t) in boxes.items()}):
            r = QRectF()
            for k in members:
                r = r.united(boxes[k][0])
            r = r.adjusted(-self.PAD, -self.HEAD, self.PAD, self.PAD)
            inside = set(members)
            if not any(r.intersects(q) for k, (q, _t) in boxes.items() if k not in inside):
                frames.append((r, t))
        self.prepareGeometryChange()
        self.frames = frames
        self.update()

    def paint(self, p, opt, widget=None):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for r, t in self.frames:
            c = S.type_color(t) if t in S.TYPES else T.TEXT_2
            p.setPen(QPen(T.mix(c, T.CANVAS, 0.68), 1))
            p.setBrush(T.mix(c, T.CANVAS, 0.955))
            p.drawRoundedRect(r, 4, 4)
            p.setPen(T.mix(c, T.TEXT, 0.25))
            p.setFont(T.font(8.5, True))
            p.drawText(QRectF(r.left() + 10, r.top() + 4, r.width() - 14, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, t)


class NoteItem(QGraphicsTextItem):
    def __init__(self, ctx: Ctx, box: TextBox):
        super().__init__()
        self.ctx = ctx
        self.uid = box.uid
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                      | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setFont(T.font(9))
        self.setDefaultTextColor(T.qc(T.NOTE_TEXT))
        self.setPlainText(box.text or "Note")
        self.setTextWidth(max(120.0, box.w))
        self.setPos(box.x, box.y)
        self.setZValue(2)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)

    @property
    def box(self) -> TextBox | None:
        for t in self.ctx.net.textboxes:
            if t.uid == self.uid:
                return t
        return None

    def paint(self, p, option, widget=None):
        r = self.boundingRect()
        b = self.box
        p.setPen(QPen(T.qc(T.NOTE_LINE), 1))
        p.setBrush(T.qc(b.color if b and b.color else T.NOTE))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 5, 5)
        option.state &= ~QStyle.StateFlag.State_Selected
        super().paint(p, option, widget)
        if self.isSelected():
            p.setPen(QPen(T.qc(T.SELECT), 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(-1.5, -1.5, 1.5, 1.5), 6, 6)

    def mouseDoubleClickEvent(self, ev):
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self.setFocus()
        super().mouseDoubleClickEvent(ev)

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        b = self.box
        if b is not None and b.text != self.toPlainText():
            b.text = self.toPlainText()
            self.ctx.doc.commit("Edit note", "look")

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            b = self.box
            if b is not None:
                b.x, b.y = self.pos().x(), self.pos().y()
            sc = self.scene()
            if sc is not None and not getattr(sc, "_loading", False):
                sc.moved = True
        return super().itemChange(change, value)


# ------------------------------------------------------------------ scene

class CanvasScene(QGraphicsScene):
    request_rename = Signal(str)
    renaming_moved = Signal()                    # the box whose name is being typed in place moved
    open_submodel = Signal(str)
    node_menu = Signal(str, object)
    arc_menu = Signal(object, object)
    submodel_menu = Signal(str, object)
    canvas_menu = Signal(object, object)
    bundle_menu = Signal(object, object)         # arc keys inside a line between sections, screen pos
    add_requested = Signal(str, object)          # tool, scene pos
    link_dropped = Signal(str, object, object)   # source node id, target (node id or None), scene pos

    def __init__(self, doc: Document):
        super().__init__()
        self.ctx = Ctx(doc)
        self.tool = "select"
        self.moved = False
        self.snap = False
        self._label_timer = QTimer(self, singleShot=True, interval=120)
        self._label_timer.timeout.connect(self.settle_labels)
        self._loading = False
        self.groups = None              # the frames around the types (GroupsItem)
        self.maybes: list = []          # the "maybe connected" lines
        self._planned = None            # (boxes, arrows, boxes with a point for a side, how the arrows run): see plan_arrows
        self._link_src = None
        self._link_line = None
        self.asleep = self.missed = False       # covered by the Playground, and whether something was left out meanwhile
        self.changes = self.ctx.changes = Changes(self)
        self.selectionChanged.connect(self._retrace)
        doc.changed.connect(self._studies_changed)
        self.setBackgroundBrush(T.qc(T.CANVAS))
        self.setItemIndexMethod(QGraphicsScene.ItemIndexMethod.BspTreeIndex)
        doc.nodeRenamed.connect(self._renamed)

    def _studies_changed(self, kind, _origin=None):
        if kind not in ("evidence", "look"):
            self.ctx._studies.clear()

    def _retrace(self):
        """With one node selected, its arrows show what it relies on and what follows from it."""
        nodes, arcs, subs, _notes = self.selected()
        one = nodes[0] if len(nodes) == 1 and not arcs and not subs and nodes[0] in self.doc.net.nodes else None
        now = S.trace(self.doc.net, one) if one else None
        steps = None
        if one:                             # a closed section is as near as the nearest node in it
            steps = {}
            for nid, k in S.steps_from(self.doc.net, one).items():
                box = self.doc.net.top_container(nid, self.ctx.submodel)
                if box is not None:
                    steps[box] = min(k, steps.get(box, k))
        if now != self.ctx.trace or steps != self.ctx.steps:
            self.ctx.trace, self.ctx.steps = now, steps
            for it in self.items():
                if type(it) is ArcItem:
                    it._raise()
            self.update()

    def _renamed(self, old: str, new: str):
        it = self.ctx.items.pop(old, None)
        if it is not None:
            it.nid = new
            self.ctx.items[new] = it

    @property
    def doc(self) -> Document:
        return self.ctx.doc

    # ---- building
    def rebuild(self):
        sel_nodes = {i.nid for i in self.selectedItems() if isinstance(i, NodeItem)}
        sel_subs = {i.sid for i in self.selectedItems() if isinstance(i, SubmodelItem)}
        sel_arcs = {i.arc.key for i in self.selectedItems() if isinstance(i, ArcItem) and not i.aggregated}
        self._loading = True
        self.blockSignals(True)
        self.clear()
        self._link_line = self._link_src = self.ctx.link_target = None
        self.maybes = []
        self.groups = None
        net = self.ctx.net
        view = self.ctx.submodel
        if view and view not in net.submodels:
            view = self.ctx.submodel = ""
        items = {}
        for n in net.nodes.values():
            if n.submodel == view:
                it = NodeItem(self.ctx, n.id)
                self.addItem(it)
                items[n.id] = it
        for s in net.submodels.values():
            if s.parent == view:
                it = SubmodelItem(self.ctx, s.id)
                self.addItem(it)
                items["@" + s.id] = it
        self.ctx.items = items
        groups: dict = {}
        maybes: dict = {}
        cache = {}

        def rep(nid):
            if nid not in cache:
                cache[nid] = net.top_container(nid, view)
            return cache[nid]
        self.external = {}
        for a in net.arcs.values():
            rp, rc = rep(a.parent), rep(a.child)
            if rp is None or rc is None:
                inside = a.child if rp is None and rc is not None else (a.parent if rc is None and rp is not None else None)
                if inside is not None and inside in items:
                    self.external.setdefault(inside, []).append(a)
                continue
            if rp == rc:
                continue
            if a.maybe:
                maybes.setdefault((rc, rp) if (rc, rp) in maybes else (rp, rc), []).append(a)
                continue
            groups.setdefault((rp, rc), []).append(a)
        for (rp, rc), arcs in groups.items():
            self.addItem(ArcItem(self.ctx, items[rp], items[rc], arcs))
        self.maybes = [MaybeItem(self.ctx, items[a], items[b], arcs) for (a, b), arcs in maybes.items()]
        for it in self.maybes:
            self.addItem(it)
        self._show_maybes()
        self.groups = GroupsItem(self.ctx)
        self.addItem(self.groups)
        self.plan_arrows()
        for t in net.textboxes:
            if t.submodel == view:
                self.addItem(NoteItem(self.ctx, t))
        for it in items.values():
            if isinstance(it, NodeItem) and it.nid in sel_nodes:
                it.setSelected(True)
            elif isinstance(it, SubmodelItem) and it.sid in sel_subs:
                it.setSelected(True)
        if sel_arcs:
            for it in self.items():
                if isinstance(it, ArcItem) and not it.aggregated and it.arc.key in sel_arcs:
                    it.setSelected(True)
        self.settle_labels()
        self.blockSignals(False)
        self._loading = False
        self.changes.rebuilt()
        self.update_scene_rect()
        self.selectionChanged.emit()

    def _show_maybes(self):
        show = self.ctx.setting("show_maybe", True) is not False
        for it in self.maybes:
            it.setVisible(show)

    def plan_arrows(self):
        """Work out together how all arrows run (see route.py): beside each other, and around the boxes in between."""
        for it in self.maybes:
            it.update_geometry()
        if self.groups is not None:
            self.groups.update_geometry()
        arcs = [it for it in self.items() if isinstance(it, ArcItem) and not isinstance(it, MaybeItem)]
        if not self._loading and len(arcs) > 4000:
            for a in arcs:              # in a web this large the arrows keep to the way they had
                a.update_geometry()
            return
        items = self.ctx.items
        was, self._loading = self._loading, True
        points = [k for k, it in items.items() if isinstance(it, NodeItem) and it.node.kind == UTILITY]
        boxes, joins = {k: it.place() for k, it in items.items()}, [(a.src.key(), a.dst.key()) for a in arcs]
        if self._planned is None or self._planned[:3] != (boxes, joins, points):
            ways = RT.plan(boxes, joins, look_around=len(items) <= 150 and len(arcs) <= 250, narrow=points)
            self._planned = (boxes, joins, points, ways)
        for a, way in zip(arcs, self._planned[3]):
            a.way = way
            a.update_geometry()
        self._loading = was

    def sleep(self, on: bool):
        """While the Playground covers the canvas nothing here is drawn: the network may be replaced meanwhile, and these boxes
        are still those of the old one."""
        if on:
            self.changes.rest()
            self.missed = self._label_timer.isActive()
            self._label_timer.stop()
        self.asleep = on

    def labels_later(self):
        """A box moved or a label changed: once things are still, the labels look for their spots again."""
        self._label_timer.start()

    def settle_labels(self):
        """In a very large network the labels stay in the middle of their arrows."""
        self._label_timer.stop()
        if self.asleep:
            self.missed = True
            return
        if not self._loading:
            self.plan_arrows()
        if len(self.ctx.items) <= 150:
            place_labels([it for it in self.items() if isinstance(it, ArcItem) and not isinstance(it, MaybeItem)], list(self.ctx.items.values()))

    def update_scene_rect(self):
        r = self.itemsBoundingRect()
        if r.isNull():
            r = QRectF(0, 0, 800, 600)
        self.setSceneRect(r.adjusted(-1500, -1200, 1500, 1200))

    def refresh(self, relayout: bool = False):
        if self.asleep:
            self.missed = True
            return
        self._show_maybes()
        for it in self.ctx.items.values():
            if relayout and isinstance(it, NodeItem):
                it.relayout(arrows=False)
            it.update()
        for it in {a for box in self.ctx.items.values() for a in box.arcs}:
            if not it.aggregated and it.arc.used and RU.of_arrow(self.ctx.net, *it.arc.key):
                it.update_geometry()        # the number that counts may be another one now
                it.update()
        if relayout:
            self.plan_arrows()
            self.labels_later()
        self.update()

    def node_item(self, nid: str):
        it = self.ctx.items.get(nid)
        return it if isinstance(it, NodeItem) else None

    # ---- selection helpers
    def select_all_of(self, items):
        """Exactly these. It is told once: everything beside the canvas follows the selection, and after each of hundreds of boxes
        that would take seconds."""
        self.blockSignals(True)
        try:
            self.clearSelection()
            for it in items:
                it.setSelected(True)
        finally:
            self.blockSignals(False)
        self.selectionChanged.emit()

    def selected(self):
        nodes, arcs, subs, notes = [], [], [], []
        try:
            items = self.selectedItems()
        except RuntimeError:        # the window is closing and the scene is already gone
            return nodes, arcs, subs, notes
        for it in items:
            if isinstance(it, NodeItem):
                nodes.append(it.nid)
            elif isinstance(it, SubmodelItem):
                subs.append(it.sid)
            elif isinstance(it, ArcItem):
                if not it.aggregated:
                    arcs.append(it.arc.key)
            elif isinstance(it, NoteItem):
                notes.append(it.uid)
        return nodes, arcs, subs, notes

    def selected_bundle(self):
        """Arc keys of the one selected line that stands for several arrows (or crosses a section), else None."""
        try:
            items = [it for it in self.selectedItems() if isinstance(it, ArcItem)]
        except RuntimeError:
            return None
        if len(items) == 1 and items[0].aggregated:
            return [a.key for a in items[0].arcs_]
        return None

    # ---- linking
    def start_link(self, src: BoxItem, pos: QPointF):
        self._link_src = src
        self._link_line = self.addPath(QPainterPath(src.pos()), QPen(T.qc(T.ACCENT), 2.0, Qt.PenStyle.DashLine))
        self._link_line.setZValue(50)

    def mouseMoveEvent(self, ev):
        if self._link_src is not None and self._link_line is not None:
            over = next((i for i in self.items(ev.scenePos()) if isinstance(i, NodeItem) and i is not self._link_src), None)
            self._aim(over)
            at, start = ev.scenePos(), self._link_src.place()
            end = over.place() if over is not None else (at.x(), at.y(), at.x(), at.y())      # over a node the line snaps to it
            inside = start[0] <= at.x() <= start[2] and start[1] <= at.y() <= start[3]
            pts = [start[:2], start[:2]] if inside else RT.Way().points(start, end)
            self._link_line.setPath(square_path([QPointF(*q) for q in pts]))
            self._link_line.setPen(QPen(T.qc(T.ACCENT), 2.0, Qt.PenStyle.SolidLine if over is not None else Qt.PenStyle.DashLine))
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def _aim(self, item):
        """Light up the node the arrow being drawn would end on."""
        old, self.ctx.link_target = self.ctx.link_target, item
        if old is not item:
            for it in (old, item):
                if it is not None:
                    it.update()

    def mouseReleaseEvent(self, ev):
        if self._link_src is not None:
            src = self._link_src
            self._aim(None)
            if self._link_line is not None:
                self.removeItem(self._link_line)
            self._link_src = self._link_line = None
            target = None
            for it in self.items(ev.scenePos()):
                if isinstance(it, NodeItem) and it is not src:
                    target = it.nid
                    break
            if isinstance(src, NodeItem):
                far = QLineF(src.pos(), ev.scenePos()).length() > max(src.size().width(), src.size().height()) * 0.75
                if target is not None or far:
                    self.link_dropped.emit(src.nid, target, ev.scenePos())
            ev.accept()
            return
        super().mouseReleaseEvent(ev)
        if self.moved:
            self.moved = False
            self.update_scene_rect()
            self.doc.move_items()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self.tool in ("chance", "decision", "utility", "submodel", "note"):
            hit = [i for i in self.items(ev.scenePos()) if isinstance(i, (BoxItem, NoteItem))]
            if not hit:
                self.add_requested.emit(self.tool, ev.scenePos())
                ev.accept()
                return
        super().mousePressEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        hit = self.items(ev.scenePos())
        if not hit and ev.button() == Qt.MouseButton.LeftButton:
            self.add_requested.emit("chance", ev.scenePos())
            ev.accept()
            return
        super().mouseDoubleClickEvent(ev)

    def contextMenuEvent(self, ev):
        hit = [i for i in self.items(ev.scenePos()) if isinstance(i, (BoxItem, ArcItem, NoteItem))]
        if not hit:
            self.canvas_menu.emit(ev.scenePos(), ev.screenPos())
            ev.accept()
            return
        super().contextMenuEvent(ev)


# ------------------------------------------------------------------ view

class CanvasView(QGraphicsView):
    zoom_changed = Signal(float)
    files_dropped = Signal(list, object, object)     # paths, node id or None, scene pos
    key_action = Signal(str)
    resized = Signal()
    pressed = Signal(str)                # a mouse button went down; the key of the box under it, or ""
    node_clicked = Signal(str)           # a plain click on a box that neither moved it nor set one of its states

    def __init__(self, scene: CanvasScene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                            | QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.SmartViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self._down = None
        self._pan = None
        self._pan_from = QPointF()
        self._pan_moved = False
        self._space = False
        self._menu_due = False              # a right-click whose menu has not been opened yet
        self._menu_clicked = False          # a right button has been pressed here at all (tests send bare menu requests)
        self.hint = ""
        self.show_grid = True
        self._strip = 0
        self.resizing = False           # the scroll bars move by themselves then, not because someone scrolls
        self.legend = S.Legend(self)

    def strip(self) -> int:
        """Height of the band under the drawing area, where the key lies: it never covers a node there."""
        return self._strip

    def set_strip(self, height: int):
        if height != self._strip:
            self._strip = height
            before, self.resizing = self.resizing, True
            try:
                self.setViewportMargins(0, 0, 0, height)
            finally:
                self.resizing = before

    def tall(self) -> int:
        """The height of the drawing area together with the band under it."""
        return self.viewport().height() + self._strip

    def zoom(self) -> float:
        return self.transform().m11()

    def set_zoom(self, z: float, anchor_center: bool = True):
        z = max(0.03, min(4.0, z))
        cur = self.zoom()
        if anchor_center:
            self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.scale(z / cur, z / cur)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.zoom_changed.emit(self.zoom())

    def fit(self, selected_only: bool = False):
        sc = self.scene()
        items = [i for i in (sc.selectedItems() if selected_only else sc.items()) if isinstance(i, (BoxItem, NoteItem))]
        if not items:
            self.resetTransform()
            self.centerOn(400, 300)
            self.zoom_changed.emit(self.zoom())
            return
        r = QRectF()
        for i in items:
            r = r.united(i.sceneBoundingRect())
        lines = {a for i in items if isinstance(i, BoxItem) for a in i.arcs if a.isVisible()}
        for a in lines:                         # arrows and bands may run outside the boxes they join
            if not selected_only or (a.src in items and a.dst in items):
                r = r.united(a._path.boundingRect())
        r = r.adjusted(-40, -40, 40, 40)
        self.legend.refresh()                   # it settles how high the drawing area is
        self.fitInView(r, Qt.AspectRatioMode.KeepAspectRatio)
        if self.zoom() > 1.25:
            self.set_zoom(1.25)
        self.centerOn(r.center())
        self.zoom_changed.emit(self.zoom())

    def resizeEvent(self, ev):
        before, self.resizing = self.resizing, True
        try:
            super().resizeEvent(ev)
        finally:
            self.resizing = before
        self.legend.refresh()
        self.resized.emit()

    def wheelEvent(self, ev):
        # the wheel zooms (like maps); Shift+wheel scrolls sideways, Alt+wheel scrolls up and down
        if ev.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.AltModifier):
            super().wheelEvent(ev)
            return
        d = ev.angleDelta().y()
        if d == 0:
            return
        f = 1.0015 ** d
        z = max(0.03, min(4.0, self.zoom() * f))
        f = z / self.zoom()
        self.scale(f, f)
        self.zoom_changed.emit(self.zoom())
        ev.accept()

    def _on_background(self, ev) -> bool:
        """A press on empty canvas with the select tool: no node, section, arrow or note under the pointer."""
        if self.dragMode() != QGraphicsView.DragMode.RubberBandDrag:
            return False
        return not any(isinstance(i, (BoxItem, ArcItem, NoteItem)) for i in self.items(ev.position().toPoint()))

    def mousePressEvent(self, ev):
        left = ev.button() == Qt.MouseButton.LeftButton
        self._down = ev.position() if left else None
        def at_pointer():
            return next((i for i in self.items(ev.position().toPoint()) if isinstance(i, (BoxItem, ArcItem, NoteItem))), None)
        under = at_pointer()
        self.pressed.emit(under.key() if isinstance(under, BoxItem) and ev.button() != Qt.MouseButton.RightButton else "")
        under = at_pointer()                # a name that was being typed is kept now, and that draws its box anew
        note("press", ev.button().name, type(under).__name__, "pan" if self._pan is not None else "")
        if ev.button() == Qt.MouseButton.RightButton:
            # The menu belongs to what is under the pointer: it is selected here, when the button goes down, so the
            # menu that follows (on some systems only when the button comes up) finds everything settled.
            if under is not None and not under.isSelected():
                self.scene().clearSelection()
                under.setSelected(True)
            self._menu_due = True           # this click still owes its menu
            self._menu_clicked = True
            pos = ev.position().toPoint()
            QTimer.singleShot(350, lambda: self._late_menu(pos))    # in case neither the request nor the release comes
            ev.accept()
            return
        boxing = ev.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier)
        if ev.button() == Qt.MouseButton.MiddleButton or (left and self._space) or (left and not boxing and self._on_background(ev)):
            # Dragging the background moves the view; Shift- or Ctrl-drag draws a box to select several nodes.
            self._pan = ev.position()
            self._pan_from = ev.position()
            self._pan_moved = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._pan is not None and not ev.buttons() & (Qt.MouseButton.LeftButton | Qt.MouseButton.MiddleButton):
            # the button came up somewhere this view did not see (a menu was closing): the drag is over
            note("pan ended without a release")
            self._pan = None
            self.setCursor(Qt.CursorShape.OpenHandCursor if self._space else Qt.CursorShape.ArrowCursor)
        if self._pan is not None:
            d = ev.position() - self._pan
            self._pan = ev.position()
            if (ev.position() - self._pan_from).manhattanLength() > 3:
                self._pan_moved = True
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - d.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - d.y()))
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def contextMenuEvent(self, ev):
        # One right-click, one menu. Some systems ask for the menu when the button goes down, some when it comes up,
        # and now and then the request does not come at all: then the release of the button opens it (below).
        note("menu request", ev.reason().name, "due" if self._menu_due else "not due")
        if ev.reason() == QContextMenuEvent.Reason.Mouse:
            if not self._menu_due and self._menu_clicked:
                ev.accept()
                return
            self._menu_due = False
        self.pressed.emit("")               # keep a name that is being typed first: it draws its box anew
        super().contextMenuEvent(ev)

    def mouseReleaseEvent(self, ev):
        note("release", ev.button().name, "due" if self._menu_due else "")
        if ev.button() == Qt.MouseButton.RightButton and self._pan is None:
            self._menu_clicked = True
            if self._menu_due:
                pos = ev.position().toPoint()
                QTimer.singleShot(0, lambda: self._late_menu(pos))
            ev.accept()
            return
        if self._pan is not None:
            self._pan = None
            self.setCursor(Qt.CursorShape.OpenHandCursor if self._space else Qt.CursorShape.ArrowCursor)
            if not self._pan_moved and ev.button() == Qt.MouseButton.LeftButton and not self._space:
                self.scene().clearSelection()       # a plain click on the background still clears the selection
            ev.accept()
            return
        it = self.itemAt(ev.position().toPoint()) if ev.button() == Qt.MouseButton.LeftButton else None
        while it is not None and not isinstance(it, NodeItem):
            it = it.parentItem()
        plain = not ev.modifiers() and self.scene().tool == "select" and self._down is not None and \
            (ev.position() - self._down).manhattanLength() < QApplication.startDragDistance()
        super().mouseReleaseEvent(ev)
        if it is not None and plain and not it._did_click:
            self.node_clicked.emit(it.nid)

    def keyPressEvent(self, ev):
        focus = self.scene().focusItem()
        if isinstance(focus, NoteItem) and focus.textInteractionFlags() != Qt.TextInteractionFlag.NoTextInteraction:
            super().keyPressEvent(ev)
            return
        k = ev.key()
        if k == Qt.Key.Key_Space and not ev.isAutoRepeat():
            self._space = True
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            return
        mapping = {Qt.Key.Key_Delete: "delete", Qt.Key.Key_Backspace: "delete", Qt.Key.Key_F2: "rename",
                   Qt.Key.Key_Escape: "escape", Qt.Key.Key_Return: "enter", Qt.Key.Key_Enter: "enter"}
        if k in mapping:
            self.key_action.emit(mapping[k])
            return
        if k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down) and self.scene().selectedItems():
            step = 10 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 2
            dx = {Qt.Key.Key_Left: -step, Qt.Key.Key_Right: step}.get(k, 0)
            dy = {Qt.Key.Key_Up: -step, Qt.Key.Key_Down: step}.get(k, 0)
            for it in self.scene().selectedItems():
                if isinstance(it, (BoxItem, NoteItem)):
                    it.setPos(it.pos() + QPointF(dx, dy))
            self.scene().moved = False
            self.scene().doc.move_items("Nudge")
            return
        if not ev.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            letters = {Qt.Key.Key_N: "tool:chance", Qt.Key.Key_A: "tool:arrow", Qt.Key.Key_V: "tool:select",
                       Qt.Key.Key_T: "target", Qt.Key.Key_W: "watch"}
            if k in letters:
                self.key_action.emit(letters[k])
                return
        super().keyPressEvent(ev)

    def _late_menu(self, pos):
        if self._menu_due:                  # nothing asked for the menu of this click: open it now
            note("late menu")
            self._menu_due = False
            super().contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, self.viewport().mapToGlobal(pos)))

    def focusOutEvent(self, ev):
        # Space held for moving the view must not stay "held" when the key comes up somewhere else
        if self._space:
            self._space = False
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().focusOutEvent(ev)

    def keyReleaseEvent(self, ev):
        if ev.key() == Qt.Key.Key_Space and not ev.isAutoRepeat():
            self._space = False
            self.setCursor(Qt.CursorShape.ArrowCursor)
            return
        super().keyReleaseEvent(ev)

    def drawBackground(self, p, rect):
        p.fillRect(rect, T.qc(T.CANVAS))
        z = self.zoom()
        if not self.show_grid or z < 0.45:
            return
        step = 20.0
        left = math.floor(rect.left() / step) * step
        top = math.floor(rect.top() / step) * step
        p.setPen(QPen(T.qc(T.DOT), 1.6 / z))
        pts = []
        x = left
        while x < rect.right():
            y = top
            while y < rect.bottom():
                pts.append(QPointF(x, y))
                y += step
            x += step
        if len(pts) < 40000:
            p.drawPoints(pts)

    def drawForeground(self, p, rect):
        if self.hint and not self.scene().ctx.items and not self.scene().ctx.net.textboxes:
            p.save()
            p.resetTransform()
            self._paint_start(p, QRectF(self.viewport().rect()))
            p.restore()

    def _paint_start(self, p, vr):
        """An empty canvas says in one quiet line how to begin."""
        p.setFont(T.font(10.5))
        p.setPen(T.qc(T.TEXT_3))
        p.drawText(vr, Qt.AlignmentFlag.AlignCenter, self.hint)

    # ---- drag and drop
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls() or ev.mimeData().hasFormat(CLIP_MIME) or ev.mimeData().hasFormat("application/x-dwm-source"):
            ev.acceptProposedAction()
        else:
            super().dragEnterEvent(ev)

    def dragMoveEvent(self, ev):
        if ev.mimeData().hasUrls() or ev.mimeData().hasFormat(CLIP_MIME) or ev.mimeData().hasFormat("application/x-dwm-source"):
            ev.acceptProposedAction()
        else:
            super().dragMoveEvent(ev)

    def dropEvent(self, ev):
        md = ev.mimeData()
        pos = self.mapToScene(ev.position().toPoint())
        target = None
        for it in self.scene().items(pos):
            if isinstance(it, NodeItem):
                target = ("node", it.nid)
                break
            if isinstance(it, ArcItem) and not it.aggregated:
                target = ("arc", it.arc.key)
                break
        if md.hasFormat("application/x-dwm-source") or md.hasFormat(CLIP_MIME):
            self.files_dropped.emit([md], target, pos)
            ev.acceptProposedAction()
        elif md.hasUrls():
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            self.files_dropped.emit(paths, target, pos)
            ev.acceptProposedAction()

    # ---- export
    def export_image(self, path: str, scale: float = 2.0, selected_only: bool = False):
        sc = self.scene()
        items = [i for i in sc.items() if isinstance(i, (BoxItem, NoteItem, ArcItem))]
        r = QRectF()
        for i in items:
            r = r.united(i.sceneBoundingRect())
        if r.isNull():
            r = QRectF(0, 0, 400, 300)
        r = r.adjusted(-30, -30, 30, 30)
        sel = sc.selectedItems()
        sc.blockSignals(True)
        look = T.tokens() if T.dark() else None     # a picture is for a white page, whatever the theme
        if look is not None:
            T.use(T.THEMES["plain"][1])
        sc.changes.hidden = True
        near = sc.ctx.trace, sc.ctx.steps
        sc.ctx.trace = sc.ctx.steps = None          # a picture shows the whole network, not one node's surroundings
        for i in sel:
            i.setSelected(False)
        ext = os.path.splitext(path)[1].lower()
        try:
            if ext == ".svg":
                g = QSvgGenerator()
                g.setFileName(path)
                g.setSize(r.size().toSize())
                g.setViewBox(QRectF(0, 0, r.width(), r.height()))
                g.setTitle(sc.ctx.net.name)
                p = QPainter(g)
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.fillRect(QRectF(0, 0, r.width(), r.height()), T.qc("#FFFFFF"))
                self._render_items(p, r)
                p.end()
            elif ext == ".pdf":
                from PySide6.QtGui import QPageSize, QPdfWriter
                from PySide6.QtCore import QMarginsF
                w = QPdfWriter(path)
                w.setPageSize(QPageSize(QSizeF(r.width() * 0.75, r.height() * 0.75), QPageSize.Unit.Point))
                w.setPageMargins(QMarginsF(0, 0, 0, 0))
                p = QPainter(w)
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                sx = w.width() / r.width()
                p.scale(sx, sx)
                self._render_items(p, r)
                p.end()
            else:
                scale = min(scale, 12000.0 / max(r.width(), r.height()))
                img = QImage(int(r.width() * scale), int(r.height() * scale), QImage.Format.Format_ARGB32)
                img.fill(T.qc("#FFFFFF"))
                p = QPainter(img)
                p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
                p.scale(scale, scale)
                self._render_items(p, r)
                p.end()
                img.save(path)
        finally:
            sc.changes.hidden = False
            sc.ctx.trace, sc.ctx.steps = near
            if look is not None:
                T.use(look)
            for i in sel:
                i.setSelected(True)
            sc.blockSignals(False)

    def _render_items(self, p, r):
        sc = self.scene()
        old = sc.backgroundBrush()
        grid = self.show_grid
        self.show_grid = False
        sc.setBackgroundBrush(QBrush(Qt.BrushStyle.NoBrush))
        sc.render(p, QRectF(0, 0, r.width(), r.height()), r)
        sc.setBackgroundBrush(old)
        self.show_grid = grid
