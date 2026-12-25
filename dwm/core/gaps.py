"""What the network does not know yet, and which answers rest on it.

Every node and arrow says where its numbers stand (`basis`): reported, worked out, a guess, or not known. A number
nobody gave is never passed off as 50/50: the engine needs some number to run at all, so it keeps an even split as a
stand-in, and `standing` tells which answers depend on such a stand-in. Those are shown as not known.

Two kinds of missing numbers have a sensible reading without them. A risk factor nobody has a rate for, and nobody has
set, counts as absent: "the chance when there is no obesity" is a plain conditional probability that needs no rate
of obesity (see `assumed`). And an arrow nobody has a number for changes nothing until it has one (see `open_arrows`).
Such answers say what they leave out. Drawing one more arrow therefore never takes an answer away. The exception is an
answer that a finding should change, but only by a way on which a number is missing: that one is not known (see `barred`).

Which answers depend on a number is decided by the arrows and the findings alone (d-separation, read from an extra
parent that stands for the unknown number), so it is right whatever the missing number turns out to be."""
from __future__ import annotations

import itertools
import json
import math
from collections import deque

import numpy as np

from . import definitions as D
from .model import CHANCE, DECISION, DEF_EFFECTS, DEF_EXPR, DEF_NOISY, DEF_TABLE, UTILITY, ModelError, Network

NOT_KNOWN, GUESS, REPORTED, WORKED_OUT = "not known", "guess", "reported", "worked out"
BASES = ["", REPORTED, WORKED_OUT, GUESS, NOT_KNOWN]
UNKNOWN = "unknown"         # what `standing` calls an answer that rests on a number nobody gave
ASSUMES = "assumes"         # an answer that is right if what has no number is left out: a risk factor nobody has a rate for, an arrow
OPEN = "arrows"             # `rests_on`: the arrows without a number an answer leaves out, or waits for when it is not known
STAND_IN = 1e-12


def basis_from(text) -> str:
    """One of BASES from what a cell says."""
    t = " ".join(str(text or "").lower().replace("-", " ").replace("_", " ").split())
    if not t:
        return ""
    if t in ("not known", "unknown", "missing", "?", "no number", "not given", "incomplete"):
        return NOT_KNOWN
    if t.startswith(("guess", "estimate", "assum", "expert")):
        return GUESS
    if t.startswith(("worked out", "calculated", "derived", "solved")):
        return WORKED_OUT
    return REPORTED if t.startswith(("report", "known", "from", "measured")) else ""


# ------------------------------------------------------------------ is a number there?

def blank_rows(net: Network, n) -> np.ndarray | None:
    """Which rows of a table nobody gave: those that hold the even stand-in and are not said to be truly even. None
    when the node is not defined by a table."""
    if n.def_type != DEF_TABLE or n.table is None or n.n < 2:
        return None
    blank = np.all(np.abs(np.asarray(n.table, dtype=float).reshape(-1, n.n) - 1.0 / n.n) < STAND_IN, axis=1)
    for said in n.given_even or ():
        if set(said) != set(n.parents) or not said:
            continue                            # the parents changed since: better "not known" than wrong
        try:
            idx = tuple(net.nodes[p].state_index(said[p]) for p in n.parents)
        except ModelError:
            continue
        else:
            blank[int(np.ravel_multi_index(idx, tuple(net.parent_cards(n))))] = False
    return blank


def even_rows(net: Network, n) -> tuple[int, int]:
    """(rows of the table that nobody gave, all rows)."""
    blank = blank_rows(net, n)
    return (0, 1) if blank is None else (int(blank.sum()), len(blank))


def needs_blank(net: Network, n, evidence: dict) -> bool:
    """Can a missing row of a node that is not known still matter? A table may have some rows from a study and others
    empty (how common retinopathy is with diabetes, but not without): once the findings on the parents leave only
    rows that are given, nothing that is missing takes part."""
    blank = blank_rows(net, n)
    if blank is None or not n.parents or blank.all() or not blank.any():
        return True
    left = blank.reshape(tuple(net.parent_cards(n)))
    pick = []
    for p in n.parents:
        e = evidence.get(p)
        if e and e.get("kind", "hard") != "soft":
            pick.append(net.nodes[p].state_index(e.get("state")))
        else:
            pick.append(slice(None))
    return bool(np.any(left[tuple(pick)]))


