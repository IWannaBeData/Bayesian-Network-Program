"""Person by person: everything known about somebody is set, the outcome is left unknown, and the network gives its chance.

One question to the ordinary engine takes from a tenth of a second to seconds on a large network, and in a table nearly every
person is a question of their own. Here many people are worked out at once. The method is the one of `sampling.py`
(likelihood weighting that looks ahead to what is known), with two changes:

* The outcome is not drawn. The chance of everything known is estimated once for each state of the outcome, with the same random
  numbers, and the two are compared: P(outcome | known) = P(known, outcome) / P(known). Most of the noise is in both and cancels.
* With the outcome held at a state, parents that no longer matter are dropped ("Stroke" looks at "Stroke (if diabetes)" only when
  diabetes is yes), and so is everything that then leads to nothing known.
* A box that is not known and only leads to one thing that is ("Stroke (if diabetes)" to "Stroke") is not drawn either: the few
  ways it can turn out are added up.

As everywhere in the program, a risk factor whose own rate is not known counts as absent unless it is known about the person, and
then it says nothing about what leads to it.

People with the same things known (whatever the values) are worked out together."""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

import numpy as np

from . import definitions as D
from .accuracy import CLUSTER_ALLOWANCE, MIN_ASKED, positive, ranking, share, shown_state
from .gaps import assumed, bare
from .medical import DEMOGRAPHICS
from .model import CHANCE, ModelError, Network

DRAWS = 256             # per person to begin with
MOST_DRAWS = 8192       # and at most, for people whose answer is still shaky
GOOD = 0.01             # an answer known to within this (standard error) is good enough
ROWS = 1 << 17          # persons x draws worked out in one go
WAYS = 16               # the most ways that are added up for one known thing
TABLE = 1 << 16         # a node whose whole table is no larger than this is looked up in it


class _Part:
    """One node while some of the others are held at a state: its parents that still matter, and its chances given them."""
    __slots__ = ("nid", "parents", "cards", "table", "node", "all_parents", "held")

    def __init__(self, net, node, held, mute=False):
        self.nid, self.node = node.id, node
        self.all_parents = list(node.parents)
        self.held = {p: held[p] for p in node.parents if p in held}
        self.table = None
        self.parents = [p for p in node.parents if p not in self.held]
        if mute:
            self.parents, self.table = [], np.full((1, node.n), 1.0 / node.n)
        elif D.cpt_size(net, node) <= TABLE:
            a = np.asarray(D.full_cpt(net, node), dtype=float)
            a = a[tuple(self.held.get(p, slice(None)) for p in node.parents)]
            for k in range(len(self.parents) - 1, -1, -1):
                if np.all(a == np.take(a, [0], axis=k)):
                    a = np.take(a, 0, axis=k)
                    self.parents.pop(k)
            self.table = np.ascontiguousarray(a.reshape(-1, node.n))
        self.cards = [net.nodes[p].n for p in self.parents]

    def rows(self, net, S, m, put=None):
        """The chances of each state, one row per draw. `put` = (parent, state) holds one parent at a state."""
        if self.table is not None:
            if not self.parents:
                return np.broadcast_to(self.table[0], (m, self.table.shape[1]))
            return self.table[self._index(S, m, put)]
        cfg = np.empty((m, len(self.all_parents)), dtype=np.intp)
        for j, p in enumerate(self.all_parents):
            cfg[:, j] = self.held[p] if p in self.held else put[1] if put and p == put[0] else S[p]
        return D.cond_dist(net, self.node, cfg)

    def _index(self, S, m, put):
        at = np.zeros(m, dtype=np.int32)
        for p, c in zip(self.parents, self.cards):
            at *= c
            at += put[1] if put and p == put[0] else S[p]
        return at

    def of(self, net, S, m, state, put=None):
        """The chance of the state each row has (`state` is an array, or one number)."""
        if self.table is not None:
            at = self._index(S, m, put) if self.parents else np.zeros(m, dtype=np.int32)
            return self.table.ravel()[at * self.table.shape[1] + state]
        P = self.rows(net, S, m, put)
        return P[np.arange(m), state] if isinstance(state, np.ndarray) else P[:, state]


