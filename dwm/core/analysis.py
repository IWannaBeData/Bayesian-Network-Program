"""Analysis tools built on the inference engine.

Each function takes the network (and usually a target node) and returns plain Python data,
so the same call works from the interface, the console, or a script.
"""
from __future__ import annotations

import copy
import math

import numpy as np

from . import definitions as D
from . import gaps as G
from .model import CHANCE, DECISION, DEF_EFFECTS, DEF_NOISY, DEF_TABLE, UTILITY, ModelError, Network


def entropy(p) -> float:
    p = np.asarray(p, dtype=float)
    p = p[p > 0]
    return float(-(p * np.log2(p)).sum())


def kl_divergence(p, q) -> float:
    p, q = np.asarray(p, dtype=float), np.asarray(q, dtype=float)
    m = p > 0
    with np.errstate(divide="ignore"):
        return float((p[m] * np.log2(p[m] / q[m])).sum())


def _infer(net: Network, evidence):
    res = net.engine().infer(evidence)
    if res.error:
        raise ModelError(res.error)
    return res


def _known(net: Network, target: str, p, evidence):
    """Stop with a plain sentence when the answer of the target rests on a number nobody gave."""
    if np.isnan(p).any():
        rests = G.rests_on(net, target, evidence)
        ids, arrows = rests[G.UNKNOWN], rests[G.OPEN]
        raise ModelError(G.waiting_words(net, net.nodes[target].name, ids if ids or arrows else [target], arrows))


# ------------------------------------------------------------------ structure

def _graph(net: Network, cut=()):
    """Parents and children of every node, without the arrows into nodes set by intervention (cut): setting a node
    from outside removes what normally causes it."""
    cut = set(cut or ())
    par = {i: ([] if i in cut else list(n.parents)) for i, n in net.nodes.items()}
    ch = {i: [] for i in net.nodes}
    for c, ps in par.items():
        for q in ps:
            if q in ch:
                ch[q].append(c)
    return par, ch


def _ancestors_and_self(par, ids) -> set[str]:
    seen, stack = set(ids), list(ids)
    while stack:
        for q in par.get(stack.pop(), ()):
            if q not in seen:
                seen.add(q)
                stack.append(q)
    return seen


def d_connected(net: Network, source: str, observed: set[str], cut=()) -> set[str]:
    """All nodes that can be influenced by `source` given the observed nodes (Bayes-ball). Nodes in `cut` were set by
    intervention: the arrows into them are left out."""
    obs = set(observed)
    par, ch = _graph(net, cut)
    anc = _ancestors_and_self(par, obs) if obs else set()
    visited, reach = set(), set()
    stack = [(source, "up")]
    while stack:
        y, d = stack.pop()
        if (y, d) in visited:
            continue
        visited.add((y, d))
        if y not in obs:
            reach.add(y)
        if d == "up" and y not in obs:
            for q in par[y]:
                stack.append((q, "up"))
            for c in ch[y]:
                stack.append((c, "down"))
        elif d == "down":
            if y not in obs:
                for c in ch[y]:
                    stack.append((c, "down"))
            if y in anc:
                for q in par[y]:
                    stack.append((q, "up"))
    reach.discard(source)
    return reach


def d_separated(net: Network, a: str, b: str, observed=None, cut=()) -> bool:
    obs = set(net.evidence) if observed is None else set(observed)
    obs -= {a, b}
    return b not in d_connected(net, a, obs, cut)


def active_path(net: Network, a: str, b: str, observed=None, cut=()) -> list[str] | None:
    """Shortest route along which information flows between a and b given the observed nodes. Nodes in `cut` were set
    by intervention: the arrows into them are left out."""
    obs = set(net.evidence) if observed is None else set(observed)
    obs -= {a, b}
    par, ch = _graph(net, cut)
    anc = _ancestors_and_self(par, obs) if obs else set()
    from collections import deque
    start = (a, "up")
    prev = {start: None}
    q = deque([start])
    while q:
        cur = q.popleft()
        y, d = cur
        if y == b:
            path = []
            while cur is not None:
                path.append(cur[0])
                cur = prev[cur]
            return list(reversed(path))
        nxt = []
        if d == "up" and y not in obs:
            nxt += [(p, "up") for p in par[y]] + [(c, "down") for c in ch[y]]
        elif d == "down":
            if y not in obs:
                nxt += [(c, "down") for c in ch[y]]
            if y in anc:
                nxt += [(p, "up") for p in par[y]]
        for s in nxt:
            if s not in prev:
                prev[s] = cur
                q.append(s)
    return None


# ------------------------------------------------------------------ strength of influence

def _scores(node) -> np.ndarray:
    v = node.state_values()
    if v is not None:
        return v
    return np.linspace(1.0, 0.0, node.n)


