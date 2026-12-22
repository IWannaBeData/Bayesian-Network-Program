"""Where the arrows run: straight pieces with square corners, out of the side of one box and into the side of the other.

Arrows into the same side of a box share its entry point and the upright piece before it, so ten causes of one node look
like one comb and not like a fan. Boxes with a single arrow coming in are the teeth of a comb of the box it comes from.
Every other arrow has a place of its own, so each can be followed from end to end. An arrow that would run through a
third box goes around it, through the space between two rows.

Rectangles are (left, top, right, bottom)."""
from __future__ import annotations

import numpy as np

GAP = 20.0              # boxes closer than this sideways have no room for an arrow between them
TRUNK = 19.0            # from the upright piece to the box the arrow goes into: room for the head
LANE = 9.0              # between two upright pieces side by side
SLOT = 13.0             # between two arrows on one side of a box
AIR = 6.0               # what an arrow keeps from a box it passes
L, R = -1, 1


def hits(rects: np.ndarray, lines: np.ndarray) -> np.ndarray:
    """Which rectangles does each straight line (x1, y1, x2, y2) run through? rects x lines."""
    t0, t1 = np.zeros((len(rects), len(lines))), np.ones((len(rects), len(lines)))
    for k in (0, 1):
        lo, hi, start = rects[:, k, None], rects[:, k + 2, None], lines[None, :, k]
        step = lines[None, :, k + 2] - start
        step = np.where(np.abs(step) < 1e-9, 1e-9, step)
        u, v = (lo - start) / step, (hi - start) / step
        t0, t1 = np.maximum(t0, np.minimum(u, v)), np.minimum(t1, np.maximum(u, v))
    return t0 <= t1


def sides(a, b, prefer: int = R) -> tuple[int, int]:
    """(side of a the arrow leaves by, side of b it enters by). Boxes above each other use the same side of both."""
    if b[0] - a[2] >= GAP:
        return R, L
    if a[0] - b[2] >= GAP:
        return L, R
    return prefer, prefer


def x_of(box, side: int) -> float:
    return box[2] if side == R else box[0]


def bend_x(a, b, s1: int, s2: int, trunk: float, early: bool = False) -> float:
    """Where the upright piece of an arrow stands when nothing is in the way: near the box it enters, or (`early`)
    near the one it leaves."""
    x1, x2 = x_of(a, s1), x_of(b, s2)
    if s1 == s2:
        return (max(x1, x2) + trunk) if s1 == R else (min(x1, x2) - trunk)
    if abs(x2 - x1) - trunk < 8:
        return (x1 + x2) / 2
    return x1 + s1 * trunk if early else x2 + s2 * trunk


def tidy(points: list) -> list:
    """The same line without double points and without corners that are none."""
    out: list = []
    for q in points:
        q = (float(q[0]), float(q[1]))
        if out and abs(out[-1][0] - q[0]) < 0.01 and abs(out[-1][1] - q[1]) < 0.01:
            continue
        if len(out) > 1:
            (ax, ay), (bx, by) = out[-2], out[-1]
            if (abs(ax - bx) < 0.01 and abs(bx - q[0]) < 0.01) or (abs(ay - by) < 0.01 and abs(by - q[1]) < 0.01):
                out[-1] = q
                continue
        out.append(q)
    return out


