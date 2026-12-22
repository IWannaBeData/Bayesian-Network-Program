"""Automatic layout: parents above children, in layers (a light Sugiyama-style pass)."""
from __future__ import annotations

import heapq
import math

from .model import Network


def auto_layout(net: Network, ids=None, dx: float = 190.0, dy: float = 150.0, origin=(100.0, 80.0),
                sizes: dict | None = None):
    """Place boxes in layers, parents above children. With no `ids`, every level of the network is laid out
    on its own: the nodes of a section together with the sections inside it. `ids` may name nodes and,
    written as "@id", sections; they must then belong to one level."""
    if ids is None:
        levels: dict[str, list[str]] = {}
        for n in net.nodes.values():
            levels.setdefault(n.submodel, []).append(n.id)
        for sub in net.submodels.values():
            levels.setdefault(sub.parent, []).append("@" + sub.id)
        for members in levels.values():
            _layout(net, members, dx, dy, origin, sizes)
        return
    _layout(net, list(ids), dx, dy, origin, sizes)


def spread(net: Network) -> int:
    """Give a place to boxes that came without one, such as sections a workbook only names. A level whose boxes all lie
    on one point is laid out afresh; a single box that hides another exactly moves to a free spot. Returns how many moved."""
    levels: dict[str, list] = {}
    for n in net.nodes.values():
        levels.setdefault(n.submodel, []).append((n.id, n))
    for sub in net.submodels.values():
        levels.setdefault(sub.parent, []).append(("@" + sub.id, sub))
    moved = 0
    for up, boxes in levels.items():
        spots = {(b.x, b.y) for _i, b in boxes}
        if len(boxes) < 2 or len(spots) == len(boxes):
            continue
        if len(spots) == 1:
            _layout(net, [i for i, _b in boxes], 190.0, 150.0, (100.0, 80.0), None)
            moved += len(boxes)
            continue
        if len(boxes) > 2000:
            continue                                    # a free spot is looked for box by box
        seen = set()
        for _i, b in boxes:
            if (b.x, b.y) in seen:
                b.x, b.y = free_spot(net, b.x, b.y, up)
                moved += 1
            seen.add((b.x, b.y))
    return moved


def free_spot(net: Network, x: float, y: float, submodel: str = "", w: float = 190.0, h: float = 130.0,
              skip=()) -> tuple[float, float]:
    """The place nearest to (x, y) where a new box covers no box that is there already."""
    taken = [(n.x, n.y) for n in net.nodes.values() if n.submodel == submodel and n.id not in skip]
    taken += [(m.x, m.y) for m in net.submodels.values() if m.parent == submodel]

    def clear(px, py):
        return all(abs(px - tx) >= w or abs(py - ty) >= h for tx, ty in taken)
    if clear(x, y):
        return x, y
    for ring in range(1, 40):
        for sx, sy in ((1, 0), (-1, 0), (0, -1), (0, 1), (1, -1), (-1, -1), (1, 1), (-1, 1)):
            px, py = x + sx * ring * w * 0.55, y + sy * ring * h * 0.55
            if clear(px, py):
                return px, py
    return x, y


def _item_edges(net: Network, members) -> dict:
    """For boxes of one level, which boxes point at each: an arrow that ends inside a section counts for the section."""
    mset = set(members)
    view = None
    for i in members:
        view = net.submodels[i[1:]].parent if i.startswith("@") else net.nodes[i].submodel
        break
    parents = {i: [] for i in members}
    if not any(i.startswith("@") for i in members):
        for i in members:
            parents[i] = [p for p in net.nodes[i].parents if p in mset]
        return parents
    for a in net.arcs.values():
        if not a.used:
            continue
        p, c = net.top_container(a.parent, view or ""), net.top_container(a.child, view or "")
        if p in mset and c in mset and p != c and p not in parents[c]:
            parents[c].append(p)
    return parents