def blank_words(net: Network, n, limit: int = 3) -> str:
    """The situations a partly filled table has no numbers for: "Diabetes = no; …" """
    blank = blank_rows(net, n)
    if blank is None or not n.parents or not blank.any():
        return ""
    cards, out = tuple(net.parent_cards(n)), []
    where = np.flatnonzero(blank)
    for r in where[:limit]:
        idx = np.unravel_index(int(r), cards)
        out.append(", ".join(f"{net.nodes[p].name} = {net.nodes[p].states[i].label or net.nodes[p].states[i].name}"
                             for p, i in zip(n.parents, idx)))
    return "; ".join(out) + (f"; and {len(where) - limit} more" if len(where) > limit else "")


def mark(n):
    """What of a definition must change before a missing number counts as filled in."""
    if n.def_type == DEF_TABLE:
        return ("table", n.table.shape, n.table.tobytes()) if n.table is not None else ("table", None, b"")
    if n.def_type == DEF_EFFECTS:
        return ("effects", tuple((n.effects or {}).get("baseline") or ()))
    if n.def_type == DEF_NOISY:
        return ("noisy", json.dumps(n.noisy, sort_keys=True, default=str))
    return ("equation", n.expression)


def marks(net: Network) -> dict:
    """What there is now of every number that is not known, on nodes and on arrows, to tell later whether somebody typed it."""
    out, whole = {n.id: mark(n) for n in net.nodes.values() if n.basis == NOT_KNOWN}, {}
    for key, a in net.arcs.items():
        if a.basis == NOT_KNOWN and a.used:
            c = net.nodes[a.child]
            if c.def_type == DEF_EFFECTS:
                f = (c.effects or {}).get("factors", {}).get(a.parent)
                out[key] = ("ratios", tuple(sorted(repr(r.get("v")) for r in f.values() if isinstance(r, dict) and r.get("v") is not None)) if f else ())
            else:
                if c.id not in whole:
                    whole[c.id] = mark(c)
                out[key] = whole[c.id]
    return out


def settle(net: Network, before: dict) -> dict:
    """After an edit: a node or an arrow whose missing number was typed is no longer "not known". -> marks for the next time."""
    after = marks(net)
    for k, old in before.items():
        now = after.get(k)
        if now is None or now == old:
            continue
        if isinstance(k, tuple):
            typed = _arrow_typed(net, k, old, now)
        else:                                   # another way of defining it, a parent or a state that came or went, and rows that are still empty do not count
            typed = now[0] == old[0] and not (now[0] == "table" and (now[1] != old[1] or even_rows(net, net.nodes[k])[0])
                                              or now[0] == "effects" and len(now[1]) != len(old[1]))
        if typed:
            (net.arcs if isinstance(k, tuple) else net.nodes)[k].basis = ""
            del after[k]
    return after


def _arrow_typed(net: Network, key: tuple, old: tuple, now: tuple) -> bool:
    """Was a number typed on this arrow, going by the marks before and after?"""
    from .flow import matters
    if now[0] == "ratios":
        return old[0] == "ratios" and bool(now[1])
    if now[0] != old[0] and old != ("ratios", ()) or now[0] == old[0] == "table" and now[1] != old[1]:
        return False                            # only another way of defining it; a parent or a state came or went
    return matters(net, key[1], key[0]) is not False


def flag_blank(net: Network) -> int:
    """Mark the nodes that never got numbers (files of version 1.3 and earlier did not tell). -> how many"""
    k = 0
    for n in net.nodes.values():
        if n.kind == CHANCE and not n.basis and not n.later_of and n.def_type == DEF_TABLE and n.table is not None \
                and not n.param_sources and even_rows(net, n)[0] == even_rows(net, n)[1]:
            n.basis = NOT_KNOWN
            k += 1
    return k


