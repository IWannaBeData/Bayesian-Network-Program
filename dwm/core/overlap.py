"""Is something counted twice? Which arrows may do that, whether the paper already took care of it, and ways to put it right.

A paper that compares people with and without X sees everything that X does, also what it does through something else.
When the network has both the arrow X -> C and a way X -> Y -> C, the part through Y is in the paper's number and on the way:
it counts twice, unless the paper held Y still ("adjusted for", "mediated for", or only people who all have Y). The same goes
for two causes that share a cause, and for two causes that merely go together (a "maybe connected" line).

Nothing here changes a number by itself. `check` only looks. `subtract`, `groups`, `together` and `own_chance` are asked for."""
from __future__ import annotations

import copy
import math
import re
import time
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

from . import definitions as D
from . import flow as F
from . import gaps as G
from . import linknumbers as K
from . import medical as MD
from . import onepaper as P
from .engine import TOO_LARGE
from .model import CHANCE, DEF_EFFECTS, DEF_EXPR, DEF_TABLE, Arc, ModelError, Network, Source, unique_id

YES, NO, UNSURE = "accounted for", "not accounted for", "can't tell"
DETOUR, BEHIND, SHARED, MAYBE = "detour", "behind", "shared", "maybe"
CLOSE = 0.02            # a difference this small (2%) between the paper's number and the network's does not count


# ------------------------------------------------------------------ what a paper says it took care of

_NOTHING = re.compile(r"^\W*(none|no|nothing|not adjusted|un-?adjusted|crude|univaria\w+|bivaria\w+)\b", re.I)
_MIXED = re.compile(r"\b(mixed|var(y|ies|ied)|most(ly)?|each (study|component)|some|commonly|usually|not (stated|specified|reported|known)|unclear|unknown"
                    r"|as (reported|extracted|stated)|limits:)\b|^limits\b|source studies|included studies|study estimates|\bper study\b", re.I)
_OPEN = re.compile(r"\b(others?|etc|covariates?|confounders?|comorbidit\w+|multiple|additional|more|further|traditional|conventional|established)\b", re.I)
_EXCEPT = re.compile(r"\b(not|without|never)\s+(being\s+)?(adjust\w*|control\w*|account\w*)(\s+for)?\b|\bdid not (adjust|control|account)( for)?\b|\bexcept( for)?\b|\bbut not\b", re.I)
_STOP = {"high", "low", "older", "younger", "any", "the", "of", "and", "or", "with", "in", "a", "an", "poor", "abnormal", "current", "former", "type",
         "heavy", "long", "history", "level", "amount", "to", "for", "use", "on"}


@lru_cache(4096)
def _in_words(text: str) -> str:
    return " " + " ".join(re.findall(r"\w+", text.lower())) + " "


@lru_cache(4096)
def _parts(name: str) -> tuple[str, ...]:
    """How the text has to go on after a space, for each word that says what a node is about."""
    words = [w for w in re.findall(r"\w+", name.lower()) if w not in _STOP and len(w) > 1]
    return tuple(f" {w[:max(4, len(w) - 2)]}" for w in words) or (_in_words(name),)


def mentions(text: str, node) -> bool:
    """Does the text name what this node is about?"""
    text = MD.without_lookalikes(node.name, str(text or ""))
    if not text.strip():
        return False
    known = MD.words_for(node.name)
    if known is not None:
        return bool(known.search(text))
    low, parts = _in_words(text), _parts(node.name)
    return bool(parts[0].strip()) and all(w in low for w in parts)


def called(name: str, phrase: str) -> bool:
    """Does the name hold this phrase, or its first letters? "High body weight (BMI)" is called "BMI" and "body mass index"."""
    low, words = _in_words(name), re.findall(r"\w+", phrase.lower())
    return f" {' '.join(words)} " in low or len(words) > 1 and f" {''.join(w[0] for w in words)} " in low


def only_among(source: Source, node) -> str:
    """"with" when the paper looked only at people who have this, "without" when only at people who do not, "" otherwise.
    People who were free of it only at the start of a study may get it later, so that does not count."""
    text = MD.without_lookalikes(node.name, source.population)
    if not mentions(text, node):
        return ""
    known = MD.words_for(node.name)
    word = known.pattern if known is not None else re.escape(node.name)
    if re.search(r"\b(vs\.?|versus|against|compared|controls?|both)\b|with(out)? (and|or) with(out)?|general population|\bmatched\b", text, re.I) \
            or re.search(rf"({word})\W+(and|or)\W+(non|no|without)", text, re.I):
        return ""
    if re.search(rf"\b(without|no|non|not|free (of|from)|absence of|exclud\w+)\W+(\w+\W+){{0,3}}?({word})|\bnon-?({word})", text, re.I):
        later = re.search(r"baseline|prospective|cohorts?\b|follow|incident|at (the )?start|initially", text, re.I)
        return "" if later or source.followup.strip() else "without"
    if re.search(rf"\b(with|have|having|has|had|among)\W+(\w+\W+){{0,4}}?({word})|({word})\W+(\w+\W+)?(patients?|people|adults?|persons?|participants?|men|women"
                 rf"|individuals|population)\b|^\W*(\w+\W+){{0,2}}?({word})\W*$", text, re.I):
        return "with"
    return ""


def held_still(source: Source) -> str:
    """The part of "Adjusted for" that names what this paper held still. "" when it says none, or that it differs."""
    text = " ".join(source.adjustment.split())
    cut = _EXCEPT.search(text)
    kept = text[:cut.start()] if cut else text
    return "" if _NOTHING.search(text) or _MIXED.search(kept) else kept


def covers(source: Source | None, node) -> tuple[str, str]:
    """(YES, NO or UNSURE, why): did this paper take care of what goes through (or comes with) the node?"""
    if source is None:
        return UNSURE, "no paper is selected on this arrow"
    name = node.name
    if mentions(source.not_mediated, node):
        return NO, f"the paper did not account for {name}"
    if mentions(source.mediated, node):
        return YES, f"the paper is mediated for {name}"
    who = only_among(source, node)
    if who:
        return YES, f"the paper looked only at people {who} {name}"
    text = " ".join(source.adjustment.split())
    if not text:
        return UNSURE, "the paper's “Adjusted for” is empty"
    if _NOTHING.search(text):
        return NO, "the paper adjusted for nothing"
    cut = _EXCEPT.search(text)
    kept, left = (text[:cut.start()], text[cut.end():]) if cut else (text, "")
    if left and mentions(left, node):
        return NO, f"the paper says it did not adjust for {name}"
    said = mentions(kept, node)
    if _MIXED.search(kept):
        return UNSURE, f"its studies adjusted for different things (“{_short(text)}”)"
    if said:
        return YES, f"the paper adjusted for {name}"
    if _OPEN.search(kept) or not (MD.known_word(kept) or len(re.split(r"[;,]", kept)) > 2):
        return UNSURE, f"“Adjusted for” does not say what exactly (“{_short(text)}”)"
    return NO, f"“Adjusted for” says “{_short(text)}”, not {name}"


