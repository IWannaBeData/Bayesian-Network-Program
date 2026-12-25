"""The surface of the Playground: a page of logic (core/logic.py) that stays quick with tens of thousands of nodes.

There is no object per box. Everything is drawn from the arrays of the page: what lies outside the window is left out,
boxes and lines go to the painter in one piece, and the finished picture is kept, so that pointing, selecting and
dragging only draw what changes on top of it. Far out, names give way to those of the most connected nodes, and the
arrows between groups are drawn as one line each. Where the lines run is worked out in core/lanes.py."""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QLineF, QPointF, QRectF, QSizeF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QLineEdit, QWidget
from shiboken6 import wrapInstance

from ..core import lanes as LN
from ..core.logic import BOX_H, BOX_W, GAP_X, HEAD, ROW, Logic, LogicError, neat
from . import motion
from . import signs as SG
from . import theme as T

NAMES = 0.38                # from this zoom on every box carries its name,
WHOLE = 0.8                 # and from this one on all of it: before, the letters stay large enough to read and the end is left out
SMALLEST, LARGEST = 0.0005, 3.0
GLIDE, GLIDES = 0.22, 600       # seconds that boxes take to a new place, and how many at most are shown on their way
LINES = 4000                # more arrows than this in one picture say nothing: they show for what is pointed at or selected
APART = 260                 # up to this many arrows between groups are drawn one by one
SHOWN_TRIOS = 8             # up to this many confounder triangles are always filled in
SIDE = 12.0                 # where a name starts in its box


def _rects(p: QPainter, a: np.ndarray):
    """Draw rectangles given as rows of left, top, width, height."""
    if len(a):
        a = np.ascontiguousarray(a, dtype=np.float64)
        p.drawRects(wrapInstance(a.ctypes.data, QRectF), len(a))


def _lines(p: QPainter, a: np.ndarray):
    if len(a):
        a = np.ascontiguousarray(a, dtype=np.float64)
        p.drawLines(wrapInstance(a.ctypes.data, QLineF), len(a))