def influence(net: Network, parent: str, child: str, measure: str = "euclidean", agg: str = "average",
              max_configs: int = 256, people: dict | None = None):
    """How strongly `parent` moves `child`, from the child's table alone.

    Every combination of the other parents counts the same. When there are more than `max_configs` of them, those of `people`
    drawn from the network stand for them (see `_drawn`): with half of a hundred causes everybody has the thing already, and
    no arrow would seem to matter.

    Returns (strength 0..1, sign) where sign is +1 (raises), -1 (lowers), 0 (mixed or none)."""
    c = net.nodes[child]
    if c.kind != CHANCE or parent not in c.parents or c.basis == G.NOT_KNOWN:
        return 0.0, 0
    pi = c.parents.index(parent)
    cards = D.parent_cards(net, c)
    others = [k for k in range(len(cards)) if k != pi]
    ocards = [cards[k] for k in others]
    if math.prod(ocards) <= max_configs:
        oc = D.all_configs(tuple(ocards))
    else:
        people = people or _drawn(net, [child], max_configs)
        oc = np.stack([people[c.parents[k]] for k in others], axis=1)
    m = len(oc)
    kp = cards[pi]
    cfg = np.zeros((m * kp, len(cards)), dtype=np.int64)
    for j, k in enumerate(others):
        cfg[:, k] = np.repeat(oc[:, j], kp)
    cfg[:, pi] = np.tile(np.arange(kp), m)
    try:
        P = D.cond_dist(net, c, cfg).reshape(m, kp, c.n)
    except ModelError:
        return 0.0, 0
    dists = []
    for i in range(kp):
        for j in range(i + 1, kp):
            a, b = P[:, i, :], P[:, j, :]
            if measure == "hellinger":
                d = np.sqrt(0.5 * ((np.sqrt(a) - np.sqrt(b)) ** 2).sum(axis=1))
            else:
                d = np.sqrt(((a - b) ** 2).sum(axis=1)) / math.sqrt(2)
            dists.append(d)
    dists = np.array(dists)
    strength = float(dists.max() if agg == "maximum" else dists.mean())
    sc = _scores(c)
    exp_first = P[:, 0, :] @ sc
    exp_last = P[:, -1, :] @ sc
    diff = exp_first - exp_last
    pv = net.nodes[parent].state_values()
    if pv is not None and pv[0] < pv[-1]:
        diff = -diff            # the parent's states count upward (short, medium, long): "more" is its last state
    tol = 1e-9
    if np.all(diff > tol) or (np.all(diff >= -tol) and np.any(diff > tol)):
        sign = 1
    elif np.all(diff < -tol) or (np.all(diff <= tol) and np.any(diff < -tol)):
        sign = -1
    else:
        sign = 0
    return min(1.0, strength), sign


def _drawn(net: Network, children, m: int) -> dict:
    """{node: its state in each of `m` people drawn from the network} for all the parents of these nodes."""
    parents = {p for c in children for p in net.nodes[c].parents}
    rng = np.random.default_rng(1)
    try:
        return net.engine().sample_cases(m, rng, parents | net.ancestors(parents))
    except ModelError:                              # a definition further up does not work (yet)
        return {p: rng.integers(0, net.nodes[p].n, m) for p in sorted(parents)}


def all_influences(net: Network, measure="euclidean", agg="average", max_configs: int = 256) -> dict:
    many = [n.id for n in net.nodes.values() if n.kind == CHANCE and D.cpt_size(net, n) > max_configs * n.n]
    people = _drawn(net, many, max_configs) if many else None
    return {(a.parent, a.child): influence(net, a.parent, a.child, measure, agg, max_configs, people)
            for a in net.arcs.values() if a.used}


# ------------------------------------------------------------------ what to ask next

def _with(evidence: dict, nid: str, state_name: str) -> dict:
    ev = dict(evidence)
    ev[nid] = {"kind": "hard", "state": state_name}
    return ev


