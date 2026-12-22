"""Small signs with one meaning everywhere: what kind of evidence a node is, and what is not known or only guessed.
Every sign has a shape of its own, so nothing depends on seeing a color."""
from __future__ import annotations

from collections import deque

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QFontMetricsF, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QWidget

from ..core import medical as MD
from . import theme as T

# name: (color, drawing on a 24 x 24 field)
TYPES = {
    "Disease": ("#7D3FA0", '<circle cx="12" cy="12" r="5"/><path d="M12 7V3M12 21v-4M7 12H3M21 12h-4M8.5 8.5L5.6 5.6M18.4 18.4l-2.9-2.9M15.5 8.5l2.9-2.9M5.6 18.4l2.9-2.9"/>'),
    "Complication": ("#A84A72", '<path d="M13 2L5 13h6l-1 9 9-12h-6z"/>'),
    "Symptom": ("#B4640E", '<path d="M4 5h16v11H11l-5 4v-4H4z"/><path d="M8 10.5h8"/>'),
    "Sign": ("#2B68C4", '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>'),
    "Test or biomarker": ("#0C7F86", '<path d="M9 3h6M10 3v6l-5.5 9.5A1.7 1.7 0 0 0 6 21h12a1.7 1.7 0 0 0 1.5-2.5L14 9V3"/><path d="M7.5 15h9"/>'),
    "Demographic": ("#5B6B7E", '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c0-4 3-6 6.5-6s6.5 2 6.5 6"/><path d="M16 5a3.4 3.4 0 0 1 0 6.4M18 14.5c2.2.8 3.5 2.7 3.5 5.5"/>'),
    "Risk factor": ("#A2571C", '<path d="M12 3.500L22 20.500H2z"/><path d="M12 10v5M12 17.700v.1"/>'),
    "Behavior": ("#56822C", '<circle cx="14.5" cy="4.5" r="2"/><path d="M6 11l4.5-3 4 2.5 1.5 3 3.5.5M12.5 9.500L10.5 15l4 2.5-.5 4.500M10.5 15L8.5 18H4.5"/>'),
    "Treatment": ("#23824C", '<rect x="1.5" y="8" width="21" height="8" rx="4" transform="rotate(-45 12 12)"/><path d="M9.2 9.200l5.6 5.6"/>'),
    "Genetic": ("#4A52BE", '<path d="M7 2c0 7 10 9 10 20M17 2c0 7-10 9-10 20M8 5h8M8 19h8M10 9.500h4M10 14.500h4"/>'),
    "Outcome": ("#3C4B5C", '<path d="M5 22V3M5 4h13l-3 4.5 3 4.500H5"/>'),
    "Cause": ("#A2571C", '<path d="M3 12h13M11 6l6 6-6 6"/><path d="M21 5v14"/>'),
    "Condition": ("#7D3FA0", '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>'),
    "Measurement": ("#0C7F86", '<path d="M3 16L16 3l5 5L8 21z"/><path d="M7 12l2 2M10 9l2 2M13 6l2 2"/>'),
    "Action": ("#23824C", '<circle cx="12" cy="12" r="9"/><path d="M10 8l6 4-6 4z"/>'),
    "Not sorted": ("#7D8894", '<path d="M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4"/>'),
}
TYPES.update({          # the sections of a visit note (medical mode)
    MD.DEMOGRAPHICS: TYPES["Demographic"],
    MD.SIGNS: TYPES["Sign"],
    MD.SYMPTOMS: TYPES["Symptom"],
    MD.VITALS: ("#C0392F", '<path d="M2 12h5l2.500-6 4.500 12 2.500-6H22"/>'),
    MD.LAB: TYPES["Test or biomarker"],
    MD.IMAGING: ("#33658A", '<path d="M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4"/><circle cx="12" cy="12" r="4"/>'),
    MD.MEDICATIONS: TYPES["Treatment"],
    MD.ALLERGIES: ("#8F6F00", '<circle cx="12" cy="12" r="2.500"/><path d="M12 9.500c-3-3-2-6.500 0-6.500s3 3.500 0 6.500M12 14.500c3 3 2 6.500 0 6.500s-3-3.500 0-6.500M9.500 12c-3 3-6.500 2-6.500 0s3.500-3 6.500 0M14.500 12c3-3 6.500-2 6.500 0s-3.500 3-6.500 0"/>'),
    MD.IMMUNIZATIONS: ("#2E7D6B", '<path d="M17 3l4 4M19 5l-3 3M9 5l10 10M17 13l-7 7H5v-5l7-7M5 20l-3 2M9 13l2 2"/>'),
    MD.HISTORY: ("#6B5B95", '<path d="M4 12a8 8 0 1 0 2.500-5.800"/><path d="M4 4v4h4M12 8v4l3 2"/>'),
    MD.PROCEDURES: ("#8A5A44", '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M8.500 7.700L20 18M8.500 16.300L20 6"/>'),
    MD.FAMILY: ("#96527A", '<circle cx="12" cy="5" r="2.500"/><circle cx="5" cy="19" r="2.500"/><circle cx="19" cy="19" r="2.500"/><path d="M12 7.500V12M5 16.500V12h14v4.500"/>'),
    MD.SOCIAL: TYPES["Behavior"],
    MD.SCORES: ("#4A52BE", '<path d="M3 18a9 9 0 0 1 18 0"/><path d="M12 18l4-6"/>'),
    MD.DIAGNOSES: TYPES["Disease"],
    MD.COMPLICATIONS: TYPES["Complication"],
    MD.OUTCOMES: TYPES["Outcome"],
})
_BY_LOWER = {k.lower(): k for k in TYPES}
T._I.update({"type " + k: body for k, (_c, body) in TYPES.items()})

