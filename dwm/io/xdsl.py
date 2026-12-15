"""GeNIe / SMILE .xdsl files (BayesFusion)."""
from __future__ import annotations

import xml.etree.ElementTree as ET

import numpy as np

from ..core import definitions as D
from ..core.model import (CHANCE, DECISION, DEF_NOISY, DEF_TABLE, UTILITY, Network, State, Submodel, TextBox,
                          unique_id)
from .common import finish_import, ident, state_idents, table_of


def _floats(text):
    return [float(x) for x in (text or "").split()]


def load(path: str) -> Network:
    root = ET.parse(path).getroot()
    net = Network(root.get("id", "Untitled"))
    warnings: list[str] = []
    nodes_el = root.find("nodes")
    pending = []
    for el in (list(nodes_el) if nodes_el is not None else []):
        tag = el.tag
        nid = el.get("id")
        states = [s.get("id") for s in el.findall("state")]
        parents = (el.findtext("parents") or "").split()
        if tag in ("cpt", "noisymax", "noisyadder", "deterministic"):
            net.add_node(nid, nid, CHANCE, states or ["State0", "State1"])
        elif tag == "decision":
            net.add_node(nid, nid, DECISION, states or ["Option0", "Option1"])
        elif tag in ("utility", "mau", "maux"):
            net.add_node(nid, nid, UTILITY, [])
        else:
            warnings.append(f"{nid}: '{tag}' nodes are not supported and were left out.")
            continue
        pending.append((el, nid, parents))
    for el, nid, parents in pending:
        n = net.nodes[nid]
        for p in parents:
            if p in net.nodes:
                net.add_arc(p, nid)
            else:
                warnings.append(f"{nid}: parent {p} was left out, so its table was reset.")
        ok = len(n.parents) == len(parents)
        tag = el.tag
        try:
            if tag == "cpt" and ok:
                net.set_table(nid, _floats(el.findtext("probabilities")))
            elif tag == "deterministic" and ok:
                res = (el.findtext("resultingstates") or "").split()
                t = np.zeros((len(res), n.n))
                for i, s in enumerate(res):
                    t[i, n.state_index(s)] = 1.0
                net.set_table(nid, t)
            elif tag == "utility" and ok:
                net.set_table(nid, _floats(el.findtext("utilities")))
            elif tag == "noisymax" and ok:
                params = _floats(el.findtext("parameters"))
                strengths = [int(x) for x in (el.findtext("strengths") or "").split()]
                d = {"leak": [], "strengths": {}}
                pos, sp = 0, 0
                for pid in n.parents:
                    p = net.nodes[pid]
                    d["strengths"][pid] = {}
                    for _ in range(p.n):
                        si = strengths[sp] if sp < len(strengths) else _
                        sp += 1
                        vec = params[pos:pos + n.n]
                        pos += n.n
                        off = [0.0] * (n.n - 1) + [1.0]
                        if vec != off:
                            d["strengths"][pid][p.states[si].name] = vec
                d["leak"] = params[pos:pos + n.n]
                n.noisy = d
                n.def_type = DEF_NOISY
            elif tag in ("noisyadder", "mau", "maux"):
                warnings.append(f"{nid}: '{tag}' definition is not supported; the table was reset.")
        except Exception as e:      # noqa: BLE001
            warnings.append(f"{nid}: could not read its numbers ({e}); the table was reset.")
    # the GeNIe extension: names, positions, submodels, comments, text boxes
    genie = root.find("extensions/genie")
    if genie is not None:
        if genie.get("name"):
            net.name = genie.get("name")
        if genie.findtext("comment"):
            net.description = genie.findtext("comment")
        _read_genie(net, genie, "")
    return finish_import(net, warnings)


def _pos(el):
    p = (el.findtext("position") or "").split()
    if len(p) == 4:
        l, t, r, b = (float(x) for x in p)
        return (l + r) / 2, (t + b) / 2, r - l, b - t
    return None


def _read_genie(net, parent_el, sub_id):
    for el in parent_el:
        if el.tag == "node":
            nid = el.get("id")
            if nid not in net.nodes:
                continue
            n = net.nodes[nid]
            n.name = el.findtext("name") or nid
            n.submodel = sub_id
            p = _pos(el)
            if p:
                n.x, n.y = p[0], p[1]
            c = el.findtext("comment")
            if c:
                n.description = c
            col = el.find("interior")
            if col is not None and col.get("color") and col.get("color").lower() not in ("e5f6f7", "ffffff"):
                n.color = "#" + col.get("color")
            for st in el.findall("state"):
                sid = st.get("id")
                com = st.findtext("comment")
                if sid in n.state_names and com:
                    n.states[n.state_index(sid)].description = com
        elif el.tag == "submodel":
            sid = unique_id(el.get("id") or "submodel", set(net.submodels) | {""})
            s = net.add_submodel(el.findtext("name") or sid, sub_id, sid)
            p = _pos(el)
            if p:
                s.x, s.y = p[0], p[1]
            c = el.findtext("comment")
            if c:
                s.description = c
            _read_genie(net, el, sid)
        elif el.tag == "textbox":
            p = _pos(el)
            t = TextBox(text=el.findtext("caption") or "", submodel=sub_id)
            if p:
                t.x, t.y, t.w, t.h = p[0] - p[2] / 2, p[1] - p[3] / 2, max(60, p[2]), max(30, p[3])
            net.textboxes.append(t)