def _short(text: str, n: int = 70) -> str:
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


# ------------------------------------------------------------------ how causes hang together

@dataclass
class Tie:
    """Another cause of the same thing, and how it is tied to the first one."""
    node: str
    how: str                    # DETOUR: the first leads to it; BEHIND: it leads to the first; SHARED: one cause of both; MAYBE: a tentative line
    status: str = UNSURE
    why: str = ""
    way: list = field(default_factory=list)     # the arrows that make the tie, for drawing


@dataclass
class Finding:
    child: str
    parent: str = ""            # "" for a finding about the whole node (its chances pass 100%)
    kind: str = "arrow"         # "arrow", "limit" or "groups"
    ties: list = field(default_factory=list)
    status: str = UNSURE
    why: str = ""
    word: str = ""              # "odds ratio" or "relative risk"
    paper: float | None = None  # the paper's number
    network: float | None = None    # the same number read off the network, everything counted
    taken_out: bool = False     # the double count was taken out here
    fix: str = ""               # "subtract", "own" or "": what the program can do about it
    cannot: str = ""            # why it can do nothing

    @property
    def key(self):
        return self.parent, self.child

    def arrows(self) -> set:
        out = {self.key} if self.parent else set()
        for t in self.ties:
            out |= set(t.way)
        return out


def _open(net: Network) -> dict[str, list[str]]:
    """{node: its children} along the arrows that change a number (or did, before the double count was taken out)."""
    out: dict[str, list[str]] = {}
    for (p, c), a in net.arcs.items():
        if a.used and net.nodes[c].kind == CHANCE and p in net.nodes[c].parents and (a.overlap or F.matters(net, c, p)):
            out.setdefault(p, []).append(c)
    return out


def _below(kids: dict, start: str) -> dict[str, str]:
    """{every node that can be reached: the node before it on a shortest way}."""
    came, line = {}, [start]
    for x in line:
        for y in kids.get(x, ()):
            if y not in came and y != start:
                came[y] = x
                line.append(y)
    return came


def _way(came: dict, start: str, end: str) -> list:
    out = []
    while end != start:
        out.append((came[end], end))
        end = came[end]
    return out[::-1]


class _Map:
    """The arrows of a network, looked at once."""

    def __init__(self, net: Network):
        self.net = net
        self.kids = _open(net)
        self.came = {x: _below(self.kids, x) for x in self.kids}
        self.up: dict[str, set] = {}
        for x, came in self.came.items():
            for y in came:
                self.up.setdefault(y, set()).add(x)
        self.causes: dict[str, list] = {}
        for x, ys in self.kids.items():
            for y in ys:
                self.causes.setdefault(y, []).append(x)
        self.maybe = {frozenset(k) for k, a in net.arcs.items() if a.maybe and a.found != "not connected"}

    def ties(self, x: str, c: str) -> list[Tie]:
        out = []
        for y in self.causes.get(c, ()):
            if y == x:
                continue
            if y in self.came.get(x, {}):
                out.append(Tie(y, DETOUR, way=_way(self.came[x], x, y) + [(y, c)]))
            elif x in self.came.get(y, {}):
                out.append(Tie(y, BEHIND, way=_way(self.came[y], y, x) + [(y, c)]))
            else:
                both = self.up.get(x, set()) & self.up.get(y, set())
                if both:
                    way = {(y, c)}
                    near = both if len(both) <= 12 else sorted(both, key=lambda z: (-len(self.up.get(z, ())), z))[:12]
                    for z in near:              # (only for drawing: the nearest ones are enough)
                        way |= set(_way(self.came[z], z, x)) | set(_way(self.came[z], z, y))
                    out.append(Tie(y, SHARED, way=sorted(way)))
                elif frozenset((x, y)) in self.maybe:
                    out.append(Tie(y, MAYBE, way=[(x, y) if (x, y) in self.net.arcs else (y, x), (y, c)]))
        return out


def study_of(net: Network, key) -> Source | None:
    got = P.selected(net, ("arc",) + tuple(key))
    return got[0] if got else None


def _certain(net: Network, n) -> bool:
    """Is the node only a way of putting its parents together (each row is 100% one state)? Then it holds no study's number."""
    try:
        t = D.full_cpt(net, n) if n.def_type in (DEF_TABLE, DEF_EXPR) else None
    except ModelError:
        return False
    return t is not None and bool(np.all((t < 1e-12) | (t > 1 - 1e-12)))


def _judge(net: Network, m: _Map, x: str, c: str, ties: list[Tie]):
    how = net.nodes[c].def_type
    if how in (DEF_TABLE, DEF_EXPR):
        for t in ties:
            t.status = YES
            t.why = "one equation holds them together" if how == DEF_EXPR else "the table has a number for each combination"
        return
    s = study_of(net, (x, c))
    for t in ties:
        t.status, t.why = covers(s, net.nodes[t.node])
        if t.status != YES and t.how == SHARED:
            both = m.up.get(x, set()) & m.up.get(t.node, set())
            if all(covers(s, net.nodes[z])[0] == YES for z in both):
                t.status = YES
                t.why = f"the paper took care of what they share ({', '.join(sorted(net.nodes[z].name for z in both))})"


# ------------------------------------------------------------------ the number of an arrow, read off the whole network

def _factors(net: Network, x: str, c: str) -> dict[str, float]:
    """{state of x: ratio in use, about the first state of c}, the state compared with left out."""
    n, p = net.nodes[c], net.nodes[x]
    ref = p.states[D.effects_ref_index(net, n, x)].name
    out = {}
    for st, f in ((n.effects or {}).get("factors", {}).get(x) or {}).items():
        v = f.get("v") if isinstance(f, dict) else f
        if st != ref and v is not None and st in p.state_names:
            v = float(np.atleast_1d(v)[0])
            if v > 0:
                out[st] = v
    return out


def _record(net: Network, x: str, c: str) -> dict:
    """The note that a double count was taken out of this arrow, when its number is still the one that was worked out."""
    a = net.arcs.get((x, c))
    r = a.overlap if a is not None else {}
    n = net.nodes[c]
    if not r.get("paper") or n.def_type != DEF_EFFECTS or n.n != 2 or r.get("scale") != (n.effects or {}).get("scale", "odds"):
        return {}
    now = _factors(net, x, c)
    used = r.get("used") or {}
    if set(now) != set(used) or any(abs(now[k] - float(used[k])) > 1e-9 * max(1.0, abs(now[k])) for k in now):
        return {}
    return r