def absent_level(net: Network, n) -> int | None:
    """The state that means the node is not there: the one it names as its reference, the one its children's ratios are compared with, or the one
    whose name says no. None when no state means that (a hemoglobin, female or male)."""
    if n.reference in n.state_names:
        return n.state_index(n.reference)
    for c in net.children(n.id):
        m = net.nodes[c]
        ref = (m.effects or {}).get("ref", {}).get(n.id) if m.def_type == DEF_EFFECTS else None
        if ref in n.state_names:
            return n.state_index(ref)
    says = [i for i, s in enumerate(n.states) if any(" ".join(str(t or "").lower().split()) in D._NO_WORDS
                                                     for t in (s.name, s.label))]
    if len(says) != 1 or any(s.lo is not None for s in n.states):
        return None
    return says[0]


def bare(net: Network, n) -> bool:
    """Is there no number at all for how common a node is? A table can have one for some situations and not for others. One that is full
    and still marked as not known counts as empty: all of it is in doubt."""
    if n.basis != NOT_KNOWN or n.parents and n.def_type == DEF_EXPR:
        return False
    blank = blank_rows(net, n)
    return blank is None or bool(blank.all()) or not blank.any()


def assumed(net: Network, evidence: dict | None = None) -> dict:
    """{node id: finding} for what counts as absent: the nodes nobody has a rate for and nobody has set. One that something leads to is
    held there from outside ("do"): while its own number is missing it passes nothing on, and tells nothing about its causes.
    Turned off by the setting "assume_absent": False."""
    if net.settings.get("assume_absent") is False:
        return {}
    ev = net.evidence if evidence is None else evidence
    out = {}
    for n in net.nodes.values():
        if n.basis == NOT_KNOWN and n.kind == CHANCE and n.id not in ev and not n.later_of and (not n.parents or bare(net, n)):
            i = absent_level(net, n)
            if i is not None and net.children(n.id):
                out[n.id] = {"kind": "do" if n.parents else "hard", "state": n.states[i].name, "assumed": True}
    return out


def open_arrows(net: Network) -> set:
    """The arrows nobody has a number for: they change nothing until there is one. None of them when the setting
    "assume_absent" is off, for then what they lead to is not known."""
    if net.settings.get("assume_absent") is False:
        return set()
    from .flow import matters
    return {key for key, a in net.arcs.items() if a.used and net.nodes[a.child].kind == CHANCE
            and (a.basis == NOT_KNOWN or net.nodes[a.child].basis == NOT_KNOWN and _unsaid(net, a)) and matters(net, a.child, a.parent) is False}


def without_number(net: Network, a) -> bool:
    """Does this arrow change nothing, and did nobody say that this is so? (An odds ratio of 1 is a number too.)"""
    from .flow import matters
    c = net.nodes[a.child]
    if c.def_type == DEF_EFFECTS and any(f.get("v") is not None for f in ((c.effects or {}).get("factors", {}).get(a.parent) or {}).values()):
        return False
    return c.kind == CHANCE and matters(net, a.child, a.parent) is False


def _unsaid(net: Network, a) -> bool:
    """An arrow into a node that is not known: is there no number on it either?"""
    c = net.nodes[a.child]
    if c.def_type == DEF_EFFECTS:
        return not any(f.get("v") is not None for f in ((c.effects or {}).get("factors", {}).get(a.parent) or {}).values())
    return c.def_type == DEF_TABLE and bare(net, c)


def assumed_words(net: Network, nid: str) -> str:
    """"no Obesity", or "Population group = Adults worldwide"."""
    n = net.nodes[nid]
    i = absent_level(net, n)
    s = n.states[i or 0]
    said = {" ".join(str(t or "").lower().split()) for t in (s.name, s.label)}
    return f"no {n.name}" if said & D._NO_WORDS else f"{n.name} = {s.label or s.name}"


# ------------------------------------------------------------------ what rests on it

