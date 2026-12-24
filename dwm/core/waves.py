"""Exact answers for a node with very many causes.

The table of a node doubles with every cause, so from about twenty on it cannot be written down. But a node that is worked
out from one ratio for each arrow depends on its causes through a single sum only, the logarithm of its odds:

    u = ln(odds without any cause) + ln(ratio 1) + ln(ratio 2) + ...          chance = 1 / (1 + e^-u)

and a function of a sum can be put together from waves, each of which is a product with one factor for every cause:

    chance = 1/2 + c1 sin(w1 u) + c2 sin(w2 u) + ...            e^(i w (b1 + b2 + ...)) = e^(i w b1) e^(i w b2) ...

The node gets a helper variable, the number of the wave. Given that, the causes have nothing to do with each other any more, and
one table with 2^130 cells becomes 130 tables with a few hundred. This is no approximation in any sense that matters:
the coefficients are c = h / sinh(pi w) at w = h/2, 3h/2, 5h/2 ..., the midpoint rule for the integral of sin(w u) / sinh(pi w),
which is tanh(u/2) / 2. Its error is e^-(2 pi / h - |u|), and what is left out at the end is about e^-(pi w): both are kept
below the 16 digits a computer has (FAR and TOP).

Relative risks that multiply, and those where every cause has a chance of its own, are sums of two or three products
to begin with. Where a number changes with the situation (a rule), its table is about the parents that change it as well.
"""
from __future__ import annotations

import math

import numpy as np

from . import definitions as D
from .model import CHANCE, DEF_EFFECTS

FAR = 36.0              # e^-36 = 2e-16
TOP = 11.9              # e^-(pi 11.9) = 6e-17
LARGEST = 4096          # the most cells of one of the small tables
ODDS, TIMES, OWN = "odds", "times", "own"


class Unfit(Exception):
    """The numbers of a node need another shape than the one that was made for it. `need` = so many waves, 0 = it cannot be done."""

    def __init__(self, nid: str, need: int = 0):
        super().__init__(nid)
        self.nid, self.need = nid, need


class Shape:
    """How a node is taken apart: which of its parents each of the small tables is about, and how many waves there are."""

    def __init__(self, form: str, about: list, waves: int = 0):
        self.form, self.about, self.waves = form, about, waves
        self.size = {TIMES: 2, OWN: 3}.get(form) or 2 + 2 * waves          # the states of the helper variable


def _tables(net, n) -> tuple[list, list] | None:
    """([the places of the parents a table is about], [its numbers at work, one array each]). There is one table for each
    parent, or for several that share a number. It is also about those that change the number."""
    d, parents = n.effects, n.parents
    mats, cards = D._effects_mats(net, n, d), D.parent_cards(net, n)
    rules = [r for r in D.rules_of(n) if not D.rule_problem(net, n, r)]
    at = list(range(len(parents)))

    def top(i):
        while at[i] != i:
            i = at[i]
        return i
    for r in rules:
        for p in r["of"][1:]:
            at[top(parents.index(p))] = top(parents.index(r["of"][0]))
    share: dict[int, list] = {}
    for i in range(len(at)):
        share.setdefault(top(i), []).append(i)
    about, tables = [], []
    for k, those in share.items():
        mine = [r for r in rules if top(parents.index(r["of"][0])) == k]
        if not mine:
            about.append((k,))
            tables.append([mats[k][:, 0]])
            continue
        g = tuple(sorted({*those, *(parents.index(p) for r in mine for p in r["when"])}))
        shape = tuple(cards[i] for i in g)
        if math.prod(shape) > LARGEST:
            return None
        cfg = np.empty((math.prod(shape), len(cards)), dtype=np.intp)
        cfg[:] = [D.effects_ref_index(net, n, p) for p in parents]          # the others: without effect
        cfg[:, list(g)] = D.all_configs(shape)
        parts = D._effect_parts(net, n, {**d, "rules": mine}, cfg)
        about.append(g)
        tables.append([p[:, 0].reshape(shape) for p in [parts[i] for i in those] + parts[len(parents):]])
    return about, tables


