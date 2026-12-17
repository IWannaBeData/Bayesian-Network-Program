"""Smaller exports: UAI, GraphML, DOT and CSV tables."""
from __future__ import annotations

import csv
import itertools
import os
import xml.etree.ElementTree as ET

import numpy as np

from ..core import analysis as A
from ..core.model import CHANCE, DECISION, DEF_TABLE, UTILITY, Network, Source
from .common import table_of


def save_uai(net: Network, path: str) -> list[str]:
    notes: list[str] = []
    ids = [i for i in net.topological_order() if net.nodes[i].kind == CHANCE]
    tabs = {}
    for i in ids:
        t = table_of(net, net.nodes[i], notes)
        if t is None:
            raise ValueError(notes[-1])
        tabs[i] = t
    pos = {i: k for k, i in enumerate(ids)}
    out = ["BAYES", str(len(ids)), " ".join(str(net.nodes[i].n) for i in ids), str(len(ids))]
    for i in ids:
        scope = [pos[p] for p in net.nodes[i].parents if p in pos] + [pos[i]]
        out.append(f"{len(scope)} " + " ".join(map(str, scope)))
    out.append("")
    for i in ids:
        t = tabs[i]
        out.append(str(t.size))
        out.append(" ".join(repr(round(float(x), 12)) for x in t.ravel()))
        out.append("")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    with open(os.path.splitext(path)[0] + ".uai.names.txt", "w", encoding="utf-8") as f:
        for i in ids:
            f.write(f"{pos[i]}\t{i}\t{', '.join(net.nodes[i].state_names)}\n")
    notes.append("Variable numbers are listed in the .uai.names.txt file next to the export.")
    return notes


def save_graphml(net: Network, path: str) -> list[str]:
    ns = "http://graphml.graphdrawing.org/xmlns"
    root = ET.Element("graphml", {"xmlns": ns})
    keys = [("label", "node", "string"), ("kind", "node", "string"), ("states", "node", "string"),
            ("submodel", "node", "string"), ("tags", "node", "string"), ("x", "node", "double"),
            ("y", "node", "double"), ("used", "edge", "boolean"), ("elabel", "edge", "string"),
            ("strength", "edge", "double")]
    for k, dom, typ in keys:
        ET.SubElement(root, "key", {"id": k, "for": dom, "attr.name": k if k != "elabel" else "label",
                                    "attr.type": typ})
    g = ET.SubElement(root, "graph", {"id": "G", "edgedefault": "directed"})
    for n in net.nodes.values():
        el = ET.SubElement(g, "node", {"id": n.id})
        for k, v in (("label", n.name), ("kind", n.kind), ("states", ", ".join(n.state_names)),
                     ("submodel", n.submodel), ("tags", ", ".join(n.tags)), ("x", n.x), ("y", n.y)):
            ET.SubElement(el, "data", {"key": k}).text = str(v)
    for a in net.arcs.values():
        el = ET.SubElement(g, "edge", {"source": a.parent, "target": a.child})
        ET.SubElement(el, "data", {"key": "used"}).text = "true" if a.used else "false"
        ET.SubElement(el, "data", {"key": "elabel"}).text = a.auto_label()
        if a.used:
            ET.SubElement(el, "data", {"key": "strength"}).text = f"{A.influence(net, a.parent, a.child)[0]:.4f}"
    ET.indent(root, space=" ")
    ET.ElementTree(root).write(path, encoding="UTF-8", xml_declaration=True)
    return ["GraphML holds the structure and labels only, not the probability tables."]


