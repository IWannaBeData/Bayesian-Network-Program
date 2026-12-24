"""Where the lines of the Playground run: level and upright, out of the side of one box and into the side of another, and
in the free lanes between the boxes, so that a line never passes behind a box it has nothing to do with.

All lines that go to the same place join on the way there and end in one arrowhead, like the ribs of a fishbone. That is
what keeps "sixty things lead to this" readable: sixty short stubs and one line.

Only plain arrays go in and out; nothing here knows about Qt or about the page."""
from __future__ import annotations

import numpy as np

CLEAR = 3.0                 # how far a line stays away from a box
APART = 3.0                 # and from a line that goes somewhere else
MOST = 6_000_000            # lines times boxes: beyond this, lines go straight ahead without looking for a free lane


class Ways:
    """pieces: rows of x1, y1, x2, y2. who: the line each piece belongs to. tips: for each line where its arrowhead sits (x, y)
    and the way it points (1 = to the right, -1 = to the left)."""

    __slots__ = ("pieces", "who", "tips")

    def __init__(self, pieces, who, tips):
        self.pieces, self.who, self.tips = pieces, who, tips

    def of(self, lines: np.ndarray, count: int) -> "Ways":
        """Only these lines (places among all `count`), numbered in the order they are asked for."""
        new = np.full(count, -1, dtype=np.int64)
        new[lines] = np.arange(len(lines))
        keep = new[self.who] >= 0
        return Ways(self.pieces[keep], new[self.who[keep]], self.tips[lines])


NOTHING = Ways(np.zeros((0, 4)), np.zeros(0, np.int64), np.zeros((0, 3)))


def _next_edge(edges: np.ndarray, at: np.ndarray, up: bool, far: float) -> np.ndarray:
    """The nearest edge beyond `at` (to the right with `up`, else to the left), at most `far` away."""
    if not len(edges):
        return at + (far if up else -far)
    if up:
        k = np.searchsorted(edges, at + 0.5)
        got = np.where(k < len(edges), edges[np.minimum(k, len(edges) - 1)], np.inf)
        return np.minimum(got, at + far)
    k = np.searchsorted(edges, at - 0.5) - 1
    got = np.where(k >= 0, edges[np.maximum(k, 0)], -np.inf)
    return np.maximum(got, at - far)


