"""Hugin .net files (also read by SamIam, pgmpy, bnlearn and pyAgrum)."""
from __future__ import annotations

import numpy as np

from ..core.model import CHANCE, DECISION, UTILITY, Network
from .common import finish_import, ident, is_number, table_of, tokenize


class _P:
    def __init__(self, toks):
        self.t, self.i = toks, 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else ("eof", "")

    def next(self):
        tok = self.peek()
        self.i += 1
        return tok

    def expect(self, val):
        tok = self.next()
        if tok[1] != val:
            raise ValueError(f"expected {val!r}, found {tok[1]!r}")

    def value(self):
        tok = self.next()
        if tok == ("p", "("):
            out = []
            while self.peek() != ("p", ")") and self.peek()[0] != "eof":
                if self.peek() == ("p", ","):
                    self.next()
                    continue
                out.append(self.value())
            self.next()
            return out
        return tok[1]

    def block(self) -> dict:
        self.expect("{")
        attrs = {}
        while self.peek() != ("p", "}") and self.peek()[0] != "eof":
            key = self.next()[1]
            if self.peek() == ("p", "="):
                self.next()
                attrs[key] = self.value()
                if self.peek() == ("p", ";"):
                    self.next()
            elif self.peek() == ("p", "{"):
                self.block()
            elif self.peek() == ("p", ";"):
                self.next()
        self.next()
        return attrs


def _flat(v, out):
    if isinstance(v, list):
        for x in v:
            _flat(x, out)
    elif is_number(v):
        out.append(float(v))
    return out


def load(path: str) -> Network:
    with open(path, encoding="utf-8", errors="replace") as f:
        p = _P(tokenize(f.read(), line_comments=("%",)))
    net = Network()
    warnings: list[str] = []
    pots = []
    names = {}
    while p.peek()[0] != "eof":
        kind, word = p.next()
        if word in ("net", "class") and p.peek() == ("p", "{"):
            a = p.block()
            if isinstance(a.get("name"), str):
                net.name = a["name"]
        elif word == "class":
            p.next()
            warnings.append("Object-oriented classes are read as one flat network.")
        elif word in ("node", "decision", "utility", "discrete", "continuous"):
            what = word
            if word in ("discrete", "continuous"):
                p.next()        # 'node'
            raw = p.next()[1]
            a = p.block()
            if word == "continuous":
                warnings.append(f"{raw}: continuous nodes are not supported and were left out.")
                continue
            nid = ident(raw, set(net.nodes))
            names[raw] = nid
            states = [str(s) for s in a.get("states", [])] if isinstance(a.get("states"), list) else []
            k = {"node": CHANCE, "decision": DECISION, "utility": UTILITY}[what]
            n = net.add_node(nid, a.get("label") or raw, k, states or (["yes", "no"] if k != UTILITY else []))
            pos = a.get("position")
            if isinstance(pos, list) and len(pos) >= 2 and is_number(pos[0]):
                n.x, n.y = float(pos[0]), -float(pos[1])
        elif word == "potential":
            p.expect("(")
            child, parents, seen_bar = None, [], False
            while p.peek() != ("p", ")"):
                tok = p.next()
                if tok == ("p", "|"):
                    seen_bar = True
                elif tok[0] in ("w", "str"):
                    if not seen_bar and child is None:
                        child = tok[1]
                    else:
                        parents.append(tok[1])
            p.next()
            a = p.block()
            pots.append((child, parents, a.get("data")))
    for child, parents, data in pots:
        cid = names.get(child)
        if cid is None:
            continue
        n = net.nodes[cid]
        for par in parents:
            if par in names:
                net.add_arc(names[par], cid)
        if data is None or n.kind == DECISION:
            continue
        vals = _flat(data, [])
        try:
            net.set_table(cid, vals)
        except Exception as e:      # noqa: BLE001
            warnings.append(f"{n.name}: could not read its numbers ({e}); the table was reset.")
    ys = [n.y for n in net.nodes.values()]
    if ys and any(ys):
        top = min(ys)
        left = min(n.x for n in net.nodes.values())
        for n in net.nodes.values():
            n.y = n.y - top + 80
            n.x = n.x - left + 100
    return finish_import(net, warnings)


def _nest(a: np.ndarray, indent: int = 4) -> str:
    if a.ndim <= 1:
        return "(" + " ".join(repr(round(float(x), 12)) for x in np.atleast_1d(a)) + ")"
    pad = " " * indent
    return "(" + ("\n" + pad).join(_nest(x, indent + 1) for x in a) + ")"


def _q(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def save(net: Network, path: str) -> list[str]:
    notes: list[str] = []
    ymax = max((n.y for n in net.nodes.values()), default=0)
    out = ["net", "{", "    node_size = (120 60);", f"    name = {_q(net.name)};", "}", ""]
    skipped = set()
    for nid, n in net.nodes.items():
        word = {CHANCE: "node", DECISION: "decision", UTILITY: "utility"}[n.kind]
        out += [f"{word} {nid}", "{", f"    label = {_q(n.name)};",
                f"    position = ({int(n.x)} {int(ymax - n.y)});"]
        if n.kind != UTILITY:
            out.append("    states = (" + " ".join(_q(s.name) for s in n.states) + ");")
        out += ["}", ""]
    for nid in net.topological_order():
        n = net.nodes[nid]
        if n.kind == DECISION:
            continue
        head = f"potential ({nid}" + (" | " + " ".join(n.parents) if n.parents else "") + ")"
        if n.kind == UTILITY:
            data = n.table
        else:
            data = table_of(net, n, notes)
            if data is None:
                skipped.add(nid)
                continue
        out += [head, "{", "    data = " + _nest(np.asarray(data), 12) + ";", "}", ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    return notes
