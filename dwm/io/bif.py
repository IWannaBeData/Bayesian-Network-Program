"""BIF and XMLBIF: the interchange formats read by bnlearn, pgmpy, pyAgrum, Weka and others.
They hold chance nodes with full tables; decision and utility nodes are left out."""
from __future__ import annotations

import itertools
import xml.etree.ElementTree as ET

import numpy as np

from ..core.model import CHANCE, Network
from .common import finish_import, ident, is_number, state_idents, table_of, tokenize


def load(path: str) -> Network:
    with open(path, encoding="utf-8", errors="replace") as f:
        toks = tokenize(f.read(), line_comments=("//",))
    net = Network()
    warnings: list[str] = []
    i = 0
    names = {}

    def skip_block(j):
        depth = 0
        while j < len(toks):
            if toks[j] == ("p", "{"):
                depth += 1
            elif toks[j] == ("p", "}"):
                depth -= 1
                if depth == 0:
                    return j + 1
            j += 1
        return j

    probs = []
    while i < len(toks):
        w = toks[i][1]
        if w == "network":
            if i + 1 < len(toks) and toks[i + 1][0] in ("w", "str"):
                net.name = toks[i + 1][1]
            i = skip_block(i)
        elif w == "variable":
            raw = toks[i + 1][1]
            j = i + 2
            end = skip_block(j)
            states, pos = [], None
            k = j
            while k < end:
                if toks[k][1] == "type":
                    # type discrete [ n ] { a, b };
                    m = k
                    while toks[m] != ("p", "{"):
                        m += 1
                    m += 1
                    while toks[m] != ("p", "}"):
                        if toks[m] != ("p", ","):
                            states.append(toks[m][1])
                        m += 1
                    k = m
                elif toks[k][1] == "property" and k + 1 < end and toks[k + 1][1] == "position":
                    nums = []
                    m = k + 2
                    while m < end and toks[m] != ("p", ";"):
                        if is_number(toks[m][1]):
                            nums.append(float(toks[m][1]))
                        m += 1
                    if len(nums) >= 2:
                        pos = nums[:2]
                    k = m
                k += 1
            nid = ident(raw, set(net.nodes))
            names[raw] = nid
            n = net.add_node(nid, raw, CHANCE, states or ["yes", "no"])
            if pos:
                n.x, n.y = pos
            i = end
        elif w == "probability":
            j = i + 1
            scope = []
            while toks[j] != ("p", ")"):
                if toks[j][0] in ("w", "str"):
                    scope.append(toks[j][1])
                j += 1
            j += 1
            end = skip_block(j)
            probs.append((scope, toks[j + 1:end - 1]))
            i = end
        else:
            i += 1
    for scope, body in probs:
        child = names.get(scope[0])
        if child is None:
            continue
        n = net.nodes[child]
        parents = [names[p] for p in scope[1:] if p in names]
        for p in parents:
            net.add_arc(p, child)
        cards = net.parent_cards(n)
        table = np.full(cards + (n.n,), np.nan)
        default = None
        k = 0
        try:
            while k < len(body):
                tok = body[k]
                if tok[1] == "table":
                    vals = []
                    k += 1
                    while k < len(body) and body[k] != ("p", ";"):
                        if is_number(body[k][1]):
                            vals.append(float(body[k][1]))
                        k += 1
                    a = np.array(vals).reshape((n.n,) + cards)       # child first, then parents
                    table = np.moveaxis(a, 0, -1)
                elif tok[1] == "default":
                    vals = []
                    k += 1
                    while k < len(body) and body[k] != ("p", ";"):
                        if is_number(body[k][1]):
                            vals.append(float(body[k][1]))
                        k += 1
                    default = vals
                elif tok == ("p", "("):
                    cfg = []
                    k += 1
                    while body[k] != ("p", ")"):
                        if body[k] != ("p", ","):
                            cfg.append(body[k][1])
                        k += 1
                    k += 1
                    vals = []
                    while k < len(body) and body[k] != ("p", ";"):
                        if is_number(body[k][1]):
                            vals.append(float(body[k][1]))
                        k += 1
                    idx = tuple(net.nodes[p].state_index(s) for p, s in zip(parents, cfg))
                    table[idx] = vals
                k += 1
            if default is not None:
                mask = np.isnan(table).any(axis=-1)
                table[mask] = default
            if np.isnan(table).any():
                warnings.append(f"{n.name}: some columns were missing and were filled evenly.")
                table = np.where(np.isnan(table), 1.0 / n.n, table)
            net.set_table(child, table)
        except Exception as e:      # noqa: BLE001
            warnings.append(f"{n.name}: could not read its numbers ({e}); the table was reset.")
    return finish_import(net, warnings)


def _f(x):
    return repr(round(float(x), 12))


