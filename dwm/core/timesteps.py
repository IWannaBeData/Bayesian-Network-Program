"""Time steps: a network drawn once as "now and later", repeated over as many steps as wanted.

How a network says what changes over time:

* An ordinary node has one value for the whole run (a fixed trait).
* A node with `time == "each"` has a value at every step. So has any node with such a node as a parent.
* A node with `later_of == X` is the **next-step copy** of X. Its definition says how X at one step comes from
  the step before: an arrow into it from an ordinary changing node is a carry-over arrow (the value one step
  earlier); an arrow into it from another next-step copy is the value at the same step. X's own definition is
  its start (step 0).

`unroll` writes this out as a plain network with one copy of every changing node per step, which the
ordinary engine (or any other program, after export) can calculate."""
from __future__ import annotations

import math
import re

from .model import CHANCE, ModelError, Network

UNITS = ["", "seconds", "minutes", "hours", "days", "weeks", "months", "years"]
MAX_STEPS = 500


def time_settings(net: Network) -> dict:
    """{"steps": how many steps (0 = time is off), "step": length of one, "unit": its unit, "findings": [...]}"""
    t = net.settings.get("time")
    t = dict(t) if isinstance(t, dict) else {}
    try:
        steps = int(t.get("steps", 0) or 0)
    except (TypeError, ValueError):
        steps = 0
    try:
        step = float(t.get("step", 1) or 1)
    except (TypeError, ValueError):
        step = 1.0
    if not math.isfinite(step) or step <= 0:
        step = 1.0
    return {"steps": max(0, min(MAX_STEPS, steps)), "step": step, "unit": str(t.get("unit", "") or ""),
            "findings": [dict(f) for f in t.get("findings", []) if isinstance(f, dict)]}


def set_time_settings(net: Network, steps=None, step=None, unit=None, findings=None):
    t = time_settings(net)
    if steps is not None:
        t["steps"] = max(0, min(MAX_STEPS, int(steps)))
    if step is not None:
        if not (float(step) > 0):
            raise ModelError("The length of a step must be above zero")
        t["step"] = float(step)
    if unit is not None:
        t["unit"] = str(unit).strip()
    if findings is not None:
        t["findings"] = [dict(f) for f in findings]
    if not t["steps"] and not t["findings"] and t["step"] == 1.0 and not t["unit"]:
        net.settings.pop("time", None)
    else:
        net.settings["time"] = t
    net.touch_structure()


def copy_id(node_id: str, step: int) -> str:
    return f"{node_id}__t{int(step)}"


def twins(net: Network) -> dict[str, str]:
    """{node id: id of its next-step copy}."""
    out = {}
    for n in net.nodes.values():
        if n.later_of and n.later_of in net.nodes and n.later_of not in out:
            out[n.later_of] = n.id
    return out


def changing(net: Network) -> set[str]:
    """The nodes that have a value at every step (next-step copies are not in the set: they are the rule
    for their node, not nodes of their own)."""
    tw = twins(net)
    later = set(tw.values())
    out = {n.id for n in net.nodes.values() if n.id not in later and (n.time == "each" or n.id in tw)}
    grew = True
    order = [n for n in net.nodes.values() if n.id not in later]
    while grew:                                 # a node that depends on something changing changes too
        grew = False
        for n in order:
            if n.id not in out and any(p in out for p in n.parents):
                out.add(n.id)
                grew = True
    return out


def uses_time(net: Network) -> bool:
    return time_settings(net)["steps"] > 0 or any(n.later_of or n.time for n in net.nodes.values())


def problems(net: Network) -> list[tuple[str, str]]:
    """[(node id, what is wrong)] for everything that keeps the time steps from being written out."""
    out = []
    tw = twins(net)
    later = set(tw.values())
    seen = {}
    for n in net.nodes.values():
        if not n.later_of:
            continue
        if n.later_of not in net.nodes:
            continue
        x = net.nodes[n.later_of]
        if x.later_of:
            out.append((n.id, f"{n.name} is the next-step copy of {x.name}, which is a next-step copy itself. "
                              "A copy must belong to an ordinary node."))
        if n.later_of in seen:
            out.append((n.id, f"{x.name} has two next-step copies ({net.nodes[seen[n.later_of]].name} and {n.name}). Keep one."))
        seen.setdefault(n.later_of, n.id)
        if n.kind != x.kind or n.state_names != x.state_names:
            out.append((n.id, f"{n.name} must have the same states as {x.name}, in the same order, because it is "
                              "the same thing one step later."))
    for n in net.nodes.values():
        if n.id in later:
            continue
        bad = [p for p in n.parents if p in later]
        if bad:
            out.append((n.id, f"{n.name} has an arrow from the next-step copy {net.nodes[bad[0]].name}. An arrow out of a "
                              "next-step copy can only go to another next-step copy."))
    return out