def in_force(net: Network, parent: str, child: str) -> bool:
    """Does the arrow still hold the number that was left when its double count was taken out?"""
    return bool(_record(net, parent, child))


def left_for(net: Network, parent: str, child: str) -> float:
    """The ratio the arrow itself holds, about the child being there."""
    now = _factors(net, parent, child)
    v = max(now.values(), key=lambda x: abs(math.log(x)))
    return 1 / v if K.outcome(net, child) == 1 and net.nodes[child].effects.get("scale", "odds") == "odds" else v


def _held(net: Network, m: _Map, x: str, c: str) -> dict:
    """What the paper on x -> c held still, as findings: the number it gives is about people who are alike in these."""
    s = study_of(net, (x, c))
    out = {}
    if s is None or not (s.mediated.strip() or s.population.strip()) and (not s.adjustment.strip() or _NOTHING.search(" ".join(s.adjustment.split()))):
        return out                      # (it held nothing still, or does not say so)
    for y in m.up.get(c, ()):
        n = net.nodes[y]
        if y == x or n.kind != CHANCE or covers(s, n)[0] != YES:
            continue
        there = only_among(s, n) == "with"
        out[y] = {"kind": "hard", "state": n.states[K.present_state(net, y) if there else D.absent_state(n)].name}
    return out


def _chance(net: Network, c: str, ev: dict) -> float:
    """The chance of the first state of c. ModelError when it cannot be worked out exactly."""
    res = net.engine().infer(ev, targets={c}, scope="exact")
    v = float(res[c][0])
    if v != v:
        rests = G.rests_on(net, c, ev)
        names = sorted(net.nodes[i].name for i in rests[G.UNKNOWN] if i != c)[:2]
        if not names and rests[G.OPEN]:
            raise ModelError(f"There is no number for {G.arrow_name(net, rests[G.OPEN][0])}, so this cannot be worked out.")
        names = names or [net.nodes[c].name]
        raise ModelError(f"How common {' and '.join(names)} {'is' if len(names) == 1 else 'are'}, is not known, so this cannot be worked out.")
    return v


def _ratio(p1: float, p0: float, scale: str) -> float:
    if scale == "risk":
        ok = p0 > 0 and p1 > 0
        return p1 / p0 if ok else math.nan
    ok = 0 < p0 < 1 and 0 < p1 < 1
    return p1 / (1 - p1) / (p0 / (1 - p0)) if ok else math.nan


def network_ratios(net: Network, x: str, c: str, held: dict | None = None) -> dict[str, float]:
    """The ratio a study would find in the people of this network: {state of x: ratio}. Everything is in it, also what
    goes through other nodes; `held` = what the study kept the same."""
    n, p = net.nodes[c], net.nodes[x]
    ev = dict(held or {})
    scale = n.effects.get("scale", "odds")
    ref = p.states[D.effects_ref_index(net, n, x)].name
    p0 = _chance(net, c, {**ev, x: {"kind": "hard", "state": ref}})
    return {st: _ratio(_chance(net, c, {**ev, x: {"kind": "hard", "state": st}}), p0, scale) for st in _factors(net, x, c)}


class _Reader:
    """The ratios of many arrows, for `check`. One calculation gives the ratios of all arrows into a node (and of every node,
    when the whole network can be calculated at once), as long as their papers held the same things still."""

    def __init__(self, net: Network, seconds: float = 8.0):
        self.net, self.done = net, {}
        self.until = time.monotonic() + seconds

    def _run(self, c: str, held: dict):
        key = tuple(sorted((y, e["state"]) for y, e in held.items()))
        for k in ((None, key), (c, key)):
            if k in self.done:
                if self.done[k] is not None:
                    return self.done[k]
                continue
            if time.monotonic() > self.until:
                raise _NoTime(_LATER)
            ids = {i for i, n in self.net.nodes.items() if n.kind == CHANCE} if k[0] is None else {c}
            res, e = None, self.net.engine()
            tree = e.compiled() if k[0] is None else e.compiled_for(ids | set(held))
            if tree is None and k[0] is not None:
                raise ModelError(TOO_LARGE)
            if k[0] is not None and tree.total_table > 3e7:         # minutes for all arrows, so only for one that is asked for
                raise _NoTime(_LATER)
            if tree is not None and (k[0] is not None or tree.total_table <= 4e6):
                res = e.infer(held, targets=ids, scope="exact")
            self.done[k] = res
            if res is not None:
                return res

    def _both(self, x: str, c: str, held: dict, res) -> np.ndarray | None:
        """How common each state of x is together with each state of c: (states of x) by (the first state of c, the others)."""
        joint = res.family(c)
        if joint is not None:
            i = self.net.nodes[c].parents.index(x)
            both = joint.sum(axis=tuple(k for k in range(joint.ndim - 1) if k != i))
            return np.stack([both[:, 0], both[:, 1:].sum(axis=1)], axis=1)
        # c has so many causes that they are not in one table: how common x is among those who have c says the same
        if x in held:
            return None
        k = (c, tuple(sorted((y, e["state"]) for y, e in held.items())), "given")
        if k not in self.done:
            state = {"kind": "hard", "state": self.net.nodes[c].states[0].name}
            self.done[k] = self.net.engine().infer({**held, c: state}, targets={c}, scope="exact")
        given = self.done[k]
        if given.error or x not in given.marginals or x not in res.marginals or np.isnan(given[x]).any():
            return None
        first = given[x] * float(res[c][0])
        return np.stack([first, np.maximum(res[x] - first, 0.0)], axis=1)

    def ratios(self, x: str, c: str, held: dict) -> dict[str, float]:
        net = self.net
        res = self._run(c, held)
        n, p = net.nodes[c], net.nodes[x]
        if x not in G.assumed(net, held) and not np.isnan(res[c]).any():
            both = self._both(x, c, held, res)
            at = [p.state_index(st) for st in _factors(net, x, c)]
            ref = D.effects_ref_index(net, n, x)
            if both is not None:
                all_ = both.sum(axis=1)
                if all_[[*at, ref]].min() > (1e-200 if c in res._comp.family_info else 1e-6):
                    share = both[:, 0] / np.where(all_ > 0, all_, 1.0)
                    scale = n.effects.get("scale", "odds")
                    return {st: _ratio(float(share[j]), float(share[ref]), scale) for st, j in zip(_factors(net, x, c), at)}
        if time.monotonic() > self.until:
            raise _NoTime(_LATER)
        return network_ratios(net, x, c, held)


class _NoTime(ModelError):
    pass


_LATER = "The network is so large that this number was not worked out."