class _Ways:
    """How news travels along the arrows with these findings (d-separation). Nothing passes along the arrows in `shut`."""

    def __init__(self, net: Network, ev: dict, shut=()):
        nodes = net.nodes
        self.nodes, self.children, self.shut = nodes, net.children_map(), shut
        self.fixed = {k for k, e in ev.items() if k in nodes and e.get("kind", "hard") != "soft"}
        self.done = {k for k, e in ev.items() if k in nodes and e.get("kind") == "do"}
        # nodes that have a finding on them or below them (nothing passes up through an intervention)
        self.informed, stack = set(), [k for k in ev if k in nodes]
        while stack:
            x = stack.pop()
            if x not in self.informed:
                self.informed.add(x)
                if x not in self.done and nodes[x].kind != DECISION:
                    stack.extend(self.above(x))

    def above(self, x) -> list:
        up = self.nodes[x].parents
        return [p for p in up if (p, x) not in self.shut] if self.shut else up

    def below(self, x) -> list:
        down = self.children[x]
        return [c for c in down if self.nodes[c].kind != DECISION and (x, c) not in self.shut] if self.shut else \
            [c for c in down if self.nodes[c].kind != DECISION]

    def walk(self, down=(), up=()) -> set[str]:
        """The nodes whose answers can change when news comes to the nodes in `down` from above, and to those in `up` from below."""
        nodes, fixed, done, informed = self.nodes, self.fixed, self.done, self.informed
        out, seen = set(), set()
        queue = deque([(x, True) for x in down] + [(x, False) for x in up])
        while queue:
            x, falling = queue.popleft()
            if (x, falling) in seen or falling and x in done:
                continue
            seen.add((x, falling))
            if x not in fixed:
                out.add(x)
                queue.extend((c, True) for c in self.below(x))
                if not falling and nodes[x].kind != DECISION:
                    queue.extend((p, False) for p in self.above(x))
            if falling and x in informed and nodes[x].kind not in (DECISION, UTILITY):
                queue.extend((p, False) for p in self.above(x))
        return out

    def told(self, x: str, kind: str = "hard") -> set[str]:
        """The nodes whose answers a finding on x can change."""
        return self.walk(self.below(x), () if kind == "do" or self.nodes[x].kind == DECISION else self.above(x))


def reach(net: Network, starts, evidence: dict | None = None, shut=()) -> set[str]:
    """The nodes whose answer can change when the numbers of the nodes in `starts` change, given the findings. An arrow in `shut` changes
    nothing, so nothing passes along it."""
    ways = _Ways(net, net.evidence if evidence is None else evidence, shut)
    return ways.walk(s for s in starts if s in net.nodes)


def _says_something(net: Network, nid: str, e: dict) -> bool:
    """Is this finding about somebody who has it? That somebody does not is what is taken for granted anyway."""
    if e.get("kind", "hard") == "soft":
        return True
    n = net.nodes[nid]
    i = absent_level(net, n)
    return i is None or n.states[i].name != e.get("state")


def _two_ways(net: Network, ev: dict, absent: dict, shut: set) -> tuple | None:
    """(how a finding would travel if every number were there, how it does); None when no way is barred."""
    held = {i: e for i, e in absent.items() if e["kind"] == "do"}
    if not shut and not held:
        return None
    return _Ways(net, {**ev, **{i: e for i, e in absent.items() if i not in held}}), _Ways(net, {**ev, **absent}, shut)


def barred(net: Network, ev: dict, absent: dict, shut: set) -> dict[str, set]:
    """{finding: the nodes it should change, but only by ways on which a number is missing}. Somebody has the one, and nobody can say
    what that does to the other: it is not known. Where the finding has another way there, that one counts."""
    ways = _two_ways(net, ev, absent, shut)
    if ways is None:
        return {}
    out = {}
    for x, e in ev.items():
        if x in net.nodes and _says_something(net, x, e):
            far = ways[0].told(x, e.get("kind", "hard"))
            far = far - ways[1].told(x, e.get("kind", "hard")) if far else far
            if far:
                out[x] = far
    return out


