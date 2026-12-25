"""One number, one paper.

A node says how common it is; an arrow says how much one node changes the next. Each of the two takes its number from
one selected study, or from a person's guess. While a study is selected, what it gives (a share, a ratio, an equation)
is the only thing there is to see and nothing else can be typed in its place. Dropping the study opens the choices
again: the number stays, but from then on it counts as a guess."""
from __future__ import annotations

import math
import zlib

import numpy as np

from . import definitions as D
from . import flow as F
from . import gaps as G
from . import linknumbers as K
from .model import CHANCE, DEF_EFFECTS, DEF_EXPR, DEF_TABLE, ModelError, Network, Source
from .ranking import is_retracted, ranked

EQUATION = "equation"
MADE = "from_page"      # a setting of a network that was made from a page of the Playground (see bring.py)
DRAWN = 30_000          # people drawn at random where a share is too much to be worked out exactly
CELLS = 1e6             # numbers that are worked through at most to have it exactly


def holder(net: Network, where):
    """The node or arrow of ("node", id) or ("arc", parent, child); None when it is gone."""
    return net.nodes.get(where[1]) if where[0] == "node" else net.arcs.get(tuple(where[1:]))


def selected(net: Network, where) -> list[Source]:
    """The studies the number comes from: one, or two for a test (one gives the sensitivity, one the specificity)."""
    h = holder(net, where)
    if h is None:
        return []
    used = [s for s in h.sources if s.used]
    first = h.source_by_uid(h.basis_from) if h.basis_from else None
    if len(used) > 1:
        kinds = {}
        for s in ([first] if first in used else []) + used:
            kinds.setdefault(K.kind_of(s.measure), s)
        pair = [kinds[k] for k in ("sensitivity", "specificity") if k in kinds]
        if len(pair) == 2:
            return pair
    if first is not None and (first in used or not used):
        return [first]
    return used[:1]


def form(net: Network, nid: str) -> str:
    """What the number of a node is: "share" (one share of the population), "without" (the chance without its one yes/no
    parent; the arrow holds the chance with it), "equation" or "table"."""
    n = net.nodes[nid]
    if n.def_type == DEF_EXPR:
        return EQUATION
    if n.n == 2 and (n.def_type == DEF_EFFECTS or n.def_type == DEF_TABLE and not n.param_sources
                     and not any(F.matters(net, nid, p) for p in n.parents)):
        return "share"
    if n.n == 2 and n.def_type == DEF_TABLE and len(n.parents) == 1 and net.nodes[n.parents[0]].n == 2:
        return "without"
    return "table"


def cited(net: Network, nid: str) -> Source | None:
    """The study that the chance without the one parent was read from, when that study is filed on the arrow: a paper
    that compares people with and without something gives both numbers at once."""
    n = net.nodes[nid]
    if not n.param_sources or selected(net, ("node", nid)) or form(net, nid) != "without":
        return None
    p = n.parents[0]
    uid = next((n.param_sources[k] for k in _cells(net, n) if k in n.param_sources), "")
    return n.source_by_uid(uid) or (net.arcs[p, nid].source_by_uid(uid) if (p, nid) in net.arcs else None) if uid else None


def _cells(net: Network, n) -> list[str]:
    row = D.absent_state(net.nodes[n.parents[0]])
    return [f"{row}:{j}" for j in range(n.n)]


def by_equation(net: Network, nid: str) -> bool:
    """Do the numbers of this node come from the equation of a selected study? Its arrows then take no numbers of
    their own: the equation says it all."""
    n = net.nodes.get(nid)
    return n is not None and n.kind == CHANCE and n.def_type == DEF_EXPR and bool(selected(net, ("node", nid)))


def fits(net: Network, where, source: Source) -> bool:
    """Can this study give the number here, as things stand?"""
    h = holder(net, where)
    if h is None:
        return False
    if where[0] == "node":
        if h.kind != CHANCE:
            return False
        if source.equation.strip():
            return bool(h.parents)
        what, share = form(net, h.id), K.kind_of(source.measure) == "chance"
        if what in ("share", "without"):
            return share and source.number()[0] is not None
        return what == "table" or not share         # its numbers were typed in from this paper
    if h.maybe or by_equation(net, where[2]) or source.number()[0] is None:
        return False
    kind = K.kind_of(source.measure)
    if kind in ("odds", "risk"):
        return not K.why_not(net, where[1], where[2])
    p, c = net.nodes[where[1]], net.nodes[where[2]]
    if kind == "chance":
        # On an arrow a share may be meant either way round, so it is only offered in the place of another share.
        now = selected(net, where)
        if source.used and source in now:
            return True
        if not now or K.kind_of(now[0].measure) != "chance":
            return False
    return kind in ("chance", "sensitivity", "specificity") and p.n == 2 and c.n == 2 and c.kind == CHANCE and c.parents in ([], [p.id])