NOT_KNOWN, GUESS = "not known", "guess"
_pixmaps: dict = {}
LOW = 500               # a canvas lower than this (the Analysis panel is open) has no room for the key and the overview map


def type_of(obj, medical: bool = False) -> str:
    """The type of a node as one of TYPES, or "" when it has none. In medical mode it is the section of a visit note."""
    t = MD.kind(obj, medical)
    return _BY_LOWER.get(t.lower(), "Not sorted" if t else "")


def type_color(name: str) -> str:
    c = TYPES[name][0]
    return T.mix(c, "#FFFFFF", 0.45).name() if T.dark() else c


def type_icon(name: str, size: int = 16):
    return T.icon("type " + name, type_color(name), size)


def paint_type(p: QPainter, r: QRectF, name: str):
    """The sign on its tile."""
    c = type_color(name)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(T.mix(c, T.PANEL, 0.82))
    p.drawRoundedRect(r, 4, 4)
    # drawn about as large as it appears: a big picture shrunk to a few pixels loses its lines
    at = p.worldTransform().m11() * p.device().devicePixelRatioF()
    size = next((k for k in (10, 14, 20, 28, 40, 56) if k >= r.width() * at * 0.95), 80)
    key = (name, c, size)
    if key not in _pixmaps:
        pm = T.icon("type " + name, c, size).pixmap(QSize(size, size), 1.0)
        pm.setDevicePixelRatio(1.0)
        _pixmaps[key] = pm
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    pm = _pixmaps[key]
    p.drawPixmap(r.adjusted(2, 2, -2, -2), pm, QRectF(pm.rect()))


def hatch(color: str) -> QBrush:
    """Slanted lines that grow with the drawing (Qt's own pattern stays one pixel wide at every zoom)."""
    key = ("hatch", color)
    if key not in _pixmaps:
        k = 24
        pm = QPixmap(k, k)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(T.qc(color), 6))
        for d in (-k, 0, k):
            p.drawLine(QPointF(d - 4, k + 4), QPointF(d + k + 4, -4))
        p.end()
        _pixmaps[key] = pm
    b = QBrush(_pixmaps[key])
    b.setTransform(QTransform.fromScale(0.25, 0.25))
    return b


def basis_of(obj) -> str:
    return str(getattr(obj, "basis", "") or "").strip().lower()


def basis_in(net, n) -> str:
    """The same for a node in its network: a value you type into an equation is "input", which is no gap to fill."""
    from ..core.gaps import is_input
    b = basis_of(n)
    return "input" if b == NOT_KNOWN and is_input(net, n) else b


def standing(doc, nid: str) -> str:
    """"known", "guess", "unknown", or "assumes" (right when a cause nobody has a rate for is absent): what the shown answer of a node rests on."""
    ask = getattr(doc, "standing", None)
    if ask is not None:
        return ask(nid) or "known"
    n = doc.net.nodes.get(nid)
    if n is None or nid in doc.net.evidence:
        return "known"
    return {NOT_KNOWN: "unknown", GUESS: "guess"}.get(basis_of(n), "known")


