"""Showing what an edit did: which nodes changed, which way and by how much.

After every recalculation the answers are compared with the ones before. Each node that changed gets a small mark
("▲ 43": up 43 percentage points) that stays until the next edit. On top of that comes a short movement: starting at
the node that was clicked, the bars slide to their new length, node after node along the arrows. Only the drawing
moves. The numbers are written at once, nothing waits for it, and it is left out where it could slow things down."""
from __future__ import annotations

import ctypes
import math
import os
from collections import deque

import numpy as np
from PySide6.QtCore import QElapsedTimer, QObject, QTimer, Signal

from ..core.definitions import absent_state, says_absent
from ..core.model import CHANCE

SLIDE = 380             # ms: a bar on its way to its new length
GLOW = 1100             # ms: the ring around a node that changed fades out
STEP = 110              # ms: from one node to the next along the arrows
MAX_WAIT = 660          # ms: the farthest node starts no later than this
MOST = 150              # more boxes than this in view: marks only, no movement
LEAST = 0.0005          # a change under 0.05 percentage points is shown only when it is large in proportion


def windows_animations() -> bool:
    """Windows Settings > Accessibility > Visual effects > Animation effects. True on other systems."""
    if os.name != "nt":
        return True
    try:
        on = ctypes.c_int(1)
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0):   # SPI_GETCLIENTAREAANIMATION
            return bool(on.value)
    except Exception:       # noqa: BLE001
        pass
    return True


def motion_on() -> bool:
    """The choice under View > Look > Motion; "auto" follows Windows."""
    from .document import settings
    how = str(settings().value("motion", "auto"))
    return how == "on" or (how != "off" and windows_animations())


def ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def quiet_states(node) -> set:
    """States that mean "it is not there": drawn in the quiet color, so the eye goes to the others."""
    if node.kind != CHANCE or node.n < 2:
        return set()
    i = absent_state(node)
    return {i} if node.n == 2 or says_absent(node.states[i]) else set()


class Change:
    """What happened to one node."""
    __slots__ = ("old", "new", "state", "delta", "ratio", "at", "hops", "origin")

    def __init__(self, old, new, state: int, hops: int = 0, origin: bool = False):
        self.old, self.new, self.state = old, new, state
        self.delta = float(new[state] - old[state])
        a, b = float(old[state]), float(new[state])
        self.ratio = b / a if a > 0 and b > 0 else math.inf if b > 0 else 0.0
        self.hops, self.at, self.origin = hops, 0.0, origin

    @property
    def up(self) -> bool:
        return self.delta > 0

    def text(self) -> str:
        """"▲ 43", "▼ 0.8", or for something rare "▲ ×10"."""
        d = abs(self.delta) * 100
        arrow = "▲" if self.up else "▼"
        if d < LEAST * 100:
            r = self.ratio if self.up else (1 / self.ratio if self.ratio else math.inf)
            if r == math.inf:
                return arrow
            return f"{arrow} {'×' if self.up else '÷'}{r:.0f}" if r >= 10 else f"{arrow} {'×' if self.up else '÷'}{r:.1f}"
        return f"{arrow} {d:.0f}" if d >= 9.95 else f"{arrow} {d:.1f}" if d >= 0.095 else f"{arrow} {d:.2f}"


def compare(net, old: dict, new: dict, old_se: dict | None = None, new_se: dict | None = None) -> dict:
    """node id -> Change, for every chance node whose answer moved. Sampling noise does not count as a change."""
    out = {}
    for nid, b in new.items():
        a = old.get(nid)
        n = net.nodes.get(nid)
        if a is None or a is b or n is None or n.kind != CHANCE or len(a) != len(b) or len(b) != n.n or not len(b):
            continue
        a, b = np.asarray(a, float), np.asarray(b, float)
        d = np.abs(b - a)
        if not np.isfinite(d).all():
            continue
        noise = 0.0
        for se in (old_se, new_se):
            e = se.get(nid) if se else None
            if e is not None and len(e) == len(b):
                noise = np.hypot(noise, np.nan_to_num(np.asarray(e, float), nan=1.0))
        real = d > 3.0 * noise + 1e-12
        if not real.any():
            continue
        with np.errstate(divide="ignore", invalid="ignore"):
            part = np.where(np.minimum(a, b) > 0, np.maximum(a, b) / np.minimum(a, b), np.inf)
        real &= (d >= LEAST) | ((part >= 1.1) & (np.maximum(a, b) < 0.05))
        if not real.any():
            continue
        if n.n == 2:
            i = 1 - absent_state(n)
        else:
            i = int(np.argmax(np.where(real, d, -1.0)))
        out[nid] = Change(a, b, i)
    return out