def value_of_information(net: Network, target: str, state=None, evidence=None, candidates=None) -> list[dict]:
    """Rank unobserved nodes by how much observing them would tell us about `target`.

    Each row: node, mi (mutual information in bits), share (fraction of the target's current
    uncertainty that would be removed on average), lo / hi (the lowest and highest probability
    the target state could move to), by_state ({state: P(target state | that state)})."""
    ev = dict(net.evidence if evidence is None else evidence)
    t = net.nodes[target]
    if t.kind == UTILITY:
        raise ModelError("Pick a chance node as the target")
    base = _infer(net, ev)
    pt = base[target]
    _known(net, target, pt, ev)
    ti = t.state_index(state) if state is not None else 0
    h = entropy(pt)
    cond = {}
    for k, s in enumerate(t.states):
        if pt[k] > 1e-12:
            cond[k] = _infer(net, _with(ev, target, s.name))
    rows = []
    cand = candidates if candidates is not None else list(net.nodes)
    for nid in cand:
        n = net.nodes[nid]
        if nid == target or nid in ev or n.kind == UTILITY or np.isnan(base[nid]).any() \
                or any(np.isnan(r[nid]).any() for r in cond.values()):
            continue                            # (a node whose rate nobody knows has no average to work with)
        joint = np.zeros((t.n, n.n))
        for k, r in cond.items():
            joint[k] = pt[k] * r[nid]
        px = joint.sum(axis=0)
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = joint / (pt[:, None] * px[None, :])
            mi = float(np.where(joint > 0, joint * np.log2(ratio), 0.0).sum())
            post = np.where(px > 1e-12, joint[ti] / px, np.nan)
        mi = max(0.0, mi)
        valid = post[~np.isnan(post)]
        rows.append({
            "node": nid, "mi": mi, "share": (mi / h) if h > 0 else 0.0,
            "lo": float(valid.min()) if len(valid) else float(pt[ti]),
            "hi": float(valid.max()) if len(valid) else float(pt[ti]),
            "by_state": {s.name: (None if np.isnan(post[i]) else float(post[i])) for i, s in enumerate(n.states)},
            "p_state": {s.name: float(px[i]) for i, s in enumerate(n.states)},
        })
    rows.sort(key=lambda r: -r["mi"])
    return rows


# ------------------------------------------------------------------ evidence impact

def evidence_impact(net: Network, target: str, state=None, evidence=None) -> dict:
    """How each finding moved the target.

    Returns {"prior", "posterior", "findings": [{node, label, without, delta, lr}], "steps": [...]}:
    `without` is the target probability if that one finding is removed, `lr` the likelihood ratio the
    finding contributes given all the others, and `steps` the running value as findings are added in order."""
    ev = dict(net.evidence if evidence is None else evidence)
    t = net.nodes[target]
    ti = t.state_index(state) if state is not None else 0
    do_only = {k: v for k, v in ev.items() if v.get("kind") == "do"}
    prior = float(_infer(net, do_only)[target][ti])
    now = _infer(net, ev)[target]
    _known(net, target, now, ev)
    post = float(now[ti])

    def odds(p):
        if p != p:
            return p
        p = min(1 - 1e-15, max(1e-15, p))
        return p / (1 - p)

    findings, steps = [], [{"label": "Before any finding", "p": prior}]
    running = dict(do_only)
    for nid, e in ev.items():
        if nid == target:
            continue
        n = net.nodes[nid]
        label = f"{n.name} = {e.get('state')}" if e.get("kind") != "soft" else f"{n.name} (soft)"
        if e.get("kind") == "do":
            label = f"{n.name} set to {e.get('state')}"
        rest = {k: v for k, v in ev.items() if k != nid}
        without = float(_infer(net, rest)[target][ti])
        findings.append({"node": nid, "label": label, "kind": e.get("kind", "hard"), "without": without,
                         "delta": post - without, "lr": odds(post) / odds(without)})
        if e.get("kind") != "do":
            running[nid] = e
            steps.append({"label": label, "p": float(_infer(net, running)[target][ti])})
    findings.sort(key=lambda f: -abs(f["delta"]) if f["delta"] == f["delta"] else 0.0)
    return {"prior": prior, "posterior": post, "findings": findings, "steps": steps,
            "target": target, "state": t.states[ti].name}


def conflict(net: Network, evidence=None) -> dict:
    """Conflict measure: positive when the findings are less likely together than they would be
    if they were unrelated, a hint that they disagree (or that the case is a rare one)."""
    ev = dict(net.evidence if evidence is None else evidence)
    do_only = {k: v for k, v in ev.items() if v.get("kind") == "do"}
    obs = {k: v for k, v in ev.items() if v.get("kind") != "do"}
    if not obs:
        return {"conflict": 0.0, "log_pe": 0.0, "n": 0}
    if G.evidence_waits(net, ev):
        return {"conflict": float("nan"), "log_pe": float("nan"), "n": len(obs)}
    base = _infer(net, do_only)
    full = _infer(net, ev)
    s = 0.0
    for nid, e in obs.items():
        n = net.nodes[nid]
        p = base[nid]
        if e.get("kind") == "soft":
            pe = float(np.dot(p, np.array(e["likelihood"], dtype=float)))
        else:
            pe = float(p[n.state_index(e["state"])])
        if pe != pe:
            return {"conflict": float("nan"), "log_pe": float("nan"), "n": len(obs)}
        s += math.log2(max(pe, 1e-300))
    lp = (full.log_pe - base.log_pe) / math.log(2)
    return {"conflict": s - lp, "log_pe": full.log_pe - base.log_pe, "n": len(obs)}


