"""What goes together: how often two things are found in the same person, in real people and in the network.

A network can give every single thing the right frequency and still combine them wrongly: two causes that nearly always come together are
then counted as if they were two separate strokes of bad luck. So every pair of columns of a data set is compared:

  * the real share of people with the second thing, among those with and without the first,
  * the same two shares in the network, from people drawn out of it with nothing known about them.

The strength of a pair is its odds ratio, which does not depend on how common the two things are. The pairs are sorted by how many people
it puts in the wrong place: how far the share of people who have both would move, the frequencies left as they really are, if the pair were
as strong as in the network.

Some questions are only put to some people, such as how long somebody has had an illness. Such a column is compared among the people who
were asked, in the data set and in the network."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .accuracy import CLUSTER_ALLOWANCE, People, positive, shown_state
from .engine import Engine
from .gaps import assumed
from .model import CHANCE, Network

DRAWS = 400_000             # people drawn from the network
CHUNK = 20_000
FEW = 100                   # people with both values known, and
FEW_EACH = 20               # with each of the two things, for a pair to be compared
CLOSE = 1.5                 # odds ratios within this factor of each other count as the same
SMALL = 0.0025              # and so does a pair that would move fewer than 1 in 400 people
FITS, WEAK, STRONG, OPPOSITE, UNSURE = "fits", "too weak", "too strong", "the other way round", "too few people to tell"
VERDICTS = (FITS, WEAK, STRONG, OPPOSITE, UNSURE)


@dataclass
class Pair:
    a: str                      # node ids; `a` comes first in the network
    b: str
    people: int
    share_a: float
    share_b: float
    real_with: float            # share with b among those with a
    real_without: float
    ratio: float                # odds ratio in the people, with its 95% range
    low: float
    high: float
    net_with: float
    net_without: float
    net_ratio: float
    net_share_a: float = 0.0
    net_share_b: float = 0.0
    among: tuple = ()           # ((node, state), ...): only these people were asked
    linked: bool = False        # there is an arrow between the two
    sets: int = 1               # data sets behind it, and how many of them agree with the verdict
    agree: int = 1

    @property
    def gap(self) -> float:
        """The share of people who would be in the wrong place, were the pair as strong as in the network."""
        return both(self.share_a, self.share_b, self.net_ratio) - both(self.share_a, self.share_b, self.ratio)

    @property
    def nested(self) -> bool:
        """(Nearly) everybody with the one has the other: two names for one thing, or a part of it."""
        j = both(self.share_a, self.share_b, self.ratio)
        return j > 0.99 * min(self.share_a, self.share_b) and self.ratio > 50

    @property
    def verdict(self) -> str:
        far = max(self.ratio / self.net_ratio, self.net_ratio / self.ratio)
        if far <= CLOSE or abs(self.gap) < SMALL:
            return FITS
        if self.low <= self.net_ratio <= self.high:
            return UNSURE
        real, net = np.log(self.ratio), np.log(self.net_ratio)
        if real * net < 0 and min(abs(real), abs(net)) > np.log(1.2):
            return OPPOSITE
        return STRONG if abs(net) > abs(real) else WEAK


@dataclass
class Together:
    name: str
    path: str = ""
    people: int = 0
    pairs: list = field(default_factory=list)
    skipped: list = field(default_factory=list)     # nodes of the data set the network has no frequency for
    partial: list = field(default_factory=list)     # nodes only some kind of people were asked about, and nobody can say which kind
    same: dict = field(default_factory=dict)        # {node: state} everybody here has: the network is asked about such people only
    weighted: bool = False
    problem: str = ""

    def count(self, verdict: str) -> int:
        return sum(x.verdict == verdict for x in self.pairs)


def both(a: float, b: float, ratio: float) -> float:
    """The share of people who have both things, given how common each is and their odds ratio."""
    if abs(ratio - 1) < 1e-9:
        return a * b
    s = 1 + (a + b) * (ratio - 1)
    return float((s - np.sqrt(max(0.0, s * s - 4 * ratio * (ratio - 1) * a * b))) / (2 * (ratio - 1)))


class Drawn:
    """People drawn from the network, counted in pairs."""

    def __init__(self, net: Network, ids, draws: int = DRAWS, seed: int = 20261223):
        self.net, self.draws, self.seed = net, draws, seed
        self.absent = assumed(net, {})
        self.ids = [i for i in net.topological_order() if i in set(ids) and net.nodes[i].kind == CHANCE and i not in self.absent]
        self.place = {i: k for k, i in enumerate(self.ids)}
        self.states = None          # person, node

    def _draw(self, progress):
        net = self.net.copy()
        for i, e in self.absent.items():                # a risk factor whose rate nobody knows counts as absent, as everywhere
            net.set_table(i, [1.0 if s.name == e["state"] else 0.0 for s in net.nodes[i].states])
        engine, rng, out = Engine(net), np.random.default_rng(self.seed), []
        for k in range(0, self.draws, CHUNK):
            if progress is not None and progress(k, self.draws) is False:
                raise InterruptedError
            m = min(CHUNK, self.draws - k)
            S = engine.sample_cases(m, rng)
            out.append(np.stack([S[i] for i in self.ids], axis=1).astype(np.int8) if self.ids else np.zeros((m, 0), dtype=np.int8))
        self.states = np.concatenate(out)

    def counts(self, among=(), progress=None):
        """(people drawn, how many of them have both things, per pair), among those with the given states."""
        if self.states is None:
            self._draw(progress)
        on = np.ones(len(self.states), dtype=bool)
        for i, s in among:
            on &= self.states[:, self.place[i]] == s
        want = np.array([positive(self.net.nodes[i]) for i in self.ids], dtype=np.int8)
        C = np.zeros((len(self.ids), len(self.ids)))
        V = self.states[on]
        for k in range(0, len(V), 50_000):
            X = (V[k:k + 50_000] == want).astype(np.float32)
            C += X.T @ X
        return len(V), C


def asked_only(p: People, ids) -> tuple[dict, list]:
    """{column: (other column, state)} for the columns that are (nearly) only filled in for people with one state of another column;
    and the columns that are filled in for some kind of people far more often than for others, without such a simple rule."""
    out, odd = {}, []
    known = {i: p.data[i] >= 0 for i in ids}
    for z in ids:
        k = known[z]
        if k.sum() < FEW_EACH or k.mean() > 0.9:
            continue
        best, uneven = None, False
        for y in ids:
            here = k & known[y]
            if y == z or here.sum() < 0.95 * k.sum():
                continue
            v = p.data[y]
            s = int(np.bincount(v[here]).argmax())
            of, others = v == s, known[y] & (v != s)
            if not others.any():
                continue
            asked, spared = (k & of).sum() / of.sum(), (k & others).sum() / others.sum()
            if k.mean() < 0.5 and min(of.sum(), others.sum()) >= FEW and min(asked, spared) < max(asked, spared) / 3:
                uneven = True
            if (v[here] == s).mean() >= 0.9 and spared < 0.1 * asked and (best is None or asked > best[0]):
                best = asked, y, s
        if best is not None:
            out[z] = best[1:]
        elif uneven:
            odd.append(z)
    return out, odd


def _real(p: People, ids, want, on):
    """Per pair, weighted by the survey's weights: the four kinds of people, the squared weights, and the plain number of people."""
    k = len(ids)
    out = {w: [np.zeros((k, k)) for _ in range(5)] for w in ("plain", "fasting")}
    people = np.zeros((k, k))
    weights = {"plain": np.ones(p.n) if p.weight is None else p.weight}
    weights["fasting"] = weights["plain"] if p.fasting is None else p.fasting
    for lo in range(0, p.n, 100_000):
        cut = slice(lo, lo + 100_000)
        V = np.stack([p.data[i][cut] for i in ids], axis=1)
        K = ((V >= 0) & on[cut][:, None]).astype(np.float64)
        X = (V == np.asarray(want)) * K
        people += K.T @ K
        for name, w in weights.items():
            w = w[cut][:, None]
            has, known = X * w, K * w
            t = out[name]
            t[0] += has.T @ X                                   # both
            t[1] += has.T @ (K - X)                             # the first alone
            t[2] += (known - has).T @ X                         # the second alone
            t[3] += (known - has).T @ (K - X)                   # neither
            t[4] += (known * w).T @ K                           # the squared weights
    fast = np.array([i in p.needs_fasting for i in ids])
    use = fast[:, None] | fast[None, :]
    return [np.where(use, f, a) for a, f in zip(out["plain"], out["fasting"])], people


