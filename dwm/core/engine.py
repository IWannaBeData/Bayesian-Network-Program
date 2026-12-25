"""Inference engine.

Exact answers come from a junction tree (clique tree) built once per network structure and
reused for every change of evidence. When a network is too densely connected for exact
inference within the memory limit, the engine falls back to likelihood-weighted sampling
and says so in the result. A node with a great many causes is no reason to: when its chance comes
from one number for each arrow it is taken apart (see waves.py), and the answers stay exact.
"""
from __future__ import annotations

import copy
import heapq
import math

import numpy as np

from . import definitions as D
from . import waves as W
from .gaps import assumed, evidence_waits, unknown_ids, waiting_words
from .model import CHANCE, DECISION, DEF_EFFECTS, DEF_EXPR, DEF_NOISY, UTILITY, ModelError, Network, Node
from .sampling import TOO_FEW, InconsistentEvidence, SamplingRun, available_memory_bytes


TOO_LARGE = "The network is too large to work this out exactly."
TABLE = 30_000          # a table with more cells than this is worth avoiding (about 14 causes that are there or not)
WAVE_CELLS = 6e6        # the most cells, all together, when nodes are taken apart; beyond that sampling is quicker
UNSURE = 1e-10          # what is left after everything has cancelled out, as a part of it: below this the digits run out


class TooComplex(Exception):
    pass


class Unsure(Exception):
    """The answer is so small a difference of large numbers that its digits cannot be relied on."""


def system_memory_bytes() -> int:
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
            return int(st.ullTotalPhys)
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal"):
                    return int(line.split()[1]) * 1024
    except Exception:       # noqa: BLE001
        pass
    return 8 * 1024 ** 3


class Result:
    """Posterior probabilities for every node, plus how they were obtained."""

    def __init__(self):
        self.marginals: dict[str, np.ndarray] = {}
        self.log_pe = 0.0             # log probability of the evidence
        self.method = "exact"         # "exact" | "sampling" | "mixed"
        self.exact_ids: set[str] = set()
        self.ess = 0.0                # effective sample size (sampling)
        self.samples = 0
        self.se: dict[str, np.ndarray] = {}   # standard error of each sampled probability
        self.scope = "all"            # "all" | "targets" (only what the targets and findings depend on)
        self.partial = False          # a sampled answer shown while the run is still going
        self.error = ""
        self.problem = ""             # some nodes have no answer, because this is wrong with a definition
        self.treewidth = 0
        self.total_table = 0
        self._comp = None
        self._psi = None

    def __getitem__(self, id):
        return self.marginals[id]

    @property
    def weak(self) -> str:
        """Why sampled answers are not to be trusted; "" when they rest on enough draws."""
        if self.method == "exact" or not self.samples or self.ess >= TOO_FEW:
            return ""
        return (f"These findings hardly ever occur together in this network: of {self.samples:,} simulated cases only about "
                f"{max(1, round(self.ess)):,} could be used. The estimated answers can be far off. Remove a finding, or use Analyze > "
                "Calculate until precise.")

    def to_dict(self) -> dict:
        """The answers as plain lists, for keeping them in the file (see dwm.io.native)."""
        return {"method": self.method, "scope": self.scope, "samples": self.samples, "ess": self.ess,
                "log_pe": self.log_pe, "error": self.error, "treewidth": self.treewidth,
                "exact_ids": sorted(self.exact_ids) if len(self.exact_ids) != len(self.marginals) else "all",
                "marginals": {k: [float(x) for x in v] for k, v in self.marginals.items()},
                "se": {k: [float(x) for x in v] for k, v in self.se.items()}}

    @classmethod
    def from_dict(cls, d: dict) -> "Result":
        r = cls()
        r.method = d.get("method", "sampling")
        r.scope = d.get("scope", "all")
        r.samples = int(d.get("samples", 0))
        r.ess = float(d.get("ess", 0.0))
        r.log_pe = float(d.get("log_pe", 0.0))
        r.error = d.get("error", "")
        r.treewidth = int(d.get("treewidth", 0))
        r.marginals = {k: np.array(v, dtype=float) for k, v in d.get("marginals", {}).items()}
        r.se = {k: np.array(v, dtype=float) for k, v in d.get("se", {}).items()}
        ex = d.get("exact_ids", [])
        r.exact_ids = set(r.marginals) if ex == "all" else set(ex)
        return r

    def dist(self, net: Network, id: str) -> dict:
        n = net.nodes[id]
        return dict(zip(n.state_names, (float(x) for x in self.marginals[id])))

    def family(self, id: str) -> np.ndarray | None:
        """Joint posterior of a node with its parents, shape (*parent_cards, n). Exact results only."""
        if self._comp is None or id not in self._comp.family_info:
            return None
        return self._comp.family_marginal(self._psi, id)

    def joint(self, ids: list[str]) -> np.ndarray | None:
        """Joint posterior of nodes that share a clique (e.g. the parents of a utility node)."""
        if self._comp is None:
            return None
        return self._comp.joint_marginal(self._psi, ids)


# --------------------------------------------------------------------- compiled junction tree

def _pays(table: int, small: int) -> bool:
    """Is it better to take a node apart (so many cells in the small tables) than to write its table down?"""
    return table > D.MAX_FULL_CPT or table > max(TABLE, 4 * small)