def _remap(d: dict, new_id: str, mapping: dict) -> dict:
    """A node's plain data with its id and its parents' ids replaced."""
    d = dict(d)
    d["id"] = new_id
    d["parents"] = [mapping.get(p, p) for p in d.get("parents", [])]
    for key in ("noisy", "effects"):
        part = d.get(key)
        if part:
            part = dict(part)
            for sub in ("strengths", "ci", "factors", "ref"):
                if isinstance(part.get(sub), dict):
                    part[sub] = {mapping.get(k, k): v for k, v in part[sub].items()}
            d[key] = part
    if mapping:
        pat = re.compile(r"\b(" + "|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True)) + r")\b")
        if d.get("expression"):
            d["expression"] = pat.sub(lambda m: mapping[m.group(1)], d["expression"])
        if d.get("param_sources"):
            d["param_sources"] = {pat.sub(lambda m: mapping[m.group(1)], k): v for k, v in d["param_sources"].items()}
    d.pop("later_of", None)
    d.pop("time", None)
    return d


def step_label(net: Network, step: int) -> str:
    """"step 3" or "3 weeks" (step number times the step length, in the network's unit)."""
    t = time_settings(net)
    if not t["unit"]:
        return f"step {step}"
    v = step * t["step"]
    text = f"{v:.6g}"
    return f"{text} {t['unit']}"


def unroll(net: Network, steps: int | None = None, light: bool = False):
    """-> (plain network, index) where index[(node id, step)] is the id of that node's copy at that step.

    A fixed node has one entry per step, all pointing at the same node. `light` leaves out sources, notes and
    pictures (enough for calculating; the full copy is for saving or exporting)."""
    bad = problems(net)
    if bad:
        raise ModelError(bad[0][1])
    t = time_settings(net)
    steps = t["steps"] if steps is None else int(steps)
    steps = max(1, min(MAX_STEPS, steps))
    tw = twins(net)
    later = set(tw.values())
    ch = changing(net)
    width = 0.0
    xs = [n.x for n in net.nodes.values()]
    if xs:
        width = (max(xs) - min(xs)) + 260.0
    nodes, arcs, index = [], [], {}
    info_keys = ("sources", "attachments", "notes", "description", "custom", "param_sources")

    def data(n):
        d = n.to_dict()
        if light:
            for k in info_keys:
                d.pop(k, None)
        return d

    def arc_data(p_old, c_old, p_new, c_new):
        a = net.arcs.get((p_old, c_old))
        d = a.to_dict() if a is not None else {}
        if light:
            for k in info_keys:
                d.pop(k, None)
        d["parent"], d["child"] = p_new, c_new
        d.pop("used", None)
        return d

    for n in net.nodes.values():                # fixed nodes: one copy for the whole run
        if n.id in later or n.id in ch:
            continue
        d = data(n)
        d.pop("time", None)
        nodes.append(d)
        for p in n.parents:
            arcs.append(arc_data(p, n.id, p, n.id))
        for s in range(steps):
            index[(n.id, s)] = n.id
    for s in range(steps):
        for n in net.nodes.values():
            if n.id not in ch:
                continue
            new_id = copy_id(n.id, s)
            index[(n.id, s)] = new_id
            src = n
            if s > 0 and n.id in tw:
                src = net.nodes[tw[n.id]]       # the rule for "one step later"
                mapping = {}
                for p in src.parents:
                    q = net.nodes[p]
                    if q.later_of:
                        mapping[p] = copy_id(q.later_of, s)        # the same step
                    elif p in ch:
                        mapping[p] = copy_id(p, s - 1)             # carried over from the step before
            else:
                mapping = {p: copy_id(p, s) for p in src.parents if p in ch}
            d = _remap(data(src), new_id, mapping)
            d["name"] = f"{n.name}, {step_label(net, s)}"
            d["x"] = round(n.x + s * width, 1)
            d["y"] = round(n.y, 1)
            for k in ("submodel", "target", "watch", "color", "display", "w"):
                v = getattr(n, k)
                if v:
                    d[k] = v
                else:
                    d.pop(k, None)
            nodes.append(d)
            for p in src.parents:
                arcs.append(arc_data(p, src.id, mapping.get(p, p), new_id))
    base = net.to_dict(parts=False)
    base["nodes"], base["arcs"] = nodes, arcs
    base["name"] = f"{net.name} ({plural(steps, 'step')})"
    base["cases"] = []
    base["evidence"] = {}
    base["textboxes"] = []
    base["settings"] = {k: v for k, v in net.settings.items() if k != "time"}
    out = Network.from_dict(base)
    out.blobs = net.blobs
    out.evidence = unrolled_evidence(net, index, steps)
    out.touch_structure()
    return out, index


