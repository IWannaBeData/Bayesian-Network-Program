"""Sampling for networks that are too densely connected for exact inference.

The run works in batches and keeps only running totals, so memory does not grow with the
number of samples. Three things make it better than plain "draw and count":

* Sampled states are stored in one byte each (four when a node has more than 256 states) and
  are thrown away at the end of every batch.
* A probability is estimated by averaging, over the samples, the probability of the state
  given the rest of the sample, instead of counting how often the state was drawn. A state
  with a chance of one in a million then gets a sensible answer from a few thousand samples.
  For a node with no finding below it this is P(node | its sampled parents); for a node with
  findings below it, it is P(node | its sampled Markov blanket).
* Every answer comes with a standard error, so a run can go on until the answers are as
  precise as asked.

The method is likelihood weighting: nodes with findings are fixed, and each sample is weighted
by how likely the findings are given the rest of that sample.
"""
from __future__ import annotations

import math
import time

import numpy as np

from . import definitions as D
from .model import CHANCE, DECISION, UTILITY, ModelError, Network

MAX_BATCH = 20000
MIN_BATCH = 200
MIN_HITS = 100.0


class InconsistentEvidence(ModelError):
    pass


def available_memory_bytes() -> int:
    """Physical memory that is free right now (best effort)."""
    try:
        import ctypes
        import sys
        if sys.platform == "win32":
            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
            st = MS()
            st.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return int(st.ullAvailPhys)
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable"):
                    return int(line.split()[1]) * 1024
    except Exception:       # noqa: BLE001
        pass
    return 4 * 1024 ** 3


class Interrupted(Exception):
    """A batch was abandoned because the run was asked to stop."""


