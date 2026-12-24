"""Putting a reported number (an odds ratio, a relative risk, a prevalence, a test's accuracy) into the calculation.

A study filed on an arrow is only a record. The functions here put its number into the calculation, and return
sentences about anything that was adjusted on the way. Nothing here is done without being asked for."""
from __future__ import annotations

import math
import re

import numpy as np

from . import definitions as D
from . import flow as F
from . import measures as M
from .model import CHANCE, DEF_EFFECTS, DEF_TABLE, ModelError, Network

_KINDS = {
    "odds": {"or", "aor", "odds ratio", "adjusted odds ratio", "adjusted or", "odds"},
    "risk": {"rr", "arr", "relative risk", "risk ratio", "adjusted rr", "adjusted relative risk", "pr", "prevalence ratio",
             "hr", "ahr", "hazard ratio", "adjusted hr", "adjusted hazard ratio", "irr", "rate ratio", "incidence rate ratio"},
    "chance": {"prevalence", "incidence", "probability", "chance", "risk", "proportion", "absolute risk", "cumulative incidence"},
    "sensitivity": {"sensitivity"},
    "specificity": {"specificity"},
}
_LIKE_RR = {"hr", "ahr", "hazard ratio", "adjusted hr", "adjusted hazard ratio", "irr", "rate ratio", "incidence rate ratio",
            "pr", "prevalence ratio"}


# How a number was worked out, which does not change what it is: "Pooled OR (random effects)" is an odds ratio. A word
# that is not here ("per 5 kg", "women-to-men", "range") may make it something else, so such a measure is left alone.
_HOW = {"adjusted", "unadjusted", "crude", "pooled", "summary", "weighted", "overall", "estimated", "random", "fixed", "effect",
        "effects", "random-effects", "fixed-effect", "fixed-effects", "model", "multivariable", "multivariate", "univariate",
        "univariable", "cox", "logistic", "conditional", "regression", "global", "regional", "proportion", "percent", "as",
        "printed", "reported", "self-reported", "age", "sex", "and", "age-adjusted", "age-standardised", "age-standardized",
        "world-standardised", "world-standardized", "comparative", "dersimonian-laird", "mantel-haenszel", "cross-sectional",
        "single", "study", "inverse", "variance", "umbrella", "review", "meta-analysis"}


def _plain(measure: str) -> str:
    """A measure without the words that only say how it was worked out, or say it twice, as in "Odds ratio (OR)"; as it
    stands when any other word is left."""
    m = " ".join(str(measure or "").lower().replace(".", "").split())
    known = {w: k for k, words in _KINDS.items() for w in words}
    if m in known:
        return m
    twice = [t.strip() for t in re.findall(r"\(([^()]*)\)", m) if t.strip() in known]
    rest = " ".join(re.sub(r"\(([^()]*)\)", lambda t: " " if t[1].strip() in known else t[0], m).split())
    inside = " ".join(re.findall(r"\(([^()]*)\)", rest))
    if any(w not in _HOW for w in re.split(r"[\s,;/%]+", inside) if w):
        return m
    rest = " ".join(re.sub(r"\([^()]*\)|%", " ", rest).split())
    while rest not in known and rest.split(" ")[0] in _HOW and " " in rest:
        rest = rest.split(" ", 1)[1]
    return rest if rest in known and all(known[t] == known[rest] for t in twice) else m


def kind_of(measure: str) -> str:
    """"odds", "risk", "chance", "sensitivity", "specificity" or "" for a measure the model cannot take as it is."""
    m = _plain(measure)
    return next((k for k, words in _KINDS.items() if m in words), "")


def like_rr(measure: str) -> bool:
    return _plain(measure) in _LIKE_RR


def share(source):
    """(value, low, high) of a study that reports a share, as chances between 0 and 1: "36%", 36 and, under a measure
    written in percent, 0.5 (which is then half a percent) are all read in percent."""
    v, lo, hi = source.number()
    if v is not None and (v > 1 or any("%" in str(t) for t in (source.value, source.ci_low, source.measure))):
        v, lo, hi = (None if x is None else x / 100.0 for x in (v, lo, hi))
    return v, lo, hi


def is_blank(net: Network, nid: str) -> bool:
    """Has nobody given this node numbers yet? (a table with the same chance everywhere, and nobody who says so)"""
    n = net.nodes[nid]
    return n.def_type == DEF_TABLE and n.basis in ("", "not known") and n.table is not None and not n.param_sources and \
        bool(np.all(np.abs(n.table - 1.0 / max(1, n.n)) < 1e-12))