def _fits(net: Network, c: str) -> str:
    """Why the double count cannot be taken out of the arrows into c; "" when it can."""
    n = net.nodes[c]
    if n.kind != CHANCE or n.def_type != DEF_EFFECTS or not n.effects:
        return f"{n.name} is not worked out from one ratio for each arrow, so nothing can be taken out of a single arrow."
    if n.n != 2:
        return f"{n.name} has {n.n} states. This works for two."
    if D.rules_of(n):
        return f"Some numbers of {n.name} change with the situation, so one ratio cannot be corrected for all of them."
    return ""


# ------------------------------------------------------------------ the check

def _highest(net: Network, c: str) -> tuple[float, float]:
    """(the chance of c with every cause that raises it, multiplied; the highest with one cause alone)."""
    n = net.nodes[c]
    base = D._effects_base(net, n)[0]
    if D.rules_of(n) and D.cpt_size(net, n) <= D.MAX_FULL_CPT:
        parts = D._effect_parts(net, n, n.effects, D.all_configs(D.parent_cards(net, n)))
        return float(base * np.prod(parts, axis=0).max()), float(base * max(p.max() for p in parts))
    tops = [max([1.0, *_factors(net, x, c).values()]) for x in n.parents]
    return float(base * np.prod(tops)) if tops else float(base), float(base * max(tops, default=1.0))


def check(net: Network) -> list[Finding]:
    """Everything that may be counted twice, what is not accounted for first. Changes nothing."""
    m = _Map(net)
    read = _Reader(net)
    out = []
    for (x, c), a in sorted(net.arcs.items(), key=lambda kv: kv[0][1]):     # (child by child: they share a calculation)
        if not a.used or c not in net.nodes or x not in m.causes.get(c, ()):
            continue
        n = net.nodes[c]
        if _certain(net, n):
            continue
        if a.overlap.get("groups"):
            out.append(Finding(c, x, "groups", status=YES, why="the number is for both together, so nothing is counted twice"))
        ties = m.ties(x, c)
        if ties:
            out.append(_look(net, m, x, c, ties, read))
        elif a.overlap.get("paper") and not _record(net, x, c):
            out.append(Finding(c, x, status=UNSURE, why=_CHANGED))
        elif a.overlap.get("paper") and "share" not in a.overlap:
            out.append(_look(net, m, x, c, [], read))
    for n in net.nodes.values():
        if n.kind != CHANCE or n.n != 2 or n.def_type != DEF_EFFECTS or not n.effects or n.effects.get("scale") != "risk" or G.NOT_KNOWN == n.basis:
            continue
        all_, one = _highest(net, n.id)
        if all_ < 1 - 1e-12:
            continue
        f = Finding(n.id, kind="limit", word="relative risk")
        if one > 1 + 1e-12:
            f.status, f.why = NO, "one cause alone already passes 100%, so its number and the starting chance do not fit together"
            f.cannot = "Check the starting chance and the relative risks."
        elif D.own_chances(n):
            f.status, f.why = YES, "every cause has its own chance, so together they stay below 100%"
        elif K.outcome(net, n.id) != 0:
            f.status, f.why = NO, "with all its causes the chance passes 100% and is held there"
            f.cannot = f"The numbers are about “{n.states[0].name}”, so a chance for each cause does not fit."
        else:
            f.status, f.why, f.fix = NO, "with all its causes the chance passes 100% and is held there", "own"
        out.append(f)
    place = {NO: 0, UNSURE: 1, YES: 2}
    names = net.nodes
    return sorted(out, key=lambda f: (place[f.status], f.kind == "limit", names[f.child].name.lower(), names[f.parent].name.lower() if f.parent else ""))


_CHANGED = "a double count was taken out here, and the number was changed afterwards"


def _same_kind(measure: str, scale: str) -> bool:
    """Is the paper's number the kind of ratio the node works with, so that the two can be compared? "OR (matched study)"
    is an OR. A measure nobody knows counts as the same: a different number on the arrow must never pass for the paper's."""
    short = re.sub(r"[(\[].*?[)\]]", " ", str(measure or "")).split(",")[0].strip()
    kind = K.kind_of(measure) or K.kind_of(short)
    return kind == scale or not kind and not K.like_rr(measure) and not K.like_rr(short)


def _look(net: Network, m: _Map, x: str, c: str, ties: list[Tie], read: "_Reader | None" = None) -> Finding:
    ratios = read.ratios if read is not None else lambda *a: network_ratios(net, *a)
    f = Finding(c, x, ties=ties)
    _judge(net, m, x, c, ties)
    n, a = net.nodes[c], net.arcs[(x, c)]
    real = [t for t in ties if t.how != MAYBE]
    f.cannot = _fits(net, c)
    rec = _record(net, x, c)
    if a.overlap.get("paper") and not rec:
        f.status, f.why, f.cannot = UNSURE, _CHANGED, "Put the paper's number back first."
        return f
    s = study_of(net, (x, c))
    if not f.cannot:
        f.word = "odds ratio" if n.effects.get("scale", "odds") == "odds" else "relative risk"
        paper = {k: float(v["v"]) for k, v in rec["paper"].items()} if rec else _factors(net, x, c)
        level = max(paper, key=lambda k: abs(math.log(paper[k]))) if paper else None
        turn = (lambda v: 1 / v) if K.outcome(net, c) == 1 and f.word == "odds ratio" else (lambda v: v)
        by_hand = False
        if level is not None:
            f.paper = turn(paper[level])
            said = s.number()[0] if s is not None and not rec and len(paper) == 1 and _same_kind(s.measure, n.effects.get("scale", "odds")) else None
            if said and said > 0 and abs(math.log(said / f.paper)) > 0.01 and abs(math.log(said * f.paper)) > 0.01:
                by_hand = True                      # the arrow holds another number than its paper
        if real and level is not None:
            try:
                got = ratios(x, c, _held(net, m, x, c))
                f.network = turn(got[level]) if got[level] == got[level] else None
            except _NoTime:             # taking it out works the number out for this arrow alone
                pass
            except ModelError as e:
                f.cannot = str(e)
        if by_hand:
            if f.network and abs(math.log(f.network / said)) < CLOSE:
                f.paper = said                      # somebody corrected it already: the network gives the paper's number
            else:
                f.cannot = f"The arrow holds {f.paper:.3g} and its paper says {said:.3g}. Select the paper again first."
    f.taken_out = bool(rec) and "share" not in rec
    if not ties:
        f.status, f.why = YES, "its number was worked out again together with the other arrows, so that the network gives the paper's own"
        try:
            got = ratios(x, c, _held(net, m, x, c))
            f.network = turn(got[level]) if got[level] == got[level] else None
        except _NoTime:
            pass
        except ModelError as e:
            f.cannot = str(e)
        if f.network and f.paper and abs(math.log(f.network / f.paper)) >= CLOSE:
            f.status, f.why = UNSURE, "its number was worked out again once, but the network changed since and no longer gives the paper's own"
        return f
    loose = [t for t in real if t.status != YES]
    if loose and f.paper and f.network and f.paper > 0 and abs(math.log(f.network / f.paper)) < CLOSE:
        for t in loose:
            t.status = YES
            t.why = ("the double count was taken out" if rec else "the network gives the paper's own number back")
        loose = []
    states = {t.status for t in ties}
    f.status = NO if NO in states else UNSURE if UNSURE in states else YES
    first = next(t for t in ties if t.status == f.status)
    f.why = first.why
    if any(t.status == NO for t in loose) and not f.cannot:
        f.fix = "subtract"
    elif f.status != YES and not f.cannot:
        if loose:
            f.cannot = "Fill in what the paper adjusted for first. A number that is already adjusted must not be corrected again."
        else:
            f.cannot = "How often the two go together is not in the network yet."
    return f


