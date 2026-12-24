"""Does a finding have a way to move a node, and if not, what stands in between, in plain words.

The usual surprise in a new network: an arrow is drawn, a study is filed on it, a state is clicked, and nothing
moves. The arrow then has no effect in the numbers yet (both columns of the child's table are the same), and the
study's number is only stored."""
from __future__ import annotations

import numpy as np

from . import definitions as D
from .model import CHANCE, DEF_EFFECTS, DEF_EXPR, DEF_NOISY, DEF_TABLE, UTILITY, ModelError, Network

SAME = 1e-9


def matters(net: Network, child: str, parent: str) -> bool | None:
    """Do the child's chances differ between any two states of this parent, with the other parents held still?
    None when it cannot be worked out. Kept until something in the network changes."""
    key = (net.struct_rev, net.param_rev)
    kept = net.__dict__.get("_matters")
    if kept is None or kept[0] != key:
        kept = net.__dict__["_matters"] = (key, {})
    if (child, parent) not in kept[1]:
        kept[1][(child, parent)] = _matters(net, child, parent)
    return kept[1][(child, parent)]


def _matters(net: Network, child: str, parent: str) -> bool | None:
    c = net.nodes[child]
    if c.kind != CHANCE or parent not in c.parents:
        return None
    j = c.parents.index(parent)
    cards = net.parent_cards(c)
    try:
        if c.def_type == DEF_TABLE:
            t = D.full_cpt(net, c)
            return bool(np.ptp(t, axis=j).max() > SAME)
        if c.def_type == DEF_EFFECTS:
            return D.effects_matter(net, c, parent)
        if int(np.prod([float(x) for x in cards])) <= 4096:
            cfg = D.all_configs(cards)
        else:
            rng = np.random.default_rng(1)
            cfg = np.stack([rng.integers(0, k, 1000) for k in cards], axis=1)
            cfg[0] = [D.absent_state(net.nodes[p]) for p in c.parents]     # (with a hundred causes at once it is next to 100% anyway)
        for some in ((cfg[:16], cfg) if len(cfg) > 64 else (cfg,)):     # where it matters it mostly shows at once
            first = None
            for i in range(cards[j]):
                at = some.copy()
                at[:, j] = i
                p = np.asarray(D.cond_dist(net, c, at))
                if first is None:
                    first = np.array(p)
                elif np.abs(p - first).max() > SAME:
                    return True
        return False
    except Exception:       # noqa: BLE001 - a definition that does not work says so elsewhere
        return None


def flat_arrows(net: Network, limit: int = 2000) -> list[tuple[str, str]]:
    """(parent, child) of every arrow in the calculation that has no effect on the child's chances yet."""
    out = []
    for (p, c), a in net.arcs.items():
        if a.used and matters(net, c, p) is False:
            out.append((p, c))
            if len(out) >= limit:
                break
    return out


def waiting_studies(net: Network) -> list[tuple[str, str]]:
    """Arrows whose study is marked "Used in the model" although the arrow has no effect in the numbers."""
    return [(p, c) for p, c in flat_arrows(net) if any(s.used for s in net.arcs[(p, c)].sources)]


def _paths(net: Network, start: str, end: str, limit: int = 400) -> list[list[str]]:
    """Short ways along arrows (in either direction) from one node to another, shortest first."""
    from collections import deque
    ch = net.children_map()
    out, queue, seen = [], deque([[start]]), 0
    while queue and seen < limit and len(out) < 20:
        path = queue.popleft()
        seen += 1
        for nxt in list(ch[path[-1]]) + list(net.nodes[path[-1]].parents):
            if nxt in path or net.nodes[nxt].kind == UTILITY:
                continue
            if nxt == end:
                out.append(path + [nxt])
            elif len(path) < 8:
                queue.append(path + [nxt])
    return out