def outcome(net: Network, child: str) -> int:
    """The state of a two-state child that a reported number is about: the one that means it is there."""
    return 1 if D.absent_state(net.nodes[child]) == 0 else 0


def starting_chance(net: Network, child: str) -> float | None:
    """The chance of the child's outcome when no parent is present, as the model has it now. None when nobody
    gave it yet."""
    c = net.nodes[child]
    yes = outcome(net, child)
    if is_blank(net, child):
        return None
    if c.def_type == DEF_EFFECTS and c.basis == "not known":
        return None
    if c.def_type == DEF_EFFECTS and c.effects and c.effects.get("baseline"):
        b = c.effects["baseline"]
        return float(b[yes]) / float(sum(b)) if sum(b) > 0 else None
    try:
        at = np.array([[D.absent_state(net.nodes[p]) for p in c.parents]], dtype=np.int64).reshape(1, len(c.parents))
        return float(D.cond_dist(net, c, at)[0][yes])
    except ModelError:
        return None


def present_state(net: Network, parent: str) -> int:
    p = net.nodes[parent]
    a = D.absent_state(p)
    return 0 if a != 0 else 1


def why_not(net: Network, parent: str, child: str) -> str:
    """Why a ratio cannot be used on this arrow; "" when it can."""
    p, c = net.nodes[parent], net.nodes[child]
    if c.kind != CHANCE or p.kind == "utility":
        return "Ratios only fit an arrow into a chance node."
    if c.n != 2:
        return (f"{c.name} has {c.n} states. A ratio belongs to one of them, so choose Risk factors on {c.name} and type "
                "it beside the right state.")
    return ""


def convert_ratio(ratio: float, base: float, to: str) -> float:
    """The same change of the chance `base`, written as an odds ratio ("odds") or a relative risk ("risk")."""
    if to == "odds":
        p1 = ratio * base
        if not 0 < p1 < 1:
            raise ModelError(f"A relative risk of {ratio:g} on a starting chance of {base * 100:.3g}% passes 100%.")
        return (p1 / (1 - p1)) / (base / (1 - base))
    return M.apply_or(base, ratio) / base


def shares_of(net: Network, nid: str) -> np.ndarray:
    """How common each state of a node is with nothing entered."""
    return np.asarray(net.engine().infer({}, targets={nid})[nid], dtype=float)


def chance_without(net: Network, parent: str, ratios: dict, scale: str, overall: float,
                   prior=None) -> float:
    """The chance without the parent, when `overall` is the chance in everybody: the one value that gives
    `overall` back once the model's own shares of the parent's states are counted in."""
    p = net.nodes[parent]
    absent = D.absent_state(p)
    prior = shares_of(net, parent) if prior is None else prior
    if np.isnan(np.asarray(prior, dtype=float)).any():
        raise ModelError(f"How common {p.name} is, is not known, so the chance without it cannot be worked out from the "
                         "chance in everybody. Give that rate first, or type the chance without it.")
    shares = [(float(prior[i]), (ratios.get(s.name) or (1.0,))[0] if i != absent else 1.0) for i, s in enumerate(p.states)]

    def total(p0):
        return sum(w * (M.apply_or(p0, r) if scale == "odds" else min(1.0, p0 * r)) for w, r in shares)
    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if total(mid) < overall else (lo, mid)
    return (lo + hi) / 2


def other_causes(net: Network, parent: str, child: str) -> list[str]:
    """The child's other parents that already make a difference to it."""
    return [q for q in net.nodes[child].parents if q != parent and F.matters(net, child, q)]


def offer(net: Network, parent: str, child: str) -> bool:
    """Is it worth asking for the arrow's numbers right after it was drawn? Not when they would replace work that is
    already there, or when a ratio does not fit."""
    if (parent, child) not in net.arcs or not net.arcs[(parent, child)].used or why_not(net, parent, child):
        return False
    c = net.nodes[child]
    if c.def_type not in (DEF_TABLE, DEF_EFFECTS) or c.later_of or net.nodes[parent].later_of or c.param_sources:
        return False
    if F.matters(net, child, parent) is not False:
        return False
    if c.def_type == DEF_TABLE and other_causes(net, parent, child):
        return (D.conversion_gap(net, c, DEF_EFFECTS) or 0.0) < 0.0005
    return True


