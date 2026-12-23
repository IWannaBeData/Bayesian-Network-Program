"""Test accuracy: the network against tables of real people (or cases), one row each.

People are put in groups by what is known about them (the same age group, smoking, blood pressure, ...). In each group the
share that really has the outcome is counted, the network is asked the same question, and the two are compared. Every table
gets results of its own: two surveys can disagree with each other, and pooling them would hide that."""
from __future__ import annotations

import csv
import gzip
import io
import os
import re
from array import array
from dataclasses import dataclass, field

import numpy as np

from .learn import MISSING, _no_state, encode_value
from .model import CHANCE, ModelError, Network

ENDINGS = (".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".csv.gz", ".tsv.gz", ".txt.gz")
WEIGHTS = ("survey weight", "sample weight", "sampling weight", "case weight")
FASTING = "fasting weight"      # a survey that took fasting blood from only some people has a weight of its own for them
FASTING_COLUMNS = {"high fasting glucose", "high triglycerides", "high ldl cholesterol"}
CLUSTERED = ("stratum", "cluster")
CLUSTER_ALLOWANCE = 1.6         # people sampled by neighborhood tell less than as many picked one by one: a rough allowance
MIN_GROUP = 60                  # a share counted in fewer people than this is too shaky to compare with
MIN_ASKED = 10                  # smaller groups are left out altogether


# ------------------------------------------------------------------ reading
@dataclass
class Table:
    """A file by column. A column is (codes, values): the values it holds and, per row, which one."""
    path: str
    name: str
    header: list
    n: int
    columns: list


def table_name(path: str) -> str:
    base = os.path.basename(path)
    for e in sorted(ENDINGS, key=len, reverse=True):
        if base.lower().endswith(e):
            return base[:-len(e)]
    return base


def files_in(folder: str) -> list[str]:
    """The tables in a folder (not in folders inside it)."""
    try:
        names = sorted(os.listdir(folder), key=str.lower)
    except OSError:
        return []
    return [os.path.join(folder, f) for f in names
            if f.lower().endswith(ENDINGS) and not f.startswith(("~$", ".")) and os.path.isfile(os.path.join(folder, f))]


def _rows(path: str):
    low = path.lower()
    if low.endswith((".xlsx", ".xlsm")):
        from ..io.tabular import read_rows
        yield from read_rows(path, None)
        return
    with open(path, "rb") as f:
        raw = f.read()
    if low.endswith(".gz"):
        raw = gzip.decompress(raw)
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
    del raw
    first = text[:20000].split("\n", 1)[0]
    delim = max(",;\t", key=first.count) if any(first.count(d) for d in ",;\t") else ","
    yield from csv.reader(io.StringIO(text, newline=""), delimiter=delim)


def read(path: str, stop=None) -> Table:
    """A table of any size: a row costs a few bytes per column, not one text object per cell."""
    header, seen, codes, n = None, [], [], 0
    for r in _rows(path):
        if not any(x.strip() for x in r):
            continue
        if header is None:
            header = [x.strip() for x in r]
            seen = [{} for _ in header]
            codes = [array("i") for _ in header]
            continue
        if len(r) < len(header):
            r = r + [""] * (len(header) - len(r))
        for d, c, x in zip(seen, codes, r):
            k = d.get(x)
            if k is None:
                k = d[x] = len(d)
            c.append(k)
        n += 1
        if stop and n % 5000 == 0 and stop():
            raise InterruptedError
    if header is None or not n:
        raise ModelError("There are no rows in this file.")
    return Table(path, table_name(path), header, n, [_small(c, d) for c, d in zip(codes, seen)])


def _small(codes, seen) -> tuple:
    a = np.frombuffer(codes, dtype=np.intc)
    return a.astype(np.uint8 if len(seen) < 256 else np.uint16 if len(seen) < 65536 else np.int32), list(seen)


# ------------------------------------------------------------------ which column is which node
def _plain(text) -> str:
    return re.sub(r"[\s_]+", " ", str(text or "")).strip().lower()


def spans(node) -> list | None:
    """[(from, up to but not including), ...] for a node whose states are ranges of whole numbers, "18 to 24", "25-34", "75 or older"."""
    out = []
    for s in node.states:
        text = _plain(s.name)
        a = re.fullmatch(r"(\d+)\s*(?:to|-|–)\s*(\d+)", text)
        b = re.fullmatch(r"(\d+)\s*(?:\+|(?:or|and) (?:older|over|above|more))", text)
        c = re.fullmatch(r"(?:under|below|less than|younger than) (\d+)", text)
        if a and int(a[1]) <= int(a[2]):
            out.append((float(a[1]), float(a[2]) + 1))
        elif b:
            out.append((float(b[1]), float("inf")))
        elif c:
            out.append((float("-inf"), float(c[1])))
        else:
            return None
    ordered = sorted(out)
    return out if len(out) > 1 and all(x[1] <= y[0] for x, y in zip(ordered, ordered[1:])) else None


def _place(ranges, text) -> int:
    """The range a number lies in, or -1."""
    try:
        x = float(str(text).strip())
    except ValueError:
        return -1
    return next((i for i, (lo, hi) in enumerate(ranges) if lo <= x < hi), -1)


def match(net: Network, header) -> dict[int, tuple]:
    """{column: (node, None)} for a column named like a node, or (node, state) for a yes/no column named like one state of a node
    with several ("Obesity" for the state "obesity" of Body weight, "Short sleep" for the state "short" of Sleep length). A column of
    exact numbers, "Age", goes with the node of the same name and its ranges, "Age group", also beside a column of that name:
    `people` takes the one that fits more people."""
    names, states = {}, {}
    for n in net.nodes.values():
        if n.kind != CHANCE:
            continue
        names.setdefault(_plain(n.id), n.id)
    for n in net.nodes.values():
        if n.kind == CHANCE:
            names[_plain(n.name)] = n.id
    for n in net.nodes.values():
        if n.kind != CHANCE or n.n < 3:
            continue
        first = _plain(n.name).split(" ")[0]
        for i, s in enumerate(n.states):
            for text in {_plain(s.name), _plain(s.label)} - {""}:
                for key in (text, f"{text} {first}", f"{text} {_plain(n.name)}"):
                    states.setdefault(key, set()).add((n.id, i))
    out, used = {}, set()
    for c, h in enumerate(header):
        nid = names.get(_plain(h))
        if nid and nid not in used:
            out[c] = (nid, None)
            used.add(nid)
    for c, h in enumerate(header):
        at = states.get(_plain(h), ())
        if c not in out and len(at) == 1:
            nid, i = next(iter(at))
            if nid not in used:
                out[c] = (nid, i)
    exact = {re.sub(r" (group|groups|band|range)$", "", _plain(n.name)): n.id for n in net.nodes.values() if n.kind == CHANCE and spans(n)}
    for c, h in enumerate(header):
        nid = exact.pop(_plain(h), None) if c not in out else None
        if nid:
            out[c] = (nid, None)
    return out


@dataclass
class People:
    """One table, ready to be compared: per node the state of each person (-1 = not known)."""
    name: str
    path: str
    n: int
    data: dict = field(default_factory=dict)        # node id -> int16 array
    weight: np.ndarray | None = None
    fasting: np.ndarray | None = None
    clustered: bool = False
    matched: dict = field(default_factory=dict)     # column name -> node id
    unread: dict = field(default_factory=dict)      # column name -> some values that fit no state
    needs_fasting: set = field(default_factory=set)


def _numbers(col) -> np.ndarray:
    codes, values = col
    out = np.zeros(len(values))
    for i, v in enumerate(values):
        try:
            x = float(str(v).strip() or 0)
            out[i] = x if 0 < x < float("inf") else 0.0
        except ValueError:
            pass
    return out[codes]


def people(net: Network, t: Table, mapping: dict | None = None) -> People:
    mapping = match(net, t.header) if mapping is None else mapping
    p = People(t.name, t.path, t.n)
    parts: dict = {}
    for c, (nid, state) in mapping.items():
        node = net.nodes.get(nid)
        if node is None or c >= len(t.columns):
            continue
        codes, values = t.columns[c]
        head = t.header[c]
        if state is None:
            ranges = spans(node)
            enc = np.array([e if (e := encode_value(node, v)) >= 0 or not ranges else _place(ranges, v) for v in values], dtype=np.int16)
            bad = [v for v, e in zip(values, enc) if e < 0 and _plain(v) not in MISSING]
        else:
            enc = np.array([_yes_no(v) for v in values], dtype=np.int16)
            bad = [v for v, e in zip(values, enc) if e < 0 and _plain(v) not in MISSING]
        if bad:
            p.unread[head] = bad[:3]
        if not (enc >= 0).any():
            continue
        if state is None and nid in p.data:         # two columns about one thing: the one that says more
            if (enc[codes] >= 0).sum() <= (p.data[nid] >= 0).sum():
                p.unread.pop(head, None)
                continue
            for old in [h for h, i in p.matched.items() if i == nid]:
                p.matched.pop(old)
                p.unread.pop(old, None)
        p.matched[head] = nid
        if _plain(head) in FASTING_COLUMNS:
            p.needs_fasting.add(nid)
        if state is None:
            p.data[nid] = enc[codes]
        else:
            parts.setdefault(nid, {})[state] = enc[codes]
    for nid, columns in parts.items():
        if nid in p.data:
            continue
        node = net.nodes[nid]
        arr = np.full(t.n, -1, dtype=np.int16)
        left = [i for i in range(node.n) if i not in columns]
        if len(left) == 1:                          # "no" to each of the others leaves one state
            arr[np.all([v == 0 for v in columns.values()], axis=0)] = left[0]
        yes = sum((v == 1).astype(np.int16) for v in columns.values())
        for i, v in columns.items():
            arr[(v == 1) & (yes == 1)] = i          # "yes" to two at once is a contradiction: not known
        p.data[nid] = arr
    for c, h in enumerate(t.header):
        k = _plain(h)
        if c in mapping:
            continue
        if k in WEIGHTS and p.weight is None:
            p.weight = _numbers(t.columns[c])
        elif k == FASTING:
            p.fasting = _numbers(t.columns[c])
        elif k in CLUSTERED:
            p.clustered = True
    return p


def choices(tables) -> list[tuple]:
    """[(column, value)] that can narrow the tables to some of their people: columns with 2 to 6 different values."""
    seen = {}
    for t in tables:
        for h, (_codes, values) in zip(t.header, t.columns):
            have = [str(v).strip() for v in values if _plain(v) not in MISSING]
            if h and 0 < len(have) <= 6 and _plain(h) not in CLUSTERED:
                name, got = seen.setdefault(_plain(h), (h, {}))
                got.update({_plain(v): v for v in have if _plain(v) not in got})
    return [(h, v) for _k, (h, got) in sorted(seen.items()) for _p, v in sorted(got.items(), reverse=True) if len(got) > 1]


def meant_for(title: str, tables) -> tuple | None:
    """A network called "People who have diabetes: ..." is about these people only: the column and value that pick them, if the tables
    have one. With several (type 1 and type 2 diabetes), the one with the most people."""
    m = re.match(r"people (?:who have|with) ([^:,(]+)", _plain(title))
    if not m:
        return None
    found = {}
    for t in tables:
        for h, (codes, values) in zip(t.header, t.columns):
            if _plain(h) == m[1].strip() or _plain(h).endswith(" " + m[1].strip()):
                yes = [i for i, v in enumerate(values) if _yes_no(v) == 1]
                if yes:
                    k = _plain(h)
                    found[k] = (found.get(k, (0,))[0] + int(np.isin(codes, yes).sum()), h, values[yes[0]])
    return max(found.values(), key=lambda x: x[0])[1:] if found else None


def only(p: People, t: Table, column: str, value: str) -> People:
    """The people of a table with this value in this column."""
    c = next((k for k, h in enumerate(t.header) if _plain(h) == _plain(column)), None)
    keep = np.zeros(t.n, dtype=bool)
    if c is not None:
        codes, values = t.columns[c]
        same = _yes_no(value)
        keep = np.isin(codes, [i for i, v in enumerate(values) if _plain(v) == _plain(value) or (same >= 0 and _yes_no(v) == same)])
    cut = lambda a: None if a is None else a[keep]              # noqa: E731
    return People(p.name, p.path, int(keep.sum()), {i: a[keep] for i, a in p.data.items()}, cut(p.weight), cut(p.fasting), p.clustered,
                  p.matched, p.unread, p.needs_fasting)


def _yes_no(v) -> int:
    from .learn import FALSE_WORDS, TRUE_WORDS
    s = _plain(v)
    return 1 if s in TRUE_WORDS else 0 if s in FALSE_WORDS else -1


# ------------------------------------------------------------------ what can be tested
def shown_state(node, i: int) -> str:
    s = node.states[i]
    return s.label or s.name


def positive(node) -> int:
    """The state a test is about when none is chosen: "yes", or the first of several."""
    return 1 - _no_state(node) if node.n == 2 else 0


def outcomes(net: Network, sets) -> list[tuple]:
    """[(node id, number of tables, people)] that both the network and a table know, where the table holds people with and without."""
    out = {}
    for p in sets:
        for nid, a in p.data.items():
            node = net.nodes.get(nid)
            if node is None or not (net.ancestors(nid) | net.descendants(nid)):
                continue                    # it stands alone in the network: there is nothing to foresee it from
            known = a >= 0
            m = int(known.sum())
            s = positive(node)
            k = int((a == s).sum())
            if m >= MIN_ASKED and 0 < k < m:
                t, q = out.get(nid, (0, 0))
                out[nid] = (t + 1, q + m)
    return sorted(((i, t, q) for i, (t, q) in out.items()), key=lambda x: (-x[1], -x[2], net.nodes[x[0]].name.lower()))


# ------------------------------------------------------------------ asking the network
class Asker:
    """The network's answers, kept: tables that ask the same question get it answered once."""

    def __init__(self, net: Network):
        from .engine import Engine
        self.net = net
        self.engine = Engine(net)
        self.memo = {}

    def ask(self, evidence: tuple):
        """evidence: ((node id, state index), ...) -> (marginals, usable draws or None), or None when there is no answer."""
        k = tuple(sorted(evidence))
        if k not in self.memo:
            from .sampling import InconsistentEvidence
            ev = {i: {"kind": "hard", "state": self.net.nodes[i].states[s].name} for i, s in k}
            try:
                r = self.engine.infer(ev)
                self.memo[k] = None if r.error else ({i: np.array(m, dtype=float) for i, m in r.marginals.items()},
                                                     float(r.ess) if r.method != "exact" and r.ess else None)
            except (InconsistentEvidence, ModelError):
                self.memo[k] = None
        return self.memo[k]

    def chance(self, evidence: tuple, nid: str, state: int) -> float:
        a = self.ask(evidence)
        m = a[0].get(nid) if a else None
        return float(m[state]) if m is not None and state < len(m) else float("nan")

    def draws(self, evidence: tuple):
        a = self.ask(evidence)
        return a[1] if a else None


def _information(p_t: float, given: np.ndarray, prior: np.ndarray) -> float:
    """How much X tells about the outcome in the network (mutual information), from P(X | outcome) and P(X)."""
    if not 0 < p_t < 1:
        return 0.0
    other = np.clip((prior - p_t * given) / (1 - p_t), 0, 1)

    def part(w, q):
        ok = (q > 0) & (prior > 0)
        return w * float((q[ok] * np.log(q[ok] / prior[ok])).sum())
    return max(0.0, part(p_t, given) + part(1 - p_t, other))


def _tied(a: np.ndarray, b: np.ndarray) -> bool:
    """True when two columns say nearly the same thing (body mass index and body weight)."""
    ok = (a >= 0) & (b >= 0)
    if ok.sum() < 30:
        return False
    x, y = a[ok].astype(int), b[ok].astype(int)
    j = np.zeros((x.max() + 1, y.max() + 1))
    np.add.at(j, (x, y), 1)
    j /= j.sum()
    px, py = j.sum(1), j.sum(0)
    h = [-(q[q > 0] * np.log(q[q > 0])).sum() for q in (px, py)]
    if min(h) <= 0:
        return False
    m = j > 0
    mi = (j[m] * np.log(j[m] / np.outer(px, py)[m])).sum()
    return mi / min(h) > 0.6


def choose(net: Network, p: People, nid: str, state: int, ask: Asker, most: int = 4, allowed=None) -> tuple[list, list]:
    """What is known about each person in this test: (things that differ between people, things that are the same for all of them).
    What comes before the outcome in the network, the most telling first; where the table has none of that, what follows from it.
    `allowed` names the things the person chose instead."""
    before = net.ancestors(nid) - {nid} if allowed is None else set(allowed) - {nid}
    if allowed is None and not before & set(p.data):
        before = net.descendants(nid) - {nid}
    truth = p.data[nid]
    has = truth >= 0
    total = int(has.sum())
    differs, same = [], []
    for i in before:
        a = p.data.get(i)
        if a is None or i not in net.nodes:
            continue
        v = a[has]
        known = v >= 0
        if known.sum() < 0.6 * total:
            continue
        there = np.unique(v[known])
        if len(there) == 1:
            if known.all():
                same.append(i)
            continue
        # a state that always comes with the outcome is part of how the outcome is defined: it would give the answer away
        gives_away = any(((v == s).sum() >= 30 and ((truth[has] == state)[v == s]).mean() > 0.98) for s in there
                         if len(there) == 2)
        if gives_away and allowed is None:
            continue
        differs.append(i)
    start = ask.ask(())
    with_it = ask.ask(((nid, state),))
    if start is None or nid not in start[0]:
        return [], same
    p_t = float(start[0][nid][state])
    if not p_t == p_t:
        return [], same
    worth = {}
    for i in differs:
        q = with_it[0].get(i) if with_it else None
        prior = start[0].get(i)
        if q is None or prior is None or np.isnan(q).any() or np.isnan(prior).any():
            continue
        worth[i] = _information(p_t, q, prior)
    ranked = sorted(worth, key=lambda i: (-worth[i], net.nodes[i].name))
    if allowed is None:
        ranked = [i for i in ranked if worth[i] > 1e-5]
    picked = []
    for i in ranked:
        if len(picked) >= most:
            break
        if allowed is None and any(_tied(p.data[i], p.data[j]) for j in picked):
            continue
        picked.append(i)
    return picked, same


# ------------------------------------------------------------------ comparing
def share(w: np.ndarray, y: np.ndarray, clustered: bool = False):
    """(share, low, high): a weighted share with its 95% range (Wilson, on the number of people the weights leave)."""
    s = w.sum()
    p = float((w * y).sum() / s)
    n = float(s * s / (w * w).sum()) / (CLUSTER_ALLOWANCE if clustered else 1.0)
    z = 1.959964
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return p, float(max(0.0, c - h)), float(min(1.0, c + h))


def ranking(p: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    """Of a person with the outcome and one without: how often the first gets the higher chance (a tie counts half)."""
    values, at = np.unique(p, return_inverse=True)
    a = np.bincount(at, weights=w * y, minlength=len(values))
    b = np.bincount(at, weights=w * (1 - y), minlength=len(values))
    if a.sum() <= 0 or b.sum() <= 0:
        return float("nan")
    return float((a * (np.cumsum(b) - b / 2)).sum() / a.sum() / b.sum())


@dataclass
class Group:
    known: tuple            # ((node id, state index), ...) of the things that differ between people
    people: int
    cases: int
    real: float
    low: float
    high: float
    network: float
    draws: float | None = None
    counted: bool = True    # False: too few people to compare with

    @property
    def inside(self) -> bool:
        return self.low <= self.network <= self.high


@dataclass
class Test:
    """One table, one outcome."""
    name: str
    nid: str
    state: int
    factors: list = field(default_factory=list)
    same: tuple = ()                # ((node id, state index), ...) true of everybody in the table
    groups: list = field(default_factory=list)
    people: int = 0
    left_out: int = 0               # people without a value for the outcome or one of the things known
    cases: int = 0
    real: float = float("nan")
    network: float = float("nan")
    miss: float = float("nan")      # how far the network is off in a group, averaged over people (0.03 = 3 points)
    miss_same: float = float("nan") # the same when everybody is given the average of this table
    ranking: float = float("nan")
    brier: float = float("nan")
    right: float = float("nan")     # how often "more likely than not" is right
    right_same: float = float("nan")    # the same when everybody is given the commoner answer
    weighted: bool = False
    fewest_draws: float | None = None
    problem: str = ""

    @property
    def compared(self) -> list:
        return [g for g in self.groups if g.counted]


def test(net: Network, p: People, nid: str, state: int | None = None, ask: Asker | None = None, factors=None, most: int = 4,
         allowed=None, min_people: int = MIN_ASKED, progress=None) -> Test:
    """Compare the network with one table on one outcome. `factors` fixes what is known about each person; `allowed` limits
    what the program may choose from. `progress(done, of)` may return False to stop."""
    node = net.nodes[nid]
    state = positive(node) if state is None else state
    out = Test(p.name, nid, state)
    if nid not in p.data:
        out.problem = f"This table has no column for {node.name}."
        return out
    ask = ask or Asker(net)
    start = ask.chance((), nid, state)
    if start != start:
        out.problem = f"The network has no number for {node.name} yet."
        return out
    if factors is None:
        factors, same = choose(net, p, nid, state, ask, most, allowed)
    else:
        same = []
    truth = p.data[nid]
    ok = truth >= 0
    for i in list(factors) + same:
        ok = ok & (p.data[i] >= 0)
    use = [nid, *factors]
    w = p.fasting if p.fasting is not None and any(i in p.needs_fasting for i in use) else p.weight
    out.weighted = w is not None
    w = np.ones(p.n) if w is None else w
    ok = ok & (w > 0)
    asked = int((truth >= 0).sum())
    if ok.sum() < MIN_ASKED:
        out.people, out.left_out = int(ok.sum()), asked - int(ok.sum())
        out.problem = f"Only {int(ok.sum()):,} people here have all the values needed."
        return out
    w, y = w[ok], (truth[ok] == state).astype(float)
    out.factors = list(factors)
    out.same = tuple((i, int(p.data[i][ok][0])) for i in same)
    if not 0 < y.sum() < len(y):
        out.people = len(y)
        out.problem = "Everybody or nobody here has it: there is nothing to compare."
        return out
    key = np.zeros(len(y), dtype=np.int64)
    sizes = [net.nodes[i].n for i in factors]
    for i, k in zip(factors, sizes):
        key = key * k + p.data[i][ok]
    combos, at, count = np.unique(key, return_inverse=True, return_counts=True)
    min_people = min(min_people, len(y) // 20 + 1)          # a small file is still ranked person by person
    keep = count >= min_people
    chance = np.full(len(combos), np.nan)
    order = [c for c in np.argsort(-count, kind="stable") if keep[c]]
    for j, c in enumerate(order):
        if progress is not None and progress(j, len(order)) is False:
            raise InterruptedError
        k, known = int(combos[c]), []
        for i, size in zip(reversed(factors), reversed(sizes)):
            known.append((i, k % size))
            k //= size
        known = tuple(reversed(known))
        chance[c] = ask.chance(known + out.same, nid, state)
        if chance[c] != chance[c]:
            continue
        m = at == c
        real, low, high = share(w[m], y[m], p.clustered)
        draws = ask.draws(known + out.same)
        out.groups.append(Group(known, int(count[c]), int(y[m].sum()), real, low, high, float(chance[c]), draws,
                                bool(count[c] >= MIN_GROUP)))
    per = chance[at]
    fine = per == per
    out.people, out.left_out = int(fine.sum()), asked - int(fine.sum())
    if not fine.any():
        out.problem = "The network has no answer for these people."
        return out
    q, y, w, at = per[fine], y[fine], w[fine], at[fine]
    out.cases = int(y.sum())
    out.real = float(np.average(y, weights=w))
    out.network = float(np.average(q, weights=w))
    out.ranking = ranking(q, y, w)
    out.brier = float(np.average((q - y) ** 2, weights=w))
    out.right = float(np.average((q > 0.5) == (y > 0.5), weights=w))
    out.right_same = max(out.real, 1 - out.real)
    few = [g.draws for g in out.groups if g.draws is not None]
    out.fewest_draws = min(few) if few else None
    size = np.bincount(at, weights=w, minlength=len(combos))
    total = off = plain = 0.0
    by_key = {}
    for g in out.groups:
        k = 0
        for (_i, s), z in zip(g.known, sizes):
            k = k * z + s
        by_key[k] = g
    for c in order:
        g = by_key.get(int(combos[c]))
        if g is None or not g.counted:
            continue
        total += size[c]
        off += size[c] * abs(g.network - g.real)
        plain += size[c] * abs(out.real - g.real)
    if total:
        out.miss, out.miss_same = float(off / total), float(plain / total)
    def place(g):
        if not g.known:
            return 0, g.network
        i, s = g.known[0]
        n = net.nodes[i]
        return (int(s == positive(n)) if n.n == 2 else n.n - s), g.network
    out.groups.sort(key=place)
    return out


def group_words(net: Network, known, skip=()) -> str:
    """"Older age, Current smoking"; for a node with several states its state; "none of these" when nothing applies."""
    on = []
    for i, s in known:
        if i in skip:
            continue
        n = net.nodes[i]
        if n.n == 2 and s == positive(n) and _plain(n.states[s].name) in ("yes", "true", "present", "1"):
            on.append(n.name)
        elif n.n == 2 and _plain(n.states[s].name) in ("no", "false", "absent", "0"):
            continue
        else:
            t = shown_state(n, s)
            if _plain(t) in ("neither", "none", "normal"):
                continue
            on.append(f"{n.name}: {t}")
    return ", ".join(on) if on else "none of these"


def report_rows(net: Network, tests) -> tuple[list, list]:
    """Two sheets: a row per table and outcome, and a row per group."""
    name = lambda i: net.nodes[i].name                      # noqa: E731
    one = [["Data set", "Outcome", "People", "Left out (a value is missing)", "Really have it %", "Network says %", "Average miss (points)",
            "Miss if everybody got the average (points)", "Ranks the right person higher %", "Groups compared", "Groups inside the 95% range",
            "Known about each person", "True of everybody here", "Mean squared error", "Survey weights used", "Problem"]]
    two = [["Data set", "Outcome", "Group", "People", "Have it (counted)", "Really have it %", "95% range from %", "to %", "Network says %",
            "Enough people to compare"]]
    r = lambda x, k=100.0, d=2: round(x * k, d) if x == x else ""       # noqa: E731
    for t in tests:
        what = f"{name(t.nid)}: {shown_state(net.nodes[t.nid], t.state)}"
        one.append([t.name, what, t.people, t.left_out, r(t.real), r(t.network), r(t.miss), r(t.miss_same), r(t.ranking, d=1),
                    len(t.compared), sum(g.inside for g in t.compared), ", ".join(name(i) for i in t.factors),
                    group_words(net, t.same) if t.same else "", r(t.brier, 1, 4), "yes" if t.weighted else "no", t.problem])
        for g in t.groups:
            two.append([t.name, what, "; ".join(f"{name(i)}: {shown_state(net.nodes[i], s)}" for i, s in g.known) or "everybody",
                        g.people, g.cases, r(g.real), r(g.low), r(g.high), r(g.network), "yes" if g.counted else "no"])
    return one, two