# ------------------------------------------------------------------ sensitivity

def _odds_shift(p, mult):
    p = min(1 - 1e-12, max(1e-12, p))
    o = p / (1 - p) * mult
    return o / (1 + o)


def sensitivity(net: Network, target: str, state=None, evidence=None, spread: float = 0.1,
                max_numeric: int = 400) -> list[dict]:
    """Which numbers in the network move P(target = state | evidence) the most.

    For table nodes the exact sensitivity function f(x) = (n1*x + n0) / (d1*x + d0) is derived from two
    propagations. For noisy-OR and odds-ratio nodes each number is nudged and the network re-run.
    Each row has: node, label, value, lo, hi (the range tried: the number's 95% interval if it has one,
    otherwise the same step on the odds scale), f_lo, f_hi, deriv, coef (n1, n0, d1, d0) or None."""
    ev = dict(net.evidence if evidence is None else evidence)
    t = net.nodes[target]
    ti = t.state_index(state) if state is not None else 0
    if target in ev and ev[target].get("kind") != "soft":
        return []
    r_e = _infer(net, ev)
    _known(net, target, r_e[target], ev)
    f0 = float(r_e[target][ti])
    if f0 <= 0:
        return []
    ev_t = _with(ev, target, t.states[ti].name)
    r_te = _infer(net, ev_t)
    exact = r_e._comp is not None and r_e.method == "exact"
    pe, pte = 1.0, f0            # work relative to P(e): D = 1, N = f0
    mult = (0.5 + spread) / (0.5 - spread)
    absent = G.assumed(net, ev)
    relevant = _ancestors_and_self(_graph(net, {i for i, e in {**ev, **absent}.items() if e.get("kind") == "do"})[0], {target} | set(ev))
    rows = []
    numeric_jobs = []
    for nid in net.topological_order():
        n = net.nodes[nid]
        if n.kind != CHANCE or nid not in relevant:
            continue
        if ev.get(nid, {}).get("kind") == "do" or nid in absent:
            continue
        if n.def_type == DEF_TABLE and exact and nid in r_e._comp.family_info:
            Fe, Fte = r_e.family(nid), r_te.family(nid)
            if Fe is None or Fte is None:
                continue
            Fe = Fe * pe
            Fte = Fte * pte
            th = n.table
            ue = Fe.sum(axis=-1, keepdims=True)
            ute = Fte.sum(axis=-1, keepdims=True)
            ok = (th > 1e-12) & (th < 1 - 1e-12)
            with np.errstate(divide="ignore", invalid="ignore"):
                d1 = np.where(ok, Fe / th - (ue - Fe) / (1 - th), 0.0)
                n1 = np.where(ok, Fte / th - (ute - Fte) / (1 - th), 0.0)
            d0 = 1.0 - d1 * th
            n0 = f0 - n1 * th
            deriv = (n1 * 1.0 - f0 * d1)       # (N'D - ND')/D^2 with D = 1, N = f0
            lo_a = n.table_lo if n.table_lo is not None else np.full(th.shape, np.nan)
            hi_a = n.table_hi if n.table_hi is not None else np.full(th.shape, np.nan)
            it = np.argwhere(ok & (np.abs(deriv) > 1e-12))
            for idx in it:
                idx = tuple(int(i) for i in idx)
                if n.n == 2 and idx[-1] == 1:
                    continue                    # the second state of a two-state node is just 1 minus the first
                v = float(th[idx])
                lo, hi = lo_a[idx], hi_a[idx]
                has_ci = not (np.isnan(lo) or np.isnan(hi)) and hi > lo
                if not has_ci:
                    lo, hi = _odds_shift(v, 1 / mult), _odds_shift(v, mult)
                a1, a0, b1, b0 = float(n1[idx]), float(n0[idx]), float(d1[idx]), float(d0[idx])

                def f(x, a1=a1, a0=a0, b1=b1, b0=b0):
                    den = b1 * x + b0
                    return (a1 * x + a0) / den if den > 0 else float("nan")
                cfgl = [(p, net.nodes[p].states[i].name) for p, i in zip(n.parents, idx[:-1])]
                rows.append({"node": nid, "kind": "table", "index": idx, "state": n.states[idx[-1]].name,
                             "config": cfgl, "value": v, "lo": float(lo), "hi": float(hi), "has_ci": bool(has_ci),
                             "f_lo": f(float(lo)), "f_hi": f(float(hi)), "deriv": float(deriv[idx]),
                             "coef": (a1, a0, b1, b0), "label": _param_label(net, n, cfgl, n.states[idx[-1]].name)})
        else:
            numeric_jobs += _natural_params(net, n)
    # numeric perturbation for the remaining parameters
    eng = net.engine()
    for job in numeric_jobs[:max_numeric]:
        nid, label, v, lo, hi, has_ci, setter, is_ratio = job
        n = net.nodes[nid]
        if not has_ci:
            if is_ratio:
                lo, hi = v / mult, v * mult
            else:
                lo, hi = _odds_shift(v, 1 / mult), _odds_shift(v, mult)
        vals = []
        for x in (lo, hi):
            m = copy.copy(n)
            m._cpt_cache = None
            setter(m, x)
            r = eng.infer(ev, node_overrides={nid: m})
            vals.append(float(r[target][ti]) if not r.error else float("nan"))
        step = (hi - lo) or 1.0
        rows.append({"node": nid, "kind": n.def_type, "index": None, "state": "", "config": [], "value": float(v),
                     "lo": float(lo), "hi": float(hi), "has_ci": bool(has_ci), "f_lo": vals[0], "f_hi": vals[1],
                     "deriv": (vals[1] - vals[0]) / step, "coef": None, "label": label})
    for r in rows:
        r["f0"] = f0
        r["range"] = abs((r["f_hi"] if not math.isnan(r["f_hi"]) else f0) - (r["f_lo"] if not math.isnan(r["f_lo"]) else f0))
    rows.sort(key=lambda r: -r["range"])
    return rows


