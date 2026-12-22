"""Checks on how a model is put together: arrows that something else might explain, odds ratios that may
count the same thing twice, and saved scenarios with the answers they are expected to give."""
from __future__ import annotations

import re

from .model import CHANCE, Case, ModelError, Network, unique_id

RATIO_MEASURES = ("OR", "RR", "HR")
DEFAULT_TOLERANCE = 0.005     # half a percentage point
ROUNDING = 1e-9               # an answer this close to the limit counts as on it


# ------------------------------------------------------------------ the arrow button

def path_arrows(net: Network, sources, targets=None) -> list[tuple]:
    """The arrows used in the calculation that lie on a way from one of `sources` down to one of `targets`
    (to anything below the sources when no target is given)."""
    sources = [s for s in sources if s in net.nodes]
    if not sources:
        return []
    below = net.descendants(sources)
    reach = set(sources) | below
    if targets:
        targets = {t for t in targets if t in net.nodes}
        keep = (net.ancestors(targets) | targets) & reach
    else:
        keep = reach
    out = []
    for (p, c), a in net.arcs.items():
        if a.used and p in keep and c in keep and c in below:
            out.append((p, c))
    return out


def unclean_arrows(net: Network, evidence: dict | None = None, targets=None) -> dict:
    """For an answer that follows an intervention: the arrows on the way from the intervened nodes to the
    targets that are not marked "nothing else explains this link".

    -> {"do": [ids set by intervention], "possible": [(p, c)], "unset": [(p, c)], "clean": n}"""
    ev = net.evidence if evidence is None else evidence
    do = [k for k, e in ev.items() if e.get("kind") == "do" and k in net.nodes]
    out = {"do": do, "possible": [], "unset": [], "clean": 0}
    for key in path_arrows(net, do, targets):
        flag = net.arcs[key].confounding
        if flag == "none":
            out["clean"] += 1
        elif flag == "possible":
            out["possible"].append(key)
        else:
            out["unset"].append(key)
    return out


def unclean_line(net: Network, evidence: dict | None = None, targets=None) -> str:
    """One line for the answer of an intervention run; empty when there is no intervention or every arrow on
    the way is marked clean."""
    u = unclean_arrows(net, evidence, targets)
    n_p, n_u = len(u["possible"]), len(u["unset"])
    if not u["do"] or not (n_p or n_u):
        return ""

    def names(keys, limit=3):
        text = ", ".join(f"{net.nodes[p].name} → {net.nodes[c].name}" for p, c in keys[:limit])
        return text + (f" and {len(keys) - limit} more" if len(keys) > limit else "")
    parts = []
    if n_p:
        parts.append(f"{n_p} marked “maybe something else” ({names(u['possible'])})")
    if n_u:
        parts.append(f"{n_u} not set ({names(u['unset'])})")
    total = n_p + n_u + u["clean"]
    return (f"This intervention answer reads {total} arrow{'s' if total != 1 else ''} on the way as cause and effect: "
            + "; ".join(parts) + ".")


def add_shared_cause(net: Network, a: str, b: str, name: str = "", remove_arrow: bool = False) -> str:
    """Add a node that points at both a and b: the "something else" behind a link. Returns its id."""
    if a not in net.nodes or b not in net.nodes or a == b:
        raise ModelError("A shared cause needs two different nodes")
    na, nb = net.nodes[a], net.nodes[b]
    name = name.strip() or f"Shared cause of {na.name} and {nb.name}"
    nid = unique_id(name, net.nodes)
    x = (na.x + nb.x) / 2
    y = min(na.y, nb.y) - 130
    sub = na.submodel if na.submodel == nb.submodel else ""
    from .layout import free_spot
    x, y = free_spot(net, x, y, sub)
    net.add_node(nid, name, CHANCE, ("yes", "no"), x=x, y=y, submodel=sub).basis = "not known"
    if remove_arrow:
        for key in ((a, b), (b, a)):
            if key in net.arcs and not net.arcs[key].sources:
                net.remove_arc(*key)
    net.add_arc(nid, a)
    net.add_arc(nid, b)
    return nid


# ------------------------------------------------------------------ counting the same thing twice

def _adjust_set(text: str) -> frozenset:
    text = (text or "").lower()
    text = re.sub(r"\b(adjusted|adjustment|for|and|the|multivariable|multivariate|model|covariates?)\b", " ", text)
    parts = [" ".join(p.split()) for p in re.split(r"[,;/+&]|\s{2,}", text)]
    return frozenset(p for p in parts if p and p not in ("none", "unadjusted", "crude", "not stated", "na", "n/a"))


