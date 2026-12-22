"""Opening and saving networks in the native format and in other programs' formats."""
from __future__ import annotations

import os

from ..core.model import ModelError, Network

# extension -> (label, can_import, can_export)
FORMATS = {
    ".dwm": ("OSBayN file", True, True),
    ".xlsx": ("Excel workbook (everything, as sheets you can edit)", True, True),
    ".json": ("Plain JSON (same content as .dwm, figures left out)", True, True),
    ".xdsl": ("GeNIe / SMILE (BayesFusion)", True, True),
    ".net": ("Hugin (also read by SamIam, pgmpy, bnlearn, pyAgrum)", True, True),
    ".bif": ("BIF (bnlearn, pgmpy, pyAgrum)", True, True),
    ".xml": ("XMLBIF", True, True),
    ".xmlbif": ("XMLBIF", True, True),
    ".dne": ("Netica", True, True),
    ".uai": ("UAI (research solvers)", False, True),
    ".graphml": ("GraphML structure (yEd, Gephi, Cytoscape)", False, True),
    ".dot": ("Graphviz DOT structure", False, True),
    ".py": ("Python script (standalone, NumPy only)", False, True),
    ".R": ("R script (bnlearn)", False, True),
}


def load(path: str) -> Network:
    ext = os.path.splitext(path)[1].lower()
    from . import native, xdsl, hugin, bif, netica, excel
    if ext == ".dwm":
        net = native.load(path)
    elif ext in (".xlsx", ".xlsm", ".csv", ".tsv"):
        net = excel.load(path)
    elif ext == ".json":
        net = native.load_json(path)
    elif ext == ".xdsl":
        net = xdsl.load(path)
    elif ext == ".net":
        net = hugin.load(path)
    elif ext == ".bif":
        net = bif.load(path)
    elif ext in (".xml", ".xmlbif"):
        net = bif.load_xml(path)
    elif ext in (".dne", ".dnet"):
        net = netica.load(path)
    else:
        try:
            net = native.load(path)
        except Exception:      # noqa: BLE001
            raise ModelError(f"Don't know how to open {os.path.basename(path)}") from None
    if not net.name or net.name == "Untitled":
        net.name = os.path.splitext(os.path.basename(path))[0]
    if ext in (".xdsl", ".net", ".bif", ".xml", ".xmlbif", ".dne", ".dnet"):
        note = read_companion(net, path)
        if note:
            net.import_note = note
        _unstack(net)
    return net


def _unstack(net: Network):
    """Other programs' files have no sections, so boxes that sat in different sections can come back on top
    of each other. When two boxes of one level cover each other, the network is laid out afresh."""
    seen = set()
    for n in net.nodes.values():
        spot = (n.submodel, round(n.x / 40), round(n.y / 30))
        if spot in seen:
            from ..core.layout import auto_layout
            auto_layout(net)
            return
        seen.add(spot)


def _plain(text: str) -> str:
    return "".join(ch for ch in str(text).lower() if ch.isalnum())


_INFO = ("description", "notes", "sources", "attachments", "tags", "status", "grade", "custom")


def _take_info(to, frm, more=()):
    got = False
    for k in _INFO + tuple(more):
        v = getattr(frm, k, None)
        if k == "description" and getattr(to, k, ""):
            continue                    # the other program can hold a description: its text stays
        if v:
            setattr(to, k, v)
            got = True
    return got