def _stretches(want, x0, x1, boxes, own=None):
    """For each way from x0 to x1: the free stretch of heights nearest to `want`, as (from, to). `own[u]` = two places in
    `boxes` that do not stand in its way."""
    L, T, R, B = boxes.T
    order = np.argsort(T, kind="stable")
    L, T, R, B = L[order], T[order] - CLEAR, R[order], B[order] + CLEAR
    lo, hi = np.empty(len(want)), np.empty(len(want))
    step = max(1, 2_000_000 // max(1, len(T)))
    back = np.empty(len(order), dtype=np.int64)
    back[order] = np.arange(len(order))
    for s in range(0, len(want), step):
        cut = slice(s, min(s + step, len(want)))
        w = want[cut][:, None]
        there = (L[None] < x1[cut][:, None] - 0.5) & (R[None] > x0[cut][:, None] + 0.5)
        if own is not None:
            for side in (0, 1):
                k = own[cut, side]
                has = np.flatnonzero(k >= 0)
                there[has, back[k[has]]] = False
        deep = np.maximum.accumulate(np.where(there, B[None], -np.inf), axis=1)
        above = np.concatenate((np.full((len(w), 1), -np.inf), deep[:, :-1]), axis=1)
        free = there & (T[None] > above + 1.0)
        far = np.where(free, np.abs(w - np.clip(w, above, T[None])), np.inf)
        k = np.argmin(far, axis=1) if len(T) else np.zeros(len(w), np.int64)
        rows = np.arange(len(w))
        foot = deep[:, -1] if len(T) else np.full(len(w), -np.inf)
        last = np.maximum(0.0, foot - w[:, 0])
        inner = far[rows, k] <= last
        lo[cut] = np.where(inner, above[rows, k], foot)
        hi[cut] = np.where(inner, T[k], np.inf)
    return lo, hi


def _level_blocked(start, height, end, ahead, boxes) -> np.ndarray:
    """Does something stand in the way of a level line at `height` from `start` to `end`? (ahead: 1 to the right, -1 to the left)"""
    if not len(boxes):
        return np.zeros(len(start), bool)
    L, T, R, B = boxes.T
    out = np.zeros(len(start), bool)
    rows = np.column_stack((start, height, ahead))
    which, back = np.unique(np.round(rows, 2), axis=0, return_inverse=True)
    back = back.reshape(-1)
    first = np.empty(len(which))
    step = max(1, 2_000_000 // len(L))
    for s in range(0, len(which), step):
        x, y, d = which[s:s + step].T
        on = (T[None] - 1 < y[:, None]) & (y[:, None] < B[None] + 1)
        right = np.where(on & (L[None] >= x[:, None] - 0.5), L[None], np.inf).min(1)
        left = np.where(on & (R[None] <= x[:, None] + 0.5), R[None], -np.inf).max(1)
        first[s:s + step] = np.where(d > 0, right, left)
    out = np.where(ahead > 0, first[back] < end - 0.5, first[back] > end + 0.5)
    return out


def _round(source, target, boxes) -> tuple[np.ndarray, np.ndarray]:
    """One thing stands above the other: beside which edge the line between them can go up or down without passing behind
    something else. -> (that place, is it on the left of the two). On the right unless the way round is shorter on the left."""
    l1, t1, r1, _b1, c1 = source.T
    l2, t2, r2, _b2, c2 = target.T
    L, T, R, B = boxes.T
    at, bad = [], []
    step = max(1, 2_000_000 // len(boxes))
    for side in (1, -1):
        x = np.maximum(r1, r2) if side > 0 else np.minimum(l1, l2)
        free = np.empty(len(x))
        stuck = np.zeros(len(x), bool)
        for s in range(0, len(x), step):
            cut = slice(s, s + step)
            here, c = x[cut].copy(), np.stack((c1[cut], c2[cut]))
            other = ~((np.abs(L[None] - l1[cut, None]) < 0.5) & (np.abs(T[None] - t1[cut, None]) < 0.5)
                      | (np.abs(L[None] - l2[cut, None]) < 0.5) & (np.abs(T[None] - t2[cut, None]) < 0.5))
            on = other & (T[None] - 1 < c.max(0)[:, None]) & (B[None] + 1 > c.min(0)[:, None])
            for _turn in range(12):
                far = here[:, None]
                if side > 0:
                    past = np.where(on & (L[None] < far + 8) & (R[None] > far + 0.5), R[None], -np.inf).max(1)
                    moved = past > here
                else:
                    past = np.where(on & (R[None] > far - 8) & (L[None] < far - 0.5), L[None], np.inf).min(1)
                    moved = past < here
                if not moved.any():
                    break
                here = np.where(moved, past, here)
            # the two level parts must be free as well
            for y, edge in ((c1[cut], (r1 if side > 0 else l1)[cut]), (c2[cut], (r2 if side > 0 else l2)[cut])):
                lo, hi = np.minimum(edge, here), np.maximum(edge, here)
                stuck[cut] |= (other & (T[None] - 1 < y[:, None]) & (B[None] + 1 > y[:, None]) & (L[None] < hi[:, None] - 0.5)
                               & (R[None] > lo[:, None] + 0.5)).any(1)
            free[cut] = here
        at.append(free)
        bad.append(stuck)
    right, left = at[0] - np.maximum(r1, r2), np.minimum(l1, l2) - at[1]
    to_left = np.where(bad[0] != bad[1], bad[0], right > left + 1)
    return np.where(to_left, at[1], at[0]), to_left


def _clear(x, right, top, low, level, limit, boxes) -> np.ndarray:
    """Beside which edge upright lines from `top` to `low` can stand without passing behind a box: the edge at x, or the far side of
    what is in the way there (to the right where `right`, else to the left). Not when the level part at `level` that this makes
    longer would run into something, or past `limit`, where the lines come from."""
    L, T, R, B = boxes.T
    out = x.copy()
    step = max(1, 2_000_000 // len(L))
    todo = np.flatnonzero(low - top > 0.5)
    for _turn in range(12):
        again = []
        for s in range(0, len(todo), step):
            u = todo[s:s + step]
            here, r = out[u][:, None], right[u]
            on = (T[None] < low[u][:, None] - 0.5) & (B[None] > top[u][:, None] + 0.5) & (R[None] > here - 9) & (L[None] < here + 9)
            far = np.where(r, np.where(on & (R[None] > here + 0.5), R[None], -np.inf).max(1), np.where(on & (L[None] < here - 0.5), L[None], np.inf).min(1))
            moved = np.isfinite(far)
            out[u[moved]] = far[moved]
            again.append(u[moved])
        todo = np.concatenate(again) if again else todo[:0]
        if not len(todo):
            break
    out[todo] = x[todo]                             # no end of it
    u = np.flatnonzero(out != x)
    if len(u):
        lo, hi, y = np.minimum(x[u], out[u])[:, None], np.maximum(x[u], out[u])[:, None], level[u][:, None]
        stuck = ((T[None] - 1 < y) & (y < B[None] + 1) & (L[None] < hi - 0.5) & (R[None] > lo + 0.5)).any(1)
        stuck |= np.where(right[u], out[u] > limit[u] - 9, out[u] < limit[u] + 9)
        out[u[stuck]] = x[u[stuck]]
    return out


def _side_by_side(spans: list[tuple[float, float]]) -> tuple[list[int], int]:
    """Lanes for upright lines in the same gap: those that would touch get different ones. -> (lane of each, how many)"""
    lane, ends = [0] * len(spans), []
    for k in sorted(range(len(spans)), key=lambda k: spans[k]):
        a, b = spans[k]
        for j, e in enumerate(ends):
            if a > e + 5.0:
                lane[k], ends[j] = j, b
                break
        else:
            lane[k] = len(ends)
            ends.append(b)
    return lane, max(1, len(ends))


def plan(source, target, origin, key, boxes, frames=None, own=None, look: bool = True, nudge: float = 0.0) -> Ways:
    """The ways of all lines.

    source, target   rows of left, top, right, bottom of the two things, and the height at which the line leaves or arrives
    origin, key      which thing it comes from and which it goes to: lines with the same target share their way, and so do
                     those from the same source to things nothing else leads to
    boxes            left, top, right, bottom of everything a line may not cross
    frames, own      frames that are better left alone, and for each line the two it starts and ends in (or -1)
    look             False: straight ahead, without looking for free lanes
    nudge            a little beside the lane it would take (for lines drawn on top of others)"""
    K = len(source)
    if not K:
        return NOTHING
    source, target = np.asarray(source, dtype=float), np.asarray(target, dtype=float)
    origin, key = np.asarray(origin, dtype=np.int64), np.asarray(key, dtype=np.int64)
    pairs = np.unique(np.column_stack((key, origin)), axis=0)
    kids, first, count = np.unique(pairs[:, 0], return_index=True, return_counts=True)
    fan = np.where(count == 1, -1 - pairs[first, 1], kids)           # nothing else leads there: it belongs to its source
    key = fan[np.searchsorted(kids, key)]
    boxes = np.asarray(boxes, dtype=float).reshape(-1, 4)
    frames = np.zeros((0, 4)) if frames is None or not len(frames) else np.asarray(frames, dtype=float).reshape(-1, 4)
    own = np.full((K, 2), -1, dtype=np.int64) if own is None else np.asarray(own, dtype=np.int64)
    l1, _t1, r1, _b1, c1 = source.T
    l2, t2, r2, b2, c2 = target.T
    ahead = np.where(l2 - r1 >= 10, 1, np.where(l1 - r2 >= 10, -1, 0))      # 0: one stands above the other
    out = np.where(ahead < 0, -1, 1)                                         # the side it leaves on
    into = np.where(ahead > 0, -1, 1)                                        # the side it comes in at
    look = look and K * max(1, len(boxes)) <= MOST
    beside = np.where(ahead == 0, np.maximum(r1, r2), np.where(into > 0, r2, l2))   # where the last upright part has its place
    stack = np.flatnonzero(ahead == 0)
    if look and len(boxes) and len(stack):
        beside[stack], left = _round(source[stack], target[stack], boxes)
        out[stack] = into[stack] = np.where(left, -1, 1)
    start, end = np.where(out > 0, r1, l1), np.where(into > 0, r2, l2)
    tip = np.where(into > 0, c2 + np.minimum(7.0, (b2 - t2) * 0.25), c2)     # on the right beside the lines that leave there
    want = np.where(key < 0, c1, tip)                # the height it would like to run at

    # ---- which lines have something in the way, and the free height each of those takes
    height = np.full(K, np.nan)
    if look and (len(boxes) or len(frames)):
        turned = _level_blocked(start, c1, end, np.where(ahead == 0, 1, ahead), boxes)
        for f in range(len(frames)):                # a frame it has nothing to do with stands in the way too
            fl, ft, fr, fb = frames[f]
            turned |= (own != f).all(1) & (ft < c1) & (c1 < fb) & (np.minimum(start, end) < fr - 0.5) & (np.maximum(start, end) > fl + 0.5)
        turned &= ahead != 0
        lines = np.flatnonzero(turned)
        if len(lines):
            same = np.column_stack((key[lines], np.round(start[lines]).astype(np.int64), np.round(end[lines]).astype(np.int64), own[lines]))
            _w, first, back = np.unique(same, axis=0, return_index=True, return_inverse=True)
            back = back.reshape(-1)
            u = lines[first]
            x0, x1 = np.minimum(start[u], end[u]), np.maximum(start[u], end[u])
            pull = want[u].copy()                   # the height each would like best
            lo, hi = _stretches(want[u], x0, x1, boxes)
            if len(frames):
                both = np.concatenate((boxes, frames))
                mine = np.where(own[u] >= 0, own[u] + len(boxes), -1)
                lo2, hi2 = _stretches(want[u], x0, x1, both, mine)
                far = np.abs(want[u] - np.clip(want[u], lo, hi))
                far2 = np.abs(want[u] - np.clip(want[u], lo2, hi2))
                around = far2 <= far + 320.0        # not at any price
                lo, hi = np.where(around, lo2, lo), np.where(around, hi2, hi)
                # beside its source the line goes up or down to that lane: where a frame stands in between, one closer by is better
                near, high = np.full(len(u), np.inf), np.full(len(u), -np.inf)
                np.minimum.at(near, back, c1[lines])
                np.maximum.at(high, back, c1[lines])
                near, beside_ = np.clip(want[u], near, high), start[u] + 8.0 * out[u]
                v = np.flatnonzero(_through(beside_, near, np.clip(want[u], lo, hi), frames, own[u]))
                if len(v):
                    lo3, hi3 = _stretches(near[v], x0[v], x1[v], both, mine[v])
                    good = ~_through(beside_[v], near[v], np.clip(near[v], lo3, hi3), frames, own[u][v])
                    v, lo3, hi3 = v[good], lo3[good], hi3[good]
                    lo[v], hi[v], pull[v] = lo3, hi3, near[v]
            got = _lanes_across(key[u], x0, x1, pull, lo, hi)
            height[lines] = np.clip(got + nudge, np.maximum(lo, got - 50), np.minimum(hi, got + 50))[back]
    via = ~np.isnan(height)

    # ---- the upright parts: one before the target for all lines of a key, one beside each column a line had to leave early
    every = np.concatenate((boxes, frames))
    lefts = np.unique(np.round(np.concatenate((every[:, 0], frames[:, 2])), 1))
    rights = np.unique(np.round(np.concatenate((every[:, 2], frames[:, 0])), 1))
    arrive = np.where(via, height, c1)
    users, spans, bases = [], [], []                # one user = one upright line
    # before the target
    last = np.column_stack((key, into, np.round(beside).astype(np.int64)))
    _w, first, final = np.unique(last, axis=0, return_index=True, return_inverse=True)
    final = final.reshape(-1)
    F = len(first)
    top, low = np.full(F, np.inf), np.full(F, -np.inf)
    np.minimum.at(top, final, np.minimum(arrive, tip))
    np.maximum.at(low, final, np.maximum(arrive, tip))
    x = beside[first]
    right = into[first] > 0
    if look and len(boxes):
        limit = np.where(right, np.inf, -np.inf)    # it stays on this side of everything its lines come from
        some = ahead != 0
        np.minimum.at(limit, final[some & (into > 0)], start[some & (into > 0)])
        np.maximum.at(limit, final[some & (into < 0)], start[some & (into < 0)])
        x = _clear(x, right, top, low, tip[first], limit, boxes)
    lo = np.where(right, x, _next_edge(rights, x, False, 130.0))
    hi = np.where(right, _next_edge(lefts, x, True, 130.0), x)
    users.append(np.column_stack((lo, hi)))
    spans.append(np.column_stack((top, low)))
    bases.append(np.where(right, 2, 3))             # 2: at the target on the left of the gap, 3: at the target on its right
    # beside the source
    lines = np.flatnonzero(via)
    if len(lines):
        same = np.column_stack((key[lines], out[lines], np.round(start[lines]).astype(np.int64), np.round(height[lines] * 4).astype(np.int64)))
        _w, first2, bus = np.unique(same, axis=0, return_index=True, return_inverse=True)
        bus = bus.reshape(-1)
        top, low = np.full(len(first2), np.inf), np.full(len(first2), -np.inf)
        np.minimum.at(top, bus, np.minimum(c1[lines], height[lines]))
        np.maximum.at(low, bus, np.maximum(c1[lines], height[lines]))
        x = start[lines][first2]
        right = out[lines][first2] > 0
        limit = np.where(right, np.inf, -np.inf)    # and this one on the near side of everything they go to
        np.minimum.at(limit, bus[right[bus]], end[lines][right[bus]])
        np.maximum.at(limit, bus[~right[bus]], end[lines][~right[bus]])
        if look and len(boxes):
            x = _clear(x, right, top, low, c1[lines][first2], limit, boxes)
        users.append(np.column_stack((np.where(right, x, _next_edge(rights, x, False, 130.0)), np.where(right, _next_edge(lefts, x, True, 130.0), x))))
        spans.append(np.column_stack((top, low)))
        bases.append(np.where(right, 0, 1))         # 0: at the source on the left of the gap, 1: at the source on its right
    at = _lanes_down(np.concatenate(users), np.concatenate(spans), np.concatenate(bases))
    at -= nudge
    m = at[:F][final]

    # ---- the pieces
    k = np.arange(K)
    straight = k[~via]
    parts = [(start[straight], c1[straight], m[straight], c1[straight], straight), (m[straight], c1[straight], m[straight], tip[straight], straight),
             (m[straight], tip[straight], end[straight], tip[straight], straight)]
    if len(lines):
        b, h = at[F:][bus], height[lines]
        parts += [(start[lines], c1[lines], b, c1[lines], lines), (b, c1[lines], b, h, lines), (b, h, m[lines], h, lines),
                  (m[lines], h, m[lines], tip[lines], lines), (m[lines], tip[lines], end[lines], tip[lines], lines)]
    pieces = np.concatenate([np.column_stack(p[:4]) for p in parts])
    who = np.concatenate([p[4] for p in parts]).astype(np.int64)
    keep = (np.abs(pieces[:, 0] - pieces[:, 2]) + np.abs(pieces[:, 1] - pieces[:, 3])) > 0.01
    return Ways(pieces[keep], who[keep], np.column_stack((end, tip, -into)))


def _through(x, y0, y1, frames, own) -> np.ndarray:
    """Does an upright line at x from y0 to y1 run through a frame it has nothing to do with?"""
    top, low = np.minimum(y0, y1), np.maximum(y0, y1)
    out = np.zeros(len(x), bool)
    for f in range(len(frames)):
        fl, ft, fr, fb = frames[f]
        out |= (own != f).all(1) & (fl < x) & (x < fr) & (ft < low - 0.5) & (fb > top + 0.5)
    return out


def _lanes_across(key, x0, x1, want, lo, hi) -> np.ndarray:
    """A height for every level way inside its free stretch: the same one for all that go to the same place where that is
    possible, and another one than for those that go somewhere else."""
    out = np.empty(len(key))
    placed: dict[int, list] = {}
    order = np.lexsort((-(x1 - x0), key))           # per target the longest first: shorter ones can join it
    mine: list[float] = []
    was = None
    for u in order.tolist():
        k = int(key[u])
        if k != was:
            mine, was = [], k
        a, b, w = float(lo[u]), float(hi[u]), float(want[u])
        narrow = b - a < 22.0
        best = (a + b) / 2 if narrow else min(max(w, a + 2.0), b - 2.0)
        joined = [h for h in mine if a <= h <= b and abs(h - w) <= abs(best - w) + 30.0]
        if joined:
            h = min(joined, key=lambda h: abs(h - w))
        else:
            h = best
            tries = [0.0] + [d * s for d in (APART, 2 * APART, 3 * APART, 4 * APART, 6 * APART, 8 * APART) for s in (1, -1)]
            for d in tries:
                t = best + d
                if not a <= t <= b:
                    continue
                if not any(abs(t - q[2]) < APART - 0.1 and q[0] < x1[u] and x0[u] < q[1] and q[3] != k
                           for cell in (int(t // 8) - 1, int(t // 8), int(t // 8) + 1) for q in placed.get(cell, ())):
                    h = t
                    break
            mine.append(h)
        placed.setdefault(int(h // 8), []).append((float(x0[u]), float(x1[u]), h, k))
        out[u] = h
    return out


def _lanes_down(gaps, spans, bases) -> np.ndarray:
    """A place for every upright line inside its gap: those at a source close to the source, those before a target close to
    the target, and next to each other where they would touch."""
    lo, hi = gaps.T
    if len(gaps) > 1500:                            # so many that nobody follows one: spread, and done
        part = (np.arange(len(gaps)) * 0.381966) % 1.0
        return lo + np.maximum(1.0, hi - lo) * (0.2 + 0.6 * part)
    out = np.empty(len(gaps))
    flat = spans[:, 1] - spans[:, 0] < 0.5          # nothing upright about it: any place will do
    code = np.column_stack((np.round(lo), np.round(hi))).astype(np.int64)
    _w, back = np.unique(code, axis=0, return_inverse=True)
    back = back.reshape(-1)
    order = np.argsort(back, kind="stable")
    cuts = np.flatnonzero(np.diff(back[order])) + 1
    for part in np.split(order, cuts):
        a, b = float(lo[part[0]]), float(hi[part[0]])
        room = max(1.0, b - a)
        some = part[~flat[part]]
        left, right = some[(bases[some] == 0) | (bases[some] == 2)], some[(bases[some] == 1) | (bases[some] == 3)]
        n1 = n2 = 0
        lane1 = lane2 = ()
        if len(left):
            lane1, n1 = _side_by_side(list(map(tuple, spans[left].tolist())))
        if len(right):
            lane2, n2 = _side_by_side(list(map(tuple, spans[right].tolist())))
        # an arrowhead needs a little room of its own
        head1 = 13.0 if (bases[left] == 2).any() else 7.0
        head2 = 13.0 if (bases[right] == 3).any() else 7.0
        tight = min(1.0, room / (head1 * (n1 > 0) + head2 * (n2 > 0) + 8.0))
        head1, head2 = head1 * tight, head2 * tight
        step = min(8.0, max(0.0, room - head1 * (n1 > 0) - head2 * (n2 > 0)) / max(1, n1 + n2))
        wide = room > 90 and n2 and n2 <= 3 and not n1   # plenty of room: not that close to the box
        for k, u in enumerate(left.tolist()):
            out[u] = a + head1 + step * lane1[k]
        for k, u in enumerate(right.tolist()):
            out[u] = b - (28.0 if wide else head2) - step * lane2[k]
        for u in part[flat[part]].tolist():
            out[u] = (a + b) / 2
    return out
