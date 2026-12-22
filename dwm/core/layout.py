"""Automatic layout: causes on the left, what follows from them to the right, in columns (a light Sugiyama-style pass)."""
from __future__ import annotations

import heapq
import math

from .model import Network


WIDE = 178.0            # an ordinary box
COLUMN = 294.0          # from one column to the next: room for the arrow, its corner and its label
ROW = 110.0             # from one box with two states to the one below it
GROUP_LIMIT = 1500      # a bigger web is not grouped by type


def auto_layout(net: Network, ids=None, dx: float = COLUMN, dy: float = ROW, origin=(100.0, 80.0),
                sizes: dict | None = None):
    """Place boxes in columns, parents to the left of children. With no `ids`, every level of the network is laid out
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
            _layout(net, [i for i, _b in boxes], COLUMN, ROW, (100.0, 80.0), None)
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


def make_room(net: Network) -> bool:
    """Once in the life of a network: when joined boxes that stand side by side are too close for an arrow with its label
    between them, everything moves apart sideways, in proportion. True when something moved."""
    if net.settings.get("roomy"):
        return False
    net.settings["roomy"] = True
    levels: dict[str, list] = {}
    for n in net.nodes.values():
        levels.setdefault(n.submodel, []).append(n)
    for sub in net.submodels.values():
        levels.setdefault(sub.parent, []).append(sub)
    near: dict[str, float] = {}
    for a in net.arcs.values():
        p, c = net.nodes[a.parent], net.nodes[a.child]
        if p.submodel == c.submodel and not a.maybe:
            far = abs(p.x - c.x)
            if far >= WIDE + 8 and far < near.get(p.submodel, COLUMN):
                near[p.submodel] = far
    moved = False
    for up, far in near.items():
        k = min(1.5, COLUMN / far)
        if k > 1.02:
            left = min(b.x for b in levels[up])
            for b in levels[up]:
                b.x = round(left + (b.x - left) * k, 1)
            moved = True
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
        if a.used or a.maybe:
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
        _layers(net, g, {i: parents[i] for i in g}, dx, dy, start, sizes)
        if parents is not used and len(g) > 40:
            across, down = max(box(i).x for i in g) - min(box(i).x for i in g), max(box(i).y for i in g) - min(box(i).y for i in g)
            if across > 3 * down + 4 * dx:      # reference arrows every which way make one long snake: leave them out
                _layers(net, g, {i: used[i] for i in g}, dx, dy, start, sizes)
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
    dx = min(dx, WIDE + 32)                                 # nothing joins these: they stand closer
    per = max(1, int(wide // dx))
    for k, i in enumerate(singles):
        box(i).x, box(i).y = origin[0] + (k % per) * dx, origin[1] + y + (k // per) * dy


def _tall(net, i, sizes) -> float:
    if sizes and i in sizes:
        return float(sizes[i][1])
    return 62.0 if i.startswith("@") else 37.0 + 17.0 * min(10, max(1, net.nodes[i].n))


def _settle(want: list, room: list) -> list:
    """Places in this order, as near to the wanted ones as they get, each at least room[k] after the one before."""
    shift, at = [0.0], 0.0
    for r in room:
        at += r
        shift.append(at)
    blocks: list = []                   # [sum, count]: boxes that push against each other move as one
    for w, d in zip(want, shift):
        blocks.append([w - d, 1])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] >= blocks[-1][0] / blocks[-1][1]:
            s, c = blocks.pop()
            blocks[-1][0] += s
            blocks[-1][1] += c
    out = [s / c for s, c in blocks for _ in range(c)]
    return [v + d for v, d in zip(out, shift)]


def _depths(members, parents, children) -> dict:
    """The column of each box: one further than the last of its parents, and next to its first child."""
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
    return layer


def _layers(net, members, parents, dx, dy, origin, sizes=None):

    def title(i):
        return (net.submodels[i[1:]].name if i.startswith("@") else net.nodes[i].name).lower()

    def place(i, x, y):
        box = net.submodels[i[1:]] if i.startswith("@") else net.nodes[i]
        box.x, box.y = x, y
    children = {i: [] for i in members}
    for i in members:
        for p in parents[i]:
            children[p].append(i)
    layer = _depths(members, parents, children)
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
    widest = max(len(r) for r in rows.values())
    most = max(8, int(widest ** 0.5 * 2)) if widest > 16 else widest
    columns = []
    for d in sorted(rows):
        parts = math.ceil(len(rows[d]) / most)
        size = math.ceil(len(rows[d]) / parts)
        columns += [rows[d][k:k + size] for k in range(0, len(rows[d]), size)]
    tall = {i: _tall(net, i, sizes) for i in members}
    air = dy - 71.0
    room = [[(tall[a] + tall[b]) / 2 + air for a, b in zip(col, col[1:])] for col in columns]
    at = {}
    for col, gaps in zip(columns, room):            # every column centered on the same height
        y = -sum(gaps) / 2
        for i, g in zip(col, gaps + [0.0]):
            at[i] = y
            y += g
    if len(columns) > 1:                            # then each box towards what it is joined to
        for sweep in range(8):
            for col, gaps in (zip(columns, room) if sweep % 2 == 0 else reversed(list(zip(columns, room)))):
                want = []
                for i in col:
                    near = parents[i] if sweep % 2 == 0 else children[i]
                    want.append(sum(at[k] for k in near) / len(near) if near else at[i])
                for i, y in zip(col, _settle(want, gaps)):
                    at[i] = y
    top = min(at[i] - tall[i] / 2 for i in members) + 35.5         # a first box with two states has its middle on the origin
    x, before = origin[0], None
    for col in columns:
        wide = max((float(sizes[i][0]) if sizes and i in sizes else WIDE) for i in col)
        if before is not None:
            x += dx + (wide + before) / 2 - WIDE
        before = wide
        for i in col:
            place(i, round(x, 1), round(origin[1] + at[i] - top, 1))


def by_type(net: Network, ids, kind_of, place, origin=(100.0, 80.0), sizes: dict | None = None, dx: float = COLUMN, dy: float = ROW):
    """Columns with the boxes of one type together: causes on the left as always, and within a column the types one below
    the other in the order of `place`, with room for a name above each. `kind_of(id)` is the type of a box."""
    members = list(dict.fromkeys(ids))
    if not members:
        return

    def box(i):
        return net.submodels[i[1:]] if i.startswith("@") else net.nodes[i]
    parents = _with_reference(net, members, _item_edges(net, members))
    children = {i: [] for i in members}
    for i in members:
        for p in parents[i]:
            children[p].append(i)
    layer = _depths(members, parents, children)
    tall = {i: _tall(net, i, sizes) for i in members}
    wide = max([WIDE] + [float(sizes[i][0]) for i in members if sizes and i in sizes])
    air, head, side = dy - 71.0, 46.0, wide + 40.0
    rows: dict[int, dict] = {}
    for i in members:
        rows.setdefault(layer[i], {}).setdefault(kind_of(i), []).append(i)

    def stack(block):
        return sum(tall[i] + air for i in block) - air
    total = {d: sum(stack(g) + head for g in groups.values()) for d, groups in rows.items()}
    most = max(8 * dy, (sum(total.values()) * 0.62 * dx) ** 0.5)     # about as high as a window is for its width
    x = origin[0]
    for d in sorted(rows):
        lanes, height = [[]], 0.0                       # side by side, each a list of (blocks next to each other)
        for t in sorted(rows[d], key=place):
            group = sorted(rows[d][t], key=lambda i: box(i).name.lower())
            parts = max(1, math.ceil(stack(group) / most))
            per = math.ceil(len(group) / parts)
            block = [group[k:k + per] for k in range(0, len(group), per)]
            h = max(stack(b) for b in block) + head
            if lanes[-1] and height + h > most * 1.12:
                lanes.append([])
                height = 0.0
            lanes[-1].append((block, h))
            height += h
        for lane in lanes:
            y = -sum(h for _b, h in lane) / 2
            for block, h in lane:
                for k, part in enumerate(block):
                    at = y + head
                    for i in part:
                        box(i).x, box(i).y = round(x + k * side, 1), round(at + tall[i] / 2, 1)
                        at += tall[i] + air
                y += h
            x += (max(len(b) for b, _h in lane) - 1) * side + wide + 60.0
        x += dx - wide - 60.0 + 26.0                    # room for the arrows between this column and the next
    top = min(box(i).y - tall[i] / 2 for i in members)
    for i in members:
        box(i).y = round(box(i).y - top + origin[1], 1)


def clusters(net: Network, at: dict, kinds: dict) -> list[tuple[str, list]]:
    """Boxes of one type that stand together. `at` gives (x, y, height). Boxes joined by an arrow are never in one group:
    a cause and what follows from it stay apart. -> (type, ids)"""
    by: dict[str, list] = {}
    for i, t in kinds.items():
        if t:
            by.setdefault(t, []).append(i)
    joined = {(a.parent, a.child) for a in net.arcs.values() if not a.maybe}
    out = []
    for t, ids in by.items():
        ids.sort(key=lambda i: (at[i][0], at[i][1]))
        up = {i: i for i in ids}

        def root(i):
            while up[i] != i:
                up[i] = up[up[i]]
                i = up[i]
            return i
        for k, i in enumerate(ids):
            for j in ids[k + 1:]:
                if at[j][0] - at[i][0] > COLUMN - 20:
                    break
                near = (abs(at[i][0] - at[j][0]) < WIDE and abs(at[i][1] - at[j][1]) < (at[i][2] + at[j][2]) / 2 + ROW * 0.8
                        or abs(at[i][1] - at[j][1]) < ROW * 0.7)
                if near and (i, j) not in joined and (j, i) not in joined:
                    up[root(j)] = root(i)
        groups: dict = {}
        for i in ids:
            groups.setdefault(root(i), []).append(i)
        out += [(t, g) for g in groups.values()]
    return out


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
