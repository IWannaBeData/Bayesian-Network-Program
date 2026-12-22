"""Numbers that change with the situation: "this odds ratio counts only in people with X", "with both, use 3.4 instead".

A ratio belongs to an arrow and is the same whatever the other causes are. Papers often say otherwise: the ratio was
measured only in one group, it differs between groups, or it was reported for a combination. Such a number is kept as a
rule on the child (`Node.effects["rules"]`, described in definitions.py); the calculation there picks the right one for
every combination. This file adds and removes rules, puts them into words, and says which one is at work now."""
from __future__ import annotations

import copy
import itertools
import math

import numpy as np

from . import definitions as D
from . import linknumbers as K
from .model import CHANCE, DEF_EFFECTS, ModelError, Network

ONLY, INSTEAD, TOGETHER, EITHER, TIMES = "only", "instead", "together", "either", "times"
KINDS = (ONLY, INSTEAD, TOGETHER, EITHER, TIMES)
MANY = 4096                     # combinations looked through to say which number is at work


# ------------------------------------------------------------------ when nodes and states change

def _all(effects) -> list[dict]:
    return [r for r in (effects or {}).get("rules") or [] if isinstance(r, dict)]


def tidy(effects):
    """Rules as a file may hold them -> as the program keeps them. A single state or parent may be written without a list."""
    if not isinstance(effects, dict) or "rules" not in effects:
        return effects
    out = []
    for r in effects["rules"] if isinstance(effects["rules"], list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("when"), dict):
            continue
        r = dict(r)
        r["when"] = {str(p): [str(s) for s in (v if isinstance(v, (list, tuple)) else [v])] for p, v in r["when"].items()}
        of = r.get("of") or []
        r["of"] = [str(p) for p in (of if isinstance(of, (list, tuple)) else [of])]
        for k in ("v", "lo", "hi"):
            if r.get(k) is None:
                r.pop(k, None)
            elif not isinstance(r[k], (list, tuple)):
                r[k] = [r[k]]
        out.append(r)
    if out:
        effects["rules"] = out
    else:
        effects.pop("rules", None)
    return effects


def rename_node(effects, mapping: dict):
    for r in _all(effects):
        r["when"] = {mapping.get(p, p): v for p, v in (r.get("when") or {}).items()}
        r["of"] = [mapping.get(p, p) for p in r.get("of") or []]


def rename_states(effects, pid: str, names: dict):
    for r in _all(effects):
        if pid in (r.get("when") or {}):
            r["when"][pid] = [names.get(s, s) for s in r["when"][pid]]


def drop_node(effects, pid: str):
    """An arrow goes away: what was said about it, or depended on it, has no meaning any more."""
    if _all(effects):
        effects["rules"] = [r for r in _all(effects) if pid not in (r.get("when") or {}) and pid not in (r.get("of") or [])]
        if not effects["rules"]:
            effects.pop("rules")


def drop_state(effects, pid: str, state: str):
    if not _all(effects):
        return
    keep = []
    for r in _all(effects):
        if state in (r.get("when") or {}).get(pid, []):
            r["when"][pid] = [s for s in r["when"][pid] if s != state]
            if not r["when"][pid]:
                continue
        keep.append(r)
    effects["rules"] = keep
    if not keep:
        effects.pop("rules")


# ------------------------------------------------------------------ in words

def no_effect(r: dict) -> bool:
    return not r.get("times") and len(r.get("of") or []) == 1 and all(abs(float(x) - 1.0) < 1e-12 for x in np.atleast_1d(r.get("v", np.nan)))


def kind_of(r: dict) -> str:
    """Which of the forms a rule has ("only" is an arrow without effect elsewhere)."""
    if r.get("times"):
        return TIMES
    if len(r.get("of") or []) > 1:
        return EITHER if r.get("any") else TOGETHER
    return ONLY if no_effect(r) else INSTEAD


def ratios(net: Network, n, r: dict) -> list[tuple]:
    """[(value, low, high)] of a rule about the outcome being there, one for each state but the last."""
    turn = n.n == 2 and K.outcome(net, n.id) == 1 and (n.effects or {}).get("scale", "odds") == "odds"
    out = []
    v = D.rule_ratio(n, r)
    for i, x in enumerate(v if v is not None else []):
        lo, hi = (None if r.get(k) is None else float(np.resize(np.array(r[k], dtype=float), len(v))[i]) for k in ("lo", "hi"))
        x = float(x)
        out.append((1 / x, 1 / hi if hi else None, 1 / lo if lo else None) if turn and x else (x, lo, hi))
    return out


def value_text(net, n, r) -> str:
    word = "OR" if (n.effects or {}).get("scale", "odds") == "odds" else "RR"
    vals = " / ".join(f"{v[0]:.3g}" for v in ratios(net, n, r))
    return f"× {vals}" if r.get("times") else f"{word} {vals}"


