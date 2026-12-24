"""How a node's conditional probabilities are produced.

Four kinds of definition, all exposed through `cond_dist` (probabilities for a batch of
parent configurations) and `full_cpt` (the whole table):

  table       an explicit conditional probability table
  noisy       noisy-OR / noisy-MAX with a leak: one number per cause
  effects     baseline risk plus one multiplier (odds ratio or relative risk) per parent state
  expression  a formula over the parents' names
"""
from __future__ import annotations

import ast
import copy
import json
import math
import re

import numpy as np

from .model import CHANCE, DEF_EFFECTS, DEF_EXPR, DEF_NOISY, DEF_TABLE, ModelError, Node, normalize_rows

MAX_FULL_CPT = 4_000_000     # entries; beyond this a table is never materialized
EPS = 1e-12
CRUMB = 2e-15       # what rounding can leave of a sum that is really 1 or 0


def leftover(total):
    """What is left of 1 after `total` (a number or an array): exactly 0 once nothing but rounding is left. A crumb of
    1e-16 there would make an impossible state possible, and a finding of that state would get an answer."""
    rest = 1.0 - np.asarray(total, dtype=float)
    rest = np.where(rest <= CRUMB, 0.0, np.minimum(rest, 1.0))
    return float(rest) if rest.ndim == 0 else rest


# ------------------------------------------------------------------ public

def parent_cards(net, n: Node) -> tuple:
    return tuple(net.nodes[p].n for p in n.parents)


def cpt_size(net, n: Node) -> int:
    size = n.n
    for p in n.parents:
        size *= net.nodes[p].n
    return size


def all_configs(cards, most: int | None = None) -> np.ndarray:
    """All parent configurations, last parent varying fastest, shape (prod, k); of more than `most` only the first."""
    if not cards:
        return np.zeros((1, 0), dtype=np.int64)
    if most is not None and math.prod(cards) > most:
        left, out = np.arange(most), np.empty((most, len(cards)), dtype=np.int64)
        for j in range(len(cards) - 1, -1, -1):
            left, out[:, j] = np.divmod(left, cards[j])
        return out
    grids = np.indices(cards).reshape(len(cards), -1).T
    return np.ascontiguousarray(grids)


def cond_dist(net, n: Node, cfg: np.ndarray) -> np.ndarray:
    """P(node | parents) for each row of `cfg` (m x n_parents state indices) -> (m, n_states)."""
    if n.kind != CHANCE:
        return np.full((len(cfg), max(1, n.n)), 1.0 / max(1, n.n))
    t = n.def_type
    if t == DEF_TABLE:
        table = _table(net, n)
        if cfg.shape[1] == 0:
            return np.broadcast_to(table, (len(cfg), n.n))
        return table[tuple(cfg.T)]
    if t == DEF_NOISY:
        return _noisy_dist(net, n, cfg)
    if t == DEF_EFFECTS:
        return _effects_dist(net, n, cfg)
    if t == DEF_EXPR:
        return _expr_dist(net, n, cfg)
    raise ModelError(f"{n.id}: unknown definition type {t!r}")


def _table(net, n: Node) -> np.ndarray:
    """A typed table as the calculation uses it. A row that does not add up to 1 (yet) is scaled, so that a
    half-finished table cannot bend the answers of the nodes above it; `validate` tells the user about it."""
    t = n.table
    c = n._cpt_cache
    if c is not None and c[0] == net.param_rev and len(c) == 3 and c[2] is t:
        return c[1]
    if t is None:
        raise ModelError(f"{n.name} has no table yet.")
    s = t.sum(axis=-1)
    out = t
    if t.size:
        if not np.all(np.isfinite(s)):
            raise ModelError(f"The table of {n.name} has empty cells.")
        if t.min() < 0:
            raise ModelError(f"The table of {n.name} has a chance below zero.")
        if s.min() <= 0:
            raise ModelError(f"The table of {n.name} has a row with only zeros.")
        if np.abs(s - 1.0).max() > 1e-9:
            out = t / s[..., None]
    n._cpt_cache = (net.param_rev, out, t)
    return out


def full_cpt(net, n: Node) -> np.ndarray:
    """The whole table, shape (*parent_cards, n_states). Cached on the node."""
    if n.kind != CHANCE:
        raise ModelError(f"{n.id} is not a chance node")
    if n.def_type == DEF_TABLE:
        return _table(net, n)
    key, c = net.param_rev, n._cpt_cache
    if c is not None and c[0] == key and len(c) == 2:
        return c[1]
    cards = parent_cards(net, n)
    size = cpt_size(net, n)
    if size > MAX_FULL_CPT:
        raise ModelError(f"{n.id}: with {len(n.parents)} parents the full table would have "
                         + (f"{size:,} entries" if size < 1e12 else "more entries than any computer can hold"))
    t = cond_dist(net, n, all_configs(cards)).reshape(cards + (n.n,))
    n._cpt_cache = (key, t)
    return t


def validate(net, n: Node) -> list[str]:
    """Problems with a node's definition, as plain sentences (empty = fine)."""
    out = []
    if n.kind != CHANCE:
        return out
    try:
        if n.def_type == DEF_TABLE:
            t = n.table
            if np.any(np.isnan(t)):
                out.append("The table has empty cells.")
            s = t.sum(axis=-1)
            if np.any(np.abs(s - 1) > 1e-6):
                bad = int(np.sum(np.abs(s - 1) > 1e-6))
                out.append("1 column of the table does not add up to 1. Until it does, the calculation scales it."
                           if bad == 1 else f"{bad} columns of the table do not add up to 1. Until they do, "
                                            "the calculation scales them.")
        elif n.def_type == DEF_EXPR:
            compile_expression(n.expression)
            if cpt_size(net, n) <= 4096:
                full_cpt(net, n)
            for pid, word in unknown_states(net, n):
                p = net.nodes[pid]
                out.append(f'The equation compares {p.name} with "{word}", which is not one of its states '
                           f"({', '.join(p.state_names)}), so that part is never true.")
        elif cpt_size(net, n) <= 4096:
            full_cpt(net, n)
    except Exception as e:            # noqa: BLE001 - shown to the user
        out.append(str(e))
    return out


def cautions(net, n: Node) -> list[str]:
    """Things about a definition that work but may not be what was meant, as plain sentences."""
    out = []
    if n.kind != CHANCE:
        return out
    if n.def_type == DEF_EFFECTS and n.effects and n.effects.get("scale", "odds") == "risk" and not own_chances(n):
        try:
            base = _effects_base(net, n)
            top = base[:-1].copy()
            if rules_of(n) and cpt_size(net, n) <= MAX_FULL_CPT:
                all_ = np.prod(_effect_parts(net, n, n.effects, all_configs(parent_cards(net, n))), axis=0)
                top = top * all_[int(np.argmax(all_ @ top))]
            else:
                for m in _effects_mats(net, n, n.effects):
                    top = top * np.maximum(m, 0).max(axis=0)
            if top.sum() > 1 + 1e-9:
                out.append("With every risk factor present, the relative risks times the starting chance come to "
                           f"{top.sum() * 100:.0f}%. A chance cannot pass 100%, so it is held there. “Give every "
                           "cause its own chance” (Analyze > Check for double counting) avoids this.")
        except (ModelError, ValueError, TypeError):
            pass
    out += [f"A number that depends on the situation is not used: {why}." for why in
            (rule_problem(net, n, r) for r in rules_of(n)) if why]
    out += rule_clashes(net, n)
    if n.def_type == DEF_EXPR and n.parents:
        try:
            names = compile_expression(n.expression)[1]
        except ModelError:
            return out
        left = [net.nodes[p].name for p in n.parents if p not in names]
        if left:
            out.append(f"The equation does not mention {', '.join(left)}, so {'it has' if len(left) == 1 else 'they have'} "
                       f"no effect on {n.name}.")
    return out


# ------------------------------------------------------------------ noisy-OR / noisy-MAX

def default_noisy(net, n: Node) -> dict:
    off = [0.0] * (n.n - 1) + [1.0]
    return {"leak": list(off), "strengths": {p: {} for p in n.parents}}