class Way:
    """How one arrow runs, in terms of its two boxes, so that it can follow them while one is dragged."""
    __slots__ = ("s1", "s2", "off1", "off2", "trunk", "early", "around", "at")

    def __init__(self, s1: int = 0, s2: int = 0, off1: float = 0.0, off2: float = 0.0, trunk: float = TRUNK):
        self.s1, self.s2, self.off1, self.off2, self.trunk = s1, s2, off1, off2, trunk
        self.early = False              # the upright piece belongs to the comb of the box it leaves
        self.around = None              # the corners of a way around other boxes, good only for `at`
        self.at = None                  # the two rectangles `around` was found for

    def points(self, a, b) -> list:
        if self.around is not None and self.at == (a, b):
            return self.around
        s1, s2 = sides(a, b, self.s1 if self.s1 and self.s1 == self.s2 else R)
        same = (s1, s2) == (self.s1, self.s2)
        y1 = (a[1] + a[3]) / 2 + (self.off1 if same else 0.0)
        y2 = (b[1] + b[3]) / 2 + (self.off2 if same else 0.0)
        x = bend_x(a, b, s1, s2, self.trunk if same else TRUNK, self.early)
        return tidy([(x_of(a, s1), y1), (x, y1), (x, y2), (x_of(b, s2), y2)])


def _spread(count: int, height: float) -> list:
    step = min(SLOT, (height - 14.0) / max(1, count - 1)) if count > 1 else 0.0
    return [(k - (count - 1) / 2) * max(step, 0.0) for k in range(count)]


def _length(points) -> float:
    return sum(abs(p[0] - q[0]) + abs(p[1] - q[1]) for p, q in zip(points, points[1:]))


def _solid(boxes: dict, a: str, b: str, keys: dict, rects: np.ndarray) -> np.ndarray:
    """What an arrow from a to b must not touch: the other boxes with some air, and the inside of its own two."""
    out = rects + np.array([-AIR, -AIR, AIR, AIR])
    for k in (a, b):
        out[keys[k]] = rects[keys[k]] + np.array([1.5, 1.5, -1.5, -1.5])
    return out


def _segments(points) -> np.ndarray:
    return np.array([(*p, *q) for p, q in zip(points, points[1:])], dtype=float).reshape(-1, 4)


def _shared(x: np.ndarray, others: np.ndarray) -> np.ndarray:
    """How far each line of `x` lies on top of (or right next to) lines of other arrows."""
    if not len(others) or not len(x):
        return np.zeros(len(x))
    total = np.zeros(len(x))
    for along, across in ((0, 1), (1, 0)):
        mine = np.abs(x[:, across] - x[:, across + 2]) < 0.01
        theirs = others[np.abs(others[:, across] - others[:, across + 2]) < 0.01]
        if not mine.any() or not len(theirs):
            continue
        near = np.abs(x[:, None, across] - theirs[None, :, across]) < 5.0
        lo = np.maximum(np.minimum(x[:, along], x[:, along + 2])[:, None], np.minimum(theirs[:, along], theirs[:, along + 2])[None])
        hi = np.minimum(np.maximum(x[:, along], x[:, along + 2])[:, None], np.maximum(theirs[:, along], theirs[:, along + 2])[None])
        total += np.where(mine, (np.clip(hi - lo, 0, None) * near).sum(axis=1), 0.0)
    return total


