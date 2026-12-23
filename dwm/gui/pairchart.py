"""What goes together, as a picture: per pair of things, the share with the second one among people without and with the first."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QFontMetricsF, QPen, QPolygonF

from ..core import accuracy as A
from ..core import together as G
from . import theme as T
from .charts import ChartWidget, _elide, num, pct

FIRST = 40                  # pairs drawn
COLORS = {G.FITS: "GOOD", G.WEAK: "WARN", G.STRONG: "BAD", G.OPPOSITE: "BAD", G.UNSURE: "TEXT_3"}
WORDS = {G.FITS: "Fits", G.WEAK: "Network too weak", G.STRONG: "Network too strong", G.OPPOSITE: "The other way round", G.UNSURE: "Too few people to tell"}


def name_of(net, nid: str) -> str:
    """"Large waist", or "Body weight: obesity" for a node that is not about yes and no."""
    n = net.nodes[nid]
    return n.name if n.n == 2 and n.states[A.positive(n)].name.strip().lower() in ("yes", "true", "present") else f"{n.name}: {A.shown_state(n, A.positive(n))}"


class PairChart(ChartWidget):
    ROW, HEAD = 54, 66

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows, self.net, self.more = [], None, 0

    def set_pairs(self, net, title: str, pairs):
        self.net, self.title = net, title
        self.rows, self.more = list(pairs[:FIRST]), max(0, len(pairs) - FIRST)
        self.setMinimumHeight(self.tall())
        self.update()

    def tall(self) -> int:
        return 16 + self.HEAD + self.ROW * len(self.rows) + 26 + (18 if self.more else 0) if self.rows else 40

    def sizeHint(self):
        return QSize(760, self.tall())

    def paint(self, p, r):
        if not self.rows:
            return
        net, f, small, bold = self.net, T.font(9), T.font(8.5), T.font(9, True)
        fm, fs, vc = QFontMetricsF(f), QFontMetricsF(small), Qt.AlignmentFlag.AlignVCenter
        p.setFont(T.font(10, True))
        p.setPen(T.qc(T.TEXT))
        p.drawText(QRectF(r.left(), r.top(), r.width(), 20), Qt.AlignmentFlag.AlignLeft | vc, _elide(QFontMetricsF(T.font(10, True)), self.title, r.width()))
        # how to read it
        x, y = r.left() + 6, r.top() + 34
        p.setFont(small)
        for color, words in ((T.TEXT, "Real people"), (T.ACCENT, "The network")):
            self._bar(p, x, x + 34, y, color, color == T.ACCENT)
            p.setPen(T.qc(T.TEXT_2))
            p.drawText(QPointF(x + 46, y + 4), words)
            x += 46 + fs.horizontalAdvance(words) + 26
        words = "open: without the first thing, filled: with it. The longer the line, the more they go together."
        p.drawText(QRectF(x, y - 9, r.right() - x, 18), Qt.AlignmentFlag.AlignLeft | vc, _elide(fs, words, r.right() - x))
        label = min(300.0, r.width() * 0.32)
        verdict = min(170.0, r.width() * 0.19)
        left, right = r.left() + label + 22, r.right() - verdict - 52
        wide = max(40.0, right - left)
        top, bottom = r.top() + self.HEAD, r.top() + self.HEAD + self.ROW * len(self.rows)
        for k in range(6):
            gx = left + wide * k / 5
            p.setPen(QPen(T.qc(T.GRID), 1))
            p.drawLine(QPointF(gx, top), QPointF(gx, bottom))
            p.setPen(T.qc(T.TEXT_3))
            for ty in (top - 17, bottom + 3):
                p.drawText(QRectF(gx - 30, ty, 60, 16), Qt.AlignmentFlag.AlignCenter, f"{20 * k}%")
        at = lambda v: left + wide * v          # noqa: E731
        y = top
        for x in self.rows:
            a, b = name_of(net, x.a), name_of(net, x.b)
            p.setPen(QPen(T.qc(T.GRID), 1))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            for k, (words, ff, c) in enumerate(((a, f, T.TEXT_2), ("and " + b, bold, T.TEXT))):
                p.setFont(ff)
                p.setPen(T.qc(c))
                p.drawText(QRectF(r.left(), y + 9 + 18 * k, label, 18), Qt.AlignmentFlag.AlignLeft | vc, _elide(QFontMetricsF(ff), words, label))
            p.setFont(f)
            for k, (lo, hi, c) in enumerate(((x.real_without, x.real_with, T.TEXT), (x.net_without, x.net_with, T.ACCENT))):
                mid = y + 18 + 19 * k
                self._bar(p, at(lo), at(hi), mid, c, k == 1)
                p.setPen(T.qc(c))
                p.drawText(QRectF(max(at(lo), at(hi)) + 9, mid - 9, 60, 18), Qt.AlignmentFlag.AlignLeft | vc, pct(hi, short=True))
            place = r.right() - verdict
            v = x.verdict
            p.setFont(bold)
            p.setPen(T.qc(getattr(T, COLORS[v])))
            p.drawText(QRectF(place, y + 9, verdict, 18), Qt.AlignmentFlag.AlignLeft | vc, _elide(QFontMetricsF(bold), WORDS[v], verdict))
            p.setFont(small)
            p.setPen(T.qc(T.TEXT_2))
            note = "One is part of the other" if x.nested else "Arrow between them" if x.linked else "No arrow between them"
            p.drawText(QRectF(place, y + 27, verdict, 18), Qt.AlignmentFlag.AlignLeft | vc, _elide(fs, note, verdict))
            who = G.among_words(net, x)
            tip = [f"{a} and {b}" + (f"\nAmong people with {who}" if who else ""),
                   f"Of 100 people with the first, {self._of100(x.real_with)} really have the second; the network says {self._of100(x.net_with)}",
                   f"Of 100 people without the first, {self._of100(x.real_without)} really have the second; the network says {self._of100(x.net_without)}",
                   f"Odds ratio: really {num(x.ratio)} ({num(x.low)} to {num(x.high)}), network {num(x.net_ratio)}",
                   f"{x.people:,} people" + (f", {x.sets} data sets, {x.agree} of them say the same" if x.sets > 1 else "")]
            self._hit.append((QRectF(r.left(), y, r.width(), self.ROW), 0, "\n".join(tip)))
            y += self.ROW
        if self.more:
            p.setFont(small)
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(QRectF(r.left(), bottom + 20, r.width(), 18), Qt.AlignmentFlag.AlignLeft | vc,
                       f"{self.more:,} more pairs with smaller differences are in the saved results")

    @staticmethod
    def _of100(v: float) -> str:
        return f"{100 * v:.0f}" if 0.095 <= v <= 0.905 else f"{100 * v:.1f}"

    def _bar(self, p, lo, hi, y, color, diamond):
        c = T.qc(color)
        p.setPen(QPen(c, 2.4))
        p.drawLine(QPointF(lo, y), QPointF(hi, y))
        for x, fill in ((lo, T.PANEL), (hi, color)):
            p.setPen(QPen(c, 1.6))
            p.setBrush(T.qc(fill))
            if diamond:
                p.drawPolygon(QPolygonF([QPointF(x, y - 5.5), QPointF(x + 5.5, y), QPointF(x, y + 5.5), QPointF(x - 5.5, y)]))
            else:
                p.drawEllipse(QPointF(x, y), 4.4, 4.4)
        p.setBrush(Qt.BrushStyle.NoBrush)