def _one(net: Network, x: str, c: str) -> Finding | None:
    """What `check` says about one arrow."""
    m = _Map(net)
    a = net.arcs.get((x, c))
    if a is None or not a.used or x not in m.causes.get(c, ()) or _certain(net, net.nodes[c]):
        return None
    ties = m.ties(x, c)
    return _look(net, m, x, c, ties) if ties else None


def summary(found: list[Finding]) -> str:
    if not found:
        return "Nothing is counted twice: no two causes of the same node are tied to each other."
    k = {s: sum(f.status == s for f in found) for s in (NO, UNSURE, YES)}
    return (f"{len(found)} place{'s' if len(found) != 1 else ''} where something may count twice: {k[NO]} not accounted for, "
            f"{k[UNSURE]} can't tell, {k[YES]} accounted for.")


def explain(net: Network, f: Finding) -> str:
    """A finding in plain sentences."""
    c = net.nodes[f.child].name
    if f.kind == "limit":
        return f"{c}: {f.why}."
    x = net.nodes[f.parent].name
    if f.kind == "groups":
        return f"{x} → {c}: {f.why}."
    parts = []
    alike: dict[tuple, list] = {}
    for t in f.ties:                    # the ones with the same answer share a sentence
        alike.setdefault((t.how, t.status, t.why), []).append(net.nodes[t.node].name)
    for (how, status, why), ys in alike.items():
        y = ys[0] if len(ys) == 1 else ", ".join(ys[:-1]) + " and " + ys[-1]
        how = {DETOUR: f"{x} also works through {y}", BEHIND: f"{y} {'leads' if len(ys) == 1 else 'lead'} to both {x} and {c}",
               SHARED: f"{x} shares a cause with {y}", MAYBE: f"{x} may go together with {y}"}[how]
        parts.append(f"{how}. {status[0].upper() + status[1:]}: {why}.")
    if not parts:
        parts.append(f"{f.why[0].upper() + f.why[1:]}.")
    if f.paper is not None and f.network is not None:
        parts.append(f"The {'given' if 'share' in net.arcs[f.key].overlap else 'paper' + chr(39) + 's'} {f.word} is {f.paper:.3g}; the whole network gives {f.network:.3g}.")
    return " ".join(parts)


# ------------------------------------------------------------------ taking a double count out

class Crosses(ModelError):
    """What is left for an arrow itself points the other way than its paper: the other ways alone give more than the paper."""

    def __init__(self, text, left, parent=""):
        super().__init__(text)
        self.left, self.parent = left, parent


def _root(f, u0: list[float]) -> list[float]:
    """The u with f(u) = 0, by Broyden's method. Each unknown moves its own equation about one to one, so the first guess
    of the slopes is the identity."""
    u = np.array(u0, dtype=float)
    if not len(u):
        return []
    J = np.eye(len(u))
    y = np.array(f(u), dtype=float)
    best, still = np.abs(y).max(), 0
    for _ in range(400):
        if not np.all(np.isfinite(y)):
            break
        if np.abs(y).max() < 1e-11:
            return [float(v) for v in u]
        try:
            step = -np.linalg.solve(J, y)
        except np.linalg.LinAlgError:
            J, step = np.eye(len(u)), -y
        size = np.abs(step).max()
        if size > 1.5:
            step *= 1.5 / size
        z = np.array(f(u + step), dtype=float)
        while not np.all(np.isfinite(z)) and np.abs(step).max() > 1e-6:
            step /= 4
            z = np.array(f(u + step), dtype=float)
        J = J + np.outer(z - y - J @ step, step) / float(step @ step or 1.0)
        u, y = u + step, z
        if np.abs(y).max() < best * 0.999:
            best, still = np.abs(y).max(), 0
        else:
            still += 1
            if still % 12 == 0:
                J = np.eye(len(u)) * 2.0        # going round in circles: start the slopes again, more carefully
    if np.all(np.isfinite(y)) and np.abs(y).max() < 1e-8:
        return [float(v) for v in u]
    raise ModelError("No numbers give every paper its own result back. The papers contradict each other. Nothing was changed.")


def _logit(p: float) -> float:
    return math.log(p) - math.log1p(-p) if 0 < p < 1 else math.nan


def _expit(t: float) -> float:
    return 1 / (1 + math.exp(-t)) if t > -700 else 0.0


def _share_to_keep(net: Network, c: str) -> float | None:
    """How common c is in everybody, to be kept when its arrows change. None: its chance without any cause is what the
    paper gives (or the share in everybody cannot be known), so that one is kept."""
    n = net.nodes[c]
    try:
        now = _chance(net, c, {})
    except ModelError:
        return None
    if not 0 < now < 1:
        return None
    got = P.selected(net, ("node", c))
    if got and K.kind_of(got[0].measure) == "chance":
        v = K.share(got[0])[0]
        if v is not None:
            v = 1 - v if K.outcome(net, c) == 1 else v
            base = float(D._effects_base(net, n)[0])
            if abs(base - v) <= max(1e-4, 0.01 * v) < abs(now - v):
                return None
    return now


def _set(net: Network, c: str, x: str, st: str, v: float, lo=None, hi=None):
    f = {"v": [float(v)]}
    if lo and hi and lo < hi:
        f["lo"], f["hi"] = [float(lo)], [float(hi)]
    net.nodes[c].effects.setdefault("factors", {}).setdefault(x, {})[st] = f