def _off_vector(k):
    return np.array([0.0] * (k - 1) + [1.0])


def noisy_strength(net, n: Node, pid: str, pstate: str) -> np.ndarray:
    d = n.noisy or {}
    v = d.get("strengths", {}).get(pid, {}).get(pstate)
    if v is None:
        return _off_vector(n.n)
    if len(v) != n.n:
        raise ModelError(f"{n.name}: the strength of {net.nodes[pid].name} = {pstate} has {len(v)} numbers for "
                         f"{n.n} states. Type it again.")
    v = np.array(v, dtype=float)
    return v if v.sum() > 0 else _off_vector(n.n)


def _noisy_cumulative(net, n: Node):
    """Per parent: matrix (parent_card, n) of P(child index >= y | only this parent)."""
    d = n.noisy or default_noisy(net, n)
    leak = np.array(d.get("leak") or _off_vector(n.n), dtype=float)
    if len(leak) != n.n:
        raise ModelError(f"{n.name}: the chance without any cause has {len(leak)} numbers for {n.n} states. "
                         "Type it again.")
    if not leak.sum() > 0:
        leak = _off_vector(n.n)
    leak = leak / leak.sum()
    mats = []
    for pid in n.parents:
        p = net.nodes[pid]
        m = np.zeros((p.n, n.n))
        for si, st in enumerate(p.states):
            v = noisy_strength(net, n, pid, st.name)     # missing = no effect (the absent state)
            v = v / max(v.sum(), EPS)
            m[si] = np.cumsum(v[::-1])[::-1]
        mats.append(m)
    return np.cumsum(leak[::-1])[::-1], mats


def _noisy_dist(net, n: Node, cfg):
    cl, mats = _noisy_cumulative(net, n)
    c = np.broadcast_to(cl, (len(cfg), n.n)).copy()
    for i, m in enumerate(mats):
        c *= m[cfg[:, i]]
    out = c.copy()
    out[:, :-1] -= c[:, 1:]
    return np.clip(out, 0.0, 1.0)


def noisy_chain(net, n: Node):
    """Decompose a noisy-MAX node into a chain of small factors.

    Returns a list of arrays. Step 0 has shape (card(X0), n); step k>0 has shape (n, card(Xk), n)
    for (previous accumulator, parent k, accumulator). The last accumulator is the node itself.
    """
    cl, mats = _noisy_cumulative(net, n)
    k = n.n
    leak = cl.copy()
    leak[:-1] -= cl[1:]
    out = []
    # P(Z = a | x) per parent from cumulative
    dists = []
    for m in mats:
        z = m.copy()
        z[:, :-1] -= m[:, 1:]
        dists.append(z)
    for i, (m, z) in enumerate(zip(mats, dists)):
        card = m.shape[0]
        f = np.zeros((k, card, k))
        # accumulator index = min(prev index, Z index)   (index 0 = strongest)
        for b in range(k):
            for a in range(k):
                if a < b:
                    f[b, :, a] = z[:, a]
                elif a == b:
                    f[b, :, a] = m[:, b]          # P(Z index >= b)
        if i == 0:
            f = np.einsum("b,bxa->xa", leak, f)
        out.append(f)
    return out


def noisy_from_table(net, n: Node) -> dict:
    """Best noisy-MAX reading of an explicit table (exact if the table already is noisy-MAX)."""
    t = full_cpt(net, n)
    cards = parent_cards(net, n)
    off = tuple(c - 1 for c in cards)
    leak = np.array(t[off], dtype=float)
    cl = np.cumsum(leak[::-1])[::-1]
    d = {"leak": leak.tolist(), "strengths": {}}
    for i, pid in enumerate(n.parents):
        p = net.nodes[pid]
        d["strengths"][pid] = {}
        for si in range(p.n - 1):
            idx = list(off)
            idx[i] = si
            row = np.array(t[tuple(idx)], dtype=float)
            cr = np.cumsum(row[::-1])[::-1]
            with np.errstate(all="ignore"):
                g = np.where(cl > EPS, cr / cl, 1.0)
            g = np.minimum.accumulate(np.clip(g, 0, 1)[::-1])[::-1]
            g[0] = 1.0
            z = g.copy()
            z[:-1] -= g[1:]
            d["strengths"][pid][p.states[si].name] = np.clip(z, 0, 1).tolist()
    return d


# ------------------------------------------------------------------ effects (odds ratio / relative risk)

def default_effects(net, n: Node, scale="odds") -> dict:
    base = [0.1 / max(1, n.n - 1)] * (n.n - 1) + [0.9]
    ref = {p: net.nodes[p].states[absent_state(net.nodes[p])].name for p in n.parents
           if absent_state(net.nodes[p]) != net.nodes[p].n - 1}
    return {"scale": scale, "baseline": base, "ref": ref, "factors": {p: {} for p in n.parents}}


_NO_WORDS = {"no", "none", "absent", "never", "false", "0", "negative", "neg", "n", "normal", "not present", "without", "off"}


def says_absent(s) -> bool:
    """Does the name of this state say that something is not there ("no", "absent", "negative", ...)?"""
    return any(" ".join(str(t or "").lower().split()) in _NO_WORDS for t in (s.name, s.label))


def absent_state(p: Node) -> int:
    """The state of a parent that means "it is not there": the only one whose name says so, else the last."""
    says = [i for i, s in enumerate(p.states) if says_absent(s)]
    return says[0] if len(says) == 1 else p.n - 1


def noisy_levels(net, n: Node, pid: str) -> list[int]:
    """The parent's states that need a strength: all but the one that means absent."""
    p = net.nodes[pid]
    off = [i for i, s in enumerate(p.states) if noisy_strength(net, n, pid, s.name)[-1] >= 1.0]
    absent = absent_state(p)
    skip = absent if absent in off or not off else (off[-1] if off else None)
    if not off:
        return list(range(p.n))
    return [i for i in range(p.n) if i != skip]


def effects_ref_index(net, n: Node, pid: str) -> int:
    p = net.nodes[pid]
    name = (n.effects or {}).get("ref", {}).get(pid)
    if name is not None:
        try:
            return p.state_index(name)
        except ModelError:
            pass
    return p.n - 1


def _effects_mats(net, n: Node, d: dict) -> list[np.ndarray]:
    return [_effects_mat(net, n, d, pid) for pid in n.parents]


def _effects_mat(net, n: Node, d: dict, pid: str) -> np.ndarray:
    """The ratios of one parent: (its states x states of the node but the last), 1 where it changes nothing."""
    p = net.nodes[pid]
    ref = effects_ref_index(net, n, pid)
    m = np.ones((p.n, n.n - 1))
    fs = d.get("factors", {}).get(pid, {}) or {}
    for si, st in enumerate(p.states):
        if si == ref:
            continue
        f = fs.get(st.name)
        if f is None:
            continue
        v = f.get("v") if isinstance(f, dict) else f
        if v is None:
            continue
        v = np.atleast_1d(np.array(v, dtype=float))
        if len(v) == 1 and n.n - 1 > 1:
            v = np.repeat(v, n.n - 1)
        if len(v) == n.n - 1:
            m[si] = np.where(np.isnan(v), 1.0, v)
    return m


def rule_clashes(net, n: Node) -> list[str]:
    """Pairs of rules that are equally close, can hold at the same time, and give the same arrow different numbers."""
    rules = [r for r in rules_of(n) if not r.get("times") and not rule_problem(net, n, r)]
    out = []
    for i, a in enumerate(rules):
        for b in rules[i + 1:]:
            both = [p for p in a["of"] if p in b["of"]]
            if not both or rule_rank(a) != rule_rank(b) or np.allclose(rule_ratio(n, a), rule_ratio(n, b)) and set(a["of"]) == set(b["of"]):
                continue
            if not a.get("any") and not b.get("any") and any(
                    p in b["when"] and not set(states) & set(b["when"][p]) for p, states in a["when"].items()):
                continue
            out.append(f"Two numbers for {net.nodes[both[0]].name} → {n.name} can hold at the same time. The one listed first is used.")
    return out