def _bars(net: Network, nid: str, ev: dict, absent: dict, shut: set, limit: int = 60) -> tuple[list, list]:
    """What bars the way from the findings to an answer that is not known: (the nodes nobody has a rate for, the arrows without a number)."""
    nodes, arrows = {}, {}
    ways = _two_ways(net, ev, absent, shut)
    for x, far in barred(net, ev, absent, shut).items() if ways else ():
        if nid not in far:
            continue
        kind = ev[x].get("kind", "hard")
        here = ways[1].told(x, kind) | {x}
        near = [k for k in shut if k[1] not in absent and (k[0] in here or k[1] in here)]
        near += [i for i, e in absent.items() if e["kind"] == "do" and (here.intersection(net.nodes[i].parents) or here.intersection(net.children(i)))]

        def opens(k):
            left = {i: e for i, e in absent.items() if i != k}
            return nid in _Ways(net, {**ev, **left}, {a for a in shut if a != k and a[1] != k}).told(x, kind)
        alone = [k for k in near[:limit] if opens(k)]
        for k in alone or near:                 # (with several in a row, all of them are missing)
            (arrows if isinstance(k, tuple) else nodes)[k] = True
    return list(nodes), list(arrows)


def sources_of(net: Network, evidence: dict | None = None, shut=()) -> tuple[set[str], set[str]]:
    """(nodes whose own numbers are not known, nodes whose numbers rest on a guess). An arrow's number belongs to
    the node it points at; that of an arrow in `shut` is left out. With findings given, a node is left out when they leave only rows that are known."""
    unknown = {n.id for n in net.nodes.values() if n.kind == CHANCE and n.basis == NOT_KNOWN
               and (evidence is None or needs_blank(net, n, evidence))}
    guess = {n.id for n in net.nodes.values() if n.kind == CHANCE and n.basis == GUESS}
    for key, a in net.arcs.items():
        if a.used and a.basis in (NOT_KNOWN, GUESS) and key not in shut and net.nodes[a.child].kind == CHANCE and not _idle(net, a, evidence):
            (unknown if a.basis == NOT_KNOWN else guess).add(a.child)
    return unknown, guess - unknown


def _idle(net: Network, a, evidence: dict | None) -> bool:
    """Is the ratio on this arrow out of the calculation, because the findings say that its cause is absent? A ratio is
    about somebody who has the cause; for everybody else the chance is the same whatever the ratio is."""
    e, c = (evidence or {}).get(a.parent), net.nodes[a.child]
    if e is None or e.get("kind", "hard") == "soft" or c.def_type != DEF_EFFECTS or not c.effects:
        return False
    if any(a.parent in (r.get("when") or {}) for r in c.effects.get("rules") or ()):
        return False
    return net.nodes[a.parent].state_names[D.effects_ref_index(net, c, a.parent)] == e.get("state")


def _left_out(net: Network, absent: dict, given: dict, shut: set) -> set:
    """The arrows without a number that are really left out: not those that rest on something that counts as absent anyway."""
    return {k for k in shut if k[1] not in absent and k[0] not in absent and not _idle(net, net.arcs[k], given)}


def standing(net: Network, evidence: dict | None = None) -> dict[str, str]:
    """{node id: "unknown", "guess" or "assumes"} for every node whose shown answer rests on a missing number, on a
    guess, or on something being left out for which there is no number.
    Nodes that are not in it stand on given numbers only."""
    ev = net.evidence if evidence is None else evidence
    absent, shut = assumed(net, ev), open_arrows(net)
    given = {**ev, **absent}
    unknown, guess = sources_of(net, given, shut)
    out = {}
    if absent or shut:
        out = dict.fromkeys(reach(net, {*absent, *(c for _p, c in _left_out(net, absent, given, shut))}, ev), ASSUMES)
    if guess:
        out.update(dict.fromkeys(reach(net, guess, given, shut), GUESS))
    if unknown:
        out.update(dict.fromkeys(reach(net, unknown - set(absent), given, shut), UNKNOWN))
    for far in barred(net, ev, absent, shut).values():
        out.update(dict.fromkeys(far, UNKNOWN))
    out.update(dict.fromkeys(absent, UNKNOWN))
    for i, e in ev.items():                     # what was set by hand is known
        if e.get("kind", "hard") != "soft":
            out.pop(i, None)
    return out