def save(net: Network, path: str) -> list[str]:
    notes: list[str] = []
    ids = [i for i in net.topological_order() if net.nodes[i].kind == CHANCE]
    if len(ids) != len(net.nodes):
        notes.append("Decision and utility nodes are not part of the BIF format and were left out.")
    sid = {i: state_idents(net.nodes[i]) for i in ids}
    out = [f"network {ident(net.name)} {{", "}"]
    tables = {}
    for i in ids:
        n = net.nodes[i]
        pars = [p for p in n.parents if p in sid]
        if len(pars) != len(n.parents):
            t = None
            notes.append(f"{n.name}: depends on a decision node; left out.")
        else:
            t = table_of(net, n, notes)
        if t is None:
            continue
        tables[i] = t
    for i in ids:
        if i not in tables:
            continue
        n = net.nodes[i]
        out += [f"variable {i} {{", f"  type discrete [ {n.n} ] {{ {', '.join(sid[i])} }};",
                f"  property position = ({int(n.x)}, {int(n.y)}) ;", "}"]
    for i in ids:
        if i not in tables:
            continue
        n = net.nodes[i]
        t = tables[i]
        if not n.parents:
            out += [f"probability ( {i} ) {{", "  table " + ", ".join(_f(x) for x in t) + ";", "}"]
            continue
        out.append(f"probability ( {i} | {', '.join(n.parents)} ) {{")
        cards = net.parent_cards(n)
        for cfg in itertools.product(*[range(c) for c in cards]):
            names = ", ".join(sid[p][k] for p, k in zip(n.parents, cfg))
            out.append(f"  ({names}) " + ", ".join(_f(x) for x in t[cfg]) + ";")
        out.append("}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    return notes


def load_xml(path: str) -> Network:
    root = ET.parse(path).getroot()
    netel = root.find("NETWORK") if root.tag.upper() == "BIF" else root
    net = Network(netel.findtext("NAME") or "Untitled")
    warnings: list[str] = []
    names = {}
    for v in netel.findall("VARIABLE"):
        raw = v.findtext("NAME").strip()
        states = [o.text.strip() for o in v.findall("OUTCOME")]
        nid = ident(raw, set(net.nodes))
        names[raw] = nid
        n = net.add_node(nid, raw, CHANCE, states or ["yes", "no"])
        for pr in v.findall("PROPERTY"):
            txt = pr.text or ""
            if "position" in txt:
                nums = [float(x) for x in txt.replace("(", " ").replace(")", " ").replace(",", " ").split()
                        if is_number(x)]
                if len(nums) >= 2:
                    n.x, n.y = nums[:2]
    for d in netel.findall("DEFINITION"):
        child = names.get((d.findtext("FOR") or "").strip())
        if child is None:
            continue
        for g in d.findall("GIVEN"):
            p = names.get(g.text.strip())
            if p:
                net.add_arc(p, child)
        try:
            net.set_table(child, [float(x) for x in (d.findtext("TABLE") or "").split()])
        except Exception as e:      # noqa: BLE001
            warnings.append(f"{child}: could not read its numbers ({e}); the table was reset.")
    return finish_import(net, warnings)


def save_xml(net: Network, path: str) -> list[str]:
    notes: list[str] = []
    root = ET.Element("BIF", {"VERSION": "0.3"})
    ne = ET.SubElement(root, "NETWORK")
    ET.SubElement(ne, "NAME").text = net.name
    ids = [i for i in net.topological_order() if net.nodes[i].kind == CHANCE]
    if len(ids) != len(net.nodes):
        notes.append("Decision and utility nodes are not part of the XMLBIF format and were left out.")
    tables = {}
    for i in ids:
        n = net.nodes[i]
        if any(net.nodes[p].kind != CHANCE for p in n.parents):
            notes.append(f"{n.name}: depends on a decision node; left out.")
            continue
        t = table_of(net, n, notes)
        if t is not None:
            tables[i] = t
    for i in tables:
        n = net.nodes[i]
        v = ET.SubElement(ne, "VARIABLE", {"TYPE": "nature"})
        ET.SubElement(v, "NAME").text = i
        for s in n.states:
            ET.SubElement(v, "OUTCOME").text = s.name
        ET.SubElement(v, "PROPERTY").text = f"position = ({int(n.x)}, {int(n.y)})"
    for i, t in tables.items():
        n = net.nodes[i]
        d = ET.SubElement(ne, "DEFINITION")
        ET.SubElement(d, "FOR").text = i
        for p in n.parents:
            ET.SubElement(d, "GIVEN").text = p
        ET.SubElement(d, "TABLE").text = " ".join(_f(x) for x in t.ravel())
    ET.indent(root, space=" ")
    ET.ElementTree(root).write(path, encoding="UTF-8", xml_declaration=True)
    return notes