class SamplingRun:
    """A resumable sampling run for one network and one set of findings.

    Call :meth:`step` as often as wanted (each call adds one batch) or :meth:`run` to go on
    until a number of samples or a precision is reached; :meth:`fill` writes the current
    answers into a result object at any time.
    """

    def __init__(self, net: Network, evidence: dict, node_overrides: dict | None = None,
                 ids: set | None = None, rng=None, memory_bytes: float | None = None, targets=None):
        self.net = net
        self.ev = dict(evidence or {})
        self.overrides = node_overrides or {}
        self.rng = rng if rng is not None else np.random.default_rng(12345)
        nodes = net.nodes
        topo = [i for i in net.topological_order()
                if nodes[i].kind != UTILITY and (ids is None or i in ids)]
        inset = set(topo)
        for i in topo:
            for p in nodes[i].parents:
                if p not in inset:
                    raise ModelError("internal: a sampled node's parent is outside the sampled set")
        # how each finding acts
        self.fixed: dict[str, int] = {}       # node -> state index (hard finding or intervention)
        self.soft: dict[str, np.ndarray] = {}
        self.weighting: set[str] = set()      # nodes whose finding contributes to the weight
        for nid, e in self.ev.items():
            if nid not in inset:
                continue
            n = nodes[nid]
            kind = e.get("kind", "hard")
            if kind == "soft":
                lam = np.array(e["likelihood"], dtype=float)
                if len(lam) != n.n:
                    continue
                self.soft[nid] = lam
                self.weighting.add(nid)
                continue
            try:
                si = n.state_index(e.get("state"))
            except ModelError:
                continue
            self.fixed[nid] = si
            if kind != "do" and n.kind == CHANCE:
                self.weighting.add(nid)
        # nodes with a finding below them: their estimate needs the Markov blanket
        above = set()
        stack = [p for w in self.weighting for p in nodes[w].parents]
        while stack:
            x = stack.pop()
            if x in above:
                continue
            above.add(x)
            stack.extend(nodes[x].parents)
        self.above = above
        # order: the findings and everything above them first, so that the weight of a sample
        # is final before the remaining nodes are reached
        first = above | self.weighting
        self.order = [i for i in topo if i in first] + [i for i in topo if i not in first]
        self.n_first = sum(1 for i in topo if i in first)
        self.children: dict[str, list[str]] = {i: [] for i in topo}
        for i in topo:
            for p in nodes[i].parents:
                self.children[p].append(i)
        # A node with a finding below it starts by plain weighted counting, which is cheap. When
        # one of its states turns out to be drawn too rarely for counting to work (fewer than
        # MIN_HITS effective draws), it switches to the Markov blanket estimate for the rest of the
        # run. Target nodes use the Markov blanket estimate from the start.
        tset = set(targets or ())
        free_above = [i for i in self.order[:self.n_first] if i in above and i not in self.fixed]
        self.blanket_nodes = [i for i in free_above if i in tset]
        self.count_nodes = [i for i in free_above if i not in tset]
        self.base: dict[str, list] = {}       # node -> [sum w, sum w^2] at the moment it switched
        self.prev: dict[str, tuple] = {}      # node -> (p, se) from counting, used until new totals exist
        # a node outside the first part is dropped from memory as soon as its last child is drawn
        place = {i: k for k, i in enumerate(self.order)}
        self.free_at: dict[int, list[str]] = {}
        keep = set()                          # needed at the end of the batch for the Markov blanket estimates
        for a in above:
            for c in self.children[a]:
                keep.add(c)
                keep.update(nodes[c].parents)
        for k, i in enumerate(self.order):
            if k < self.n_first or i in self.fixed or i in keep:
                continue
            last = max((place[c] for c in self.children[i]), default=k)
            self.free_at.setdefault(last, []).append(i)
        # look-ahead: a finding is taken into account when the last of its free parents is drawn,
        # so that parent is drawn knowing the finding instead of blindly. Without this a rare
        # cause of an observed effect would almost never be drawn.
        pos = {i: k for k, i in enumerate(self.order)}
        self.like: dict[str, np.ndarray] = {}
        for w in self.weighting:
            if w in self.soft:
                self.like[w] = self.soft[w]
            else:
                v = np.zeros(nodes[w].n)
                v[self.fixed[w]] = 1.0
                self.like[w] = v
        self.owned: dict[str, list[str]] = {}
        self.owner_of: dict[str, str] = {}
        for w in self.weighting:
            free = [p for p in nodes[w].parents if p not in self.fixed]
            if free:
                o = max(free, key=pos.__getitem__)
                self.owned.setdefault(o, []).append(w)
                self.owner_of[w] = o
        # batch size from the memory that may be used
        row = sum(1 if nodes[i].n <= 256 else 4 for i in topo) or 1
        widest = max((nodes[i].n for i in topo), default=2)
        budget = float(memory_bytes) if memory_bytes else 0.25 * available_memory_bytes()
        per_sample = row + 8 * 6 * widest + 64
        self.batch = int(max(MIN_BATCH, min(MAX_BATCH, budget / per_sample)))
        # running totals
        self.acc = {}
        for i in topo:
            if i not in self.fixed:
                k = nodes[i].n
                self.acc[i] = [np.zeros(k), np.zeros(k), np.zeros(k)]     # sum w g, sum w^2 g, sum w^2 g^2
        self.sw = 0.0
        self.sw2 = 0.0
        self.count = 0
        self.ref = None
        self.batches = 0
        self.seconds = 0.0
        self.stop_check = None      # called now and then inside a batch; True abandons the batch
        self.broken = False         # a batch was abandoned half-way: the totals can no longer be used

    # ------------------------------------------------------------------ one batch
    def _dist(self, nid, S, m):
        n = self.net.nodes[nid]
        if n.kind == DECISION:
            return np.full((m, n.n), 1.0 / n.n)
        src = self.overrides.get(nid, n)
        if n.parents:
            cfg = np.empty((m, len(n.parents)), dtype=np.intp)
            for j, p in enumerate(n.parents):
                cfg[:, j] = S[p]
        else:
            cfg = np.zeros((m, 0), dtype=np.intp)
        return D.cond_dist(self.net, src, cfg)

    def _draw(self, P, n_states, dtype):
        if n_states == 2:
            return (self.rng.random(len(P)) * (P[:, 0] + P[:, 1]) >= P[:, 0]).astype(dtype)
        c = np.cumsum(P, axis=1)
        u = self.rng.random(len(P)) * c[:, -1]
        return np.minimum((u[:, None] > c).sum(axis=1), n_states - 1).astype(dtype)

    def _rescale(self, mx):
        f = math.exp(self.ref - mx)
        f2 = f * f
        for a in self.acc.values():
            a[0] *= f
            a[1] *= f2
            a[2] *= f2
        self.sw *= f
        self.sw2 *= f2
        for b in self.base.values():
            b[0] *= f
            b[1] *= f2
        self.ref = mx

    def _add(self, nid, g, w, w2):
        a = self.acc[nid]
        a[0] += w @ g
        wg = w2 @ g
        a[1] += wg
        a[2] += w2 @ (g * g)

    def step(self, m: int | None = None) -> int:
        """Draw one batch of `m` samples (default: the batch size that fits in memory)."""
        t0 = time.perf_counter()
        m = int(min(m or self.batch, self.batch))
        nodes = self.net.nodes
        S = {i: np.full(m, si, dtype=np.uint8 if nodes[i].n <= 256 else np.int32) for i, si in self.fixed.items()}
        logw = np.zeros(m)
        w = w2 = None
        pending = []      # nodes of the first part whose estimate is P(node | parents); added once w is known
        check = self.stop_check
        for pos, nid in enumerate(self.order):
            if check is not None and not pos & 255 and check():
                self.broken = True
                raise Interrupted()
            if pos == self.n_first:
                w, w2 = self._weights(logw, m)
                for pid, g in pending:
                    self._add(pid, g, w, w2)
                pending = None
            n = nodes[nid]
            dtype = np.uint8 if n.n <= 256 else np.int32
            P = self._dist(nid, S, m)
            if nid in self.fixed:
                si = self.fixed[nid]
                if nid in self.weighting and nid not in self.owner_of:
                    with np.errstate(divide="ignore"):
                        logw += np.log(P[:, si])
                continue
            lam = self.soft.get(nid)
            own = self.owned.get(nid)
            if lam is not None or own:
                Q = np.array(P, dtype=float)
                counted = None
                if lam is not None:
                    Q *= lam
                    if nid in self.owner_of:          # its finding was counted at its last free parent
                        counted = Q.sum(axis=1)
                if own:
                    for x in range(n.n):
                        S[nid] = np.full(m, x, dtype=dtype)
                        f = np.ones(m)
                        for c in own:
                            f *= self._dist(c, S, m) @ self.like[c]
                        Q[:, x] *= f
                s = Q.sum(axis=1)
                with np.errstate(divide="ignore", invalid="ignore"):
                    if counted is None:
                        logw += np.log(s)
                    else:
                        logw += np.where(counted > 0, np.log(s) - np.log(counted), -np.inf)
                P = Q / np.maximum(s, 1e-300)[:, None]
                zero = ~(s > 0)
                if zero.any():
                    P[zero] = 1.0 / n.n
            S[nid] = self._draw(P, n.n, dtype)
            if nid in self.above:
                continue                      # estimated from its Markov blanket, below
            if pending is not None:
                pending.append((nid, P))      # a soft finding with nothing below it
            else:
                self._add(nid, P, w, w2)
            for gone in self.free_at.get(pos, ()):
                del S[gone]
        if pending is not None:               # every node belongs to the first part
            w, w2 = self._weights(logw, m)
            for pid, g in pending:
                self._add(pid, g, w, w2)
        if w is not None and w.any():
            for nid in self.blanket_nodes:
                self._add(nid, self._blanket(nid, S, m), w, w2)
            switch = []
            for nid in self.count_nodes:
                a = self.acc[nid]
                k = len(a[0])
                c1 = np.bincount(S[nid], weights=w, minlength=k)
                c2 = np.bincount(S[nid], weights=w2, minlength=k)
                a[0] += c1
                a[1] += c2
                a[2] += c2
                with np.errstate(divide="ignore", invalid="ignore"):
                    hits = np.where(a[1] > 0, a[0] * a[0] / a[1], 0.0)
                if hits.min() < MIN_HITS:
                    switch.append(nid)
            for nid in switch:
                self.prev[nid] = self.marginal(nid)
                self.count_nodes.remove(nid)
                self.blanket_nodes.append(nid)
                k = len(self.acc[nid][0])
                self.acc[nid] = [np.zeros(k), np.zeros(k), np.zeros(k)]
                self.base[nid] = [self.sw, self.sw2]
        self.count += m
        self.batches += 1
        self.seconds += time.perf_counter() - t0
        return m

    def _weights(self, logw, m):
        finite = np.isfinite(logw)
        if not finite.any():
            z = np.zeros(m)
            return z, z
        mx = float(logw[finite].max())
        if self.ref is None:
            self.ref = mx
        elif mx > self.ref + 30.0:
            self._rescale(mx)
        w = np.exp(logw - self.ref)
        w2 = w * w
        self.sw += float(w.sum())
        self.sw2 += float(w2.sum())
        return w, w2

    def _blanket(self, nid, S, m):
        """P(node | every other sampled value), one row per sample."""
        nodes = self.net.nodes
        n = nodes[nid]
        g = np.array(self._dist(nid, S, m), dtype=float)
        lam = self.soft.get(nid)
        if lam is not None:
            g = g * lam
        keep = S[nid]
        rows = np.arange(m)
        kids = []
        for c in self.children[nid]:
            cn = nodes[c]
            if cn.kind != CHANCE:
                continue
            if c in self.fixed and c not in self.weighting:
                continue                      # set by intervention: it no longer depends on its parents
            kids.append(c)
        if kids:
            for x in range(n.n):
                S[nid] = np.full(m, x, dtype=keep.dtype)
                f = np.ones(m)
                for c in kids:
                    f *= self._dist(c, S, m)[rows, S[c]]
                g[:, x] *= f
            S[nid] = keep
        tot = g.sum(axis=1)
        bad = ~(tot > 0)
        if bad.any():
            g[bad] = 0.0
            g[bad, keep[bad]] = 1.0
            tot = np.where(bad, 1.0, tot)
        return g / tot[:, None]

    # ------------------------------------------------------------------ answers
    @property
    def ess(self) -> float:
        return self.sw * self.sw / self.sw2 if self.sw2 > 0 else 0.0

    def marginal(self, nid):
        """(probabilities, standard errors) of one node from the totals so far."""
        n = self.net.nodes[nid]
        if nid in self.fixed:
            p = np.zeros(n.n)
            p[self.fixed[nid]] = 1.0
            return p, np.zeros(n.n)
        a = self.acc[nid]
        sw, sw2 = self.sw, self.sw2
        b = self.base.get(nid)
        if b is not None:
            sw, sw2 = sw - b[0], sw2 - b[1]
            if not sw > 1e-12 * self.sw:
                return self.prev[nid]
        if not sw > 0:
            return np.full(n.n, np.nan), np.full(n.n, np.nan)
        p = a[0] / sw
        var = (a[2] - 2.0 * p * a[1] + p * p * sw2) / (sw * sw)
        return p, np.sqrt(np.maximum(var, 0.0))

    def worst_relative_error(self, ids=None) -> float:
        """Largest standard error divided by its probability, over the states of the given nodes."""
        worst = 0.0
        for nid in (ids if ids is not None else self.acc):
            if nid not in self.acc:
                continue
            p, se = self.marginal(nid)
            ok = p > 0
            if ok.any():
                worst = max(worst, float((se[ok] / p[ok]).max()))
        return worst

    def run(self, samples: int, tolerance: float | None = None, targets=None, max_samples: int | None = None,
            seconds: float | None = None, progress=None, stop=None):
        """Sample until `samples` are drawn and, when a tolerance is given, until every state of
        the target nodes is known to within that fraction of itself (or a limit is reached)."""
        t0 = time.perf_counter()
        cap = max(samples, max_samples or samples)
        while True:
            if stop is not None and stop():
                break
            if self.count >= samples:
                if tolerance is None or self.count >= cap:
                    break
                if self.sw > 0 and self.worst_relative_error(targets) <= tolerance:
                    break
                if seconds is not None and time.perf_counter() - t0 >= seconds:
                    break
            goal = samples if self.count < samples else cap
            size = min(self.batch, goal - self.count)
            if self.count == 0 and self.count_nodes:
                size = min(size, max(1000, samples // 10))     # a short first batch shows which nodes need more care
            try:
                self.step(size)
            except Interrupted:
                break
            if progress is not None:
                progress(self)
        return self

    # ------------------------------------------------------------------ saving a run that is not finished
    def get_state(self) -> dict:
        """Everything needed to go on later from where this run stands (plain lists and numbers)."""
        return {"count": self.count, "sw": self.sw, "sw2": self.sw2, "ref": self.ref, "batches": self.batches,
                "seconds": self.seconds, "order": list(self.order),
                "evidence": sorted(self.fixed.items()) + sorted((k, v.tolist()) for k, v in self.soft.items()),
                "blanket": list(self.blanket_nodes), "counting": list(self.count_nodes),
                "base": {k: list(v) for k, v in self.base.items()},
                "prev": {k: [v[0].tolist(), v[1].tolist()] for k, v in self.prev.items()},
                "acc": {k: [a.tolist() for a in v] for k, v in self.acc.items()}}

    def set_state(self, st: dict):
        """Continue a saved run. Refused when the run was for another network or other findings."""
        mine = sorted(self.fixed.items()) + sorted((k, v.tolist()) for k, v in self.soft.items())
        theirs = [(k, v) for k, v in st.get("evidence", [])]
        if list(st.get("order", [])) != list(self.order) or [list(x) for x in mine] != [list(x) for x in theirs]:
            raise ModelError("The saved run belongs to a different network or different findings.")
        acc = st["acc"]
        if set(acc) != set(self.acc) or any(len(acc[k][0]) != len(self.acc[k][0]) for k in acc):
            raise ModelError("The saved run belongs to a different network.")
        self.acc = {k: [np.array(a, dtype=float) for a in v] for k, v in acc.items()}
        self.count = int(st["count"])
        self.sw, self.sw2 = float(st["sw"]), float(st["sw2"])
        self.ref = st["ref"]
        self.batches = int(st.get("batches", 0))
        self.seconds = float(st.get("seconds", 0.0))
        self.blanket_nodes = list(st["blanket"])
        self.count_nodes = list(st["counting"])
        self.base = {k: list(v) for k, v in st["base"].items()}
        self.prev = {k: (np.array(v[0]), np.array(v[1])) for k, v in st["prev"].items()}

    def fill(self, res):
        if self.broken:
            raise ModelError("The run was abandoned half-way through a batch.")
        if not self.sw > 0:
            raise InconsistentEvidence("The evidence is impossible (or too unlikely to sample) under this network.")
        res.log_pe = float(self.ref + math.log(self.sw / self.count))
        res.ess = float(self.ess)
        res.samples = self.count
        for nid in self.order:
            p, se = self.marginal(nid)
            s = p.sum()
            if s > 0:
                p = p / s
            res.marginals[nid] = p
            res.se[nid] = se
        return res