def _cond(net, p: str, states) -> str:
    q = net.nodes[p]
    said = [q.states[q.state_index(s)].label or s if s in q.state_names else s for s in states]
    return f"{q.name} is {' or '.join(said)}"


def _plain(net, p: str, states) -> str:
    """"Smoking" when the rule is about it being there, else "Smoking: former"."""
    q = net.nodes[p]
    if q.n == 2 and list(states) == [q.states[K.present_state(net, p)].name]:
        return q.name
    return f"{q.name}: {' or '.join(states)}"


def words(net: Network, n, r: dict, parent: str = "") -> str:
    """The rule as a line on the page of the arrow parent -> n. Without `parent`, it also says which arrow it is about."""
    of = [p for p in r.get("of") or [] if p in net.nodes]
    when = {p: s for p, s in (r.get("when") or {}).items() if p in net.nodes}
    if len(of) > 1:
        named = f" {'and/or' if r.get('any') else 'and'} ".join(_plain(net, p, when.get(p, [])) for p in of)
        text = f"{value_text(net, n, r)} for {named}" + ("" if r.get("any") else " together")
        rest = {p: s for p, s in when.items() if p not in of}
    else:
        text = "no effect" if no_effect(r) else value_text(net, n, r)
        if of and of[0] != parent:
            text = f"{net.nodes[of[0]].name}: {text}"
        one = of[0] if of else ""
        rest = {p: s for p, s in when.items() if p != one or net.nodes[p].n > 2}
    if rest:
        text += " when " + (" or " if r.get("any") else " and ").join(_cond(net, p, s) for p, s in rest.items())
    return text[:1].upper() + text[1:]


def short(net: Network, n, r: dict) -> str:
    return words(net, n, r)


# ------------------------------------------------------------------ which number is at work

def of_arrow(net: Network, parent: str, child: str) -> list[tuple[int, dict]]:
    """(place in the list, rule) of every rule that changes what the arrow parent -> child does."""
    c = net.nodes[child]
    return [(i, r) for i, r in enumerate((c.effects or {}).get("rules") or []) if isinstance(r, dict) and parent in (r.get("of") or [])] \
        if c.def_type == DEF_EFFECTS else []


def decides(net: Network, parent: str, child: str) -> list[tuple[int, dict]]:
    """The rules that ask what state `parent` is in, although the number is another arrow's."""
    c = net.nodes[child]
    return [(i, r) for i, r in enumerate((c.effects or {}).get("rules") or [])
            if isinstance(r, dict) and parent in (r.get("when") or {}) and parent not in (r.get("of") or [])] \
        if c.def_type == DEF_EFFECTS else []


def known_states(net: Network, evidence: dict | None = None, marginal=None) -> dict:
    """{node id: its state} for everything that is settled: findings, causes that count as absent, and, with `marginal`
    (id -> chances), whatever follows from them with certainty."""
    from .gaps import assumed
    ev = net.evidence if evidence is None else evidence
    out = {}
    for nid, e in {**assumed(net, ev), **ev}.items():
        n = net.nodes.get(nid)
        if n is not None and e.get("kind", "hard") != "soft" and e.get("state") in n.state_names:
            out[nid] = e["state"]
    if marginal is not None:
        for n in net.nodes.values():
            if n.def_type != DEF_EFFECTS or not D.rules_of(n):
                continue
            for p in {p for r in D.rules_of(n) for p in r.get("when") or {}} - set(out):
                m = marginal(p) if p in net.nodes else None
                if m is not None and len(m) == net.nodes[p].n and np.nanmax(m, initial=0.0) >= 1 - 1e-9:
                    out[p] = net.nodes[p].states[int(np.nanargmax(m))].name
    return out


def at_work(net: Network, parent: str, child: str, known: dict) -> tuple[str, list[int]]:
    """What the arrow does as things stand, for somebody who has the parent:
    ("own", [])   its own number        ("rule", [i, …])  these rules, by their place in the list
    ("open", [])  that depends on something that is not known yet."""
    c = net.nodes[child]
    mine = {i for i, _r in of_arrow(net, parent, child)}
    good = [r for r in D.rules_of(c) if not D.rule_problem(net, c, r)]
    if not mine or not good:
        return "own", []
    p = net.nodes[parent]
    level = p.state_index(known[parent]) if parent in known else None
    if level is None or level == D.effects_ref_index(net, c, parent):
        level = K.present_state(net, parent)
    asked = {q for r in good for q in r["when"]} - {parent}
    choices = []
    for q in c.parents:
        node = net.nodes[q]
        choices.append([level] if q == parent else [node.state_index(known[q])] if q in known else
                       list(range(node.n)) if q in asked else [D.effects_ref_index(net, c, q)])
    if math.prod(len(x) for x in choices) > MANY:
        return "open", []
    cfg = np.array(list(itertools.product(*choices)), dtype=np.int64)
    used = np.stack([hit for i, hit in D.rule_use(net, c, cfg) if i in mine] or [np.zeros(len(cfg), dtype=bool)], axis=1)
    if np.any(used != used[0]):
        return "open", []
    on = [i for i, hit in D.rule_use(net, c, cfg[:1]) if i in mine and hit[0]]
    return ("rule", on) if on else ("own", [])