def unrolled_evidence(net: Network, index: dict, steps: int, evidence: dict | None = None) -> dict:
    """The findings as they apply to the written-out network: a finding on a changing node counts at step 0,
    one on a next-step copy at step 1, one on a fixed node for the whole run; the list of findings at chosen
    steps (settings) is added on top."""
    tw = twins(net)
    later = {v: k for k, v in tw.items()}
    out = {}
    ev = net.evidence if evidence is None else evidence
    for nid, e in ev.items():
        if nid not in net.nodes:
            continue
        if nid in later:
            key = index.get((later[nid], 1))
        else:
            key = index.get((nid, 0))
        if key:
            out[key] = dict(e)
    for f in time_settings(net)["findings"]:
        nid, s = f.get("node"), int(f.get("step", 0) or 0)
        if nid not in net.nodes or not (0 <= s < steps):
            continue
        n = net.nodes[nid]
        if f.get("state") not in n.state_names:
            continue
        key = index.get((nid, s))
        if key:
            out[key] = {"kind": "do" if f.get("kind") == "do" else "hard", "state": f["state"]}
    return out


def left_out(net: Network, steps: int | None = None, evidence: dict | None = None) -> list[str]:
    """Findings that the run over the steps cannot use, each as a sentence (nothing is dropped unsaid)."""
    t = time_settings(net)
    steps = max(1, t["steps"] if steps is None else int(steps))
    out = []
    late = [f for f in t["findings"] if f.get("node") in net.nodes and not 0 <= int(f.get("step", 0) or 0) < steps]
    if late:
        names = ", ".join(sorted({f"{net.nodes[f['node']].name} at step {int(f.get('step', 0) or 0)}" for f in late}))
        out.append(f"Not used, because the run now ends at step {steps - 1}: the finding{plural(len(late))} on {names}.")
    gone = [f for f in t["findings"] if f.get("node") in net.nodes
            and 0 <= int(f.get("step", 0) or 0) < steps and f.get("state") not in net.nodes[f["node"]].state_names]
    if gone:
        names = ", ".join(sorted({f"{net.nodes[f['node']].name} = {f.get('state')}" for f in gone}))
        out.append(f"Not used, because the node no longer has that state: {names}.")
    if steps < 2:
        ev = net.evidence if evidence is None else evidence
        copies = [net.nodes[c].name for c in twins(net).values() if c in ev]
        if copies:
            out.append("Not used, because there is only one step: the finding" + plural(len(copies)) + " on "
                       + ", ".join(sorted(copies)) + " (a next-step copy stands for step 1).")
    return out


def plural(n: int, word: str = "") -> str:
    """"s" unless there is exactly one; with a word, "1 step" / "3 steps"."""
    if word:
        return f"{n:,} {word}{'' if n == 1 else 's'}"
    return "" if n == 1 else "s"


def curve(net: Network, result, index: dict, node_id: str, steps: int):
    """-> [[P(state) at each step] for each state] for one node, from a result on the written-out network."""
    n = net.nodes[node_id]
    rows = [[] for _ in range(n.n)]
    for s in range(steps):
        m = result.marginals.get(index[(node_id, s)])
        for i in range(n.n):
            rows[i].append(float(m[i]) if m is not None else float("nan"))
    return rows


def rate_to_chance(rate: float, step: float = 1.0) -> float:
    """The chance that something with a constant rate happens at least once during a step: 1 - e^(-rate x step)."""
    rate, step = float(rate), float(step)
    if rate < 0 or step < 0:
        raise ModelError("A rate and a step length cannot be negative")
    return -math.expm1(-rate * step)


def chance_to_rate(p: float, step: float = 1.0) -> float:
    p, step = float(p), float(step)
    if not (0 <= p < 1) or step <= 0:
        raise ModelError("The chance must be at least 0 and below 1, and the step above zero")
    return -math.log1p(-p) / step


def rescale_chance(p: float, old_step: float, new_step: float) -> float:
    """The chance per step when the step changes length, for something with a constant rate."""
    return rate_to_chance(chance_to_rate(p, old_step), new_step)


def add_later_copy(net: Network, node_id: str) -> str:
    """Make the next-step copy of a node: same states, an arrow from the node into it, and a table that says
    "stays as it is" until other numbers are typed. Returns the id of the copy."""
    if node_id not in net.nodes:
        raise ModelError("No such node")
    n = net.nodes[node_id]
    if n.kind != CHANCE:
        raise ModelError("Only a chance node can change over time")
    if n.later_of:
        raise ModelError(f"{n.name} is a next-step copy itself")
    if node_id in twins(net):
        return twins(net)[node_id]
    new_id = node_id + "_next"
    k = 2
    while new_id in net.nodes:
        new_id = f"{node_id}_next{k}"
        k += 1
    d = n.to_dict()
    for key in ("parents", "table", "table_lo", "table_hi", "noisy", "effects", "expression", "param_sources", "sources",
                "attachments", "target", "watch", "time"):
        d.pop(key, None)
    d["id"], d["name"], d["def"] = new_id, f"{n.name} (next step)", "table"
    from .layout import free_spot
    d["x"], d["y"] = free_spot(net, n.x + 260.0, n.y, n.submodel)
    from .model import Node
    m = Node.from_dict(d)
    m.later_of = node_id
    net.nodes[new_id] = m
    net._reset_table(m)
    net.touch_structure()
    net.add_arc(node_id, new_id)
    import numpy as np
    net.set_table(new_id, np.eye(n.n))
    n.time = "each"
    net.touch_structure()
    return new_id
