"""One box and only what it is connected to: what leads to it on the left, what it leads to on the right.

`around` works out what is shown; Board draws it; IsolateView adds the bar above and the page of the chosen connection below."""
from __future__ import annotations

import html
import math
import re
import time
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontMetricsF, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QMenu, QScrollArea, QVBoxLayout, QWidget

from ..core import definitions as D
from ..core import linknumbers as K
from ..core import medical as MD
from ..core import onepaper as OP
from ..core import rules as RU
from ..core.model import CHANCE, DEF_EFFECTS, Network
from . import signs as SG
from . import theme as T
from .charts import ChartWidget, _elide, num, pct
from .onepaper import arrow_number
from .widgets import button, clear_layout, hint, link, row

FIRST = 12                  # boxes on a side before "more"
CHECK = "Checked"           # the column in which your own judgment of an arrow is kept
VERDICTS = (("makes sense", "Makes sense"), ("not sure", "Not sure"), ("wrong", "Wrong"))
SAME = 0.03                 # a number within 3% of the paper's is the paper's


# ------------------------------------------------------------------ what is shown
@dataclass
class Number:
    """One arrow behind a line of the picture."""
    key: tuple
    group: str                  # "" or whom it is for ("if ..."), from a box that only serves the one it is named after
    text: str
    ratio: float | None
    missing: bool = False
    printed: str = ""           # what the paper says, when the calculation uses another number
    rules: list = field(default_factory=list)       # places of the rules that change it
    decides: list = field(default_factory=list)     # places of the rules that ask for it


@dataclass
class Link:
    other: str
    numbers: list
    used: bool = True

    @property
    def strength(self) -> float:
        return max((abs(math.log(n.ratio)) for n in self.numbers if n.ratio and n.ratio > 0), default=0.0)

    @property
    def raises(self) -> int:
        s = [math.log(n.ratio) for n in self.numbers if n.ratio and n.ratio > 0]
        return 0 if not s or max(s) > 0.01 and min(s) < -0.01 else 1 if max(s) > 0.01 else -1 if min(s) < -0.01 else 0

    @property
    def corrected(self) -> bool:
        return any(n.printed or n.rules for n in self.numbers)


def serves(net: Network, nid: str) -> tuple[str, str]:
    """("Stroke", "if smoking") for a box "Stroke (if smoking)" that leads to "Stroke" and nothing else; else (the box, "")."""
    n = net.nodes[nid]
    kids = [c for c in net.children(nid)]
    if len(kids) == 1:
        c = net.nodes[kids[0]]
        if n.name.startswith(c.name + " (") and n.name.endswith(")"):
            return c.id, n.name[len(c.name) + 2:-1]
    return nid, ""


def _first_number(text: str) -> float | None:
    """The ratio a line of text gives: "OR 2.1 ...", or the odds ratio of "11.6 with it, 5.1 without"."""
    m = re.match(r"\s*(\d+(?:\.\d+)?)%?\s+with\b[^,]*,\s*(\d+(?:\.\d+)?)%?\s+without", text or "")
    if m:
        a, b = float(m[1]) / 100, float(m[2]) / 100
        return a / (1 - a) / (b / (1 - b)) if 0 < a < 1 and 0 < b < 1 else None
    m = re.match(r"\s*(?:adjusted\s+)?(?:a?OR|a?RR|a?HR)\b[^0-9]{0,20}(\d+(?:\.\d+)?)", text or "", re.I)
    return float(m[1]) if m else None


def _printed(net: Network, a, effects, papers, words, own) -> str:
    """What the papers say, when the calculation uses another number; else ""."""
    used = [e["v"] for e in effects if e["v"]]
    said = papers or ([own] if own else [])
    if not used or not said or min(used + said) <= 0:
        return ""
    # "Number: female: OR 0.68" on an arrow whose ratio is that of the men: the same comparison, seen from the other side
    p = net.nodes[a.parent]
    if p.n == 2 and len(said) == 1:
        other = next((x.name for x in p.states if x.name != effects[0]["level"]), "")
        if re.search(rf"\bNumber: {re.escape(other)}:", a.description or ""):
            said = [1 / said[0]]
    far = lambda v, x: min(abs(math.log(v / x)), abs(math.log(v * x))) > SAME          # noqa: E731
    if len(said) == len(used):              # a number for each state
        other_number = any(far(v, x) for v, x in zip(sorted(used), sorted(said)))
    else:                                   # some states may have the numbers of other papers: that is no correction
        other_number = all(far(v, x) for v in used for x in said)
    if not other_number:
        return ""
    mine = "OR" if effects[0]["kind"] == "odds" else "RR"
    word = words[0] if papers and len(set(words)) == 1 else mine
    text = num(min(said)) if len(said) == 1 else f"{num(min(said))} to {num(max(said))}"
    return text if word == mine else f"{word} {text}"


def situation(net: Network, n: Number) -> tuple[list, list, list]:
    """(rules that hold with the findings as they are, rules that may still hold, the names of the boxes these wait for).
    The arrow is looked at for somebody who has what it starts from, whichever state that is."""
    rules = (net.nodes[n.key[1]].effects or {}).get("rules") or []
    known = {i: e.get("state") for i, e in net.evidence.items() if e.get("kind", "hard") in ("hard", "do") and e.get("state")}
    on, may, names = [], [], []
    for i in n.rules:
        when = {q: states for q, states in (rules[i].get("when") or {}).items() if q != n.key[0]}
        fits = [known[q] in states if q in known else None for q, states in when.items()]
        either = rules[i].get("any")
        if (any(f is True for f in fits) if either else all(f is True for f in fits)):
            on.append(i)
        elif either and any(f is None for f in fits) or not either and False not in fits:
            may.append(i)
            names += [net.nodes[q].name for q, f in zip(when, fits) if f is None and q in net.nodes]
    return on, may, list(dict.fromkeys(names))