def _effects_base(net, n: Node) -> np.ndarray:
    d = n.effects or default_effects(net, n)
    if not d.get("baseline"):
        d = default_effects(net, n)
    base = np.array(d["baseline"], dtype=float)
    if len(base) != n.n:
        raise ModelError(f"{n.name}: the starting chance has {len(base)} numbers for {n.n} states. Type it again.")
    if not np.all(np.isfinite(base)) or base.min() < 0 or not base.sum() > 0:
        raise ModelError(f"{n.name}: the starting chance is not filled in.")
    return base / base.sum()


def own_chances(n: Node) -> bool:
    """Relative risks where every cause gets a chance of its own instead of multiplying the others'."""
    d = n.effects or {}
    return n.def_type == DEF_EFFECTS and n.n == 2 and d.get("scale") == "risk" and d.get("combine") == "own"


# ---- numbers that change with the situation
#
# effects["rules"] is a list of dictionaries, each a number that takes over in some combinations of the parents' states:
#   "when"   {parent: [its states]}    the combination it is for
#   "any"    True: one of these is enough ("A and/or B"); otherwise all of them must hold
#   "of"     [parents]                 whose own ratios it stands in for: one arrow, or several together
#   "times"  True: the ratio is multiplied on top of the arrow's own number (a paper's interaction term)
#   "v", "lo", "hi"                    the ratio, one for each state but the last, like any other ratio here
#   "source", "note"                   the paper it comes from (uid) and a remark
# Where two of them speak about the same arrow, the one with more conditions holds, then the one listed first.

def rules_of(n: Node) -> list[dict]:
    d = n.effects if n.def_type == DEF_EFFECTS else None
    return [r for r in (d or {}).get("rules") or [] if isinstance(r, dict)]


def rule_rank(r: dict) -> float:
    """How closely a rule describes a situation: the number of conditions, and less than one when any of them will do."""
    k = len(r.get("when") or {})
    return k if not r.get("any") else 1.0 / (1 + k)


def rule_ratio(n: Node, r: dict) -> np.ndarray | None:
    """The ratio of a rule for each state but the last, None when it has none that can be used."""
    try:
        v = np.atleast_1d(np.array(r.get("v"), dtype=float))
    except (TypeError, ValueError):
        return None
    if len(v) == 1 and n.n > 2:
        v = np.repeat(v, n.n - 1)
    return v if len(v) == n.n - 1 and np.all(np.isfinite(v)) and v.min() >= 0 else None


def rule_problem(net, n: Node, r: dict) -> str:
    """Why a rule cannot be used, in plain words; "" when it can. Rules with a problem take no part in the calculation."""
    when, of = r.get("when") or {}, r.get("of") or []
    if not when or not of:
        return "it does not say when it holds or whose number it replaces"
    for p in [*when, *of]:
        if p not in n.parents:
            who = net.nodes[p].name if p in net.nodes else p
            return f"there is no arrow from {who} in the calculation"
    for p, states in when.items():
        bad = [s for s in states if s not in net.nodes[p].state_names]
        if bad or not states:
            return f"{net.nodes[p].name} has no state “{bad[0] if bad else ''}”"
    if rule_ratio(n, r) is None:
        return "it has no ratio that can be used"
    ref = {p: net.nodes[p].states[effects_ref_index(net, n, p)].name for p in {*when, *of}}
    for p in of:
        if ref[p] in when.get(p, [ref[p]]):
            return f"it does not say for which state of {net.nodes[p].name} the ratio is"
    hits = [ref[p] in states for p, states in when.items()]
    if any(hits) if r.get("any") else all(hits):
        return "it would also hold when no cause is present, which is what the starting chance is for"
    return ""


def rule_hits(net, n: Node, r: dict, cfg: np.ndarray) -> np.ndarray:
    """In which rows of parent states does the combination of a rule hold?"""
    any_ = bool(r.get("any"))
    out = np.zeros(len(cfg), dtype=bool) if any_ else np.ones(len(cfg), dtype=bool)
    for p, states in r["when"].items():
        node = net.nodes[p]
        ok = np.zeros(node.n, dtype=bool)
        ok[[node.state_index(s) for s in states]] = True
        hit = ok[cfg[:, n.parents.index(p)]]
        out = out | hit if any_ else out & hit
    return out


def rule_use(net, n: Node, cfg, d: dict | None = None) -> list[tuple[int, np.ndarray]]:
    """[(place of a rule in the list, the rows of parent states in which it is the one that is used)]."""
    rules = (d or n.effects or {}).get("rules") or []
    good = [i for i, r in enumerate(rules) if isinstance(r, dict) and not rule_problem(net, n, r)]
    good.sort(key=lambda i: (-rule_rank(rules[i]), i))
    taken = np.zeros((len(cfg), len(n.parents)), dtype=bool)
    out = []
    for i in good:
        r = rules[i]
        if r.get("times"):
            continue
        at = [n.parents.index(p) for p in dict.fromkeys(r["of"])]
        hit = rule_hits(net, n, r, cfg) & ~taken[:, at].any(axis=1)
        taken[np.ix_(hit, at)] = True
        out.append((i, hit))
    for i in good:
        if rules[i].get("times"):       # on top of the arrow's own number, where no other rule has replaced it
            out.append((i, rule_hits(net, n, rules[i], cfg) & ~taken[:, n.parents.index(rules[i]["of"][0])]))
    return out


def _effect_parts(net, n: Node, d: dict, cfg) -> list[np.ndarray]:
    """The ratios at work in each row of parent states: one array (rows x states but the last) for each parent and each
    rule. Where a rule stands in for some parents, theirs are 1. Their product is what the starting chance is changed by."""
    parts = [m[cfg[:, i]] for i, m in enumerate(_effects_mats(net, n, d))]
    if not d.get("rules"):
        return parts
    extra = []
    for k, hit in rule_use(net, n, cfg, d):
        r = d["rules"][k]
        at = [n.parents.index(p) for p in dict.fromkeys(r["of"])]
        if r.get("times"):
            parts[at[0]][hit] *= rule_ratio(n, r)
        elif hit.any():
            for i in at:
                parts[i][hit] = 1.0
            x = np.ones((len(cfg), n.n - 1))
            x[hit] = rule_ratio(n, r)
            extra.append(x)
    return parts + extra


def _own_dist(net, n: Node, d, base, cfg):
    """Each cause that raises the chance works by itself: it brings the thing about in some of those the others missed.
    With one cause alone the chance is exactly the starting chance times its relative risk, as when multiplying. With
    several it stays below 100%. What lowers the chance multiplies, which can never pass 100%."""
    b = base[0]
    missed, less = np.full(len(cfg), 1.0 - b), np.ones(len(cfg))
    for part in _effect_parts(net, n, d, cfg):
        r = part[:, 0]
        up = np.maximum(r, 1.0)
        missed *= np.clip((1.0 - b * up) / (1.0 - b), 0.0, 1.0) if b < 1 else 1.0
        less *= np.minimum(r, 1.0)
    p = (1.0 - missed) * less
    out = np.empty((len(cfg), 2))
    out[:, 0] = p
    out[:, 1] = np.where(less >= 1.0, missed, 1.0 - p)
    return out


def effects_matter(net, n: Node, pid: str) -> bool:
    """Does it ever make a difference which state this parent of a node with risk factors is in? Told by the ratios and not by
    the chances: with a hundred causes at once a chance is next to 100% anyway, and with none of them it can be next to 0."""
    d, base = n.effects or default_effects(net, n), _effects_base(net, n)
    j, cards = n.parents.index(pid), parent_cards(net, n)
    if not rules_of(n):
        mult = list(_effects_mat(net, n, d, pid)[:, None])
    else:
        if math.prod(cards) <= 4096:
            cfg = all_configs(cards)
        else:
            rng = np.random.default_rng(1)
            cfg = np.stack([rng.integers(0, k, 1000) for k in cards], axis=1)
            cfg[0] = [effects_ref_index(net, n, p) for p in n.parents]
        mult = []
        for i in range(cards[j]):
            cfg[:, j] = i
            mult.append(np.prod(_effect_parts(net, n, d, cfg), axis=0))
    if np.count_nonzero(base) > 1 and (base[-1] > 0 or d.get("scale", "odds") == "odds"):
        top = np.max(mult, axis=0)              # each next to the largest of them, on an even starting chance
        base, mult = (base > 0) / np.count_nonzero(base), [m / np.where(top > 0, top, 1.0) for m in mult]
    chances = [_effects_changed(d, base, m) for m in mult]
    return any(np.abs(c - chances[0]).max() > 1e-9 for c in chances[1:])


