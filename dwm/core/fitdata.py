"""Data points a person types beside an equation, and the line fitted through them.

The points belong to a node and one of its parents (node.graph_data[parent id]) and never enter the calculation by
themselves. A point has x, y and, if it has an error bar, the bar's low and high end:

  {"points": [{"x": 142.0, "y": 6.6, "lo": 6.1, "hi": 7.1}, ...], "bars": "95" | "se", "line": "straight" | "s"}

y, lo and hi are chances from 0 to 1 for a node with two states, else the node's own number. "bars" says what an error
bar shows: a 95% interval, or one standard error each way. "from": "equation" marks a point that was read off an
equation and not measured.

A straight line is fitted by least squares, an S-curve (logistic) by maximum likelihood. With an error bar on every
point, each point counts as much as its bar allows (1 / standard error squared). Points that scatter more than their
bars allow widen the interval of the fit."""
from __future__ import annotations

import math
import re

import numpy as np

Z = 1.959963984540054
MAX_POINTS = 20000
KEYS = ("x", "y", "lo", "hi")


# ------------------------------------------------------------------ reading what was typed

_NUMBER = r"[-+]?(?:\d+(?:[.,]\d+)*|[.,]\d+)(?:[eE][-+]?\d+)?\s*%?"


def _plain(text) -> str:
    return str(text if text is not None else "").replace("\u2212", "-").replace("\u00a0", " ").replace("+-", "±") \
        .replace("+/-", "±").replace("·", ".").strip()


def number(text) -> tuple[float, bool] | None:
    """A cell that holds one number and nothing else -> (number, was it written with %). '28%' -> (0.28, True)."""
    t = _plain(text)
    if not re.fullmatch(_NUMBER, t):
        return None
    pct = t.endswith("%")
    t = t.rstrip("%").strip()
    if "," in t:
        if "." in t:
            t = t.replace(",", "") if t.rfind(".") > t.rfind(",") else t.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"[-+]?[1-9]\d{0,2}(,\d{3})+", t):
            t = t.replace(",", "")          # 1,234 is twelve hundred and thirty-four
        else:
            t = t.replace(",", ".")         # 1,37 as written in much of Europe
    try:
        v = float(t)
    except ValueError:
        return None
    if not math.isfinite(v):
        return None
    return (v / 100, True) if pct else (v, False)


def cell(text, chance: bool, percent: bool = False) -> float | None:
    """One typed number. chance: it must be a chance; 28 and 28% both mean 0.28. percent: every number in this block is
    a percentage, also those below 1."""
    got = number(text)
    if got is None:
        return None
    v, pct = got
    if chance:
        if not pct and (percent or v > 1):
            v /= 100
        return v if 0 <= v <= 1 else None
    return v


def with_bar(text, chance: bool) -> tuple[float, float, float] | None:
    """'6.6 (6.1-7.1)' or '6.6 ± 0.5' -> (value, low, high)."""
    t = _plain(text)
    m = re.fullmatch(rf"({_NUMBER})\s*±\s*({_NUMBER})", t)
    if m:
        got = [number(g) for g in m.groups()]
        if None in got or got[1][0] < 0:
            return None
        (v, vp), (e, ep) = got
        if chance:
            scale = 100 if not vp and v > 1 else 1
            v /= scale
            e /= 1 if ep else 100 if vp else scale
        return ends(v, e, chance)
    m = re.fullmatch(rf"({_NUMBER})\s*[\(\[]\s*(?:95\s*%\s*CI[:,]?\s*)?({_NUMBER})\s*(?:-|–|to|;|,\s)\s*({_NUMBER})\s*[\)\]]", t)
    if not m:
        return None
    got = [number(g) for g in m.groups()]
    if None in got:
        return None
    if chance:
        big = any(not p and v > 1 for v, p in got)
        vals = [v if p or not big else v / 100 for v, p in got]
        if not all(0 <= v <= 1 for v in vals):
            return None
    else:
        vals = [v for v, _p in got]
    return tuple(vals) if vals[1] <= vals[0] <= vals[2] else None


