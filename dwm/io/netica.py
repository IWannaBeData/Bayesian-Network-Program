"""Netica .dne text files."""
from __future__ import annotations

import numpy as np

from ..core.model import CHANCE, DECISION, UTILITY, Network, State
from .common import finish_import, ident, is_number, state_idents, table_of, tokenize
from .hugin import _P, _flat


def _words(v, out):
    if isinstance(v, list):
        for x in v:
            _words(x, out)
    else:
        out.append(str(v))
    return out


def load(path: str) -> Network:
    with open(path, encoding="utf-8", errors="replace") as f:
        toks = tokenize(f.read(), line_comments=("//",))
    net = Network()
    warnings: list[str] = []
    p = _P(toks)
    raw_nodes = []

    def node_block():
        p.expect("{")
        a = {}
        while p.peek() != ("p", "}") and p.peek()[0] != "eof":
            key = p.next()[1]
            if key == "visual":
                p.next()
                a["visual"] = node_block()
            elif p.peek() == ("p", "="):
                p.next()
                a[key] = p.value()
            elif p.peek() == ("p", "{"):
                node_block()
            elif p.peek()[0] == "w" and p.i + 1 < len(p.t) and p.t[p.i + 1] == ("p", "{"):
                p.next()
                node_block()
            if p.peek() == ("p", ";"):
                p.next()
        p.next()
        if p.peek() == ("p", ";"):
            p.next()
        return a

    while p.peek()[0] != "eof":
        tok = p.next()
        if tok[1] == "bnet":
            net.name = p.next()[1]
            p.expect("{")
        elif tok[1] == "node":
            name = p.next()[1]
            raw_nodes.append((name, node_block()))
        elif tok[1] in ("visual", "NodeSet", "define") and p.peek()[0] == "w":
            p.next()
            if p.peek() == ("p", "{"):
                node_block()
        elif tok[1] == "title" and p.peek() == ("p", "="):
            p.next()
            v = p.value()
            if isinstance(v, str) and v:
                net.name = v
    names = {}
    for raw, a in raw_nodes:
        kind = {"NATURE": CHANCE, "DECISION": DECISION, "UTILITY": UTILITY}.get(str(a.get("kind", "NATURE")), CHANCE)
        states = [str(s) for s in a["states"]] if isinstance(a.get("states"), list) else []
        levels = [float(x) for x in a["levels"] if is_number(x)] if isinstance(a.get("levels"), list) else []
        objs = None
        if kind != UTILITY and not states and len(levels) >= 2:
            objs = []
            for lo, hi in zip(levels[:-1], levels[1:]):
                objs.append(State(f"{lo:g} to {hi:g}", lo=lo, hi=hi))
        nid = ident(raw, set(net.nodes))
        names[raw] = nid
        n = net.add_node(nid, a.get("title") if isinstance(a.get("title"), str) and a.get("title") else raw, kind,
                         objs or states or (["yes", "no"] if kind != UTILITY else []))
        if objs is None and len(levels) == n.n and kind != UTILITY:
            for s, v in zip(n.states, levels):
                s.value = v
        if isinstance(a.get("comment"), str):
            n.description = a["comment"]
        if isinstance(a.get("statetitles"), list):
            for s, t in zip(n.states, a["statetitles"]):
                s.label = str(t)
        vis = a.get("visual") or {}
        c = vis.get("center")
        if isinstance(c, list) and len(c) >= 2 and is_number(c[0]):
            n.x, n.y = float(c[0]), float(c[1])
    for raw, a in raw_nodes:
        nid = names[raw]
        n = net.nodes[nid]
        for par in (a.get("parents") or []):
            if par in names:
                net.add_arc(names[par], nid)
        if n.kind == DECISION:
            continue
        try:
            if a.get("probs") is not None and n.kind == CHANCE:
                net.set_table(nid, _flat(a["probs"], []))
            elif a.get("functable") is not None:
                if n.kind == UTILITY:
                    net.set_table(nid, _flat(a["functable"], []))
                else:
                    ws = _words(a["functable"], [])
                    t = np.zeros((len(ws), n.n))
                    for i, w in enumerate(ws):
                        t[i, n.state_index(w)] = 1.0
                    net.set_table(nid, t)
            elif n.kind == CHANCE and n.parents:
                warnings.append(f"{n.name}: no table in the file; an even table was used.")
        except Exception as e:      # noqa: BLE001
            warnings.append(f"{n.name}: could not read its numbers ({e}); the table was reset.")
    return finish_import(net, warnings)


def _nest(a, depth=2):
    a = np.asarray(a)
    if a.ndim <= 1:
        return "(" + ", ".join(repr(round(float(x), 12)) for x in np.atleast_1d(a)) + ")"
    pad = "\t" * depth
    return "(" + (",\n" + pad).join(_nest(x, depth) for x in a) + ")"


def _q(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def save(net: Network, path: str) -> list[str]:
    notes: list[str] = []
    taken: set = set()
    nm = {i: ident(i, taken, 30) for i in net.nodes}
    out = ["// ~->[DNET-1]->~", "", f"bnet {ident(net.name, None, 30)} {{", "autoupdate = TRUE;", ""]
    for i in net.topological_order():
        n = net.nodes[i]
        par = "(" + ", ".join(nm[p] for p in n.parents) + ")"
        lines = [f"node {nm[i]} {{"]
        if n.kind == CHANCE:
            t = table_of(net, n, notes)
            if t is None:
                continue
            lines += ["\tkind = NATURE;", "\tdiscrete = TRUE;", "\tchance = CHANCE;",
                      f"\tstates = ({', '.join(state_idents(n, 30))});", f"\tparents = {par};",
                      "\tprobs = \n\t\t" + _nest(t) + ";"]
        elif n.kind == DECISION:
            lines += ["\tkind = DECISION;", "\tdiscrete = TRUE;", "\tchance = DETERMIN;",
                      f"\tstates = ({', '.join(state_idents(n, 30))});", f"\tparents = {par};"]
        else:
            lines += ["\tkind = UTILITY;", "\tdiscrete = FALSE;", "\tmeasure = RATIO;", "\tchance = DETERMIN;",
                      f"\tparents = {par};", "\tfunctable = \n\t\t" + _nest(n.table) + ";"]
        lines.append(f"\ttitle = {_q(n.name)};")
        if n.description:
            lines.append(f"\tcomment = {_q(n.description)};")
        lines += ["\tvisual V1 {", f"\t\tcenter = ({int(n.x)}, {int(n.y)});", "\t\t};", "\t};", ""]
        out += lines
    out.append("};")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    return notes