def _effects_dist(net, n: Node, cfg):
    d = n.effects or default_effects(net, n)
    base = _effects_base(net, n)
    if own_chances(n):
        return _own_dist(net, n, d, base, cfg)
    mult = np.ones((len(cfg), n.n - 1))
    for part in _effect_parts(net, n, d, cfg):
        mult *= part
    return _effects_changed(d, base, mult)


def _effects_changed(d: dict, base: np.ndarray, mult: np.ndarray) -> np.ndarray:
    """The starting chance after it was changed by these ratios, one row for each row of them."""
    out = np.empty((len(mult), len(base)))
    if d.get("scale", "odds") == "risk":
        p = base[:-1] * mult
        s = p.sum(axis=1, keepdims=True)
        p = np.where(s > 1, p / np.maximum(s, EPS), p)
        out[:, :-1] = p
        out[:, -1] = np.where(s[:, 0] >= 1, 0.0, leftover(s[:, 0]))
    else:                                       # (a starting chance of 0 stays 0, whatever the ratios)
        w = np.concatenate([base[:-1] * mult, np.full((len(mult), 1), base[-1])], axis=1)
        s = w.sum(axis=1, keepdims=True)
        out[:] = np.divide(w, s, out=np.zeros_like(w), where=s > 0)
        out[s[:, 0] <= 0, -1] = 1.0
    return out


def effects_from_table(net, n: Node, scale="odds") -> dict:
    t = full_cpt(net, n)
    cards = parent_cards(net, n)
    ref = tuple(c - 1 for c in cards)
    base = np.clip(np.array(t[ref], dtype=float), EPS, 1)
    d = {"scale": scale, "baseline": base.tolist(), "ref": {}, "factors": {}}
    for i, pid in enumerate(n.parents):
        p = net.nodes[pid]
        d["factors"][pid] = {}
        for si in range(p.n - 1):
            idx = list(ref)
            idx[i] = si
            row = np.clip(np.array(t[tuple(idx)], dtype=float), EPS, 1)
            if scale == "risk":
                v = row[:-1] / base[:-1]
            else:
                v = (row[:-1] / row[-1]) / (base[:-1] / base[-1])
            d["factors"][pid][p.states[si].name] = {"v": [float(f"{x:.12g}") for x in v]}
    never = t.reshape(-1, n.n).max(axis=0) <= 0     # a state no row allows stays impossible (EPS only stood in for it)
    d["baseline"] = [0.0 if x else b for x, b in zip(never, d["baseline"])]
    if scale == "odds" and n.parents and t.size <= 1 << 17:
        better = _effects_fit(net, n, t, cards, d)
        if better is not None:
            return better
    return d


def _effects_fit(net, n: Node, t, cards, read_off: dict) -> dict | None:
    """Reading one ratio per parent off the rows next to the reference row is exact when the table really is
    "baseline times one ratio per parent". When it is not, those few rows can be far from the rest of the
    table, so the ratios are fitted to every row instead (a logistic fit of the table on its parents)."""
    shadow = Node.__new__(Node)
    shadow.__dict__.update(n.__dict__)
    shadow.effects = read_off
    cfg = all_configs(cards)
    want = np.asarray(t, dtype=float).reshape(-1, n.n)
    if np.abs(_effects_dist(net, shadow, cfg) - want).max() < 1e-6:
        return None                      # the table is of this form already
    cols, names = [np.ones(len(cfg))], []
    for i, pid in enumerate(n.parents):
        p = net.nodes[pid]
        for si in range(p.n - 1):
            cols.append((cfg[:, i] == si).astype(float))
            names.append((pid, p.states[si].name))
    X = np.stack(cols, axis=1)
    k = n.n - 1
    beta = np.zeros((X.shape[1], k))
    if k == 1:
        y = np.clip(want[:, 0], 0.0, 1.0)
        b = np.zeros(X.shape[1])
        b[0] = np.log(max(y.mean(), 1e-9) / max(1 - y.mean(), 1e-9))
        for _ in range(60):
            mu = 1 / (1 + np.exp(-np.clip(X @ b, -30, 30)))
            w = np.maximum(mu * (1 - mu), 1e-9)
            step = np.linalg.lstsq(X.T @ (X * w[:, None]) + 1e-9 * np.eye(X.shape[1]), X.T @ (y - mu), rcond=None)[0]
            b = np.clip(b + step, -25, 25)
            if np.abs(step).max() < 1e-10:
                break
        beta[:, 0] = b
    else:
        w = np.clip(want, 1e-6, 1.0)
        for j in range(k):
            beta[:, j] = np.linalg.lstsq(X, np.log(w[:, j] / w[:, -1]), rcond=None)[0]
        beta = np.clip(beta, -25, 25)
    odds = np.exp(beta[0])
    base = np.append(odds, 1.0) / (1 + odds.sum())
    d = {"scale": "odds", "baseline": [float(x) for x in base], "ref": {}, "factors": {pid: {} for pid in n.parents}}
    for row, (pid, state) in zip(beta[1:], names):
        d["factors"][pid][state] = {"v": [float(f"{x:.6g}") for x in np.exp(row)]}
    return d


def conversion_gap(net, n: Node, def_type: str) -> float | None:
    """How far the node's table would move if it were filled in the compact way `def_type`: the largest
    difference in any cell, as a probability. None when it cannot be worked out."""
    import copy
    try:
        before = full_cpt(net, n).copy()
        trial = copy.copy(n)
        trial.__dict__ = dict(n.__dict__)
        if def_type == DEF_NOISY:
            trial.noisy = noisy_from_table(net, n)
        elif def_type == DEF_EFFECTS:
            trial.effects = effects_from_table(net, n)
        else:
            return None
        trial.def_type = def_type
        trial.invalidate()
        return float(np.abs(full_cpt(net, trial) - before).max())
    except Exception:      # noqa: BLE001
        return None


# ------------------------------------------------------------------ expressions

class StateVal:
    """A parent's current state inside a formula: compares to state names, acts as a number
    (the state's value; 1/0 for a yes/no node) and as true/false (true unless it is the last state)."""
    __slots__ = ("node", "i", "_v")

    def __init__(self, node: Node, i: int, value: float):
        self.node, self.i, self._v = node, i, value

    @property
    def name(self):
        return self.node.states[self.i].name

    def __str__(self):
        return self.name

    __repr__ = __str__

    def __hash__(self):
        return hash(self.name)

    def __bool__(self):
        return self.i != self.node.n - 1

    def __float__(self):
        return float(self._v)

    def __int__(self):
        return int(self._v)

    def _num(self, other):
        return float(other) if isinstance(other, StateVal) else other

    def __eq__(self, other):
        if isinstance(other, StateVal):
            return self.name == other.name
        if isinstance(other, str):
            st = self.node.states[self.i]
            return other == st.name or other.lower() == st.name.lower() or (bool(st.label) and other == st.label)
        if isinstance(other, bool):
            return bool(self) == other
        if isinstance(other, (int, float)):
            return self._v == other
        return NotImplemented

    def __ne__(self, other):
        r = self.__eq__(other)
        return r if r is NotImplemented else not r

    def _cmp_val(self, other):
        if isinstance(other, str):          # compare position on the node's scale (first state = highest)
            return (self.node.n - 1 - self.i), (self.node.n - 1 - self.node.state_index(other))
        return self._v, self._num(other)

    def __lt__(self, o):
        a, b = self._cmp_val(o)
        return a < b

    def __le__(self, o):
        a, b = self._cmp_val(o)
        return a <= b

    def __gt__(self, o):
        a, b = self._cmp_val(o)
        return a > b

    def __ge__(self, o):
        a, b = self._cmp_val(o)
        return a >= b

    def __add__(self, o): return self._v + self._num(o)
    def __radd__(self, o): return self._num(o) + self._v
    def __sub__(self, o): return self._v - self._num(o)
    def __rsub__(self, o): return self._num(o) - self._v
    def __mul__(self, o): return self._v * self._num(o)
    def __rmul__(self, o): return self._num(o) * self._v
    def __truediv__(self, o): return self._v / self._num(o)
    def __rtruediv__(self, o): return self._num(o) / self._v
    def __pow__(self, o): return self._v ** self._num(o)
    def __rpow__(self, o): return self._num(o) ** self._v
    def __neg__(self): return -self._v
    def __pos__(self): return self._v
    def __abs__(self): return abs(self._v)