def _solve(net: Network, c: str, papers: dict, share: float | None, flat=()) -> None:
    """Give the arrows in `papers` ({parent: {state: {"v","lo","hi"}}}) the numbers with which the network returns the
    papers' ratios, all at once, while c stays as common as it was. Arrows in `flat` get no effect of their own."""
    n = net.nodes[c]
    m = _Map(net)
    held = {x: _held(net, m, x, c) for x in papers}
    unknown = [(x, st) for x in papers if x not in flat for st in papers[x]]
    for x in flat:
        for st in papers[x]:
            _set(net, c, x, st, 1.0)

    def put(u):
        for (x, st), t in zip(unknown, u):
            _set(net, c, x, st, math.exp(min(max(t, -50.0), 50.0)))
        if share is not None:
            b = _expit(float(u[-1]))
            n.effects["baseline"] = [b, D.leftover(b)]
        net.touch_params(n)

    def miss(u):
        put(u)
        got = {x: network_ratios(net, x, c, held[x]) for x in papers if x not in flat}
        out = [math.log(got[x][st] / papers[x][st]["v"]) if got[x][st] > 0 else math.nan for x, st in unknown]
        if share is not None:
            out.append(_logit(_chance(net, c, {})) - _logit(share))
        return out
    start = [math.log(papers[x][st]["v"]) for x, st in unknown]
    if share is not None:
        start.append(_logit(float(D._effects_base(net, n)[0])))
        n.effects.pop("baseline_ci", None)
    put(_root(miss, start))


def _undoing(net: Network, c: str, work):
    """Run `work`; when it fails, everything about c is as it was."""
    n = net.nodes[c]
    was = copy.deepcopy(n.effects)
    notes = {k: copy.deepcopy(a.overlap) for k, a in net.arcs.items() if k[1] == c}
    try:
        return work()
    except (ModelError, ValueError, OverflowError, ZeroDivisionError) as e:
        n.effects = was
        for k, r in notes.items():
            net.arcs[k].overlap = r
        net.touch_params(n)
        if isinstance(e, ModelError):
            raise
        raise ModelError("This cannot be worked out with the numbers as they are. Nothing was changed.") from e


def _papers_now(net: Network, c: str) -> tuple[dict, list]:
    """({parent: its paper's ratios} of the arrows that were corrected already, those of them without an effect of their own)."""
    papers, flat = {}, []
    for x in net.nodes[c].parents:
        r = _record(net, x, c)
        if r:
            papers[x] = copy.deepcopy(r["paper"])
            if r.get("flat"):
                flat.append(x)
    return papers, flat


def _crossed(net: Network, c: str, papers: dict, flat=()) -> list[tuple[str, float]]:
    """[(parent, the ratio that is left)] of the arrows that now point the other way than their paper, the farthest first.
    An arrow for which somebody chose that before is not named again."""
    out = []
    for x, paper in papers.items():
        if x in flat or net.arcs[(x, c)].overlap.get("crossed"):
            continue
        now = _factors(net, x, c)
        for st, p in paper.items():
            a, b = math.log(p["v"]), math.log(now[st])
            if abs(a) > 1e-9 and a * b < 0 and abs(b) > 1e-6:
                out.append((abs(b), x, now[st]))
                break
    return [(x, v) for _b, x, v in sorted(out, reverse=True)]


def _left_text(net: Network, c: str, v: float) -> str:
    return f"{(1 / v if K.outcome(net, c) == 1 and net.nodes[c].effects.get('scale', 'odds') == 'odds' else v):.3g}"


def _no_crossing(net: Network, c: str, papers: dict, flat, what: str):
    """Refuse when a number that was worked out along the way now points the other way than its paper."""
    for x, v in _crossed(net, c, papers, flat):
        raise ModelError(f"{what}, what is left for {net.nodes[x].name} → {net.nodes[c].name} itself would be {_left_text(net, c, v)}, the other "
                         "way than its paper. The papers do not fit together. Nothing was changed.")


def _note(net: Network, c: str, papers: dict, flat, crossed=()):
    n = net.nodes[c]
    for x, paper in papers.items():
        now = _factors(net, x, c)
        for st, p in paper.items():             # the interval keeps its width around the number that is left
            k = now[st] / p["v"]
            if x not in flat and p.get("lo") and p.get("hi"):
                _set(net, c, x, st, now[st], p["lo"] * k, p["hi"] * k)
        r = {"paper": paper, "used": now, "scale": n.effects.get("scale", "odds")}
        was = net.arcs[(x, c)].overlap
        if x in flat:
            r["flat"] = True
        elif x in crossed or was.get("crossed"):
            r["crossed"] = True
        if "share" in was:
            r["share"] = was["share"]
        net.arcs[(x, c)].overlap = r
    net.touch_structure()
    n.invalidate()


def subtract(net: Network, parent: str, child: str, crossing: str = "stop") -> str:
    """Take out of the arrow what also goes other ways, so that the whole network gives the paper's number, once.
    Every arrow into the child corrected before is worked out again with it. When less than nothing is left for one of
    them, `crossing` decides: "stop" raises Crosses, "drop" leaves that arrow without an effect of its own, "keep" uses
    what comes out.
    -> a sentence that says what happened. Nothing is changed when it fails."""
    why = _fits(net, child)
    if why:
        raise ModelError(why)
    f = _one(net, parent, child)
    if f is None or f.fix != "subtract":
        raise ModelError((f.cannot or f"{f.why[0].upper() + f.why[1:]}.") if f else "Nothing is counted twice on this arrow.")
    n, name = net.nodes[child], net.nodes[parent].name

    def work():
        papers, flat = _papers_now(net, child)
        share = _share_to_keep(net, child)
        if parent not in papers:            # (corrected before, and something else changed since: still the paper's number)
            papers[parent] = _as_paper(net, parent, child)
        flat = [x for x in flat if x != parent]
        net.arcs[(parent, child)].overlap.pop("crossed", None)
        _solve(net, child, papers, share, flat)
        over = _crossed(net, child, papers, flat)
        if over and crossing == "stop":
            x, v = over[0]
            also = f.ties if x == parent else _Map(net).ties(x, child)
            names = ", ".join(net.nodes[t.node].name for t in also if t.how != MAYBE) or "the other nodes"
            raise Crosses(f"The way through {names} alone already gives more than the paper's number for {net.nodes[x].name} → {n.name}. "
                          f"What is left for the arrow itself would be {_left_text(net, child, v)}.", v, x)
        while over and crossing == "drop":
            flat = flat + [over[0][0]]
            dropped.append(over[0][0])
            _solve(net, child, papers, share, flat)
            over = _crossed(net, child, papers, flat)
        _note(net, child, papers, flat, [x for x, _v in over])
        return _factors(net, parent, child)
    dropped: list[str] = []
    now = _undoing(net, child, work)
    none = " and ".join(f"{net.nodes[x].name} → {n.name}" for x in dropped)
    none = none and f"{none} {'has' if len(dropped) == 1 else 'have'} no effect of {'its' if len(dropped) == 1 else 'their'} own any more: all of it goes through the other nodes."
    if parent in dropped:
        return none
    turn = K.outcome(net, child) == 1 and f.word == "odds ratio"
    v = max(now.values(), key=lambda v: abs(math.log(v)))
    return (f"{name} → {n.name}: the paper's {f.word} is {f.paper:.3g}. {(1 / v if turn else v):.3g} is left for the arrow itself, and the whole "
            "network gives the paper's number back." + (" " + none if none else ""))


