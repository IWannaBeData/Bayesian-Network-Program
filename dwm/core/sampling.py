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
* Around a target node, a small share of the draws is spent on purpose on the states that are
  rarely drawn (and weighted back), so that a rare combination the target's answer hangs on is
  seen often enough for the standard error to be trusted.

* A node without a finding below it is averaged over the drawn states of its parents. When a
  parent has a state that is hardly ever drawn, the node's chance given that state is worked
  out as well, and the parent's own estimate of the state (which is good even when the state
  was never drawn) takes the place of how often it happened to be drawn. A rare effect of a
  rare cause then comes out right, link after link down a chain.

A standard error describes the combinations that were drawn. A combination that no sample
contains cannot show in it; the points above are what keeps that case small.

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
ENOUGH = 400.0          # usable draws an answer should rest on; until then a run goes on, up to MORE times as long
TOO_FEW = 100.0         # with fewer than this the answers are not to be trusted, and the program says so
MORE = 10
SMALL = 1 << 14         # the largest table that is looked through for what a finding implies
TILT_TOTAL = 0.3        # share of the draws, over all tilted nodes together, spent on rare states
TILT_EACH = 0.1         # and the most for one node
TILT_NODES = 60         # the most nodes tilted without being asked for by a target
TILT_REACH = 200        # the most nodes that may be moved forward in the order for it
FX_ROWS = 1024          # samples of a batch used for the rare-parent correction
FX_STATES = 4           # the most rare states of one parent that are followed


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
        self.no_matter: dict[str, dict[str, int]] = {}      # finding -> {free parent that changes nothing about it: a state}
        self._implied(inset)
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
        # Target nodes: the free nodes right next to a target are drawn with a tilt towards their
        # rare states (see `step`). A target without a finding below it is estimated from its
        # parents, so those have to be drawn before the weights are final.
        tset = {t for t in (targets or ()) if t in inset and t not in self.fixed and nodes[t].kind == CHANCE}
        kids_of: dict[str, list[str]] = {t: [] for t in tset}
        if tset:
            for i in topo:
                for p in nodes[i].parents:
                    if p in kids_of:
                        kids_of[p].append(i)
        tilt = set()
        moved = set()
        for t in sorted(tset):
            free_parents = [p for p in nodes[t].parents if p not in self.fixed and nodes[p].kind == CHANCE]
            if t in above:
                continue                      # done below, once the children are known
            if free_parents:
                need = set()
                stack = list(free_parents)
                while stack and len(need) + len(moved) <= TILT_REACH:
                    x = stack.pop()
                    if x in first or x in need or x in moved:
                        continue
                    need.add(x)
                    stack.extend(nodes[x].parents)
                if not stack and len(need) + len(moved) <= TILT_REACH:
                    moved |= need
                    tilt.update(free_parents)
        first = first | moved
        self.tilt: dict[str, float] = {}
        self._tilted = tilt                   # around the targets
        self._tilted_more = set()             # around other nodes whose states turned out rare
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
        free_above = [i for i in self.order[:self.n_first] if i in above and i not in self.fixed]
        self.blanket_nodes = [i for i in free_above if i in tset]
        self.count_nodes = [i for i in free_above if i not in tset]
        for i in self.blanket_nodes:
            self._tilt_around(i, self._tilted)
        self._set_tilt()
        self.base: dict[str, list] = {}       # node -> [sum w, sum w^2] at the moment it switched
        self.prev: dict[str, tuple] = {}      # node -> (p, se) from counting, used until new totals exist
        # a node outside the first part is dropped from memory as soon as its last child is drawn
        place = {i: k for k, i in enumerate(self.order)}
        self.free_at: dict[int, list[str]] = {}
        keep = set()                          # needed at the end of the batch for the Markov blanket estimates
        for a in above:
            for c in self.children[a]:
                if c not in first:
                    continue                  # no finding at or below it: not part of the estimate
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
            idle = {p: x for p, x in self.no_matter.get(w, {}).items() if p not in self.fixed}
            free = [p for p in nodes[w].parents if p not in self.fixed and p not in idle]
            if idle:
                self.no_matter[w] = idle
            else:
                self.no_matter.pop(w, None)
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
                # sum w g, sum w^2 g, sum w^2 g^2, largest single w g
                self.acc[i] = [np.zeros(k), np.zeros(k), np.zeros(k), np.zeros(k)]
        # the rare-parent correction
        self._never: dict[str, np.ndarray] = {}   # node -> states its own numbers rule out
        self.hits = {i: np.zeros(nodes[i].n) for i in self.acc}       # sum of w over the samples that drew each state
        self.rare: dict[str, list[int]] = {}      # node -> its states that are drawn too rarely
        self.fx: dict[str, dict] = {}             # child -> {(parent, state): [sum w P(child | that state), sum w]}
        self.place = place
        self.sw = 0.0
        self.sw2 = 0.0
        self.count = 0
        self.ref = None
        self.batches = 0
        self.seconds = 0.0
        self.stop_check = None      # called now and then inside a batch; True abandons the batch
        self.broken = False         # a batch was abandoned half-way: the totals can no longer be used

    def _implied(self, inset):
        """What the findings leave no choice about. When a finding is impossible unless a parent is in one certain state,
        that parent is fixed there too: the answers are the same, and no draw is wasted on states that cannot be. The same
        is then looked for above that parent. Of a finding's other parents, those that make no difference to it (any more)
        are noted, so that it is taken into account at the last parent that does."""
        nodes = self.net.nodes
        line, done = [w for w in self.weighting if w in self.fixed], {}
        while line:
            w = line.pop()
            n = nodes[w]
            free = [p for p in n.parents if p not in self.fixed]
            cards = [nodes[p].n for p in free]
            size = math.prod(cards)
            if not free or size * n.n > SMALL or done.get(w) == len(free):
                continue
            done[w] = len(free)
            grid = D.all_configs(tuple(cards))
            cfg = np.empty((len(grid), len(n.parents)), dtype=np.intp)
            for j, p in enumerate(n.parents):
                cfg[:, j] = self.fixed[p] if p in self.fixed else grid[:, free.index(p)]
            like = np.asarray(D.cond_dist(self.net, self.overrides.get(w, n), cfg))[:, self.fixed[w]].reshape(cards)
            if not like.max() > 0:
                continue                        # impossible: the run says so
            same = {}
            for j, p in enumerate(free):
                a = np.moveaxis(like, j, 0).reshape(cards[j], -1)
                can = np.flatnonzero(a.max(axis=1) > 0)
                if len(can) == 1 and nodes[p].kind == CHANCE and p not in self.soft and cards[j] > 1:
                    self.fixed[p] = int(can[0])
                    self.weighting.add(p)
                    line.append(p)
                    line += [c for c in self.net.children(p) if c in inset and c in self.fixed and c in self.weighting]
                elif np.all(a == a[0]):
                    same[p] = 0
            self.no_matter[w] = same

    def _tilt_around(self, nid, into=None):
        """A node estimated from its Markov blanket: it and its free neighbours above the findings
        get a share of their draws spread evenly over their states."""
        nodes = self.net.nodes
        near = [nid] + list(nodes[nid].parents) + [c for c in self.children[nid] if c in self.above]
        into = self._tilted_more if into is None else into
        into.update(i for i in near if i not in self.fixed and nodes[i].kind == CHANCE)

    def _set_tilt(self):
        both = self._tilted | self._tilted_more
        if len(both) > TILT_NODES:            # too many to share the draws: the targets only
            both = self._tilted
        self.tilt = {}
        if both:
            eps = min(TILT_EACH, TILT_TOTAL / len(both))
            if eps >= 0.001:
                self.tilt = {i: eps for i in both}

    # ------------------------------------------------------------------ one batch
    def _dist(self, nid, S, m, put=None):
        """P(node | its sampled parents) for the first `m` samples; `put` = {parent: state} fixes
        parents at a state instead."""
        n = self.net.nodes[nid]
        if n.kind == DECISION:
            return np.full((m, n.n), 1.0 / n.n)
        src = self.overrides.get(nid, n)
        if n.parents:
            cfg = np.empty((m, len(n.parents)), dtype=np.intp)
            for j, p in enumerate(n.parents):
                if put is not None and p in put:
                    cfg[:, j] = put[p]
                else:
                    cfg[:, j] = S[p][:m]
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
            a[3] *= f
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

    def _fx_add(self, nid, S, m, w):
        """For each rarely drawn state of a parent: what the node would be with the parent in it."""
        n = self.net.nodes[nid]
        k = min(m, FX_ROWS)
        rare = [(j, x) for j in dict.fromkeys(n.parents) for x in self.rare.get(j, ())]
        for j, x in rare:
            e = self.fx.setdefault(nid, {}).get((j, x))
            if e is None:
                e = self.fx[nid][(j, x)] = [np.zeros(n.n), 0.0, np.zeros(n.n), np.ones(n.n)]
            h = self._dist(nid, S, k, put={j: x})
            e[0] += w[:k] @ h
            e[1] += float(w[:k].sum())
            np.maximum(e[2], h.max(axis=0), out=e[2])
            np.minimum(e[3], h.min(axis=0), out=e[3])
            if e[1] <= 4.0 * float(w[:k].sum()):
                # the first few batches: the effect is also looked at together with each rare
                # state of another parent, which the samples themselves hardly ever show
                for j2, x2 in rare:
                    if j2 != j:
                        h = self._dist(nid, S, min(k, 64), put={j: x, j2: x2})
                        np.maximum(e[2], h.max(axis=0), out=e[2])
                        np.minimum(e[3], h.min(axis=0), out=e[3])

    def _add_blanket(self, nid, g, w, w2):
        self._add(nid, g, w, w2)
        a = self.acc[nid]
        np.maximum(a[3], (w[:, None] * g).max(axis=0), out=a[3])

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
                    if self.rare and pid not in self.soft:
                        self._fx_add(pid, S, m, w)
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
                            f *= self._dist(c, S, m, self.no_matter.get(c)) @ self.like[c]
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
            eps = self.tilt.get(nid)
            if eps:
                # a share of the draws goes evenly to every state; the weight puts it right
                T = (1.0 - eps) * P + eps / n.n
                x = self._draw(T, n.n, dtype)
                rows = np.arange(m)
                with np.errstate(divide="ignore"):
                    logw += np.log(P[rows, x]) - np.log(T[rows, x])
                S[nid] = x
            else:
                S[nid] = self._draw(P, n.n, dtype)
            if nid in self.above:
                continue                      # estimated from its Markov blanket, below
            if pending is not None:
                pending.append((nid, P))      # a soft finding with nothing below it
            else:
                self._add(nid, P, w, w2)
                self.hits[nid] += np.bincount(S[nid], weights=w, minlength=n.n)
                if self.rare:
                    self._fx_add(nid, S, m, w)
            for gone in self.free_at.get(pos, ()):
                del S[gone]
        if pending is not None:               # every node belongs to the first part
            w, w2 = self._weights(logw, m)
            for pid, g in pending:
                self._add(pid, g, w, w2)
                if self.rare and pid not in self.soft:
                    self._fx_add(pid, S, m, w)
        if w is not None and w.any():
            for nid in self.order[:self.n_first]:
                if nid not in self.fixed:
                    self.hits[nid] += np.bincount(S[nid], weights=w, minlength=nodes[nid].n)
            for nid in self.blanket_nodes:
                self._add_blanket(nid, self._blanket(nid, S, m), w, w2)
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
                self._tilt_around(nid)
                k = len(self.acc[nid][0])
                self.acc[nid] = [np.zeros(k), np.zeros(k), np.zeros(k), np.zeros(k)]
                self.base[nid] = [self.sw, self.sw2]
            if switch:
                self._set_tilt()
        self.count += m
        self.batches += 1
        if not self.batches & (self.batches - 1) and not getattr(self, "_no_fx", False):
            self._find_rare()
        self.seconds += time.perf_counter() - t0
        return m

    def _find_rare(self):
        """The states that were drawn too rarely to count on (looked at after batch 1, 2, 4, 8, ...)."""
        ess = self.ess
        if not self.sw > 0 or ess <= 0:
            return
        scale = ess / self.sw
        rare = {}
        for nid, h in self.hits.items():
            low = h * scale < MIN_HITS
            if low.any():
                idx = np.flatnonzero(low)
                if len(idx) > FX_STATES:
                    idx = idx[np.argsort(h[idx])[:FX_STATES]]
                rare[nid] = [int(x) for x in idx]
        self.rare = rare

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
            if c not in self.above and c not in self.weighting:
                # No finding at or below this child, so it carries no information about the node.
                # Counting it would be correct on average but lets one rare draw of the child
                # dominate the total, which makes the error bars far too narrow.
                continue
            kids.append(c)
        # An uncertain finding on a child with no finding below it: every state of the child is
        # counted with its share, instead of only the state this sample happened to draw.
        summed = {c for c in kids if c in self.soft and c not in self.above}
        if kids:
            for x in range(n.n):
                S[nid] = np.full(m, x, dtype=keep.dtype)
                f = np.ones(m)
                for c in kids:
                    if c in summed:
                        f *= self._dist(c, S, m) @ self.soft[c]
                    else:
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

    def marginal(self, nid, cache=None):
        """(probabilities, standard errors) of one node from the totals so far."""
        if cache is None:
            cache = {}
        if nid in cache:
            return cache[nid]
        # a corrected node needs its rare parents' answers first; no recursion, chains can be long
        need, stack = [], [nid]
        seen = set()
        while stack:
            x = stack.pop()
            if x in seen or x in cache:
                continue
            seen.add(x)
            need.append(x)
            for (j, _s) in self.fx.get(x, ()):
                stack.append(j)
        need.sort(key=self.place.__getitem__)
        for x in need:
            cache[x] = self._unseen(x, *self._marginal(x, cache))
        return cache[nid]

    def _unseen(self, nid, p, se):
        """A state that no sample has shown is not thereby impossible: in n samples a chance of up to about
        3 / n goes unseen 19 times in 20. Its error is set to 1 / n (n = the effective number of samples), so
        the usual three errors give that bound. States the node's own numbers rule out stay at exactly 0."""
        if nid in self.fixed or not self.sw > 0:
            return p, se
        blank = (p <= 0) & (se <= 0)
        if not blank.any():
            return p, se
        never = self._never.get(nid)
        if never is None:
            n = self.net.nodes[nid]
            never = np.zeros(n.n, dtype=bool)
            try:
                if nid not in self.overrides and D.cpt_size(self.net, n) <= 1 << 16:
                    t = D.full_cpt(self.net, n)
                    never = t.reshape(-1, n.n).max(axis=0) <= 0
            except Exception:      # noqa: BLE001 - cannot tell: treated as possible
                pass
            self._never[nid] = never
        blank &= ~never
        if not blank.any():
            return p, se
        se = se.copy()
        se[blank] = self.sw2 / (self.sw * self.sw)
        return p, se

    def _marginal(self, nid, cache):
        p, se = self._plain(nid)
        fx = self.fx.get(nid)
        if not fx or not self.sw > 0 or not np.isfinite(p).all():
            return p, se
        plain = p
        p = p.copy()
        var = se * se
        moved = {}                            # parent -> the most one of its rare states moves the answer
        for (j, x), (tot, wsum, hi, lo) in fx.items():
            if not wsum > 0:
                continue
            pj, sej = cache[j]
            if not np.isfinite(pj[x]):
                continue
            d = tot / wsum - plain            # what the rare state of the parent changes
            short = pj[x] - self.hits[j][x] / self.sw
            p += short * d
            moved[j] = np.maximum(moved.get(j, 0.0), np.abs(short * d))
            # The average above takes the other parents as they come, whatever this parent is.
            # When they go together with the rare state and also change its effect, that is off
            # by at most the range of the effect over the other parents; it is added in full.
            var = var + (d * sej[x]) ** 2 + (short * (hi - lo)) ** 2
        if len(moved) > 1:
            # Rare states of two parents may be one and the same rare event, which the sum above
            # then counts twice. Everything but the largest part is added to the error in full.
            parts = np.array(list(moved.values()))
            var = var + (parts.sum(axis=0) - parts.max(axis=0)) ** 2
        p = np.maximum(p, 0.0)
        return p, np.sqrt(var)

    def _plain(self, nid):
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
        # When one sample carries a large part of a total, the spread among the samples says too
        # little: the answer would move by that sample's share had it not been drawn. That share
        # is added, so an answer resting on a handful of samples gets a wide error bar.
        lone = a[3] / sw
        return p, np.sqrt(np.maximum(var, 0.0) + lone * lone)

    def worst_relative_error(self, ids=None) -> float:
        """Largest standard error divided by its probability, over the states of the given nodes."""
        worst = 0.0
        cache = {}
        for nid in (ids if ids is not None else self.acc):
            if nid not in self.acc:
                continue
            p, se = self.marginal(nid, cache)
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
                if self.count >= max(cap, MORE * samples if self.sw > 0 and self.ess < ENOUGH else 0):
                    break
                if tolerance is None and self.ess >= ENOUGH:
                    break
                if tolerance is not None and self.sw > 0 and self.ess >= TOO_FEW and self.worst_relative_error(targets) <= tolerance:
                    break
                if seconds is not None and time.perf_counter() - t0 >= seconds:
                    break
            goal = samples if self.count < samples else max(cap, MORE * samples)
            size = min(self.batch, goal - self.count)
            if self.count == 0:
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
                "acc": {k: [a.tolist() for a in v] for k, v in self.acc.items()},
                "hits": {k: v.tolist() for k, v in self.hits.items()},
                "rare": {k: list(v) for k, v in self.rare.items()},
                "fx": {c: [[j, x, e[0].tolist(), e[1], e[2].tolist(), e[3].tolist()] for (j, x), e in d.items()]
                       for c, d in self.fx.items()}}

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
        for k, v in self.acc.items():
            if len(v) < 4:                    # saved by a version without the largest-share total
                v.append(np.zeros(len(v[0])))
        self.count = int(st["count"])
        self.sw, self.sw2 = float(st["sw"]), float(st["sw2"])
        self.ref = st["ref"]
        self.batches = int(st.get("batches", 0))
        self.seconds = float(st.get("seconds", 0.0))
        self.blanket_nodes = list(st["blanket"])
        self.count_nodes = list(st["counting"])
        self.base = {k: list(v) for k, v in st["base"].items()}
        self.prev = {k: (np.array(v[0]), np.array(v[1])) for k, v in st["prev"].items()}
        for i in self.blanket_nodes:
            self._tilt_around(i)
        self._set_tilt()
        if "hits" in st:
            self.hits = {k: np.array(v, dtype=float) for k, v in st["hits"].items()}
            self.rare = {k: [int(x) for x in v] for k, v in st.get("rare", {}).items()}
            self.fx = {c: {(j, int(x)): [np.array(t, dtype=float), float(ws), np.array(hi, dtype=float),
                                         np.array(lo, dtype=float)] for j, x, t, ws, hi, lo in rows}
                       for c, rows in st.get("fx", {}).items()}
        else:
            # saved by a version without the correction: it would compare new draws with old totals
            self.hits = {k: np.zeros(len(v[0])) for k, v in self.acc.items()}
            self.rare, self.fx, self._no_fx = {}, {}, True

    def fill(self, res):
        if self.broken:
            raise ModelError("The run was abandoned half-way through a batch.")
        if not self.sw > 0:
            raise InconsistentEvidence("The evidence is impossible (or too unlikely to sample) under this network.")
        res.log_pe = float(self.ref + math.log(self.sw / self.count))
        res.ess = float(self.ess)
        res.samples = self.count
        cache = {}
        for nid in self.order:
            p, se = self.marginal(nid, cache)
            s = p.sum()
            if s > 0:
                p = p / s
            res.marginals[nid] = p
            res.se[nid] = se
        return res