def _f(x):
    return float(x)


def fn_noisy_or(*causes, leak=0.0):
    q = 1.0 - _f(leak)
    for c in causes:
        q *= 1.0 - min(1.0, max(0.0, _f(c)))
    return 1.0 - q


def fn_noisy_and(*requirements, leak=0.0):
    p = 1.0
    for r in requirements:
        p *= min(1.0, max(0.0, _f(r)))
    return p + (1 - p) * _f(leak)


def fn_m_from_n(m, *items):
    return sum(1 for i in items if bool(i)) >= _f(m)


def fn_logistic(x):
    x = _f(x)
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def fn_logit(p):
    p = min(1 - 1e-12, max(1e-12, _f(p)))
    return math.log(p / (1 - p))


def fn_odds_ratio(baseline, *ratios):
    """Baseline probability moved by odds ratios: odds_ratio(0.08, 1.37 if depression else 1, ...)."""
    b = min(1.0, max(0.0, _f(baseline)))
    m = 1.0
    for r in ratios:
        m *= _f(r)
    a = b * m
    return a / (a + 1 - b) if a + 1 - b > 0 else 0.0


def fn_relative_risk(baseline, *ratios):
    p = _f(baseline)
    for r in ratios:
        p *= _f(r)
    return min(1.0, max(0.0, p))


def fn_iff(cond, a, b):
    return a if cond else b


def fn_clip(x, lo=0.0, hi=1.0):
    return min(_f(hi), max(_f(lo), _f(x)))


def fn_val(x):
    return _f(x)


def fn_state(x):
    return str(x)


def fn_count(*items):
    return sum(1 for i in items if bool(i))


def _norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


FUNCTIONS = {
    "noisy_or": fn_noisy_or, "noisy_and": fn_noisy_and, "m_from_n": fn_m_from_n,
    "logistic": fn_logistic, "logit": fn_logit, "odds_ratio": fn_odds_ratio,
    "relative_risk": fn_relative_risk, "iff": fn_iff, "clip": fn_clip, "val": fn_val,
    "state": fn_state, "count": fn_count,
    "exp": lambda x: math.exp(_f(x)), "log": lambda x: math.log(_f(x)), "sqrt": lambda x: math.sqrt(_f(x)),
    "abs": lambda x: abs(_f(x)), "min": lambda *a: min(_f(x) for x in a), "max": lambda *a: max(_f(x) for x in a),
    "pow": lambda a, b: _f(a) ** _f(b), "round": lambda x, n=0: round(_f(x), int(n)),
    "all_of": lambda *a: all(bool(x) for x in a), "any_of": lambda *a: any(bool(x) for x in a),
    "true": True, "false": False, "pi": math.pi,
}

FUNCTION_HELP = [
    ("clip(x)", "A straight line (linear) for a yes/no node: the chance is the sum, held between 0 and 1. "
                "Example: clip(0.05 + 0.30*late_delivery + 0.001*distance)"),
    ("normal(mean, sd)", "A straight line (linear) for a numeric node with ranges: spreads probability around the line. "
                         "Example: normal(20 + 15*late_delivery, 5)"),
    ("logistic(x)", "Turns a score into a probability (logistic regression). Example: logistic(-3.5 + 2.4*late_delivery + 0.012*distance)"),
    ("noisy_or(c1, c2, ..., leak=0)", "Each active cause can produce the effect on its own. Example: noisy_or(0.6*smoke, 0.4*steam, leak=0.05)"),
    ("noisy_and(r1, r2, ..., leak=0)", "The effect needs every requirement. Example: noisy_and(0.9*spark, 0.5*fuel)"),
    ("m_from_n(m, a, b, c, ...)", "True when at least m of the listed parents are present. Example: m_from_n(2, alarm_a, alarm_b, alarm_c)"),
    ("odds_ratio(baseline, or1, or2, ...)", "Baseline risk moved by odds ratios. Example: odds_ratio(0.08, 1.37 if worn_part else 1)"),
    ("relative_risk(baseline, rr1, ...)", "Baseline risk times relative risks, capped at 1. Example: relative_risk(0.05, 2.1 if overheating else 1)"),
    ("iff(test, a, b)  or  a if test else b", "Choose between two values."),
    ("val(parent)", "The numeric value of the parent's current state."),
    ("count(a, b, c)", "How many of the listed parents are present."),
]

_ALLOWED = (ast.Expression, ast.BoolOp, ast.BinOp, ast.UnaryOp, ast.IfExp, ast.Compare, ast.Call, ast.Name,
            ast.Constant, ast.Dict, ast.List, ast.Tuple, ast.keyword, ast.Load, ast.And, ast.Or, ast.Not,
            ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod, ast.USub, ast.UAdd, ast.Eq, ast.NotEq,
            ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn)

_compiled_cache: dict[str, object] = {}

_STRING = r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''


def rename_names(text: str, mapping: dict) -> str:
    """The formula with parents' identifiers replaced, all at once; text inside quotes is left alone."""
    mapping = {a: b for a, b in mapping.items() if a != b}
    if not text or not mapping:
        return text
    names = "|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True))
    return re.sub(_STRING + rf"|\b(?:{names})\b", lambda m: mapping.get(m.group(0), m.group(0)), text)


def names_to_ids(net, n, text: str) -> str:
    """An equation with the names of the node's parents replaced by their identifiers."""
    for p in sorted((net.nodes[i] for i in n.parents), key=lambda p: -len(p.name)):
        text = re.sub(rf"(?<!\w){re.escape(p.name)}(?!\w)", p.id, text, flags=re.I)
    return text


def ids_to_names(net, text: str) -> str:
    """An equation as people read it: names in place of identifiers. For the eye only."""
    names = {i: n.name for i, n in net.nodes.items() if i in text}
    return rename_names(text, {i: name for i, name in names.items()})


def _state_words(text: str, parent: str | None):
    """The quoted state names in a formula: those compared with `parent`, or (None) those that name a state of
    the node itself. -> (text as parsed, [ast constant])"""
    text = (text or "").strip().replace("\n", " ")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        return text, []

    def words(x):
        if isinstance(x, ast.Constant) and isinstance(x.value, str):
            return [x]
        if isinstance(x, (ast.List, ast.Tuple)):
            return [w for e in x.elts for w in words(e)]
        return []

    def is_parent(x):
        if isinstance(x, ast.Call) and isinstance(x.func, ast.Name) and x.func.id == "state" and len(x.args) == 1:
            x = x.args[0]
        return isinstance(x, ast.Name) and x.id == parent
    out, compared = [], set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        items = [node.left] + list(node.comparators)
        compared.update(id(w) for x in items for w in words(x))
        for a, b in zip(items, items[1:]):
            if is_parent(a):
                out += words(b)
            if is_parent(b):
                out += words(a)
    if parent is None:
        out = [w for w in ast.walk(tree) if isinstance(w, ast.Constant) and isinstance(w.value, str)
               and id(w) not in compared]
    return text, out