def put_back(net: Network, parent: str, child: str) -> str:
    """The paper's own number on the arrow again."""
    a = net.arcs[(parent, child)]
    r = a.overlap
    if not r.get("paper") or "share" in r:
        raise ModelError("Nothing was taken out of this arrow.")
    n = net.nodes[child]
    why = _fits(net, child)
    if why:
        raise ModelError(why)

    def work():
        share = _share_to_keep(net, child)
        papers, flat = _papers_now(net, child)
        papers.pop(parent, None)
        a.overlap = {}
        for st, p in r["paper"].items():
            if st in net.nodes[parent].state_names:
                _set(net, child, parent, st, p["v"], p.get("lo"), p.get("hi"))
        net.touch_params(n)
        flat = [x for x in flat if x != parent]
        _solve(net, child, papers, share, flat)
        _no_crossing(net, child, papers, flat, "With the paper's number back")
        _note(net, child, papers, flat)
    _undoing(net, child, work)
    return f"{net.nodes[parent].name} → {n.name} holds the paper's own number again."


def own_chance(net: Network, child: str, on: bool = True) -> str:
    """Relative risks that no longer multiply: every cause gets its own chance (see definitions._own_dist)."""
    n = net.nodes[child]
    if n.def_type != DEF_EFFECTS or not n.effects or n.n != 2 or n.effects.get("scale") != "risk":
        raise ModelError(f"{n.name} is not worked out from relative risks.")
    if K.outcome(net, child) != 0:
        raise ModelError(f"The numbers of {n.name} are about “{n.states[0].name}”, so a chance for each cause does not fit.")
    n.effects = copy.deepcopy(n.effects)
    if on:
        n.effects["combine"] = "own"
    else:
        n.effects.pop("combine", None)
    net.touch_params(n)
    return (f"Every cause of {n.name} now has its own chance. One cause alone gives the same as before; together they stay below 100%."
            if on else f"The relative risks of {n.name} multiply again.")


# ------------------------------------------------------------------ two causes that go together

def _two(net: Network, *ids):
    for i in ids:
        if net.nodes[i].kind != CHANCE or net.nodes[i].n != 2:
            raise ModelError(f"{net.nodes[i].name} needs exactly two states for this.")


def _yes(net: Network, i: str) -> str:
    return net.nodes[i].states[K.present_state(net, i)].name


def groups(net: Network, a: str, b: str, child: str, only_a: float, only_b: float, both: float, kind: str = "odds",
           source: Source | None = None) -> str:
    """Use a paper that reports the groups: people with a only, with b only and with both, each against people with neither.
    A new node says which group somebody is in, and it takes the place of the two arrows. -> the id of the new node"""
    _two(net, a, b, child)
    n, na, nb = net.nodes[child], net.nodes[a], net.nodes[b]
    for v in (only_a, only_b, both):
        if v is None or not math.isfinite(v) or v <= 0:
            raise ModelError("A ratio must be a number above zero.")
    if a not in n.parents or b not in n.parents:
        raise ModelError(f"Both need an arrow into {n.name}.")
    why = _fits(net, child)
    if why:
        raise ModelError(why)
    trial = net.copy()                  # everything is tried on a copy first, so that a number that does not fit changes nothing
    _groups(trial, a, b, child, only_a, only_b, both, kind, source)
    gid = _groups(net, a, b, child, only_a, only_b, both, kind, source)
    return gid


def _groups(net, a, b, child, only_a, only_b, both, kind, source):
    n, na, nb = net.nodes[child], net.nodes[a], net.nodes[b]
    base = K.starting_chance(net, child)
    share = _share_to_keep(net, child)
    basis = (n.basis, n.basis_from, n.basis_note)
    own = D.own_chances(n)
    from .layout import free_spot
    name = f"{na.name} and {nb.name}, together"
    gid = unique_id(name, net.nodes)
    sub = na.submodel if na.submodel == nb.submodel else n.submodel
    x, y = free_spot(net, (na.x + nb.x) / 2 * 0.5 + n.x * 0.5, (na.y + nb.y) / 2, sub)
    names = ("both", f"only {na.name}", f"only {nb.name}", "neither")
    g = net.add_node(gid, name, CHANCE, names, x=x, y=y, submodel=sub)
    g.description = f"Which of the two somebody has. It is worked out from {na.name} and {nb.name}."
    net.add_arc(a, gid)
    net.add_arc(b, gid)
    ia, ib = K.present_state(net, a), K.present_state(net, b)
    t = np.zeros((2, 2, 4))
    for i in range(2):
        for j in range(2):
            t[i, j, {(True, True): 0, (True, False): 1, (False, True): 2, (False, False): 3}[(i == ia, j == ib)]] = 1.0
    net.set_table(gid, t)
    g.basis = G.WORKED_OUT
    for p in (a, b):                    # the old arrows and their papers stay, for reference
        net.set_arc_used(p, child, False)
        net.arcs[(p, child)].overlap = {}
    arc = net.add_arc(gid, child)
    K.set_ratio(net, gid, child, {names[0]: (both, None, None), names[1]: (only_a, None, None), names[2]: (only_b, None, None)}, kind,
                base)
    n.basis, n.basis_from, n.basis_note = basis
    if own:
        n.effects["combine"] = "own"
    if source is not None:
        source.used = True
        arc.sources.append(source)
        arc.basis, arc.basis_from = G.REPORTED, source.uid
    else:
        arc.basis = G.GUESS
    arc.overlap = {"groups": True}
    if share is not None:
        papers, flat = _papers_now(net, child)
        _solve(net, child, papers, share, flat)
        _no_crossing(net, child, papers, flat, "With these numbers")
        _note(net, child, papers, flat)
    net.touch_structure()
    n.invalidate()
    return gid


def together(net: Network, a: str, b: str, share: float, source: Source | None = None) -> str:
    """Say how often two causes go together: of the people with a, `share` also have b. The tentative line between them
    becomes an arrow with that number; how common each of the two is stays the same. -> a sentence"""
    trial = net.copy()
    _together(trial, a, b, share, copy.deepcopy(source))
    return _together(net, a, b, share, source)