def _param_label(net, n, cfgl, state):
    if not cfgl:
        return f"P({n.name} = {state})"
    cond = ", ".join(f"{net.nodes[p].name} = {s}" for p, s in cfgl)
    return f"P({n.name} = {state} | {cond})"


def _natural_params(net: Network, n) -> list:
    """(node, label, value, lo, hi, has_ci, setter, is_ratio) for noisy / effects nodes."""
    out = []
    if n.def_type == DEF_NOISY and n.noisy and n.n == 2:
        d = n.noisy
        leak = (d.get("leak") or [0, 1])[0]
        if 0 < leak < 1:
            ci = d.get("leak_ci") or [None, None]

            def set_leak(m, x):
                m.noisy = copy.deepcopy(m.noisy)
                m.noisy["leak"] = [x, 1 - x]
            out.append((n.id, f"{n.name}: chance with no listed cause", leak, ci[0], ci[1],
                        ci[0] is not None and ci[1] is not None, set_leak, False))
        for pid in n.parents:
            for st, vec in (d.get("strengths", {}).get(pid) or {}).items():
                if not vec or not (0 < vec[0] < 1):
                    continue
                ci = (d.get("ci", {}).get(pid) or {}).get(st) or [None, None]

                def set_s(m, x, pid=pid, st=st):
                    m.noisy = copy.deepcopy(m.noisy)
                    m.noisy["strengths"][pid][st] = [x, 1 - x]
                out.append((n.id, f"{n.name}: effect of {net.nodes[pid].name} = {st}", vec[0], ci[0], ci[1],
                            ci[0] is not None and ci[1] is not None, set_s, False))
    elif n.def_type == DEF_EFFECTS and n.effects:
        d = n.effects
        word = "OR" if d.get("scale", "odds") == "odds" else "RR"
        if n.n == 2:
            b = (d.get("baseline") or [0.1, 0.9])[0]
            ci = d.get("baseline_ci") or [None, None]

            def set_b(m, x):
                m.effects = copy.deepcopy(m.effects)
                m.effects["baseline"] = [x, 1 - x]
            if 0 < b < 1:
                out.append((n.id, f"{n.name}: baseline risk", b, ci[0], ci[1],
                            ci[0] is not None and ci[1] is not None, set_b, False))
        for pid in n.parents:
            for st, f in (d.get("factors", {}).get(pid) or {}).items():
                if not isinstance(f, dict) or f.get("v") is None:
                    continue
                vs = np.atleast_1d(np.array(f["v"], dtype=float))
                los = np.atleast_1d(np.array(f["lo"], dtype=float)) if f.get("lo") is not None else None
                his = np.atleast_1d(np.array(f["hi"], dtype=float)) if f.get("hi") is not None else None
                for k, v in enumerate(vs):
                    if not v > 0:
                        continue
                    lo = float(los[k]) if los is not None and k < len(los) and not np.isnan(los[k]) else None
                    hi = float(his[k]) if his is not None and k < len(his) and not np.isnan(his[k]) else None

                    def set_f(m, x, pid=pid, st=st, k=k):
                        m.effects = copy.deepcopy(m.effects)
                        vv = list(np.atleast_1d(np.array(m.effects["factors"][pid][st]["v"], dtype=float)))
                        vv[k] = x
                        m.effects["factors"][pid][st]["v"] = vv
                    suffix = f" on {n.states[k].name}" if n.n > 2 else ""
                    out.append((n.id, f"{n.name}: {word} for {net.nodes[pid].name} = {st}{suffix}", float(v), lo, hi,
                                lo is not None and hi is not None, set_f, True))
        from . import rules
        for i, r in enumerate(d.get("rules") or []):
            if D.rule_problem(net, n, r) or r.get("lo") is None and rules.no_effect(r):
                continue                                # (“no effect” is a statement, not a number somebody measured)
            for k, v in enumerate(D.rule_ratio(n, r)):
                if not v > 0:
                    continue
                lo, hi = (None if r.get(e) is None else float(np.resize(np.array(r[e], dtype=float), n.n - 1)[k]) for e in ("lo", "hi"))

                def set_r(m, x, i=i, k=k):
                    m.effects = copy.deepcopy(m.effects)
                    vv = [float(y) for y in D.rule_ratio(m, m.effects["rules"][i])]
                    vv[k] = x
                    m.effects["rules"][i]["v"] = vv
                suffix = f" on {n.states[k].name}" if n.n > 2 else ""
                out.append((n.id, f"{n.name}: {rules.short(net, n, r)}{suffix}", float(v), lo, hi, lo is not None and hi is not None, set_r, True))
    return out