def double_counting(net: Network, limit: int = 200) -> list[tuple[str, str]]:
    """[(node id, warning)] for nodes that combine ratio measures (OR, RR, HR) from studies that adjusted for
    different things. Multiplying such ratios can count the same effect twice, because a ratio that was not
    adjusted for another parent already holds part of that parent's effect."""
    out = []
    for n in net.nodes.values():
        if len(out) >= limit:
            break
        if n.kind != CHANCE or len(n.parents) < 2:
            continue
        per_parent = []
        for p in n.parents:
            a = net.arcs.get((p, n.id))
            if a is None or not a.sources:
                continue
            src = [s for s in a.sources if s.measure in RATIO_MEASURES]
            used = [s for s in src if s.used] or src
            if used:
                per_parent.append((p, used))
        if len(per_parent) < 2:
            continue
        sets = {}
        for p, used in per_parent:
            for s in used:
                sets.setdefault(p, set()).add(_adjust_set(s.adjustment))
        flat = [x for v in sets.values() for x in v]
        if not any(flat):
            continue                                    # no study says what it adjusted for: nothing to compare
        if len(set(flat)) < 2:
            continue                                    # the same list everywhere
        names = {p: net.nodes[p].name.lower() for p, _u in per_parent}
        mutual = True
        for p, used in per_parent:
            others = [names[q] for q, _u in per_parent if q != p]
            for s in used:
                adj = (s.adjustment or "").lower()
                if not all(o in adj for o in others):
                    mutual = False
        if mutual:
            continue                                    # every study adjusted for the other parents
        blank = [net.nodes[p].name for p, v in sets.items() if frozenset() in v]
        k = len(per_parent)
        text = (f"{n.name}: {k} ratios multiplied, may count an effect twice\n"
                f"Its {k} arrows hold ratios from studies that adjusted for different things"
                + (f" ({', '.join(blank[:3])}{' and others' if len(blank) > 3 else ''}: not stated)" if blank else "")
                + ". Multiplied together they may count the same effect twice. Prefer numbers from one study that "
                  "adjusted for all of these parents, or check each study's “Adjusted for”.")
        out.append((n.id, text))
    return out


# ------------------------------------------------------------------ scenarios with expected answers

def check_case(net: Network, case: Case, engine=None) -> list[dict]:
    """Run one scenario and compare with what it expects.

    -> one dict per expected answer: {"node", "state", "value", "tol", "got", "se", "ok", "why"}. "ok" is True,
    False, or None when the answer is sampled and too rough to tell (run "Calculate until precise")."""
    if not case.expect:
        return []
    engine = engine or net.engine()
    ev = {k: v for k, v in case.evidence.items() if k in net.nodes}
    wanted = {e.get("node") for e in case.expect if e.get("node") in net.nodes}
    res = None
    err = ""
    if wanted:
        try:
            res = engine.infer(ev, targets=set(wanted), scope="targets")
            err = res.error
        except Exception as e:          # noqa: BLE001
            err = str(e)
    out = []
    for e in case.expect:
        row = {"node": e.get("node"), "state": e.get("state"), "value": float(e.get("value", 0.0)),
               "tol": float(e.get("tol", DEFAULT_TOLERANCE)), "got": None, "se": 0.0, "ok": False, "why": ""}
        n = net.nodes.get(row["node"])
        if n is None:
            row["why"] = "the node no longer exists"
        elif row["state"] not in n.state_names:
            row["why"] = f"{n.name} has no state “{row['state']}”"
        elif err or res is None or n.id not in res.marginals:
            row["why"] = err or "no answer"
        else:
            i = n.state_index(row["state"])
            got = float(res.marginals[n.id][i])
            se = float(res.se[n.id][i]) if n.id in res.se and n.id not in res.exact_ids else 0.0
            if got != got:
                row["ok"], row["why"] = None, "not known: the network lacks a number it needs"
                out.append(row)
                continue
            row["got"], row["se"] = got, se
            diff = abs(got - row["value"])
            if diff <= row["tol"] + ROUNDING:
                row["ok"] = True if diff + 2 * se <= row["tol"] + ROUNDING or se == 0 else None
            else:
                row["ok"] = False if diff - 2 * se > row["tol"] + ROUNDING or se == 0 else None
            if row["ok"] is None:
                row["why"] = "sampled answer too rough to tell"
            elif getattr(case, "lost", None):
                if row["ok"]:
                    row["ok"] = None        # right, but for another question than the one the answer was written for
                row["why"] = ("the scenario lost a finding when its node or state was deleted (" + ", ".join(case.lost)
                              + "); open Expected… and confirm the answers for the scenario as it is now")
        out.append(row)
    return out


def check_all(net: Network, engine=None) -> list[tuple]:
    """[(case, rows)] for every scenario that has expected answers."""
    engine = engine or net.engine()
    return [(c, check_case(net, c, engine)) for c in net.cases if c.expect]


def expect_from_result(net: Network, result, node_ids, tol: float = DEFAULT_TOLERANCE) -> list[dict]:
    """Expected answers taken from a result: the first state of each node, as it stands now."""
    out = []
    for nid in node_ids:
        n = net.nodes.get(nid)
        m = result.marginals.get(nid) if result is not None else None
        if n is None or m is None or not n.states or m[0] != m[0]:
            continue
        out.append({"node": nid, "state": n.states[0].name, "value": float(m[0]), "tol": tol})
    return out