def spread_of(text, chance: bool, y: float | None) -> float | None:
    """'±0.5' -> 0.5 (for a chance: ±5% and ±0.05 are the same, ±5 is five points)."""
    t = _plain(text)
    if not t.startswith("±"):
        return None
    got = number(t[1:])
    if got is None or got[0] < 0:
        return None
    v, pct = got
    return v / 100 if chance and not pct and v > 1 else v


def ends(y: float, e: float, chance: bool) -> tuple[float, float, float] | None:
    if chance and not 0 <= y <= 1:
        return None
    lo, hi = y - e, y + e
    return (y, max(0.0, lo), min(1.0, hi)) if chance else (y, lo, hi)


def read_block(text: str, first: int, chance: bool, names: dict | None = None) -> dict:
    """What was pasted from a spreadsheet, a table or a text file, starting in column `first` (0 = x ... 3 = high).

    -> {"rows": [{column: value or None}], "bad": cells that could not be read, "header": was a first line left out,
        "pm": was a third column read as ±, "bars": what its heading says it is ("95", "se" or ""), "sd": it says standard
    deviation}. names: {state name in small letters: its number} for the x column."""
    lines = [ln for ln in str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and not lines[-1].strip():
        lines.pop()
    lines = lines[:MAX_POINTS + 1]
    if any("\t" in ln for ln in lines):
        split = lambda ln: ln.split("\t")                                       # noqa: E731
    elif any(";" in ln for ln in lines):
        split = lambda ln: ln.split(";")                                        # noqa: E731
    elif first == 0 and lines and all("," in ln for ln in lines if ln.strip()) and (
            len({ln.count(",") for ln in lines if ln.strip()}) == 1):
        split = lambda ln: ln.split(",")                                        # noqa: E731
    else:
        def split(ln):
            parts = ln.split()
            return parts if len(parts) > 1 and all(number(q) for q in parts) else [ln]
    grid = [[c.strip() for c in split(ln)] for ln in lines]
    names = names or {}

    def x_of(c):
        if c.lower() in names:
            return names[c.lower()]
        return cell(c, False)

    def readable(c):
        return number(c) is not None or with_bar(c, chance) is not None or c.lower() in names or _plain(c).startswith("±")
    header = bool(len(grid) > 1 and any(grid[0]) and not any(readable(c) for c in grid[0] if c))
    third = grid[0][2].lower() if header and first == 0 and len(grid[0]) == 3 else ""
    if header:
        grid = grid[1:]
    wide = max((len(r) for r in grid), default=0)
    pm = first == 0 and wide == 3
    percent = False
    if chance:                      # one column is one unit: 0.5, 1, 2, 12 are all percentages because 12 is
        got = [number(c) for r in grid for j, c in enumerate(r[:4 - first]) if first + j >= 1]
        percent = any(g is not None and not g[1] and g[0] > 1 for g in got)
    rows, bad = [], 0
    for r in grid:
        out = {}
        for j, c in enumerate(r[:4 - first]):
            k = first + j
            if not c:
                out[KEYS[k]] = None
                continue
            if k == 0:
                v = x_of(c)
            elif k == 1 and number(c) is None and with_bar(c, chance) is not None:
                v, out["lo"], out["hi"] = with_bar(c, chance)
            elif k == 2 and pm:
                g = number(_plain(c).lstrip("±"))
                v = None
                y = out.get("y")
                if g is not None and g[0] >= 0 and y is not None:
                    e = g[0] / 100 if percent and not g[1] else g[0]
                    _y, v, out["hi"] = ends(y, e, chance)
            elif k >= 2 and spread_of(c, chance, None) is not None and out.get("y") is not None:
                _y, out["lo"], out["hi"] = ends(out["y"], spread_of(c, chance, None), chance)
                continue
            else:
                v = cell(c, chance, percent)
            if v is None:
                bad += 1
            out[KEYS[k]] = v
        rows.append(out)
    return {"rows": rows, "bad": bad, "header": header, "pm": pm,
            "bars": "se" if re.search(r"\b(se|sem|s\.e\.m?|standard error|std\.? err)", third) else
                    "95" if re.search(r"\b(ci|95|interval)", third) else "",
            "sd": bool(re.search(r"\b(sd|s\.d\.|standard deviation|std\.? dev|stdev)", third))}


# ------------------------------------------------------------------ what is kept on the node

def stored(n, pid: str) -> dict:
    """The points of one parent as kept on the node, always complete and safe to use."""
    d = (getattr(n, "graph_data", None) or {}).get(pid)
    d = d if isinstance(d, dict) else {}
    pts = []
    for p in (d.get("points") if isinstance(d.get("points"), list) else [])[:MAX_POINTS]:
        if not isinstance(p, dict):
            continue
        q = {}
        for k in KEYS:
            v = p.get(k)
            ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            q[k] = float(v) if ok else None
        if p.get("from") == "equation":
            q["from"] = "equation"
        pts.append(q)
    return {"points": tidy(pts), "bars": "se" if d.get("bars") == "se" else "95",
            "line": d.get("line") if d.get("line") in ("straight", "s") else ""}


def store(n, pid: str, data: dict) -> None:
    """Keep the points on the node: a new dict each time, never a change inside the old one."""
    old = dict(getattr(n, "graph_data", None) or {})
    pts = [{k: v for k, v in p.items() if v is not None} for p in tidy(data["points"])]
    if pts or data.get("line") or data.get("bars") == "se":
        old[pid] = {"points": pts, "bars": data.get("bars", "95"), "line": data.get("line", "")}
    else:
        old.pop(pid, None)
    n.graph_data = old


def empty(p: dict) -> bool:
    return all(p.get(k) is None for k in KEYS)


def tidy(points: list) -> list:
    """Without the empty rows at the end."""
    out = list(points)
    while out and empty(out[-1]):
        out.pop()
    return out


def trouble(p: dict, chance: bool) -> str:
    """Why a point or its error bar cannot be used; "" when it can."""
    if empty(p):
        return ""
    if p.get("x") is None or p.get("y") is None:
        return "needs both an X and a Y"
    if chance and not 0 <= p["y"] <= 1:
        return "a chance lies between 0% and 100%"
    lo, hi = p.get("lo"), p.get("hi")
    if lo is None and hi is None:
        return ""
    if lo is None or hi is None:
        return "its error bar needs both ends"
    if not lo <= p["y"] <= hi:
        return "its error bar does not hold its Y"
    if hi <= lo:
        return "its error bar has no length"
    if chance and not (lo >= 0 and hi <= 1):
        return "a chance lies between 0% and 100%"
    if chance and lo == 0 and hi == 1:
        return "its error bar covers everything"
    return ""


def drawable(p: dict, chance: bool) -> bool:
    return p.get("x") is not None and p.get("y") is not None and (not chance or 0 <= p["y"] <= 1)


def has_bar(p: dict, chance: bool) -> bool:
    return drawable(p, chance) and p.get("lo") is not None and p.get("hi") is not None and not trouble(p, chance)


# ------------------------------------------------------------------ fitting

def t975(dof: int) -> float:
    """The factor of a 95% interval with this many spare points (Student's t)."""
    if dof < 1:
        return math.inf
    if dof > 400:
        return Z + (Z ** 3 + Z) / (4 * dof)

    def inside(t):                          # P(-t < T < t), the closed form for whole numbers
        th = math.atan(t / math.sqrt(dof))
        c2 = math.cos(th) ** 2
        if dof % 2:
            s, term = 0.0, math.cos(th)
            for k in range(1, (dof - 1) // 2 + 1):
                s += term
                term *= c2 * 2 * k / (2 * k + 1)
            return 2 / math.pi * (th + math.sin(th) * s)
        s, term = 0.0, 1.0
        for k in range(1, dof // 2 + 1):
            s += term
            term *= c2 * (2 * k - 1) / (2 * k)
        return math.sin(th) * s
    lo, hi = 0.0, 13.0
    for _ in range(80):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if inside(mid) < 0.95 else (lo, mid)
    return (lo + hi) / 2


def _logit(p):
    return math.log(p / (1 - p))


def _sigmoid(e):
    return 0.5 * (1 + np.tanh(np.asarray(e, dtype=float) / 2))


def worth(y: float, lo: float, hi: float, z: float) -> float:
    """How many yes/no answers a chance with this error bar is worth. The bar is read on the scale of the logarithm of
    the odds, where the intervals papers print are even on both sides."""
    if y <= 0 or y >= 1:
        far = hi if y <= 0 else 1 - lo                      # 0 of n: the interval ends where that gets unlikely
        return math.log(0.025) / math.log(1 - far) if z > 1.5 else 1 / far
    sides = []
    if hi < 1 and hi > y:
        sides.append((_logit(hi) - _logit(y)) / z)
    if lo > 0 and lo < y:
        sides.append((_logit(y) - _logit(lo)) / z)
    if not sides:                                           # one end on Y itself, the other at 0% or 100%
        se = (hi - lo) / 2 / z
        return y * (1 - y) / se ** 2
    se = sum(sides) / len(sides)
    return 1 / (se ** 2 * y * (1 - y))


def fit(points: list, chance: bool, line: str = "straight", bars: str = "95") -> dict:
    """Fit y = a + b x, or (line "s") chance = 1 / (1 + e^-(a + b x)).

    -> {"ok": False, "why": text} or {"ok": True, "a", "b", "a_ci", "b_ci" (None: too few points to say), "n",
    "weighted", "r2", "sd" (scatter around the line, unweighted), "scatter" (more than the bars allow), "at"(xs) ->
    (y, low, high) with low and high None where a_ci is None}."""
    use = [p for p in points if drawable(p, chance)]
    if len(use) < 2:
        return {"ok": False, "why": "Two points make a line."}
    x = np.array([p["x"] for p in use], dtype=float)
    y = np.array([p["y"] for p in use], dtype=float)
    mid = float(x.mean())
    scale = float(np.abs(x - mid).max())
    if not math.isfinite(scale) or scale <= 1e-12 * max(1.0, abs(mid)):
        return {"ok": False, "why": "All points have the same X, so no line can be drawn through them."}
    u = (x - mid) / scale
    z = Z if bars != "se" else 1.0
    barred = [has_bar(p, chance) for p in use]
    weighted = all(barred)
    out = {"ok": True, "n": len(use), "weighted": weighted, "bars": sum(barred), "r2": None, "sd": None, "scatter": False,
           "line": line if chance else "straight"}
    dof = len(use) - 2
    if out["line"] == "straight":
        w = np.ones(len(use))
        if weighted:
            se = np.array([(p["hi"] - p["lo"]) / 2 / z for p in use])
            w = 1 / se ** 2
        rel = w / w.max()                       # the size of the weights matters for the interval only
        coef, info = _least_squares(u, y, rel)
        cov = np.linalg.inv(info) / w.max()
        res = y - (coef[0] + coef[1] * u)
        chi2 = float((w * res ** 2).sum())
        my = float((rel * y).sum() / rel.sum())
        tss = float((rel * (y - my) ** 2).sum())
        if tss > 1e-24 * max(1.0, my * my) * rel.sum():
            out["r2"] = max(0.0, 1 - float((rel * res ** 2).sum()) / tss)
        if dof > 0 and not weighted:
            out["sd"] = math.sqrt(chi2 / dof)
        known = weighted
    else:
        some0, some1 = u[y < 1], u[y > 0]
        if not len(some0) or not len(some1):
            return {"ok": False, "why": f"Every point is {'100%' if not len(some0) else '0%'}, so an S-curve has nothing to follow."}
        if some0.max() <= some1.min() or some1.max() <= some0.min():
            return {"ok": False, "why": "The points jump from 0% to 100% with no overlap, so any steep S-curve fits. "
                                        "Add points in between, or use a straight line."}
        w = np.ones(len(use))
        if weighted:
            w = np.array([worth(p["y"], p["lo"], p["hi"], z) for p in use])
        got = _logistic(u, y, w / w.max())
        if got is None:
            return {"ok": False, "why": "No S-curve could be fitted to these points."}
        coef, info = got
        cov = np.linalg.inv(info) / w.max()
        q = np.clip(_sigmoid(coef[0] + coef[1] * u), 1e-12, 1 - 1e-12)
        chi2 = float((w * (y - q) ** 2 / (q * (1 - q))).sum())
        known = weighted or bool(np.all((y == 0) | (y == 1)))       # single yes/no answers bring their own scatter
    if not (np.isfinite(coef).all() and np.isfinite(cov).all()):
        return {"ok": False, "why": "These numbers are too far apart to fit a line."}
    if known:
        factor = Z
        if weighted and dof > 0:
            over = t975(dof) * math.sqrt(chi2 / dof)
            out["scatter"] = chi2 / dof > 1 and over > Z
            factor = max(Z, over)
    else:
        factor = t975(dof) * math.sqrt(chi2 / dof) if dof > 0 else None
    b = float(coef[1] / scale)
    a = float(coef[0] - coef[1] * mid / scale)
    out["a"], out["b"] = a, b
    if factor is None:
        out["a_ci"] = out["b_ci"] = None
    else:
        hb = factor * math.sqrt(max(0.0, cov[1, 1])) / scale
        g = np.array([1.0, -mid / scale])
        ha = factor * math.sqrt(max(0.0, float(g @ cov @ g)))
        out["a_ci"], out["b_ci"] = (a - ha, a + ha), (b - hb, b + hb)

    def at(xs):
        v = (np.asarray(xs, dtype=float) - mid) / scale
        m = coef[0] + coef[1] * v
        turn = _sigmoid if out["line"] == "s" else (lambda e: e)
        if factor is None:
            return turn(m), None, None
        h = factor * np.sqrt(np.maximum(0.0, cov[0, 0] + 2 * v * cov[0, 1] + v * v * cov[1, 1]))
        return turn(m), turn(m - h), turn(m + h)
    out["at"] = at
    return out


def _least_squares(u, y, w):
    A = np.stack([np.ones_like(u), u], axis=1)
    info = A.T @ (A * w[:, None])
    r = np.sqrt(w)
    coef, *_ = np.linalg.lstsq(A * r[:, None], y * r, rcond=None)
    return coef, _firm(info)


def _firm(info):
    """Two points far heavier than the rest at one X leave the slope almost free: keep the matrix invertible."""
    if np.linalg.det(info) <= 1e-14 * info[0, 0] * max(info[1, 1], 1e-300):
        info = info + np.eye(2) * 1e-14 * np.trace(info)
    return info


def _logistic(u, y, w):
    """Newton's method with shorter steps where a full one would overshoot; the likelihood has one top."""
    A = np.stack([np.ones_like(u), u], axis=1)
    m = float(np.clip((w * y).sum() / w.sum(), 1e-6, 1 - 1e-6))
    coef = np.array([_logit(m), 0.0])

    def score(c):
        e = A @ c
        return float((w * (y * e - np.logaddexp(0.0, e))).sum())
    now = score(coef)
    for _ in range(200):
        q = _sigmoid(A @ coef)
        info = _firm(A.T @ (A * (w * q * (1 - q))[:, None]))
        grad = A.T @ (w * (y - q))
        try:
            step = np.linalg.solve(info, grad)
        except np.linalg.LinAlgError:
            return None
        if not np.isfinite(step).all():
            return None
        t = 1.0
        while t > 1e-10:
            new = score(coef + t * step)
            if new >= now - 1e-15 * abs(now):
                break
            t /= 2
        coef = coef + t * step
        now = score(coef)
        if np.abs(t * step).max() < 1e-10 * max(1.0, np.abs(coef).max()):
            break
    else:
        return None
    if np.abs(A @ coef).max() > 500:
        return None
    q = _sigmoid(A @ coef)
    return coef, _firm(A.T @ (A * (w * q * (1 - q))[:, None]))


def short(v: float, digits: int = 8) -> float:
    """A fitted coefficient without digits that mean nothing."""
    return float(f"{v:.{digits}g}")