# ------------------------------------------------------------------ adding and removing

def elsewhere(net: Network, p: str, states) -> list[str]:
    """All the other states of a node: "only with X" means no effect in these."""
    return [s for s in net.nodes[p].state_names if s not in states]


def make(net: Network, kind: str, parent: str, child: str, when: dict, value: float | None = None, lo=None, hi=None,
         level: str | None = None, source: str = "", note: str = "") -> dict:
    """A rule as the program keeps it, from what somebody says about the arrow parent -> child. `when` = {node: [states]}
    besides the parent itself; `value` = the ratio about the outcome being there, on the scale the child works with."""
    if kind not in KINDS:
        raise ModelError(f"There is no such kind of rule: {kind}.")
    if not when:
        raise ModelError("Say which node it depends on.")
    c, p = net.nodes[child], net.nodes[parent]
    for q, states in when.items():
        if q not in net.nodes or q in (parent, child):
            raise ModelError("It must depend on another node.")
        if net.nodes[q].kind == "utility" or not states or any(s not in net.nodes[q].state_names for s in states):
            raise ModelError(f"Choose a state of {net.nodes[q].name}.")
        if len(states) >= net.nodes[q].n:
            raise ModelError(f"That holds for every state of {net.nodes[q].name}, so it depends on nothing.")
    mine = [level] if level else [s for i, s in enumerate(p.state_names) if i != D.effects_ref_index(net, c, parent)] \
        if kind in (ONLY, INSTEAD, TIMES) else [p.states[K.present_state(net, parent)].name]
    if kind == ONLY:
        if len(when) > 1:
            raise ModelError("“Only when” takes one condition. Add a second one for another node.")
        value, lo, hi = 1.0, None, None
        when = {q: elsewhere(net, q, s) for q, s in when.items()}
    if value is None or not math.isfinite(value) or value <= 0:
        raise ModelError("A ratio must be a number above zero.")
    if K.outcome(net, child) == 1 and c.n == 2 and kind != ONLY:
        if (c.effects or {}).get("scale", "odds") == "risk":
            raise ModelError(f"The relative risks of {c.name} are about “{c.states[0].name}”, so this number does not fit there.")
        value, lo, hi = 1 / value, 1 / hi if hi else None, 1 / lo if lo else None
    others = []
    if kind in (TOGETHER, EITHER):      # a node in the state everything is compared with only says who it is about
        others = [q for q, s in when.items() if kind == EITHER or q not in c.parents
                  or net.nodes[q].states[D.effects_ref_index(net, c, q)].name not in s]
        if not others:
            raise ModelError("Nothing else is present in that combination. Choose “Another number when” for this.")
    r = {"when": {parent: mine, **{q: list(s) for q, s in when.items()}},
         "of": [parent, *others], "v": [float(value)] * max(1, c.n - 1)}
    if lo is not None and hi is not None and 0 < lo <= value <= hi and lo < hi:
        r["lo"], r["hi"] = [float(lo)] * max(1, c.n - 1), [float(hi)] * max(1, c.n - 1)
    if kind == EITHER:
        r["any"] = True
    if kind == TIMES:
        r["times"] = True
    if source:
        r["source"] = source
    if note:
        r["note"] = note
    return r


def _ready(net: Network, child: str, scale: str):
    """The child must work with ratios. One that has no numbers yet, or whose table says the same, is changed to that."""
    c = net.nodes[child]
    if c.kind != CHANCE:
        raise ModelError("This only fits an arrow into a chance node.")
    if c.def_type == DEF_EFFECTS:
        if not c.effects:
            c.effects = D.default_effects(net, c, scale)
        return
    gap = D.conversion_gap(net, c, DEF_EFFECTS)
    if gap is None or gap > 0.0005:
        raise ModelError(f"{c.name} is filled in as {'an equation' if c.def_type == 'expression' else 'a table'}, which already can hold a "
                         "different number for every combination. Type it there.")
    net.set_def_type(child, DEF_EFFECTS)