def _with_reference(net: Network, members, parents: dict) -> dict:
    """The arrows of `parents` and those kept for reference, without the reference ones that would close a loop.
    A web of studies is mostly reference arrows, and boxes they join belong together on the page."""
    mset = set(members)
    view = next(iter(net.submodels[i[1:]].parent if i.startswith("@") else net.nodes[i].submodel for i in members), "")
    plain = not any(i.startswith("@") for i in members)
    extra: dict[str, list] = {i: [] for i in members}
    for a in net.arcs.values():
        if a.used:
            continue
        p, c = (a.parent, a.child) if plain else (net.top_container(a.parent, view), net.top_container(a.child, view))
        if p in mset and c in mset and p != c and p not in parents[c] and p not in extra[c]:
            extra[c].append(p)
    if not any(extra.values()):
        return parents
    hard = {i: len(parents[i]) for i in members}
    soft = {i: len(extra[i]) for i in members}
    below: dict[str, list] = {i: [] for i in members}
    for c in members:
        for p in parents[c]:
            below[p].append((c, True))
        for p in extra[c]:
            below[p].append((c, False))
    ready = [(soft[i], k, i) for k, i in enumerate(members) if not hard[i]]
    heapq.heapify(ready)
    number = {i: k for k, i in enumerate(members)}
    place = {}
    while ready:
        s, _k, i = heapq.heappop(ready)
        if i in place or s != soft[i]:
            continue                        # its count went down since: a newer entry is waiting
        place[i] = len(place)
        for c, used in below[i]:
            if c in place:
                continue
            if used:
                hard[c] -= 1
            else:
                soft[c] -= 1
            if not hard[c]:
                heapq.heappush(ready, (soft[c], number[c], c))
    last = len(members)
    return {c: parents[c] + [p for p in extra[c] if place.get(p, last) < place.get(c, last)] for c in members}


def _pieces(members, parents) -> list[list]:
    """The members in groups that no arrow joins, the biggest group first."""
    near = {i: [] for i in members}
    for c in members:
        for p in parents[c]:
            near[c].append(p)
            near[p].append(c)
    seen, out = set(), []
    for i in members:
        if i in seen:
            continue
        seen.add(i)
        group = [i]
        for j in group:
            for k in near[j]:
                if k not in seen:
                    seen.add(k)
                    group.append(k)
        out.append(group)
    out.sort(key=lambda g: -len(g))
    return out