def read_companion(net: Network, path: str) -> str:
    """An export to another program's format leaves what that format cannot hold in
    `name.info.json` beside it. When that file is still there on import, its sources, notes,
    custom fields, arrow marks, arrows for reference and scenarios are put back. The numbers
    always come from the imported file. Returns a sentence about what was done (or "")."""
    from . import native
    from ..core import timesteps as TS
    side = os.path.splitext(path)[0] + ".info.json"
    if not os.path.isfile(side):
        return ""
    try:
        whole = native.load_json(side)
    except Exception:      # noqa: BLE001 - not a companion file after all
        return ""
    base = os.path.basename(side)
    both = [i for i in net.nodes if i in whole.nodes]
    timed = TS.uses_time(whole)
    if not both or (len(both) * 2 < len(net.nodes) and not timed):
        return ""                       # belongs to some other network
    for i in both:
        mine, theirs = net.nodes[i], whole.nodes[i]
        _take_info(mine, theirs, ("icd10", "color", "target"))
        # formats that only allow letters and digits in a name hand back the identifier, or the name with
        # its spaces and signs replaced: the name as it was typed comes back from the companion file
        if theirs.name and mine.name != theirs.name and _plain(mine.name) in (_plain(theirs.name), _plain(i), ""):
            mine.name = theirs.name
        # the same goes for the names of its states ("6.5 or more" comes back as "s6_5_or_more")
        if len(mine.states) == len(theirs.states):
            for a, b in zip(mine.states, theirs.states):
                shown = b.label or b.name
                if (a.label or a.name) != shown and _plain(a.name).endswith(_plain(b.name)) and _plain(b.name):
                    try:
                        net.rename_state(i, mine.states.index(a), b.name)    # the name as typed, everywhere it is used
                        a.label = b.label
                    except ModelError:
                        a.label = shown
    if whole.name and _plain(net.name) in (_plain(whole.name), ""):
        net.name = whole.name
    if not timed and len(both) == len(net.nodes) and not net.submodels:
        import copy
        # the same nodes as were exported: sections and the places of the boxes are put back as drawn
        net.submodels = {k: copy.deepcopy(v) for k, v in whole.submodels.items()}
        for i in both:
            mine, theirs = net.nodes[i], whole.nodes[i]
            mine.submodel = theirs.submodel if theirs.submodel in net.submodels else ""
            mine.x, mine.y = theirs.x, theirs.y
        if not net.textboxes:
            net.textboxes = [copy.deepcopy(t) for t in whole.textboxes]
    marks = 0
    for key, a in whole.arcs.items():
        if a.parent not in net.nodes or a.child not in net.nodes:
            continue
        mine = net.arcs.get(key)
        if mine is None:
            if a.used:
                continue                # an arrow in the calculation comes from the imported file only
            try:
                mine = net.add_arc(a.parent, a.child, used=False)
                mine.maybe, mine.found = a.maybe, a.found
            except ModelError:
                continue
        _take_info(mine, a, ("relation", "label", "color", "style", "width", "confounding"))
        marks += 1
    _take_info(net, whole)
    for k, v in whole.blobs.items():
        net.blobs.setdefault(k, v)
    for k, v in whole.tag_colors.items():
        net.tag_colors.setdefault(k, v)
    if not net.cases:
        for c in whole.cases:
            if all(i in net.nodes for i in c.evidence) and all(e.get("node") in net.nodes for e in c.expect):
                net.cases.append(c)
    if timed:
        return (f"This file holds the network written out step by step. The network with its time settings is in "
                f"{base}; open that file to work on it.")
    return (f"Names of nodes and states, sections, sources, notes, custom fields, arrow marks, arrows for reference and "
            f"scenarios were read back from {base}.")


def written_out(net: Network) -> tuple[Network, list[str]]:
    """The network as another program should get it. Other programs do not know this program's time steps,
    so a network that uses them is written out with every step as its own node; they then work out the same
    numbers (findings are not written and have to be entered there)."""
    from ..core import timesteps as TS
    t = TS.time_settings(net)
    if t["steps"] > 0 and TS.changing(net):
        u, _index = TS.unroll(net)
        return u, [f"Time steps: the {t['steps']} steps were written out, each as its own node (named “…, "
                   f"{TS.step_label(net, 0)}” and so on), so the other program works out the same numbers. Findings are "
                   f"not part of the file: enter them there on the node of the step they belong to."]
    return net, []


def save(net: Network, path: str, companion: bool = True) -> list[str]:
    """Save in the format given by the file extension. Returns notes about anything the format
    could not hold."""
    ext = os.path.splitext(path)[1]
    low = ext.lower()
    from . import native, xdsl, hugin, bif, netica, misc, code, excel
    notes: list[str] = []
    if low == ".xlsx":
        return excel.save(net, path)
    if low == ".dwm":
        native.save(net, path)
        return notes
    if low == ".json":
        native.save_json(net, path)
        return notes
    whole = net                         # the companion file keeps the network as it is drawn
    net, time_notes = written_out(net)
    if low == ".xdsl":
        notes = xdsl.save(net, path)
    elif low == ".net":
        notes = hugin.save(net, path)
    elif low == ".bif":
        notes = bif.save(net, path)
    elif low in (".xml", ".xmlbif"):
        notes = bif.save_xml(net, path)
    elif low in (".dne", ".dnet"):
        notes = netica.save(net, path)
    elif low == ".uai":
        notes = misc.save_uai(net, path)
    elif low == ".graphml":
        notes = misc.save_graphml(net, path)
    elif low in (".dot", ".gv"):
        notes = misc.save_dot(net, path)
    elif low == ".py":
        notes = code.save_python(net, path)
    elif low == ".r":
        notes = code.save_r(net, path)
    else:
        raise ModelError(f"Don't know how to save as {ext}")
    notes = time_notes + list(notes)
    if companion and _has_embedded(whole):
        side = os.path.splitext(path)[0] + ".info.json"
        native.save_json(whole, side)
        notes.append(f"Sources, figures' captions, custom fields, arrow marks, test cases and time settings do not fit in "
                     f"this format; they were written to {os.path.basename(side)}.")
    return notes


def _has_embedded(net: Network) -> bool:
    holders = [net] + list(net.nodes.values()) + list(net.arcs.values())
    if any(h.sources or h.attachments or h.custom or h.notes for h in holders):
        return True
    if any(a.confounding or a.maybe for a in net.arcs.values()) or any(c.expect for c in net.cases):
        return True
    return bool(net.settings.get("time")) or any(n.time or n.later_of for n in net.nodes.values())
