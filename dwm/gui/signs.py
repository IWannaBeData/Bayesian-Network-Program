"""Small signs with one meaning everywhere: what kind of evidence a node is, and what is not known or only guessed.
Every sign has a shape of its own, so nothing depends on seeing a color."""
from __future__ import annotations

from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QFontMetricsF, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QWidget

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
    "Not sorted": ("#7D8894", '<path d="M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4"/>'),
}
_BY_LOWER = {k.lower(): k for k in TYPES}
T._I.update({"type " + k: body for k, (_c, body) in TYPES.items()})

NOT_KNOWN, GUESS = "not known", "guess"
_pixmaps: dict = {}


def type_of(obj) -> str:
    """The evidence type of a node or a study as one of TYPES, or "" when it has none."""
    t = str(getattr(obj, "evidence_type", "") or "").strip()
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
    key = (name, c)
    if key not in _pixmaps:
        _pixmaps[key] = T.icon("type " + name, c, 48).pixmap(48, 48)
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


def standing(doc, nid: str) -> str:
    """"known", "guess" or "unknown": what the shown answer of a node rests on."""
    ask = getattr(doc, "standing", None)
    if ask is not None:
        return ask(nid) or "known"
    n = doc.net.nodes.get(nid)
    if n is None or nid in doc.net.evidence:
        return "known"
    return {NOT_KNOWN: "unknown", GUESS: "guess"}.get(basis_of(n), "known")


def paint_chip(p: QPainter, x: float, y: float, text: str, font, fm: QFontMetricsF, strong: bool) -> QRectF:
    """"? not known" is filled, "≈ guess" is only outlined."""
    r = QRectF(x, y, fm.horizontalAdvance(text) + 13, 16)
    p.setPen(QPen(T.qc(T.MISSING), 1.2, Qt.PenStyle.SolidLine if strong else Qt.PenStyle.DashLine))
    p.setBrush(T.qc(T.MISSING if strong else T.PANEL))
    p.drawRoundedRect(r, 4, 4)
    p.setFont(font)
    p.setPen(T.qc(T.PANEL if strong else T.MISSING))
    p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
    return r


def trace(net, nid: str) -> tuple[set, set]:
    """(arrows this node relies on, arrows that lead on from it), all the way. An arrow whose number is not known yet
    belongs to it as well; one that is for reference only does not."""
    into: dict[str, list] = {}
    out: dict[str, list] = {}
    for (p, c), a in net.arcs.items():
        if a.used or basis_of(a) == NOT_KNOWN:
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


class Legend(QWidget):
    """What the signs on the canvas mean. It lists only those in use, and a click folds it away."""

    def __init__(self, view):
        super().__init__(view)
        from .document import settings
        self.view = view
        self.open = str(settings().value("legend", "1")) != "0"
        self.rows: list = []
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to fold or unfold")
        self.setAccessibleName("Key to the signs")
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self.refresh)
        view.scene().changed.connect(self._kick)

    def _kick(self, *_a):
        try:
            if not self._timer.isActive():
                self._timer.start()
        except RuntimeError:            # the window is closing
            pass

    def in_use(self) -> list:
        """(what is drawn, its words)"""
        ctx = self.view.scene().ctx
        net, types, unknown, guess = ctx.net, set(), False, False
        for key in ctx.items:
            n = net.nodes.get(key)
            if n is None:
                continue
            t = type_of(n)
            if t:
                types.add(t)
            b = basis_of(n)
            unknown |= b == NOT_KNOWN
            guess |= b == GUESS
        for (p, c), a in net.arcs.items():
            b = basis_of(a) if p in ctx.items and c in ctx.items else ""
            unknown |= b == NOT_KNOWN
            guess |= b == GUESS
        rows = [("type", t) for t in TYPES if t in types]
        if unknown:
            rows.append(("unknown", "Not known yet"))
        if guess:
            rows.append(("guess", "Guess"))
        if ctx.trace:
            rows += [("up", "Relies on")] if ctx.trace[0] else []
            rows += [("down", "Leads to")] if ctx.trace[1] else []
        return rows

    def refresh(self):
        rows = self.in_use()
        vp = self.view.viewport().geometry()
        fm = QFontMetricsF(T.font(8.5))
        h = 24 if not self.open else 14 + 19 * len(rows)
        w = 46 if not self.open else 46 + max([fm.horizontalAdvance(t) for _k, t in rows] or [0])
        show = bool(rows) and vp.width() > 3 * w and vp.height() > h + 60
        if rows != self.rows or self.width() != int(w) or self.height() != h:
            self.rows = rows
            self.setFixedSize(int(w), h)
            self.update()
        self.move(vp.left() + 12, vp.bottom() - h - 12)
        if show != self.isVisibleTo(self.view):
            self.setVisible(show)

    def mousePressEvent(self, ev):
        from .document import settings
        self.open = not self.open
        settings().setValue("legend", "1" if self.open else "0")
        self.refresh()
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(T.qc(T.BORDER), 1))
        p.setBrush(T.qc(T.PANEL, 238))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 7, 7)
        p.setFont(T.font(8.5))
        if not self.open:
            p.setPen(T.qc(T.TEXT_2))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Key")
            return
        for i, (kind, text) in enumerate(self.rows):
            r = QRectF(9, 8 + 19 * i, 17, 17)
            y = r.center().y()
            if kind == "type":
                paint_type(p, r, text)
            elif kind == "unknown":
                p.setPen(QPen(T.qc(T.MISSING), 1.3, Qt.PenStyle.DashLine))
                p.setBrush(hatch(T.MISSING_SOFT))
                p.drawRoundedRect(r.adjusted(0.5, 1.5, -0.5, -1.5), 4, 4)
                p.setPen(T.qc(T.MISSING))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, "?")
            elif kind == "guess":
                p.setPen(QPen(T.qc(T.MISSING), 1.2, Qt.PenStyle.DashLine))
                p.setBrush(T.qc(T.PANEL))
                p.drawRoundedRect(r.adjusted(0.5, 1.5, -0.5, -1.5), 4, 4)
                p.setPen(T.qc(T.MISSING))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, "≈")
            else:
                c = trace_color(kind)
                p.setPen(QPen(c, 2.6 if kind == "up" else 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
                p.drawLine(QPointF(r.left(), y), QPointF(r.right() - 5, y))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c)
                p.drawPolygon([QPointF(r.right(), y), QPointF(r.right() - 7, y - 4), QPointF(r.right() - 7, y + 4)])
            p.setPen(T.qc(T.TEXT))
            p.drawText(QRectF(33, r.top(), self.width() - 34, 17), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


def trace_color(kind: str):
    """Dark for what a node relies on, light for what follows from it."""
    return T.qc(T.ACCENT_DARK) if kind == "up" else T.mix(T.ACCENT, T.CANVAS, 0.38)
