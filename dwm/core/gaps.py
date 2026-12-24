"""What the network does not know yet, and which answers rest on it.

Every node and arrow says where its numbers stand (`basis`): reported, worked out, a guess, or not known. A number
nobody gave is never passed off as 50/50: the engine needs some number to run at all, so it keeps an even split as a
stand-in, and `standing` tells which answers depend on such a stand-in. Those are shown as not known.

One kind of missing number has a sensible reading without it. A risk factor nobody has a rate for, and nobody has
set, counts as absent: "the chance when there is no obesity" is a plain conditional probability that needs no rate
of obesity. Such answers say what they assume, and the factor itself stays not known (see `assumed`).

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
ASSUMES = "assumes"         # an answer that is right if a risk factor nobody knows about is absent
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
    return {n.id: mark(n) for n in net.nodes.values() if n.basis == NOT_KNOWN}


def settle(net: Network, before: dict) -> dict:
    """After an edit: a node whose missing number was typed is no longer "not known". -> marks for the next time."""
    for nid, old in before.items():
        n = net.nodes.get(nid)
        if n is None or n.basis != NOT_KNOWN:
            continue
        now = mark(n)
        if now == old or now[0] != old[0]:
            continue                            # nothing typed, or only another way of defining it
        if now[0] == "table" and (now[1] != old[1] or even_rows(net, n)[0]):
            continue                            # a parent came or went, or some rows are still empty
        if now[0] == "effects" and len(now[1]) != len(old[1]):
            continue
        n.basis = ""
    return marks(net)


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


def assumed(net: Network, evidence: dict | None = None) -> dict:
    """{node id: finding} for the risk factors that count as absent: nodes without parents whose rate is not known
    and that nobody has set. Turned off by the setting "assume_absent": False."""
    if net.settings.get("assume_absent") is False:
        return {}
    ev = net.evidence if evidence is None else evidence
    out = {}
    for n in net.nodes.values():
        if n.basis == NOT_KNOWN and n.kind == CHANCE and not n.parents and n.id not in ev and not n.later_of:
            i = absent_level(net, n)
            if i is not None and net.children(n.id):
                out[n.id] = {"kind": "hard", "state": n.states[i].name, "assumed": True}
    return out


def assumed_words(net: Network, nid: str) -> str:
    """"no Obesity", or "Population group = Adults worldwide"."""
    n = net.nodes[nid]
    i = absent_level(net, n)
    s = n.states[i or 0]
    said = {" ".join(str(t or "").lower().split()) for t in (s.name, s.label)}
    return f"no {n.name}" if said & D._NO_WORDS else f"{n.name} = {s.label or s.name}"


# ------------------------------------------------------------------ what rests on it

def reach(net: Network, starts, evidence: dict | None = None) -> set[str]:
    """The nodes whose answer can change when the numbers of the nodes in `starts` change, given the findings."""
    ev = net.evidence if evidence is None else evidence
    nodes, children = net.nodes, net.children_map()
    fixed = {k for k, e in ev.items() if k in nodes and e.get("kind", "hard") != "soft"}
    done = {k for k, e in ev.items() if k in nodes and e.get("kind") == "do"}
    # nodes that have a finding on them or below them (nothing passes up through an intervention)
    informed, stack = set(), [k for k in ev if k in nodes]
    while stack:
        x = stack.pop()
        if x in informed:
            continue
        informed.add(x)
        if x not in done and nodes[x].kind != DECISION:
            stack.extend(nodes[x].parents)
    out, seen = set(), set()
    queue = deque((s, True) for s in starts if s in nodes and s not in done)      # True = arriving from above
    while queue:
        x, down = queue.popleft()
        if (x, down) in seen or (down and x in done):
            continue
        seen.add((x, down))
        n = nodes[x]
        if x not in fixed:
            out.add(x)
            queue.extend((c, True) for c in children[x] if nodes[c].kind != DECISION)
            if not down and n.kind != DECISION:
                queue.extend((p, False) for p in n.parents)
        if down and x in informed and n.kind not in (DECISION, UTILITY):
            queue.extend((p, False) for p in n.parents)
    return out


def sources_of(net: Network, evidence: dict | None = None) -> tuple[set[str], set[str]]:
    """(nodes whose own numbers are not known, nodes whose numbers rest on a guess). An arrow's number belongs to
    the node it points at. With findings given, a node is left out when they leave only rows that are known."""
    unknown = {n.id for n in net.nodes.values() if n.kind == CHANCE and n.basis == NOT_KNOWN
               and (evidence is None or needs_blank(net, n, evidence))}
    guess = {n.id for n in net.nodes.values() if n.kind == CHANCE and n.basis == GUESS}
    for a in net.arcs.values():
        if a.used and a.basis in (NOT_KNOWN, GUESS) and net.nodes[a.child].kind == CHANCE and not _idle(net, a, evidence):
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


def standing(net: Network, evidence: dict | None = None) -> dict[str, str]:
    """{node id: "unknown", "guess" or "assumes"} for every node whose shown answer rests on a missing number, on a
    guess, or on a risk factor being absent.
    Nodes that are not in it stand on given numbers only."""
    ev = net.evidence if evidence is None else evidence
    absent = assumed(net, ev)
    given = {**ev, **absent}
    unknown, guess = sources_of(net, given)
    out = {}
    if absent:
        out = dict.fromkeys(reach(net, absent, ev), ASSUMES)
    if guess:
        out.update(dict.fromkeys(reach(net, guess, given), GUESS))
    if unknown:
        out.update(dict.fromkeys(reach(net, unknown - set(absent), given), UNKNOWN))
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
    done = {k for k, e in ev.items() if e.get("kind") == "do"}
    seen, stack = set(), [k for k in (ev if among is None else among) if k in net.nodes and k not in done]
    while stack:
        x = stack.pop()
        if x not in seen and x not in done:
            seen.add(x)
            stack.extend(net.nodes[x].parents)
    skip = set(given) - set(ev)                     # counted as absent: its rate is not asked for
    return sorted(i for i in unknown if i in seen and i not in skip)


def waiting_words(net: Network, what: str, ids) -> str:
    names = [net.nodes[i].name for i in ids]
    more = f" and {len(names) - 3} more" if len(names) > 3 else ""
    return f"{what} is not known yet: there is no number for {', '.join(names[:3])}{more}."


def rests_on(net: Network, nid: str, evidence: dict | None = None, limit: int = 400) -> dict[str, list[str]]:
    """Which missing numbers and which guesses the answer of one node rests on: {"unknown": [ids], "guess": [ids],
    "assumes": [ids of risk factors that count as absent]}."""
    ev = net.evidence if evidence is None else evidence
    absent = assumed(net, ev)
    unknown, guess = sources_of(net, {**ev, **absent})
    out = {UNKNOWN: [], GUESS: [], ASSUMES: []}
    if nid in absent:
        out[UNKNOWN] = [nid]
        return out
    for key, ids in ((UNKNOWN, unknown - set(absent)), (GUESS, guess), (ASSUMES, set(absent))):
        given = ev if key == ASSUMES else {**ev, **absent}
        near = sorted(ids, key=lambda i: (i != nid, i not in net.nodes[nid].parents, net.nodes[i].name.lower()))
        for i in near[:limit]:
            if nid in reach(net, [i], given):
                out[key].append(i)
    return out


def bounds(net: Network, nid: str, evidence: dict | None = None, limit: int = 256):
    """Between which chances each state of a node must lie, whatever the missing numbers are.
    -> [(low, high), …] or None when there are too many possibilities to try.

    An answer is a ratio of two sums in which every row of every table occurs once, so its extremes lie where each
    missing row puts all its weight on one state. Trying those combinations gives the exact range for tables; for a
    missing starting chance the rows are let free one by one, which can only make the range wider, never wrong."""
    ev = net.evidence if evidence is None else evidence
    ev = {**ev, **{k: v for k, v in assumed(net, ev).items() if k != nid}}
    missing = rests_on(net, nid, ev, limit=40)[UNKNOWN]
    if not missing:
        return None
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