class Scene:
    """What there is to draw, in the measure of the page. Made again after every change, which takes a few thousandths of a
    second for 50,000 nodes."""

    BENT = 33                       # points of a line that is drawn freely

    def __init__(self, page: Logic, focus=None, shift=None, way=None):
        """`shift`: what the pointer has taken along: (which nodes, which groups, dx, dy). `way`: everything on its way from
        an earlier scene to where it stands now: (that scene, how far, from 0 to 1)."""
        n = page.n
        x, y = page.x[:n].copy(), page.y[:n].copy()     # (what it shows stays so, whatever happens on the page afterwards)
        self.page, self.focus = page, focus
        group = page.group[:n]
        self.frames = {}
        if focus is None:
            hidden = page.hidden()
            shown = page.alive[:n] & ~hidden
            self.frames = {g: page.frame(g) for g in page.groups_on()}
        else:
            x, y, shown = focus.x, focus.y, focus.shown
            hidden = np.zeros(n, bool)
        if shift is not None:                       # what is being dragged stands where the pointer has it
            mask, groups, dx, dy = shift
            x, y = np.where(mask, x + dx, x), np.where(mask, y + dy, y)
            for g in groups:
                fx, fy, fw, fh = self.frames[g]
                self.frames[g] = (fx + dx, fy + dy, fw, fh)
        if way is not None:
            was, t = way
            k = min(n, len(was.x))
            both = np.flatnonzero(shown[:k] & was.shown[:k])
            x[both], y[both] = was.x[both] + (x[both] - was.x[both]) * t, was.y[both] + (y[both] - was.y[both]) * t
            for g in self.frames.keys() & was.frames.keys():
                self.frames[g] = tuple(a + (b - a) * t for a, b in zip(was.frames[g], self.frames[g]))
        self.x, self.y, self.shown, self.hidden = x, y, shown, hidden
        self.ids = np.flatnonzero(shown)
        # the sides a line leaves from and comes in at; for a node in a folded group those of the group
        self.left, self.right = x.copy(), x + BOX_W
        self.mid, self.half = y + BOX_H / 2, np.full(n, BOX_H / 2)
        for g, (fx, fy, fw, fh) in self.frames.items():
            if page.groups[g]["folded"]:
                inside = np.flatnonzero(page.alive[:n] & (group == g))
                self.left[inside], self.right[inside], self.mid[inside], self.half[inside] = fx, fx + fw, fy + fh / 2, fh / 2
        self._sorted = self._ways = self._solid = None
        self._legs: dict = {}

    # ---- which arrows are a line of their own, and which share one
    def _sort(self):
        """single: links with a line each. lumps: (from, to, links) for one line that stands for several; a node is its
        number there, a group n + its number."""
        if self._sorted is not None:
            return self._sorted
        page, n, focus = self.page, self.page.n, self.focus
        group, shown, hidden = page.group[:n], self.shown, self.hidden
        live = page.links()
        a, b = page.a[live].astype(np.int64), page.b[live].astype(np.int64)
        lumps = []
        if focus is not None:                       # what its neighbors have among themselves only while they are few
            keep = shown[a] & shown[b]
            if int(shown.sum()) > 30:
                keep &= (a == focus.center) | (b == focus.center)
            self._sorted = live[keep], lumps
            return self._sorted
        if not self.frames:
            self._sorted = live, lumps
            return self._sorted
        ga, gb = group[a].astype(np.int64), group[b].astype(np.int64)
        across = (ga != gb) & ((ga >= 0) | (gb >= 0))
        shut = hidden[a] | hidden[b]
        gone = shut & ~across                       # inside a folded group
        ua, ub = np.where(ga >= 0, n + ga, a), np.where(gb >= 0, n + gb, b)
        one = np.zeros(len(live), bool)
        if int(across.sum()) > APART:
            one = across.copy()
        else:
            one = across & shut
            ua, ub = np.where(hidden[a], ua, a), np.where(hidden[b], ub, b)
            # everything in a frame leads to the same thing (or follows from it): one line from the frame says that
            size = np.bincount(group[shown & (group >= 0)], minlength=len(page.groups))
            for mine, g, other, unit in ((0, ga, b, "a"), (1, gb, a, "b")):
                rest = np.flatnonzero(across & ~one & (g >= 0) & (group[other] < 0))
                if not len(rest):
                    continue
                code = g[rest] * n + other[rest]
                _u, back, count = np.unique(code, return_inverse=True, return_counts=True)
                known = page.sure[live[rest]]
                sure = np.bincount(back, known)         # (what is only suspected keeps a dashed line of its own beside it)
                full = (count >= 2) & (count == size[_u // n]) & (sure != 1)
                these = rest[full[back] & (known | (sure == 0)[back])]
                one[these] = True
                if unit == "a":
                    ua[these] = n + ga[these]
                else:
                    ub[these] = n + gb[these]
        if one.any():
            at = np.flatnonzero(one)
            code = ua[at] * (n + len(page.groups) + 1) + ub[at]
            order = np.argsort(code, kind="stable")
            cut = np.flatnonzero(np.diff(code[order])) + 1
            for part in np.split(at[order], cut):
                lumps.append((int(ua[part[0]]), int(ub[part[0]]), live[part]))
        self._sorted = live[~one & ~gone], lumps
        return self._sorted

    @property
    def single(self) -> np.ndarray:
        return self._sort()[0]

    @property
    def lumps(self) -> list:
        return self._sort()[1]

    # ---- where the lines run
    def solid(self) -> np.ndarray:
        """Left, top, right, bottom of all that a line may not cross."""
        if self._solid is None:
            ids = self.ids
            boxes = np.column_stack((self.x[ids], self.y[ids], self.x[ids] + BOX_W, self.y[ids] + BOX_H))
            shut = [(x, y, x + w, y + h) for g, (x, y, w, h) in self.frames.items() if self.page.groups[g]["folded"]]
            self._solid = np.concatenate((boxes, np.array(shut, dtype=float).reshape(-1, 4)))
        return self._solid

    def _open(self) -> tuple[np.ndarray, np.ndarray]:
        """The open frames, and for each group its place among them (or -1)."""
        where = np.full(len(self.page.groups) + 1, -1, dtype=np.int64)
        rects = []
        for g, (x, y, w, h) in self.frames.items():
            if not self.page.groups[g]["folded"]:
                where[g] = len(rects)
                rects.append((x, y, x + w, y + h))
        return np.array(rects, dtype=float).reshape(-1, 4), where

    def _ends(self, i: np.ndarray) -> np.ndarray:
        return np.column_stack((self.left[i], self.mid[i] - self.half[i], self.right[i], self.mid[i] + self.half[i], self.mid[i]))

    def _plan(self, singles: np.ndarray, lumps: list, nudge: float = 0.0) -> LN.Ways:
        page, n = self.page, self.page.n
        a, b = page.a[singles].astype(np.int64), page.b[singles].astype(np.int64)
        frames, where = self._open()
        group = page.group[:n]
        source, target = self._ends(a), self._ends(b)
        own = np.column_stack((where[group[a]], where[group[b]])) if len(frames) else None
        origin, key = a, b
        if lumps:
            ua, ub = np.array([u for u, _v, _l in lumps]), np.array([v for _u, v, _l in lumps])
            more1, more2 = np.array([self._unit(u) for u in ua.tolist()]), np.array([self._unit(u) for u in ub.tolist()])
            more1[:, 4] = self._ports(ua, more1, more2)
            source, target = np.concatenate((source, more1)), np.concatenate((target, more2))
            origin, key = np.concatenate((a, ua)), np.concatenate((b, ub))
            if own is not None:
                mine = [[int(where[u - n]) if u >= n else int(where[group[u]]) for u in ends] for ends in zip(ua.tolist(), ub.tolist())]
                own = np.concatenate((own, np.array(mine, dtype=np.int64).reshape(-1, 2)))
        return LN.plan(source, target, origin, key, self.solid(), frames, own, look=len(self.ids) <= 4000, nudge=nudge)

    def _unit(self, u: int) -> tuple:
        if u >= self.page.n:
            x, y, w, h = self.frames[u - self.page.n]
            return x, y, x + w, y + h, y + h / 2
        return tuple(self._ends(np.array([u]))[0].tolist())

    def _ports(self, ua: np.ndarray, source: np.ndarray, target: np.ndarray) -> np.ndarray:
        """At which height each line leaves a group: level with where it goes when that is possible, and apart from the others."""
        out = source[:, 4].copy()
        for u in np.unique(ua[ua >= self.page.n]).tolist():
            mine = np.flatnonzero(ua == u)
            top, bottom = source[mine[0], 1], source[mine[0], 3]
            top, bottom = (top + HEAD, bottom - 10) if not self.page.groups[u - self.page.n]["folded"] else (top + 5, bottom - 5)
            mine = mine[np.argsort(target[mine, 4], kind="stable")]
            step = min(9.0, (bottom - top) / max(1, len(mine) - 1)) if len(mine) > 1 else 0.0
            at = np.clip(target[mine, 4], top, bottom)
            for k in range(1, len(at)):
                at[k] = max(at[k], at[k - 1] + step)
            at[-1] = min(at[-1], bottom)
            for k in range(len(at) - 2, -1, -1):
                at[k] = min(at[k], at[k + 1] - step)
            out[mine] = at
        return out

    def ways(self) -> LN.Ways:
        """The way of every line that is there all the time: first the single ones, then the lumps."""
        if self._ways is None:
            single, lumps = self._sort()
            self._ways = self._plan(single if len(single) <= LINES else single[:0], lumps)
        return self._ways

    def ways_of(self, links: np.ndarray, nudge: float = 0.0) -> LN.Ways:
        """The ways of some links, each on its own: the ones they have in the whole picture where that shows them."""
        single, lumps = self._sort()
        if len(single) <= LINES and len(links) and not nudge:
            at = np.searchsorted(single, links)
            at = np.minimum(at, len(single) - 1)
            if len(single) and (single[at] == links).all():
                return self.ways().of(at, len(single) + len(lumps))
        return self._plan(links, [], nudge)

    def leg(self, k: int, end: str, alone: bool = False) -> np.ndarray:
        """The line from a confounder to one of the two things it leads to: straight, or round whatever stands in between.
        `alone`: everything else is faded. Then a line that found no way round goes straight ahead, so that the three always
        show as a triangle."""
        t = self.page.trios[k]
        c = t["c"]
        got = self._way(c, t[end])
        if alone and (len(got) != self.BENT or len(self._way(c, t["b" if end == "a" else "a"])) != self.BENT):
            got = self._way(c, t[end], t["b" if end == "a" else "a"])
        return got

    def _way(self, c: int, e: int, only: int = -1) -> np.ndarray:
        """`only`: the one thing that is in the way; without it, everything is."""
        got = self._legs.get((c, e, only))
        if got is None:
            got = self._legs[c, e, only] = self._leg(c, e, np.array([self._unit(only)])[:, :4] if only >= 0 else self.solid())
        return got

    def _leg(self, c: int, e: int, boxes: np.ndarray) -> np.ndarray:
        (l1, t1, r1, b1, m1), (l2, t2, r2, b2, m2) = self._unit(c), self._unit(e)
        lo, hi = (min(l1, l2) - 170, min(t1, t2) - 170), (max(r1, r2) + 170, max(b1, b2) + 170)
        near = boxes[(boxes[:, 0] < hi[0]) & (boxes[:, 2] > lo[0]) & (boxes[:, 1] < hi[1]) & (boxes[:, 3] > lo[1])]
        near = near[~((near[:, 0] == l1) & (near[:, 1] == t1)) & ~((near[:, 0] == l2) & (near[:, 1] == t2))]

        def hits(line):
            q = line[1:-1]
            return int(((q[:, None, 0] > near[None, :, 0] - 2) & (q[:, None, 0] < near[None, :, 2] + 2)
                        & (q[:, None, 1] > near[None, :, 1] - 2) & (q[:, None, 1] < near[None, :, 3] + 2)).sum())
        tries = []
        t = np.linspace(0.0, 1.0, self.BENT)[:, None]
        if l2 - r1 >= 8 or l1 - r2 >= 8:
            p, q = np.array((r1, m1) if l2 >= r1 else (l1, m1)), np.array((l2, m2) if l2 >= r1 else (r2, m2))
            across = np.array((-(q - p)[1], (q - p)[0])) / max(1.0, np.hypot(*(q - p)))
            if across[1] > 0:                           # over the top first
                across = -across
            for bend in (0, 44, -44, 80, -80, 130, -130, 200, -200):
                tries.append((1 - t) ** 2 * p + 2 * t * (1 - t) * ((p + q) / 2 + across * bend) + t ** 2 * q)
        else:
            p, q = np.array(((l1 + r1) / 2, m1)), np.array(((l2 + r2) / 2, m2))
            if t2 >= b1 or t1 >= b2:                    # one above the other: from edge to edge
                down = 1 if t2 >= b1 else -1
                u, v = ((b1 if down > 0 else t1) - p[1]) / (q[1] - p[1]), ((t2 if down > 0 else b2) - p[1]) / (q[1] - p[1])
                p, q = p + (q - p) * u, p + (q - p) * v
                tries.append(p + (q - p) * t)
            for side, x1, x2 in ((-1, l1, l2), (1, r1, r2)):
                for far in (34.0, 60.0, 100.0):
                    x3 = (min(x1, x2) - far) if side < 0 else (max(x1, x2) + far)
                    p0, p1, p2, p3 = (np.array(v) for v in ((x1, m1), (x3, m1), (x3, m2), (x2, m2)))
                    tries.append((1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t ** 2 * p2 + t ** 3 * p3)
        count = []
        for line in tries:
            count.append(hits(line))
            if not count[-1]:
                return line
        # nothing drawn freely gets by: along the lanes between the boxes, a little beside the other lines
        source, target = np.array([(l1, t1, r1, b1, m1)]), np.array([(l2, t2, r2, b2, m2 - 7.0)])
        way = LN.plan(source, target, [0], [1], boxes, look=len(boxes) <= 4000, nudge=4.0)
        if len(way.pieces):
            return np.concatenate((way.pieces[:, :2], way.pieces[-1:, 2:]))
        return tries[int(np.argmin(count))]


class Focus:
    """One node and only what it is connected with, in columns: what leads to it on the left, what it leads to on the right."""

    def __init__(self, page: Logic, center: int):
        self.center = center
        n = page.n
        self.x, self.y, self.shown = page.x[:n].copy(), page.y[:n].copy(), np.zeros(n, bool)
        causes, after = page.causes(center), page.leads_to(center)
        after = np.setdiff1d(after, causes)
        self.shown[causes] = self.shown[after] = self.shown[center] = True
        self.x[center], self.y[center] = 0.0, -ROW / 2      # level with the lane between two rows
        names = page.names

        def look(rows):
            wide = (math.ceil(len(causes) / rows) + math.ceil(len(after) / rows)) * (BOX_W + GAP_X) + BOX_W + 220.0
            return max(wide / 1.7, rows * ROW)
        best = min(range(10, 400), key=look)
        for side, ids in ((-1, causes), (1, after)):
            k = len(ids)
            if not k:
                continue
            kinds = dict(zip(ids.tolist(), page.kind[ids].tolist()))
            order = np.array(sorted(ids.tolist(), key=lambda i: (kinds[i] < 0, kinds[i], names[i].casefold())), dtype=np.int64)
            cols = math.ceil(k / best)
            rows = math.ceil(k / cols)
            c, r = np.arange(k) // rows, np.arange(k) % rows
            here = np.where(c == cols - 1, k - (cols - 1) * rows, rows)
            self.x[order] = side * ((BOX_W + 110.0) + c * (BOX_W + GAP_X))
            self.y[order] = (r - (here + 1) // 2) * ROW


class Field(QWidget):
    picked = Signal()                   # something else is selected
    edited = Signal()                   # the page changed
    said = Signal(str)
    asked = Signal(object)              # right click, with the place on the screen
    gone = Signal(str)                  # several things were deleted at once: what, in words

    def __init__(self, page: Logic, parent=None):
        super().__init__(parent)
        self.setObjectName("playField")
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(200, 160)
        self.values = None              # callable(node) -> (text, "" or "missing" or "set") while the real numbers show
        self.marks = None               # callable(link) -> text for the arrows of what is selected, the same way
        self._idle = QTimer(self)
        self._idle.setSingleShot(True)
        self._idle.timeout.connect(self._sharp)
        self._dpr = 1.0                 # pixels of the screen (or of a picture that is saved) for one of ours
        self.beside = 0                 # so much of the right side is kept free for the card
        self._edit = None
        self.took = 0.0                 # seconds the last whole picture took
        self.set_page(page)

    # ------------------------------------------------------------ what is shown
    def set_page(self, page: Logic):
        self.page = page
        self.z, self.ox, self.oy = 1.0, -300.0, -200.0
        self.focus = None
        self.sel = np.zeros(0, bool)
        self.sel_links: list[int] = []
        self.sel_group = -1
        self.hot = None
        self.mode = None                # what the pointer is doing: pan, press, move, box, wire
        self.trio = None                # {"sure", "ends": [node, node], "at"} while a confounder is being picked
        self._scene = self._scene_key = None
        self._base = self._base_key = None
        self._text = {}
        self._drag = None
        self._loops = (None, None)
        self._finals = None             # (the shape of the page, what everything leads to in it)
        self._above = set()             # whose whole name stands above a box that is too small for it
        self._moved_on = False
        self._whole = (1.0, None)       # the view that showed everything: while it stays so, it does in a window of another size too
        self._glide = None              # (the scene from before, its view, when it began) while boxes go to new places
        self.close_editor()
        self.update()

    def scene(self) -> Scene:
        key = (self.page.rev, self.page.n, id(self.focus))
        if self._scene_key != key:
            if self.focus is not None:
                alive = self.page.alive[:self.page.n]
                if len(self.focus.shown) != self.page.n or not alive[self.focus.center]:
                    self.refocus()
                self.focus.shown &= self.page.alive[:self.page.n]
            self._scene, self._scene_key = Scene(self.page, self.focus), (self.page.rev, self.page.n, id(self.focus))
        return self._scene

    def refresh(self):
        """Look again: the page changed, or the colors did."""
        if len(self.sel) != self.page.n:
            was, self.sel = self.sel, np.zeros(self.page.n, bool)
            self.sel[:min(len(was), self.page.n)] = was[:self.page.n]
        self.sel &= self.page.alive[:self.page.n]
        self.sel_links = [ln for ln in self.sel_links if self.page.on[ln]]
        if self.sel_group >= 0 and not self.page.groups[self.sel_group]["on"]:
            self.sel_group = -1
        self.hot = None
        self._base_key = None
        self.update()

    def show_values(self, values=None, marks=None):
        """The real numbers in the boxes and on the arrows of what is selected, or none."""
        self.values, self.marks = values, marks
        self._text = {}                             # names make room for them
        self.refresh()

    def changed(self, glide: bool = True):
        """After an edit: draw it and tell the others. What stands somewhere else now goes there before one's eyes."""
        was = self._scene
        if self.mode not in (None, "pan"):          # what the pointer was about to do was about the page as it was
            self._let_go()
        if self.trio is not None and not self.page.alive[self.trio["ends"]].all():
            self.stop_trio()                        # one of the two is gone
        if self.focus is not None:
            self.refocus()
        self.refresh()
        self._glide = None
        if glide and was is not None and was.page is self.page and was.focus is None is self.focus and len(was.ids) <= GLIDES and self.isVisible():
            now, k = self.scene(), min(len(was.x), self.page.n)
            both = np.flatnonzero(was.shown[:k] & now.shown[:k])
            if len(both) and max(np.abs(was.x[both] - now.x[both]).max(), np.abs(was.y[both] - now.y[both]).max()) > 1 and motion.motion_on():
                self._glide = was, (self.z, self.ox, self.oy), time.perf_counter()
        self.edited.emit()

    def do(self, what, *args, **kw):
        """Run an edit of the page; when it cannot be done, say why. -> what it gave (True if that is nothing), or None"""
        page = self.page
        was, whole = (page.shape, page.filed), page.by_type and self.all_in_view()
        try:
            out = what(*args, **kw)
            out = True if out is None else out
        except LogicError as e:
            self.said.emit(str(e))
            out = None
        kept = (page.shape, page.filed) != was and page.keep_tidy(self.aspect())
        self.changed()
        if kept and whole and not self.all_in_view():
            self.look_at()
        return out

    def aspect(self) -> float:
        """How many times as wide as high the page may be, to fill what one sees of it: beside the card, as long as the names of
        so many boxes can still be read there."""
        wide, high = self.width() - 72, max(1, self.height() - 72)
        takes = len(self.page) * (BOX_W + GAP_X) * ROW / 0.6        # (with what stays free between them)
        if (wide - self.beside) * high > takes * NAMES ** 2:
            wide -= self.beside
        return max(0.8, min(3.0, wide / high))

    def too_many_lines(self) -> bool:
        """Arrows only show for what is pointed at or selected."""
        return self.focus is None and len(self.scene().single) > LINES

    def _extent(self) -> tuple | None:
        """From where to where everything stands that is shown now (left, top, right, bottom)."""
        f = self.focus
        if f is None:
            return self.page.bounds()
        ids = np.flatnonzero(f.shown)
        return (f.x[ids].min(), f.y[ids].min(), f.x[ids].max() + BOX_W, f.y[ids].max() + BOX_H) if len(ids) else None

    def all_in_view(self) -> bool:
        box = self._extent()
        if box is None:
            return True
        x, y, x2, y2 = (float(t) for t in box)
        a, b = self.screen(x, y), self.screen(x2, y2)
        return a.x() > 0 and a.y() > 0 and b.x() < self._room(x2 - x, y2 - y)[0] and b.y() < self.height()

    # ------------------------------------------------------------ the view
    def world(self, pos: QPointF) -> tuple[float, float]:
        return self.ox + pos.x() / self.z, self.oy + pos.y() / self.z

    def screen(self, x: float, y: float) -> QPointF:
        return QPointF((x - self.ox) * self.z, (y - self.oy) * self.z)

    def _room(self, w: float, h: float, margin: float = 36.0) -> tuple[float, float]:
        """For something so wide and high: how much of the width it gets, and the zoom that fills it. It stands beside the card, as
        long as the names can still be read there."""
        def zoom(wide):
            return min((wide - 2 * margin) / max(1.0, w), (self.height() - 2 * margin) / max(1.0, h))
        beside, whole = self.width() - self.beside, self.width()
        wide = whole if zoom(beside) < min(NAMES, zoom(whole)) else beside
        return wide, zoom(wide)

    def look_at(self, box: tuple | None = None, most: float = 1.0, margin: float = 36.0):
        """Bring a part of the page (left, top, right, bottom), or everything, into the window."""
        whole = box is None
        if whole:
            box = self._extent()
        if box is None:
            self.z, self.ox, self.oy = 1.0, -self.width() / 2, -self.height() / 2
        else:
            box = [float(t) for t in box]           # Qt takes no numbers of NumPy
            wide, z = self._room(box[2] - box[0], box[3] - box[1], margin)
            self.z = min(most, max(SMALLEST, z))
            self.ox = (box[0] + box[2]) / 2 - wide / 2 / self.z
            self.oy = (box[1] + box[3]) / 2 - self.height() / 2 / self.z
        if whole:
            self._whole = most, (self.z, self.ox, self.oy)
        self.place_editor()
        self.update()

    def show_nodes(self, ids, most: float = 1.0):
        """Bring nodes into view, unfolding what they are in, without moving more than needed."""
        ids = np.atleast_1d(np.asarray(ids, dtype=np.int64))
        if not len(ids):
            return
        if self.focus is not None and not self.focus.shown[ids].all():
            self.set_focus(None)
        if self.focus is None:
            shut = sorted({int(g) for g in self.page.group[ids] if g >= 0 and self.page.groups[int(g)]["folded"]})
            if shut:
                self.do(self.page.fold, shut, False)
        s = self.scene()
        box = (float(s.x[ids].min()), float(s.y[ids].min()), float(s.x[ids].max()) + BOX_W, float(s.y[ids].max()) + BOX_H)
        a, b, wide = self.screen(box[0], box[1]), self.screen(box[2], box[3]), self.width() - self.beside
        dx = min(0.0, a.x() - 8) or max(0.0, b.x() - wide + 8)          # what is missing at the left or at the right
        dy = min(0.0, a.y() - 8) or max(0.0, b.y() - self.height() + 8)
        if not dx and not dy and self.z >= NAMES:
            return
        if len(ids) > 1:
            self.look_at(box, most)
            return
        if self.z >= NAMES and self.rect().intersects(QRectF(a, b).toRect()):       # at the edge, or where the card is
            self.ox, self.oy = self.ox + dx / self.z, self.oy + dy / self.z
        else:
            self.z = max(self.z, 0.85)
            self.ox, self.oy = (box[0] + box[2]) / 2 - wide / 2 / self.z, (box[1] + box[3]) / 2 - self.height() / 2 / self.z
        self.update()

    def zoom_by(self, factor: float, pos: QPointF | None = None):
        pos = QPointF(self.width() / 2, self.height() / 2) if pos is None else pos
        x, y = self.world(pos)
        self.z = min(LARGEST, max(SMALLEST, self.z * factor))
        self.ox, self.oy = x - pos.x() / self.z, y - pos.y() / self.z
        self.place_editor()
        self.update()

    def set_focus(self, i: int | None):
        """Only one node and what it is connected with, or everything again."""
        if i is None:
            if self.focus is None:
                return
            center, self.focus = self.focus.center, None
            self.z, self.ox, self.oy = self._before
            self.refresh()
            if self.page.alive[center]:
                self.select([center])
                self.show_nodes([center])
        else:
            if self.focus is None:
                self._before = (self.z, self.ox, self.oy)
            self.focus = Focus(self.page, i)
            self.select([i])
            self.refresh()
            self.look_at(most=1.15)

    def refocus(self):
        """The same node again after a change."""
        if self.page.alive[self.focus.center]:
            self.focus = Focus(self.page, self.focus.center)
        else:
            self.focus = None

    # ------------------------------------------------------------ the selection
    def selected(self) -> np.ndarray:
        n = min(len(self.sel), self.page.n)
        return np.flatnonzero(self.sel[:n] & self.page.alive[:n])

    def select(self, ids=(), links=(), group: int = -1, add: bool = False):
        ids = np.atleast_1d(np.asarray(ids, dtype=np.int64)) if len(ids) else np.zeros(0, np.int64)
        if len(self.sel) != self.page.n:
            self.refresh()
        was = (self.sel.tobytes(), tuple(self.sel_links), self.sel_group)
        if not add:
            self.sel[:] = False
            self.sel_links = []
        self.sel[ids] = True
        self.sel_links = sorted(set(self.sel_links) | {int(ln) for ln in links})
        self.sel_group = group
        if was != (self.sel.tobytes(), tuple(self.sel_links), self.sel_group):
            self.picked.emit()
        self.update()

    def places(self) -> list[QRectF]:
        """Where in the window the selected things are: boxes, the ends of arrows, or a group."""
        s, page, z = self.scene(), self.page, self.z
        if self.sel_group in s.frames:
            x, y, w, h = s.frames[self.sel_group]
            return [QRectF(self.screen(x, y), QSizeF(w * z, h * z))]
        ids = self.selected()
        if not len(ids) and self.sel_links:
            ids = np.unique([(page.a[ln], page.b[ln]) for ln in self.sel_links[:200]])
        return self._where(ids)

    def ends(self) -> list[QRectF]:
        """Where in the window the nodes are that the others lead to and that lead no further."""
        return self._where(self._last_ones())

    def _last_ones(self) -> np.ndarray:
        """The nodes that others lead to and that lead no further, while they are few: what the page is about."""
        page = self.page
        if self._finals is None or self._finals[0] != page.shape:
            links = page.links()
            ids = np.setdiff1d(page.b[links], page.a[links])
            self._finals = page.shape, ids if len(ids) <= 12 else ids[:0]
        return self._finals[1]

    def _where(self, ids: np.ndarray) -> list[QRectF]:
        s, z = self.scene(), self.z
        ids = ids[s.shown[ids] | s.hidden[ids]][:400]
        return [QRectF(self.screen(x, y - BOX_H / 2), QSizeF((x2 - x) * z, BOX_H * z))
                for x, x2, y in zip(s.left[ids].tolist(), s.right[ids].tolist(), s.mid[ids].tolist())]

    # ------------------------------------------------------------ what is under the pointer
    def hit(self, pos: QPointF):
        """("dot", node) for the handle on its right side, ("node", i), ("fold", group), ("group", group), ("link", link),
        ("links", links that run together there) or None."""
        s = self.scene()
        x, y = self.world(pos)
        z = self.z
        ids = s.ids
        if self.hot and self.hot[0] in ("node", "dot") and z > 0.3 and not self.page.locked_all:
            i = self.hot[1]                             # the handle reaches a little past the box
            if i < len(s.shown) and s.shown[i]:
                d = self.screen(float(s.x[i]) + BOX_W, float(s.y[i]) + BOX_H / 2)
                if abs(pos.x() - d.x() - 2) <= 9 and abs(pos.y() - d.y()) <= 9:
                    return "dot", i
        slack = 1.5 / z if z < 0.2 else 0.0
        on = np.flatnonzero((s.x[ids] - slack <= x) & (x <= s.x[ids] + BOX_W + slack) & (s.y[ids] - slack <= y) & (y <= s.y[ids] + BOX_H + slack))
        if len(on):
            return "node", int(ids[on[-1]])
        for g, (fx, fy, fw, fh) in reversed(list(s.frames.items())):
            if self.page.groups[g]["folded"]:
                if fx <= x <= fx + fw and fy <= y <= fy + fh:
                    return ("fold", g) if x <= fx + 30 and z > 0.3 else ("group", g)
            elif fx <= x <= fx + fw and fy <= y <= fy + max(HEAD - 4, min(fh, 16 / z)):
                return ("fold", g) if x <= fx + 30 and z > 0.3 else ("group", g)
        near = 5.0 / z
        for k in self.shown_trios():
            t = self.page.trios[k]
            for e in "ab":
                ln = self.page.link(t["c"], t[e])
                if ln >= 0 and _to_way(x, y, s.leg(k, e)) <= near:
                    return "link", ln
        return self._hit_way(s, x, y, near)

    def _hit_way(self, s: Scene, x: float, y: float, near: float):
        """The arrow at a place, or all of them where several run together."""
        w = s.ways()
        if not len(w.pieces):
            return None
        q = w.pieces
        d = np.maximum(np.maximum(np.minimum(q[:, 0], q[:, 2]) - x, x - np.maximum(q[:, 0], q[:, 2])),
                       np.maximum(np.minimum(q[:, 1], q[:, 3]) - y, y - np.maximum(q[:, 1], q[:, 3])))
        best = float(d.min())
        if best > near:
            return None
        single, lumps = s.single, s.lumps
        single = single if len(single) <= LINES else single[:0]
        lines = np.unique(w.who[d <= max(best, 0.0) + 0.6 / self.z])
        links = np.concatenate([single[lines[lines < len(single)]]] + [lumps[k - len(single)][2] for k in lines[lines >= len(single)].tolist()])
        return ("link", int(links[0])) if len(links) == 1 else ("links", tuple(links.tolist()))

    def middle(self, i: int) -> tuple[float, float]:
        s = self.scene()
        return (float(s.left[i]) + float(s.right[i])) / 2, float(s.mid[i])

    def shown_trios(self) -> list[int]:
        """The confounders whose triangle is filled in: all while they are few, else those of what is selected."""
        page, s = self.page, self.scene()
        key = (page.rev, id(self.focus), self.sel_links[:1], int(self.sel.sum()) if len(self.sel) else 0, self._one())
        if getattr(self, "_trio_key", None) != key:
            out = [k for k in page.trios_on() if all(s.shown[page.trios[k][e]] or s.hidden[page.trios[k][e]] for e in "cab")]
            self._signs = {}                        # box -> is one of the confounders of its arrows known
            if len(out) > SHOWN_TRIOS:
                for t in (page.trios[k] for k in out):
                    ln = max(page.link(t["a"], t["b"]), page.link(t["b"], t["a"]))
                    if ln >= 0 and s.shown[page.a[ln]]:
                        i = int(page.a[ln])
                        self._signs[i] = self._signs.get(i, False) or t["sure"]
                one = self._one()
                ends = [{int(page.a[ln]), int(page.b[ln])} for ln in self.sel_links[:1]]
                beside = [k for k in out if one in (page.trios[k]["a"], page.trios[k]["b"])]
                out = [k for k in out if page.trios[k]["c"] == one or ends and ends[0] <= {page.trios[k][e] for e in "cab"}][:200] \
                    + (beside if len(beside) <= SHOWN_TRIOS else [])
            self._trio_key, self._trio_list = key, out
        return self._trio_list

    def _legs(self) -> list[int]:
        """The arrows that are drawn as the sides of a triangle and not once more as arrows."""
        out = []
        for k in self.shown_trios():
            t = self.page.trios[k]
            out += [ln for ln in (self.page.link(t["c"], t["a"]), self.page.link(t["c"], t["b"])) if ln >= 0 and self.page.sure[ln] == t["sure"]]
        return out

    def _one(self) -> int:
        """The node that is selected alone, or -1."""
        ids = self.selected()
        return int(ids[0]) if len(ids) == 1 and not self.sel_links else -1

    def loop_links(self) -> np.ndarray:
        if self._loops[0] != self.page.shape:
            self._loops = (self.page.shape, self.page.loop_links())
        return self._loops[1]

    # ------------------------------------------------------------ painting
    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        most, view = self._whole
        if view in (None, (self.z, self.ox, self.oy)):
            self.look_at(most=most)

    def _sharp(self):
        self._base_key = None
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        if self._glide is None or not self._paint_glide(p):
            self._paint_base(p)
            self._paint_top(p)
        p.end()

    def _paint_glide(self, p: QPainter) -> bool:
        """One picture of the boxes on their way to where they stand now. -> False when they are there"""
        was, view, begun = self._glide
        t = motion.ease((time.perf_counter() - begun) / GLIDE)
        if t >= 1.0:
            self._glide = None
            return False
        there, there_view = self.scene(), (self.z, self.ox, self.oy)
        w, h = self.width() / 2, self.height() / 2
        try:
            self.z = view[0] ** (1 - t) * self.z ** t
            x, y = ((a + m / view[0]) * (1 - t) + (b + m / there_view[0]) * t for a, b, m in ((view[1], self.ox, w), (view[2], self.oy, h)))
            self.ox, self.oy = x - w / self.z, y - h / self.z
            self._scene = Scene(self.page, None, None, (was, t))
            self.draw(p, self._scene, QRectF(self.rect()))
            self._paint_top(p)
        finally:
            self._scene, (self.z, self.ox, self.oy) = there, there_view
        QTimer.singleShot(8, self.update)
        return True

    def _paint_base(self, p: QPainter):
        """The picture of the whole page, taken from the one that is kept when only the view moved."""
        dpr = self.devicePixelRatioF()
        dragged = None if self._drag is None else id(self._drag)
        key = (self.page.rev, self.page.n, id(self.focus), dragged, self.width(), self.height(), dpr, T.THEME, T.ACCENT, T.CANVAS,
               self.page.locked_all, tuple(self.shown_trios()), self.values is not None and getattr(self, "values_rev", 0))
        view = (self.z, self.ox, self.oy)
        if self._base is not None and self._base_key == (key, view):
            p.drawPixmap(0, 0, self._base)
            return
        slow = self.took > 0.014 and self._base is not None and self._base_key is not None and self._base_key[0] == key
        if slow and (self.mode == "pan" or view[0] != self._base_key[1][0]) and not getattr(self, "_must", False):
            # a large page on the move: the last picture, moved or scaled, and a sharp one as soon as the hand rests
            z, ox, oy = self._base_key[1]
            f = self.z / z
            p.fillRect(self.rect(), T.qc(T.CANVAS))
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, f < 1)
            p.drawPixmap(QRectF((ox - self.ox) * self.z, (oy - self.oy) * self.z, self.width() * f, self.height() * f), self._base,
                         QRectF(self._base.rect()))
            self._idle.start(45)
            return
        t0 = time.perf_counter()
        size = self.size() * dpr
        if self._base is None or self._base.size() != size:
            self._base = QPixmap(size)
            self._base.setDevicePixelRatio(dpr)
        q = QPainter(self._base)
        self.draw(q, self.scene(), QRectF(self.rect()))
        q.end()
        self._base_key = (key, view)
        self.took = time.perf_counter() - t0
        p.drawPixmap(0, 0, self._base)

    def image(self, scale: float = 2.0) -> QPixmap:
        """What one sees, with more pixels than the screen has."""
        pm = QPixmap(self.size() * scale)
        pm.setDevicePixelRatio(scale)
        p = QPainter(pm)
        self.draw(p, self.scene(), QRectF(self.rect()))
        self._paint_top(p)
        p.end()
        return pm

    def draw(self, p: QPainter, s: Scene, r: QRectF):
        """Everything that belongs to the page, in the present view."""
        self._dpr = p.device().devicePixelRatioF()
        p.fillRect(r, self._paper())
        out = None if self._drag is None else self._drag[0]
        x0, y0 = self.world(r.topLeft())
        x1, y1 = self.world(r.bottomRight())
        ids = s.ids if out is None else s.ids[~out[s.ids]]
        ids = ids[(s.x[ids] + BOX_W >= x0) & (s.x[ids] <= x1) & (s.y[ids] + BOX_H >= y0) & (s.y[ids] <= y1)]
        moving = set() if self._drag is None else self._drag[1]
        frames = {g: f for g, f in s.frames.items() if g not in moving}
        self._frames(p, frames)
        self._trios(p, s, [k for k in self.shown_trios() if out is None or not any(out[self.page.trios[k][e]] for e in "cab")])
        self._all_links(p, s, out)
        self._boxes(p, s, ids)
        self._folded(p, {g: f for g, f in frames.items() if self.page.groups[g]["folded"]})
        self._above = self._room_above(s, ids) if NAMES <= self.z < WHOLE else set()
        self._names(p, s, ids)
        self._group_names(p, frames)
        if self._signs and self.z >= NAMES:
            self._trio_signs(p, s)

    def _paper(self) -> QColor:
        """What the page is drawn on: a little darker while it is locked."""
        return T.mix(T.CANVAS, T.TEXT_3, 0.045) if self.page.locked_all else T.qc(T.CANVAS)

    def _trio_signs(self, p: QPainter, s: Scene):
        """While there are too many confounders to fill in every triangle: a small one behind each box whose arrow has some."""
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(T.qc(T.INTERVENE), 1.2))
        for i in self._visible(s, np.array(list(self._signs), dtype=np.int64)).tolist():
            c = self.screen(float(s.right[i]), float(s.mid[i])) + QPointF(8, -1.5)     # it stands on the line
            p.setBrush(T.qc(T.INTERVENE) if self._signs[i] else T.qc(T.CANVAS))
            p.drawPolygon(QPolygonF([c + QPointF(0, -8), c + QPointF(4.6, 0), c + QPointF(-4.6, 0)]))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)

    def _at(self, a: np.ndarray) -> np.ndarray:
        """Rows of x1, y1, x2, y2 of the page as places in the window."""
        out = np.empty_like(a)
        out[:, 0::2] = (a[:, 0::2] - self.ox) * self.z
        out[:, 1::2] = (a[:, 1::2] - self.oy) * self.z
        return out

    def _in_view(self, a: np.ndarray, slack: float = 4.0) -> np.ndarray:
        w, h = self.width(), self.height()
        return (np.maximum(a[:, 0], a[:, 2]) >= -slack) & (np.minimum(a[:, 0], a[:, 2]) <= w + slack) \
            & (np.maximum(a[:, 1], a[:, 3]) >= -slack) & (np.minimum(a[:, 1], a[:, 3]) <= h + slack)

    def _grid(self, width: float) -> tuple[float, float, float]:
        """(pixels of the screen for one of ours, where in a pixel a line of this width runs, its width), so that lines are
        equally thick everywhere, also where Windows shows everything at 125 or 150 %."""
        k = max(1, int(width * self._dpr + 0.5))
        return self._dpr, 0.5 if k % 2 else 0.0, k / self._dpr

    def _on_grid(self, x: float, y: float, w: float, h: float) -> QRectF:
        """A rectangle whose thin border is sharp."""
        d, at, _w = self._grid(1.0)
        return QRectF((math.floor(x * d) + at) / d, (math.floor(y * d) + at) / d, math.floor(w * d) / d, math.floor(h * d) / d)

    def _thin(self, color) -> QPen:
        return QPen(color, self._grid(1.0)[2])

    def _all_links(self, p: QPainter, s: Scene, out=None):
        """Every line that is there all the time. `out`: nodes on the move, whose lines are drawn with them."""
        page, z = self.page, self.z
        single, lumps = s.single, s.lumps
        single = single if len(single) <= LINES else single[:0]
        w = s.ways()
        if not len(w.pieces):
            return
        count = len(single) + len(lumps)
        keep = np.ones(count, bool)
        legs = self._legs()
        if legs:
            keep[:len(single)] = ~np.isin(single, legs)
        if out is not None:
            keep[:len(single)] &= ~(out[page.a[single]] | out[page.b[single]])
            keep[len(single):] = [not (out[page.a[links]].any() or out[page.b[links]].any()) for _a, _b, links in lumps]
        sure = np.concatenate((page.sure[single], [bool(page.sure[links].any()) for *_e, links in lumps])).astype(bool)
        loops = self.loop_links()
        bad = np.concatenate((np.isin(single, loops), [False] * len(lumps))).astype(bool)
        many = np.concatenate((np.ones(len(single)), [len(links) for *_e, links in lumps]))
        usual = T.qc(T.ARROW)
        if z < 0.3:
            usual = T.mix(T.ARROW, T.CANVAS, min(0.6, (0.3 - z) * 3))
        elif len(lumps) > 24:
            usual = T.mix(T.ARROW, T.CANVAS, 0.4)
        thick = np.where(many >= 12, 2.0, np.where(many >= 2, 1.4, 1.0)) if not s.frames or z > 0.2 else np.ones(count)
        for wide in np.unique(thick).tolist():
            self._strokes(p, w, np.flatnonzero(keep & (thick == wide)), sure, bad, usual, wide)
        self._heads(p, w, np.flatnonzero(keep), sure, bad, usual, 1.0)

    def _links(self, p: QPainter, s: Scene, links: np.ndarray, color, width: float = 1.0):
        """Some arrows in one color, each on its own."""
        links = np.unique(links)
        if not len(links):
            return
        w = s.ways_of(links)
        sure, bad = self.page.sure[links], np.zeros(len(links), bool)
        every = np.arange(len(links))
        self._strokes(p, w, every, sure, bad, color, width)
        self._heads(p, w, every, sure, bad, color, width)

    def _strokes(self, p: QPainter, w, lines: np.ndarray, sure, bad, color, width: float):
        d, at, width = self._grid(width)
        a = self._at(w.pieces)
        keep = self._in_view(a)
        if len(lines) < len(sure):
            chosen = np.zeros(len(sure), bool)
            chosen[lines] = True
            keep &= chosen[w.who]
        a, who = (np.floor(a[keep] * d) + at) / d, w.who[keep]
        sure, bad = sure[who], bad[who]
        for mask, col, dashed in ((~sure, color, True), (sure & ~bad, color, False), (sure & bad, T.qc(T.MISSING), False)):
            if not mask.any():
                continue
            b = np.unique(a[mask], axis=0)              # what several share is drawn once
            pen = QPen(col, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap if width * d > 1.5 and not dashed else Qt.PenCapStyle.FlatCap)
            if dashed:
                pen.setDashPattern([4, 3])
                b = _joined(b)
            p.setPen(pen)
            _lines(p, b)

    def _heads(self, p: QPainter, w, lines: np.ndarray, sure, bad, color, width: float):
        """One arrowhead for all lines that come in at the same place."""
        z = self.z
        if z < 0.18 or not len(lines):
            return
        tips, back = np.unique(np.round(w.tips[lines], 1), axis=0, return_inverse=True)
        back = back.reshape(-1)
        solid = np.bincount(back, weights=sure[lines], minlength=len(tips)) > 0
        red = np.bincount(back, weights=bad[lines], minlength=len(tips)) > 0
        hx, hy = (tips[:, 0] - self.ox) * z, (tips[:, 1] - self.oy) * z
        keep = (hx > -20) & (hx < self.width() + 20) & (hy > -20) & (hy < self.height() + 20)
        size = max(4.0, min(9.0, 8.0 * z)) + (width - 1.0)
        d, at, _w = self._grid(width)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for x, y, way, full, wrong in zip(hx[keep].tolist(), hy[keep].tolist(), tips[keep, 2].tolist(), solid[keep].tolist(), red[keep].tolist()):
            y = (math.floor(y * d) + at) / d
            col = T.qc(T.MISSING) if wrong else color
            k = size * way
            p.setPen(QPen(col, 1.0))
            p.setBrush(col if full else T.qc(T.CANVAS))
            p.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x - k, y - size * 0.5), QPointF(x - k, y + size * 0.5)]))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)

    def _box_rects(self, s: Scene, ids: np.ndarray, width: float = 1.0) -> np.ndarray:
        a = np.empty((len(ids), 4))
        a[:, 0], a[:, 1] = (s.x[ids] - self.ox) * self.z, (s.y[ids] - self.oy) * self.z
        if self.z >= 0.15:                          # on whole pixels, so that thin borders are all equally thin
            d, at, _w = self._grid(width)
            left, top = np.floor(a[:, 0] * d), np.floor(a[:, 1] * d)
            right, bottom = np.floor((a[:, 0] + BOX_W * self.z) * d), np.floor((a[:, 1] + BOX_H * self.z) * d)
            a[:, 0], a[:, 1], a[:, 2], a[:, 3] = (left + at) / d, (top + at) / d, (right - left) / d, (bottom - top) / d
        else:
            a[:, 2], a[:, 3] = max(1.0, BOX_W * self.z), max(1.0, BOX_H * self.z)
        return a

    def _type_colors(self) -> list:
        """The color of each type of the page; grey where nothing is known."""
        out = []
        for name in self.page.kinds:
            known = SG._BY_LOWER.get(name.lower())
            out.append(T.qc(SG.type_color(known)) if known else T.qc(T.SECTION))
        return out

    def _boxes(self, p: QPainter, s: Scene, ids: np.ndarray, border=None, fill=None, width: float = 1.0):
        if not len(ids):
            return
        page, z = self.page, self.z
        a = self._box_rects(s, ids, width)
        d, _at, width = self._grid(width)
        kind = page.kind[ids]
        colors = self._type_colors()
        if z < 0.15 and border is None:             # far out a box is a speck in the color of its type
            p.setPen(Qt.PenStyle.NoPen)
            for k in np.unique(kind).tolist():
                p.setBrush(T.mix(colors[k].name(), T.CANVAS, 0.25) if k >= 0 else T.qc(T.ARROW_REF))
                _rects(p, a[kind == k])
            return
        known = page.known[ids]
        p.setPen(QPen(border or T.qc(T.BORDER_STRONG), width))
        p.setBrush(fill or T.qc(T.PANEL))
        _rects(p, a[~known])
        if known.any():
            p.setPen(QPen(border or T.qc(T.SET_BAR), width))
            p.setBrush(T.qc(T.EVIDENCE_SOFT))
            _rects(p, a[known])
        strip = a.copy()                            # its type, along the left side, inside the border
        strip[:, 0] += width / 2
        strip[:, 1] += width / 2
        strip[:, 2] = max(2.0, round(5.0 * min(1.0, z * 1.2) * d)) / d
        strip[:, 3] -= width
        p.setPen(Qt.PenStyle.NoPen)
        for k in np.unique(kind).tolist():
            if k >= 0:
                p.setBrush(colors[k])
                _rects(p, strip[kind == k])

    def _words(self, i: int) -> tuple:
        """A name as it is written in its box: on one line, or on two in smaller letters."""
        name = self.page.names[i]
        got = self._text.get(i)
        if got is not None and got[0] == name:
            return got[1]
        if not hasattr(self, "_fm"):
            self._f1, self._f2 = QFont(T.font(9)), QFont(T.font(9))
            self._f1.setPixelSize(13)
            self._f2.setPixelSize(11)
            self._fm = QFontMetricsF(self._f1), QFontMetricsF(self._f2)
        number = self.values(i)[0] if self.values is not None else ""
        room = BOX_W - SIDE - 9 - (self._fm[0].horizontalAdvance(number) + 8 if number else 0)
        if self._fm[0].horizontalAdvance(name) <= room:
            out = (0, name)
        else:
            words, first = name.split(" "), ""
            k = 0
            while k < len(words) and self._fm[1].horizontalAdvance((first + " " + words[k]).strip()) <= room:
                first = (first + " " + words[k]).strip()
                k += 1
            if not first:                           # one very long word
                out = (1, self._fm[1].elidedText(name, Qt.TextElideMode.ElideRight, room))
            elif k == len(words):
                out = (1, first)
            else:
                out = (1, first, self._fm[1].elidedText(" ".join(words[k:]), Qt.TextElideMode.ElideRight, room))
        self._text[i] = (name, out)
        return out

    def _names(self, p: QPainter, s: Scene, ids: np.ndarray, color=None, force: bool = False):
        page, z = self.page, self.z
        if not len(ids):
            return
        if z < NAMES:
            if not force:
                self._big_names(p, s, ids)
            return
        if z < WHOLE:
            self._short_names(p, s, ids, color)
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(color or T.qc(T.TEXT))
        p.scale(z, z)
        p.translate(-self.ox, -self.oy)
        words = [(i, self._words(i)) for i in ids.tolist()]
        xs, ys = s.x, s.y
        p.setFont(getattr(self, "_f1", T.font(9)))
        small = []
        for i, w in words:
            if w[0] == 0:
                p.drawText(QPointF(xs[i] + SIDE, ys[i] + 18.6), w[1])
            else:
                small.append((i, w))
        if small:
            p.setFont(self._f2)
            for i, w in small:
                if len(w) == 2:
                    p.drawText(QPointF(xs[i] + SIDE, ys[i] + 18.0), w[1])
                else:
                    p.drawText(QPointF(xs[i] + SIDE, ys[i] + 12.0), w[1])
                    p.drawText(QPointF(xs[i] + SIDE, ys[i] + 24.0), w[2])
        if self.values is not None:
            self._numbers(p, s, ids)
        p.restore()
        shut = ids[page.locked[ids]] if not page.locked_all else ids[:0]
        if len(shut):
            pic = T.icon("lock", T.TEXT_3, 14).pixmap(int(11 * z))
            for i in shut.tolist():
                c = self.screen(float(s.x[i]) + BOX_W - 15, float(s.y[i]) + 3)
                p.drawPixmap(c.toPoint(), pic)

    def _short(self, i: int) -> tuple:
        """What fits into a box that is shown small: (the name as far as there is room, the real number, its state, its width)."""
        size = 9 if self.z < 0.45 else 10
        if getattr(self, "_f3", None) is None or self._f3.pixelSize() != size:
            self._f3 = QFont(T.font(9))
            self._f3.setPixelSize(size)
            self._fm3 = QFontMetricsF(self._f3)
        fm = self._fm3
        text, state = self.values(i) if self.values is not None else ("", "")
        text = text if state else text.rpartition(" ")[2]                   # the number without the word for what it is the chance of
        wide = fm.horizontalAdvance(text) + 2 if text else 9 if self.page.locked[i] and not self.page.locked_all else 0
        room = BOX_W * self.z - max(5.5, SIDE * self.z) - 3 - (wide + 3 if wide else 0)
        return fm.elidedText(self.page.names[i], Qt.TextElideMode.ElideRight, room), text, state, wide

    def _short_names(self, p: QPainter, s: Scene, ids: np.ndarray, color=None):
        """Names (and the real numbers) in boxes that are shown small."""
        page, z, shorts = self.page, self.z, [self._short(i) for i in ids.tolist()]
        fm, high = self._fm3, BOX_H * z
        base, ink = (fm.ascent() - fm.descent()) / 2, color or T.qc(T.TEXT)
        lock = T.icon("lock", T.TEXT_3, 14).pixmap(8) if page.locked[ids].any() and not page.locked_all else None
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setFont(self._f3)
        gaps = []
        for i, (name, text, state, wide), x, y in zip(ids.tolist(), shorts, ((s.x[ids] - self.ox) * z).tolist(), ((s.y[ids] - self.oy) * z + high / 2).tolist()):
            at = x + BOX_W * z - 3 - wide
            if state == "missing":
                gaps.append((QPointF(at, y + base), text))
            elif text:
                if state == "set":
                    p.fillRect(QRectF(at - 1, y - high / 2 + 2, wide + 2, high - 4), T.qc(T.EVIDENCE_SOFT))
                p.setPen(T.qc(T.ACCENT_DARK))
                p.drawText(QPointF(at, y + base), text)
            elif wide and lock is not None:
                p.drawPixmap(QPointF(at, y - 4), lock)
            p.setPen(ink)
            if i in self._above:
                p.fillRect(QRectF(x, y - high / 2 - 15, fm.horizontalAdvance(page.names[i]) + 2, 14), self._paper())
                p.drawText(QPointF(x, y - high / 2 - 5), page.names[i])
            else:
                p.drawText(QPointF(x + max(5.5, SIDE * z), y + base), name)
        self._gaps(p, self._f3, gaps)
        p.restore()

    def _gaps(self, p: QPainter, font: QFont, gaps: list):
        """The marks where a number is missing. In bold, because a line of one pixel does not show that it is red."""
        if gaps:
            font = QFont(font)
            font.setBold(True)
            p.setFont(font)
            p.setPen(T.qc(T.MISSING))
            for where, text in gaps:
                p.drawText(where, text)

    def _room_above(self, s: Scene, ids: np.ndarray) -> set:
        """What everything leads to says its whole name above its box when the box is too small for it. Which nodes do: where
        there is room."""
        out = set()
        for i in np.intersect1d(self._last_ones(), ids).tolist():
            if not self._ends_early(i):
                continue
            x, y2 = float(s.x[i]), float(s.y[i]) - 1 / self.z
            x2, y = x + (self._fm3.horizontalAdvance(self.page.names[i]) + 2) / self.z, y2 - 14 / self.z
            in_the_way = lambda q: q[(q[:, 0] < x2) & (q[:, 2] > x) & (q[:, 1] < y2) & (q[:, 3] > y)]           # noqa: E731
            if not len(in_the_way(s.solid())) and not len(in_the_way(s._open()[0])):
                out.add(i)
        return out

    def _cut(self, i: int) -> bool:
        """Is a part of its name left out where it stands?"""
        return i not in self._above and (self.z < NAMES or self._ends_early(i))

    def _ends_early(self, i: int) -> bool:
        """Does the box have no room for the whole name?"""
        return (self._short(i)[0] if self.z < WHOLE else self._words(i)[-1]).endswith("…")

    def _numbers(self, p: QPainter, s: Scene, ids: np.ndarray):
        """The real numbers, on the right in each box, while the page is locked. (Called with the page's own measure set.)"""
        p.setFont(self._f1)
        fm, gaps = self._fm[0], []
        for i in ids.tolist():
            text, state = self.values(i)
            if not text:
                continue
            w = fm.horizontalAdvance(text) + 8
            r = QRectF(float(s.x[i]) + BOX_W - w - 2, float(s.y[i]) + 3, w, BOX_H - 6)
            if state == "missing":
                gaps.append((QPointF(r.x() + 4, float(s.y[i]) + 18.6), text))
                continue
            if state == "set":
                p.fillRect(r, T.qc(T.EVIDENCE_SOFT))
            p.setPen(T.qc(T.ACCENT_DARK))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
        self._gaps(p, self._f1, gaps)

    def _big_names(self, p: QPainter, s: Scene, ids: np.ndarray, limit: int = 30):
        """Like the towns on a map: from far out only the most connected nodes say their name, where there is room."""
        page = self.page
        live = page.links()
        if self.scene().frames or self.focus is not None or not len(live):
            return                                  # the titles of the groups say where one is
        deg = np.bincount(page.a[live], minlength=page.n) + np.bincount(page.b[live], minlength=page.n)
        d = deg[ids]
        order = ids[np.argsort(-d, kind="stable")][:limit * 4]
        order = [i for i in order.tolist() if deg[i] > 2]
        p.setFont(T.font(8.5, True))
        fm = QFontMetricsF(p.font())
        taken = []
        for i in order:
            if len(taken) >= limit:
                break
            c = self.screen(float(s.x[i]) + BOX_W / 2, float(s.y[i]) + BOX_H / 2)
            text = fm.elidedText(page.names[i], Qt.TextElideMode.ElideRight, 190)
            number, state = self.values(i) if self.values is not None else ("", "")
            text += "  " + number if number and state != "missing" else ""
            w = fm.horizontalAdvance(text) + 8
            r = QRectF(c.x() - w / 2, c.y() - 8.5, w, 17)
            if r.right() < 0 or r.left() > self.width() or r.bottom() < 0 or r.top() > self.height() or any(r.intersects(q) for q in taken):
                continue
            taken.append(r)
            self._tag(p, r, text)

    def _tag(self, p: QPainter, r: QRectF, text: str, color=None):
        p.setPen(self._thin(color or T.qc(T.BORDER_STRONG)))
        p.setBrush(T.qc(T.PANEL, 235))
        p.drawRect(self._on_grid(r.x(), r.y(), r.width(), r.height()))
        p.setPen(T.qc(T.TEXT))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

    # ---- groups
    def _frame_rect(self, f: tuple) -> QRectF:
        a = self.screen(f[0], f[1])
        return self._on_grid(a.x(), a.y(), f[2] * self.z, f[3] * self.z)

    def _group_color(self, g: int) -> QColor:
        known = SG._BY_LOWER.get(self.page.groups[g]["type"].lower())
        return T.qc(SG.type_color(known)) if known else T.qc(T.SECTION)

    def _frames(self, p: QPainter, frames: dict):
        for g, f in frames.items():
            if self.page.groups[g]["folded"]:
                continue
            r = self._frame_rect(f)
            if not r.intersects(QRectF(self.rect())):
                continue
            c = self._group_color(g)
            p.setPen(self._thin(T.mix(c.name(), T.CANVAS, 0.55) if g != self.sel_group else T.qc(T.ACCENT)))
            p.setBrush(T.mix(c.name(), T.CANVAS, 0.955 if not T.dark() else 0.9))
            p.drawRect(r)

    def _folded(self, p: QPainter, frames: dict):
        counts = self.page.counts() if frames else None
        for g, f in frames.items():
            r = self._frame_rect(f)
            if not r.intersects(QRectF(self.rect())):
                continue
            c = self._group_color(g)
            p.setPen(self._thin(T.qc(T.ACCENT) if g == self.sel_group else T.qc(T.BORDER_STRONG)))
            p.setBrush(T.qc(T.PANEL))
            d, _at, wide = self._grid(1.0)
            if self.z > 0.15:                       # a second edge behind it: there is more inside
                back = round(4 * min(1, self.z) * d) / d
                p.drawRect(r.translated(back, back))
            p.drawRect(r)
            p.fillRect(QRectF(r.x() + wide / 2, r.y() + wide / 2, max(2.0, round(5 * min(1.0, self.z) * d)) / d, r.height() - wide), c)
            if self.z >= 0.3:
                self._chevron(p, r.x() + 17 * self.z, r.center().y(), False)
                size = max(10, min(14, 13 * self.z))
                ft = QFont(T.font(9, True))
                ft.setPixelSize(int(size))
                p.setFont(ft)
                p.setPen(T.qc(T.TEXT))
                left = r.x() + 30 * self.z
                fm = QFontMetricsF(ft)
                number = f"{int(counts[g]):,}"
                w = fm.horizontalAdvance(number)
                p.drawText(QRectF(left, r.y(), r.right() - left - w - 16 * self.z, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                           fm.elidedText(self.page.groups[g]["name"], Qt.TextElideMode.ElideRight, r.right() - left - w - 16 * self.z))
                p.setPen(T.qc(T.TEXT_3))
                p.drawText(QRectF(r.x(), r.y(), r.width() - 9 * self.z, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, number)

    def _chevron(self, p: QPainter, x: float, y: float, open_: bool):
        k = 4.0 * max(0.7, min(1.2, self.z))
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(T.qc(T.TEXT_2), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        pts = [QPointF(x - k, y - k / 2), QPointF(x, y + k / 2), QPointF(x + k, y - k / 2)] if open_ else \
            [QPointF(x - k / 2, y - k), QPointF(x + k / 2, y), QPointF(x - k / 2, y + k)]
        p.drawPolyline(pts)
        p.restore()

    def _group_names(self, p: QPainter, frames: dict):
        """The title of every group, which stays readable from far out."""
        counts = self.page.counts() if frames else None
        z = self.z
        for g, f in frames.items():
            t = self.page.groups[g]
            r = self._frame_rect(f)
            if t["folded"] and z >= 0.3 or not r.intersects(QRectF(self.rect())):
                continue
            number = f"{int(counts[g]):,}"
            if z >= 0.3:
                ft = QFont(T.font(9, True))
                ft.setPixelSize(int(max(11, min(17, 14 * z))))
                p.setFont(ft)
                fm = QFontMetricsF(ft)
                self._chevron(p, r.x() + 17 * z, r.y() + HEAD * z / 2, True)
                left = r.x() + 30 * z
                p.setPen(T.mix(self._group_color(g).name(), T.TEXT, 0.35))
                gap = 9 * min(1.0, z)
                room = r.right() - left - fm.horizontalAdvance(number) - gap - 4
                if fm.horizontalAdvance(t["name"]) > room:
                    room, number = r.right() - left - 4, ""
                name, title = fm.elidedText(t["name"], Qt.TextElideMode.ElideRight, room), QRectF(left, r.y(), r.right() - left, HEAD * z)
                p.drawText(title, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name)
                p.setPen(T.qc(T.TEXT_3))            # (at the far end lines from inside pass)
                p.drawText(title.adjusted(fm.horizontalAdvance(name) + gap, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, number)
                continue
            ft = QFont(T.font(9.5, True))
            p.setFont(ft)
            fm = QFontMetricsF(ft)
            text = f"{t['name']}  {number}"
            w = fm.horizontalAdvance(text) + 14
            if w > max(r.width() * 1.15, 90) or r.height() < 9:
                text = fm.elidedText(t["name"], Qt.TextElideMode.ElideRight, max(r.width(), 70))
                w = fm.horizontalAdvance(text) + 12
                if r.width() < 34:
                    continue
            self._tag(p, QRectF(r.center().x() - w / 2, r.center().y() - 11, w, 22), text)

    # ---- confounders
    def _trios(self, p: QPainter, s: Scene, which: list[int], alone: bool = False):
        """A confounder and the two things it leads to: a filled triangle when it is known, a dashed, paler one while it is
        only suspected."""
        page, z = self.page, self.z
        if not which:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = T.qc(T.INTERVENE)
        fill = {True: QPainterPath(), False: QPainterPath()}    # those of one kind together: where they overlap it gets no darker
        for k in which:
            t = page.trios[k]
            one, two = ((s.leg(k, e, alone) - (self.ox, self.oy)) * z for e in "ab")
            if len(one) != Scene.BENT or len(two) != Scene.BENT:
                continue                            # it runs along the lanes between the boxes: no triangle to fill
            a, b = self._facing(s, t["a"], t["b"])
            shape = np.concatenate((one, [(a.x(), a.y()), (b.x(), b.y())], two[::-1]))
            x, y = shape.T
            if (x * np.roll(y, -1) - np.roll(x, -1) * y).sum() < 0:
                shape = shape[::-1]                 # all the same way round, so that none cuts a hole into another
            fill[t["sure"]].addPolygon(QPolygonF([QPointF(x, y) for x, y in shape.tolist()]))
            fill[t["sure"]].closeSubpath()
        for sure, path in fill.items():
            if not path.isEmpty():
                path.setFillRule(Qt.FillRule.WindingFill)
                p.fillPath(path, T.qc(T.INTERVENE, 40 if sure else 11))
        for k in which:
            t = page.trios[k]
            pen = QPen(col, 2.0 if t["sure"] else 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap)
            if not t["sure"]:
                pen.setDashPattern([4, 3])
            for e in "ab":
                line = (s.leg(k, e, alone) - (self.ox, self.oy)) * z
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(pen)
                p.drawPolyline([QPointF(x, y) for x, y in line.tolist()])
                self._head(p, line, col, t["sure"])
            if page.link(t["a"], t["b"]) < 0 and page.link(t["b"], t["a"]) < 0:
                a, b = self._facing(s, t["a"], t["b"])
                p.setPen(QPen(col, 1.0, Qt.PenStyle.DotLine))
                p.drawLine(a, b)
        p.restore()

    def _facing(self, s: Scene, i: int, j: int) -> tuple[QPointF, QPointF]:
        """The places on two boxes that face each other."""
        if s.left[j] >= s.right[i]:
            x1, x2 = s.right[i], s.left[j]
        elif s.left[i] >= s.right[j]:
            x1, x2 = s.left[i], s.right[j]
        else:
            x1, x2 = (s.left[i] + s.right[i]) / 2, (s.left[j] + s.right[j]) / 2
        return self.screen(float(x1), float(s.mid[i])), self.screen(float(x2), float(s.mid[j]))

    def _head(self, p: QPainter, line: np.ndarray, col, solid: bool):
        """An arrowhead at the end of a line, the way the line arrives."""
        if self.z < 0.12:
            return
        k = max(5.0, min(10.0, 10 * self.z))
        tip = line[-1]
        far = np.hypot(*(line - tip).T)
        back = np.flatnonzero(far > k)
        if not len(back):
            return
        d = tip - line[back[-1]]
        u = d / max(1e-9, np.hypot(*d))
        base = tip - u * k
        p.setBrush(col if solid else T.qc(T.CANVAS))
        p.setPen(QPen(col, 1.2))
        p.drawPolygon(QPolygonF([QPointF(*tip), QPointF(base[0] - u[1] * k * 0.5, base[1] + u[0] * k * 0.5),
                                 QPointF(base[0] + u[1] * k * 0.5, base[1] - u[0] * k * 0.5)]))

    # ------------------------------------------------------------ on top: what is selected, pointed at or on the move
    def _paint_top(self, p: QPainter):
        self._dpr = p.device().devicePixelRatioF()
        page = self.page
        s = self.scene()
        if self._drag is not None:
            mask, groups, dx, dy = self._drag
            s = Scene(page, self.focus, self._drag)
            touching = page.links_of(np.flatnonzero(mask)) if mask.sum() < 20000 else np.zeros(0, np.int64)
            touching = touching[~(s.hidden[page.a[touching]] | s.hidden[page.b[touching]])]
            self._frames(p, {g: s.frames[g] for g in groups})
            if len(touching) <= LINES:
                self._links(p, s, touching, T.qc(T.ACCENT))
            ids = s.ids[mask[s.ids]]
            ids = self._visible(s, ids)
            self._boxes(p, s, ids, T.qc(T.ACCENT))
            self._folded(p, {g: s.frames[g] for g in groups if page.groups[g]["folded"]})
            self._names(p, s, ids)
            self._group_names(p, {g: s.frames[g] for g in groups})
            return
        one = self._one()
        if one >= 0 and self.mode not in ("wire", "box") and self.trio is None and one < len(s.shown) and s.shown[one]:
            self._paint_one(p, s, one)
        elif self.sel_links and self.trio is None:
            self._paint_link(p, s, self.sel_links)
        elif self.sel_group >= 0 and self.sel_group in s.frames and self.trio is None:
            self._paint_group(p, s, self.sel_group)
        else:
            ids = self.selected()
            if len(ids):
                ids = ids[s.shown[ids]]
                ids = self._visible(s, ids)
                self._boxes(p, s, ids, T.qc(T.ACCENT), T.qc(T.ACCENT_SOFT), 2.0 if self.z > 0.3 else 1.0)
                self._names(p, s, ids, force=True)
                if self.z < 0.3:
                    self._group_names(p, s.frames)
        self._paint_told(p, s)
        self._paint_hot(p, s)
        self._paint_tools(p, s)

    def _visible(self, s: Scene, ids: np.ndarray) -> np.ndarray:
        x0, y0 = self.ox, self.oy
        x1, y1 = self.world(QPointF(self.width(), self.height()))
        return ids[(s.x[ids] + BOX_W >= x0) & (s.x[ids] <= x1) & (s.y[ids] + BOX_H >= y0) & (s.y[ids] <= y1)]

    def _veil(self, p: QPainter):
        """What does not matter now steps back."""
        c = T.qc(T.CANVAS)
        c.setAlpha(176 if not T.dark() else 160)
        p.fillRect(self.rect(), c)

    def _paint_one(self, p: QPainter, s: Scene, i: int):
        """A node, what leads to it (dark) and what it leads to (light)."""
        page = self.page
        up, down = page.in_links(i), page.out_links(i)
        both = np.concatenate((up, down))
        if self.focus is None and len(both):
            self._veil(p)
        near = np.unique(np.concatenate((page.a[both], page.b[both], [i]))).astype(np.int64)
        for g in {int(page.group[j]) for j in near[s.hidden[near]].tolist()}:
            self._folded(p, {g: s.frames[g]})
        self._trios(p, s, [k for k in self.shown_trios() if i in (page.trios[k]["c"], page.trios[k]["a"], page.trios[k]["b"])],
                    self.focus is None)
        legs = self._legs()
        for links, kind, wide in ((down, "down", 1.8), (up, "up", 2.0)):
            links = links[~np.isin(links, legs)] if legs else links
            if len(links) > LINES:
                links = links[::len(links) // LINES + 1]
            self._links(p, s, links, T.qc(T.ACCENT_DARK) if kind == "up" else SG.trace_color("down"), wide)
        shown = near[s.shown[near]]
        inside = self._visible(s, shown)
        self._boxes(p, s, inside[inside != i], T.qc(T.ACCENT))
        self._boxes(p, s, np.array([i]), T.qc(T.ACCENT), T.qc(T.ACCENT_SOFT), 2.0)
        if self.z >= NAMES:
            self._names(p, s, inside)
            if self.marks is not None:
                self._link_numbers(p, s, up, down)
        else:
            self._near_names(p, s, i, inside if len(near) <= 24 else np.array([i]))

    def _near_names(self, p: QPainter, s: Scene, i: int, near: np.ndarray):
        """From far out: the names of what the selected node is connected with, as far as there is room."""
        p.setFont(T.font(8.5))
        fm = QFontMetricsF(p.font())
        taken = []
        for j in [i] + sorted((j for j in near.tolist() if j != i), key=lambda j: (float(s.y[j]), float(s.x[j])))[:400]:
            c = self.screen(float(s.x[j]) + BOX_W / 2, float(s.y[j]) + BOX_H / 2)
            text = fm.elidedText(self.page.names[j], Qt.TextElideMode.ElideRight, 180)
            w = fm.horizontalAdvance(text) + 8
            r = QRectF(c.x() - w / 2, c.y() - 8, w, 16)
            if any(r.intersects(q) for q in taken) or len(taken) > 90:
                continue
            taken.append(r)
            self._tag(p, r, text, T.qc(T.ACCENT))

    def _link_numbers(self, p: QPainter, s: Scene, up: np.ndarray, down: np.ndarray):
        """The real number of each arrow of the selected node, beside its other end."""
        page = self.page
        p.setFont(T.font(8.5))
        fm = QFontMetricsF(p.font())
        for links, end in ((up, "a"), (down, "b")):
            if len(links) > 400:
                continue
            for ln in links.tolist():
                j = int(getattr(page, end)[ln])
                text = self.marks(ln)
                if not text or not s.shown[j]:
                    continue
                w = fm.horizontalAdvance(text) + 8
                x = float(s.right[j]) + 4 if end == "a" else float(s.left[j]) - 12
                c = self.screen(x, float(s.mid[j]))
                r = QRectF(c.x() + 2, c.y() - 8, w, 16) if end == "a" else QRectF(c.x() - w - 2, c.y() - 8, w, 16)
                p.fillRect(r, T.qc(T.CANVAS, 235))
                p.setPen(T.qc(T.MISSING if text == "!" else T.TEXT_2))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_group(self, p: QPainter, s: Scene, g: int):
        """A group, and the lines between it and everything else."""
        page, n = self.page, self.page.n
        w, single, lumps = s.ways(), s.single, s.lumps
        single = single if len(single) <= LINES else single[:0]
        ga, gb = page.group[page.a[single]] == g, page.group[page.b[single]] == g
        up = np.concatenate((gb & ~ga, [ub == n + g or ub < n and page.group[ub] == g for _a, ub, _l in lumps])).astype(bool)
        down = np.concatenate((ga & ~gb, [ua == n + g or ua < n and page.group[ua] == g for ua, _b, _l in lumps])).astype(bool)
        sure = np.concatenate((page.sure[single], [bool(page.sure[links].any()) for *_e, links in lumps])).astype(bool)
        for which, color in ((down, SG.trace_color("down")), (up, T.qc(T.ACCENT_DARK))):
            lines = np.flatnonzero(which)
            if len(lines):
                self._strokes(p, w, lines, sure, np.zeros(len(sure), bool), color, 2.0)
                self._heads(p, w, lines, sure, np.zeros(len(sure), bool), color, 2.0)
        one = {g: s.frames[g]}
        if page.groups[g]["folded"]:
            self._folded(p, one)
        else:
            r = self._frame_rect(s.frames[g])
            p.setPen(QPen(T.qc(T.ACCENT), 2.0 * self._grid(1.0)[2]))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)

    def _paint_link(self, p: QPainter, s: Scene, links: list[int]):
        page = self.page
        ls = np.array(links, dtype=np.int64)
        ends = np.unique(np.concatenate((page.a[ls], page.b[ls]))).astype(np.int64)
        trios = [k for k in page.trios_on() if len(links) == 1 and {page.trios[k]["a"], page.trios[k]["b"]} == set(ends.tolist())]
        thirds = np.array([page.trios[k]["c"] for k in trios], dtype=np.int64)
        self._veil(p)
        self._trios(p, s, trios, True)
        legs = {k: page.trios[k] for k in self.shown_trios() if len(links) == 1 and any(
            page.link(page.trios[k]["c"], page.trios[k][e]) == links[0] for e in "ab")}
        if legs:
            self._trios(p, s, list(legs), True)
            thirds = np.concatenate((thirds, [t[e] for t in legs.values() for e in "cab"])).astype(np.int64)
        else:
            self._links(p, s, ls if len(ls) <= LINES else ls[:0], T.qc(T.ACCENT), 2.4 if len(ls) < 40 else 1.4)
        ids = np.union1d(ends, thirds)
        for g in {int(page.group[j]) for j in ids[s.hidden[ids]].tolist()}:
            self._folded(p, {g: s.frames[g]})
        ids = self._visible(s, ids[s.shown[ids]])
        self._boxes(p, s, ids, T.qc(T.ACCENT))
        if self.z >= NAMES:
            self._names(p, s, ids)
        elif len(ids):
            self._near_names(p, s, int(ids[0]), ids)

    def _paint_told(self, p: QPainter, s: Scene):
        """With something supposed to be known: which nodes that would tell something about."""
        told = self.told()
        if told is None:
            return
        ids = self._visible(s, np.flatnonzero(told & s.shown))
        if not len(ids):
            return
        a = self._box_rects(s, ids)
        k = max(2.0, 5.0 * min(1.0, self.z))
        a[:, 0], a[:, 1] = a[:, 0] + a[:, 2] - k - 1.5, a[:, 1] + 2.0
        a[:, 2], a[:, 3] = k, np.maximum(1.0, a[:, 3] - 4.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.qc(T.UP))
        _rects(p, a)

    def told(self) -> np.ndarray | None:
        """The nodes whose chances would move because of what is supposed to be known."""
        page = self.page
        key = page.rev
        if getattr(self, "_told_key", None) != key:
            known = np.flatnonzero(page.known[:page.n] & page.alive[:page.n])
            out = None
            if len(known) and self.values is None:
                out = np.zeros(page.n, bool)
                for i in known[:60].tolist():
                    out |= page.tells(i)
                out[known] = False
            self._told_key, self._told_mask = key, out
        return self._told_mask

    def _paint_hot(self, p: QPainter, s: Scene):
        hot, page = self.hot, self.page
        if hot is None or self.mode in ("pan", "box"):
            return
        what, k = hot
        if what in ("node", "dot") and k < len(s.shown) and s.shown[k]:
            one = self._one()
            if one != k and self.mode is None and self.trio is None and one < 0 and not self.sel_links:
                near = page.links_of(np.array([k]))
                if 0 < len(near) <= 600:
                    legs = self._legs()
                    self._links(p, s, near[~np.isin(near, legs)] if legs else near, T.qc(T.ACCENT), 1.6)
                    ends = np.unique(np.concatenate((page.a[near], page.b[near]))).astype(np.int64)
                    ends = self._visible(s, ends[s.shown[ends]])
                    self._boxes(p, s, ends, T.qc(T.ACCENT))
                    if self.z >= NAMES:
                        self._names(p, s, ends)
            ids = np.array([k])
            chosen = bool(self.sel[k]) if k < len(self.sel) else False
            self._boxes(p, s, ids, T.qc(T.ACCENT), T.qc(T.ACCENT_SOFT) if chosen else T.qc(T.ROW_HOVER), 2.0 if chosen else 1.4)
            if self.z >= NAMES:
                self._names(p, s, ids)
            if self._cut(k):
                self._hint_at(p, s, k)
            if self.z > 0.3 and not page.locked_all and self.mode is None and self.trio is None:
                c = self.screen(float(s.x[k]) + BOX_W, float(s.y[k]) + BOX_H / 2)
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                p.setPen(QPen(T.qc(T.PANEL), 1.5))
                p.setBrush(T.qc(T.ACCENT_DARK if what == "dot" else T.ACCENT))
                p.drawEllipse(c, *((6.5, 6.5) if what == "dot" else (5.0, 5.0)))
                p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        elif what in ("group", "fold") and self.sel_group < 0 and k in s.frames and self.mode is None and self.trio is None:
            self._paint_group(p, s, k)
        elif what in ("link", "links"):
            links = np.array([k] if what == "link" else k, dtype=np.int64)
            links = links[page.on[links]]
            if not len(links) or set(links.tolist()) <= set(self.sel_links):
                return
            legs = set(self._legs()) & set(links.tolist())
            if legs and len(links) == 1:
                for j in self.shown_trios():
                    t = page.trios[j]
                    for e in "ab":
                        if page.link(t["c"], t[e]) == links[0]:
                            line = (s.leg(j, e) - (self.ox, self.oy)) * self.z
                            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                            p.setBrush(Qt.BrushStyle.NoBrush)
                            p.setPen(QPen(T.qc(T.INTERVENE), 4))
                            p.drawPolyline([QPointF(x, y) for x, y in line.tolist()])
                            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            elif len(links) <= LINES:
                self._links(p, s, links, T.qc(T.ACCENT), 2.4 if len(links) < 40 else 1.4)
            ends = np.unique(np.concatenate((page.a[links], page.b[links]))).astype(np.int64)
            ends = self._visible(s, ends[s.shown[ends]])
            self._boxes(p, s, ends, T.qc(T.ACCENT))
            if self.z >= NAMES:
                self._names(p, s, ends)

    def _hint_at(self, p: QPainter, s: Scene, i: int):
        """The name of a box that is too small to carry it."""
        p.setFont(T.font(9))
        fm = QFontMetricsF(p.font())
        text = self.page.names[i]
        c = self.screen(float(s.x[i]) + BOX_W / 2, float(s.y[i]))
        w = fm.horizontalAdvance(text) + 12
        x = min(max(4.0, c.x() - w / 2), self.width() - w - 4)
        y = c.y() - 26 if c.y() > 30 else c.y() + BOX_H * self.z + 6
        r = QRectF(x, y, w, 20)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.qc(T.TIP))
        p.drawRect(r)
        p.setPen(T.qc(T.TIP_TEXT))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_tools(self, p: QPainter, s: Scene):
        page = self.page
        if self.mode == "box":
            r = QRectF(self._press, self._pos).normalized()
            p.setPen(QPen(T.qc(T.ACCENT), 1, Qt.PenStyle.DashLine))
            p.setBrush(T.qc(T.ACCENT, 26))
            p.drawRect(r)
        elif self.mode == "wire":
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            pen = QPen(T.qc(T.ACCENT), 2, Qt.PenStyle.DashLine if self._maybe else Qt.PenStyle.SolidLine)
            p.setPen(pen)
            end = self._pos
            if self.hot and self.hot[0] in ("node", "dot") and self.hot[1] not in self._from:
                end = self.screen(float(s.x[self.hot[1]]), float(s.y[self.hot[1]]) + BOX_H / 2)
            for i in self._from[:60]:
                p.drawLine(self.screen(float(s.right[i]), float(s.mid[i])), end)
            p.setBrush(T.qc(T.ACCENT))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(end, 4, 4)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if self.trio is not None:
            self._paint_trio(p, s)
        if not len(page) and self._edit is None:
            p.setPen(T.qc(T.TEXT_3))
            p.setFont(T.font(11))
            p.drawText(QRectF(self.rect()).adjusted(20, 0, -20, -10), Qt.AlignmentFlag.AlignCenter, "Double-click to add a node, or type above:  A, B > C")

    def _paint_trio(self, p: QPainter, s: Scene):
        """Picking a confounder: the triangle hangs on the pointer."""
        t = self.trio
        ends = [self.screen(*self.middle(i)) for i in t["ends"]]
        third = self._pos
        if self.hot and self.hot[0] in ("node", "dot") and self.hot[1] not in t["ends"]:
            third = self.screen(*self.middle(self.hot[1]))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        style = Qt.PenStyle.SolidLine if t["sure"] else Qt.PenStyle.DashLine
        if len(ends) == 2:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(T.INTERVENE, 38 if t["sure"] else 16))
            p.drawPolygon(QPolygonF([third, *ends]))
            p.setPen(QPen(T.qc(T.INTERVENE), 2, style))
            for e in ends:
                p.drawLine(third, e)
        elif len(ends) == 1:
            p.setPen(QPen(T.qc(T.INTERVENE), 2, Qt.PenStyle.DotLine))
            p.drawLine(ends[0], third)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        ids = np.array(t["ends"], dtype=np.int64)
        ids = ids[s.shown[ids]] if len(ids) else ids
        self._boxes(p, s, ids, T.qc(T.INTERVENE), None, 2.0)
        if self.z >= NAMES and len(ids):
            self._names(p, s, ids)
        word = "known" if t["sure"] else "suspected"
        text = (f"Click the {word} confounder, or an empty place for a new one" if len(ends) == 2 else
                "Click the second of the two" if ends else f"Click the arrow (or the two nodes) with a {word} confounder")
        p.setFont(T.font(9.5))
        w = QFontMetricsF(p.font()).horizontalAdvance(text) + 24
        r = QRectF((self.width() - w) / 2, 12, w, 28)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.qc(T.INTERVENE))
        p.drawRect(r)
        p.setPen(T.qc(T.PANEL))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

    # ------------------------------------------------------------ the pointer
    def _move_hot(self, pos: QPointF):
        hot = self.hit(pos)
        if hot != self.hot:
            self.hot = hot
            what = hot[0] if hot else None
            self.setCursor(Qt.CursorShape.CrossCursor if what == "dot" or self.trio is not None else
                           Qt.CursorShape.PointingHandCursor if what in ("link", "links", "fold") else Qt.CursorShape.ArrowCursor)
            self.update()

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        self._pos = pos
        if self.mode is None:
            self._move_hot(pos)
            if self.trio is not None:
                self.update()
            return
        if self.mode == "pan":
            d = pos - self._last
            self.ox -= d.x() / self.z
            self.oy -= d.y() / self.z
            self._last = pos
            self.update()
        elif self.mode == "press":
            if (pos - self._press).manhattanLength() > 5:
                self._start_move()
        if self.mode == "move":
            d = pos - self._press
            self._drag = (self._drag[0], self._drag[1], d.x() / self.z, d.y() / self.z) if (d.x() or d.y()) else self._drag
            if self._base_key is not None:          # the picture without what moves stays as it is
                key, view = self._base_key
                self._base_key = (key[:3] + (id(self._drag),) + key[4:], view)
            self.update()
        elif self.mode == "box":
            self.update()
        elif self.mode == "wire":
            hot = self.hit(pos)
            self.hot = hot if hot and hot[0] in ("node", "dot") else None
            self.update()

    def _start_move(self):
        page = self.page
        mask = np.zeros(page.n, bool)
        groups = set()
        if self.sel_group >= 0:
            groups.add(self.sel_group)
            mask[page.members(self.sel_group)] = True
        else:
            mask[self.selected()] = True
        if self.focus is not None or not mask.any():
            self.mode = "pan"                       # an arrangement made for looking is not for moving around
            self._last = self._pos
            return
        self.mode = "move"
        self._drag = (mask, groups, 0.0, 0.0)
        self._must = True
        self.picked.emit()                          # the card makes room meanwhile

    def mousePressEvent(self, ev):
        self._glide = None
        pos = ev.position()
        self._pos = self._press = self._last = pos
        self._moved_on = False
        self.setFocus()
        self.finish_editor()
        if ev.button() == Qt.MouseButton.MiddleButton:
            self.mode = "pan"
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        hot = self.hit(pos)
        self.hot = hot
        if ev.button() == Qt.MouseButton.RightButton:
            if self.trio is not None:
                self.stop_trio()
                return
            self._select_hot(hot, keep=True)
            self.asked.emit(ev.globalPosition().toPoint())
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        if self.trio is not None:
            self._pick_trio(hot, pos)
            return
        more = bool(ev.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier))
        if hot is None:
            self.mode = "box" if more else "pan"
            if not more:
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        what, k = hot
        if what == "dot":
            chosen = self.selected().tolist()
            self._from = chosen if k in chosen and len(chosen) > 1 else [k]
            self._maybe = more
            self.mode = "wire"
        elif what == "fold":
            self.do(self.page.fold, [k], not self.page.groups[k]["folded"])
        elif what == "node":
            if more:
                self.sel[k] = not self.sel[k]
                self.sel_links, self.sel_group = [], -1
                self.picked.emit()
                self.update()
            elif not self.sel[k]:
                self.select([k])
            elif len(self.selected()) == 1:
                self.select([k])
            self.mode = "press"
            self._single = k if not more and len(self.selected()) > 1 else -1
        elif what == "group":
            self.select(group=k)
            self.mode = "press"
            self._single = -1
        elif what == "link":
            if more:
                self.select(links=[k], add=True)
            else:
                self.select(links=[k])
        elif what == "links":
            self.select(links=k, add=more)

    def _select_hot(self, hot, keep: bool = False):
        if hot is None:
            self.select()
            return
        what, k = hot
        if what in ("node", "dot"):
            if not (keep and self.sel[k]):
                self.select([k])
        elif what in ("group", "fold"):
            self.select(group=k)
        elif what == "link":
            if not (keep and k in self.sel_links):
                self.select(links=[k])
        elif what == "links":
            if not (keep and set(k) <= set(self.sel_links)):
                self.select(links=k)

    def mouseReleaseEvent(self, ev):
        pos = ev.position()
        mode, self.mode = self.mode, None
        self._must = False
        if mode == "pan":
            if (pos - self._press).manhattanLength() <= 3 and ev.button() == Qt.MouseButton.LeftButton:
                self.select()
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()
        elif mode == "press":
            if self._single >= 0:                   # one of many was clicked, not dragged: only that one now
                self.select([self._single])
            elif self.focus is not None and self._one() >= 0 and self._one() != self.focus.center \
                    and not ev.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier):
                self.set_focus(self._one())         # one node by itself: a click on a neighbor moves on to it
                self._moved_on = True
        elif mode == "move":
            mask, groups, dx, dy = self._drag
            self._drag = None
            if dx or dy:
                self._drop(np.flatnonzero(mask), groups, dx, dy, pos)
            else:
                self.refresh()
                self.picked.emit()
        elif mode == "box":
            self._box_select(QRectF(self._press, pos).normalized())
        elif mode == "wire":
            self._end_wire(pos)
        self._move_hot(pos)

    def _drop(self, ids, groups, dx, dy, pos):
        """Where the dragged things end up: into a group when they are dropped on it, out of theirs when dropped beside it."""
        page = self.page
        tidy, filed = page.tidied, False
        with page.step("Move"):
            if groups:
                page.move((), dx, dy, groups)
            else:
                x, y = self.world(pos)
                into = -1
                for g, (fx, fy, fw, fh) in self.scene().frames.items():
                    if fx <= x <= fx + fw and fy <= y <= fy + fh:
                        into = g
                page.move(ids, dx, dy)
                was = page.group[ids]
                stray = ids[was != into] if into >= 0 else ids[was >= 0]
                try:
                    if len(stray):
                        page.join_group(stray, into)
                        filed = into >= 0
                    elif into >= 0:
                        page._repack([into])
                except LogicError as e:
                    self.said.emit(str(e))
                    page._repack(sorted({int(g) for g in was if g >= 0}))
                    filed = True
            if tidy and filed:                      # it went into another frame, which is not a place somebody chose
                page._flag("tidied", True)
        page.keep_tidy(self.aspect())
        self.changed(False)

    def _box_select(self, r: QRectF):
        s = self.scene()
        x0, y0 = self.world(r.topLeft())
        x1, y1 = self.world(r.bottomRight())
        ids = s.ids
        hit = ids[(s.x[ids] < x1) & (s.x[ids] + BOX_W > x0) & (s.y[ids] < y1) & (s.y[ids] + BOX_H > y0)]
        self.select(hit, add=True)

    def _end_wire(self, pos: QPointF):
        hot = self.hit(pos)
        if hot and hot[0] in ("node", "dot"):
            if hot[1] not in self._from:
                self.connect_to(self._from, hot[1], not self._maybe)
            else:
                self.update()
        elif hot and hot[0] in ("group", "fold"):
            self.update()
        elif (pos - self._press).manhattanLength() > 12:
            x, y = self.world(pos)
            sources, sure = list(self._from), not self._maybe
            self.open_editor(x, y - BOX_H / 2, "", lambda text: self._new_from(sources, text, x, y - BOX_H / 2, sure))
        else:
            self.update()

    def connect_to(self, sources, target: int, sure: bool = True):
        page = self.page
        links = self.do(page.connect, [(i, target) for i in sources], sure)
        if links is not None and len(links):
            self.tell_loop(links)
            self.select(links=links.tolist() if len(links) == 1 else (), ids=() if len(links) == 1 else sources)

    def tell_loop(self, links):
        """Say it when a new arrow leads round in a circle. It may stay for now: this is a place to think."""
        page = self.page
        for ln in links[:200] if len(links) else ():
            a, b = int(page.a[ln]), int(page.b[ln])
            if page.sure[ln] and page.steps([b], True, True)[a] >= 0:
                self.said.emit(f"{page.names[a]} and {page.names[b]} now lead round in a circle (red). One of those arrows has to go before the "
                               "real numbers can come in.")
                return

    def _new_from(self, sources, text, x, y, sure):
        page = self.page

        def make():
            with page.step("Add node"):
                ids, new = page.ensure([text], x, y)
                links = page.connect([(i, int(ids[0])) for i in sources if i != ids[0]], sure)
                if page.by_type and len(new):
                    page.place_near(new, sources[0], "right")
            return ids, links
        got = self.do(make)
        if got is not None:
            self.tell_loop(got[1])
            self.select([int(got[0][0])])
            self.show_nodes([int(got[0][0])])

    def mouseDoubleClickEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton or self.trio is not None:
            return
        self.mode = None
        if self._moved_on:                          # the first click brought another node here
            return
        hot = self.hit(ev.position())
        if hot is None:
            if not self.page.locked_all:
                x, y = self.world(ev.position())
                self.new_node(x - 20, y - BOX_H / 2)
        elif hot[0] in ("node", "dot"):
            self.rename(hot[1])
        elif hot[0] == "group":
            self.rename_group(hot[1])

    def wheelEvent(self, ev):
        d = ev.angleDelta().y() or ev.pixelDelta().y()
        if d:
            self._glide = None
            self.zoom_by(1.0015 ** d, ev.position())
            self._move_hot(ev.position())
        ev.accept()

    def leaveEvent(self, ev):
        if self.mode is None and self.hot is not None:
            self.hot = None
            self.update()
        super().leaveEvent(ev)

    # ------------------------------------------------------------ confounders
    def start_trio(self, sure: bool, ends=()):
        """Ask for a confounder of two nodes. Without `ends` the arrow (or the two nodes) is asked for first."""
        if self.page.locked_all:
            self.said.emit("The page is locked. Unlock it to change it.")
            return
        ends = list(ends)
        if not ends:
            if len(self.sel_links) == 1:
                ends = [int(self.page.a[self.sel_links[0]]), int(self.page.b[self.sel_links[0]])]
            elif len(self.selected()) == 2:
                ends = self.selected().tolist()
        self.trio = {"sure": sure, "ends": ends}
        self._pos = getattr(self, "_pos", QPointF(self.width() / 2, self.height() / 2))
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocus()
        self.update()
        self.picked.emit()                          # the card makes room meanwhile

    def stop_trio(self):
        if self.trio is not None:
            self.trio = None
            self.picked.emit()
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def _pick_trio(self, hot, pos: QPointF):
        t, page = self.trio, self.page
        if len(t["ends"]) < 2:
            if hot and hot[0] == "link" and not t["ends"]:
                t["ends"] = [int(page.a[hot[1]]), int(page.b[hot[1]])]
            elif hot and hot[0] == "links" and not t["ends"]:
                self.said.emit("Several arrows run together there. Click it close to the node it comes from.")
            elif hot and hot[0] in ("node", "dot") and hot[1] not in t["ends"]:
                t["ends"].append(hot[1])
            self.update()
            return
        a, b = t["ends"]
        if hot and hot[0] in ("node", "dot"):
            if hot[1] not in (a, b):
                self.confound(hot[1], a, b, t["sure"])
        elif hot is None or hot[0] in ("link", "links"):
            x, y = self.world(pos)
            self.stop_trio()
            self.open_editor(x - 20, y - BOX_H / 2, "", lambda text: self.confound(text, a, b, t["sure"], (x - 20, y - BOX_H / 2)))

    def confound(self, c, a: int, b: int, sure: bool, at=None) -> bool:
        """c: a node, the name of one (new or not), or several names."""
        page = self.page

        def make():
            out = []
            with page.step(f"Add {'known' if sure else 'suspected'} confounder"):
                for t in c if isinstance(c, list) else [c]:
                    if isinstance(t, str):
                        ids, new = page.ensure([t], *(at or (0.0, 0.0)))
                        out.append(int(ids[0]))
                        if len(new) and (at is None or page.by_type):
                            page.place_third(out[-1], a, b)
                    else:
                        out.append(int(t))
                    page.confound(out[-1], a, b, sure)
            return out
        got = self.do(make)
        self.stop_trio()
        if got is None:
            return False
        ln = max(page.link(a, b), page.link(b, a))
        if ln >= 0:
            self.select(links=[ln])
        else:
            self.select(got)
        self.tell_loop(np.array([page.link(i, e) for i in got for e in (a, b)]))
        self.show_nodes(got + [a, b])
        return True

    # ------------------------------------------------------------ typing a name in its place
    def open_editor(self, x: float, y: float, text: str, done, w: float = BOX_W, h: float = BOX_H):
        """A field to type in at a place of the page; `done(text)` follows Enter or a click elsewhere."""
        self.close_editor()
        e = QLineEdit(text, self)
        e.setObjectName("playEdit")
        e.setPlaceholderText("Name")
        self._edit = (e, x, y, w, h, done)
        e.installEventFilter(self)
        self.place_editor()
        e.show()
        e.setFocus()
        e.selectAll()
        self.update()

    def place_editor(self):
        if self._edit is not None:
            e, x, y, w, h, _done = self._edit
            c = self.screen(x, y)
            e.setGeometry(int(c.x()), int(c.y() + h * self.z / 2 - 14), int(max(170, w * self.z)), 28)

    def close_editor(self):
        if self._edit is not None:
            e, self._edit = self._edit[0], None
            e.removeEventFilter(self)
            e.hide()
            e.deleteLater()
            self.setFocus()
            self.update()

    def finish_editor(self):
        if self._edit is None:
            return
        text, done = " ".join(self._edit[0].text().split()), self._edit[5]
        self.close_editor()
        if text:
            done(text)

    def eventFilter(self, obj, ev):
        if self._edit is not None and obj is self._edit[0]:
            if ev.type() == ev.Type.KeyPress and ev.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                (self.close_editor if ev.key() == Qt.Key.Key_Escape else self.finish_editor)()
                return True                         # the page does not get this key as well: it would open the field again
            if ev.type() == ev.Type.FocusOut:
                QTimer.singleShot(0, self.finish_editor)
        return super().eventFilter(obj, ev)

    def new_node(self, x: float, y: float):
        def make(text):
            page = self.page
            known = page.find(text)
            if known >= 0:
                self.select([known])
                self.show_nodes([known])
                self.said.emit(f"{page.names[known]} is there already.")
                return
            if any(k in text for k in (">", "<", "→", ",", ";")):
                got = self.do(page.write, text, -1, "left", (x, y))
                if got is not None and len(got["nodes"]):
                    self.select(got["nodes"] if len(got["nodes"]) > 1 else got["nodes"][:1])
                return
            def put():
                with page.step("Add node"):
                    ids = page.add([neat(text)], x, y)
                    if page.by_type:
                        page.file(ids)
                    else:
                        page._flag("tidied", False)         # a place somebody chose
                return ids
            ids = self.do(put)
            if ids is not None:
                self.select(ids)
                self.show_nodes(ids)
        self.open_editor(x, y, "", make)

    def rename(self, i: int):
        if self.page.locked_all or self.page.locked[i]:
            self.said.emit("It is locked. Unlock it to change its name.")
            return
        s = self.scene()
        if not s.shown[i]:
            return
        self.open_editor(float(s.x[i]), float(s.y[i]), self.page.names[i], lambda text: self.do(self.page.rename, i, text))

    def rename_group(self, g: int):
        self.set_focus(None)
        x, y, w, _h = self.scene().frames[g]
        self.open_editor(x, y, self.page.groups[g]["name"], lambda text: self.do(self.page.rename_group, g, text), min(w, 260.0), HEAD)

    # ------------------------------------------------------------ keys
    def delete_selected(self):
        page = self.page
        ids = self.selected()
        if self.sel_group >= 0:
            ids = page.members(self.sel_group)
        if len(ids) or self.sel_links:
            was = len(page), len(page.links())
            self.do(page.remove, ids, self.sel_links)
            self.picked.emit()
            lost = [f"{k:,} {word}{'' if k == 1 else 's'}" for k, word in ((was[0] - len(page), "node"), (was[1] - len(page.links()), "arrow")) if k]
            if was[0] - len(page) > 1 or was[1] - len(page.links()) > 1:
                self.gone.emit("Deleted " + " and ".join(lost) + ".")

    def undo(self):
        if self.page.undo():
            self.changed()
            self.picked.emit()

    def redo(self):
        if self.page.redo():
            self.changed()
            self.picked.emit()

    def _let_go(self):
        """Whatever the pointer was doing ends without a result."""
        self.mode, self._drag, self._must = None, None, False
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.picked.emit()

    def escape(self):
        if self._edit is not None:
            self.close_editor()
        elif self.trio is not None:
            self.stop_trio()
        elif self.mode in ("move", "wire", "box"):
            self._let_go()
            self.refresh()
        elif self.focus is not None:
            self.set_focus(None)
        elif len(self.selected()) or self.sel_links or self.sel_group >= 0:
            self.select()

    def keyPressEvent(self, ev):
        if self._edit is not None:                  # a key that means nothing in the field one is typing in
            return
        k, page = ev.key(), self.page
        ctrl = bool(ev.modifiers() & Qt.KeyboardModifier.ControlModifier)
        ids = self.selected()
        step = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}.get(k)
        if k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
        elif k == Qt.Key.Key_Escape:
            self.escape()
        elif k == Qt.Key.Key_F2 and self.sel_group >= 0:
            self.rename_group(self.sel_group)
        elif k in (Qt.Key.Key_F2, Qt.Key.Key_Return, Qt.Key.Key_Enter) and len(ids) == 1:
            self.rename(int(ids[0]))
        elif step is not None and (len(ids) or self.sel_group >= 0) and self.focus is None:
            far = 1.0 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 10.0
            inside = ids[page.group[ids] >= 0]              # in a group there are places: these go one further
            free = np.setdiff1d(ids, inside)
            if len(free) or self.sel_group >= 0:
                with page.step("Nudge", merge=True):
                    page.move(free, step[0] * far, step[1] * far, [self.sel_group] if self.sel_group >= 0 else [], "Nudge")
            if len(inside):
                page.shift_inside(inside, *step)
            self.changed(False)
        elif k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_by(1.25)
        elif k in (Qt.Key.Key_Minus, Qt.Key.Key_Underscore):
            self.zoom_by(0.8)
        elif k == Qt.Key.Key_N and not ctrl and not page.locked_all:
            pos = self.mapFromGlobal(self.cursor().pos())
            pos = QPointF(pos) if self.rect().contains(pos) else QPointF(self.width() / 2, self.height() / 2)
            x, y = self.world(pos)
            self.new_node(x, y)
        elif k in (Qt.Key.Key_F, Qt.Key.Key_Home) and not ctrl:
            self.look_at()
        else:
            super().keyPressEvent(ev)