def why_still(net: Network, source: str, target: str, evidence: dict | None = None) -> dict:
    """Why a finding on `source` does not move `target`.

    -> {"text": one sentence, "arrow": (parent, child) to fix or None, "study": True when a study waits there}"""
    ev = net.evidence if evidence is None else evidence
    a, b = net.nodes[source].name, net.nodes[target].name
    out = {"text": "", "arrow": None, "study": False}
    if target in ev and ev[target].get("kind", "hard") != "soft":
        out["text"] = f"{b} is set by you, so nothing else moves it."
        return out
    paths = _paths(net, source, target)
    if not paths:
        ref = [k for k in ((source, target), (target, source)) if k in net.arcs and not net.arcs[k].used and not net.arcs[k].maybe]
        if ref:
            out["text"] = f"The arrow between {a} and {b} is for reference only, so it is not used in the calculation."
            out["arrow"] = ref[0]
        else:
            link = net.link_between(source, target)
            out["text"] = (f"{a} and {b} are only marked as maybe connected, which never changes a number." if link is not None
                           else f"No arrows connect {a} and {b}.")
        return out
    down = net.descendants(source)
    done = net.ancestors([i for i in ev if i in net.nodes]) | set(ev)
    reasons = []
    for path in paths:
        why = None
        for i in range(len(path) - 1):          # arrows without effect
            x, y = path[i], path[i + 1]
            key = (x, y) if x in net.nodes[y].parents else (y, x)
            if matters(net, key[1], key[0]) is False:
                why = ("flat", key)
                break
        if why is None:
            for i in range(1, len(path) - 1):   # a known node in between, or two causes of something not known
                x, m, y = path[i - 1], path[i], path[i + 1]
                meets = x in net.nodes[m].parents and y in net.nodes[m].parents
                if meets and m not in done:
                    why = ("meet", m)
                    break
                if not meets and m in ev and ev[m].get("kind", "hard") != "soft":
                    why = ("known", m)
                    break
                if x in net.nodes[m].parents and not meets and ev.get(m, {}).get("kind") == "do":
                    why = ("known", m)
                    break
        if why is None and ev.get(source, {}).get("kind") == "do" and target not in down:
            why = ("do", source)
        reasons.append(why)
    order = {"flat": 0, "known": 1, "do": 2, "meet": 3}
    known = sorted([r for r in reasons if r], key=lambda r: order[r[0]])
    if not known or None in reasons:
        out["text"] = f"With what is set now, {a} makes no difference to {b}."
        return out
    kind, what = known[0]
    if kind == "flat":
        p, c = (net.nodes[i] for i in what)
        out["arrow"] = what
        out["study"] = any(s.value for s in net.arcs[what].sources) if what in net.arcs else False
        if c.def_type == DEF_EFFECTS:
            has = f"no ratio is filled in for {p.name}"
        elif c.def_type == DEF_NOISY:
            has = f"no strength is filled in for {p.name}"
        elif c.def_type == DEF_EXPR:
            has = f"its equation gives the same chances whatever {p.name} is"
        else:
            has = f"its chances are the same whether {p.name} is " + " or ".join(s.label or s.name for s in p.states[:4])
        out["text"] = f"{b} does not move: {has}." if target in (p.id, c.id) else \
            f"{b} does not move: the arrow from {p.name} to {c.name} has no effect yet, because {has}."
    elif kind == "known":
        out["text"] = f"{b} does not move: {net.nodes[what].name} lies between it and {a}, and you have set that one."
    elif kind == "do":
        out["text"] = f"{b} does not move: you set {a} from outside, and that only changes what comes after it."
    else:
        out["text"] = (f"{b} does not move: it and {a} are separate causes of {net.nodes[what].name}. They only say something "
                       f"about each other once {net.nodes[what].name} is known.")
    return out


def after_finding(net: Network, nid: str) -> dict | None:
    """What to say when a finding on `nid` cannot reach a neighbor: an arrow there has no numbers yet, is for
    reference only, or there is no arrow at all. None when nothing stands in the way next to it."""
    if nid not in net.nodes or len(net.nodes) < 2:
        return None
    arrows = net.arcs_of(nid)
    near = [(a.parent, a.child) for a in arrows[:60] if a.used and net.nodes[a.child].kind == CHANCE]
    near.sort(key=lambda k: k[0] != nid)            # what it leads to comes first
    from .gaps import NOT_KNOWN
    flat = [k for k in near if net.nodes[k[1]].basis != NOT_KNOWN and matters(net, k[1], k[0]) is False
            and net.evidence.get(k[0] if k[1] == nid else k[1], {}).get("kind", "soft") == "soft"
            and not (k[1] == nid and net.evidence.get(nid, {}).get("kind") == "do")]
    if flat:
        k = flat[0]
        other = k[0] if k[1] == nid else k[1]
        out = why_still(net, nid, other)
        if out["arrow"] is None:                    # another arrow may be in the way first; speak of this one
            return None
        if len(flat) > 1:
            out["text"] += f" The same goes for {len(flat) - 1} other arrow{'s' if len(flat) > 2 else ''} here."
        return out
    if any(a.used for a in arrows):
        return None
    name = net.nodes[nid].name
    if arrows:
        a = arrows[0]
        return {"text": f"Nothing else moves: {name} has only reference arrows, and those are not used in the calculation.",
                "arrow": (a.parent, a.child), "study": bool(a.sources)}
    return {"text": f"Nothing else moves: {name} is not connected to anything yet. Drag from the edge of a node to another "
                    "node to draw an arrow.", "arrow": None, "study": False}


_FILLED = {DEF_TABLE: "a table", DEF_NOISY: "Independent causes", DEF_EFFECTS: "Risk factors", DEF_EXPR: "an equation"}


def how_filled(node) -> str:
    return _FILLED.get(node.def_type, "a table")