def goal_seek(net: Network, target: str, state, goal: float, evidence=None) -> list[dict]:
    """Smallest single-number changes that would bring P(target = state) to `goal`.

    Uses the exact sensitivity functions of table nodes. Rows are sorted by how far the number has to
    move on the log-odds scale (smallest first)."""
    rows = sensitivity(net, target, state, evidence)
    out = []
    for r in rows:
        if not r["coef"]:
            continue
        a1, a0, b1, b0 = r["coef"]
        den = a1 - goal * b1
        if abs(den) < 1e-15:
            continue
        x = (goal * b0 - a0) / den
        if not (1e-9 < x < 1 - 1e-9):
            continue
        v = r["value"]
        dist = abs(math.log(x / (1 - x)) - math.log(v / (1 - v)))
        out.append({**r, "needed": float(x), "distance": dist})
    out.sort(key=lambda r: r["distance"])
    return out


def sensitivity_curve(net: Network, row: dict, points: int = 41):
    """(x values, f(x)) for one table parameter from `sensitivity`."""
    if not row.get("coef"):
        return None
    a1, a0, b1, b0 = row["coef"]
    xs = np.linspace(0, 1, points)
    den = b1 * xs + b0
    with np.errstate(divide="ignore", invalid="ignore"):
        ys = np.where(den > 0, (a1 * xs + a0) / den, np.nan)
    return xs, ys


# ------------------------------------------------------------------ error in the numbers

def uncertainty(net: Network, runs: int = 200, evidence=None, seed: int = 1, progress=None,
                budget: float | None = None, least: int = 12) -> dict | None:
    """Propagate the 95% intervals on the network's numbers to its answers.

    Every uncertain number is redrawn from its interval `runs` times; returns
    {node: {"mean", "lo", "hi"}} (arrays per state, lo/hi = 2.5th and 97.5th percentiles),
    or None if nothing in the network has an interval. With `budget` (seconds) the redraws stop
    early on a large network, but never before `least` of them are done."""
    import time as _time
    t0 = _time.monotonic()
    redraws = Redraws(net, evidence, seed)
    if not redraws.unc:
        return None
    for i in range(runs):
        if not redraws.step():
            continue
        if progress and progress(i + 1, runs) is False:
            break
        if budget is not None and i + 1 >= least and _time.monotonic() - t0 > budget:
            break
    return redraws.result()


class Redraws:
    """The work of uncertainty(), one redraw at a time, so that a window can do other things in between."""

    def __init__(self, net: Network, evidence=None, seed: int = 1, engine=None):
        self.net = net
        self.ev = dict(net.evidence if evidence is None else evidence)
        self.unc = [n for n in net.nodes.values() if n.kind == CHANCE and n.has_uncertainty()]
        self.rng = np.random.default_rng(seed)
        self.eng = engine or net.engine()
        self.acc = {nid: [] for nid, n in net.nodes.items() if n.kind != UTILITY}
        self.done = 0

    def step(self) -> bool:
        self.done += 1
        r = self.eng.infer(self.ev, partial=True,
                           node_overrides={n.id: D.perturbed(self.net, n, self.rng) for n in self.unc})
        if r.error:
            return False
        for nid, got in self.acc.items():
            got.append(r[nid])
        return True

    def result(self) -> dict:
        out = {}
        for nid, lst in self.acc.items():
            if not lst:
                continue
            a = np.array(lst)
            out[nid] = {"mean": a.mean(axis=0), "lo": np.percentile(a, 2.5, axis=0), "hi": np.percentile(a, 97.5, axis=0)}
        out["_runs"] = len(next(iter(self.acc.values()))) if self.acc else 0
        return out


# ------------------------------------------------------------------ decisions