def compare(net: Network, p: People, drawn: Drawn | None = None, progress=None) -> Together:
    """Every pair of columns of one data set, against the network."""
    drawn = drawn if drawn is not None else Drawn(net, p.data)
    out = Together(p.name, p.path, p.n, weighted=p.weight is not None or p.fasting is not None)
    out.skipped = [i for i in p.data if net.nodes[i].kind == CHANCE and i in drawn.absent]
    ids = [i for i in drawn.ids if i in p.data]
    if p.n:
        out.same = {i: int(p.data[i][0]) for i in ids if p.data[i][0] >= 0 and (p.data[i] == p.data[i][0]).all()}
    ids = [i for i in ids if i not in out.same]
    if len(ids) < 2:
        out.problem = "Fewer than two columns to compare"
        return out
    (only, out.partial), same = asked_only(p, ids), tuple(sorted(out.same.items()))
    ids = [i for i in ids if i not in out.partial]
    kinds: dict = {}                # {the kind of people: its pairs}
    for x, a in enumerate(ids):
        for y in range(x + 1, len(ids)):
            among = dict(only[i] for i in (a, ids[y]) if i in only)
            if a not in among and ids[y] not in among:
                kinds.setdefault(tuple(sorted(among.items())), []).append((x, y))
    for among, pairs in kinds.items():
        n, C = drawn.counts(same + among, progress)
        if n >= 1000:
            _pairs(net, p, drawn, ids, among, pairs, n, C, out)
        elif not among:
            out.problem = "The network draws too few people of this kind"
            return out
    if not out.pairs:
        out.problem = "Too few people to compare two things"
    out.pairs.sort(key=lambda x: -abs(x.gap))
    return out