def unknown_ids(net: Network, evidence: dict | None = None) -> list[str]:
    """The nodes whose answer rests on a number nobody gave (nothing to work out when every number is there)."""
    if not any(n.basis == NOT_KNOWN for n in net.nodes.values()) and not any(a.basis == NOT_KNOWN for a in net.arcs.values()):
        return []
    return [i for i, s in standing(net, evidence).items() if s == UNKNOWN]


def evidence_waits(net: Network, evidence: dict | None = None, among=None) -> list[str]:
    """The missing numbers that the chance of the findings themselves needs (their own and those of everything above
    them); with `among` given, the ones that the chance of all those nodes together needs."""
    ev = net.evidence if evidence is None else evidence
    given = {**ev, **assumed(net, ev)}
    unknown, _guess = sources_of(net, given)
    if not unknown:
        return []
    done = {k for k, e in given.items() if e.get("kind") == "do"}
    seen, stack = set(), [k for k in (ev if among is None else among) if k in net.nodes and k not in done]
    while stack:
        x = stack.pop()
        if x not in seen and x not in done:
            seen.add(x)
            stack.extend(net.nodes[x].parents)
    skip = set(given) - set(ev)                     # counted as absent: its rate is not asked for
    return sorted(i for i in unknown if i in seen and i not in skip)


def some(names: list, limit: int = 3) -> str:
    """The first of them, and how many more there are."""
    return ", ".join(names[:limit]) + (f" and {len(names) - limit} more" if len(names) > limit else "")


def waiting_words(net: Network, what: str, ids, arrows=()) -> str:
    return f"{what} is not known yet: there is no number for {some([net.nodes[i].name for i in ids] + [arrow_name(net, k) for k in arrows])}."


def arrow_name(net: Network, key: tuple) -> str:
    return f"{net.nodes[key[0]].name} → {net.nodes[key[1]].name}"


def rests_on(net: Network, nid: str, evidence: dict | None = None, limit: int = 400) -> dict[str, list]:
    """Which missing numbers and which guesses the answer of one node rests on: {"unknown": [ids], "guess": [ids],
    "assumes": [ids of what counts as absent], "arrows": [(parent, child) of the arrows without a number that it leaves out, or
    waits for when it is not known]}."""
    ev = net.evidence if evidence is None else evidence
    absent, shut = assumed(net, ev), open_arrows(net)
    given = {**ev, **absent}
    unknown, guess = sources_of(net, given, shut)
    out = {UNKNOWN: [], GUESS: [], ASSUMES: [], OPEN: []}
    if nid in absent:
        out[UNKNOWN] = [nid]
        return out
    real, held = _Ways(net, given, shut), _Ways(net, given)         # as it is calculated; if the arrows had their numbers

    def there(i):                                   # what changes when somebody says how common this one is
        if not net.nodes[i].parents:
            return held.walk(held.below(i))
        return _Ways(net, {k: e for k, e in given.items() if k != i}).walk([i])
    for key, ids, far in ((UNKNOWN, unknown - set(absent), lambda i: real.walk([i])), (GUESS, guess, lambda i: real.walk([i])), (ASSUMES, set(absent), there)):
        near = sorted(ids, key=lambda i: (i != nid, i not in net.nodes[nid].parents, net.nodes[i].name.lower()))
        out[key] = [i for i in near[:limit] if nid in far(i)]
    nodes, arrows = _bars(net, nid, ev, absent, shut)
    if not nodes and not arrows:
        left = {}
        for k in _left_out(net, absent, given, shut):
            left.setdefault(k[1], []).append(k)
        arrows = [k for c in list(left)[:limit] if nid in held.walk([c]) for k in left[c]]
    out[UNKNOWN] += [i for i in nodes if i not in out[UNKNOWN]]
    out[OPEN] = sorted(arrows, key=lambda k: (k[1] != nid, arrow_name(net, k).lower()))
    return out