def measures_for(net: Network, where) -> list[str]:
    """What a new paper may report to be used here."""
    if where[0] == "node":
        n = net.nodes[where[1]]
        out = ["Prevalence", "Proportion", "Cumulative incidence"] if n.n == 2 and n.def_type != DEF_EXPR else []
        return out + (["Equation"] if n.parents else [])
    p, c = net.nodes[where[1]], net.nodes[where[2]]
    ratios = [] if K.why_not(net, p.id, c.id) or by_equation(net, c.id) else ["OR", "RR", "HR"]
    return ratios + (["Sensitivity", "Specificity"] if p.n == 2 and c.n == 2 and c.parents in ([], [p.id]) and c.kind == CHANCE else [])


def choices(net: Network, where) -> list[Source]:
    """The studies to pick from, the best ranked first. A retracted paper is not offered."""
    h = holder(net, where)
    return [s for s in ranked(h.sources, net) if fits(net, where, s) and not is_retracted(s)] if h is not None else []


def drop(net: Network, where, basis: str = G.GUESS) -> bool:
    """Take no study as the source any more. The number itself stays as it is, now as a guess (or as `basis` says)."""
    h = holder(net, where)
    if h is None:
        return False
    before = (h.basis, h.basis_from, [s.uid for s in h.sources if s.used])
    if where[0] == "node" and h.kind == CHANCE and h.def_type == DEF_EXPR and h.expression:
        for s in selected(net, where)[:1]:
            if not s.equation:
                s.equation = h.expression           # so that selecting the study again brings its equation back
    if where[0] == "node" and h.kind == CHANCE and form(net, h.id) == "without":
        for k in _cells(net, h):
            h.param_sources.pop(k, None)
    for s in h.sources:
        if s.used:
            s.used = False
    h.basis, h.basis_from = basis, ""
    if where[0] == "node":
        h.basis_note = ""
        net.touch_params(h)
    else:
        net.touch_structure()
    return before != (h.basis, h.basis_from, [])


def pick(net: Network, where, source: Source) -> list[str]:
    """Select a study: its number (or equation) goes into the calculation and every other study here is let go.
    -> sentences about anything that was adjusted. Raises ModelError, with nothing changed, when it does not fit."""
    if where[0] == "node" and source.equation.strip():
        return _pick_equation(net, where, source)
    if where[0] == "node" and form(net, where[1]) in ("table", EQUATION):
        h = holder(net, where)
        if h.basis == G.NOT_KNOWN:
            raise ModelError(f"One number does not fill {h.name}. Type its numbers first, then select the paper they come from.")
        for s in h.sources:
            s.used = s is source
        h.basis, h.basis_from, h.basis_note = G.REPORTED, source.uid, source.population
        net.touch_params(h)
        return [f"The numbers of {h.name} stay as they were typed; they now count as coming from this paper."]
    if where[0] == "node":
        v, lo, hi = K.share(source)
        if v is None or K.kind_of(source.measure) != "chance":
            raise ModelError(f"“{source.label()}” gives no share of a population, so it has no place on a node.")
        said = set_share(net, where[1], v, lo, hi)
        h = holder(net, where)
        for s in h.sources:
            s.used = s is source
        h.basis, h.basis_from, h.basis_note = G.REPORTED, source.uid, source.population
        return said
    if by_equation(net, where[2]):
        c = net.nodes[where[2]]
        raise ModelError(f"{c.name} is worked out by the equation of a study. Deselect that study on {c.name} first.")
    if K.kind_of(source.measure) == "chance":
        p, c = net.nodes[where[1]], net.nodes[where[2]]
        arc = net.arcs[tuple(where[1:])]
        said = K.set_accuracy(net, p.id, c.id, "sensitivity", *K.share(source))
        for s in arc.sources:
            s.used = s is source
        arc.basis, arc.basis_from = G.REPORTED, source.uid
        level = p.states[K.present_state(net, p.id)]
        return [f"It is how common {c.name} is when {p.name} is {level.label or level.name}."] + [
            x for x in said if "specificity" not in x]
    return K.use_study(net, where, source)