def save_dot(net: Network, path: str) -> list[str]:
    def q(s):
        return '"' + str(s).replace('"', '\\"') + '"'
    out = [f"digraph {q(net.name)} {{", "  rankdir=TB;", '  node [shape=box, style="rounded", fontname="Helvetica"];']
    by_sub = {}
    for n in net.nodes.values():
        by_sub.setdefault(n.submodel, []).append(n)

    def emit(sub, depth):
        pad = "  " * depth
        for n in by_sub.get(sub, []):
            shape = {CHANCE: "box", DECISION: "box", UTILITY: "hexagon"}[n.kind]
            out.append(f"{pad}{n.id} [label={q(n.name)}, shape={shape}];")
        for s in net.submodels.values():
            if s.parent == sub:
                out.append(f"{pad}subgraph cluster_{s.id} {{")
                out.append(f"{pad}  label={q(s.name)};")
                emit(s.id, depth + 1)
                out.append(f"{pad}}}")
    emit("", 1)
    for a in net.arcs.values():
        attrs = []
        if not a.used:
            attrs.append("style=dashed")
        lab = a.auto_label()
        if lab:
            attrs.append(f"label={q(lab)}")
        out.append(f"  {a.parent} -> {a.child}" + (f" [{', '.join(attrs)}]" if attrs else "") + ";")
    out.append("}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    return ["DOT holds the structure and labels only, not the probability tables."]


SOURCE_COLUMNS = [f for f in Source.FIELDS if f not in ("uid", "figures")]


def export_csv_folder(net: Network, folder: str) -> list[str]:
    """Write nodes.csv, arcs.csv, tables.csv and sources.csv into a folder."""
    os.makedirs(folder, exist_ok=True)
    notes: list[str] = []

    def w(name, header, rows):
        with open(os.path.join(folder, name), "w", newline="", encoding="utf-8-sig") as f:
            cw = csv.writer(f)
            cw.writerow(header)
            cw.writerows(rows)

    res = net.engine().infer({})
    rows = []
    for n in net.nodes.values():
        prior = "" if n.kind == UTILITY or res.error else "; ".join(
            f"{s}={p:.4f}" for s, p in zip(n.state_names, res[n.id]))
        rows.append([n.id, n.name, n.kind, "; ".join(n.state_names), "; ".join(n.parents), n.def_type,
                     n.submodel, "; ".join(n.tags), n.status, n.grade, n.icd10, n.description, len(n.sources),
                     len(n.attachments), prior, "; ".join(f"{k}={v}" for k, v in n.custom.items()),
                     f"next step of {n.later_of}" if n.later_of else ("every step" if n.time == "each" else "")])
    w("nodes.csv", ["id", "name", "kind", "states", "parents", "definition", "submodel", "tags", "status", "grade",
                    "code", "description", "sources", "attachments", "prior", "custom", "over time"], rows)
    rows = []
    for a in net.arcs.values():
        st, sign = A.influence(net, a.parent, a.child) if a.used else (0.0, 0)
        rows.append([a.parent, a.child, "yes" if a.used else "reference only", a.auto_label(),
                     f"{st:.4f}" if a.used else "", {1: "raises", -1: "lowers", 0: ""}[sign], len(a.sources),
                     a.description, {"none": "no: clean", "possible": "maybe"}.get(a.confounding, "")])
    w("arcs.csv", ["parent", "child", "used in calculation", "label", "strength", "direction", "sources",
                   "description", "could something else explain it"], rows)
    rows = []
    for n in net.nodes.values():
        if n.kind == DECISION:
            continue
        if n.kind == UTILITY:
            cards = net.parent_cards(n)
            for cfg in itertools.product(*[range(c) for c in cards]):
                cond = "; ".join(f"{p}={net.nodes[p].states[k].name}" for p, k in zip(n.parents, cfg))
                rows.append([n.id, cond, "(utility)", float(n.table[cfg]), "", ""])
            continue
        t = table_of(net, n, notes)
        if t is None:
            continue
        cards = net.parent_cards(n)
        has_ci = n.def_type == DEF_TABLE and n.table_lo is not None
        for cfg in itertools.product(*[range(c) for c in cards]):
            cond = "; ".join(f"{p}={net.nodes[p].states[k].name}" for p, k in zip(n.parents, cfg))
            for si, s in enumerate(n.states):
                lo = hi = ""
                if has_ci and not np.isnan(n.table_lo[cfg + (si,)]):
                    lo, hi = float(n.table_lo[cfg + (si,)]), float(n.table_hi[cfg + (si,)])
                rows.append([n.id, cond, s.name, float(t[cfg + (si,)]), lo, hi])
    w("tables.csv", ["node", "given", "state", "probability", "ci_low", "ci_high"], rows)
    rows = []
    for kind, key, holder in ([("network", net.name, net)] + [("node", n.id, n) for n in net.nodes.values()]
                              + [("arc", f"{a.parent} -> {a.child}", a) for a in net.arcs.values()]):
        for s in holder.sources:
            rows.append([kind, key] + [getattr(s, f) for f in SOURCE_COLUMNS])
    w("sources.csv", ["attached to", "item"] + SOURCE_COLUMNS, rows)
    return notes