def bounds(net: Network, nid: str, evidence: dict | None = None, limit: int = 256):
    """Between which chances each state of a node must lie, whatever the missing numbers are.
    -> [(low, high), …] or None when there are too many possibilities to try.

    An answer is a ratio of two sums in which every row of every table occurs once, so its extremes lie where each
    missing row puts all its weight on one state. Trying those combinations gives the exact range for tables; for a
    missing starting chance the rows are let free one by one, which can only make the range wider, never wrong."""
    ev = net.evidence if evidence is None else evidence
    rests = rests_on(net, nid, ev, limit=40)
    missing = rests[UNKNOWN]
    if not missing or rests[OPEN]:              # (what an arrow without a number does could be anything)
        return None
    ev = {**ev, **{k: v for k, v in assumed(net, ev).items() if k not in missing}}
    rows, count = [], 1
    for i in missing:
        n = net.nodes[i]
        cards = net.parent_cards(n)
        k = math.prod(cards)
        free = range(min(k, limit + 1))
        if n.def_type == DEF_TABLE and n.table is not None:
            even = blank_rows(net, n)
            if even.any():
                free = [r for r in range(k) if even[r]]
        for r in free:
            rows.append((i, r))
            count *= n.n
            if count > limit:
                return None
    trial = net.copy()
    trial.settings["assume_absent"] = False
    for k in open_arrows(net):
        trial.arcs[k].basis = ""
    trial.evidence = {k: dict(v) for k, v in ev.items()}
    try:
        for i in missing:
            t = np.array(D.full_cpt(net, net.nodes[i]))
            trial.set_table(i, t)
    except ModelError:
        return None
    lo, hi = np.ones(net.nodes[nid].n), np.zeros(net.nodes[nid].n)
    eps, found = 1e-9, False
    for combo in itertools.product(*[range(net.nodes[i].n) for i, _r in rows]):
        for (i, r), s in zip(rows, combo):
            n = trial.nodes[i]
            flat = n.table.reshape(-1, n.n)
            flat[r] = eps / max(1, n.n - 1)
            flat[r, s] = 1.0 - eps
        for i in missing:
            trial.touch_params(trial.nodes[i])
        try:
            res = trial.engine().infer(targets={nid}, scope="targets")
        except Exception:       # noqa: BLE001
            return None
        if res.error or nid not in res.marginals or res.method == "sampling":
            continue
        m = np.asarray(res.marginals[nid], dtype=float)
        lo, hi, found = np.minimum(lo, m), np.maximum(hi, m), True
    if not found:
        return None
    return [(0.0 if a < 2e-6 else float(a), 1.0 if b > 1 - 2e-6 else float(b)) for a, b in zip(lo, hi)]


# ------------------------------------------------------------------ the list of gaps

KINDS = {       # in the order they matter
    "number": "Number missing",
    "guess": "Guess",
    "link": "Link without a number",
    "note": "Noted as missing",
    "maybe": "Maybe connected",
    "apart": "Not connected",
    "study": "Number without a study",
}


def what_number(net: Network, n) -> str:
    """The number a node lacks, in plain words."""
    first = n.states[0].label or n.states[0].name if n.states else "yes"
    names = [net.nodes[p].name for p in n.parents]
    if n.def_type == DEF_EFFECTS or (n.parents and n.def_type == DEF_NOISY):
        return f"How common is {n.name} without its risk factors?"
    if not names:
        return f"How common is {n.name}?" if first.lower() in ("yes", "true", "present", "1") else f"How likely is each state of {n.name}?"
    left, rows = even_rows(net, n)
    if 0 < left < rows:
        return f"No number for {n.name} when {blank_words(net, n)}."
    return f"How does {n.name} depend on {', '.join(names[:3])}{' and others' if len(names) > 3 else ''}?"


def is_input(net: Network, n) -> bool:
    """A value a person types into an equation, such as an age in a calculator: it has no arrows into it, no number of
    its own, and only equations read it. That it is empty is no gap in the evidence."""
    if n.kind != CHANCE or n.basis != NOT_KNOWN or n.parents:
        return False
    kids = net.children(n.id)
    return bool(kids) and all(net.nodes[c].def_type == DEF_EXPR for c in kids)