def in_force(net: Network, n: Number) -> str:
    """The number the findings lead to, "" when it is the arrow's own or still depends on something."""
    on, may, _names = situation(net, n)
    if may or not on:
        return ""
    p, child = net.nodes[n.key[0]], net.nodes[n.key[1]]
    rules = child.effects["rules"]
    on = sorted(on, key=lambda i: (-D.rule_rank(rules[i]), i))
    if any(rules[i].get("times") or rules[i].get("any") for i in on):
        return ", ".join(dict.fromkeys(RU.value_text(net, child, rules[i]) for i in on))
    best = {}                               # {state: the closest rule}
    for i in on:
        for s in (rules[i].get("when") or {}).get(p.id) or [""]:
            best.setdefault(s, i)
    found = list(dict.fromkeys(best.values()))
    values = [x[0] for i in found for x in RU.ratios(net, child, rules[i])]
    if len(found) == 1 or child.n > 2:
        return " / ".join(RU.value_text(net, child, rules[i]) for i in found)
    word = RU.value_text(net, child, rules[found[0]]).split(" ")[0]
    return f"{word} {num(min(values))} to {num(max(values))}"


def _number(net: Network, key, group: str) -> Number:
    a = net.arcs[key]
    p, c = key
    text, missing = arrow_number(net, a)
    text = text.replace(" · depends", "")
    child = net.nodes[c]
    effects = OP.effect_of(net, p, c) if a.used else []
    ratio, printed = None, ""
    papers, words = [], []
    for s in a.sources:
        if s.used and (K.kind_of(s.measure) in ("odds", "risk") or re.search(r"\b[AR]?[ORH]R\b", s.measure or "")):
            try:
                papers.append(float(s.value))
                words.append("RR" if K.kind_of(s.measure) == "risk" else "OR")
            except ValueError:
                pass
    own = _first_number(a.label)
    if effects:
        ratio = max((e["v"] for e in effects if e["v"]), key=lambda v: abs(math.log(v)), default=None)
        printed = _printed(net, a, effects, papers, words, own)
    elif a.used and not missing and child.kind == CHANCE and text.startswith("in its table"):
        ratio = own or (papers[0] if papers else None)
        said = a.label.split(" · ")[0].strip() if a.label else ""
        text = said or (f"OR {num(papers[0])}" if papers and K.kind_of(a.sources[0].measure) == "odds" else f"RR {num(papers[0])}" if papers
                        else "follows from it")
    elif not a.used:
        said = a.label.split(" · ")[0].strip() if a.label else ""
        text = said or next((s.short() for s in a.sources if s.short()), "") or text
        ratio = own or (papers[0] if papers else None)
    fine = child.def_type == DEF_EFFECTS and a.used
    return Number(key, group, text, ratio, missing, printed, [i for i, _r in RU.of_arrow(net, p, c)] if fine else [],
                  [i for i, _r in RU.decides(net, p, c)] if fine else [])


def around(net: Network, nid: str, reference: bool = False) -> tuple[list, list]:
    """(what leads to the box, what it leads to), each a list of Link with the strongest first."""
    main, _g = serves(net, nid)
    up, down = {}, {}

    def put(side, other, key, group, used):
        side.setdefault((used, other), []).append(_number(net, key, group))
    mine = {nid}
    for (p, c), a in net.arcs.items():
        if a.maybe or c != nid or not (a.used or reference):
            continue
        whose, group = serves(net, p)
        if whose == nid and group:
            mine.add(p)
            for (q, x), b in net.arcs.items():
                if x == p and not b.maybe and (b.used or reference):
                    put(up, serves(net, q)[0], (q, x), group, b.used)
        else:
            put(up, whose, (p, c), "", a.used)
    for (p, c), a in net.arcs.items():
        if a.maybe or p != nid or c in mine or not (a.used or reference):
            continue
        whose, group = serves(net, c)
        put(down, whose if whose != nid else c, (p, c), group, a.used)
    out = []
    for side in (up, down):
        links = [Link(o, sorted(v, key=lambda n: n.group), used) for (used, o), v in side.items()
                 if used or (True, o) not in side]
        out.append(sorted(links, key=lambda x: (not x.used, -x.strength, net.nodes[x.other].name.lower())))
    return out[0], out[1]


def lines_of(net: Network, link: Link) -> list[tuple]:
    """[(whom for, the number, the paper's number when another is used)], equal numbers of two groups in one line."""
    seen = {}
    for n in link.numbers:
        seen.setdefault((n.text, n.printed), []).append(n.group)
    if len(seen) == 1:
        return [("", *next(iter(seen)))]
    return [(" / ".join(g for g in groups if g), text, printed) for (text, printed), groups in seen.items()]


def changed_by(net: Network, link: Link) -> list[str]:
    """The names of the boxes that can still change the number of this link, with the findings as they are."""
    return list(dict.fromkeys(name for n in link.numbers for name in situation(net, n)[2]))


def changes(net: Network, link: Link) -> list[str]:
    """The names of the boxes whose number this one changes."""
    out = []
    for n in link.numbers:
        rules = (net.nodes[n.key[1]].effects or {}).get("rules") or []
        for i in n.decides:
            out += [net.nodes[q].name for q in rules[i].get("of") or [] if q in net.nodes]
    return list(dict.fromkeys(out))