def _layout(net, members, dx, dy, origin, sizes):
    if not members:
        return
    members = list(dict.fromkeys(members))
    used = _item_edges(net, members)
    parents = _with_reference(net, members, used)

    def box(i):
        return net.submodels[i[1:]] if i.startswith("@") else net.nodes[i]

    def layers(g, start):
        _layers(net, g, {i: parents[i] for i in g}, dx, dy, start)
        if parents is not used and len(g) > 40:
            across, down = max(box(i).x for i in g) - min(box(i).x for i in g), max(box(i).y for i in g) - min(box(i).y for i in g)
            if down > 3 * across + 4 * dy:      # reference arrows every which way make one tall tower: leave them out
                _layers(net, g, {i: used[i] for i in g}, dx, dy, start)
    groups = _pieces(members, parents)
    if len(groups) == 1 or len(members) <= 12:
        layers(members, origin)
        return
    # Separate pieces side by side in rows, about as wide as a window is for its height.

    def title(i):
        return box(i).name.lower()
    singles = sorted((g[0] for g in groups if len(g) == 1), key=title)
    blocks = []
    for g in groups:
        if len(g) == 1:
            continue
        layers(g, (0.0, 0.0))
        x0, y0 = min(box(i).x for i in g), min(box(i).y for i in g)
        for i in g:
            box(i).x -= x0
            box(i).y -= y0
        blocks.append((g, max(box(i).x for i in g) + dx, max(box(i).y for i in g) + dy))
    area = sum(w * h for _g, w, h in blocks) + len(singles) * dx * dy
    wide = max([(area * 2.0) ** 0.5, 4 * dx] + [w for _g, w, _h in blocks])
    x = y = tall = 0.0
    for g, w, h in sorted(blocks, key=lambda b: -b[2]):
        if x and x + w > wide:
            x, y, tall = 0.0, y + tall + dy * 0.3, 0.0
        for i in g:
            box(i).x += origin[0] + x
            box(i).y += origin[1] + y
        x += w + dx * 0.3
        tall = max(tall, h)
    if blocks:
        y += tall + dy * 0.3
    per = max(1, int(wide // dx))
    for k, i in enumerate(singles):
        box(i).x, box(i).y = origin[0] + (k % per) * dx, origin[1] + y + (k // per) * dy


def _layers(net, members, parents, dx, dy, origin):

    def title(i):
        return (net.submodels[i[1:]].name if i.startswith("@") else net.nodes[i].name).lower()

    def place(i, x, y):
        box = net.submodels[i[1:]] if i.startswith("@") else net.nodes[i]
        box.x, box.y = x, y
    children = {i: [] for i in members}
    for i in members:
        for p in parents[i]:
            children[p].append(i)
    layer = {}

    def depth(i, stack=()):
        if i in layer:
            return layer[i]
        d = 0
        for p in parents[i]:
            if p not in stack:
                d = max(d, depth(p, stack + (i,)) + 1)
        layer[i] = d
        return d

    import sys
    old = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old, 10000))
    try:
        for i in members:
            depth(i)
    finally:
        sys.setrecursionlimit(old)
    # pull parents down next to their first child so long arrows shrink
    for i in sorted(members, key=lambda k: -layer[k]):
        if children[i]:
            layer[i] = max(layer[i], min(layer[c] for c in children[i]) - 1)
    rows = {}
    for i in members:
        rows.setdefault(layer[i], []).append(i)
    order = {}
    for d in sorted(rows):
        row = rows[d]
        if d == min(rows):
            row.sort(key=lambda k: (-len(children[k]), title(k)))
        for k, i in enumerate(row):
            order[i] = k
    # barycenter sweeps to reduce crossings
    for sweep in range(6):
        seq = sorted(rows) if sweep % 2 == 0 else sorted(rows, reverse=True)
        for d in seq:
            row = rows[d]

            def bary(i):
                nb = parents[i] if sweep % 2 == 0 else children[i]
                nb = [x for x in nb if x in order]
                return sum(order[x] for x in nb) / len(nb) if nb else order[i]
            row.sort(key=bary)
            for k, i in enumerate(row):
                order[i] = k
    lines = []
    widest = max(len(r) for r in rows.values())
    max_per_row = max(8, int(widest ** 0.5 * 2)) if widest > 16 else widest
    y = origin[1]
    for d in sorted(rows):
        row = rows[d]
        chunks = [row[k:k + max_per_row] for k in range(0, len(row), max_per_row)]
        for chunk in chunks:
            width = (len(chunk) - 1) * dx
            full = (min(widest, max_per_row) - 1) * dx
            x0 = origin[0] + (full - width) / 2
            for k, i in enumerate(chunk):
                place(i, x0 + k * dx, y + (dy * 0.18 if len(chunk) > 6 and k % 2 else 0))
            lines.append(chunk)
            y += dy
    _clear_long_arrows(net, members, parents, lines, dx)


def _clear_long_arrows(net, members, parents, lines, dx):
    """An arrow that skips a row can run straight through a box of that row (C -> A -> B with C -> B, all in
    one column, looks like a plain chain). Rows are slid sideways by half a box until no arrow is hidden."""
    if len(members) > 400 or len(lines) < 3:
        return

    def box(i):
        return net.submodels[i[1:]] if i.startswith("@") else net.nodes[i]
    row_of = {i: r for r, line in enumerate(lines) for i in line}
    long_ = [(p, c) for c in members for p in parents[c] if abs(row_of[c] - row_of[p]) > 1]
    if not long_:
        return

    def hidden():
        n = 0
        for p, c in long_:
            a, b = box(p), box(c)
            lo, hi = sorted((row_of[p], row_of[c]))
            for r in range(lo + 1, hi):
                for i in lines[r]:
                    m = box(i)
                    if b.y == a.y:
                        continue
                    x = a.x + (b.x - a.x) * (m.y - a.y) / (b.y - a.y)
                    if abs(x - m.x) < dx * 0.42:
                        n += 1
        return n
    now = hidden()
    for _ in range(2 * len(lines)):
        if not now:
            return
        best = None
        for r, line in enumerate(lines):
            for step in (dx / 2, -dx / 2):
                for i in line:
                    box(i).x += step
                got = hidden()
                for i in line:
                    box(i).x -= step
                if got < now and (best is None or got < best[0]):
                    best = (got, r, step)
        if best is None:
            return
        now = best[0]
        for i in lines[best[1]]:
            box(i).x += best[2]


def spring_layout(ids: list[str], edges: list[tuple], dx: float = 230.0, dy: float = 130.0, origin=(120.0, 100.0),
                  iterations: int = 120, seed: int = 3) -> dict[str, tuple]:
    """Positions for a web that has no clear direction (for example a draft made of reference-only arrows):
    connected nodes pull together, all nodes push apart. Returns {id: (x, y)}."""
    import numpy as np
    n = len(ids)
    if n == 0:
        return {}
    if n == 1:
        return {ids[0]: (origin[0], origin[1])}
    index = {v: i for i, v in enumerate(ids)}
    pairs = np.array([(index[a], index[b]) for a, b in edges if a in index and b in index and a != b], dtype=np.int64)
    rng = np.random.default_rng(seed)
    side = math.sqrt(n)
    pos = rng.random((n, 2)) * side
    k = 1.0
    t = side / 6
    for it in range(iterations if n <= 1500 else 40):
        delta = pos[:, None, :] - pos[None, :, :]
        dist = np.sqrt((delta ** 2).sum(axis=2))
        np.fill_diagonal(dist, 1.0)
        dist = np.maximum(dist, 0.05)
        disp = (delta / dist[:, :, None] * (k * k / dist)[:, :, None]).sum(axis=1)
        if len(pairs):
            d = pos[pairs[:, 0]] - pos[pairs[:, 1]]
            dl = np.maximum(np.sqrt((d ** 2).sum(axis=1)), 0.05)
            f = d / dl[:, None] * (dl * dl / k)[:, None]
            np.add.at(disp, pairs[:, 0], -f)
            np.add.at(disp, pairs[:, 1], f)
        disp -= (pos - pos.mean(axis=0)) * 0.05          # mild pull to the center keeps loose nodes near
        length = np.maximum(np.sqrt((disp ** 2).sum(axis=1)), 1e-9)
        pos += disp / length[:, None] * np.minimum(length, t)[:, None]
        t *= 0.96
    pos -= pos.min(axis=0)
    # snap to a grid so boxes never overlap: sort into columns by x, then spread by y
    scale = pos.max(axis=0)
    scale[scale == 0] = 1.0
    cols = max(1, int(math.ceil(math.sqrt(n * 1.6))))
    rows = int(math.ceil(n / cols))
    gx = np.clip((pos[:, 0] / scale[0] * (cols - 1)).round().astype(int), 0, cols - 1)
    taken = {}
    out = {}
    order = np.argsort(pos[:, 1])
    for i in order:
        c = int(gx[i])
        r = int(round(pos[i, 1] / scale[1] * (rows - 1)))
        step = 0
        while True:                                   # nearest free cell
            found = None
            for dc in range(-step, step + 1):
                for dr in range(-step, step + 1):
                    if max(abs(dc), abs(dr)) != step:
                        continue
                    cc, rr = c + dc, r + dr
                    if cc < 0 or rr < 0:
                        continue
                    if (cc, rr) not in taken:
                        found = (cc, rr)
                        break
                if found:
                    break
            if found:
                break
            step += 1
        taken[found] = ids[i]
        out[ids[i]] = (origin[0] + found[0] * dx, origin[1] + found[1] * dy)
    return out