class Crowd:
    """Chances of one outcome for many people."""

    def __init__(self, net: Network, nid: str, seed: int = 20261223):
        node = net.nodes[nid]
        if node.kind != CHANCE:
            raise ModelError(f"{node.name} has no chances.")
        self.net, self.nid, self.seed = net, nid, seed
        self.order = [i for i in net.topological_order() if net.nodes[i].kind == CHANCE]
        self.absent = {i: net.nodes[i].state_index(e["state"]) for i, e in assumed(net, {}).items() if i != nid}
        self.mute = {i for i in self.order if i != nid and net.nodes[i].parents and bare(net, net.nodes[i])}
        self._parts = {}

    def part(self, i: str, held: dict) -> _Part:
        node = self.net.nodes[i]
        key = (i, tuple(held.get(p) for p in node.parents))
        if key not in self._parts:
            self._parts[key] = _Part(self.net, node, held, i in self.mute)
        return self._parts[key]

    # -------------------------------------------------------------- people
    def chances(self, data: dict, n: int, draws: int = DRAWS, most: int = MOST_DRAWS, good: float = GOOD, progress=None):
        """`data`: {node: state of each person, -1 = not known}; the outcome itself is ignored. Returns (chances, errors): a row per
        person with the chance of each state, and its standard error. A person whose facts the network calls impossible gets nan.
        How many usable draws each answer rests on is left in `self.usable`.
        `progress(done, of)` counts people and may return False to stop."""
        ids = [i for i in self.order if i in data and i != self.nid]
        k = self.net.nodes[self.nid].n
        self.usable = np.zeros(n)
        if not n:
            return np.zeros((0, k)), np.zeros((0, k))
        M = np.stack([np.asarray(data[i], dtype=np.int16) for i in ids], axis=1) if ids else np.zeros((n, 0), dtype=np.int16)
        people, back, count = np.unique(M, axis=0, return_inverse=True, return_counts=True)
        back = back.reshape(-1)
        P, E, U = np.full((len(people), k), np.nan), np.full((len(people), k), np.nan), np.zeros(len(people))
        masks, which = np.unique(people >= 0, axis=0, return_inverse=True)
        which = which.reshape(-1)
        done = 0
        for g, mask in enumerate(masks):
            at = np.flatnonzero(which == g)
            known = [i for i, on in zip(ids, mask) if on]
            plans = [_Plan(self, t, known) for t in range(k)]
            cols = [j for j, on in enumerate(mask) if on]
            size = max(1, ROWS // draws)
            for lo in range(0, len(at), size):
                if progress is not None and progress(done, n) is False:
                    raise InterruptedError
                a = at[lo:lo + size]
                P[a], E[a], U[a] = self._block(plans, known, people[a][:, cols], draws, most, good)
                done += int(count[a].sum())
        if progress is not None:
            progress(n, n)
        self.usable = U[back]
        return P[back], E[back]

    def _block(self, plans, known, X, draws, most, good):
        """Goes on drawing for the people whose answer is not good yet, twice as much each time."""
        n, k = len(X), len(plans)
        total = [np.zeros((n, k)), np.zeros((n, k, k)), np.zeros(n)]      # sums of the weights, of their products, draws
        scale = np.full(n, np.nan)
        todo, size, turn = np.arange(n), draws, 0
        P, E, U = np.full((n, k), np.nan), np.full((n, k), np.nan), np.zeros(n)
        while len(todo):
            for lo in range(0, len(todo), max(1, ROWS // size)):
                a = todo[lo:lo + max(1, ROWS // size)]
                rng_seed = (self.seed, turn, size)
                L = np.stack([p.weights(X[a], size, rng_seed) for p in plans], axis=2)        # person, draw, state: a logarithm
                top = L.max(axis=(1, 2))
                fresh = np.isnan(scale[a])
                scale[a[fresh]] = np.where(np.isfinite(top[fresh]), top[fresh], np.nan)
                shift = np.where(np.isnan(scale[a]), 0.0, scale[a])
                W = np.exp(np.minimum(L - shift[:, None, None], 300.0))
                total[0][a] += W.sum(axis=1)
                total[1][a] += np.einsum("pdi,pdj->pij", W, W)
                total[2][a] += size
            s, q, m = total[0][todo], total[1][todo], total[2][todo]
            z = s.sum(axis=1)
            with np.errstate(divide="ignore", invalid="ignore"):
                p = s / z[:, None]
                # the error of a share of two sums that were made from the same draws
                row = q.sum(axis=2)
                var = np.einsum("pii->pi", q) - 2 * p * row + p * p * q.sum(axis=(1, 2))[:, None]
                e = np.sqrt(np.maximum(var, 0.0)) / z[:, None]
                rests = z * z / np.maximum(q.sum(axis=(1, 2)), 1e-300)        # draws the answer really rests on
            P[todo], E[todo], U[todo] = p, e, rests
            shaky = ~(z > 0) | (e.max(axis=1) > good) | (rests < 30)
            todo = todo[shaky & (m < most)]
            size, turn = min(size * 2, most), turn + 1
        return P, E, U


def ask(net: Network, nid: str, state: int, charts: list, progress=None, **how) -> list:
    """For scripts: `charts` = [{node id: state index}, ...]; -> [(chance, standard error, usable draws), ...] of the outcome."""
    ids = sorted({i for c in charts for i in c})
    data = {i: np.array([c.get(i, -1) for c in charts], dtype=np.int16) for i in ids}
    crowd = Crowd(net, nid)
    P, E = crowd.chances(data, len(charts), progress=progress, **how)
    return [(float(a), float(b), float(u)) for a, b, u in zip(P[:, state], E[:, state], crowd.usable)]


class _Plan:
    """The order of work for people of whom the same things are known, with the outcome held at one state."""

    def __init__(self, crowd: Crowd, t: int, known: list):
        self.crowd, self.net = crowd, crowd.net
        target = crowd.nid
        self.t = t
        fixed = set(known)
        held = {i: s for i, s in crowd.absent.items() if i not in fixed}
        held[target] = t
        parts = {i: crowd.part(i, held) for i in crowd.order}
        need, stack = set(), [*known, target]
        while stack:
            i = stack.pop()
            if i not in need:
                need.add(i)
                stack.extend(p for p in parts[i].parents if p not in need)
        self.known = known
        self.order = [i for i in crowd.order if i in need]
        place = {i: k for k, i in enumerate(self.order)}
        kids = {i: set() for i in need}
        for i in need:
            for p in parts[i].parents:
                kids[p].add(i)
        self.ways, added = {}, set()        # known thing -> the boxes added up for it, and every way they can turn out
        for w in [*known, target]:
            if parts[w].table is None:
                continue
            own = [p for p in parts[w].parents if p not in fixed and p != target and len(kids[p]) == 1]
            own.sort(key=lambda p: (-len(parts[p].parents), place[p]))
            pick, size = [], 1
            for p in own:
                if size * self.net.nodes[p].n <= WAYS:
                    pick.append(p)
                    size *= self.net.nodes[p].n
            if pick:
                self.ways[w] = (pick, list(itertools.product(*(range(self.net.nodes[p].n) for p in pick))))
                added.update(pick)
        self.parts = parts
        looks = {w: self._looks_at(w) for w in [*known, target]}
        self.free = [i for i in self.order if i not in fixed and i != target and i not in added]
        self.owned = {i: [] for i in self.free}
        self.steady = []                    # its chance is the same in every draw: nothing it looks at is drawn
        for w in [*known, target]:
            loose = [p for p in looks[w] if p in self.owned]
            if loose:
                self.owned[max(loose, key=place.__getitem__)].append(w)
            else:
                self.steady.append(w)
        # an array is let go as soon as nothing more looks at it
        last = {}
        for i in self.free:
            for p in parts[i].parents:
                last[p] = i
            for w in self.owned[i]:
                for p in looks[w]:
                    last[p] = i
            last.setdefault(i, i)
        self.drop = {}
        for p, i in last.items():
            if p in self.owned:
                self.drop.setdefault(i, []).append(p)

    def _looks_at(self, w) -> list:
        if w not in self.ways:
            return self.parts[w].parents
        pick = self.ways[w][0]
        out = [p for p in self.parts[w].parents if p not in pick]
        for h in pick:
            out += self.parts[h].parents
        return list(dict.fromkeys(out))

    def chance_of(self, w, S, m, state, put=None):
        """The chance of the state a known thing has, given what is drawn (the boxes only it hangs on are added up)."""
        net, part = self.net, self.parts[w]
        if w not in self.ways:
            return part.of(net, S, m, state, put)
        pick, ways = self.ways[w]
        P = [self.parts[h].rows(net, S, m, put) for h in pick]
        base, step, steps = np.zeros(m, dtype=np.int32), 1, {}
        for p, c in zip(reversed(part.parents), reversed(part.cards)):
            if p in pick:
                steps[p] = step
            else:
                base += (put[1] if put and p == put[0] else S[p]) * step
            step *= c
        flat, k = part.table.ravel(), part.table.shape[1]
        out = np.zeros(m)
        for way in ways:
            f = flat[(base + sum(steps[h] * x for h, x in zip(pick, way))) * k + state]
            for q, x in zip(P, way):
                f = f * q[:, x]
            out += f
        return out

    def weights(self, X, draws, seed):
        """The logarithm of the weight of each draw of each person: how likely everything known, and the outcome at its state, is."""
        net, parts, n = self.net, self.parts, len(X)
        target, t = self.crowd.nid, self.t
        one = {i: X[:, j].astype(np.int32) for j, i in enumerate(self.known)}
        one[target] = np.full(n, t, dtype=np.int32)
        base = np.zeros(n)
        with np.errstate(divide="ignore"):
            for w in self.steady:
                base += np.log(self.chance_of(w, one, n, one[w]))
        out = np.repeat(base, draws)
        if not self.free:
            return out.reshape(n, draws)
        m = n * draws
        S = {}

        class Look(dict):                   # what is known is spread over the draws only when something looks at it
            def __missing__(self, i):
                v = self[i] = np.repeat(one[i], draws)
                return v
        S = Look()
        w = np.ones(m)
        for i in self.free:
            rng = np.random.default_rng([*seed, self._number(i)])
            part = parts[i]
            P = part.rows(net, S, m)
            if self.owned[i]:
                Q = np.array(P, dtype=float)
                for x in range(Q.shape[1]):
                    for c in self.owned[i]:
                        Q[:, x] *= self.chance_of(c, S, m, S[c] if c != target else t, (i, x))
                s = Q.sum(axis=1)
                w *= s
                P = Q
            else:
                s = None
            u = rng.random(m)
            if s is not None:
                u *= s
            if P.shape[1] == 2:
                S[i] = (u >= P[:, 0]).astype(np.int32)
            else:
                S[i] = np.minimum((u[:, None] >= np.cumsum(P, axis=1)).sum(axis=1), P.shape[1] - 1).astype(np.int32)
            for gone in self.drop.get(i, ()):
                S.pop(gone, None)
        with np.errstate(divide="ignore"):
            out += np.log(w)
        return out.reshape(n, draws)

    def _number(self, i):
        c = self.crowd
        if not hasattr(c, "_numbers"):
            c._numbers = {x: k for k, x in enumerate(c.order)}
        return c._numbers[i]


# ------------------------------------------------------------------ the test
BINS = 10
MIN_BIN = 20            # a dot of the calibration graph with fewer people than this is not drawn
CLIP = 1e-3             # a chance of exactly 0 or 1 has no odds; the regression takes it for this close to it
CONFLICTS = "The network calls what is known about these people impossible."


@dataclass
class Bin:
    """Everyone who was given about the same chance."""
    low: float
    high: float
    people: int
    cases: int
    said: float             # the average chance they were given
    real: float             # the share that has it, with its 95% range
    real_low: float
    real_high: float

    @property
    def counted(self) -> bool:
        return self.people >= MIN_BIN

    @property
    def inside(self) -> bool:
        return self.real_low <= self.said <= self.real_high


@dataclass
class Line:
    """log-odds(really has it) = start + slope * log-odds(the chance given). A perfect network has start 0 and slope 1."""
    start: float
    slope: float
    cov: np.ndarray

    def at(self, p) -> tuple:
        """(share, low, high) the line gives where the network says `p`."""
        x = _logit(np.asarray(p, dtype=float))
        y = self.start + self.slope * x
        e = 1.959964 * np.sqrt(np.maximum(self.cov[0, 0] + 2 * x * self.cov[0, 1] + x * x * self.cov[1, 1], 0.0))
        return _expit(y), _expit(y - e), _expit(y + e)

    @property
    def slope_range(self) -> tuple:
        e = 1.959964 * math.sqrt(max(self.cov[1, 1], 0.0))
        return self.slope - e, self.slope + e


@dataclass
class PersonTest:
    """One table, one outcome, every person asked for on their own."""
    name: str
    nid: str
    state: int
    people: int = 0                 # with an answer
    of: int = 0                     # who could have been asked
    impossible: int = 0             # people the network has no answer for
    used: list = field(default_factory=list)            # node ids set where they are known
    left_out: dict = field(default_factory=dict)        # node id -> why it was not used
    known: float = float("nan")     # how many things are known about a person, on average
    chance: np.ndarray | None = None                    # per person: the chance given,
    has: np.ndarray | None = None                       # 1 = really has it,
    weight: np.ndarray | None = None                    # and the survey weight
    row: np.ndarray | None = None                       # which row of the table it is (0 = the first person)
    error: np.ndarray | None = None
    bins: list = field(default_factory=list)
    line: Line | None = None
    real: float = float("nan")
    network: float = float("nan")
    miss: float = float("nan")      # how far a dot is from the diagonal, averaged over people
    ranking: float = float("nan")
    brier: float = float("nan")
    brier_same: float = float("nan")                    # when everybody is given the average of the table
    weighted: bool = False
    clustered: bool = False
    problem: str = ""

    @property
    def counted(self) -> list:
        return [b for b in self.bins if b.counted]


def _logit(p):
    p = np.clip(p, CLIP, 1 - CLIP)
    return np.log(p / (1 - p))


def _expit(x):
    return 1 / (1 + np.exp(-np.clip(x, -40, 40)))


def giveaways(net: Network, p, nid: str, state: int, named=()) -> dict:
    """{node id: why} for the columns that give the outcome away, because they are part of how it is defined or are only filled in
    for people who have it. `named` are always left out."""
    truth = p.data[nid]
    ok = truth >= 0
    y = truth[ok] == state
    share, out = float(y.mean()) if len(y) else 0.0, {}
    for i, a in p.data.items():
        if i == nid or i not in net.nodes:
            continue
        if i in named:
            out[i] = "left out by you"
            continue
        v = a[ok]
        with_it, without = float((v[y] >= 0).mean()) if y.any() else 0.0, float((v[~y] >= 0).mean()) if not y.all() else 0.0
        if min(with_it, without) < 0.05 * max(with_it, without) and max(with_it, without) > 0.02:
            out[i] = f"only filled in for people {'with' if with_it > without else 'without'} the outcome"
            continue
        # the youngest of seven age groups may have no case without being part of what the outcome is; nor does being a woman, for prostate cancer
        node = net.nodes[i]
        graded = node.n > 2 or node.diagnostic_type == DEMOGRAPHICS
        for s in np.unique(v[v >= 0]):
            here = y[v == s]
            m, k = len(here), int(here.sum())
            if m < 60:
                continue
            name = f"{net.nodes[i].name}: {shown_state(net.nodes[i], int(s))}"
            if k > 0.98 * m and share < 0.9:
                out[i] = f"everybody with {name} has the outcome"
            elif m * share >= 10 and k < 0.02 * m * share and not graded:
                out[i] = f"nobody with {name} has the outcome"
            if i in out:
                break
    return out


def calibration(chance, has, weight, clustered=False, bins: int = BINS) -> list:
    """Everyone given 0 to 10%, 10 to 20%, ...: the chance they were given on average, and the share that really has it."""
    at = np.minimum((np.asarray(chance) * bins + 1e-9).astype(int), bins - 1)
    out = []
    for k in range(bins):
        m = at == k
        if m.any():
            real, low, high = share(weight[m], has[m], clustered)
            out.append(Bin(k / bins, (k + 1) / bins, int(m.sum()), int(has[m].sum()), float(np.average(chance[m], weights=weight[m])),
                           real, low, high))
    return out


def regression(chance, has, weight, clustered=False) -> Line | None:
    """The logistic regression of what is real on what the network said; None when there is nothing to fit."""
    x, y = _logit(np.asarray(chance, dtype=float)), np.asarray(has, dtype=float)
    w = np.asarray(weight, dtype=float) / np.mean(weight)
    if len(np.unique(x)) < 3 or not 0 < y.sum() < len(y):
        return None
    X = np.stack([np.ones(len(x)), x], axis=1)
    b = np.zeros(2)
    for _ in range(100):
        mu = _expit(X @ b)
        H = (X * (w * mu * (1 - mu))[:, None]).T @ X
        try:
            step = np.linalg.solve(H, X.T @ (w * (y - mu)))
        except np.linalg.LinAlgError:
            return None
        big = np.abs(step).max()
        b = b + step * min(1.0, 4.0 / max(big, 1e-12))
        if big < 1e-9:
            break
    else:
        return None
    if np.abs(b).max() > 50:            # a perfect separation has no line
        return None
    mu = _expit(X @ b)
    g = X * (w * (y - mu))[:, None]                 # the errors allow for the weights (and, roughly, for neighborhoods)
    back = np.linalg.inv((X * (w * mu * (1 - mu))[:, None]).T @ X)
    cov = back @ (g.T @ g) @ back * (CLUSTER_ALLOWANCE if clustered else 1.0)
    return Line(float(b[0]), float(b[1]), cov)


def test_people(net: Network, p, nid: str, state: int | None = None, crowd: Crowd | None = None, most: int | None = None,
                allowed=None, leave_out=(), assume_no=(), progress=None, seed: int = 1, draws: int = DRAWS) -> PersonTest:
    """Ask the network about every person of a table. `most`: this many people picked at random (None = everybody); `allowed`: only
    these nodes are told (None = everything the table knows but what gives the outcome away); `assume_no`: not known counts as "no"
    for these nodes. `progress(done, of)` may return False to stop."""
    node = net.nodes[nid]
    state = positive(node) if state is None else state
    out = PersonTest(p.name, nid, state, clustered=p.clustered)
    if nid not in p.data:
        out.problem = f"This table has no column for {node.name}."
        return out
    truth = p.data[nid]
    w = np.ones(p.n) if p.weight is None else p.weight
    out.weighted = p.weight is not None
    at = np.flatnonzero((truth >= 0) & (w > 0))
    out.of = len(at)
    y = truth[at] == state
    if len(at) < MIN_ASKED:
        out.problem = f"Only {len(at):,} people here have a value for {node.name}."
        return out
    if not 0 < y.sum() < len(y):
        out.problem = "Everybody or nobody here has it: there is nothing to compare."
        return out
    if allowed is None:
        out.left_out = giveaways(net, p, nid, state, leave_out)
    else:
        out.left_out = {i: "not chosen" for i in p.data if i not in allowed and i != nid}
    out.used = [i for i in p.data if i != nid and i in net.nodes and i not in out.left_out]
    if most is not None and len(at) > most:
        at = np.sort(np.random.default_rng(seed).choice(at, most, replace=False))
    data = {i: p.data[i][at] for i in out.used}
    for i in assume_no:
        n = net.nodes.get(i)
        if n is not None and n.n == 2 and i != nid and i not in out.left_out:
            a = data.get(i, np.full(len(at), -1, dtype=np.int16))
            data[i] = np.where(a < 0, 1 - positive(n), a)
            if i not in out.used:
                out.used.append(i)
    crowd = crowd or Crowd(net, nid)
    P, E = crowd.chances(data, len(at), draws=draws, progress=progress)
    fine = P[:, state] == P[:, state]
    out.impossible = int((~fine).sum())
    if not fine.any():
        out.problem = CONFLICTS
        return out
    at = at[fine]
    out.row, out.chance, out.error = at, P[fine, state], E[fine, state]
    out.has, out.weight = (truth[at] == state).astype(float), w[at].astype(float)
    out.known = float(np.mean(sum((a[fine] >= 0).astype(int) for a in data.values()))) if data else 0.0
    _summary(out)
    return out


def _summary(out: PersonTest):
    q, y, w = out.chance, out.has, out.weight
    out.people = len(q)
    out.real, out.network = float(np.average(y, weights=w)), float(np.average(q, weights=w))
    out.bins = calibration(q, y, w, out.clustered)
    out.line = regression(q, y, w, out.clustered)
    size = np.array([w[(q >= b.low) & (q < b.high) | (b.high == 1) & (q >= b.low)].sum() for b in out.bins])
    on = np.array([b.counted for b in out.bins])
    if on.any():
        off = np.array([abs(b.said - b.real) for b in out.bins])
        out.miss = float((size * off)[on].sum() / size[on].sum())
    out.ranking = ranking(q, y, w)
    out.brier = float(np.average((q - y) ** 2, weights=w))
    out.brier_same = float(np.average((out.real - y) ** 2, weights=w))


def pooled(tests, name: str = "All data sets") -> PersonTest | None:
    """Every person of several tests in one graph. Each counts once: the weights of different surveys are not on one scale."""
    good = [t for t in tests if not t.problem and t.people]
    if len(good) < 2:
        return None
    a = good[0]
    out = PersonTest(name, a.nid, a.state, clustered=any(t.clustered for t in good))
    out.chance, out.has = np.concatenate([t.chance for t in good]), np.concatenate([t.has for t in good])
    out.error = np.concatenate([t.error for t in good])
    out.weight = np.ones(len(out.chance))
    out.of, out.impossible = sum(t.of for t in good), sum(t.impossible for t in good)
    out.known = float(np.average([t.known for t in good], weights=[t.people for t in good]))
    _summary(out)
    return out


def person_rows(net: Network, tests) -> tuple[list, list, list]:
    """Three sheets: a row per data set, a row per dot of the calibration graph, and which columns were used."""
    r = lambda x, k=100.0, d=2: round(float(x) * k, d) if x == x else ""       # noqa: E731
    one = [["Data set", "Outcome", "People asked for", "People with a value", "No answer (their facts contradict the network)",
            "Things known about a person (average)", "Really have it %", "Network says %", "Average miss (points)", "Ranks the right person higher %",
            "Regression slope (1 = perfect)", "Slope 95% from", "to", "Regression start (0 = perfect)", "Mean squared error",
            "Mean squared error if everybody got the average", "Survey weights used", "Problem"]]
    two = [["Data set", "Outcome", "Given from %", "to %", "People", "Have it (counted)", "Chance given, average %", "Really have it %",
            "95% range from %", "to %", "Enough people to compare"]]
    three = [["Data set", "Column's node", "Used", "Why not"]]
    for t in tests:
        what = f"{net.nodes[t.nid].name}: {shown_state(net.nodes[t.nid], t.state)}"
        s = t.line
        lo, hi = s.slope_range if s else (float("nan"), float("nan"))
        one.append([t.name, what, t.people, t.of, t.impossible, r(t.known, 1, 1), r(t.real), r(t.network), r(t.miss), r(t.ranking, d=1),
                    r(s.slope, 1, 3) if s else "", r(lo, 1, 3), r(hi, 1, 3), r(s.start, 1, 3) if s else "", r(t.brier, 1, 4),
                    r(t.brier_same, 1, 4), "yes" if t.weighted else "no", t.problem])
        for b in t.bins:
            two.append([t.name, what, r(b.low, d=0), r(b.high, d=0), b.people, b.cases, r(b.said), r(b.real), r(b.real_low), r(b.real_high),
                        "yes" if b.counted else "no"])
        three += [[t.name, net.nodes[i].name, "yes", ""] for i in t.used]
        three += [[t.name, net.nodes[i].name, "no", why] for i, why in t.left_out.items() if i in net.nodes]
    return one, two, three