def rename_state_in(text: str, parent: str | None, old: str, new: str) -> str:
    """The formula after a state got a new name (see _state_words for `parent`)."""
    t, found = _state_words(text, parent)
    hits = {(w.col_offset, w.end_col_offset) for w in found if w.value.lower() == old.lower()}
    if not hits:
        return text
    raw = t.encode("utf-8")             # positions from the parser count bytes
    for a, b in sorted(hits, reverse=True):
        raw = raw[:a] + quoted(new).encode("utf-8") + raw[b:]
    return raw.decode("utf-8")


def quoted(name: str) -> str:
    return json.dumps(str(name), ensure_ascii=False)


def unknown_states(net, n: Node) -> list[tuple[str, str]]:
    """(parent, word) for every comparison with a state name the parent does not have."""
    out = []
    for pid in n.parents:
        p = net.nodes[pid]
        for w in _state_words(n.expression, pid)[1]:
            try:
                p.state_index(w.value)
            except ModelError:
                if (pid, w.value) not in out:
                    out.append((pid, w.value))
    return out


def without_parent(text: str, pid: str) -> str | None:
    """A regression formula without the terms of one parent; None when the formula is of another kind."""
    spec = parse_regression(text)
    if spec is None:
        return None
    spec["terms"] = [t for t in spec["terms"] if t["parent"] != pid]
    return regression_formula(spec)


def compile_expression(text: str):
    text = (text or "").strip()
    if not text:
        raise ModelError("The formula is empty")
    if text in _compiled_cache:
        return _compiled_cache[text]
    try:
        tree = ast.parse(text.replace("\n", " "), mode="eval")
    except SyntaxError as e:
        raise ModelError(f"Formula not understood: {e.msg} (position {e.offset})") from None
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise ModelError(f"Formulas cannot use {type(node).__name__}")
        if isinstance(node, ast.Call) and not isinstance(node.func, ast.Name):
            raise ModelError("Only the built-in functions can be called in a formula")
    code = compile(tree, "<formula>", "eval")
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    _compiled_cache[text] = (code, names)
    return code, names


def _state_number(p: Node, i: int, vals) -> float:
    if vals is not None:
        return float(vals[i])
    if p.n == 2:
        return 1.0 if i == 0 else 0.0
    return float(p.n - 1 - i) / max(1, p.n - 1)


def _bins_normal(n: Node, mean, sd):
    mean, sd = _f(mean), max(1e-9, _f(sd))
    out = []
    # A value below the lowest range or above the highest one belongs to that end state: the
    # ranges say where the states meet, not where the quantity stops. (Otherwise a mean far
    # outside the ranges would leave every state at zero.)
    los = [float(s.lo) for s in n.states if s.lo is not None]
    his = [float(s.hi) for s in n.states if s.hi is not None]
    bottom, top = (min(los) if los else None), (max(his) if his else None)
    for i, s in enumerate(n.states):
        lo = -math.inf if s.lo is None or float(s.lo) == bottom else float(s.lo)
        hi = math.inf if s.hi is None or float(s.hi) == top else float(s.hi)
        if s.lo is None and s.hi is None:
            if s.value is None:
                raise ModelError(f"{n.id}: normal() needs states with ranges or values")
            vals = sorted(float(t.value) for t in n.states if t.value is not None)
            j = vals.index(float(s.value))
            lo = -math.inf if j == 0 else (vals[j - 1] + vals[j]) / 2
            hi = math.inf if j == len(vals) - 1 else (vals[j] + vals[j + 1]) / 2
        out.append(_norm_cdf((hi - mean) / sd) - _norm_cdf((lo - mean) / sd))
    return out


def _only_adds(text: str) -> bool:
    """Is a tiny result of this formula rounding? True when it adds up ordinary numbers; false when it can really give a
    tiny chance (an exponential, a power, a division, small numbers multiplied)."""
    if text not in _adds_cache:
        try:
            tree = ast.parse((text or "").strip().replace("\n", " "), mode="eval")
        except SyntaxError:
            return False
        ok, small = True, 1.0
        for x in ast.walk(tree):
            if isinstance(x, (ast.Pow, ast.Div)) or (isinstance(x, ast.Call) and getattr(x.func, "id", "") not in (
                    "clip", "iff", "min", "max", "abs", "val", "count", "all_of", "any_of", "state")):
                ok = False
            elif isinstance(x, ast.Constant) and isinstance(x.value, (int, float)) and 0 < abs(x.value) < 1:
                small *= abs(x.value)
        if len(_adds_cache) > 5000:
            _adds_cache.clear()
        _adds_cache[text] = ok and small > 1e-12
    return _adds_cache[text]


_adds_cache: dict[str, bool] = {}


def _no_crumbs(n: Node, row: np.ndarray) -> np.ndarray:
    """[0.7, 0.3, 1 - 0.7 - 0.3] leaves 6e-17 for the last state, which is really impossible."""
    tiny = (row > 0) & (row < CRUMB)
    return np.where(tiny, 0.0, row) if tiny.any() and _only_adds(n.expression) else row


_CHANCES = {"logistic", "noisy_or", "noisy_and", "odds_ratio", "relative_risk"}
_chance_cache: dict[str, bool] = {}


def _says_chance(text: str) -> bool:
    """Does this formula say outright that it gives a chance: logistic(...), noisy_or(...), clip(x), or a choice between
    such things?"""
    if text not in _chance_cache:
        def look(t):
            if isinstance(t, ast.IfExp):
                return look(t.body) and look(t.orelse)
            if not isinstance(t, ast.Call):
                return False
            f = getattr(t.func, "id", "")
            if f == "iff" and len(t.args) == 3:
                return look(t.args[1]) and look(t.args[2])
            return f in _CHANCES or f == "clip" and len(t.args) == 1 and not t.keywords
        try:
            got = look(ast.parse((text or "").strip().replace("\n", " "), mode="eval").body)
        except SyntaxError:
            return False
        if len(_chance_cache) > 5000:
            _chance_cache.clear()
        _chance_cache[text] = got
    return _chance_cache[text]


def two_ranges(n: Node) -> bool:
    """A quantity cut into just two ranges (0 to 5, 5 to 12) with an equation for the quantity itself. A plain number is
    then a value that falls in one of the ranges, not the chance of the first state, as it is for yes/no."""
    return (n.n == 2 and n.def_type == DEF_EXPR and all(s.lo is not None and s.hi is not None for s in n.states)
            and not _says_chance(n.expression))


def _result_to_row(n: Node, r) -> np.ndarray:
    k = n.n
    if isinstance(r, StateVal):
        r = r.name
    if isinstance(r, (bool, np.bool_)):
        row = np.zeros(k)
        row[0 if r else k - 1] = 1.0
        return row
    if isinstance(r, str):
        row = np.zeros(k)
        row[n.state_index(r)] = 1.0
        return row
    if isinstance(r, dict):
        row = np.zeros(k)
        for key, v in r.items():
            row[n.state_index(str(key))] = max(0.0, _f(v))
        if row.sum() <= 0:
            raise ModelError(f"{n.id}: the formula gave all zeros")
        if row.sum() < 1 - 1e-9 and len(r) < k:      # remainder goes to unnamed states
            rest = [i for i in range(k) if n.states[i].name not in {str(x) for x in r}]
            row[rest] = (1 - row.sum()) / len(rest)
        return _no_crumbs(n, row / row.sum())
    if isinstance(r, (list, tuple)):
        if len(r) != k:
            raise ModelError(f"{n.id}: the formula gave {len(r)} numbers for {k} states")
        row = np.array([max(0.0, _f(v)) for v in r])
        if row.sum() <= 0:
            raise ModelError(f"{n.id}: the formula gave all zeros")
        return _no_crumbs(n, row / row.sum())
    v = _f(r)
    if math.isnan(v):
        raise ModelError(f"{n.id}: the formula gave no number")
    if k == 2 and not two_ranges(n):
        v = min(1.0, max(0.0, v))
        if v < CRUMB and _only_adds(n.expression):
            v = 0.0                             # 0.3 - 0.1 - 0.1 - 0.1 is 0, not 3e-17
        rest = leftover(v)
        return np.array([v if rest else 1.0, rest])
    vals = n.state_values()
    if vals is None:
        raise ModelError(f"{n.id}: the formula gave a single number, but the node has {k} states. "
                         "Return a state name, a list of probabilities, or {state: probability}.")
    row = np.zeros(k)
    for i, s in enumerate(n.states):
        if s.lo is not None and s.hi is not None and float(s.lo) <= v < float(s.hi):
            row[i] = 1.0
            return row
    row[int(np.argmin(np.abs(vals - v)))] = 1.0
    return row


