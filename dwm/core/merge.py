"""Bringing networks together and taking parts out.

merge_network    adds the contents of another network to this one. Nodes are matched by identifier: a node
                 that both networks have is kept as it is here and only gains the other one's sources, figures,
                 tags and custom fields. Nodes that only the other network has come over with their tables.
extract_network  a copy of the network that keeps only the chosen nodes.
"""
from __future__ import annotations

from .model import Arc, DECISION, CHANCE, DEF_TABLE, Network, Node, Submodel, TextBox


def _merge_info(mine, theirs) -> int:
    """Add embedded information that `mine` does not have yet. Returns how many sources were added."""
    added = 0
    have = {s.uid for s in mine.sources} | {(s.citation, s.measure, s.value, s.location) for s in mine.sources}
    for s in theirs.sources:
        if s.uid in have or (s.citation, s.measure, s.value, s.location) in have:
            continue
        mine.sources.append(type(s).from_dict(s.to_dict()))
        added += 1
    blobs = {(a.blob, a.name) for a in mine.attachments}
    for a in theirs.attachments:
        if (a.blob, a.name) not in blobs:
            mine.attachments.append(type(a).from_dict(a.to_dict()))
    for t in theirs.tags:
        if t not in mine.tags:
            mine.tags.append(t)
    for k, v in theirs.custom.items():
        mine.custom.setdefault(k, v)
    return added


def merge_network(net: Network, other: Network) -> dict:
    """Merge `other` into `net` (which is changed in place). Returns a report:

        added       identifiers of nodes that came over
        matched     identifiers that both had (kept as they are in `net`)
        arcs        number of arrows added that the math uses
        reference   (parent, child) arrows added as reference-only, because the child already had its own table here
        sources     number of sources added to matched nodes and arrows
        reset       new nodes whose table was reset because a parent has different states here
        submodels   number of sections added
    """
    rep = {"added": [], "matched": [], "arcs": 0, "reference": [], "sources": 0, "reset": [], "submodels": 0}
    for key, data in other.blobs.items():
        net.blobs.setdefault(key, data)
    for tag, color in other.tag_colors.items():
        net.tag_colors.setdefault(tag, color)

    # where the newcomers go: to the right of what each section already holds
    def right_edge(container: str) -> float | None:
        xs = [n.x for n in net.nodes.values() if n.submodel == container]
        xs += [s.x for s in net.submodels.values() if s.parent == container]
        return max(xs) if xs else None

    new_nodes = [n for nid, n in other.nodes.items() if nid not in net.nodes]
    new_subs = [s for sid, s in other.submodels.items() if sid not in net.submodels]
    shift: dict[str, float] = {}
    for container in {n.submodel for n in new_nodes} | {s.parent for s in new_subs}:
        if container and container not in net.submodels:
            continue                    # a section that comes over whole keeps its own arrangement
        edge = right_edge(container)
        xs = [n.x for n in new_nodes if n.submodel == container] + [s.x for s in new_subs if s.parent == container]
        shift[container] = (edge + 260.0 - min(xs)) if edge is not None and xs else 0.0

    # sections, parents before children
    def depth(s):
        return len(other.submodel_path(s.id))
    for s in sorted(new_subs, key=depth):
        c = Submodel.from_dict(s.to_dict())
        if c.parent and c.parent not in net.submodels:
            c.parent = ""
        c.x += shift.get(c.parent, 0.0)
        net.submodels[c.id] = c
        rep["submodels"] += 1
    for sid, s in other.submodels.items():
        if sid in net.submodels and s not in new_subs:
            rep["sources"] += _merge_info(net.submodels[sid], s)

    # nodes that both have
    for nid, o in other.nodes.items():
        if nid in net.nodes:
            rep["matched"].append(nid)
            rep["sources"] += _merge_info(net.nodes[nid], o)

    # nodes only the other one has
    for o in new_nodes:
        n = Node.from_dict(o.to_dict())
        if n.submodel and n.submodel not in net.submodels:
            n.submodel = ""
        n.x += shift.get(n.submodel, 0.0)
        net.nodes[n.id] = n
        rep["added"].append(n.id)
    net._children = None
    for nid in rep["added"]:
        n = net.nodes[nid]
        for p in list(n.parents):
            if p not in net.nodes:
                net._detach_parent(n, p)
        fits = True
        if n.kind != DECISION and n.table is not None:
            cards = net.parent_cards(n)
            shape = cards + ((n.n,) if n.kind == CHANCE else ())
            fits = tuple(n.table.shape) == tuple(shape)
            for p in n.parents:                 # the same parent may have its states in another order here
                if fits and p in rep["matched"] and p in other.nodes:
                    fits = net.fit_parent_states(n, p, other.nodes[p].state_names)
        if not fits:
            net._reset_table(n)
            n.def_type, n.noisy, n.effects, n.expression, n.param_sources = DEF_TABLE, None, None, "", {}
            rep["reset"].append(nid)
        for p in n.parents:
            theirs = other.arcs.get((p, nid))
            a = Arc.from_dict(theirs.to_dict()) if theirs is not None else Arc(p, nid)
            a.used = True
            net.arcs[(p, nid)] = a
            rep["arcs"] += 1

    # arrows of the other network that end at a node we already had, and its reference-only arrows
    for (p, c), theirs in other.arcs.items():
        if p not in net.nodes or c not in net.nodes:
            continue
        mine = net.arcs.get((p, c))
        if mine is not None:
            if c not in rep["added"]:
                rep["sources"] += _merge_info(mine, theirs)
            continue
        if (c, p) in net.arcs:
            continue                    # the same pair, pointing the other way here
        a = Arc.from_dict(theirs.to_dict())
        a.used = False
        net.arcs[(p, c)] = a
        rep["reference"].append((p, c))

    for t in other.textboxes:
        if all(t.uid != mine.uid for mine in net.textboxes) and (not t.submodel or t.submodel in net.submodels):
            c = TextBox.from_dict(t.to_dict())
            c.x += shift.get(c.submodel, 0.0)
            net.textboxes.append(c)
    net._children = None
    net.touch_structure()
    return rep


def extract_network(net: Network, node_ids, name: str | None = None) -> Network:
    """A new network with only `node_ids` (and the sections that hold them). A kept node that had a parent
    outside the selection loses that parent: its table is averaged over the removed parent's states."""
    keep = {i for i in node_ids if i in net.nodes}
    out = net.copy()
    out.name = name or net.name
    out.evidence = {k: v for k, v in out.evidence.items() if k in keep}
    out.cases = []
    for nid in [i for i in list(out.nodes) if i not in keep]:
        out.remove_node(nid)
    used = set()
    for n in out.nodes.values():
        used.update(out.submodel_path(n.submodel))
    for sid in [s for s in list(out.submodels) if s not in used]:
        if sid in out.submodels:
            out.remove_submodel(sid, delete_contents=False)
    out.textboxes = [t for t in out.textboxes if not t.submodel or t.submodel in out.submodels]
    live = set(out.used_blobs())
    out.blobs = {k: v for k, v in out.blobs.items() if k in live}
    out.touch_structure()
    return out