def _pairs(net, p, drawn, ids, among, pairs, n, C, out):
    on = np.ones(p.n, dtype=bool)
    for i, state in among:
        on &= p.data[i] == state
    T, people = _real(p, ids, [positive(net.nodes[i]) for i in ids], on)
    at = [drawn.place[i] for i in ids]
    allow = CLUSTER_ALLOWANCE if p.clustered else 1.0
    for x, y in pairs:
        q = np.array([t[x, y] for t in T[:4]])
        total = q.sum()
        if people[x, y] < FEW or total <= 0:
            continue
        q *= total / T[4][x, y] / allow                         # as if it were a plain sample of this many people
        if min(q[0] + q[1], q[0] + q[2], q[1] + q[3], q[2] + q[3]) < FEW_EACH:
            continue
        c = np.array([C[at[x], at[y]], C[at[x], at[x]] - C[at[x], at[y]], C[at[y], at[y]] - C[at[x], at[y]], 0.0])
        c[3] = n - c[:3].sum()
        if min(c[0] + c[1], c[0] + c[2], c[1] + c[3], c[2] + c[3]) < FEW_EACH:
            continue
        h, g = q + 0.5, c + 0.5
        log = float(np.log(h[0] * h[3] / h[1] / h[2]))
        wide = 1.959964 * float(np.sqrt((1 / h).sum()))
        linked = any(net.arcs[k].used and not net.arcs[k].maybe for k in ((ids[x], ids[y]), (ids[y], ids[x])) if k in net.arcs)
        out.pairs.append(Pair(
            ids[x], ids[y], int(people[x, y]), float((q[0] + q[1]) / q.sum()), float((q[0] + q[2]) / q.sum()),
            float(q[0] / (q[0] + q[1])), float(q[2] / (q[2] + q[3])), float(np.exp(log)), float(np.exp(log - wide)), float(np.exp(log + wide)),
            float(c[0] / (c[0] + c[1])), float(c[2] / (c[2] + c[3])), float(g[0] * g[3] / g[1] / g[2]),
            float((c[0] + c[1]) / n), float((c[0] + c[2]) / n), among, linked))