def _expr_dist(net, n: Node, cfg):
    code, names = compile_expression(n.expression)
    parents = [net.nodes[p] for p in n.parents]
    pvals = [p.state_values() for p in parents]
    for i, p in enumerate(parents):             # a finding given as an exact number (see Engine.with_values)
        v = (getattr(n, "_exact", None) or {}).get(p.id)
        if v is not None:
            pvals[i] = [v] * p.n
    unknown = names - set(n.parents) - set(FUNCTIONS) - {"normal", "True", "False", "None"}
    if unknown:
        raise ModelError(f"{n.id}: the formula mentions {', '.join(sorted(unknown))}, "
                         f"which is not a parent of this node or a known function")
    env = dict(FUNCTIONS)
    env["normal"] = lambda mean, sd: _bins_normal(n, mean, sd)
    glb = {"__builtins__": {}}
    uniq, inv = np.unique(cfg, axis=0, return_inverse=True) if len(cfg) else (cfg, np.zeros(0, dtype=int))
    rows = np.empty((len(uniq), n.n))
    for r, conf in enumerate(uniq):
        for p, pv, i in zip(parents, pvals, conf):
            env[p.id] = StateVal(p, int(i), _state_number(p, int(i), pv))
        try:
            res = eval(code, glb, env)           # noqa: S307 - AST is whitelisted above
        except ModelError:
            raise
        except Exception as e:                    # noqa: BLE001
            raise ModelError(f"{n.id}: formula error: {e}") from None
        rows[r] = _result_to_row(n, res)
    return rows[np.asarray(inv).reshape(-1)]


def default_expression(net, n: Node) -> str:
    if n.n == 2 and n.parents:
        terms = ", ".join(f"0.5*{p}" for p in n.parents)
        return f"noisy_or({terms}, leak=0.01)"
    if n.n == 2 and not all(s.lo is not None and s.hi is not None for s in n.states):
        return "0.5"
    return "[" + ", ".join(f"{1 / n.n:.3g}" for _ in n.states) + "]"


# ------------------------------------------------------------------ uncertainty (error in the numbers)

def beta_from_ci(p, lo, hi):
    """Beta parameters matching a mean and a 95% interval (moment matching)."""
    p = min(1 - 1e-9, max(1e-9, float(p)))
    sd = max(1e-9, (float(hi) - float(lo)) / 3.92)
    var = min(sd * sd, p * (1 - p) * 0.999)
    nu = p * (1 - p) / var - 1
    return max(1e-6, p * nu), max(1e-6, (1 - p) * nu)


def _sample_p(rng, p, lo, hi):
    if lo is None or hi is None or not (hi > lo) or p <= 0 or p >= 1:
        return p
    a, b = beta_from_ci(p, lo, hi)
    return float(rng.beta(a, b))


def perturbed(net, n: Node, rng) -> Node:
    """A copy of the node with every uncertain number redrawn from its interval once."""
    m = copy.copy(n)
    m._cpt_cache = None
    if n.def_type == DEF_TABLE and n.table_lo is not None:
        t = n.table.copy()
        lo, hi = n.table_lo, n.table_hi
        has = ~np.isnan(lo) & ~np.isnan(hi) & (hi > lo) & (t > 0) & (t < 1)
        if np.any(has):
            p = np.clip(t[has], 1e-9, 1 - 1e-9)
            sd = np.maximum(1e-9, (hi[has] - lo[has]) / 3.92)
            var = np.minimum(sd * sd, p * (1 - p) * 0.999)
            nu = p * (1 - p) / var - 1
            draw = rng.beta(np.maximum(1e-6, p * nu), np.maximum(1e-6, (1 - p) * nu))
            new = t.copy()
            new[has] = draw
            # cells without an interval share what is left of each column in proportion
            fixed = np.where(has, new, 0.0).sum(axis=-1, keepdims=True)
            free = np.where(has, 0.0, t)
            fs = free.sum(axis=-1, keepdims=True)
            with np.errstate(all="ignore"):
                scale = np.where(fs > 0, np.clip(1 - fixed, 0, None) / fs, 0.0)
            new = np.where(has, new, free * scale)
            t = normalize_rows(new)
        m.table = t
    elif n.def_type == DEF_NOISY and n.noisy:
        d = copy.deepcopy(n.noisy)
        if n.n == 2:
            ci = d.get("leak_ci")
            if ci and len(ci) == 2 and ci[0] is not None:
                v = _sample_p(rng, d["leak"][0], ci[0], ci[1])
                d["leak"] = [v, 1 - v]
            for pid, sts in (d.get("ci") or {}).items():
                for st, c in sts.items():
                    cur = d.get("strengths", {}).get(pid, {}).get(st)
                    if cur and c and len(c) == 2 and c[0] is not None:
                        v = _sample_p(rng, cur[0], c[0], c[1])
                        d["strengths"][pid][st] = [v, 1 - v]
        m.noisy = d
    elif n.def_type == DEF_EFFECTS and n.effects:
        d = copy.deepcopy(n.effects)
        ci = d.get("baseline_ci")
        if ci and len(ci) == 2 and ci[0] is not None and n.n == 2:
            v = _sample_p(rng, d["baseline"][0], ci[0], ci[1])
            d["baseline"] = [v, 1 - v]
        for sts in [*d.get("factors", {}).values(), dict(enumerate(d.get("rules") or []))]:
            for f in sts.values():
                if not isinstance(f, dict) or f.get("lo") is None or f.get("hi") is None:
                    continue
                v = np.atleast_1d(np.array(f["v"], dtype=float))
                lo = np.atleast_1d(np.array(f["lo"], dtype=float))
                hi = np.atleast_1d(np.array(f["hi"], dtype=float))
                ok = (lo > 0) & (hi > lo) & (v > 0)
                sd = np.where(ok, (np.log(np.where(ok, hi, 1)) - np.log(np.where(ok, lo, 1))) / 3.92, 0.0)
                f["v"] = np.where(ok, np.exp(np.log(np.where(ok, v, 1)) + rng.normal(size=v.shape) * sd), v).tolist()
        m.effects = d
    return m


# ------------------------------------------------------------------ regression in a node

def _num_text(v: float) -> str:
    """A coefficient as short text that reads back to the same number."""
    t = repr(float(v))
    if not math.isfinite(float(v)):
        raise ModelError("A coefficient must be a number")
    return t[:-2] if t.endswith(".0") else t


def regression_formula(spec: dict) -> str:
    """The formula text for a regression.

    spec = {"kind": "additive" | "logistic" | "linear", "intercept": b0, "sd": residual sd (linear only),
            "terms": [{"parent": id, "state": None | state name, "coef": b}]}
    A term with state None multiplies the parent's number (1/0 for a yes/no parent); a term with a state adds its
    coefficient only when the parent is in that state.
    Additive (the straight-line form for a yes/no node):  P(first state) = b0 + b1*x1 + ..., held between 0 and 1.
    Logistic:  P(first state) = 1 / (1 + exp(-(b0 + b1*x1 + ...))).   Linear:  node ~ Normal(b0 + b1*x1 + ..., sd)."""
    parts = [_num_text(spec.get("intercept", 0.0))]
    for t in spec.get("terms", []):
        c = float(t.get("coef", 0.0))
        sign = "-" if c < 0 else "+"
        mag = _num_text(abs(c))
        if t.get("state"):
            parts.append(f'{sign} {mag}*({t["parent"]} == {quoted(t["state"])})')
        else:
            parts.append(f'{sign} {mag}*{t["parent"]}')
    score = " ".join(parts)
    if spec.get("kind") == "linear":
        return f"normal({score}, {_num_text(spec.get('sd', 1.0))})"
    if spec.get("kind") == "additive":
        return f"clip({score})"
    return f"logistic({score})"