def _to_way(x: float, y: float, line: np.ndarray) -> float:
    """How far a point is from a line made of many short pieces."""
    p, d = line[:-1], np.diff(line, axis=0)
    t = np.clip(((x - p[:, 0]) * d[:, 0] + (y - p[:, 1]) * d[:, 1]) / np.maximum((d ** 2).sum(1), 1e-9), 0, 1)
    return float(np.hypot(p[:, 0] + t * d[:, 0] - x, p[:, 1] + t * d[:, 1] - y).min())


def _joined(a: np.ndarray) -> np.ndarray:
    """Level and upright pieces, those that overlap joined into one: dashes on top of dashes would make a full line."""
    out = []
    for level in (True, False):
        c, u, v = (1, 0, 2) if level else (0, 1, 3)
        mine = a[(a[:, 1] == a[:, 3]) == level]
        spans: dict = {}
        for row in mine.tolist():
            spans.setdefault(row[c], []).append((min(row[u], row[v]), max(row[u], row[v])))
        for at, those in spans.items():
            those.sort()
            lo, hi = those[0]
            for x, y in those[1:] + [(math.inf, math.inf)]:
                if x > hi:
                    out.append((lo, at, hi, at) if level else (at, lo, at, hi))
                    lo, hi = x, y
                hi = max(hi, y)
    return np.array(out, dtype=float).reshape(-1, 4)