class Compiled:
    def __init__(self, net: Network, ids: list[str], max_total: float, decompose: bool = True, waves: dict | None = None):
        """`waves`: take nodes with many causes apart, {node: at least so many waves} (see waves.py)."""
        self.net = net
        self.waves: dict[str, W.Shape] = {}
        self.helpers = set()       # their helper variables
        self.plain = None          # the same with whole tables, once it was asked for (False: too large)
        self.ids = list(ids)
        self.var_of: dict[str, int] = {}
        self.card: list[int] = []
        self.specs = []            # (kind, node_id, raw_vars, extra)
        self.family_info: dict[str, int] = {}     # node id -> factor index holding its full family
        self.util_factor: dict[str, int] = {}
        self.max_total = max_total
        idset = set(ids)
        for i in ids:
            n = net.nodes[i]
            self.var_of[i] = len(self.card)
            self.card.append(1 if n.kind == UTILITY else n.n)
        self.n_node_vars = len(self.card)
        for i in ids:
            n = net.nodes[i]
            v = self.var_of[i]
            if n.kind == DECISION:
                self.specs.append(("decision", i, [v], None))
                continue
            for p in n.parents:
                if p not in idset:
                    raise ModelError("internal: parent missing from compiled set")
            pv = [self.var_of[p] for p in n.parents]
            if n.kind == UTILITY:
                self.util_factor[i] = len(self.specs)
                self.specs.append(("utility", i, pv + [v], None))
                continue
            size = D.cpt_size(net, n)
            if decompose and n.def_type == DEF_NOISY and len(pv) >= 2 and (len(pv) > 5 or size > 4096):
                prev = None
                for k, p in enumerate(pv):
                    last = k == len(pv) - 1
                    if last:
                        acc = v
                    else:
                        acc = len(self.card)
                        self.card.append(n.n)
                    vars_ = ([p, acc] if prev is None else [prev, p, acc])
                    self.specs.append(("chain", i, vars_, k))
                    prev = acc
            elif waves is not None and self._apart(n, pv, v, size, waves.get(i, 0)):
                pass
            else:
                if size > D.MAX_FULL_CPT:
                    raise TooComplex(f"{n.name}: its table alone has {size:,} entries")
                self.family_info[i] = len(self.specs)
                self.specs.append(("cpt", i, pv + [v], None))
        self.nv = len(self.card)
        self._build_tree()
        self.arrays = [None] * len(self.specs)
        self.base = [None] * len(self.cliques)
        self.param_rev = -1

    # ---- structure
    def _apart(self, n: Node, pv: list, v: int, size: int, least: int) -> bool:
        """A node with many causes as one small table for each of them, tied together by a helper variable."""
        shape = W.shape_of(self.net, n, least)
        if shape is None or not _pays(size, sum(shape.size * math.prod(self.card[pv[j]] for j in g) for g in shape.about)):
            return False
        k = len(self.card)
        self.card.append(shape.size)
        self.helpers.add(k)
        for j, g in enumerate(shape.about):
            self.specs.append(("cause", n.id, [pv[i] for i in g] + [k], j))
        self.specs.append(("out", n.id, [k, v], None))
        self.waves[n.id] = shape
        return True

    def _build_tree(self):
        nv = self.nv
        card = self.card
        adj = [set() for _ in range(nv)]
        for _, _, vars_, _ in self.specs:
            for a in vars_:
                for b in vars_:
                    if a != b:
                        adj[a].add(b)
        logc = [math.log(c) for c in card]
        use_fill = nv <= 1500

        def score(v):
            nb = adj[v]
            w = logc[v] + sum(logc[u] for u in nb)
            if not use_fill:
                return (w, len(nb))
            if v in self.helpers and len(nb) > 40:
                return (len(nb) ** 2 // 2, w)           # (not worth counting: its turn comes when fewer are left)
            fill = 0
            nbl = list(nb)
            for i in range(len(nbl)):
                ai = adj[nbl[i]]
                for j in range(i + 1, len(nbl)):
                    if nbl[j] not in ai:
                        fill += 1
            return (fill, w)

        stamp = [0] * nv
        heap = [(score(v), 0, v) for v in range(nv)]
        heapq.heapify(heap)
        alive = [True] * nv
        order, nb_at = [], {}
        total = 0.0
        max_w = 0.0
        while heap:
            sc, st, v = heapq.heappop(heap)
            if not alive[v] or st != stamp[v]:
                continue
            cur = score(v)
            if cur > sc:
                stamp[v] += 1
                heapq.heappush(heap, (cur, stamp[v], v))
                continue
            nb = adj[v]
            w = logc[v] + sum(logc[u] for u in nb)
            max_w = max(max_w, w)
            total += math.exp(min(w, 700.0))
            if total > self.max_total:
                raise TooComplex(f"exact inference would need tables with more than {self.max_total:,.0f} entries")
            alive[v] = False
            order.append(v)
            nb_at[v] = set(nb)
            nbl = list(nb)
            for i in range(len(nbl)):
                a = nbl[i]
                adj[a].discard(v)
                for j in range(i + 1, len(nbl)):
                    b = nbl[j]
                    if b not in adj[a]:
                        adj[a].add(b)
                        adj[b].add(a)
            for u in nbl:
                stamp[u] += 1
                heapq.heappush(heap, (score(u), stamp[u], u))
        pos = {v: i for i, v in enumerate(order)}
        self.pos = pos
        cliques, parent, clique_of = [], [], {}
        for v in reversed(order):
            nb = nb_at[v]
            if not nb:
                cliques.append({v})
                parent.append(-1)
                clique_of[v] = len(cliques) - 1
            else:
                j = min(nb, key=pos.__getitem__)
                k = clique_of[j]
                if len(cliques[k]) == len(nb):
                    cliques[k].add(v)
                    clique_of[v] = k
                else:
                    cliques.append(nb | {v})
                    parent.append(k)
                    clique_of[v] = len(cliques) - 1
        self.cliques = [tuple(sorted(c)) for c in cliques]
        self.parent = parent
        nc = len(self.cliques)
        self.shape = [tuple(card[v] for v in c) for c in self.cliques]
        self.size = [int(np.prod(s)) for s in self.shape]
        self.total_table = int(sum(self.size))
        self.treewidth = max((len(c) for c in self.cliques), default=1) - 1
        # factor placement
        self.factor_clique, self.factor_perm, self.factor_shape = [], [], []
        self.clique_factors = [[] for _ in range(nc)]
        for fi, (_, _, vars_, _) in enumerate(self.specs):
            first = min(vars_, key=pos.__getitem__)
            c = clique_of[first]
            perm = sorted(range(len(vars_)), key=lambda i: vars_[i])
            svars = [vars_[i] for i in perm]
            cpos = {v: i for i, v in enumerate(self.cliques[c])}
            shp = [1] * len(self.cliques[c])
            for v in svars:
                shp[cpos[v]] = card[v]
            self.factor_clique.append(c)
            self.factor_perm.append(perm)
            self.factor_shape.append(tuple(shp))
            self.clique_factors[c].append(fi)
        # smallest clique for each variable
        self.var_clique = [-1] * nv
        best = [math.inf] * nv
        for ci, c in enumerate(self.cliques):
            for v in c:
                if self.size[ci] < best[v]:
                    best[v] = self.size[ci]
                    self.var_clique[v] = ci
        self.var_axis = [self.cliques[self.var_clique[v]].index(v) for v in range(nv)]
        self.var_shape = []
        for v in range(nv):
            shp = [1] * len(self.cliques[self.var_clique[v]])
            shp[self.var_axis[v]] = card[v]
            self.var_shape.append(tuple(shp))
        # separators
        self.sum_axes = [()] * nc           # axes of clique c summed out to reach its separator with parent
        self.shape_in_parent = [()] * nc
        self.parent_sum_axes = [()] * nc    # axes of the parent summed out to reach the same separator
        self.shape_in_self = [()] * nc
        self.sep = [()] * nc
        for c in range(nc):
            p = parent[c]
            if p < 0:
                continue
            pc = set(self.cliques[p])
            cc = self.cliques[c]
            sep = tuple(v for v in cc if v in pc)
            self.sep[c] = sep
            sset = set(sep)
            self.sum_axes[c] = tuple(i for i, v in enumerate(cc) if v not in sset)
            self.parent_sum_axes[c] = tuple(i for i, v in enumerate(self.cliques[p]) if v not in sset)
            self.shape_in_parent[c] = tuple(card[v] if v in sset else 1 for v in self.cliques[p])
            self.shape_in_self[c] = tuple(card[v] if v in sset else 1 for v in cc)
        self.signed = [bool(self.helpers & set(c)) for c in self.cliques]        # its table has waves in it
        self.wavy = [bool(self.helpers & set(s)) for s in self.sep]              # so has what it passes on

    # ---- numbers
    def factor_array(self, fi: int, node: Node | None = None) -> np.ndarray:
        kind, nid, vars_, extra = self.specs[fi]
        n = node if node is not None else self.net.nodes[nid]
        if kind == "cpt":
            raw = D.full_cpt(self.net, n) if node is None else \
                D.cond_dist(self.net, n, D.all_configs(D.parent_cards(self.net, n))).reshape(
                    D.parent_cards(self.net, n) + (n.n,))
        elif kind == "decision":
            raw = np.full(n.n, 1.0 / n.n)
        elif kind == "utility":
            raw = np.ones(D.parent_cards(self.net, n) + (1,))
        elif kind in ("cause", "out"):
            out, each = self._waves_of(n)
            raw = out if kind == "out" else each[extra]
        else:
            raw = self._chain(n)[extra]
        return np.transpose(raw, self.factor_perm[fi])

    def _chain(self, n: Node):
        cache = getattr(n, "_chain_cache", None)
        if cache is not None and cache[0] == self.net.param_rev and cache[2] is n.noisy:
            return cache[1]
        ch = D.noisy_chain(self.net, n)
        n._chain_cache = (self.net.param_rev, ch, n.noisy)
        return ch

    def _waves_of(self, n: Node):
        cache = getattr(n, "_wave_cache", None)
        shape = self.waves[n.id]
        if cache is not None and cache[0] == self.net.param_rev and cache[2] is n.effects and cache[3] is shape:
            return cache[1]
        got = W.factors(self.net, n, shape)
        n._wave_cache = (self.net.param_rev, got, n.effects, shape)
        return got

    def load_params(self):
        if self.param_rev == self.net.param_rev:
            return
        for fi in range(len(self.specs)):
            self.arrays[fi] = self.factor_array(fi)
        for c in range(len(self.cliques)):
            self.base[c] = self._potential(c, None)
        self.param_rev = self.net.param_rev

    def _potential(self, c: int, overrides) -> np.ndarray:
        psi = np.ones(self.shape[c])
        for fi in self.clique_factors[c]:
            arr = self.arrays[fi] if not overrides or fi not in overrides else overrides[fi]
            psi = psi * arr.reshape(self.factor_shape[fi])
        return psi

    # ---- evidence handling
    def evidence_inputs(self, evidence: dict):
        """Likelihood vector per variable and factor overrides for interventions."""
        like, overrides = {}, {}
        net = self.net
        for nid, ev in evidence.items():
            if nid not in self.var_of:
                continue
            n = net.nodes[nid]
            v = self.var_of[nid]
            kind = ev.get("kind", "hard")
            if kind == "soft":
                vec = np.array(ev["likelihood"], dtype=float)
                if len(vec) != n.n:
                    raise ModelError(f"The uncertain finding on {n.name} has {len(vec)} numbers for {n.n} states.")
                like[v] = vec
                continue
            si = n.state_index(ev.get("state"))
            vec = np.zeros(n.n)
            vec[si] = 1.0
            like[v] = vec
            if kind == "do" and n.kind == CHANCE:
                for fi, (fk, fid, vars_, extra) in enumerate(self.specs):
                    if fid != nid or fk not in ("cpt", "chain", "out"):
                        continue
                    if vars_[-1] != v:        # earlier links of a noisy chain: leave as they are
                        continue
                    shp = [self.card[x] for x in vars_]
                    raw = np.zeros(shp)
                    raw[(0,) if fk == "out" else ..., si] = 1.0         # (the first state of a helper: whatever the causes)
                    overrides[fi] = np.transpose(raw, self.factor_perm[fi])
        return like, overrides

    def node_overrides(self, nodes: dict[str, Node]) -> dict:
        """Factor overrides that replace the definitions of some nodes (uncertainty runs)."""
        out = {}
        for fi, (fk, fid, _, _) in enumerate(self.specs):
            if fid in nodes and fk in ("cpt", "chain", "cause", "out"):
                if fk == "chain":
                    nodes[fid]._chain_cache = None
                out[fi] = self.factor_array(fi, nodes[fid])
        return out

    # ---- propagation
    def propagate(self, like: dict, overrides=None, mode: str = "sum"):
        self.load_params()
        if self.waves:
            assert mode == "sum"
            return self._propagate_waves(like, overrides)
        nc = len(self.cliques)
        psi = [None] * nc
        touched = set()
        if overrides:
            for fi in overrides:
                touched.add(self.factor_clique[fi])
        by_clique = {}
        for v, vec in like.items():
            by_clique.setdefault(self.var_clique[v], []).append(v)
        for c in range(nc):
            p = self._potential(c, overrides) if c in touched else self.base[c].copy()
            for v in by_clique.get(c, ()):
                p *= like[v].reshape(self.var_shape[v])
            psi[c] = p
        up = [None] * nc
        logz = 0.0
        reduce_ = np.sum if mode == "sum" else np.max
        parent = self.parent
        for c in range(nc - 1, -1, -1):
            p = parent[c]
            if p < 0:
                s = float(psi[c].sum() if mode == "sum" else psi[c].max())
                if not s > 0:
                    raise InconsistentEvidence("The evidence is impossible under this network "
                                               "(its probability is zero).")
                logz += math.log(s)
                continue
            m = reduce_(psi[c], axis=self.sum_axes[c]) if self.sum_axes[c] else psi[c].copy()
            s = float(m.sum())
            if not s > 0:
                raise InconsistentEvidence("The evidence is impossible under this network "
                                           "(its probability is zero).")
            m = m / s
            logz += math.log(s)
            up[c] = m
            psi[p] *= m.reshape(self.shape_in_parent[c])
        if mode != "sum":
            return psi, logz
        for c in range(nc):
            p = parent[c]
            if p < 0:
                continue
            down = psi[p].sum(axis=self.parent_sum_axes[c]) if self.parent_sum_axes[c] else psi[p]
            with np.errstate(divide="ignore", invalid="ignore"):
                down = np.where(up[c] > 0, down / up[c], 0.0)
            ds = down.sum()
            if ds > 0:
                down = down / ds
            psi[c] *= down.reshape(self.shape_in_self[c])
        return psi, logz

    def _propagate_waves(self, like: dict, overrides=None):
        """The same for tables with waves in them, which are complex numbers and cancel out in the end. Next to every message
        goes the sum of what was added up for it, sign or no sign: how many digits were lost shows in how much larger that is."""
        nc, parent = len(self.cliques), self.parent
        by_clique, touched = {}, {self.factor_clique[fi] for fi in overrides or ()}
        for v, vec in like.items():
            by_clique.setdefault(self.var_clique[v], []).append(v)
        own, kids = [None] * nc, [[] for _ in range(nc)]
        for c in range(nc):
            t = self._potential(c, overrides) if c in touched else self.base[c]
            for v in by_clique.get(c, ()):
                t = t * like[v].reshape(self.var_shape[v])
            own[c] = t
            if parent[c] >= 0:
                kids[parent[c]].append(c)
        psi = list(own)
        much = [np.abs(t) if self.signed[c] else None for c, t in enumerate(own)]      # None: nothing below it has a sign
        up, down, gone = [None] * nc, [None] * nc, [False] * nc
        logz = 0.0
        impossible = "The evidence is impossible under this network (its probability is zero)."
        for c in range(nc - 1, -1, -1):
            p, axes, a = parent[c], self.sum_axes[c], much[c]
            if p < 0:
                s = float(psi[c].sum().real)
                all_ = s if a is None else float(a.sum())
                if not all_ > 0:
                    raise InconsistentEvidence(impossible)
                if not s > UNSURE * all_:
                    raise Unsure()
                logz += math.log(s)
                continue
            m = psi[c].sum(axis=axes) if axes else psi[c]
            if a is None:
                s = float(m.sum())
            else:
                a = a.sum(axis=axes) if axes else a
                s = float(a.max())
                if not self.wavy[c]:                    # when all waves are added up a real number is left
                    m = m.real
                gone[c] = bool(((np.abs(m) <= 1e-60 * a) & (a > 0)).any())
            if not s > 0:
                raise InconsistentEvidence(impossible)
            logz += math.log(s)
            up[c] = (m / s).reshape(self.shape_in_parent[c])
            if a is not None and much[p] is None:
                much[p] = psi[p]
            if much[p] is not None:
                much[p] = much[p] * (up[c] if a is None else (a / s).reshape(self.shape_in_parent[c]))
            psi[p] = psi[p] * up[c]
        for c in range(nc):
            p = parent[c]
            if p < 0:
                continue
            axes = self.parent_sum_axes[c]
            if gone[c]:                                 # it cancelled out there: what the others say cannot be had by dividing
                d = own[p] if down[p] is None else own[p] * down[p]
                for k in kids[p]:
                    if k != c:
                        d = d * up[k]
                d = d.sum(axis=axes) if axes else d
            else:
                with np.errstate(divide="ignore", invalid="ignore"):
                    d = np.where(up[c] != 0, (psi[p].sum(axis=axes, keepdims=True) if axes else psi[p]) / up[c], 0.0)
            if not self.wavy[c]:
                d = d.real
            s = float(np.abs(d).max())
            down[c] = (d / s if s > 0 else d).reshape(self.shape_in_self[c])
            psi[c] = psi[c] * down[c]
        return psi, logz

    def _plain(self, m: np.ndarray) -> np.ndarray:
        """What is left when the waves have been added up: a real number that is not below 0."""
        return np.maximum(m.real, 0.0) if self.waves else m

    def var_marginal(self, psi, v: int) -> np.ndarray:
        b = psi[self.var_clique[v]]
        ax = self.var_axis[v]
        axes = tuple(i for i in range(b.ndim) if i != ax)
        m = self._plain(b.sum(axis=axes) if axes else b.copy())
        s = m.sum()
        return m / s if s > 0 else np.full(len(m), 1.0 / len(m))

    def family_marginal(self, psi, nid: str) -> np.ndarray:
        fi = self.family_info[nid]
        return self._factor_marginal(psi, fi)

    def _factor_marginal(self, psi, fi: int) -> np.ndarray:
        c = self.factor_clique[fi]
        vars_ = self.specs[fi][2]
        vs = set(vars_)
        b = psi[c]
        axes = tuple(i for i, v in enumerate(self.cliques[c]) if v not in vs)
        m = self._plain(b.sum(axis=axes) if axes else b)
        s = m.sum()
        if s > 0:
            m = m / s
        # m is in sorted var order; return in (parents..., node) order
        inv = np.argsort(self.factor_perm[fi])
        return np.transpose(m, inv)

    def joint_marginal(self, psi, ids: list[str]):
        want = [self.var_of[i] for i in ids]
        ws = set(want)
        for ci, c in enumerate(self.cliques):
            if ws.issubset(c):
                axes = tuple(i for i, v in enumerate(c) if v not in ws)
                m = self._plain(psi[ci].sum(axis=axes) if axes else psi[ci])
                s = m.sum()
                m = m / s if s > 0 else m
                kept = [v for v in c if v in ws]
                return np.transpose(m, [kept.index(v) for v in want])
        return None

    def utility_parent_joint(self, psi, uid: str) -> np.ndarray:
        m = self._factor_marginal(psi, self.util_factor[uid])
        return m[..., 0]

    def decode_max(self, psi) -> dict[int, int]:
        """After a max-collect pass: the most probable joint assignment."""
        assign = {}
        for c in range(len(self.cliques)):
            cv = self.cliques[c]
            idx = tuple(assign[v] if v in assign else slice(None) for v in cv)
            sub = psi[c][idx]
            free = [v for v in cv if v not in assign]
            if not free:
                continue
            flat = int(np.argmax(sub))
            for v, i in zip(free, np.unravel_index(flat, sub.shape)):
                assign[v] = int(i)
        return assign


# --------------------------------------------------------------------- engine

def _hide(net: Network, res: Result, ev):
    """An answer that rests on a number nobody gave was worked out from an even stand-in: it is no answer, and
    nobody may take it for one. The same goes for a risk factor that only counts as absent."""
    for i in unknown_ids(net, ev):
        if i in res.marginals:
            res.marginals[i] = np.full_like(np.asarray(res.marginals[i], dtype=float), np.nan)


class Engine:
    def __init__(self, net: Network):
        self.net = net
        self._whole = (None, None)              # (tree for the whole network or None, see `_tree`)
        self._whole_key = None
        self._sub = {}
        self._sub_key = None
        self._waves = {}                        # {node that is taken apart: at least so many waves}
        self._last = None
        self._last_key = None
        self.sample_count = 20000
        self.rng = np.random.default_rng(12345)

    @property
    def max_total(self) -> float:
        frac = float(self.net.settings.get("memory_fraction", 0.5))
        limit = float(self.net.settings.get("memory_limit_gb", 15.0)) * 1024 ** 3
        return max(1e6, min(system_memory_bytes() * frac, limit) / 32.0)     # ~4 arrays of 8-byte floats

    def _tree(self, ids: list[str], had: tuple | None = None) -> tuple:
        """(the junction tree for these nodes, or None when they are too densely connected for one; the state of the numbers it
        was made with if other numbers can make a difference, else None). `had`: what this gave with other numbers"""
        net = self.net
        if had is not None and (had[0] is None or not had[0].waves):
            plain = had[0]
        else:
            try:
                plain = Compiled(net, ids, self.max_total)
            except TooComplex:
                plain = None
        many = {i: D.cpt_size(net, net.nodes[i]) for i in ids if net.nodes[i].def_type == DEF_EFFECTS and len(net.nodes[i].parents) > 5}
        many = {i: size for i, size in many.items() if size > TABLE}
        if not many or plain is not None and plain.total_table <= TABLE:
            return plain, None
        apart = [i for i in many if W.shape_of(net, net.nodes[i]) is not None]
        tried = net.param_rev if len(apart) < len(many) else None
        if not apart:
            return plain, tried
        room = min(self.max_total, WAVE_CELLS)
        try:
            top = max(many, key=many.get)
            above = net.ancestors({top}) | {top}
            if plain is None and 2 * len(above) < len(ids):     # if this part is too much already, the rest need not be tried
                Compiled(net, [i for i in ids if i in above], room, waves=self._waves)
            tree = Compiled(net, ids, room, waves=self._waves)
        except TooComplex:
            return plain, tried
        return (tree if tree.waves and (plain is None or plain.total_table > 4 * tree.total_table) else plain), tried

    def _plain(self, tree: Compiled) -> Compiled | None:
        """The same tree with whole tables, for what cannot be had from waves; None when they are too large."""
        if tree.plain is None:
            try:
                tree.plain = Compiled(self.net, tree.ids, self.max_total)
            except TooComplex:
                tree.plain = False
        return tree.plain or None

    def _fitting(self, had: tuple, ids) -> tuple:
        """What `_tree` gave, made anew where the numbers have changed so much that it no longer fits. `ids()`: its nodes"""
        tree, tried = had
        if tried not in (None, self.net.param_rev):
            return self._tree(ids(), had)
        if tree is not None and tree.waves and tree.param_rev != self.net.param_rev:
            try:
                tree.load_params()
            except W.Unfit as e:
                self._waves[e.nid] = e.need
                return self._tree(ids())
        return had

    def compiled(self):
        """The junction tree for the whole network, or None when it is too complex."""
        key = (self.net.struct_rev, round(self.max_total))
        if self._whole_key != key:
            self._whole_key = key
            self._whole = self._tree(self.net.topological_order())
        else:
            self._whole = self._fitting(self._whole, self.net.topological_order)
        return self._whole[0]

    def compiled_for(self, keep: set[str]):
        """Junction tree for the part of the network that matters for `keep` (they and their ancestors)."""
        now = (self.net.struct_rev, round(self.max_total))
        if self._sub_key != now:                # the arrows or states changed: earlier trees no longer fit
            self._sub_key = now
            self._sub = {}
        ids = set(keep) | self.net.ancestors(keep)
        key = frozenset(ids)

        def order():
            return [i for i in self.net.topological_order() if i in ids]
        got = self._sub[key] = self._fitting(self._sub[key], order) if key in self._sub else self._tree(order())
        if len(self._sub) > 8:
            self._sub.pop(next(iter(self._sub)))
        return got[0]

    # ---- main entry
    def starts(self, targets, ev) -> set[str]:
        """The nodes an answer about `targets` starts from: the targets and the nodes with findings. What only counts as absent says
        nothing by itself; it can only make a difference where it lies above one of these."""
        return {i for i in (*targets, *(i for i, e in ev.items() if not e.get("assumed"))) if i in self.net.nodes}

    def relevant(self, targets, ev=None) -> set[str]:
        """The nodes an answer about `targets` can depend on: the targets, the nodes with findings,
        and everything above either. Nothing else can change the answer."""
        keep = self.starts(targets, self.net.evidence if ev is None else ev)
        return keep | self.net.ancestors(keep)

    def with_values(self, ev: dict, node_overrides=None):
        """Findings given as an exact number (hemoglobin 9.5, not just "8 to 11"): the equations below such a node
        work with that number instead of the middle of its range. -> the node overrides to calculate with."""
        exact = {i: float(e["value"]) for i, e in ev.items()
                 if i in self.net.nodes and e.get("kind", "hard") != "soft" and e.get("value") is not None}
        if not exact:
            return node_overrides
        out = dict(node_overrides or {})
        for i in exact:
            for c in self.net.children(i):
                n = out.get(c, self.net.nodes[c])
                if n.kind == CHANCE and n.def_type == DEF_EXPR:
                    n = copy.copy(n)
                    n.invalidate()
                    n._exact = {p: v for p, v in exact.items() if p in n.parents}
                    out[c] = n
        return out or None

    def infer(self, evidence: dict | None = None, node_overrides: dict | None = None,
              targets: set | None = None, samples: int | None = None, scope: str | None = None,
              tolerance: float | None = None, partial: bool = False) -> Result:
        """Posterior of every node (scope "all") or of the targets and what they depend on (scope "targets";
        scope "exact" is the same for these targets alone, and raises instead of sampling). `tolerance` keeps a sampled answer going until every target state is
        known to within that fraction of itself, up to the limits in the settings. With `partial`, a definition
        that does not work only costs the nodes that depend on it (Result.problem says why); otherwise it raises."""
        net = self.net
        ev = net.evidence if evidence is None else evidence
        asked, ev = ev, {**ev, **assumed(net, ev)}
        scope = scope or net.settings.get("scope", "all")
        cache_key = None
        if evidence is None and node_overrides is None and targets is None and samples is None \
                and tolerance is None:
            # with scope "targets" the answer depends on which nodes are marked as targets
            marked = frozenset(n.id for n in net.nodes.values() if n.target) if scope == "targets" else None
            cache_key = (net.struct_rev, net.param_rev, net.evid_rev, scope, self.sample_count, marked)
            if self._last_key == cache_key:
                return self._last
        try:
            node_overrides = self.with_values(ev, node_overrides)
            res = self._infer(ev, node_overrides, targets, samples, scope, tolerance)
        except InconsistentEvidence:
            raise
        except ModelError as e:
            res = self._without_broken(ev, node_overrides, str(e)) if partial else None
            if res is None:
                raise
            _hide(net, res, asked)
            return res
        _hide(net, res, asked)
        if cache_key is not None:
            self._last, self._last_key = res, cache_key
        return res

    def _without_broken(self, ev, node_overrides, why: str) -> "Result | None":
        """One node's definition does not work (an equation with a typing mistake, say). The nodes that do not
        depend on it still get their answers; None when a finding ties them all together."""
        net = self.net
        broken = set()
        for n in net.nodes.values():
            if n.kind != CHANCE:
                continue
            try:
                if D.cpt_size(net, n) <= 1 << 16:
                    D.full_cpt(net, n)
                else:
                    D.cond_dist(net, n, np.zeros((1, len(n.parents)), dtype=np.int64))
            except Exception:       # noqa: BLE001
                broken.add(n.id)
        if not broken:
            return None
        lost = broken | net.descendants(broken)
        if any(i in lost for i in ev) or len(lost) >= len(net.nodes):
            return None
        comp = self.compiled_for(set(net.nodes) - lost)
        if comp is None:
            return None
        res = Result()
        try:
            if not self._exact(comp, ev, node_overrides, res):
                return None
        except InconsistentEvidence:
            return None
        res.method = "exact"
        res.exact_ids = set(res.marginals)
        for i in lost:
            if net.nodes[i].kind != UTILITY:
                res.marginals[i] = np.full(net.nodes[i].n, np.nan)
        res.problem = why
        return res

    def _infer(self, ev, node_overrides, targets, samples, scope, tolerance) -> Result:
        net = self.net
        res = Result()
        if scope == "exact":
            comp = self.compiled_for(self.starts(targets, ev))
            if comp is None:
                raise ModelError(TOO_LARGE)
            try:
                if not self._exact(comp, ev, node_overrides, res):
                    raise ModelError(TOO_LARGE)
            except InconsistentEvidence as e:
                res.error = str(e)
                for i in targets:
                    res.marginals[i] = np.full(net.nodes[i].n, np.nan)
            res.method, res.scope, res.exact_ids = "exact", "targets", set(res.marginals)
            return res
        tg = set(targets or ()) | {n.id for n in net.nodes.values() if n.target}
        tg = {i for i in tg if i in net.nodes}
        only = scope == "targets" and bool(tg)
        try:
            comp = None
            if only:
                ids = self.relevant(tg, ev)
                if len(ids) < len(net.nodes):
                    sub = self.compiled_for(self.starts(tg, ev))
                    res.scope = "targets"
                    if sub is not None and self._exact(sub, ev, node_overrides, res):
                        res.method = "exact"
                        res.exact_ids = set(res.marginals)
                    else:
                        self._sample(ev, node_overrides, res, samples or self.sample_count, ids=ids,
                                     tolerance=tolerance, targets=tg)
                        res.method = "sampling"
                    return res
            comp = self.compiled()
            if comp is not None and self._exact(comp, ev, node_overrides, res):
                res.method = "exact"
                res.exact_ids = set(net.nodes)
            else:
                sub = None
                if tg:
                    sub = self.compiled_for(self.starts(tg, ev))
                self._sample(ev, node_overrides, res, samples or self.sample_count,
                             tolerance=tolerance, targets=tg or None)
                res.method = "sampling"
                r2 = Result()
                if sub is not None and self._exact(sub, ev, node_overrides, r2):
                    res.marginals.update(r2.marginals)
                    for i in r2.marginals:
                        res.se.pop(i, None)
                    res.exact_ids = set(r2.marginals)
                    res.log_pe = r2.log_pe
                    res._comp, res._psi = r2._comp, r2._psi
                    res.treewidth, res.total_table = r2.treewidth, r2.total_table
                    res.method = "mixed"
        except InconsistentEvidence as e:
            res.error = str(e)
            for n in net.nodes.values():
                if n.kind != UTILITY:
                    res.marginals[n.id] = np.full(n.n, np.nan)
        return res

    def _exact(self, comp: Compiled, ev, node_overrides, res: Result) -> bool:
        """Work out all nodes of a tree. False when the digits run out (only possible where a node was taken apart)."""
        while True:
            try:
                like, overrides = comp.evidence_inputs(ev)
                if node_overrides:
                    overrides = {**comp.node_overrides(node_overrides), **overrides}
                psi, logz = comp.propagate(like, overrides)
                break
            except Unsure:
                comp = self._plain(comp)
            except W.Unfit as e:                # an override with larger ratios than the node has, or of another kind
                old = comp
                if e.need:
                    self._waves[e.nid] = e.need
                    comp = self._tree(comp.ids)[0]
                    if self._whole[0] is old:
                        self._whole = comp, None
                    self._sub = {k: (comp, None) if v[0] is old else v for k, v in self._sub.items()}
                else:
                    comp = self._plain(comp)
            if comp is None:
                return False
        for nid in comp.ids:
            n = self.net.nodes[nid]
            if n.kind == UTILITY:
                continue
            res.marginals[nid] = comp.var_marginal(psi, comp.var_of[nid])
        res.log_pe = logz - self._stood_in(comp, ev)
        res._comp, res._psi = comp, psi
        res.treewidth, res.total_table = comp.treewidth, comp.total_table
        return True

    def _stood_in(self, comp: Compiled, ev) -> float:
        """A risk factor that only counts as absent is no finding: the even stand-in for its unknown chance must not make the
        findings look rarer. -> the logarithm of what those stand-ins put into the calculation (one that is held from outside puts in nothing)"""
        out = 0.0
        for i, e in ev.items():
            if e.get("assumed") and e.get("kind") != "do" and i in comp.var_of:
                n = self.net.nodes[i]
                p = float(D.full_cpt(self.net, n)[n.state_index(e["state"])])
                out += math.log(p) if p > 0 else 0.0
        return out

    # ---- sampling
    def memory_limit_bytes(self) -> float:
        """Most memory the calculation may use: the limit from the settings, and never more than
        most of what is free right now."""
        limit = float(self.net.settings.get("memory_limit_gb", 15.0)) * 1024 ** 3
        return max(64 * 1024 ** 2, min(limit, 0.8 * available_memory_bytes()))

    def sampling_run(self, ev=None, node_overrides=None, ids=None, rng=None, targets=None) -> SamplingRun:
        """A resumable sampling run (see dwm.core.sampling)."""
        ev = self.net.evidence if ev is None else ev
        # ("do": what only counts as absent is fixed, and does not make the findings look rarer)
        ev = {**ev, **{i: {**e, "kind": "do"} for i, e in {**ev, **assumed(self.net, ev)}.items() if e.get("assumed")}}
        return SamplingRun(self.net, ev, self.with_values(ev, node_overrides), ids=ids, rng=rng or self.rng,
                           memory_bytes=min(0.5 * self.memory_limit_bytes(), 2 * 1024 ** 3), targets=targets)

    def _sample(self, ev, node_overrides, res: Result, m: int, ids=None, tolerance=None, targets=None):
        run = self.sampling_run(ev, node_overrides, ids, targets=targets)
        cap = int(self.net.settings.get("max_samples", 2_000_000)) if tolerance else None
        secs = float(self.net.settings.get("precision_seconds", 20.0)) if tolerance else None
        run.run(m, tolerance=tolerance, targets=targets, max_samples=cap, seconds=secs)
        run.fill(res)

    def sample_cases(self, m: int, rng=None, ids: set | None = None, fixed: dict | None = None, have: dict | None = None) -> dict[str, np.ndarray]:
        """Forward-sample complete cases (no evidence). `ids`: only these nodes, which must include everything above them that is not in
        `have`, the nodes that were drawn before; `fixed`: {node: its state}, whatever leads to it. `rng` can be a function that gives every
        node a generator of its own."""
        net = self.net
        rng = rng or self.rng
        own = rng if callable(rng) else None
        S = dict(have or {})
        for nid in net.topological_order():
            n = net.nodes[nid]
            if n.kind == UTILITY or ids is not None and nid not in ids or nid in S:
                continue
            if fixed and nid in fixed:
                S[nid] = np.full(m, n.state_index(fixed[nid]), dtype=np.int64)
                continue
            if own:
                rng = own(nid)
            if n.kind == DECISION:
                S[nid] = rng.integers(0, n.n, m)
                continue
            cfg = np.stack([S[p] for p in n.parents], axis=1) if n.parents else np.zeros((m, 0), dtype=np.int64)
            P = D.cond_dist(net, n, cfg)
            c = np.cumsum(P, axis=1)
            u = rng.random(m) * c[:, -1]
            S[nid] = np.minimum((u[:, None] > c).sum(axis=1), n.n - 1).astype(np.int64)
        return S

    # ---- most probable explanation
    def mpe(self, evidence: dict | None = None):
        """Most likely joint state of all nodes given the evidence -> ({node: state}, log probability)."""
        net = self.net
        ev = net.evidence if evidence is None else evidence
        gone = evidence_waits(net, ev, net.nodes)
        if gone:
            raise ModelError(waiting_words(net, "The most likely picture", gone))
        ev = {**ev, **assumed(net, ev)}
        comp = self.compiled()
        if comp is not None and comp.waves:     # they add up to a chance; the largest of them means nothing
            comp = self._plain(comp)
        if comp is None:
            raise ModelError("The most probable explanation needs exact inference, "
                             "and this network is too densely connected for it.")
        # utility variables have one state; aux variables are maximized too (they are deterministic links)
        like, overrides = comp.evidence_inputs(ev)
        exact = self.with_values(ev)
        if exact:
            overrides = {**comp.node_overrides(exact), **overrides}
        psi, logz = comp.propagate(like, overrides, mode="max")
        assign = comp.decode_max(psi)
        out = {}
        for nid in comp.ids:
            n = net.nodes[nid]
            if n.kind == UTILITY:
                continue
            out[nid] = n.states[assign[comp.var_of[nid]]].name
        return out, logz - self._stood_in(comp, ev)