def verdict(net: Network, link: Link) -> str:
    said = [net.arcs[n.key].custom.get(CHECK, "") for n in link.numbers if n.key in net.arcs]
    for v, _w in reversed(VERDICTS):
        if v in said:
            return v if v != VERDICTS[0][0] or all(said) else ""
    return ""


def progress(net: Network) -> tuple[int, int, dict]:
    """(arrows checked, arrows in the calculation, {verdict: how many})."""
    count, total = {}, 0
    for a in net.arcs.values():
        if a.used and not a.maybe:
            total += 1
            v = a.custom.get(CHECK, "")
            if v:
                count[v] = count.get(v, 0) + 1
    return sum(count.values()), total, count


def outcome_state(net, n) -> int:
    return K.present_state(net, n.id) if n.n == 2 else 0


# ------------------------------------------------------------------ the picture
class Board(ChartWidget):
    act = Signal(object)            # what was clicked: ("go", node), ("link", side, place), ("state", i), ("more", side)
    menu = Signal(str, object)
    BOX, GAP, HEAD, FLAT = 34, 8, 40, 0.82

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc, self.nid = doc, None
        self.sides, self.shown, self.chosen, self.by_kind = ([], []), [FIRST, FIRST], None, False
        self._until = 0.0
        self.setMinimumHeight(300)

    def show_node(self, nid, reference=False):
        self.nid = nid
        self.sides = around(self.doc.net, nid, reference) if nid else ([], [])
        if self.by_kind:
            medical, net = MD.is_on(self.doc.net), self.doc.net
            order = {k: i for i, k in enumerate(SG.TYPES)}
            kind = lambda x: order.get(SG.type_of(net.nodes[x.other], medical), 99)          # noqa: E731
            self.sides = tuple(sorted(s, key=lambda x: (not x.used, kind(x))) for s in self.sides)
        self.title = self.doc.net.nodes[nid].name if nid else ""
        self.setMinimumHeight(int(self.tall()))
        self.update()

    def visible(self, side) -> list:
        return self.sides[side][:self.shown[side]]

    def row_height(self, x: Link) -> float:
        net = self.doc.net
        k = len(lines_of(net, x)) + bool(changed_by(net, x)) + any(in_force(net, n) for n in x.numbers) + bool(changes(net, x))
        return max(self.BOX, 8 + 16 * k)

    def side_height(self, side) -> float:
        rows = self.visible(side)
        return sum(self.row_height(x) + self.GAP for x in rows) + (28 if len(self.sides[side]) > FIRST else 0)

    def center_height(self) -> float:
        n = self.doc.net.nodes.get(self.nid)
        return 46 + 26 * min(n.n if n else 2, 10)

    def tall(self) -> float:
        return 16 + self.HEAD + max(self.side_height(0), self.side_height(1), self.center_height() + 20) + 34

    # ------------------------------------------------------------ drawing
    def paint(self, p, r):
        net, n = self.doc.net, self.doc.net.nodes.get(self.nid)
        if n is None:
            return
        box = min(240.0, r.width() * 0.21)
        mid = min(230.0, r.width() * 0.2)
        body = QRectF(r.left(), r.top() + self.HEAD, r.width(), r.height() - self.HEAD - 34)
        cy = body.top() + max(self.center_height() / 2 + 6, min(body.height() / 2, max(self.side_height(0), self.side_height(1)) / 2))
        center = QRectF(r.center().x() - mid / 2, cy - self.center_height() / 2, mid, self.center_height())
        p.setPen(T.qc(T.TEXT_2))
        p.setFont(T.font(9.5, True))
        for side, words in ((0, "Leads to it"), (1, "It leads to")):
            x = r.left() if side == 0 else r.right() - box
            total = len([1 for l in self.sides[side] if l.used])        # noqa: E741
            p.drawText(QRectF(x, r.top() + 8, box, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"{words} ({total})")
        places = []
        for side in (0, 1):
            y = cy - self.side_height(side) / 2
            y = max(body.top(), y)
            for k, x in enumerate(self.visible(side)):
                h = self.row_height(x)
                b = QRectF(r.left() if side == 0 else r.right() - box, y + (h - self.BOX) / 2, box, self.BOX)
                places.append((side, k, x, b))
                y += h + self.GAP
            if len(self.sides[side]) > FIRST:
                b = QRectF(r.left() if side == 0 else r.right() - box, y, box, 24)
                more = len(self.sides[side]) - self.shown[side]
                p.setFont(T.font(9))
                p.setPen(T.qc(T.ACCENT_DARK))
                p.drawText(b, Qt.AlignmentFlag.AlignCenter, f"{more} more" if more > 0 else "Fewer")
                self._hit.append((b, ("more", side), "Show all of them" if more > 0 else "Show only the first ones"))
        for part in (self._line, self._chip, self._neighbor):       # the numbers lie on the lines, the boxes on top
            for side, k, x, b in places:
                count = len(self.visible(side))
                part(p, side, k, x, b, center, (k + 1) / (count + 1))
        self._center(p, n, center)
        end = max([center.bottom()] + [b.bottom() for _s, _k, _x, b in places]) + (30 if any(len(s) > FIRST for s in self.sides) else 0)
        self._legend(p, QRectF(r.left(), end + 16, r.width(), 18))

    def _ends(self, side, b, center, share):
        """Where a line starts and ends, and the space in between that its number may take."""
        y = center.top() + 10 + (center.height() - 20) * share
        if side == 0:
            return QPointF(b.right(), b.center().y()), QPointF(center.left(), y)
        return QPointF(center.right(), y), QPointF(b.left(), b.center().y())

    def _color(self, x: Link):
        if not x.used:
            return T.qc(T.ARROW_REF)
        return T.qc(T.UP if x.raises > 0 else T.GOOD if x.raises < 0 else T.ARROW)

    def _line(self, p, side, k, x, b, center, share):
        a, z = self._ends(side, b, center, share)
        chosen = self.chosen == (side, k)
        wide = 1.2 + min(3.0, 1.5 * x.strength) + (1.2 if chosen else 0)
        c = self._color(x)
        if self.chosen is not None and not chosen:
            c.setAlpha(90)
        far = z.x() - a.x()
        # level beside the box, where its number stands; the bend is on the side of the middle
        path = QPainterPath(a)
        flat = far * self.FLAT
        if side == 0:
            q = QPointF(a.x() + flat, a.y())
            path.lineTo(q)
            path.cubicTo(QPointF(q.x() + far * 0.12, q.y()), QPointF(z.x() - far * 0.12, z.y()), QPointF(z.x() - 7, z.y()))
        else:
            q = QPointF(z.x() - flat, z.y())
            path.cubicTo(QPointF(a.x() + far * 0.12, a.y()), QPointF(q.x() - far * 0.12, q.y()), q)
            path.lineTo(QPointF(z.x() - 7, z.y()))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(c, wide, Qt.PenStyle.SolidLine if x.used else Qt.PenStyle.DashLine))
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        s = 4 + wide * 0.6
        p.drawPolygon(QPolygonF([z, QPointF(z.x() - 2 * s, z.y() - s), QPointF(z.x() - 2 * s, z.y() + s)]))
        p.setBrush(Qt.BrushStyle.NoBrush)

    def _chip(self, p, side, k, x, b, center, share):
        net = self.doc.net
        space = (center.left() - b.right() if side == 0 else b.left() - center.right()) * self.FLAT - 10
        f, small, fb = T.font(9), T.font(8), T.font(9, True)
        fix = T.qc(T.INTERVENE)
        rows = []
        for group, text, printed in lines_of(net, x):
            parts = [(group.removeprefix("if ") + "  ", small, T.qc(T.TEXT_2))] if group else []
            both = re.match(r"([\d.]+)%?\s+with\b[^,]*,\s*([\d.]+)%?\s+without", text)
            missing = any(n.missing for n in x.numbers if n.text == text)
            if both:
                parts.append((f"{both[1]}% vs {both[2]}%", fb if x.used else f, T.qc(T.TEXT if x.used else T.TEXT_2)))
            elif printed:
                unit, _, value = text.partition(" ")            # "OR 3.57 → 5.12", or "RR 4 → OR 6.13" in another measure
                parts += [(f"{printed} → ", small, fix), (text, fb, fix)] if " " in printed.replace(" to ", "") else \
                    [(f"{unit} {printed} → ", small, fix), (value, fb, fix)]
            else:
                parts.append((text, f if missing or not x.used else fb, T.qc(T.MISSING if missing else T.TEXT_2 if not x.used else T.TEXT)))
            rows.append(parts)
        by = changed_by(net, x)
        few = lambda verb, names: [(f"{verb} {', '.join(names)}", small, fix), (f"{verb} {len(names)} other{'s' * (len(names) > 1)}", small, fix)]   # noqa: E731
        either = {}                     # a row of names that does not fit says how many there are
        now = list(dict.fromkeys(v for v in (in_force(net, n) for n in x.numbers) if v))
        if now:
            rows.append([("now " + ", ".join(now), fb, fix)])
        if by:
            either[len(rows)] = few("changes with", by)
            rows.append([either[len(rows)][0]])
        also = changes(net, x)
        if also:
            either[len(rows)] = few("changes", also)
            rows.append([either[len(rows)][0]])
        long = lambda parts: sum(QFontMetricsF(ff).horizontalAdvance(t) for t, ff, _c in parts)         # noqa: E731
        for i, (_full, short) in either.items():
            if long(rows[i]) + 14 > space:
                rows[i] = [short]
        for i, parts in enumerate(rows):        # with little room "OR 5.82 → 2.95" is "5.82 → 2.95"
            if len(parts) > 1 and long(parts) + 14 > space and " → " in parts[-2][0]:
                t, ff, c = parts[-2]
                rows[i] = [*parts[:-2], (t.removeprefix("OR ").removeprefix("RR "), ff, c), parts[-1]]
            if len(rows[i]) > 1 and long(rows[i]) + 14 > space and " → " in rows[i][-2][0]:
                rows[i] = [(t.replace(" to ", "–"), ff, c) for t, ff, c in rows[i]]
        h = 16 * len(rows) + 3
        wide = max(map(long, rows)) + 14
        wide = min(max(40.0, space), wide)
        left = b.right() + 8 if side == 0 else b.left() - 14 - wide
        chip = QRectF(left, b.center().y() - h / 2, wide, h)
        chosen = self.chosen == (side, k)
        p.setPen(QPen(fix if x.corrected else T.qc(T.ACCENT) if chosen else T.qc(T.BORDER), 1.8 if chosen else 1))
        p.setBrush(T.qc(T.INTERVENE_SOFT if x.corrected else T.PANEL))
        p.drawRoundedRect(chip, 5, 5)
        p.setBrush(Qt.BrushStyle.NoBrush)
        y = chip.top() + 1.5
        for parts in rows:
            room, at = wide - 12, chip.left() + 7
            if len(parts) > 1 and long(parts) > room:           # the name of the group gives way, never the number
                t, ff, c = parts[0]
                left_over = room - long(parts[1:]) - 5
                parts = ([(_elide(QFontMetricsF(ff), t.strip(), left_over) + " ", ff, c)] if left_over > 16 else []) + parts[1:]
            for t, ff, c in parts:
                p.setFont(ff)
                p.setPen(c)
                fm = QFontMetricsF(ff)
                t = _elide(fm, t, max(8.0, room))
                p.drawText(QRectF(at, y, room + 4, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, t)
                step = fm.horizontalAdvance(t)
                at, room = at + step, room - step
            y += 16
        self._hit.append((chip, ("link", side, k), "Where this number comes from" + (", and what was corrected" if x.corrected else "")))

    def _neighbor(self, p, side, k, x, b, center, share):
        net, n = self.doc.net, self.doc.net.nodes[x.other]
        ev = net.evidence.get(n.id)
        p.setPen(QPen(T.qc(T.EVIDENCE if ev else T.BORDER_STRONG), 1.2))
        p.setBrush(T.qc(T.EVIDENCE_SOFT if ev else T.PANEL))
        p.drawRoundedRect(b, 5, 5)
        p.setBrush(Qt.BrushStyle.NoBrush)
        left = b.left() + 8
        kind = SG.type_of(n, MD.is_on(net))
        if kind:
            SG.paint_type(p, QRectF(left, b.center().y() - 9, 18, 18), kind)
            left += 24
        mark = {"makes sense": ("✓", T.GOOD), "not sure": ("?", T.WARN), "wrong": ("✕", T.BAD)}.get(verdict(net, x))
        right = b.right() - 8
        if mark:
            p.setFont(T.font(10, True))
            p.setPen(T.qc(mark[1]))
            p.drawText(QRectF(right - 12, b.top(), 14, b.height()), Qt.AlignmentFlag.AlignCenter, mark[0])
            right -= 16
        text = self._chance_text(n)
        f = T.font(9)
        p.setFont(f)
        p.setPen(T.qc(T.TEXT_2))
        w = QFontMetricsF(f).horizontalAdvance(text)
        p.drawText(QRectF(right - w - 2, b.top(), w + 2, b.height()), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text)
        p.setPen(T.qc(T.TEXT))
        self._two_lines(p, QRectF(left, b.top(), right - w - 8 - left, b.height()), n.name)
        self._hit.append((b, ("go", n.id), f"{n.name}: {text}\nClick to see what it is connected to"))

    @staticmethod
    def _two_lines(p, r, text, size=9.0, small=8.0, bold=False):
        f = T.font(size, bold)
        fm = QFontMetricsF(f)
        if fm.horizontalAdvance(text) > r.width():
            f = T.font(small, bold)
            fm = QFontMetricsF(f)
        p.setFont(f)
        if fm.horizontalAdvance(text) <= r.width():
            p.drawText(r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
            return
        words, first = text.split(" "), ""
        while words and fm.horizontalAdvance((first + " " + words[0]).strip()) <= r.width():
            first = (first + " " + words.pop(0)).strip()
        half = QRectF(r.left(), r.center().y() - 14, r.width(), 14)
        p.drawText(half, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, first or _elide(fm, text, r.width()))
        if first:
            p.drawText(half.translated(0, 13), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, _elide(fm, " ".join(words), r.width()))

    def _chance_text(self, n) -> str:
        m = self.doc.marginal(n.id)
        if m is None or len(m) != n.n or m[0] != m[0]:
            return "–"
        ev = self.doc.net.evidence.get(n.id)
        if ev and ev.get("kind") in ("hard", "do"):
            return ev.get("state", "")
        if n.n == 2:
            return pct(float(m[outcome_state(self.doc.net, n)]), short=True)
        k = int(m.argmax())
        return f"{n.states[k].label or n.states[k].name} {pct(float(m[k]), 0, short=True)}"

    def _center(self, p, n, c):
        net = self.doc.net
        p.setPen(QPen(T.qc(T.ACCENT), 2.2))
        p.setBrush(T.qc(T.PANEL))
        p.drawRoundedRect(c, 8, 8)
        p.setBrush(Qt.BrushStyle.NoBrush)
        left = c.left() + 12
        kind = SG.type_of(n, MD.is_on(net))
        if kind:
            SG.paint_type(p, QRectF(left, c.top() + 11, 20, 20), kind)
            left += 27
        p.setPen(T.qc(T.TEXT))
        self._two_lines(p, QRectF(left, c.top() + 7, c.right() - 10 - left, 28), n.name, 11, 9, True)
        m, ev = self.doc.marginal(n.id), net.evidence.get(n.id)
        f = T.font(9)
        fm = QFontMetricsF(f)
        states = n.states[:10]
        name = min(c.width() * 0.42, max((fm.horizontalAdvance(s.label or s.name) for s in states), default=30) + 8)
        y = c.top() + 40
        for i, s in enumerate(states):
            line = QRectF(c.left() + 12, y, c.width() - 24, 22)
            on = bool(ev and ev.get("state") == s.name)
            p.setFont(T.font(9, on))
            p.setPen(T.qc(T.EVIDENCE if on else T.TEXT))
            p.drawText(QRectF(line.left(), y, name, 22), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, _elide(fm, s.label or s.name, name))
            v = float(m[i]) if m is not None and i < len(m) and m[i] == m[i] else None
            track = QRectF(line.left() + name, y + 6, max(20.0, line.width() - name - 58), 10)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(T.TRACK))
            p.drawRoundedRect(track, 3, 3)
            if v:
                p.setBrush(T.qc(T.SET_BAR if on else T.BAR))
                p.drawRoundedRect(QRectF(track.left(), track.top(), max(2.0, track.width() * v), 10), 3, 3)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(T.qc(T.TEXT))
            p.setFont(T.font(9, True))
            p.drawText(QRectF(track.right() + 2, y, 56, 22), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       "–" if v is None else pct(v, short=True))
            self._hit.append((line, ("state", i), f"Set {n.name} to {s.label or s.name}" if not on else "Click to take it back"))
            y += 26

    def _legend(self, p, r):
        f = T.font(8.5)
        fm = QFontMetricsF(f)
        p.setFont(f)
        x = r.left()
        links = [x for s in (0, 1) for x in self.visible(s)]
        marks = [(T.UP, "raises", any(x.used and x.raises > 0 for x in links)), (T.GOOD, "lowers", any(x.used and x.raises < 0 for x in links)),
                 (T.ARROW, "both, or no ratio", any(x.used and not x.raises for x in links)),
                 (T.ARROW_REF, "for reference, not calculated with", any(not x.used for x in links))]
        for color, words, on in marks:
            if not on:
                continue
            p.setPen(QPen(T.qc(color), 2.6, Qt.PenStyle.DashLine if color == T.ARROW_REF else Qt.PenStyle.SolidLine))
            p.drawLine(QPointF(x, r.center().y()), QPointF(x + 20, r.center().y()))
            p.setPen(T.qc(T.TEXT_2))
            p.drawText(QRectF(x + 26, r.top(), 300, r.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, words)
            x += 26 + fm.horizontalAdvance(words) + 22
        if any(x.corrected for x in links):
            p.setPen(QPen(T.qc(T.INTERVENE), 1))
            p.setBrush(T.qc(T.INTERVENE_SOFT))
            p.drawRoundedRect(QRectF(x, r.top() + 2, 20, 14), 4, 4)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawText(QRectF(x + 26, r.top(), 400, r.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       "corrected, or changes with something else")

    def render_pixmap(self, scale: float = 2.0):
        """The picture ends where its content ends, however tall the window is."""
        from PySide6.QtGui import QPainter, QPixmap
        size = QRectF(0, 0, self.width(), self.tall() + 16)
        pm = QPixmap(int(size.width() * scale), int(size.height() * scale))
        pm.fill(T.qc(T.PANEL))
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(scale, scale)
        kept, chosen = self._hit, self.chosen
        self._hit, self.chosen = [], None
        self.paint(p, size.adjusted(12, 10, -12, -8))
        self._hit, self.chosen = kept, chosen
        p.end()
        return pm

    # ------------------------------------------------------------ the mouse
    def _what(self, pos):
        return next((what for rect, what, _tip in reversed(self._hit) if rect.contains(pos)), None)

    def mouseMoveEvent(self, ev):
        hit = next(((what, tip) for rect, what, tip in reversed(self._hit) if rect.contains(ev.position())), None)
        self.setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
        self.setToolTip(hit[1] if hit else "")

    def rest(self):
        """Take no click for as long as the second click of a double click can take."""
        self._until = time.monotonic() + QApplication.doubleClickInterval() / 1000

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and time.monotonic() >= self._until:
            what = self._what(ev.position())
            if what is not None:
                self.act.emit(what)

    def contextMenuEvent(self, ev):
        what = self._what(QPointF(ev.pos()))
        if what is not None and what[0] == "go":
            self.menu.emit(what[1], ev.globalPos())
        else:
            super().contextMenuEvent(ev)


# ------------------------------------------------------------------ the page of one connection
def _e(text) -> str:
    return html.escape(str(text or ""))


def paper_html(s) -> str:
    out = [f"<b>{_e(s.citation or s.label())}</b>"]
    if s.location:
        out.append(f"<span style='color:{T.TEXT_2}'>{_e(s.location)}</span>")
    if s.quote:
        out.append(f"“{_e(s.quote if len(s.quote) < 420 else s.quote[:420] + '…')}”")
    facts = [(k, v) for k, v in (("Number", s.short()), ("Measured in", s.population), ("Compared with", s.comparator), ("People", s.n),
                                 ("Kind of study", s.study_type), ("Adjusted for", s.adjustment), ("Not accounted for", s.not_mediated),
                                 ("Impact factor", s.impact_factor), ("Corrections", s.corrections)) if v]
    out.append(" &nbsp;·&nbsp; ".join(f"<span style='color:{T.TEXT_2}'>{k}:</span> {_e(v)}" for k, v in facts))
    return "<br>".join(x for x in out if x)


class LinkPage(QFrame):
    """Everything behind one line of the picture, and your own judgment of it."""
    judged = Signal(str)
    step = Signal(int)
    opened = Signal(object)

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.setObjectName("linkpage")
        self.setStyleSheet(f"#linkpage {{ background: {T.PANEL}; border-top: 1px solid {T.BORDER}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(6)
        self.head = QLabel()
        self.head.setTextFormat(Qt.TextFormat.RichText)
        self.verdicts = {}
        for v, words in VERDICTS:
            b = button(words, lambda v=v: self.judged.emit(v))
            b.setCheckable(True)
            self.verdicts[v] = b
        self.where = hint("")
        self.where.setWordWrap(False)
        self.l_back = link("‹ Previous", lambda: self.step.emit(-1))
        self.l_next = link("Next ›", lambda: self.step.emit(1))
        lay.addWidget(row(self.head, None, self.l_back, self.where, self.l_next, *self.verdicts.values()))
        self.body = QWidget()
        self.body.setObjectName("linkbody")
        self.body.setStyleSheet(f"#linkbody {{ background: {T.PANEL}; }}")
        self.parts = QVBoxLayout(self.body)
        self.parts.setContentsMargins(0, 0, 0, 0)
        self.parts.setSpacing(8)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(self.body)
        lay.addWidget(self.scroll, 1)

    def _text(self, text, color=None):
        lab = QLabel(text)
        lab.setTextFormat(Qt.TextFormat.RichText)
        lab.setWordWrap(True)
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if color:
            lab.setStyleSheet(f"border-left: 3px solid {color}; padding-left: 8px;")
        self.parts.addWidget(lab)
        return lab

    def _open(self, s):
        if s is not None and s.link().startswith(("https://", "http://")):
            self.parts.addWidget(row(link("Open the paper", lambda: QDesktopServices.openUrl(QUrl(s.link())), s.link()), None))

    def show_link(self, x: Link, nid: str, side: int, place: int, of: int):
        net = self.doc.net
        a, b = (x.other, nid) if side == 0 else (nid, x.other)
        self.head.setText(f"<span style='font-size:11pt'><b>{_e(net.nodes[a].name)} → {_e(net.nodes[b].name)}</b></span>")
        self.where.setText(f"{place + 1} of {of}")
        now = verdict(net, x)
        for v, w in self.verdicts.items():
            w.setChecked(v == now)
        clear_layout(self.parts)
        purple, told = T.INTERVENE, set()
        for n in x.numbers:
            arc, child = net.arcs[n.key], net.nodes[n.key[1]]
            who = f"<span style='color:{T.TEXT_2}'>{_e(n.group)}:</span> " if n.group else ""
            used = [s for s in arc.sources if s.used] or arc.sources[:1]
            first = f"{who}<b>{_e(n.text)}</b>" + ("" if x.used else " (kept for reference, not calculated with)")
            same = (n.text, tuple(s.uid for s in used), tuple(s.quote for s in used), n.printed, tuple(n.rules))
            if n.printed:
                first += f" <span style='color:{purple}'>is used; the paper gives <b>{_e(n.printed)}</b></span>"
            self._text(first)
            if n.printed:
                why = arc.description or "Other arrows into this box already carry a part of it."
                self._text(f"<span style='color:{purple}'><b>Corrected.</b></span> {_e(why)}", purple)
            on, may, _names = situation(net, n)         # what holds now comes first, what cannot hold now last
            for i in on + may + [i for i in n.rules if i not in on + may] + n.decides:
                r = child.effects["rules"][i]
                s = RU.source_of(net, child.id, r)
                words = RU.words(net, child, r, n.key[0] if i in n.rules else "")
                rng = RU.ratios(net, child, r)
                span = f" ({num(rng[0][1])} to {num(rng[0][2])})" if rng and rng[0][1] and rng[0][2] else ""
                self._text(f"<span style='color:{purple}'><b>{_e(words)}{span}</b></span><br>"
                           + (f"{_e(r.get('note'))}<br>" if r.get("note") else "")
                           + (f"<b>{_e(s.citation or s.label())}</b>" + (f", {_e(s.location)}" if s.location else "") if s is not None else
                              f"<span style='color:{T.MISSING}'>No paper is given for this.</span>"), purple)
                self._open(s)
            if same not in told:
                for s in used:
                    self._text(paper_html(s))
                    self._open(s)
                if not used:
                    self._text(f"<span style='color:{T.TEXT_2}'>" + _e(arc.description or "No paper is given for this arrow.") + "</span>")
                elif arc.description and not n.printed:
                    self._text(f"<span style='color:{T.TEXT_2}'>How it is combined: {_e(arc.description)}</span>")
            told.add(same)
        self.parts.addWidget(row(*[link("Edit this arrow" if len(x.numbers) == 1 else f"Edit the arrow{' ' + n.group if n.group else ''}",
                                        lambda k=n.key: self.opened.emit(k)) for n in x.numbers[:4]], None))
        self.parts.addStretch(1)
        self.scroll.verticalScrollBar().setValue(0)


class IsolateView(QWidget):
    """Takes the place of the canvas while one box is looked at."""
    left = Signal()                     # back to the whole network
    moved = Signal(str)                 # another box is in the middle
    arc_opened = Signal(object)

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.trail, self.reference = [], False
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.b_all = button("Show everything", self.left.emit, tip="Back to the whole network (Esc)")
        self.l_back = link("‹ Back", self.back, "The box before this one")
        self.order = QComboBox()
        self.order.addItem("Strongest first", False)
        self.order.addItem("By kind", True)
        self.order.activated.connect(self._ordered)
        self.l_ref = link("", self._reference)
        self.checked = hint("")
        self.checked.setWordWrap(False)
        self.b_copy = button("Copy picture", self.copy)
        self.b_save = button("Save picture…", self.save)
        bar = row(self.b_all, self.l_back, self.order, self.l_ref, None, self.checked, self.b_copy, self.b_save)
        bar.layout().setContentsMargins(12, 8, 12, 6)
        lay.addWidget(bar)
        self.board = Board(doc)
        self.board.act.connect(self._act)
        self.board.menu.connect(self._menu)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(self.board)
        lay.addWidget(self.scroll, 5)
        self.page = LinkPage(doc)
        self.page.judged.connect(self._judge)
        self.page.step.connect(self._step)
        self.page.opened.connect(self.arc_opened)
        self.page.hide()
        lay.addWidget(self.page, 3)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    @property
    def nid(self):
        return self.board.nid

    def show_node(self, nid: str, remember: bool = True):
        if nid not in self.doc.net.nodes:
            return
        if remember and self.nid and self.nid != nid:
            self.trail = [i for i in self.trail if i != nid][-30:] + [self.nid]
        new = nid != self.nid
        if new:
            self.board.chosen, self.board.shown = None, [FIRST, FIRST]
            self.page.hide()
            self.scroll.verticalScrollBar().setValue(0)
        self.board.show_node(nid, self.reference)
        self._bar()
        if new:
            if self.isVisible():
                self.board.repaint()        # the picture first: the Inspector takes longer
            self.moved.emit(nid)

    def refresh(self):
        """Something in the network changed."""
        net = self.doc.net
        self.trail = [i for i in self.trail if i in net.nodes]
        if self.nid is None:
            return
        if self.nid not in net.nodes:
            self.board.nid = None
            self.left.emit()
            return
        self.board.show_node(self.nid, self.reference)
        c = self.board.chosen
        if c is not None and c[1] >= len(self.board.sides[c[0]]):
            self.board.chosen = None
            self.page.hide()
        elif c is not None:
            self._page()
        self._bar()

    def _bar(self):
        net = self.doc.net
        self.l_back.setEnabled(bool(self.trail))
        done, total, count = progress(net)
        self.checked.setText(f"{done:,} of {total:,} arrows checked" + (f", {count['wrong']} wrong" if count.get("wrong") else "") if done else "")
        extra = sum(1 for (p, c), a in net.arcs.items() if self.nid in (p, c) and not a.used and not a.maybe)
        self.l_ref.setVisible(bool(extra))
        self.l_ref.setText(f"Hide the {extra} for reference" if self.reference else f"Also show {extra} for reference")

    def back(self):
        if self.trail:
            self.show_node(self.trail.pop(), remember=False)
            self._bar()

    def _ordered(self, _i):
        self.board.by_kind = self.order.currentData()
        self.board.chosen = None
        self.page.hide()
        self.board.show_node(self.nid, self.reference)

    def _reference(self):
        self.reference = not self.reference
        self.board.chosen = None
        self.page.hide()
        self.board.show_node(self.nid, self.reference)
        self._bar()

    def _act(self, what):
        if what[0] == "go":
            self.show_node(what[1])
        elif what[0] == "state":
            self.doc.toggle_evidence(self.nid, what[1])
        elif what[0] == "more":
            s = what[1]
            self.board.shown[s] = FIRST if self.board.shown[s] >= len(self.board.sides[s]) else len(self.board.sides[s])
            if self.board.chosen is not None and self.board.chosen[1] >= self.board.shown[self.board.chosen[0]]:
                self.board.chosen = None
                self.page.hide()
            self.board.show_node(self.nid, self.reference)
        elif what[0] == "link":
            if self.board.chosen == (what[1], what[2]):
                self.board.chosen = None
                self.page.hide()
            else:
                self.board.chosen = (what[1], what[2])
                self._page()
            self.board.update()

    def _page(self):
        side, k = self.board.chosen
        rows = self.board.sides[side]
        self.page.show_link(rows[k], self.nid, side, k + (len(self.board.sides[0]) if side else 0), sum(map(len, self.board.sides)))
        self.page.show()

    def _step(self, by: int):
        """The next connection of this box: first everything that leads to it, then what it leads to."""
        if self.board.chosen is None:
            return
        a, b = map(len, self.board.sides)
        at = (self.board.chosen[1] + (a if self.board.chosen[0] else 0) + by) % (a + b)
        side, k = (0, at) if at < a else (1, at - a)
        if k >= self.board.shown[side]:
            self.board.shown[side] = len(self.board.sides[side])
            self.board.show_node(self.nid, self.reference)
        self.board.chosen = (side, k)
        self._page()
        self.board.update()
        y = 16 + Board.HEAD + sum(self.board.row_height(x) + Board.GAP for x in self.board.sides[side][:k])
        self.scroll.ensureVisible(0, int(y), 0, 120)

    def _judge(self, v: str):
        if self.board.chosen is None:
            return
        side, k = self.board.chosen
        x, net = self.board.sides[side][k], self.doc.net
        new = "" if verdict(net, x) == v else v
        for n in x.numbers:
            custom = dict(net.arcs[n.key].custom)
            custom.pop(CHECK, None)
            if new:
                custom[CHECK] = new
            net.arcs[n.key].custom = custom
        self.doc.commit("Check an arrow", "info")
        self.refresh()

    def _menu(self, nid, pos):
        n = self.doc.net.nodes[nid]
        m = QMenu(self)
        ev = self.doc.net.evidence.get(nid)
        for i, s in enumerate(n.states[:12] if n.kind == CHANCE else []):
            a = m.addAction(f"{n.name}: {s.label or s.name}", lambda i=i: self.doc.toggle_evidence(nid, i))
            a.setCheckable(True)
            a.setChecked(bool(ev and ev.get("state") == s.name))
        m.addSeparator()
        m.addAction("Put it in the middle", lambda: self.show_node(nid))
        m.exec(pos)

    def copy(self):
        self.board.copy_image()

    def save(self):
        self.board.save_image("png")

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            if self.board.chosen is not None:
                self._act(("link", *self.board.chosen))
            else:
                self.left.emit()
            ev.accept()
        elif ev.key() == Qt.Key.Key_Backspace:
            self.back()
            ev.accept()
        else:
            super().keyPressEvent(ev)