def plan(boxes: dict, arrows: list, look_around: bool = True, narrow=()) -> list:
    """A Way for each arrow (from, to). `boxes` holds the rectangles; those named in `narrow` have a point for a side,
    where all arrows meet. Without `look_around` (very large networks) no way around other boxes is looked for."""
    keys = {k: i for i, k in enumerate(boxes)}
    rects = np.array([boxes[k] for k in boxes], dtype=float).reshape(-1, 4)
    ways = [Way() for _ in arrows]

    # which sides
    for w, (a, b) in zip(ways, arrows):
        ra, rb = boxes[a], boxes[b]
        w.s1, w.s2 = sides(ra, rb)
        if w.s1 == w.s2:
            best = None
            for s in (R, L):
                x = bend_x(ra, rb, s, s, TRUNK)
                ya, yb = (ra[1] + ra[3]) / 2, (rb[1] + rb[3]) / 2
                pts = [(x_of(ra, s), ya), (x, ya), (x, yb), (x_of(rb, s), yb)]
                cost = _length(pts) + (0.5 if s == L else 0.0)
                if look_around:
                    cost += 400.0 * int(hits(_solid(boxes, a, b, keys, rects), _segments(pts)).any(axis=1).sum())
                if best is None or cost < best[0]:
                    best = (cost, s)
            w.s1 = w.s2 = best[1]

    # who shares a comb with whom
    ins: dict = {}
    outs: dict = {}
    for w, (a, b) in zip(ways, arrows):
        ins.setdefault((b, w.s2), []).append((w, a))
    for w, (a, b) in zip(ways, arrows):
        if w.s1 != w.s2 and len(ins[(b, w.s2)]) == 1:
            outs.setdefault((a, w.s1), []).append((w, b))
    for key, group in list(outs.items()):
        if len(group) < 2:
            del outs[key]
        for w, _b in group:
            w.early = len(group) > 1

    # a place for each on its side: one for everything that comes in, one for the comb that goes out, one for each other
    there: dict = {}
    for w, (a, b) in zip(ways, arrows):
        ya, yb = (boxes[a][1] + boxes[a][3]) / 2, (boxes[b][1] + boxes[b][3]) / 2
        there.setdefault((a, w.s1), []).append((yb, w, b))
        there.setdefault((b, w.s2), []).append((ya, w, None))
    for (key, side), users in there.items():
        height = boxes[key][3] - boxes[key][1]
        incoming = [u for u in users if u[2] is None]
        slots = [(y, 0 if side == R else 1, [w], True) for y, w, to in users if to is not None and not w.early]
        comb = [(y, w) for y, w, to in users if to is not None and w.early]
        if comb:
            slots.append((sum(u[0] for u in comb) / len(comb), 0 if side == R else 1, [u[1] for u in comb], True))
        if incoming:
            slots.append((sum(u[0] for u in incoming) / len(incoming), 1 if side == R else 0, [u[1] for u in incoming], False))
        slots.sort(key=lambda s: s[:2])
        offs = [0.0] * len(slots) if key in narrow else _spread(len(slots), height)
        for off, (_y, _t, group, out) in zip(offs, slots):
            for w in group:
                if out:
                    w.off1 = off
                else:
                    w.off2 = off

    # an arrow between two boxes at (nearly) the same height has no corners
    for w, (a, b) in zip(ways, arrows):
        if w.s1 == w.s2:
            continue
        gap = (boxes[b][1] + boxes[b][3]) / 2 + w.off2 - (boxes[a][1] + boxes[a][3]) / 2 - w.off1
        if not 0 < abs(gap) <= 9:
            continue
        if w.early and b not in narrow and len(there[(b, w.s2)]) == 1:
            w.off2 -= gap
        elif not w.early and a not in narrow and len(there[(a, w.s1)]) == 1 \
                and abs(w.off1 + gap) < (boxes[a][3] - boxes[a][1]) / 2 - 6:
            w.off1 += gap

    # the upright pieces: one for each comb, next to each other where they would lie on one another
    combs = []
    for groups, late in ((ins, True), (outs, False)):
        for (key, side), group in groups.items():
            group = [(w, i) for w, i in group if w.early != late]
            if not group:
                continue
            mid = (boxes[key][1] + boxes[key][3]) / 2
            ys = [mid + (group[0][0].off2 if late else group[0][0].off1)]
            ys += [(boxes[i][1] + boxes[i][3]) / 2 + (w.off1 if late else w.off2) for w, i in group]
            combs.append((max(ys) - min(ys), key, late, group, min(ys), max(ys)))
    combs.sort(key=lambda c: c[0])
    stood: dict = {}
    for tall, key, late, group, lo, hi in combs:
        def upright(t):
            return [bend_x(boxes[i], boxes[key], w.s1, w.s2, t) if late else bend_x(boxes[key], boxes[i], w.s1, w.s2, t, True)
                    for w, i in group]
        if tall < 0.5 and group[0][0].s1 != group[0][0].s2:
            continue
        pick = TRUNK
        if len(combs) <= 3000:
            for k in range(7):
                t = TRUNK + k * LANE
                xs = upright(t)
                free = all(abs(x - at) >= LANE - 1 or hi < lo2 - 4 or lo > hi2 + 4
                           for x in set(xs) for bucket in (int(x // 200) - 1, int(x // 200), int(x // 200) + 1)
                           for at, lo2, hi2 in stood.get(bucket, ()))
                if free:
                    pick = t
                    break
        for (w, _i), x in zip(group, upright(pick)):
            w.trunk = pick
            stood.setdefault(int(x // 200), []).append((x, lo, hi))
    if look_around and arrows:
        _go_around(boxes, arrows, ways, keys, rects)
    return ways


def _search(start, end, s1: int, s2: int, rects: np.ndarray, solid: np.ndarray) -> list:
    """The shortest way with few corners between two ends, along the edges of the boxes and the spaces between them.
    [] when there is none (a box lies right against another)."""
    import heapq
    a, b = (start[0] + s1 * 12.0, start[1]), (end[0] + s2 * TRUNK, end[1])
    air = AIR + 5
    xs = np.array(sorted({a[0], b[0], *(rects[:, 0] - air), *(rects[:, 2] + air)}))
    ys = np.array(sorted({a[1], b[1], *(rects[:, 1] - air), *(rects[:, 3] + air)}))
    if len(xs) * len(ys) > 20000 or hits(solid, np.array([(*start, *a), (*b, *end)])).any():
        return []
    nx, ny = len(xs), len(ys)
    gx, gy = np.meshgrid(xs, ys, indexing="ij")
    level = hits(solid, np.stack([gx[:-1], gy[:-1], gx[1:], gy[1:]], axis=-1).reshape(-1, 4)).any(axis=0).reshape(nx - 1, ny)
    upright = hits(solid, np.stack([gx[:, :-1], gy[:, :-1], gx[:, 1:], gy[:, 1:]], axis=-1).reshape(-1, 4)).any(axis=0).reshape(nx, ny - 1)
    first = (int(np.searchsorted(xs, a[0])), int(np.searchsorted(ys, a[1])))
    last = (int(np.searchsorted(xs, b[0])), int(np.searchsorted(ys, b[1])))
    best, came, queue = {(*first, 0): 0.0}, {}, [(0.0, (*first, 0))]
    while queue:
        cost, at = heapq.heappop(queue)
        i, j, along = at                            # along: 0 = level, 1 = upright
        if cost > best[at]:
            continue
        if (i, j) == last:
            out = [end, b]
            while at in came:
                at = came[at]
                out.append((xs[at[0]], ys[at[1]]))
            return tidy([start, *reversed(out)])
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            u, v = i + di, j + dj
            if not (0 <= u < nx and 0 <= v < ny) or (level[min(i, u), j] if di else upright[i, min(j, v)]):
                continue
            if ((i, j) == first and di == -s1 and at not in came) or ((u, v) == last and di == s2):
                continue                            # never back over the piece that touches a box
            turn = 0 if di else 1
            now = cost + abs(xs[u] - xs[i]) + abs(ys[v] - ys[j]) + (40.0 if turn != along else 0.0) \
                + (40.0 if (u, v) == last and turn else 0.0)
            if now < best.get((u, v, turn), np.inf):
                best[(u, v, turn)], came[(u, v, turn)] = now, at
                heapq.heappush(queue, (now, (u, v, turn)))
    return []


def _through(solid: np.ndarray, found: list) -> np.ndarray:
    """Through how many boxes does each of these lines run?"""
    flat = np.array([(*p, *q) for line in found for p, q in zip(line, line[1:])], dtype=float).reshape(-1, 4)
    owner = np.repeat(np.arange(len(found)), [len(p) - 1 for p in found])
    return np.bincount(owner, hits(solid, flat).sum(axis=0), len(found))


def _go_around(boxes, arrows, ways, keys, rects):
    lines = [w.points(boxes[a], boxes[b]) for w, (a, b) in zip(ways, arrows)]
    segs = [_segments(p) for p in lines]
    leaves, enters = np.array([keys[a] for a, _b in arrows]), np.array([keys[b] for _a, b in arrows])
    early = np.array([w.early for w in ways])
    placed, whose = np.vstack(segs), np.repeat(np.arange(len(segs)), [len(s) for s in segs])
    for i, (w, (a, b)) in enumerate(zip(ways, arrows)):
        solid = _solid(boxes, a, b, keys, rects)
        if not hits(solid, segs[i]).any():
            continue
        ra, rb = boxes[a], boxes[b]
        y1, y2 = (ra[1] + ra[3]) / 2 + w.off1, (rb[1] + rb[3]) / 2 + w.off2
        x1, x2 = x_of(ra, w.s1), x_of(rb, w.s2)
        xt = bend_x(ra, rb, w.s1, w.s2, w.trunk, w.early)
        found = [lines[i]]
        between = (rects[:, 2] > min(x1, x2, xt) - 60) & (rects[:, 0] < max(x1, x2, xt) + 60)
        levels = {y1, y2}
        for r in rects[between]:
            for k in (AIR + 5, AIR + 14, AIR + 23):
                levels.add(float(r[1] - k))
                levels.add(float(r[3] + k))
        middle = (y1 + y2) / 2
        levels = sorted(levels, key=lambda y: abs(y - y1) + abs(y - y2) + 0.01 * abs(y - middle))[:36]
        for y in levels:
            for k in (12.0, 21.0, 30.0):
                xa, xb = (xt, x2 + w.s2 * (k + 7)) if w.early else (x1 + w.s1 * k, xt)
                if w.s1 != w.s2 and (xb - xa) * w.s1 < 0:
                    continue
                found.append(tidy([(x1, y1), (xa, y1), (xa, y), (xb, y), (xb, y2), (x2, y2)]))
        if w.s1 == w.s2:                            # past the boxes in between on the same side
            for r in rects[(rects[:, 3] > min(y1, y2)) & (rects[:, 1] < max(y1, y2))]:
                for k in (AIR + 6, AIR + 15, AIR + 24):
                    x = max(r[2] + k, xt) if w.s1 == R else min(r[0] - k, xt)
                    found.append(tidy([(x1, y1), (x, y1), (x, y2), (x2, y2)]))
        mine = (early == w.early) & ((leaves == keys[a]) if w.early else (enters == keys[b]))
        others = placed[~mine[whose]]
        near = solid[(solid[:, 2] > min(p[0] for f in found for p in f)) & (solid[:, 0] < max(p[0] for f in found for p in f))]
        through, plain = _through(near, found), [_length(p) + 24.0 * len(p) for p in found]
        few = np.argsort(1000.0 * through + plain, kind="stable")[:24]          # only the best are compared with the other arrows
        found, through, plain = [found[k] for k in few], through[few], [plain[k] for k in few]
        every = np.vstack([_segments(p) for p in found])
        owner = np.repeat(np.arange(len(found)), [len(p) - 1 for p in found])
        on_top = np.bincount(owner, _shared(every, others), len(found))
        cost = [1000.0 * through[k] + 3.0 * on_top[k] + plain[k] for k in range(len(found))]
        best = int(np.argmin(cost))
        if through[best]:                           # no single space between rows reaches that far
            longer = _search((x1, y1), (x2, y2), w.s1, w.s2, rects[between], solid)
            if longer:
                found.append(longer)
                best = len(found) - 1
        if found[best] != lines[i]:
            w.around, w.at = found[best], (ra, rb)
            lines[i] = found[best]
            segs[i] = _segments(found[best])
            placed = np.vstack([placed[whose != i], segs[i]])
            whose = np.concatenate([whose[whose != i], np.full(len(segs[i]), i)])