def _read(net, n):
    """(form, (starting chance, the rest), what each table is about, the tables: one list or two); None when it cannot be done."""
    if n.kind != CHANCE or n.def_type != DEF_EFFECTS or n.n != 2 or not n.effects or len(n.parents) < 2:
        return None
    got = _tables(net, n)
    if got is None or not all(np.isfinite(p).all() and p.min() >= 0 for t in got[1] for p in t):
        return None
    about, parts = got
    b, rest = (float(x) for x in D._effects_base(net, n))

    def times(t, f=lambda p: p):
        out = f(t[0])
        for p in t[1:]:
            out = out * f(p)
        return out
    if D.own_chances(n):
        if not b < 1:
            return None
        less = [times(t, lambda p: np.minimum(p, 1.0)) for t in parts]
        missed = [x * times(t, lambda p: np.clip((1.0 - b * np.maximum(p, 1.0)) / (1.0 - b), 0.0, 1.0)) for t, x in zip(parts, less)]
        return OWN, (b, rest), about, [less, missed]
    ratio = [times(t) for t in parts]
    if n.effects.get("scale", "odds") == "risk":
        return (TIMES, (b, rest), about, [ratio]) if b * math.prod(float(r.max()) for r in ratio) <= 1.0 else None
    return (ODDS, (b, rest), about, [ratio]) if b > 0 and rest > 0 else None


def _far(base: tuple, ratio: list) -> float:
    """The largest |u| there can be."""
    lo = hi = math.log(base[0]) - math.log(base[1])
    for r in ratio:
        some = r[r > 0]
        if len(some):
            lo, hi = lo + math.log(some.min()), hi + math.log(some.max())
    return max(abs(lo), abs(hi))


def _needed(far: float) -> int:
    return math.ceil(TOP * (far + FAR) / (2 * math.pi))


def shape_of(net, n, least: int = 0) -> Shape | None:
    """How this node can be taken apart, with some waves to spare for larger ratios; None when it cannot."""
    got = _read(net, n)
    if got is None:
        return None
    form, base, about, tables = got
    return Shape(form, about, max(least, _needed(1.25 * _far(base, tables[0]) + 8.0)) if form == ODDS else 0)


def factors(net, n, shape: Shape) -> tuple[np.ndarray, list[np.ndarray]]:
    """The numbers: (helper x node, for each table its parents x helper)."""
    got = _read(net, n)
    if got is None or got[0] != shape.form or got[2] != shape.about:
        raise Unfit(n.id)
    form, base, _same, tables = got
    b = base[0]
    if form == TIMES:                                   # chance = b r1 r2 ...
        return np.array([[0.0, 1.0], [b, -b]]), [np.stack([np.ones_like(r), r], axis=-1) for r in tables[0]]
    if form == OWN:                                     # chance = (what lowers it) (1 - what every cause missed)
        return (np.array([[0.0, 1.0], [1.0, -1.0], [b - 1.0, 1.0 - b]]),
                [np.stack([np.ones_like(x), x, m], axis=-1) for x, m in zip(*tables)])
    far = _far(base, tables[0])
    if _needed(far) > shape.waves:
        raise Unfit(n.id, _needed(1.25 * far + 8.0))
    h = 2 * math.pi / (far + FAR)
    w = h * (np.arange(shape.waves) + 0.5)
    with np.errstate(over="ignore"):
        c = h / np.sinh(math.pi * w)
    wave = c * np.exp(1j * w * (math.log(b) - math.log(base[1]))) / 2j
    first = np.concatenate([[0.0, 0.5], wave, wave.conj()])
    out = np.stack([first, -first], axis=1)
    out[0] = 0.0, 1.0
    each = []
    for r in tables[0]:
        there = r > 0                                   # a ratio of 0: with this cause it cannot be
        e = np.exp(1j * w * np.log(np.where(there, r, 1.0))[..., None]) * there[..., None]
        each.append(np.concatenate([np.ones(r.shape + (1,)), there[..., None], e, e.conj()], axis=-1))
    return out, each