def expected_utilities(net: Network, evidence=None) -> dict:
    """{decision node: {option: expected utility}} under the current evidence."""
    ev = dict(net.evidence if evidence is None else evidence)
    utils = [n for n in net.nodes.values() if n.kind == UTILITY]
    out = {}
    if not utils:
        return out
    eng = net.engine()
    for d in net.nodes.values():
        if d.kind != DECISION:
            continue
        row = {}
        for s in d.states:
            e2 = dict(ev)
            e2[d.id] = {"kind": "hard", "state": s.name}
            r = eng.infer(e2)
            if r.error or r._comp is None or set(G.unknown_ids(net, e2)) & {u.id for u in utils}:
                row[s.name] = float("nan")          # (no score without the numbers it needs)
                continue
            total = 0.0
            for u in utils:
                if u.id not in r._comp.util_factor:
                    continue
                joint = r._comp.utility_parent_joint(r._psi, u.id)
                total += float((joint * u.table).sum())
            row[s.name] = total
        out[d.id] = row
    return out


# ------------------------------------------------------------------ arc reversal

def reverse_arc(net: Network, parent: str, child: str):
    """Reverse an arrow while keeping the joint distribution the same (Shachter's arc reversal).
    Both nodes end up with each other's other parents."""
    p, c = net.nodes[parent], net.nodes[child]
    if p.kind != CHANCE or c.kind != CHANCE:
        raise ModelError("Only arrows between chance nodes can be reversed")
    if (parent, child) not in net.arcs or not net.arcs[(parent, child)].used:
        raise ModelError("No such arrow")
    # another directed path parent -> ... -> child would create a loop
    ch = net.children_map()
    stack, seen = [x for x in ch[parent] if x != child], set()
    while stack:
        x = stack.pop()
        if x == child:
            raise ModelError("This arrow cannot be reversed: there is another path from "
                             f"{p.name} to {c.name}, so reversing it would create a loop.")
        if x not in seen:
            seen.add(x)
            stack.extend(ch[x])
    pa_p = list(p.parents)
    pa_c = [x for x in c.parents if x != parent]
    union = list(dict.fromkeys(pa_p + pa_c))
    cards = {x: net.nodes[x].n for x in union}
    size = p.n * c.n * math.prod(cards.values())
    if size > 2_000_000:
        raise ModelError("The reversed tables would be too large")
    tp = D.full_cpt(net, p)      # (pa_p..., p)
    tc = D.full_cpt(net, c)      # (c.parents..., c)
    letters = {x: i for i, x in enumerate(union)}
    P, C = len(union), len(union) + 1
    joint = np.einsum(tp, [letters[x] for x in pa_p] + [P],
                      tc, [(P if x == parent else letters[x]) for x in c.parents] + [C],
                      list(range(len(union))) + [P, C])       # (union..., p, c)
    new_c = joint.sum(axis=-2)                                   # (union..., c)
    with np.errstate(divide="ignore", invalid="ignore"):
        new_p = np.where(new_c[..., None, :] > 0, joint / new_c[..., None, :], 1.0 / p.n)   # (union..., p, c)
    new_p = np.moveaxis(new_p, -1, -2)                           # (union..., c, p)
    arc = net.arcs[(parent, child)]
    info = arc.to_dict()
    net.remove_arc(parent, child)
    for x in union:
        if x not in c.parents:
            net.add_arc(x, child)
        if x not in p.parents:
            net.add_arc(x, parent)
    new = net.add_arc(child, parent)
    new._info_from_dict(info)
    net.reorder_parents(child, union)
    net.reorder_parents(parent, union + [child])
    net.set_table(child, new_c)
    net.set_table(parent, new_p)


# ------------------------------------------------------------------ how one parent changes a node

