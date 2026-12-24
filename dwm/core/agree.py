"""How many papers report on the same thing, whether they agree, and which one the network goes with."""
from __future__ import annotations

from . import ranking as R
from .linknumbers import kind_of

AGREE, DISAGREE, ONE, NOT_COMPARED = "agree", "disagree", "one study", "not compared"


def papers(sources) -> list[list]:
    """The studies put together by paper (one paper can give several numbers)."""
    parent = list(range(len(sources)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    first: dict = {}
    for i, s in enumerate(sources):
        for k in s.paper_keys():
            if k in first:
                parent[root(i)] = root(first[k])
            else:
                first[k] = i
    out: dict[int, list] = {}
    for i, s in enumerate(sources):
        out.setdefault(root(i), []).append(s)
    return list(out.values())


def _group(s) -> tuple:
    """Studies with the same key report the same kind of number and can be held against each other."""
    if s.compare_group:
        return ("said", " ".join(s.compare_group.lower().split()))
    words = " ".join(str(s.measure or "").lower().split())
    kind = kind_of(s.measure) or words
    if kind == "risk":
        kind = "hr" if words in ("hr", "ahr", "hazard ratio", "adjusted hr", "adjusted hazard ratio") else "risk"
    return ("found", kind, " ".join(str(s.comparator or "").lower().split()))


def _interval(s):
    """(low, value, high) in one unit, low and high None when not reported; None without a plain number."""
    v, lo, hi = s.number()
    if v is None:
        return None
    if kind_of(s.measure) in ("chance", "sensitivity", "specificity") and (
            v > 1 or any("%" in str(t) for t in (s.value, s.ci_low, s.ci_high))):
        v, lo, hi = (None if x is None else x / 100.0 for x in (v, lo, hi))
    if lo is not None and hi is not None and lo > hi:
        lo, hi = hi, lo
    return lo, v, hi


def clash(a, b) -> bool | None:
    """Do two studies contradict each other? Their 95% intervals do not overlap, or one's number lies outside
    the other's interval when only one gives an interval. None when that cannot be told."""
    return _apart(_interval(a), _interval(b))


def _apart(x, y) -> bool | None:
    if x is None or y is None:
        return None
    has_x, has_y = x[0] is not None and x[2] is not None, y[0] is not None and y[2] is not None
    if has_x and has_y:
        return x[2] < y[0] or y[2] < x[0]
    if has_x:
        return not x[0] <= y[1] <= x[2]
    if has_y:
        return not y[0] <= x[1] <= y[2]
    return False if x[1] == y[1] else None


def summary(holder, net) -> dict:
    """{"studies", "papers", "state": agree / disagree / one study / not compared / "", "used": the study in use or
    None, "top": the study ranked first or None, "clashes": [(study, study)], "why": why the used one is used}"""
    src = holder.sources
    groups = papers(src)
    out = {"studies": len(src), "papers": len(groups), "state": "", "used": next((s for s in src if s.used), None),
           "top": None, "clashes": [], "why": ""}
    if not src:
        return out
    order = R.ranked(src, net)
    out["top"] = order[0]
    if len(groups) == 1:
        out["state"] = ONE
    else:
        paper = {id(s): i for i, g in enumerate(groups) for s in g}
        same: dict = {}
        for s in order:
            same.setdefault(_group(s), []).append(s)
        told = False
        for members in same.values():
            members = [(s, paper[id(s)], _interval(s)) for s in members[:80]]
            for i, (a, pa, x) in enumerate(members):
                for b, pb, y in members[i + 1:]:
                    if pa == pb:
                        continue
                    c = _apart(x, y)
                    told = told or c is not None
                    if c and len(out["clashes"]) < 200:
                        out["clashes"].append((a, b))
        said = " ".join(str(holder.agree or "").lower().split())
        out["state"] = DISAGREE if out["clashes"] else AGREE if told else said if said in (AGREE, DISAGREE) else NOT_COMPARED
    u = out["used"]
    if u is not None:
        out["why"] = u.why
        if not out["why"]:
            rest = [s for s in order if s is not u]
            if order[0] is u and rest:
                why = R.reason(u, rest[0], net)
                out["why"] = f"It is ranked first ({why})." if why else "It is ranked first."
            elif rest:
                out["why"] = "You chose it; another study is ranked above it."
    return out


def line(info: dict) -> str:
    """The summary as one plain sentence, "" without studies."""
    k, p = info["studies"], info["papers"]
    if not k:
        return ""
    head = f"{p} paper{'s' if p != 1 else ''}" + (f", {k} numbers" if k > p else "")
    if info["state"] == DISAGREE:
        head += ". They disagree"
    elif info["state"] == AGREE:
        head += ". They agree"
    elif info["state"] == NOT_COMPARED:
        head += ". They measure different things, or give no intervals to compare"
    return head + "."