class Changes(QObject):
    """The marks and the movement on one canvas."""
    marked = Signal()                   # the set of marks is a different one

    def __init__(self, scene):
        super().__init__(scene)
        self.scene = scene
        self.by_node: dict[str, Change] = {}
        self.sections: dict[str, tuple] = {}    # section id -> (nodes changed inside, when its ring starts)
        self.hidden = False             # a picture is being exported
        self._seen = None               # the results the marks were worked out from
        self._evidence: dict = {}
        self._anchor = None             # large network: the answers before the edit, while new ones come in
        self._moving: list = []         # items redrawn on every step of the movement
        self._clock = QElapsedTimer()
        self.now = None                 # a function giving the time in ms (for tests and films); None = the clock
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._fade = QTimer(self)       # with no finding left the marks go by themselves
        self._fade.setSingleShot(True)
        self._fade.setInterval(3500)
        self._fade.timeout.connect(self.clear)
        self.end = 0.0

    # ---- what changed
    def forget(self):
        """A different network was opened. Its boxes are still to be made, so those on the canvas are left alone."""
        self._seen = self._anchor = None
        self._evidence = {}
        self._drop()

    def clear(self):
        if self._drop():
            self.scene.refresh()

    def _drop(self) -> bool:
        self._timer.stop()
        self._fade.stop()
        self._moving = []
        had = bool(self.by_node)
        self.by_node, self.sections = {}, {}
        if had:
            self.marked.emit()
        return had

    def rest(self):
        """The canvas goes out of sight: nothing moves on, and marks that were about to go are gone."""
        if self._fade.isActive():
            self.clear()
        self._timer.stop()
        self._moving = []

    def results(self):
        """The document has (or awaits) new answers."""
        doc = self.scene.doc
        res = doc.results
        evidence = {k: dict(v) for k, v in doc.net.evidence.items()}
        if doc.stale:                       # still being worked out: keep the answers from before the edit
            if self._anchor is None and self._seen is not None:
                self._anchor = (self._seen, self._evidence)
            return
        if res is None or res.error:
            self._seen, self._evidence, self._anchor = None, evidence, None
            self.clear()
            return
        if res is self._seen:
            return
        before, was = self._anchor or (self._seen, self._evidence)
        running = doc.job is not None       # a first, rough answer: more follow
        self._seen = res
        self._evidence = evidence
        if not running:
            self._anchor = None
        if before is None:
            self.clear()
            return
        net = doc.net
        found = compare(net, before.marginals, res.marginals, getattr(before, "se", None), getattr(res, "se", None))
        touched = [i for i in set(was) | set(evidence) if was.get(i) != evidence.get(i) and i in net.nodes]
        if not found:
            self.clear()
            return
        self._order(found, touched)
        self.by_node = found
        self._count_sections()
        self._fade.stop()
        if not evidence:
            self._fade.start()
        if not running:
            self.start()
        self.scene.refresh()
        self.marked.emit()

    def _order(self, found: dict, touched: list):
        """How many arrows lie between each changed node and where the change came from."""
        net = self.scene.doc.net
        near: dict[str, list] = {}
        for (p, c), a in net.arcs.items():
            if a.used:
                near.setdefault(p, []).append(c)
                near.setdefault(c, []).append(p)
        start = touched
        if not start:                       # a number was edited: begin where no parent changed
            start = [i for i in found if not any(p in found for p in net.nodes[i].parents)] or list(found)
        hops = {i: 0 for i in start}
        q = deque(start)
        while q:
            i = q.popleft()
            for j in near.get(i, ()):
                if j not in hops:
                    hops[j] = hops[i] + 1
                    q.append(j)
        for i, c in found.items():
            c.hops = hops.get(i, 0)
            c.origin = i in touched

    def _count_sections(self):
        self.sections = {}
        scene = self.scene
        net, view = scene.doc.net, scene.ctx.submodel
        if not net.submodels:
            return
        for i, c in self.by_node.items():
            at = net.top_container(i, view)
            if at is not None and at.startswith("@") and at != i:
                k, hops = self.sections.get(at[1:], (0, c.hops))
                self.sections[at[1:]] = (k + 1, min(hops, c.hops))

    # ---- movement
    def time(self) -> float:
        return self.now() if self.now is not None else float(self._clock.elapsed())

    def start(self):
        """Begin the movement, when it is wanted and there is little enough to draw."""
        self._timer.stop()
        self._moving = []
        if not motion_on():
            return
        moving = self._in_view()
        if not moving or len(moving) > MOST:
            return
        far = max((c.hops for c in self.by_node.values()), default=0)
        step = min(STEP, MAX_WAIT / far) if far else 0.0
        for c in self.by_node.values():
            c.at = c.hops * step
        self.step = step
        self.end = far * step + SLIDE + GLOW
        self._moving = moving
        self._clock.start()
        self._timer.start()

    def _in_view(self) -> list:
        views = self.scene.views()
        if not views:
            return []
        view = views[0]
        area = view.mapToScene(view.viewport().rect()).boundingRect()
        out = []
        for key, it in self.scene.ctx.items.items():
            if (key in self.by_node or key[1:] in self.sections) and it.sceneBoundingRect().intersects(area):
                out.append(it)
        arcs = {id(a): a for it in out for a in it.arcs if self.flows(a) is not None}
        return out + list(arcs.values())

    def _tick(self):
        if self.time() >= self.end:
            self._timer.stop()
            moving, self._moving = self._moving, []
        else:
            moving = self._moving
        for it in moving:
            try:
                it.update()
            except RuntimeError:            # the canvas was rebuilt meanwhile
                self._timer.stop()
                self._moving = []
                return

    def running(self) -> bool:
        return bool(self._moving)

    def rebuilt(self):
        """The items of the canvas were made anew (an arrow was drawn, a section opened)."""
        if self.by_node:
            net = self.scene.doc.net
            self.by_node = {i: c for i, c in self.by_node.items() if i in net.nodes and net.nodes[i].n == len(c.new)}
            self._count_sections()
        self._moving = self._in_view() if self._timer.isActive() else []
        if not self._moving:
            self._timer.stop()

    # ---- what the items ask while they paint
    def of(self, nid: str) -> Change | None:
        return None if self.hidden else self.by_node.get(nid)

    def shown(self, nid: str, i: int, v: float) -> float:
        """The length of a bar right now, on its way from the old answer to the new one."""
        c = self.by_node.get(nid) if self._moving and not self.hidden else None
        if c is None or i >= len(c.old):
            return v
        return float(c.old[i]) + (v - float(c.old[i])) * ease((self.time() - c.at) / SLIDE)

    def glow(self, key: str) -> float:
        """0..1: how strongly the ring around a box shines right now."""
        if not self._moving or self.hidden:
            return 0.0
        if key.startswith("@"):
            s = self.sections.get(key[1:])
            if s is None:
                return 0.0
            t, k = self.time() - s[1] * self.step, 0.8
        else:
            c = self.by_node.get(key)
            if c is None:
                return 0.0
            t, k = self.time() - c.at, 0.35 + 0.65 * min(1.0, abs(c.delta) * 4) ** 0.5
        if t < 0:
            return 0.0
        return k * (ease(t / 160) if t < 160 else max(0.0, 1.0 - (t - 160) / GLOW))

    def flows(self, item) -> tuple | None:
        """(does it run along the arrow, when it starts) for an arrow the change passes through."""
        best = None
        for a in item.arcs_:
            p, c = self.by_node.get(a.parent), self.by_node.get(a.child)
            if not a.used or p is None or c is None or p.hops == c.hops:
                continue
            f = (p.hops < c.hops, min(p.hops, c.hops))
            if best is None or f[1] < best[1]:
                best = f
        return best

    def pulse(self, item) -> tuple | None:
        """(where on the arrow 0..1, how strong 0..1) of the spark that carries the change, or None."""
        if not self._moving or self.hidden:
            return None
        f = self.flows(item)
        if f is None:
            return None
        t = (self.time() - f[1] * self.step) / max(90.0, self.step * 1.25)
        if not 0.0 <= t <= 1.0:
            return None
        return (t if f[0] else 1.0 - t), math.sin(math.pi * min(1.0, t * 0.9 + 0.1))