def _pick_equation(net: Network, where, source: Source) -> list[str]:
    n = net.nodes[where[1]]
    if not n.parents:
        raise ModelError(f"An equation needs arrows into {n.name}: one from each node it uses.")
    old = selected(net, where)
    keep = {k: getattr(n, k) for k in ("def_type", "expression", "table", "table_lo", "table_hi", "noisy", "effects", "param_sources")}
    try:
        if n.def_type != DEF_EXPR:
            net.set_def_type(n.id, DEF_EXPR)
        elif old and old[0] is not source and not old[0].equation:
            old[0].equation = n.expression
        n.expression = D.names_to_ids(net, n, source.equation.strip())
        net.touch_structure()
        n.invalidate()
        D.compile_expression(n.expression)
        D.full_cpt(net, n)
    except Exception as e:      # noqa: BLE001 - said to the person
        for k, v in keep.items():
            setattr(n, k, v)
        net.touch_structure()
        n.invalidate()
        raise ModelError(f"The equation of “{source.label()}” cannot be used here: {e}") from e
    for s in n.sources:
        s.used = s is source
    n.basis, n.basis_from, n.basis_note = G.REPORTED, source.uid, source.population
    return []


# ------------------------------------------------------------------ how common a node is, causes included

def set_share(net: Network, nid: str, value: float, lo=None, hi=None, at=None, among=None) -> list[str]:
    """Set how common a node is in the whole population. For a node with risk factors the chance without any of them
    is worked out, so that the network, with nothing entered, shows exactly this share. `at(chance)` is called for every
    chance that is tried: it can set the ratios on the arrows that depend on it. `among`: an Everybody to go on with."""
    n = net.nodes[nid]
    if form(net, nid) == "without":
        ok = lo is not None and hi is not None
        p = net.nodes[n.parents[0]]
        K.set_accuracy(net, p.id, nid, "specificity", 1.0 - value, 1.0 - hi if ok else None, 1.0 - lo if ok else None)
        return [f"It is how common {n.name} is without {p.name}."]
    if not any(F.matters(net, nid, p) for p in n.parents):
        K.set_chance(net, nid, value, lo, hi)
        return []
    if n.kind != CHANCE or n.n != 2:
        raise ModelError(f"{n.name} needs exactly two states for this. Type the number in its table instead.")
    if n.def_type != DEF_EFFECTS:
        raise ModelError(f"{n.name} has numbers that depend on its parents, so a single share has no place in it.")
    if not 0 < value < 1:
        raise ModelError(f"{n.name} has causes that change it, so its share must lie between 0% and 100%.")
    ok = lo is not None and hi is not None and 0 < lo <= value <= hi < 1 and lo < hi
    turned, share = K.outcome(net, nid) == 1, float(value)
    if turned:
        value, lo, hi = 1.0 - value, (1.0 - hi if ok else None), (1.0 - lo if ok else None)
    among = among or Everybody(net)
    base = _base_for(net, n, value, among, at and (lambda b: at(1.0 - b if turned else b)))
    if at:
        at(1.0 - base if turned else base)
    ends = [_base_for(net, n, lo, among), _base_for(net, n, hi, among)] if ok else None
    n.effects["baseline"] = [base, D.leftover(base)]
    n.effects.pop("baseline_ci", None)
    if ends and ends[0] <= base <= ends[1] and ends[0] < ends[1]:
        n.effects["baseline_ci"] = ends
    n.basis = n.basis_from = n.basis_note = ""
    if net.settings.get(MADE):
        n.stays = [share, base]                         # this is what was said, not the chance without any cause
    net.touch_params(n)
    p = 1.0 - base if turned else base
    return [f"Without any of its causes {n.name} is now {p * 100:.3g}%, worked out so that everybody together comes to the share."]