def set_chances(net: Network, parent: str, child: str, chances: dict, base: float) -> list[str]:
    """Use plain chances on an arrow: the chance of the child's outcome for each state of the parent, and `base`
    without it. With other causes at work they go in as odds ratios, the same change on top of those causes."""
    why = why_not(net, parent, child)
    if why:
        raise ModelError(why)
    if (parent, child) not in net.arcs:
        raise ModelError("There is no arrow between them.")
    p, c = net.nodes[parent], net.nodes[child]
    absent = D.absent_state(p)
    given = {p.state_index(st): v for st, v in chances.items()}
    for v in list(given.values()) + [base]:
        if v is None or not math.isfinite(v) or not 0 <= v <= 1:
            raise ModelError("A chance must lie between 0% and 100%.")
    if other_causes(net, parent, child):
        if not all(0 < v < 1 for v in list(given.values()) + [base]):
            raise ModelError(f"{c.name} has other causes, so its chances here must lie between 0% and 100%.")
        odds = base / (1 - base)
        return set_ratio(net, parent, child, {p.states[i].name: (v / (1 - v) / odds, None, None) for i, v in given.items()},
                         "odds", base)
    said = []
    if not net.arcs[(parent, child)].used:
        net.set_arc_used(parent, child, True)
        said.append("The arrow was for reference only and now counts in the calculation.")
    cards = net.parent_cards(c)
    t = np.zeros(tuple(cards) + (2,))
    yes = outcome(net, child)
    j = c.parents.index(parent)
    for i in range(p.n):
        v = base if i == absent else given.get(i, base)
        at = [slice(None)] * len(cards)
        at[j] = i
        t[tuple(at) + (yes,)], t[tuple(at) + (1 - yes,)] = v, 1.0 - v
    net.set_def_type(child, DEF_TABLE)
    net.set_table(child, t)
    c.table_lo = c.table_hi = None
    c.param_sources = {}
    net.touch_structure()
    c.invalidate()
    return said