def _as_paper(net: Network, x: str, c: str) -> dict:
    """The numbers an arrow holds now, written the way a record keeps a paper's: {state: {"v", "lo", "hi"}}."""
    old = net.nodes[c].effects["factors"][x]
    return {st: {"v": v, **{k: float(np.atleast_1d(old[st][k])[0]) for k in ("lo", "hi") if isinstance(old[st], dict) and old[st].get(k) is not None}}
            for st, v in _factors(net, x, c).items()}


def _shares_below(net: Network, top: str) -> list[tuple[str, float, float | None]]:
    """[(node, how common its first state is, the same when that is to be kept)] of everything below, from top to bottom."""
    out = []
    under = net.descendants({top})
    for i in net.topological_order():
        n = net.nodes[i]
        if i == top or i not in under or n.kind != CHANCE or n.n != 2:
            continue
        try:
            now = _chance(net, i, {})
        except ModelError:
            continue
        out.append((i, now, None if _fits(net, i) else _share_to_keep(net, i)))
    return out


def _keep_shares(net: Network, below) -> list[tuple[str, float, float]]:
    """After two causes were tied: what comes from both stays as common as it was, and corrected arrows give their paper's
    number again. -> [(node, before, now)] of the nodes whose numbers do not allow it"""
    out = []
    for i, was, keep in below:
        now = _chance(net, i, {})
        papers, flat = _papers_now(net, i) if not _fits(net, i) else ({}, [])
        if papers or keep is not None and abs(now - keep) > 1e-12:
            _solve(net, i, papers, keep, flat)
            _no_crossing(net, i, papers, flat, "With this share")
            _note(net, i, papers, flat)
        elif abs(now - was) > 0.0005 * was and not _certain(net, net.nodes[i]) and (net.nodes[i].def_type in (DEF_TABLE, DEF_EXPR)
                                                                                    or D.rules_of(net.nodes[i])):
            out.append((i, was, now))
    return out


def _together(net, a, b, share, source):
    _two(net, a, b)
    na, nb = net.nodes[a], net.nodes[b]
    if not 0 < share < 1:
        raise ModelError("The share must lie between 0% and 100%.")
    for i in (a, b):
        if net.nodes[i].basis == G.NOT_KNOWN:
            raise ModelError(f"How common {net.nodes[i].name} is, is not known. Give that first.")
    qa, qb = (abs(_chance(net, i, {}) - (0.0 if K.present_state(net, i) == 0 else 1.0)) for i in (a, b))
    rest = (qb - qa * share) / (1 - qa) if qa < 1 else math.nan
    if not 0 <= rest <= 1:
        raise ModelError(f"That cannot be: {qa * 100:.3g}% have {na.name} and {qb * 100:.3g}% have {nb.name}, so of those with {na.name} "
                         f"between {max(0.0, (qa + qb - 1) / qa) * 100:.3g}% and {min(1.0, qb / qa) * 100:.3g}% can have {nb.name}.")
    first, second, p1, p0 = a, b, share, rest
    left: list[str] = []
    line = net.arcs.get((a, b)) or net.arcs.get((b, a))
    if line is not None and line.used:
        raise ModelError(f"{na.name} and {nb.name} are already connected by an arrow with a number.")
    simple = {i: not any(F.matters(net, i, p) for p in net.nodes[i].parents) and net.nodes[i].def_type in (DEF_TABLE, DEF_EFFECTS)
              for i in (a, b)}
    if (net.would_cycle(a, b) or not simple[b]) and simple[a] and not net.would_cycle(b, a):       # the same, said the other way round
        first, second = b, a
        p1, p0 = qa * share / qb, qa * (1 - share) / (1 - qb)
    if net.would_cycle(first, second):
        raise ModelError("An arrow between them would close a circle.")
    n = net.nodes[second]
    below = _shares_below(net, second)
    odds = p1 / (1 - p1) / (p0 / (1 - p0)) if 0 < p0 < 1 and 0 < p1 < 1 else math.nan
    if not simple[second] and (_fits(net, second) or odds != odds):
        raise ModelError(f"{n.name} has numbers of its own that a share cannot be fitted into.")
    if line is not None and line.key != (first, second):
        old = line
        net.arcs.pop(old.key)
        line = Arc.from_dict({**old.to_dict(), "parent": first, "child": second})
        net.arcs[(first, second)] = line
        net.touch_structure()
    if line is None:
        line = net.add_arc(first, second)
    else:
        net.set_arc_used(first, second, True)
    there, here = K.present_state(net, first), K.present_state(net, second)
    if simple[second]:
        was = (n.basis, n.basis_from, n.basis_note)
        if n.def_type != DEF_TABLE:
            net.set_def_type(second, DEF_TABLE)
        t = np.array(n.table, dtype=float)
        ax = n.parents.index(first)
        t = np.moveaxis(t, ax, 0)
        for i, p in ((there, p1), (1 - there, p0)):
            t[i, ..., here], t[i, ..., 1 - here] = p, 1 - p
        net.set_table(second, np.moveaxis(t, 0, ax))
        n.table_lo = n.table_hi = None
        n.basis, n.basis_from, n.basis_note = was
    else:
        st = net.nodes[first].states[there].name
        whole = _chance(net, second, {})
        papers, flat = _papers_now(net, second)
        for x in n.parents:                 # the other arrows hold numbers that now also contain what comes through `first`
            if x == first or x in papers or not F.matters(net, second, x):
                continue
            said = covers(study_of(net, (x, second)), net.nodes[first])[0]
            if said == NO:
                papers[x] = _as_paper(net, x, second)
            elif said == UNSURE:
                left.append(f"{net.nodes[x].name} → {n.name}")
        a1, a0 = (p1, p0) if here == 0 else (1 - p1, 1 - p0)
        papers[first] = {st: {"v": _ratio(a1, a0, n.effects.get("scale", "odds"))}}

        def work():
            line.overlap = {"share": share}
            _solve(net, second, papers, whole, flat)
            _no_crossing(net, second, papers, flat, "With this share")
            _note(net, second, papers, flat)
        _undoing(net, second, work)
    line.relation = line.relation or "is associated with"
    if source is not None:
        source.used = True
        line.sources.append(source)
        line.basis, line.basis_from = G.REPORTED, source.uid
    else:
        line.basis = G.GUESS
    net.touch_structure()
    n.invalidate()
    moved = _keep_shares(net, below)
    more = ""
    if left:
        more += (f" The number of {' and '.join(left)} was left as it is, because its paper does not say whether it adjusted for "
                 f"{net.nodes[first].name}.")
    if moved:
        more += " " + " ".join(f"How common {net.nodes[i].name} is went from {p * 100:.3g}% to {q * 100:.3g}%: its own numbers are for each combination."
                               for i, p, q in moved[:3])
    return (f"Of those with {na.name}, {share * 100:.3g}% also have {nb.name}; without it {rest * 100:.3g}%. How common each of them is did not change." + more)