def gaps(net: Network, evidence: dict | None = None, count: bool = True) -> list[dict]:
    """Everything that is missing or uncertain, the most useful to fix first.
    -> [{"kind", "where": ("node", id) | ("arc", parent, child), "name", "text", "blocks": answers that wait for it or None}]"""
    out = []
    unknown, _guess = sources_of(net)
    flagged = [n for n in net.nodes.values() if n.kind == CHANCE and n.basis in (NOT_KNOWN, GUESS)]
    counting = count and len(flagged) <= 1500 and len(net.nodes) * len(flagged) <= 3_000_000

    def blocks(nid):
        return len(reach(net, [nid], evidence) - {nid}) if counting else None
    typed = {n.id for n in flagged if is_input(net, n)}
    linked = {i for key, a in net.arcs.items() if not a.maybe for i in key}       # an arrow that is not used yet has its own line
    for n in net.nodes.values():
        where = ("node", n.id)
        if n.id in typed:
            pass
        elif n.kind == CHANCE and n.basis == NOT_KNOWN:
            out.append({"kind": "number", "where": where, "name": n.name, "text": what_number(net, n), "blocks": blocks(n.id)})
        elif n.kind == CHANCE and n.basis == GUESS:
            out.append({"kind": "guess", "where": where, "name": n.name,
                        "text": "Its number is a guess. Find a study to replace it.", "blocks": blocks(n.id)})
        elif n.kind == CHANCE and not n.later_of and not n.sources and not n.basis_from and not any(
                a.sources for a in net.arcs.values() if a.child == n.id and a.used) and n.basis != WORKED_OUT:
            out.append({"kind": "study", "where": where, "name": n.name,
                        "text": "It has a number, but no study says where the number comes from.", "blocks": None})
        for t in _lines(n.missing):
            out.append({"kind": "note", "where": where, "name": n.name, "text": t, "blocks": None})
        if len(net.nodes) > 1 and n.id not in linked:
            out.append({"kind": "apart", "where": where, "name": n.name,
                        "text": "No arrow touches it, so it says nothing about the others.", "blocks": None})
    from . import rules
    from .flow import matters
    for (p, c), a in net.arcs.items():
        name = f"{net.nodes[p].name} → {net.nodes[c].name}"
        where = ("arc", p, c)
        if a.maybe:
            if not a.found:
                k = len(a.sources)
                out.append({"kind": "maybe", "where": where, "name": f"{net.nodes[p].name} – {net.nodes[c].name}", "blocks": None,
                            "text": " ".join(x for x in (a.description or "These two may overlap.",
                                                         f"{k} stud{'ies' if k != 1 else 'y'} on it." if k else "") if x)})
            continue
        if a.used and a.basis == GUESS:
            out.append({"kind": "guess", "where": where, "name": name, "text": "Its number is a guess. Find a study to replace it.",
                        "blocks": blocks(c)})
        elif not a.used and (a.basis == NOT_KNOWN or a.sources):
            k = len(a.sources)
            out.append({"kind": "link", "where": where, "name": name, "blocks": None,
                        "text": (f"{k} stud{'ies' if k != 1 else 'y'} on it, none used as its number yet." if k
                                 else "Nobody has a number for this link yet.")})
        elif a.used and (a.basis == NOT_KNOWN or (c not in unknown and len(net.arcs) <= 5000 and matters(net, c, p) is False)):
            out.append({"kind": "link", "where": where, "name": name, "blocks": None,
                        "text": "It is in the calculation, but has no number, so it changes nothing."})
        for t in _lines(a.missing):
            out.append({"kind": "note", "where": where, "name": name, "text": t, "blocks": None})
        for _i, r in rules.of_arrow(net, p, c) if a.used else []:
            if r["of"][0] == p and not rules.no_effect(r) and rules.source_of(net, c, r) is None:
                out.append({"kind": "study", "where": where, "name": name, "blocks": None,
                            "text": f"“{rules.words(net, net.nodes[c], r, p)}” has no study that says so."})
    order = {k: i for i, k in enumerate(KINDS)}
    out.sort(key=lambda g: (order[g["kind"]], -(g["blocks"] or 0), g["name"].lower()))
    return out


def _lines(text) -> list[str]:
    return [t.strip() for t in str(text or "").replace("\n", ";").split(";") if t.strip()]