def add(net: Network, child: str, rule: dict, at: int | None = None) -> list[str]:
    """Put a rule into the calculation, or in the place of rule `at`. Arrows it needs are drawn. -> what else changed.
    Raises ModelError, with nothing changed, when it cannot be used."""
    said = _add(net.copy(), child, copy.deepcopy(rule), at)
    _add(net, child, copy.deepcopy(rule), at)
    return said


def _add(net, child, rule, at):
    said = []
    for q in rule["when"]:
        a = net.arcs.get((q, child))
        if a is not None and a.used:
            continue
        if a is None:
            net.add_arc(q, child)
        else:
            net.set_arc_used(q, child, True)
        said.append(f"The arrow {net.nodes[q].name} → {net.nodes[child].name} now counts in the calculation, because a number depends on it.")
    _ready(net, child, "odds")
    c = net.nodes[child]
    why = D.rule_problem(net, c, rule)
    if why:
        raise ModelError(f"This cannot be used: {why}.")
    rules = list(c.effects.get("rules") or [])
    at = at if at is not None and 0 <= at < len(rules) else None
    if at is None:
        rules.append(rule)
    else:
        rules[at] = rule
    clash = set(D.rule_clashes(net, c))
    c.effects["rules"] = rules
    c.invalidate()
    if any(i != at and r.get("when") == rule["when"] and r.get("of") == rule["of"] and bool(r.get("any")) == bool(rule.get("any"))
           and bool(r.get("times")) == bool(rule.get("times")) for i, r in enumerate(rules[:-1] if at is None else rules)):
        raise ModelError("There already is another number for this combination. Change or remove that one first.")
    said += [t for t in D.rule_clashes(net, c) if t not in clash]
    if c.n == 2 and c.effects.get("scale") == "risk":
        base = float(D._effects_base(net, c)[0])
        if not rule.get("times") and base * float(rule["v"][0]) > 1 + 1e-12:
            raise ModelError(f"A relative risk of {rule['v'][0]:g} on a starting chance of {base * 100:.3g}% passes 100%.")
    net.touch_structure()
    return said


def remove(net: Network, child: str, at: int):
    c = net.nodes[child]
    rules = list(c.effects.get("rules") or [])
    del rules[at]
    if rules:
        c.effects["rules"] = rules
    else:
        c.effects.pop("rules", None)
    c.invalidate()
    net.touch_structure()


def source_of(net: Network, child: str, r: dict):
    """The paper a rule comes from: one on an arrow into the child, or on the child itself."""
    uid = r.get("source")
    if not uid:
        return None
    for h in [net.arcs.get((p, child)) for p in net.nodes[child].parents] + [net.nodes[child]]:
        s = h.source_by_uid(uid) if h is not None else None
        if s is not None:
            return s
    return None


def combinations(net: Network, child: str, r: dict) -> list[tuple[str, float, bool]]:
    """What the rule does, as chances of the child's outcome with no other cause present:
    [(the situation, the chance, does this rule hold there)], from everything present to nothing."""
    c = net.nodes[child]
    asked = [p for p in c.parents if p in r["when"]]
    ref = [D.effects_ref_index(net, c, p) for p in c.parents]
    axes = [[i for i in range(net.nodes[p].n) if i != ref[c.parents.index(p)]] + [ref[c.parents.index(p)]] for p in asked]
    if math.prod(len(a) for a in axes) > 12:
        axes = [[K.present_state(net, p), ref[c.parents.index(p)]] for p in asked]
    out = []
    for combo in itertools.product(*axes):
        row = list(ref)
        for p, i in zip(asked, combo):
            row[c.parents.index(p)] = i
        cfg = np.array([row], dtype=np.int64)
        chance = float(D.cond_dist(net, c, cfg)[0][K.outcome(net, child) if c.n == 2 else 0])
        text = ", ".join(f"{net.nodes[p].name}: {net.nodes[p].states[i].label or net.nodes[p].states[i].name}" for p, i in zip(asked, combo))
        out.append((text, chance, bool(D.rule_hits(net, c, r, cfg)[0])))
    return out


def on_scale(net: Network, child: str, kind: str, vals, times: bool = False) -> tuple:
    """(value, low, high) of a ratio of `kind` ("odds" or "risk"), written the way the child works: the same change of its
    starting chance. An interaction term cannot be rewritten."""
    c = net.nodes[child]
    use = (c.effects or {}).get("scale", "odds") if c.def_type == DEF_EFFECTS else "odds"
    if kind == use:
        return tuple(vals)
    if times:
        raise ModelError(f"{c.name} works with {'odds ratios' if use == 'odds' else 'relative risks'}, and a number to multiply with cannot be "
                         "turned into the other kind.")
    base = K.starting_chance(net, child)
    if base is None or not 0 < base < 1:
        raise ModelError(f"How common is {c.name} without any of its causes? That number is needed first.")
    return tuple(None if v is None else K.convert_ratio(v, base, use) for v in vals)