def pooled(results, name: str = "All data sets") -> Together | None:
    """The pairs over all data sets: the average strength, each data set counted by what it can tell but none for more than 10,000 people.
    Data sets about one kind of people only are left out, since the network was asked another question for them."""
    good = [r for r in results if not r.problem and not r.same]
    if len(good) < 2:
        return None
    by: dict = {}
    for r in good:
        for x in r.pairs:
            by.setdefault((x.a, x.b, x.among), []).append(x)
    out = Together(name, "", sum(r.people for r in good), weighted=any(r.weighted for r in good))
    for (a, b, among), xs in by.items():
        w = np.array([min(x.people, 10_000) for x in xs], dtype=float)
        w /= w.sum()
        mean = lambda f: float((w * np.array([f(x) for x in xs])).sum())            # noqa: E731
        log = mean(lambda x: np.log(x.ratio))
        se = np.array([(np.log(x.high) - np.log(x.low)) / 3.919928 for x in xs])
        # data sets differ by more than chance: the spread between them counts too
        spread = float(np.sqrt((w ** 2 * (se ** 2)).sum() + ((w ** 2 * (np.log([x.ratio for x in xs]) - log) ** 2).sum() if len(xs) > 1 else 0.0)))
        one = xs[0]
        pair = Pair(a, b, sum(x.people for x in xs), mean(lambda x: x.share_a), mean(lambda x: x.share_b), 0.0, 0.0,
                    float(np.exp(log)), float(np.exp(log - 1.96 * spread)), float(np.exp(log + 1.96 * spread)),
                    one.net_with, one.net_without, one.net_ratio, one.net_share_a, one.net_share_b, among, one.linked, len(xs))
        j = both(pair.share_a, pair.share_b, pair.ratio)
        pair.real_with, pair.real_without = j / pair.share_a, (pair.share_b - j) / (1 - pair.share_a)
        said = pair.verdict
        pair.agree = sum(x.verdict == said for x in xs)
        out.pairs.append(pair)
    out.pairs.sort(key=lambda x: -abs(x.gap))
    return out


def among_words(net: Network, x: Pair) -> str:
    return ", ".join(f"{net.nodes[i].name}: {shown_state(net.nodes[i], s)}" if i in net.nodes else "" for i, s in x.among)


def rows(net: Network, results) -> tuple[list, list]:
    """Two sheets: a row per data set, and a row per pair."""
    one = [["Data set", "People", "Pairs", "Fit", "Network too weak", "Network too strong", "Network the other way round", "Too few people to tell", "Note"]]
    two = [["Data set", "First", "Second", "People", "In the network", "Second among those with the first, really", "Network",
            "Second among those without the first, really", "Network", "Odds ratio, really", "95% from", "to", "Odds ratio, network",
            "Among", "Arrow between them", "Share who would be in the wrong place", "Data sets", "of which say the same"]]
    for r in results:
        note = r.problem or ". ".join(f"{words}: " + ", ".join(net.nodes[i].name for i in left if i in net.nodes) for words, left in (
            ("No frequency in the network", r.skipped), ("Only asked of some people", r.partial)) if left)
        one.append([r.name, r.people, len(r.pairs), *(r.count(v) for v in VERDICTS), note])
        for x in r.pairs:
            two.append([r.name, net.nodes[x.a].name, net.nodes[x.b].name, x.people, x.verdict, *(round(v, 4) for v in (
                x.real_with, x.net_with, x.real_without, x.net_without, x.ratio, x.low, x.high, x.net_ratio)),
                among_words(net, x), "yes" if x.linked else "no", round(abs(x.gap), 5), x.sets, x.agree])
    return one, two