def trace(net, nid: str) -> tuple[set, set]:
    """(arrows this node relies on, arrows that lead on from it), all the way. An arrow whose number is not known yet
    belongs to it as well; one that is for reference only does not."""
    into: dict[str, list] = {}
    out: dict[str, list] = {}
    for (p, c), a in net.arcs.items():
        if a.used or basis_of(a) == NOT_KNOWN and not a.maybe:
            into.setdefault(c, []).append(p)
            out.setdefault(p, []).append(c)

    def walk(step: dict, backwards: bool) -> set:
        found, q, seen = set(), deque([nid]), {nid}
        while q:
            i = q.popleft()
            for j in step.get(i, ()):
                found.add((j, i) if backwards else (i, j))
                if j not in seen:
                    seen.add(j)
                    q.append(j)
        return found
    return walk(into, True), walk(out, False)


def steps_from(net, nid: str) -> dict[str, int]:
    """{node: how many arrows away from this one}, whichever way the arrows point. What nothing connects is left out."""
    near: dict[str, list] = {}
    for (p, c), a in net.arcs.items():
        if not a.maybe:
            near.setdefault(p, []).append(c)
            near.setdefault(c, []).append(p)
    out, q = {nid: 0}, deque([nid])
    while q:
        i = q.popleft()
        for j in near.get(i, ()):
            if j not in out:
                out[j] = out[i] + 1
                q.append(j)
    return out


FADE = (1.0, 1.0, 0.62, 0.36, 0.22)         # how strongly a box is drawn 0, 1, 2, 3, and 4 or more steps away
APART = 0.16                                # and one that nothing connects with the selected node


def strength(steps: int | None) -> float:
    return APART if steps is None else FADE[min(steps, len(FADE) - 1)]


