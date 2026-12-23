"""Three small graphs of a person-by-person test: calibration, regression, and how well the two kinds of people are told apart."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainterPath, QPen

from ..core import accuracy as A
from . import theme as T
from .charts import ChartWidget, _elide, pct

DOTS = 600          # the most people drawn as a mark of their own in the regression


class PersonChart(ChartWidget):
    HEAD, FOOT, SIDE = 78, 46, 44

    def __init__(self, parent=None):
        super().__init__(parent)
        self.test, self.title, self.name = None, "", ""
        self.setMinimumHeight(40)

    def set_test(self, net, t):
        self.test = t if t is not None and not t.problem and t.people else None
        self.title = self.name = ""
        if self.test is not None:
            node = net.nodes[t.nid]
            self.name = node.name if node.n == 2 else f"{node.name}: {A.shown_state(node, t.state)}"
            self.title = f"{self.name}, {t.name}"
        self.setMinimumHeight(360 if self.test is not None else 40)
        self.update()

    def sizeHint(self):
        return QSize(1000, 380 if self.test is not None else 40)

    # ------------------------------------------------------------ drawing
    def paint(self, p, r):
        t = self.test
        if t is None:
            return
        p.setFont(T.font(10, True))
        p.setPen(T.qc(T.TEXT))
        p.drawText(QRectF(r.left(), r.top(), r.width(), 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   _elide(QFontMetricsF(T.font(10, True)), f"{self.title}: {t.people:,} people", r.width()))
        gap = 26
        wide = (r.width() - 2 * gap) / 3
        side = max(60.0, min(wide - self.SIDE - 8, r.height() - self.HEAD - self.FOOT))
        s = t.line
        draw = [("Calibration", "Dots on the line: the chances are right", self._calibration),
                ("Regression", f"Slope {s.slope:.2f} ({s.slope_range[0]:.2f} to {s.slope_range[1]:.2f}), perfect is 1" if s else
                 "Too few people for a line", self._regression),
                ("Telling people apart", f"Ranks the right person higher {100 * t.ranking:.0f} times in 100" if t.ranking == t.ranking else "",
                 self._apart)]
        for k, (head, words, paint) in enumerate(draw):
            x = r.left() + k * (wide + gap)
            p.setFont(T.font(9, True))
            p.setPen(T.qc(T.TEXT))
            p.drawText(QRectF(x, r.top() + 26, wide, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, head)
            p.setFont(T.font(8.5))
            p.setPen(T.qc(T.TEXT_2))
            p.drawText(QRectF(x, r.top() + 44, wide, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       _elide(QFontMetricsF(T.font(8.5)), words, wide))
            box = QRectF(x + self.SIDE, r.top() + self.HEAD, side, side)
            paint(p, box)

    def _axes(self, p, b, across, up, rows=True):
        p.setFont(T.font(8))
        for k in range(6):
            v = k / 5
            x, y = b.left() + b.width() * v, b.bottom() - b.height() * v
            p.setPen(QPen(T.qc(T.GRID), 1))
            p.drawLine(QPointF(x, b.top()), QPointF(x, b.bottom()))
            if rows:
                p.drawLine(QPointF(b.left(), y), QPointF(b.right(), y))
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(QRectF(x - 20, b.bottom() + 3, 40, 14), Qt.AlignmentFlag.AlignCenter, f"{100 * v:.0f}%")
            if rows:
                p.drawText(QRectF(b.left() - 40, y - 7, 35, 14), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{100 * v:.0f}%")
        p.setPen(T.qc(T.TEXT_2))
        p.setFont(T.font(8.5))
        p.drawText(QRectF(b.left() - 30, b.bottom() + 20, b.width() + 60, 16), Qt.AlignmentFlag.AlignCenter, across)
        if up:
            p.save()
            p.translate(b.left() - 40, b.center().y())
            p.rotate(-90)
            p.drawText(QRectF(-b.height() / 2, -8, b.height(), 14), Qt.AlignmentFlag.AlignCenter, up)
            p.restore()

    def _diagonal(self, p, b):
        p.setPen(QPen(T.qc(T.TEXT_3), 1.4, Qt.PenStyle.DashLine))
        p.drawLine(b.bottomLeft(), b.topRight())

    @staticmethod
    def _at(b, x, y):
        return QPointF(b.left() + b.width() * float(x), b.bottom() - b.height() * float(y))

    def _calibration(self, p, b):
        self._axes(p, b, "The network says", "Really have it")
        self._diagonal(p, b)
        rows = self.test.counted
        most = max((x.people for x in rows), default=1)
        path = [self._at(b, x.said, x.real) for x in rows]
        p.setPen(QPen(T.qc(T.ACCENT), 1.6))
        for q, s in zip(path, path[1:]):
            p.drawLine(q, s)
        for x, q in zip(rows, path):
            p.setPen(QPen(T.qc(T.ACCENT), 1.4))
            p.drawLine(self._at(b, x.said, x.real_low), self._at(b, x.said, x.real_high))
            size = 3.5 + 4.0 * (x.people / most) ** 0.5
            p.setPen(QPen(T.qc(T.PANEL), 1.2))
            p.setBrush(T.qc(T.ACCENT))
            p.drawEllipse(q, size, size)
            p.setBrush(Qt.BrushStyle.NoBrush)
            self._hit.append((QRectF(q.x() - 9, q.y() - 9, 18, 18), 0,
                              f"{x.people:,} people were given {100 * x.low:.0f} to {100 * x.high:.0f}%, {pct(x.said)} on average\n"
                              f"{x.cases:,} of them have it: {pct(x.real)} (95% range {pct(x.real_low)} to {pct(x.real_high)})"))

    def _regression(self, p, b):
        self._axes(p, b, "The network says", "Really have it")
        self._diagonal(p, b)
        t = self.test
        # a mark per person: on top who has it, at the bottom who does not
        pick = np.random.default_rng(0).permutation(len(t.chance))[:DOTS]
        jitter = np.random.default_rng(1).random(len(pick)) * 0.045
        for y, color in ((1, T.TEXT), (0, T.TEXT_3)):
            c = QColor(T.qc(color))
            c.setAlpha(80)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            for k, j in zip(pick, jitter):
                if t.has[k] == y:
                    p.drawEllipse(self._at(b, t.chance[k], 1 - j if y else j), 1.7, 1.7)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if t.line is None:
            return
        lo, hi = max(0.001, float(t.chance.min())), min(0.999, float(t.chance.max()))
        x = np.linspace(lo, hi, 160)
        mid, low, high = t.line.at(x)
        band = QPainterPath(self._at(b, x[0], low[0]))
        for a, v in zip(x[1:], low[1:]):
            band.lineTo(self._at(b, a, v))
        for a, v in zip(x[::-1], high[::-1]):
            band.lineTo(self._at(b, a, v))
        band.closeSubpath()
        c = QColor(T.qc(T.ACCENT))
        c.setAlpha(45)
        p.fillPath(band, c)
        line = QPainterPath(self._at(b, x[0], mid[0]))
        for a, v in zip(x[1:], mid[1:]):
            line.lineTo(self._at(b, a, v))
        p.setPen(QPen(T.qc(T.ACCENT), 2.2))
        p.drawPath(line)
        self._hit.append((QRectF(b), 1, "The logistic regression of who really has it on what the network says, with its 95% range.\n"
                          "Flatter than the dashed line: the network is too sure of itself. Steeper: not sure enough.\n"
                          "Every mark at the top is a person who has it, every mark at the bottom one who does not."))

    def _apart(self, p, b):
        self._axes(p, b, "The network says", "", rows=False)
        t = self.test
        half = b.height() / 2
        n = 20
        at = np.minimum((t.chance * n).astype(int), n - 1)
        for has, color, top, words in ((1, T.ACCENT, b.top(), "Have it"), (0, T.TEXT_3, b.top() + half, "Do not have it")):
            m = t.has == has
            total = t.weight[m].sum()
            v = np.bincount(at[m], weights=t.weight[m], minlength=n) / max(total, 1e-12)
            tall = (half - 24) / max(v.max(), 1e-12)
            base = top + half - 4
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(color))
            for k in range(n):
                if v[k] > 0:
                    x = b.left() + b.width() * k / n
                    h = max(1.0, v[k] * tall)
                    p.drawRect(QRectF(x + 1, base - h, b.width() / n - 2, h))
                    self._hit.append((QRectF(x, top, b.width() / n, half), 2,
                                      f"{words}: {pct(float(v[k]))} of them were given {100 * k / n:.0f} to {100 * (k + 1) / n:.0f}%"))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(T.qc(T.BORDER), 1))
            p.drawLine(QPointF(b.left(), base), QPointF(b.right(), base))
            p.setPen(T.qc(T.TEXT))
            p.setFont(T.font(8.5, True))
            p.drawText(QRectF(b.left(), top, b.width() - 4, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"{words} ({int(m.sum()):,})")