def save(net: Network, path: str) -> list[str]:
    notes: list[str] = []
    root = ET.Element("smile", {"version": "1.0", "id": ident(net.name), "numsamples": "10000",
                                "discsamples": "10000"})
    nodes_el = ET.SubElement(root, "nodes")
    sids = {nid: state_idents(n) for nid, n in net.nodes.items()}
    written = set()
    for nid in net.topological_order():
        n = net.nodes[nid]
        if n.kind == DECISION:
            el = ET.SubElement(nodes_el, "decision", {"id": nid})
            for s in sids[nid]:
                ET.SubElement(el, "state", {"id": s})
            ps = [p for p in n.parents if p in written]
            if ps:
                ET.SubElement(el, "parents").text = " ".join(ps)
        elif n.kind == UTILITY:
            el = ET.SubElement(nodes_el, "utility", {"id": nid})
            if n.parents:
                ET.SubElement(el, "parents").text = " ".join(n.parents)
            ET.SubElement(el, "utilities").text = " ".join(_fmt(x) for x in n.table.ravel())
        elif n.def_type == DEF_NOISY and all(net.nodes[p].kind == CHANCE for p in n.parents) and n.parents:
            el = ET.SubElement(nodes_el, "noisymax", {"id": nid})
            for s in sids[nid]:
                ET.SubElement(el, "state", {"id": s})
            ET.SubElement(el, "parents").text = " ".join(n.parents)
            strengths, params = [], []
            for pid in n.parents:
                p = net.nodes[pid]
                for si, st in enumerate(p.states):
                    strengths.append(str(si))
                    params += list(D.noisy_strength(net, n, pid, st.name))
            leak = (n.noisy or {}).get("leak") or ([0.0] * (n.n - 1) + [1.0])
            params += list(leak)
            ET.SubElement(el, "strengths").text = " ".join(strengths)
            ET.SubElement(el, "parameters").text = " ".join(_fmt(x) for x in params)
        else:
            t = table_of(net, n, notes)
            if t is None:
                continue
            el = ET.SubElement(nodes_el, "cpt", {"id": nid})
            for s in sids[nid]:
                ET.SubElement(el, "state", {"id": s})
            if n.parents:
                ET.SubElement(el, "parents").text = " ".join(n.parents)
            ET.SubElement(el, "probabilities").text = " ".join(_fmt(x) for x in t.ravel())
            if n.def_type != DEF_TABLE:
                notes.append(f"{n.name}: written as a full table (GeNIe has no equivalent of its definition).")
        written.add(nid)
    ext = ET.SubElement(root, "extensions")
    genie = ET.SubElement(ext, "genie", {"version": "1.0", "app": "Open Source Bayesian Network", "name": net.name})
    if net.description:
        ET.SubElement(genie, "comment").text = net.description
    holders = {"": genie}

    def holder(sub):
        if sub in holders:
            return holders[sub]
        s = net.submodels[sub]
        par = holder(s.parent if s.parent in net.submodels else "")
        el = ET.SubElement(par, "submodel", {"id": ident(sub)})
        ET.SubElement(el, "name").text = s.name
        ET.SubElement(el, "interior", {"color": "e5f6f7"})
        ET.SubElement(el, "outline", {"color": "000080"})
        ET.SubElement(el, "font", {"color": "000000", "name": "Arial", "size": "8"})
        ET.SubElement(el, "position").text = f"{int(s.x - 60)} {int(s.y - 30)} {int(s.x + 60)} {int(s.y + 30)}"
        if s.description:
            ET.SubElement(el, "comment").text = s.description
        holders[sub] = el
        return el

    for sub in net.submodels:
        holder(sub)
    for nid in written:
        n = net.nodes[nid]
        el = ET.SubElement(holder(n.submodel if n.submodel in net.submodels else ""), "node", {"id": nid})
        ET.SubElement(el, "name").text = n.name
        ET.SubElement(el, "interior", {"color": (n.color or "#e5f6f7").lstrip("#")})
        ET.SubElement(el, "outline", {"color": "000080"})
        ET.SubElement(el, "font", {"color": "000000", "name": "Arial", "size": "8"})
        ET.SubElement(el, "position").text = f"{int(n.x - 60)} {int(n.y - 30)} {int(n.x + 60)} {int(n.y + 30)}"
        ET.SubElement(el, "barchart", {"active": "true", "width": "128", "height": str(28 + 18 * max(2, n.n))})
        comment = n.description
        if n.sources:
            comment = (comment + "\n\n" if comment else "") + "Sources:\n" + "\n".join(
                f"- {s.citation} {s.short()}".strip() for s in n.sources)
        if comment:
            ET.SubElement(el, "comment").text = comment
    for t in net.textboxes:
        el = ET.SubElement(holder(t.submodel if t.submodel in net.submodels else ""), "textbox")
        ET.SubElement(el, "caption").text = t.text
        ET.SubElement(el, "font", {"color": "000000", "name": "Arial", "size": "8"})
        ET.SubElement(el, "position").text = f"{int(t.x)} {int(t.y)} {int(t.x + t.w)} {int(t.y + t.h)}"
    ET.indent(root, space="  ")
    ET.ElementTree(root).write(path, encoding="UTF-8", xml_declaration=True)
    return notes


def _fmt(x) -> str:
    return repr(round(float(x), 12))