class Legend(QWidget):
    """What the signs on the canvas mean. It lists only those in use, and a click folds it away."""

    def __init__(self, view):
        super().__init__(view)
        from .document import settings
        self.view = view
        self.wanted = str(settings().value("legend", "1")) != "0"
        self.wanted_low = False         # on a low canvas it stays folded until it is clicked
        self.rows: list = []
        self._places: list = []
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to fold or unfold")
        self.setAccessibleName("Key to the signs")
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self.refresh)
        view.scene().changed.connect(self._kick)

    @property
    def low(self) -> bool:
        return self.view.tall() < LOW

    @property
    def open(self) -> bool:
        return self.wanted_low if self.low else self.wanted

    def _kick(self, *_a):
        try:
            if not self._timer.isActive():
                self._timer.start()
        except RuntimeError:            # the window is closing
            pass

    def in_use(self) -> list:
        """(what is drawn, its words)"""
        ctx = self.view.scene().ctx
        net, types, unknown, guess, assumes, clash = ctx.net, set(), False, False, False, False
        maybe = any(m.isVisible() for m in self.view.scene().maybes)
        for key in ctx.items:
            n = net.nodes.get(key)
            if n is None:
                continue
            t = type_of(n, ctx.medical)
            if t:
                types.add(t)
            b = basis_in(net, n)
            unknown |= b == NOT_KNOWN
            guess |= b == GUESS
            assumes |= key not in net.evidence and standing(ctx.doc, key) == "assumes"
            clash |= ctx.disagree(n)
        for (p, c), a in net.arcs.items():
            if p not in ctx.items or c not in ctx.items:
                continue
            if a.maybe:
                continue
            b = basis_of(a)
            clash |= ctx.disagree(a)
            unknown |= b == NOT_KNOWN
            guess |= b == GUESS
        named = {t for _r, t in groups.frames} if (groups := self.view.scene().groups) is not None else set()
        rows = [("type", t) for t in TYPES if t in types and t not in named]       # (a frame says its type itself)
        if unknown:
            rows.append(("unknown", "Not known yet"))
        if guess:
            rows.append(("guess", "Guess"))
        if assumes:
            rows.append(("assumes", "If unknown causes are absent"))
        if clash:
            rows.append(("clash", "Studies disagree"))
        if maybe:
            rows.append(("maybe", "Maybe connected"))
        if ctx.trace:
            rows += [("up", "Relies on")] if ctx.trace[0] else []
            rows += [("down", "Leads to")] if ctx.trace[1] else []
        return rows

    def _flow(self, rows: list, width: float) -> tuple[list, int, int]:
        """The rows side by side along the bottom, in as many lines as it takes. -> places, width, height"""
        fm = QFontMetricsF(T.font(8.5))
        x, y, places, wide = 9.0, 6.0, [], 0.0
        for _kind, text in rows:
            w = 23 + fm.horizontalAdvance(text) + 14
            if places and x + w > width:
                x, y = 9.0, y + 21
            places.append((x, y, w))
            x += w
            wide = max(wide, x)
        return places, int(wide), int(y + 24)

    def refresh(self):
        rows = self.in_use()
        vp = self.view.viewport().geometry()
        new = rows != self.rows
        self.rows = rows
        width = min(1100, vp.width() - 90)                          # the button of the overview map has the right corner
        places, w, h = self._flow(rows, width)
        # room for what a selection adds, so that the drawing area does not change under a click
        full = [r for r in rows if r[0] not in ("up", "down")] + [("up", "Relies on"), ("down", "Leads to")]
        high = max(h, self._flow(full, width)[2])
        if not self.open:
            w, h, high = 46, 24, 24
        self._places = places
        tall = self.view.tall()
        fits = vp.width() > 420 and tall > 3 * high
        show = bool(rows) and fits
        self.view.set_strip(high + 10 if fits else 0)
        vp = self.view.viewport().geometry()
        if new or self.width() != w or self.height() != h:
            self.setFixedSize(max(1, w), h)
            self.update()
        self.move(vp.left() + 12, vp.top() + tall - h - 5)
        if show != self.isVisibleTo(self.view):
            self.setVisible(show)

    def mousePressEvent(self, ev):
        from .document import settings
        if self.low:
            self.wanted_low = not self.wanted_low
        else:
            self.wanted = not self.wanted
            settings().setValue("legend", "1" if self.wanted else "0")
        self.refresh()
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(T.qc(T.BORDER), 1))
        p.setBrush(T.qc(T.PANEL, 238))
        k = 2 if T.plain() else 7
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), k, k)
        p.setFont(T.font(8.5))
        if not self.open:
            p.setPen(T.qc(T.TEXT_2))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Key")
            return
        for i, (kind, text) in enumerate(self.rows):
            x, top, wide = self._places[i]
            r = QRectF(x, top, 17, 17)
            y = r.center().y()
            if kind == "type":
                paint_type(p, r, text)
            elif kind == "unknown":
                p.setFont(T.font(10.5, True))
                p.setPen(T.qc(T.MISSING))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, "!")
                p.setFont(T.font(8.5))
            elif kind == "guess":
                p.setFont(T.font(10.5, True))
                p.setPen(T.qc(T.TEXT_2))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, "≈")
                p.setFont(T.font(8.5))
            elif kind == "maybe":
                p.setPen(QPen(maybe_color(), 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
                p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            elif kind in ("assumes", "clash"):
                p.setFont(T.font(11, True))
                p.setPen(T.qc(T.TEXT_2 if kind == "assumes" else T.WARN))
                p.drawText(r.adjusted(0, 4 if kind == "assumes" else 0, 0, 0), Qt.AlignmentFlag.AlignCenter, "*" if kind == "assumes" else "≠")
                p.setFont(T.font(8.5))
            else:
                c = trace_color(kind)
                p.setPen(QPen(c, 2.6 if kind == "up" else 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
                p.drawLine(QPointF(r.left(), y), QPointF(r.right() - 5, y))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c)
                p.drawPolygon([QPointF(r.right(), y), QPointF(r.right() - 7, y - 4), QPointF(r.right() - 7, y + 4)])
            p.setPen(T.qc(T.TEXT))
            p.drawText(QRectF(x + 23, r.top(), wide - 23, 17), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


def maybe_color():
    """The wide pale band between two nodes that may be connected."""
    return T.mix(T.ARROW_REF, T.CANVAS, 0.55)


def trace_color(kind: str):
    """Dark for what a node relies on, light for what follows from it."""
    return T.qc(T.ACCENT_DARK) if kind == "up" else T.mix(T.ACCENT, T.CANVAS, 0.38)