def response(net: Network, child: str, parent: str, weights: dict | None = None, max_configs: int = 2048,
             curve_points: int = 61, seed: int = 1, numbers: dict | None = None) -> dict:
    """How `child` answers to each state of `parent`, read from the child's own definition.

    The child's other parents are averaged at the probabilities in `weights` ({parent id: array}); without it they
    are averaged at what the network gives them with nothing observed. `numbers` holds exact values that were entered
    for other parents ({parent id: 9.5}); an equation works with them instead of the middle of a range. Returns
      x_names   the parent's states
      x_values  their numbers, or None when the parent's states carry none
      dist      array (parent states, child states): the child's probabilities at each parent state
      expected  the child's average value at each parent state, or None when its states carry no numbers. When an
                equation gives the number itself, it is that number, not the middle of the range it falls in
      held      [(parent, state)] for other parents whose chances are not known, kept at one state instead
      curve     {"x": [...], "y": [...], "what": "p" | "expected"} for an equation node whose parent is numeric:
                the equation followed between and beyond the parent's states; else None."""
    c, p = net.nodes[child], net.nodes[parent]
    if c.kind != CHANCE or parent not in c.parents:
        raise ModelError(f"{p.name} is not a parent of {c.name}")
    pi = c.parents.index(parent)
    cards = D.parent_cards(net, c)
    others = [k for k in range(len(cards)) if k != pi]
    numbers = {k: float(v) for k, v in (numbers or {}).items() if k in c.parents and k != parent}
    if numbers and c.def_type == "expression":
        c = copy.copy(c)
        c.invalidate()
        c._exact = numbers
    if weights is None:
        res = _infer(net, {})
        weights = {pid: res[pid] for pid in c.parents}
    w_list, held = [], []
    for k in others:
        w = np.asarray(weights.get(c.parents[k]) if weights.get(c.parents[k]) is not None else np.ones(cards[k]), dtype=float)
        if len(w) == cards[k] and np.isnan(w).any():        # nobody knows how common it is: hold it at one state
            q = net.nodes[c.parents[k]]
            at = G.absent_level(net, q)
            at = cards[k] // 2 if at is None else at
            held.append((q.id, q.states[at].name))
            w = np.eye(cards[k])[at]
        if len(w) != cards[k] or not np.isfinite(w).all() or w.sum() <= 0:
            w = np.ones(cards[k])
        w_list.append(w / w.sum())
    if math.prod(cards[k] for k in others) <= max_configs:
        oc = D.all_configs(tuple(cards[k] for k in others)) if others else np.zeros((1, 0), dtype=np.int64)
        ow = np.ones(len(oc))
        for j, w in enumerate(w_list):
            ow = ow * w[oc[:, j]]
    else:
        rng = np.random.default_rng(seed)
        oc = np.stack([rng.choice(len(w), size=max_configs, p=w) for w in w_list], axis=1)
        ow = np.ones(len(oc))
    ow = ow / ow.sum()
    m, kp = len(oc), cards[pi]
    cfg = np.zeros((m * kp, len(cards)), dtype=np.int64)
    for j, k in enumerate(others):
        cfg[:, k] = np.repeat(oc[:, j], kp)
    cfg[:, pi] = np.tile(np.arange(kp), m)
    P = D.cond_dist(net, c, cfg).reshape(m, kp, c.n)
    dist = np.einsum("m,mks->ks", ow, P)
    cv = c.state_values() if c.n > 2 or any(s.value is not None or s.lo is not None for s in c.states) else None
    xv = p.state_values() if any(s.value is not None or s.lo is not None for s in p.states) else None
    out = {"x_names": [s.label or s.name for s in p.states], "x_values": None if xv is None else [float(v) for v in xv],
           "dist": dist, "expected": None if cv is None else dist @ cv, "curve": None, "held": held}

    def states_of(conf, i):
        return {parent: i, **{c.parents[k]: int(conf[j]) for j, k in enumerate(others)}}
    exact = None
    if cv is not None and c.def_type == "expression":
        got = [[D.expression_value(net, c, states_of(conf, i), numbers) for i in range(kp)] for conf in oc[ow > 0]]
        if all(v is not None for r in got for v in r):
            exact = ow[ow > 0] @ np.array(got, dtype=float)
            out["expected"] = exact
    if c.def_type == "expression" and xv is not None and len(set(xv)) > 1 and not D.formula_compares(c, parent):
        lo, hi = float(min(xv)), float(max(xv))
        edges = [float(s.lo) for s in p.states if s.lo is not None] + [float(s.hi) for s in p.states if s.hi is not None]
        if edges:
            lo, hi = min(lo, min(edges)), max(hi, max(edges))
        keep = np.flatnonzero(ow > 0)            # every situation the dots count, or the curve would miss them
        few = int(np.clip(20000 // len(keep), 15, curve_points))
        xs = np.union1d(np.linspace(lo, hi, few), xv)
        kw = ow[keep] / ow[keep].sum()
        ys = []
        try:
            for x in xs:
                if exact is not None:
                    at = [D.expression_value(net, c, states_of(conf, 0), {**numbers, parent: float(x)}) for conf in oc[keep]]
                    if any(v is None for v in at):
                        raise ModelError("The equation gives no number here")
                    ys.append(float(kw @ np.array(at)))
                    continue
                acc = np.zeros(c.n)
                for wgt, conf in zip(kw, oc[keep]):
                    states = {c.parents[k]: int(conf[j]) for j, k in enumerate(others)}
                    acc += wgt * D.expression_at(net, c, {"states": states, parent: float(x)})
                ys.append(float(acc @ cv) if cv is not None else float(acc[0]))
            out["curve"] = {"x": [float(x) for x in xs], "y": ys, "what": "expected" if cv is not None else "p"}
        except ModelError:
            out["curve"] = None
    return out