def set_ratio(net: Network, parent: str, child: str, ratios: dict, scale: str, base: float | None = None,
              overall: bool = False) -> list[str]:
    """Use ratios on an arrow. `ratios` = {parent state: (value, low or None, high or None)}, `scale` "odds" or "risk",
    `base` = the chance of the child's outcome without its risk factors (None keeps the one it has). With
    `overall` that chance is the one in everybody, and the chance without the parent is worked out from it.
    -> sentences about anything that was adjusted. Raises ModelError before anything is changed."""
    why = why_not(net, parent, child)
    if why:
        raise ModelError(why)
    p, c = net.nodes[parent], net.nodes[child]
    arc = net.arcs.get((parent, child))
    if arc is None:
        raise ModelError("There is no arrow between them.")
    for st, (v, lo, hi) in ratios.items():
        p.state_index(st)
        if v is None or not math.isfinite(v) or v <= 0:
            raise ModelError("A ratio must be a number above zero.")
    if base is None:
        base = starting_chance(net, child)
        if base is None:
            raise ModelError(f"How common is {c.name} without {p.name}? That number is needed first.")
    if not 0 < base < 1:
        raise ModelError("The starting chance must lie between 0% and 100%.")
    said = []
    others = [q for q in c.parents if q != parent]
    active = [q for q in others if F.matters(net, child, q)]
    if overall:
        if active:
            raise ModelError(f"{c.name} has other risk factors, so give its chance without any of them.")
        base = chance_without(net, parent, ratios, scale, base)
    chance = base
    if scale == "risk" and base * max([v[0] for v in ratios.values()] + [1.0]) > 1 + 1e-12:
        raise ModelError(f"A relative risk of {max(v[0] for v in ratios.values()):g} on a starting chance of "
                         f"{base * 100:.3g}% passes 100%. Check the starting chance.")
    if outcome(net, child) == 1:
        # The app keeps ratios for the first state, here the one that means "no": the same change, turned around.
        if scale == "risk":
            ratios = {st: tuple(None if v is None or not 0 < v * base < 1 else convert_ratio(v, base, "odds") for v in vals)
                      for st, vals in ratios.items()}
            if any(v[0] is None for v in ratios.values()):
                raise ModelError(f"This would make {c.name} certain. Type it in its table instead.")
            scale = "odds"
        ratios = {st: (1 / v, 1 / hi if hi else None, 1 / lo if lo else None) for st, (v, lo, hi) in ratios.items()}
        base = 1.0 - base
        said.append(f"{c.name} lists “{c.states[0].name}” first, so its ratios are shown for that state, turned around.")
    use = scale
    if c.def_type == DEF_EFFECTS and c.effects and active and c.effects.get("scale", "odds") != scale:
        use = c.effects.get("scale", "odds")
        new = {}
        for st, vals in ratios.items():
            new[st] = tuple(None if v is None or v <= 0 else convert_ratio(v, base, use) for v in vals)
        a, b = (("odds ratios", "OR") if use == "odds" else ("relative risks", "RR"))
        said.append(f"The other arrows into {c.name} use {a}, so this one goes in as "
                    + ", ".join(f"{b} {v[0]:.3g}" for v in new.values()) + f", the same change at a chance of {chance * 100:.3g}%.")
        ratios = new
    # ---- nothing can go wrong from here on
    if not arc.used:
        net.set_arc_used(parent, child, True)
        said.append("The arrow was for reference only and now counts in the calculation.")
    if c.def_type != DEF_EFFECTS:
        gap = D.conversion_gap(net, c, DEF_EFFECTS) if active else 0.0
        was = F.how_filled(c)
        if active:
            net.set_def_type(child, DEF_EFFECTS)
            if gap and gap > 0.005:
                said.append(f"{c.name} changed from {was} to Risk factors; its other numbers moved by up to "
                            f"{gap * 100:.1f} points.")
        else:
            c.def_type = DEF_EFFECTS
            c.effects = D.default_effects(net, c, use)
            c.table_lo = c.table_hi = None
            c.param_sources = {}
    e = c.effects
    if not active:
        e["scale"] = use
    now = starting_chance(net, child)
    if now is None or abs(now - chance) > 1e-15:
        e["baseline"] = [float(base), 1.0 - float(base)]
        e.pop("baseline_ci", None)
        c.basis = c.basis_from = c.basis_note = ""
    arc.basis = arc.basis_from = ""
    arc.overlap = {}
    e.setdefault("ref", {})[parent] = p.states[D.absent_state(p)].name
    fs = e.setdefault("factors", {}).setdefault(parent, {})
    for st, (v, lo, hi) in ratios.items():
        f = {"v": [float(v)]}
        if lo is not None and hi is not None and 0 < lo < hi and lo <= v <= hi:
            f["lo"], f["hi"] = [float(lo)], [float(hi)]
        fs[st] = f
    fs.pop(e["ref"][parent], None)
    net.touch_structure()
    c.invalidate()
    return said


def set_chance(net: Network, nid: str, value: float, lo=None, hi=None) -> list[str]:
    """Use a prevalence: the chance of the node's outcome (without its risk factors, when it has parents)."""
    n = net.nodes[nid]
    if n.kind != CHANCE or n.n != 2:
        raise ModelError(f"{n.name} needs exactly two states for this. Type the number in its table instead.")
    if not 0 <= value <= 1:
        raise ModelError("A chance must lie between 0% and 100%.")
    ok = lo is not None and hi is not None and 0 <= lo <= value <= hi <= 1 and lo < hi
    if outcome(net, nid) == 1:
        value, lo, hi = 1.0 - value, (1.0 - hi if ok else None), (1.0 - lo if ok else None)
    if n.parents:
        if n.def_type != DEF_EFFECTS:
            if any(F.matters(net, nid, q) for q in n.parents):
                raise ModelError(f"{n.name} has a table that depends on its parents, so a single chance has no place in it. "
                                 "Type it in the row it belongs to.")
            scale = "odds"
            n.def_type, n.effects = DEF_EFFECTS, D.default_effects(net, n, scale)
        n.effects["baseline"] = [float(value), 1.0 - float(value)]
        n.effects.pop("baseline_ci", None)
        if ok:
            n.effects["baseline_ci"] = [float(lo), float(hi)]
        said = [f"It is the chance of {n.name} when none of its risk factors is present."]
    else:
        net.set_table(nid, [value, 1.0 - value])
        n.table_lo = n.table_hi = None
        if ok:
            n.table_lo, n.table_hi = np.array([lo, 1 - hi]), np.array([hi, 1 - lo])
        said = []
    n.basis = n.basis_from = n.basis_note = ""
    n.param_sources = {}
    net.touch_structure()
    n.invalidate()
    return said


