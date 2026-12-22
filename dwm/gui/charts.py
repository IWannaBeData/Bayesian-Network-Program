"""Small chart widgets drawn with QPainter (no charting library needed).

Every chart can be copied to the clipboard or saved as PNG / SVG from its right-click menu."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import QFileDialog, QMenu, QSizePolicy, QWidget

from . import theme as T


SMALL_STYLE = "one_in"       # how chances under 0.1% are written: "one_in" | "percent" | "scientific"


def set_small_style(style: str):
    global SMALL_STYLE
    SMALL_STYLE = style if style in ("one_in", "percent", "scientific") else "one_in"


def one_in(p: float) -> str:
    """A small chance as "1 in 250,000"."""
    n = 1.0 / p
    if n >= 1e12:
        return f"1 in {n:.2g}"
    k = 10 ** max(0, math.floor(math.log10(n)) - 2)        # three significant digits
    return f"1 in {int(round(n / k) * k):,}"


def small_chance(p: float, style: str | None = None) -> str:
    style = style or SMALL_STYLE
    if style == "scientific":
        return f"{p:.2e}"
    if style == "percent":
        return f"{p * 100:.2g}%" if p * 100 >= 1e-4 else f"{p * 100:.1e}%"
    return one_in(p)


DECIMALS = 1                 # the most decimals a percentage is written with (View > Decimals)


def set_decimals(n) -> None:
    global DECIMALS
    try:
        DECIMALS = max(0, min(6, int(n)))
    except (TypeError, ValueError):
        DECIMALS = 1


def settled_decimals(se, most: int) -> int:
    """How many decimals of a percentage a sampled answer has earned. A digit is shown once the answer is
    known to about half a unit of it (its standard error, as a percentage, is no more than a quarter of
    that unit), so a run reads 98%, then 98.8%, then 98.86% as it goes on: each further decimal takes
    about a hundred times the samples."""
    if se is None or se != se or se <= 0:
        return most
    d = math.floor(-math.log10(4.0 * se * 100.0))
    return max(0, min(most, d))


def pct(p, digits: int | None = None, short: bool = False, se=None) -> str:
    """A probability as a percentage. A chance under 0.1% is written out in full ("1 in 250,000",
    a small percentage or scientific notation, as chosen in the calculation settings) unless
    `short` asks for the narrow "<0.1%" that fits inside a node. `se` is the standard error of a
    sampled answer: digits it has not settled are left off."""
    if p is None or (isinstance(p, float) and math.isnan(p)):
        return "–"
    digits = DECIMALS if digits is None else max(digits, DECIMALS)
    digits = settled_decimals(se, digits)
    v = p * 100
    if v == 0:
        return "0%"
    floor_ = min(0.1, 10.0 ** -digits)          # the smallest chance the chosen decimals can show
    if 0 < v < floor_:
        return f"<{floor_:.{max(1, digits)}f}%" if short else small_chance(float(p))
    top = 100.0 - 10.0 ** -max(1, digits)
    if top < v < 100 and round(v, digits) >= 100:
        return f">{top:.{max(1, digits)}f}%"
    if top < v < 100 and digits <= 1:
        return f">{top:.1f}%"
    return f"{v:.{digits}f}%"


def tick_pct(t: float) -> str:
    """The label of a tick on a percentage axis: as short as the tick allows, whatever number of decimals
    is chosen for results ("50%", "2.5%")."""
    return ("%.3f" % (t * 100)).rstrip("0").rstrip(".") + "%"


def plain(x: float, sig: int = 2) -> str:
    """A small number written out without an exponent ("0.000024")."""
    if x != x:
        return "–"
    if x == 0:
        return "0"
    places = max(0, sig - 1 - int(math.floor(math.log10(abs(x)))))
    return f"{x:.{places}f}"


def points(x: float, sig: int = 3) -> str:
    """A difference between two percentages, in words: "1 point", "2.5 points"."""
    s = ("%.*g" % (sig, x)) if abs(x) >= 1e-4 or x == 0 else plain(x, 2)
    if "e" in s:
        s = f"{x:.0f}"
    return f"{s} point" + ("" if s == "1" else "s")


def sampled_note(r, nid: str, n) -> str:
    """One line on how well a sampled answer is known, e.g. "≈ sampled: yes is known to within ±4%"."""
    se = getattr(r, "se", {}).get(nid)
    m = r.marginals.get(nid)
    if se is None or m is None or len(se) != len(m) or not len(m):
        return "≈ sampled"
    p, e = float(m[0]), float(se[0])
    name = n.states[0].label or n.states[0].name
    if not p > 0 or e != e:
        return "≈ sampled"
    if e == 0:
        return f"≈ sampled ({r.samples:,} samples)"
    rel = e / p
    share = f"{rel * 100:.0f}%" if rel >= 0.095 else (f"{rel * 100:.1f}%" if rel >= 0.001 else "0.1%")
    return f"≈ sampled: {name} is known to within ±{share} of itself"


def num(x, sig: int = 3) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "–"
    if x == 0:
        return "0"
    a = abs(x)
    if a >= 1000 or a < 0.001:
        return f"{x:.{sig - 1}e}"
    return f"{x:.{sig}g}"


class ChartWidget(QWidget):
    """Base: painting goes through paint(p, rect) so it can target the screen, a PNG or an SVG."""
    clicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        self.title = ""
        self._hit = []          # (QRectF, index, tooltip)
        self.setMouseTracking(True)

    def paint(self, p: QPainter, r: QRectF):
        raise NotImplementedError

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(T.PANEL))
        self._hit = []
        self.paint(p, QRectF(self.rect()).adjusted(10, 8, -10, -8))
        p.end()

    def mouseMoveEvent(self, ev):
        for rect, idx, tip in self._hit:
            if rect.contains(ev.position()):
                self.setToolTip(tip)
                return
        self.setToolTip("")

    def mousePressEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        for rect, idx, tip in self._hit:
            if rect.contains(ev.position()):
                self.clicked.emit(idx)
                return

    def mouseDoubleClickEvent(self, ev):
        """The second press of a double-click is not a second click: it would take back what the first one did."""
        ev.accept()

    def contextMenuEvent(self, ev):
        m = QMenu(self)
        m.addAction("Copy picture", self.copy_image)
        m.addAction("Save picture as PNG…", lambda: self.save_image("png"))
        m.addAction("Save picture as SVG…", lambda: self.save_image("svg"))
        m.exec(ev.globalPos())

    def render_pixmap(self, scale: float = 2.0):
        from PySide6.QtGui import QPixmap
        pm = QPixmap(int(self.width() * scale), int(self.height() * scale))
        pm.fill(QColor(T.PANEL))
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(scale, scale)
        self.paint(p, QRectF(self.rect()).adjusted(10, 8, -10, -8))
        p.end()
        return pm

    def copy_image(self):
        QGuiApplication.clipboard().setPixmap(self.render_pixmap())

    def save_image(self, kind: str):
        path, _ = QFileDialog.getSaveFileName(self, "Save picture", f"chart.{kind}", f"{kind.upper()} (*.{kind})")
        if not path:
            return
        if kind == "svg":
            g = QSvgGenerator()
            g.setFileName(path)
            g.setSize(self.size())
            g.setViewBox(self.rect())
            p = QPainter(g)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            self.paint(p, QRectF(self.rect()).adjusted(10, 8, -10, -8))
            p.end()
        else:
            self.render_pixmap(3.0).save(path)


def _elide(fm: QFontMetricsF, text: str, width: float) -> str:
    return fm.elidedText(text, Qt.TextElideMode.ElideRight, width)


class DistributionChart(ChartWidget):
    """Horizontal bars for one node. Several series (scenarios) are drawn side by side."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.states: list[str] = []
        self.series: list[tuple[str, list[float], str]] = []    # (label, values, color)
        self.prior: list[float] | None = None
        self.band: tuple[list[float], list[float]] | None = None
        self.observed: int | None = None
        self.se: list[float] | None = None        # standard errors of a sampled answer: unsettled digits are left off
        self.quiet: set = set()                  # states drawn in the quiet color ("no", "absent")
        self.observed_color = T.EVIDENCE         # the inspector switches it for a value set by intervention
        self.setMinimumHeight(60)

    def set_data(self, states, series, prior=None, band=None, observed=None, title=""):
        self.states, self.series, self.prior, self.band, self.observed, self.title = (
            list(states), list(series), prior, band, observed, title)
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        rows = max(1, len(self.states))
        per = 8 + 13 * max(1, len(self.series))
        return QSize(260, int(rows * per + (26 if self.title else 6) + (20 if len(self.series) > 1 else 0)))

    def paint(self, p, r):
        f = T.font(8.5)
        p.setFont(f)
        fm = QFontMetricsF(f)
        y = r.top()
        if self.title:
            p.setFont(T.font(9, True))
            p.setPen(T.qc(T.TEXT))
            p.drawText(QRectF(r.left(), y, r.width(), 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       _elide(QFontMetricsF(T.font(9, True)), self.title, r.width()))
            y += 22
            p.setFont(f)
        if not self.states or not self.series:
            return
        legend_h = 18 if len(self.series) > 1 else 0
        label_w = min(r.width() * 0.34, max(fm.horizontalAdvance(s) for s in self.states) + 8)
        val_w = fm.horizontalAdvance("100.0%") + 6
        if len(self.series) == 1:          # room for a small chance written out ("1 in 250,000")
            shown = [v for v in self.series[0][1] if isinstance(v, (int, float)) and v == v]
            val_w = min(r.width() * 0.4, max([val_w] + [fm.horizontalAdvance(pct(v)) + 6 for v in shown]))
        x0 = r.left() + label_w
        w = max(10.0, r.width() - label_w - val_w)
        rows = len(self.states)
        avail = r.bottom() - y - legend_h
        row_h = max(12.0, min(34.0 + 10 * (len(self.series) - 1), avail / rows))
        ns = len(self.series)
        for i, s in enumerate(self.states):
            ry = y + i * row_h
            p.setPen(T.qc(self.observed_color if self.observed == i else T.TEXT))
            p.drawText(QRectF(r.left(), ry, label_w - 6, row_h), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       _elide(fm, s, label_w - 6))
            bh = min(13.0, (row_h - 5) / ns)
            top = ry + (row_h - bh * ns) / 2
            for k, (lab, vals, col) in enumerate(self.series):
                se = self.se[i] if (self.se is not None and ns == 1 and i < len(self.se) and self.observed != i) else None
                raw = v = vals[i] if i < len(vals) else 0.0      # not calculated shows as a dash, not as 0%
                v = 0.0 if v is None or (isinstance(v, float) and math.isnan(v)) else v
                br = QRectF(x0, top + k * bh + 0.5, w, bh - 1.5)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.qc(T.TRACK))
                p.drawRoundedRect(br, 2, 2)
                colr = T.qc(self.observed_color if (self.observed == i and ns == 1) else
                            T.BAR_CALM if (i in self.quiet and ns == 1) else col)
                p.setBrush(colr)
                if v > 0:
                    p.drawRoundedRect(QRectF(br.left(), br.top(), max(1.5, br.width() * v), br.height()), 2, 2)
                if ns == 1 and self.prior is not None and i < len(self.prior):
                    px = br.left() + br.width() * self.prior[i]
                    p.setPen(QPen(T.qc(T.TEXT_2), 1.2))
                    p.drawLine(QPointF(px, br.top() - 1.5), QPointF(px, br.bottom() + 1.5))
                if ns == 1 and self.band is not None:
                    lo, hi = self.band[0][i], self.band[1][i]
                    p.setPen(QPen(T.qc(T.TEXT), 1.3))
                    cy = br.center().y()
                    p.drawLine(QPointF(br.left() + br.width() * lo, cy), QPointF(br.left() + br.width() * hi, cy))
                    for xx in (lo, hi):
                        p.drawLine(QPointF(br.left() + br.width() * xx, cy - 3), QPointF(br.left() + br.width() * xx, cy + 3))
                tip = f"{s}: {pct(raw, 2, se=se)}" + (f"  ({lab})" if ns > 1 else "")
                if ns == 1 and self.prior is not None and i < len(self.prior):
                    tip += f"\nbefore evidence: {pct(self.prior[i], 2)}"
                if ns == 1 and self.band is not None:
                    tip += f"\n95% band: {pct(self.band[0][i])} to {pct(self.band[1][i])}"
                self._hit.append((QRectF(r.left(), ry, r.width(), row_h) if ns == 1 else br, i, tip))
                p.setPen(T.qc(T.TEXT_2))
                if ns == 1:
                    p.drawText(QRectF(x0 + w + 4, ry, val_w, row_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, pct(raw, se=se))
            if ns > 1:
                best = max((vals[i] if i < len(vals) and vals[i] is not None else 0.0) for _, vals, _ in self.series)
                p.setPen(T.qc(T.TEXT_3))
                p.drawText(QRectF(x0 + w + 4, ry, val_w, row_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, pct(best))
        if legend_h:
            lx = x0
            ly = r.bottom() - 13
            for lab, _, col in self.series:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.qc(col))
                p.drawRoundedRect(QRectF(lx, ly + 2, 9, 9), 2, 2)
                p.setPen(T.qc(T.TEXT_2))
                tw = fm.horizontalAdvance(lab)
                p.drawText(QPointF(lx + 13, ly + 10.5), lab)
                lx += tw + 28


class EffectBars(ChartWidget):
    """One bar per situation: how likely the outcome is without a cause and with it. The longest bar sets the scale,
    so that 1% against 3% is as easy to see as 20% against 60%; the numbers stand beside the bars."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[tuple[str, float]] = []         # (words, chance); the last one is the situation without the cause
        self.says = ""
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_rows(self, rows, says: str = ""):
        self.rows, self.says = list(rows), says
        self.setFixedHeight(self.sizeHint().height())
        self.setAccessibleName(says)
        self.update()

    def sizeHint(self):
        return QSize(260, 16 + 24 * max(1, len(self.rows)))

    def paint(self, p, r):
        f = T.font(9)
        p.setFont(f)
        fm = QFontMetricsF(f)
        if not self.rows:
            return
        top = max((v for _t, v in self.rows if v == v), default=0.0) or 1.0
        label_w = min(r.width() * 0.45, max(fm.horizontalAdvance(t) for t, _v in self.rows) + 12)
        val_w = max(fm.horizontalAdvance(pct(v)) for _t, v in self.rows) + 10
        w = max(20.0, r.width() - label_w - val_w)
        for i, (text, v) in enumerate(self.rows):
            y = r.top() + 24 * i
            p.setPen(T.qc(T.TEXT))
            p.drawText(QRectF(r.left(), y, label_w - 10, 24), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       _elide(fm, text, label_w - 10))
            length = 0.0 if v != v else max(2.0, w * min(1.0, v / top))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(T.BAR_CALM if i == len(self.rows) - 1 else T.BAR))
            if v == v:
                p.drawRoundedRect(QRectF(r.left() + label_w, y + 5, length, 14), 3, 3)
            p.setPen(T.qc(T.TEXT))
            p.drawText(QRectF(r.left() + label_w + length + 6, y, val_w, 24),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, pct(v) if v == v else "?")
            self._hit.append((QRectF(r.left(), y, r.width(), 24), i, self.says))


class StrengthMeter(QWidget):
    """Five small steps, filled as far as the influence is strong, and the word for it."""
    WORDS = ((0.02, "very weak"), (0.1, "weak"), (0.3, "moderate"), (0.6, "strong"), (math.inf, "very strong"))

    def __init__(self, value: float, sign: int, parent=None):
        super().__init__(parent)
        self.value, self.sign = value, sign
        self.step = next(i for i, (top, _w) in enumerate(self.WORDS) if value < top)
        self.word = self.WORDS[self.step][1]
        self.setFixedHeight(22)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = {1: T.UP, -1: T.DOWN, 0: T.ARROW_MIXED}[self.sign]
        for i in range(5):
            h = 6 + 2.4 * i
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(color if i <= self.step else T.BORDER))
            p.drawRoundedRect(QRectF(2 + 8 * i, 19 - h, 5.5, h), 1.5, 1.5)
        p.setFont(T.font(9))
        p.setPen(T.qc(T.TEXT))
        arrow = {1: "▲ raises it", -1: "▼ lowers it", 0: "depends on the others"}[self.sign]
        p.drawText(QRectF(50, 0, self.width() - 50, 22), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"{self.word.capitalize()}, {arrow}")


class PieChart(ChartWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.states, self.values = [], []
        self.setMinimumHeight(110)

    def set_data(self, states, values, title=""):
        self.states, self.values, self.title = list(states), list(values), title
        self.update()

    def sizeHint(self):
        return QSize(240, 150)

    def paint(self, p, r):
        paint_pie(p, r, self.states, self.values, self.title, hits=self._hit)


def paint_pie(p, r, states, values, title="", legend=True, hits=None, donut=0.55):
    f = T.font(8.5)
    fm = QFontMetricsF(f)
    y = r.top()
    if title:
        p.setFont(T.font(9, True))
        p.setPen(T.qc(T.TEXT))
        p.drawText(QRectF(r.left(), y, r.width(), 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        y += 22
    p.setFont(f)
    h = r.bottom() - y
    d = min(h, r.width() * (0.45 if legend else 1.0))
    pr = QRectF(r.left() + (0 if legend else (r.width() - d) / 2), y + (h - d) / 2, d, d)
    start = 90.0 * 16
    total = sum(v for v in values if v and not math.isnan(v)) or 1.0
    for i, v in enumerate(values):
        if not v or math.isnan(v):
            continue
        span = -v / total * 360.0 * 16
        p.setPen(QPen(T.qc(T.PANEL), 1.2))
        p.setBrush(T.qc(T.SERIES[i % len(T.SERIES)]))
        p.drawPie(pr, int(start), int(span))
        start += span
    if donut:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.qc(T.PANEL))
        c = pr.center()
        p.drawEllipse(c, d * donut / 2, d * donut / 2)
    if legend:
        lx = pr.right() + 14
        ly = y + max(0, (h - len(states) * 16) / 2)
        for i, s in enumerate(states):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(T.SERIES[i % len(T.SERIES)]))
            p.drawRoundedRect(QRectF(lx, ly + 3, 9, 9), 2, 2)
            p.setPen(T.qc(T.TEXT))
            txt = f"{_elide(fm, s, max(20, r.right() - lx - 62))}"
            p.drawText(QPointF(lx + 14, ly + 11.5), txt)
            p.setPen(T.qc(T.TEXT_2))
            p.drawText(QRectF(r.right() - 48, ly, 48, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, pct(values[i]))
            if hits is not None:
                hits.append((QRectF(lx, ly, r.right() - lx, 16), i, f"{s}: {pct(values[i], 2)}"))
            ly += 16


class TornadoChart(ChartWidget):
    """rows: (label, f_lo, f_hi, tooltip); base = current value of the target."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []
        self.base = 0.0
        self.selected = -1
        self.setMinimumHeight(120)

    def set_data(self, rows, base, title=""):
        self.rows, self.base, self.title, self.selected = list(rows), base, title, -1
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        return QSize(420, 40 + 22 * max(3, len(self.rows)))

    def paint(self, p, r):
        f = T.font(8.5)
        p.setFont(f)
        fm = QFontMetricsF(f)
        if not self.rows:
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "Nothing to show yet")
            return
        axis_h = 22
        # rows are sorted with the strongest first: when the panel is too low for all of them, the ones that
        # fit are drawn in full instead of all of them running over the axis
        rows = self.rows[:max(1, int((r.height() - axis_h - 10) // 14))]
        vals = [self.base] + [v for _, a, b, _ in rows for v in (a, b) if not math.isnan(v)]
        lo, hi = min(vals), max(vals)
        pad = max(0.005, (hi - lo) * 0.08)
        lo, hi = max(0.0, lo - pad), min(1.0, hi + pad)
        if hi - lo < 1e-9:
            hi = lo + 0.01
        label_w = min(r.width() * 0.46, max(fm.horizontalAdvance(lab) for lab, *_ in rows) + 10)
        x0, w = r.left() + label_w, r.width() - label_w - 8
        top = r.top() + 4
        row_h = max(14.0, min(24.0, (r.height() - axis_h - 10) / len(rows)))

        def X(v):
            return x0 + (v - lo) / (hi - lo) * w
        # grid
        ticks = _ticks(lo, hi, 5)
        for t in ticks:
            p.setPen(QPen(T.qc(T.GRID), 1))
            p.drawLine(QPointF(X(t), top), QPointF(X(t), top + row_h * len(rows)))
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(QRectF(X(t) - 30, top + row_h * len(rows) + 3, 60, 16), Qt.AlignmentFlag.AlignCenter, tick_pct(t))
        for i, (lab, a, b, tip) in enumerate(rows):
            ry = top + i * row_h
            if i == self.selected:
                p.fillRect(QRectF(r.left(), ry, r.width(), row_h), T.qc(T.ACCENT_SOFT))
            p.setPen(T.qc(T.TEXT))
            p.drawText(QRectF(r.left(), ry, label_w - 8, row_h), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       _elide(fm, lab, label_w - 8))
            p.setPen(Qt.PenStyle.NoPen)
            for v, col in ((a, T.BAD), (b, T.GOOD)):
                if math.isnan(v):
                    continue
                x1, x2 = sorted((X(self.base), X(v)))
                p.setBrush(T.qc(col, 215))
                p.drawRect(QRectF(x1, ry + 3.5, max(1.0, x2 - x1), row_h - 7))
            self._hit.append((QRectF(r.left(), ry, r.width(), row_h), i, tip))
        p.setPen(QPen(T.qc(T.TEXT), 1.2))
        p.drawLine(QPointF(X(self.base), top - 2), QPointF(X(self.base), top + row_h * len(rows) + 2))

    def mousePressEvent(self, ev):
        for rect, idx, tip in self._hit:
            if rect.contains(ev.position()):
                self.selected = idx
                self.update()
                self.clicked.emit(idx)
                return


def _ticks(lo, hi, n):
    span = hi - lo
    if span <= 0:
        return [lo]
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    step = min((1, 2, 2.5, 5, 10), key=lambda s: abs(s * mag - raw)) * mag
    t = math.ceil(lo / step) * step
    out = []
    while t <= hi + 1e-12:
        out.append(round(t, 10))
        t += step
    return out


class WaterfallChart(ChartWidget):
    """steps: list of (label, value). Shows how the target moved as findings were added."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.steps = []
        self.setMinimumHeight(120)

    def set_data(self, steps, title=""):
        self.steps, self.title = list(steps), title
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        return QSize(420, 44 + 22 * max(3, len(self.steps)))

    def paint(self, p, r):
        f = T.font(8.5)
        p.setFont(f)
        fm = QFontMetricsF(f)
        if not self.steps:
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "Enter some evidence to see its impact")
            return
        vals = [v for _, v in self.steps]
        lo, hi = max(0.0, min(vals) - 0.02), min(1.0, max(vals) + 0.02)
        if hi - lo < 0.05:
            mid = (hi + lo) / 2
            lo, hi = max(0.0, mid - 0.025), min(1.0, mid + 0.025)
        label_w = min(r.width() * 0.46, max(fm.horizontalAdvance(lab) for lab, _ in self.steps) + 10)
        val_w = 52
        fm_ = QFontMetricsF(p.font())
        val_w = max([val_w] + [fm_.horizontalAdvance(pct(v)) + 8 for _, v in self.steps if v == v])
        x0, w = r.left() + label_w, r.width() - label_w - val_w
        top = r.top() + 4
        row_h = max(14.0, min(24.0, (r.height() - 26) / len(self.steps)))

        def X(v):
            return x0 + (v - lo) / (hi - lo) * w
        for t in _ticks(lo, hi, 5):
            p.setPen(QPen(T.qc(T.GRID), 1))
            p.drawLine(QPointF(X(t), top), QPointF(X(t), top + row_h * len(self.steps)))
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(QRectF(X(t) - 30, top + row_h * len(self.steps) + 3, 60, 16), Qt.AlignmentFlag.AlignCenter, tick_pct(t))
        prev = None
        for i, (lab, v) in enumerate(self.steps):
            ry = top + i * row_h
            p.setPen(T.qc(T.TEXT))
            p.drawText(QRectF(r.left(), ry, label_w - 8, row_h), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       _elide(fm, lab, label_w - 8))
            p.setPen(Qt.PenStyle.NoPen)
            if prev is None:
                p.setBrush(T.qc(T.BAR_PRIOR))
                p.drawRect(QRectF(X(v) - 1.5, ry + 3, 3, row_h - 6))
            else:
                x1, x2 = sorted((X(prev), X(v)))
                p.setBrush(T.qc(T.GOOD if v >= prev else T.BAD, 215))
                p.drawRect(QRectF(x1, ry + 3.5, max(1.5, x2 - x1), row_h - 7))
                p.setPen(QPen(T.qc(T.TEXT_3), 1, Qt.PenStyle.DotLine))
                p.drawLine(QPointF(X(prev), ry - 3), QPointF(X(prev), ry + 3.5))
            p.setPen(T.qc(T.TEXT_2))
            p.drawText(QRectF(x0 + w + 6, ry, val_w, row_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, pct(v))
            tip = f"{lab}: {pct(v, 2)}" + ("" if prev is None else f"  ({'+' if v >= prev else ''}{(v - prev) * 100:.2f} points)")
            self._hit.append((QRectF(r.left(), ry, r.width(), row_h), i, tip))
            prev = v


class CurveChart(ChartWidget):
    """A line y = f(x) on [0, 1] x [0, 1] with a marker at the current point."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.xs, self.ys = [], []
        self.point = None
        self.xlabel = self.ylabel = ""
        self.band = None
        self.setMinimumHeight(140)

    def set_data(self, xs, ys, point=None, xlabel="", ylabel="", band=None, title=""):
        self.xs, self.ys, self.point, self.xlabel, self.ylabel, self.band, self.title = (
            list(xs), list(ys), point, xlabel, ylabel, band, title)
        self.update()

    def sizeHint(self):
        return QSize(300, 200)

    def paint(self, p, r):
        f = T.font(8.5)
        p.setFont(f)
        if not self.xs:
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "Select a row to see how the result\nchanges as that number changes")
            return
        top = r.top() + (20 if self.title else 4)
        if self.title:
            p.setFont(T.font(9, True))
            p.setPen(T.qc(T.TEXT))
            p.drawText(QRectF(r.left(), r.top(), r.width(), 18), Qt.AlignmentFlag.AlignLeft, self.title)
            p.setFont(f)
        plot = QRectF(r.left() + 42, top, r.width() - 52, r.bottom() - top - 34)
        ys = [y for y in self.ys if not math.isnan(y)]
        lo, hi = (min(ys), max(ys)) if ys else (0.0, 1.0)
        if self.point:
            lo, hi = min(lo, self.point[1]), max(hi, self.point[1])
        pad = max(0.01, (hi - lo) * 0.1)
        lo, hi = max(0.0, lo - pad), min(1.0, hi + pad)

        def P(x, y):
            return QPointF(plot.left() + x * plot.width(), plot.bottom() - (y - lo) / (hi - lo) * plot.height())
        for t in _ticks(lo, hi, 4):
            p.setPen(QPen(T.qc(T.GRID), 1))
            p.drawLine(P(0, t), P(1, t))
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(QRectF(r.left(), P(0, t).y() - 8, 38, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, tick_pct(t))
        for t in (0, 0.25, 0.5, 0.75, 1.0):
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(QRectF(P(t, lo).x() - 25, plot.bottom() + 3, 50, 14), Qt.AlignmentFlag.AlignCenter, f"{t:g}")
        if self.band:
            a, b = self.band
            p.fillRect(QRectF(P(a, hi), P(b, lo)), T.qc(T.ACCENT, 28))
        path = QPainterPath()
        started = False
        for x, y in zip(self.xs, self.ys):
            if math.isnan(y):
                started = False
                continue
            pt = P(x, y)
            if started:
                path.lineTo(pt)
            else:
                path.moveTo(pt)
                started = True
        p.setPen(QPen(T.qc(T.ACCENT), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        if self.point:
            p.setPen(QPen(T.qc(T.PANEL), 1.5))
            p.setBrush(T.qc(T.EVIDENCE))
            p.drawEllipse(P(*self.point), 4.5, 4.5)
        p.setPen(T.qc(T.TEXT_2))
        p.drawText(QRectF(plot.left(), plot.bottom() + 17, plot.width(), 15), Qt.AlignmentFlag.AlignCenter, self.xlabel)


class CalibrationChart(ChartWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.bins = []
        self.setMinimumHeight(160)

    def set_data(self, bins, title=""):
        self.bins, self.title = list(bins), title
        self.update()

    def sizeHint(self):
        return QSize(260, 220)

    def paint(self, p, r):
        f = T.font(8.5)
        p.setFont(f)
        top = r.top() + (20 if self.title else 4)
        if self.title:
            p.setFont(T.font(9, True))
            p.setPen(T.qc(T.TEXT))
            p.drawText(QRectF(r.left(), r.top(), r.width(), 18), Qt.AlignmentFlag.AlignLeft, self.title)
            p.setFont(f)
        side = min(r.width() - 52, r.bottom() - top - 34)
        plot = QRectF(r.left() + 42, top, side, side)

        def P(x, y):
            return QPointF(plot.left() + x * plot.width(), plot.bottom() - y * plot.height())
        for t in (0, 0.25, 0.5, 0.75, 1.0):
            p.setPen(QPen(T.qc(T.GRID), 1))
            p.drawLine(P(0, t), P(1, t))
            p.drawLine(P(t, 0), P(t, 1))
            p.setPen(T.qc(T.TEXT_3))
            p.drawText(QRectF(r.left(), P(0, t).y() - 8, 38, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, tick_pct(t))
            p.drawText(QRectF(P(t, 0).x() - 25, plot.bottom() + 3, 50, 14), Qt.AlignmentFlag.AlignCenter, tick_pct(t))
        p.setPen(QPen(T.qc(T.TEXT_3), 1, Qt.PenStyle.DashLine))
        p.drawLine(P(0, 0), P(1, 1))
        nmax = max((b["n"] for b in self.bins), default=1)
        pts = [P(b["predicted"], b["observed"]) for b in self.bins]
        p.setPen(QPen(T.qc(T.ACCENT), 1.6))
        for a, b in zip(pts[:-1], pts[1:]):
            p.drawLine(a, b)
        for b, pt in zip(self.bins, pts):
            rad = 2.5 + 4 * math.sqrt(b["n"] / nmax)
            p.setPen(QPen(T.qc(T.PANEL), 1.2))
            p.setBrush(T.qc(T.ACCENT))
            p.drawEllipse(pt, rad, rad)
            self._hit.append((QRectF(pt.x() - 7, pt.y() - 7, 14, 14), 0,
                              f"predicted {pct(b['predicted'])}, observed {pct(b['observed'])} ({b['n']} cases)"))
        p.setPen(T.qc(T.TEXT_2))
        p.drawText(QRectF(plot.left(), plot.bottom() + 17, plot.width(), 15), Qt.AlignmentFlag.AlignCenter,
                   "predicted probability → observed share")