class Everybody:
    """How common things are with nothing entered: worked out exactly or, where what leads to a node is too densely connected for that,
    as the average over people who are drawn from the network, one node after another. They are always the same people, so that two
    answers can be compared. Who asks about many nodes keeps one of these and says which node has other numbers by now (forget)."""

    def __init__(self, net: Network):
        self.net, self.known, self.drawn, self.held, self.dense = net, {}, {}, {}, set()
        self.m = min(DRAWN, max(2000, DRAWN * 3000 // max(1, len(net.arcs))))       # (in a huge network fewer have to do)

    def all(self, ids: set) -> bool:
        """These are going to be asked for: worked out at once, where that can be done exactly. -> whether it could"""
        engine, absent = self.net.engine(), G.assumed(self.net, {})
        tree = engine.compiled_for(ids) if ids else None
        if tree is None or tree.total_table > 10 * CELLS:
            return not ids
        try:
            got = engine.infer(absent, targets=ids, scope="exact")
            self.known = {i: np.nan if i in absent else float(got[i][0]) for i in ids}
        except ModelError:                              # there is a mistake in one of them: it is said where that one is asked for
            pass
        return True

    def forget(self, nid: str):
        """The numbers of this node, or what leads to it, are others now."""
        if self.known or self.drawn:
            for i in {nid} | self.net.descendants([nid]):
                self.known.pop(i, None)
                self.drawn.pop(i, None)

    def now(self, nid: str) -> float:
        """The chance of the node's first state as it is now; not a number when it rests on a number that nobody gave."""
        if nid in self.known:
            return self.known[nid]
        return np.nan if _waits_for(self.net, nid)[0] else self.share(nid)()

    def share(self, nid: str):
        """A function that gives the chance of the node's first state, whatever its own numbers are by then."""
        net, n, absent, above = self.net, self.net.nodes[nid], G.assumed(self.net, {}), self.net.ancestors([nid])
        tree = net.engine().compiled_for({nid}) if self.dense.isdisjoint(above) else None
        if tree is None or tree.total_table > CELLS:
            self.dense.add(nid)                         # and what it leads to need not be tried
            rows, often = self._people(n, above, {i: e["state"] for i, e in absent.items()})
        else:
            def exactly():
                return net.engine().infer(absent, targets={nid}, scope="exact")
            joint = exactly().family(nid)               # how often its causes come together does not depend on its own numbers
            if joint is None:                           # (it has too many for one table)
                return lambda: float(exactly()[nid][0])
            rows, often = D.all_configs(joint.shape[:-1]), joint.sum(axis=-1).ravel()
        return lambda: float(often @ D.cond_dist(net, n, rows)[:, 0])

    def _people(self, n, above: set, held: dict) -> tuple:
        """(what leads to a node, for one group of people in each row; how large a part of everybody each group is)"""
        net = self.net
        for i in [i for i in held.keys() | self.held.keys() if held.get(i) != self.held.get(i)]:
            self.forget(i)
        self.held = held
        need = above - self.drawn.keys()
        if need:
            self.drawn = net.engine().sample_cases(self.m, _Evenly, need, held, self.drawn)
        if not n.parents:
            return np.zeros((1, 0), dtype=np.int64), np.ones(1)
        rows = np.stack([self.drawn[p] for p in n.parents], axis=1)
        if len(n.parents) > 40:                         # hardly two of them are in the same situation
            return rows, np.full(len(rows), 1.0 / len(rows))
        code = rows.astype(np.uint64) @ np.random.default_rng(1).integers(1, 2 ** 63, len(n.parents), dtype=np.uint64)
        _code, first, count = np.unique(code, return_index=True, return_counts=True)
        return rows[first], count / len(rows)


class _Evenly:
    """Random numbers for one node, spread evenly over the people: an average over them is far closer than with numbers that clump."""

    def __init__(self, nid: str):
        self.rng = np.random.default_rng([12345, zlib.crc32(nid.encode())])

    def random(self, m: int) -> np.ndarray:
        return (self.rng.permutation(m) + self.rng.random(m)) / m

    def integers(self, low: int, high: int, m: int) -> np.ndarray:
        return low + (self.random(m) * (high - low)).astype(np.int64)


def _zero(f, t: float, lowest: float = -700.0, highest: float = 30.0) -> float | None:
    """Where f, which only rises, comes to zero, from a start that is near it. Every call of f counts here, so the line through the
    last two points says where to look next; halfway between what is known to be too low and too high where that does not get nearer.
    None when f does not come to zero between the limits."""
    lo, hi, last, best = None, None, None, math.inf
    ft = f(t)
    for turn in range(200):
        if abs(ft) < 1e-14:
            break
        if ft > 0:
            hi = t
        else:
            lo = t
        slope = (ft - last[1]) / (t - last[0]) if last else 1.0
        new = t - ft / slope if slope > 1e-3 else t - math.copysign(8.0 + turn, ft)
        if lo is not None and hi is not None:
            slow = turn % 3 == 2 and abs(ft) > best / 4
            best = min(best, abs(ft)) if turn % 3 == 2 else best
            if slow or not lo < new < hi:
                new = (lo + hi) / 2
        else:
            new = min(max(new, lowest), highest)
        if abs(new - t) <= 1e-14 * max(1.0, abs(t)):
            if new in (lowest, highest) and (lo is None or hi is None):
                return None
            break
        last, t = (t, ft), new
        ft = f(t)
    return t


def _waits_for(net: Network, nid: str) -> tuple[set, set]:
    """(the nodes whose missing numbers the share of this one in everybody rests on, itself included; and all nodes above it with
    missing numbers). What is above it and only counts as absent is not among them, and an arrow without a number changes nothing yet."""
    absent = G.assumed(net, {})
    missing = {i for i in G.sources_of(net, absent, G.open_arrows(net))[0] if i == nid or i not in absent} & ({nid} | net.ancestors([nid]))
    seen, todo = {nid}, [nid] if missing else []
    while todo:
        x = todo.pop()
        for p in net.nodes[x].parents:
            if p not in seen and p not in absent and F.matters(net, x, p) is not False:
                seen.add(p)
                todo.append(p)
    return missing & seen, missing


def _base_for(net: Network, n, share: float, among, at=None) -> float:
    """The first state's chance without any cause that gives `share` in everybody. The node is left as it was."""
    waits, missing = _waits_for(net, n.id)
    names = sorted(net.nodes[i].name for i in waits if i != n.id)
    if names:
        raise ModelError(f"How common {' and '.join(names[:2])} {'is' if len(names) == 1 else 'are'}, is not known, so the share of "
                         f"{n.name} in everybody cannot be split. Give {'that' if len(names) == 1 else 'those'} first.")
    was = n.effects.get("baseline")
    # what is missing makes no difference here, and must not hide the answer
    blank = [h for h in [n] + [net.nodes[i] for i in missing] + [a for a in net.arcs.values() if a.child == n.id or a.child in missing]
             if h.basis == G.NOT_KNOWN]
    for h in blank:
        h.basis = ""

    share_now = among.share(n.id)

    def logit(p):
        return math.log(p) - math.log1p(-p)

    def miss(t):
        b = 1.0 / (1.0 + math.exp(-t))
        n.effects["baseline"] = [b, D.leftover(b)]
        if at:
            at(b)
        net.touch_params(n)
        got = share_now()
        return logit(min(max(got, 1e-300), 1 - 1e-16)) - goal
    goal = logit(share)
    try:
        now = float(was[0]) if was and n not in blank else share
        t = _zero(miss, logit(now) if 0 < now < 1 else goal)
        if t is None:
            raise ModelError(f"No starting chance of {n.name} gives this share with the numbers on its arrows.")
        return 1.0 / (1.0 + math.exp(-t))
    finally:
        n.effects["baseline"] = was
        for h in blank:
            h.basis = G.NOT_KNOWN
        net.touch_params(n)


# ------------------------------------------------------------------ what an arrow does, as the calculation has it

def effect_of(net: Network, parent: str, child: str) -> list[dict]:
    """The ratios the calculation uses on an arrow, about the outcome being there:
    [{"level": state of the parent, "kind": "odds" | "risk", "v", "lo", "hi"}]. Empty when the child has no ratios."""
    p, c = net.nodes[parent], net.nodes[child]
    if c.kind != CHANCE or c.def_type != DEF_EFFECTS or c.n != 2 or not c.effects or parent not in c.parents:
        return []
    fs = (c.effects.get("factors") or {}).get(parent) or {}
    ref = D.effects_ref_index(net, c, parent)
    scale = c.effects.get("scale", "odds")
    turn = K.outcome(net, child) == 1
    if turn and scale == "risk":
        return []                               # a relative risk of the "no" state has no one-number counterpart
    out = []
    for i, s in enumerate(p.states):
        f = fs.get(s.name)
        if i == ref or not isinstance(f, dict) or f.get("v") is None:
            continue
        v, lo, hi = (None if f.get(k) is None else float(D.np.atleast_1d(f[k])[0]) for k in ("v", "lo", "hi"))
        if turn and v:
            v, lo, hi = 1 / v, (1 / hi if hi else None), (1 / lo if lo else None)
        out.append({"level": s.name, "kind": scale, "v": v, "lo": lo, "hi": hi})
    return out


def differs(net: Network, where) -> str:
    """What the calculation uses when that is not, word for word, what the selected study reports; else ""."""
    got = selected(net, where)
    if where[0] != "arc" or len(got) != 1:
        return ""
    kind, v = K.kind_of(got[0].measure), got[0].number()[0]
    now = effect_of(net, where[1], where[2])
    if kind not in ("", "odds", "risk") or not now or v is not None and any(
            e["kind"] == kind and abs(e["v"] - v) <= 0.005 * abs(v) for e in now):
        return ""
    return ", ".join(f"{'OR' if e['kind'] == 'odds' else 'RR'} {e['v']:.3g}" for e in now)