def set_accuracy(net: Network, parent: str, child: str, kind: str, value: float, lo=None, hi=None) -> list[str]:
    """Use a sensitivity or specificity on an arrow from a condition to a test for it."""
    p, c = net.nodes[parent], net.nodes[child]
    if p.n != 2 or c.n != 2 or c.kind != CHANCE or c.parents != [parent]:
        raise ModelError(f"This needs an arrow from a yes/no condition to a yes/no test that has no other parent. "
                         f"Type the number in the table of {c.name} instead.")
    if not 0 <= value <= 1:
        raise ModelError("A sensitivity or specificity must lie between 0% and 100%.")
    t = np.array(D.full_cpt(net, c))
    row = present_state(net, parent) if kind == "sensitivity" else D.absent_state(p)
    pos = value if kind == "sensitivity" else 1.0 - value
    neg = D.absent_state(c)
    t[row, neg], t[row, 1 - neg] = 1.0 - pos, pos
    was_blank = is_blank(net, child)
    los, his = c.table_lo, c.table_hi
    was = c.basis
    net.set_table(child, t)
    c.basis = was if was == "not known" and bool(np.any(np.all(np.abs(t - 0.5) < 1e-12, axis=1))) else ""
    shape = t.shape
    los = np.full(shape, np.nan) if los is None or los.shape != shape else los
    his = np.full(shape, np.nan) if his is None or his.shape != shape else his
    los[row], his[row] = np.nan, np.nan
    if lo is not None and hi is not None and 0 <= lo <= value <= hi <= 1 and lo < hi:
        a, b = (lo, hi) if kind == "sensitivity" else (1 - hi, 1 - lo)
        los[row, 1 - neg], his[row, 1 - neg] = a, b
        los[row, neg], his[row, neg] = 1 - b, 1 - a
    c.table_lo, c.table_hi = los, his
    for j in range(2):
        c.param_sources.pop(f"{row}:{j}", None)
    net.touch_structure()
    c.invalidate()
    other = "specificity" if kind == "sensitivity" else "sensitivity"
    return [f"The {other} is still 50%, because nobody gave it yet."] if was_blank else []


def use_study(net: Network, where, source, base: float | None = None, overall: bool = False, state: str | None = None) -> list[str]:
    """Put the number of a study into the calculation and mark the study as the one used.
    `where` = ("arc", parent, child) or ("node", id); `state` = the parent's state the ratio is about."""
    kind = kind_of(source.measure)
    v, lo, hi = source.number()
    if v is None:
        raise ModelError("This study has no plain number in Value.")
    holder = net.arcs[tuple(where[1:])] if where[0] == "arc" else net.nodes[where[1]] if where[0] == "node" else None
    if holder is None:
        raise ModelError("This study is not filed on a node or an arrow.")

    if kind in ("chance", "sensitivity", "specificity"):
        v, lo, hi = share(source)
    if where[0] == "arc" and kind in ("odds", "risk"):
        st = state or net.nodes[where[1]].states[present_state(net, where[1])].name
        said = set_ratio(net, where[1], where[2], {st: (v, lo, hi)}, kind, base, overall)
        if like_rr(source.measure):
            said.append(f"{source.measure} is worked with as a relative risk.")
    elif where[0] == "arc" and kind in ("sensitivity", "specificity"):
        said = set_accuracy(net, where[1], where[2], kind, v, lo, hi)
    elif where[0] == "node" and kind == "chance":
        said = set_chance(net, where[1], v, lo, hi)
    elif kind == "chance":
        raise ModelError("A prevalence belongs to a node, not to an arrow. File this study on the node.")
    elif kind:
        raise ModelError(f"{source.measure} says how two things relate. File this study on the arrow between them.")
    else:
        raise ModelError(f"The model has no place for “{source.measure or 'a number without a measure'}” as it is. It takes odds "
                         "ratios, relative risks, hazard ratios, prevalences, sensitivity and specificity.")
    for s in holder.sources:
        if kind_of(s.measure) == kind or {kind, kind_of(s.measure)} == {"odds", "risk"}:
            s.used = False
    source.used = True
    source.why = ""
    if where[0] == "arc":
        holder.basis, holder.basis_from = "reported", source.uid
    else:
        holder.basis, holder.basis_from, holder.basis_note = "reported", source.uid, source.population
    return said