def parse_regression(text: str) -> dict | None:
    """Read a formula written by regression_formula back into its spec; None when the text is anything else."""
    try:
        tree = ast.parse((text or "").strip().replace("\n", " "), mode="eval").body
    except SyntaxError:
        return None
    if not (isinstance(tree, ast.Call) and isinstance(tree.func, ast.Name) and tree.func.id in ("logistic", "normal", "clip")
            and not tree.keywords):
        return None
    kind = {"logistic": "logistic", "clip": "additive"}.get(tree.func.id, "linear")
    if len(tree.args) != (2 if kind == "linear" else 1):
        return None

    def const(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return float(n.value)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = const(n.operand)
            return None if v is None else (-v if isinstance(n.op, ast.USub) else v)
        return None

    def factor(n):
        """-> (parent, state) for a bare name or (name == "state")."""
        if isinstance(n, ast.Name):
            return n.id, None
        if (isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], ast.Eq) and isinstance(n.left, ast.Name)
                and isinstance(n.comparators[0], ast.Constant) and isinstance(n.comparators[0].value, str)):
            return n.left.id, n.comparators[0].value
        return None

    spec = {"kind": kind, "intercept": 0.0, "terms": []}

    def walk(n, sign):
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub)):
            return walk(n.left, sign) and walk(n.right, sign if isinstance(n.op, ast.Add) else -sign)
        c = const(n)
        if c is not None:
            spec["intercept"] += sign * c
            return True
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mult):
            for a, b in ((n.left, n.right), (n.right, n.left)):
                c, f = const(a), factor(b)
                if c is not None and f is not None:
                    spec["terms"].append({"parent": f[0], "state": f[1], "coef": sign * c})
                    return True
            return False
        f = factor(n)
        if f is not None:
            spec["terms"].append({"parent": f[0], "state": f[1], "coef": float(sign)})
            return True
        return False

    if not walk(tree.args[0], 1.0):
        return None
    if kind == "linear":
        sd = const(tree.args[1])
        if sd is None:
            return None
        spec["sd"] = sd
    return spec


def plain_terms(net, n: Node, spec: dict) -> dict:
    """The same regression with one kind of term per parent, the kind the regression window shows: the parent's
    number for a yes/no parent and for one whose states have numbers, one term per state (all but the last) for
    any other. A term for a state of a parent with numbers of its own has no such form and stays as it is."""
    out = {k: v for k, v in spec.items() if k != "terms"}
    b0 = float(spec.get("intercept", 0.0))
    coef: dict[tuple, float] = {}

    def add(pid, state, c):
        coef[(pid, state)] = coef.get((pid, state), 0.0) + c
    for t in spec.get("terms", []):
        pid, c = t["parent"], float(t["coef"])
        p = net.nodes.get(pid)
        if p is None or pid not in n.parents:
            add(pid, t.get("state"), c)
            continue
        numbers = p.state_values()
        state = t.get("state")
        if state is not None:
            try:
                i = p.state_index(state)
            except ModelError:
                continue                        # never true: no effect
            if numbers is not None:
                add(pid, p.states[i].name, c)
            elif p.n == 2:
                b0 += c * i
                add(pid, None, c if i == 0 else -c)
            elif i == p.n - 1:
                b0 += c
                for s in p.states[:-1]:
                    add(pid, s.name, -c)
            else:
                add(pid, p.states[i].name, c)
        elif numbers is None and p.n > 2:
            for i, s in enumerate(p.states[:-1]):
                add(pid, s.name, c * _state_number(p, i, None))
        else:
            add(pid, None, c)
    out["intercept"] = b0
    out["terms"] = [{"parent": pid, "state": st, "coef": c} for (pid, st), c in coef.items()]
    return out


class _Mean(float):
    """What normal(mean, sd) stands for when its average is wanted, not its spread over the ranges."""


def expression_value(net, n: Node, states: dict, numbers: dict) -> float | None:
    """The number an equation gives for a node that measures something, before it is sorted into the node's ranges; for
    normal(mean, sd), the mean. states: {parent id: state index} for every parent; numbers: {parent id: number} takes
    the place of the middle of that state's range. None when the equation gives chances or a state, not a number."""
    if n.def_type != DEF_EXPR or n.n <= 2 and not two_ranges(n) or not n.measured():
        return None                             # (for yes/no a number is the chance of the first one)
    code, _names = compile_expression(n.expression)
    env = dict(FUNCTIONS)
    env["normal"] = lambda mean, sd: _Mean(_f(mean))
    for pid in n.parents:
        p, i = net.nodes[pid], int(states[pid])
        v = numbers.get(pid)
        env[pid] = StateVal(p, i, _state_number(p, i, p.state_values()) if v is None else float(v))
    try:
        out = eval(code, {"__builtins__": {}}, env)     # noqa: S307  (compile_expression allows arithmetic only)
    except Exception:       # noqa: BLE001
        return None
    if isinstance(out, StateVal) or isinstance(out, (bool, np.bool_)) or not isinstance(out, (int, float, np.integer, np.floating)):
        return None
    return float(out) if np.isfinite(out) else None


def expression_number(net, n: Node, values: dict) -> float | None:
    """The number an equation gives for a node that measures something (8.96 %), before it is put into one of the node's
    ranges. values: {parent id: number} for every parent. None when the equation gives chances, not one number."""
    if n.def_type != DEF_EXPR or n.n <= 2 and not two_ranges(n) or not n.measured():
        return None
    code, _names = compile_expression(n.expression)
    env = dict(FUNCTIONS)
    env["normal"] = lambda mean, sd: None
    env.update({p: float(v) for p, v in values.items()})
    try:
        out = eval(code, {"__builtins__": {}}, env)     # noqa: S307  (compile_expression allows arithmetic only)
        return float(out) if isinstance(out, (int, float, np.integer, np.floating)) and np.isfinite(out) else None
    except Exception:       # noqa: BLE001
        return None


def expression_at(net, n: Node, values: dict):
    """Evaluate a formula node with chosen parents set to plain numbers instead of states.

    values: {parent id: number} for the parents to free; every other parent must be given as {id: state index}
    under the key "states". Returns the row of probabilities. Used to draw a smooth curve between a parent's states."""
    code, _names = compile_expression(n.expression)
    env = dict(FUNCTIONS)
    env["normal"] = lambda mean, sd: _bins_normal(n, mean, sd)
    exact = getattr(n, "_exact", None) or {}
    for pid, i in values.get("states", {}).items():
        p = net.nodes[pid]
        env[pid] = StateVal(p, int(i), exact[pid] if pid in exact else _state_number(p, int(i), p.state_values()))
    for pid, v in values.items():
        if pid != "states":
            env[pid] = float(v)
    try:
        res = eval(code, {"__builtins__": {}}, env)          # noqa: S307 - AST is whitelisted in compile_expression
    except ModelError:
        raise
    except Exception as e:                    # noqa: BLE001
        raise ModelError(f"{n.id}: formula error: {e}") from None
    return _result_to_row(n, res)


def formula_compares(n: Node, parent: str) -> bool:
    """Does the node's formula test the parent against something (so the parent cannot be slid along a scale)?"""
    try:
        tree = ast.parse((n.expression or "").strip().replace("\n", " "), mode="eval")
    except SyntaxError:
        return True
    for node in ast.walk(tree):
        if isinstance(node, (ast.Compare, ast.IfExp, ast.BoolOp)):
            if any(isinstance(x, ast.Name) and x.id == parent for x in ast.walk(node)):
                return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("iff", "count", "m_from_n", "state"):
            if any(isinstance(x, ast.Name) and x.id == parent for x in ast.walk(node)):
                return True
    return False
