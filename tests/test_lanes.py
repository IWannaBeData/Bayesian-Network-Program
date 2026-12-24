"""Where the lines of the Playground run: from the side of one box into the side of another, and never behind a third."""
import os
import random

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

from dwm.core import lanes as LN
from dwm.core.logic import BOX_H, BOX_W, PAD, Logic
from dwm.gui.field import LINES, Scene
from tests.test_logic import first_layer

TYPES = ["Diagnoses", "Lab work", "Social history", "Demographics", ""]


def made_up(rng, most=70, by_type=False):
    n = int(rng.integers(3, most))
    page = Logic()
    page.add([f"N{k}" for k in range(n)], kinds=[str(rng.choice(TYPES)) for _ in range(n)])
    a, b = np.sort(rng.integers(0, n, (2, int(rng.integers(1, 3 * n)))), axis=0)
    page.connect(np.column_stack((a, b))[a != b])
    if by_type:
        page.group_by_type()
    page.tidy(float(rng.choice([1.0, 1.75, 2.4])))
    return page


def behind(s):
    """The lines that pass behind a box they have nothing to do with."""
    page, w, boxes = s.page, s.ways(), s.solid()
    out = []
    a, b = page.a[s.single], page.b[s.single]
    for (x1, y1, x2, y2), k in zip(w.pieces, w.who):
        lo, hi, top, low = min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2)
        assert x1 == x2 or y1 == y2, "a line that is neither level nor upright"
        if y1 == y2:
            hit = (boxes[:, 0] < hi - 0.6) & (boxes[:, 2] > lo + 0.6) & (boxes[:, 1] < y1) & (boxes[:, 3] > y1)
        else:
            hit = (boxes[:, 0] < x1) & (boxes[:, 2] > x1) & (boxes[:, 1] < low - 0.6) & (boxes[:, 3] > top + 0.6)
        for j in np.flatnonzero(hit).tolist():
            own = (int(a[k]), int(b[k])) if k < len(s.single) else ()
            if j >= len(s.ids) or int(s.ids[j]) not in own:
                out.append((k, j))
    return out


def whole(s):
    """Every line leads from its box to the other one without a gap, and its arrowhead sits at the end of it."""
    page, w = s.page, s.ways()
    for k, ln in enumerate(s.single.tolist()):
        a, b = int(page.a[ln]), int(page.b[ln])
        pieces = w.pieces[w.who == k]
        x, y, way = w.tips[k]
        assert abs(x - (s.left[b] if way > 0 else s.right[b])) < 0.01 and abs(y - s.mid[b]) < s.half[b]
        seen, front = set(), [(x, y)]
        ends = [((p[0], p[1]), (p[2], p[3])) for p in pieces.tolist()]
        while front:                                # along the pieces, from the tip back to where it starts
            at = front.pop()
            for i, (p, q) in enumerate(ends):
                for here, there in ((p, q), (q, p)):
                    if i not in seen and np.hypot(here[0] - at[0], here[1] - at[1]) < 0.02:
                        seen.add(i)
                        front.append(there)
        assert len(seen) == len(ends), "a line with a gap"
        points = np.array([p for e in ends for p in e] or [(x, y)])
        side = np.minimum(np.abs(points[:, 0] - s.left[a]), np.abs(points[:, 0] - s.right[a]))
        assert (side + np.abs(points[:, 1] - s.mid[a])).min() < 0.02, "a line that does not start at its box"


@pytest.mark.parametrize("by_type", [False, True])
@pytest.mark.parametrize("seed", range(6))
def test_no_line_passes_behind_a_box(seed, by_type):
    rng = np.random.default_rng(seed)
    for _ in range(25):
        s = Scene(made_up(rng, by_type=by_type))
        whole(s)
        assert behind(s) == []


@pytest.mark.parametrize("seed", range(8))
def test_around_one_thing_no_line_crosses_a_frame(seed):
    """By type, everything that leads to one thing: the lines run in the free lane, not through frames they have nothing to do with."""
    rng = random.Random(seed)
    for _ in range(12):
        page = first_layer(rng, rng.randint(4, 140), rng.choice([0, 0, 0, 5]))
        page.group_by_type()
        page.tidy(rng.choice([1.0, 1.75, 2.4]))
        if page.center() < 0:
            continue
        s = Scene(page)
        whole(s)
        assert behind(s) == []
        ends = [(int(page.a[ln]), int(page.b[ln])) for ln in s.single] + [(u, v) for u, v, _l in s.lumps]
        home = lambda u: u - page.n if u >= page.n else int(page.group[u])      # noqa: E731
        for (x1, y1, x2, y2), k in zip(s.ways().pieces.tolist(), s.ways().who.tolist()):
            if 0 not in ends[k]:
                continue                            # between two causes: not at any price
            for g, (x, y, w, h) in s.frames.items():
                if g not in map(home, ends[k]):
                    assert not (min(x1, x2) < x + w - 1 and max(x1, x2) > x + 1 and min(y1, y2) < y + h - 1 and max(y1, y2) > y + 1), (seed, g)


def test_one_line_for_a_whole_frame():
    """Everything in it leads to the same thing. What is only suspected has a line of its own beside it."""
    page = Logic()
    page.write(", ".join(f"HbA1c {k}" for k in range(5)) + ", Male, Smoking > Type 2 diabetes")
    page.group_by_type()
    page.tidy()
    s = Scene(page)
    assert len(s.lumps) == 1 and len(s.single) == 2 and len(s.lumps[0][2]) == 5
    page.set_sure([page.link(page.find("HbA1c 2"), page.find("Type 2 diabetes"))], False)
    s = Scene(page)
    assert len(s.lumps) == 1 and len(s.single) == 3 and len(s.lumps[0][2]) == 4 and page.sure[s.lumps[0][2]].all()
    page.connect([(page.find("HbA1c 3"), page.find("Male"))])
    assert len(Scene(page).lumps) == 1
    page.write("HbA1c 7 > Male")                    # one in there does not lead to it: then every line shows where it comes from
    page.file([page.find("HbA1c 7")])
    assert not Scene(page).lumps


@pytest.mark.parametrize("seed", range(4))
def test_lines_hold_together_wherever_the_boxes_are(seed):
    rng = np.random.default_rng(seed)
    for _ in range(25):
        page = made_up(rng, 25, bool(rng.integers(0, 2)))
        page.x[:page.n] += rng.integers(-200, 200, page.n)          # as if every one had been dragged somewhere
        page.y[:page.n] += rng.integers(-200, 200, page.n)
        page.fold([g for g in page.groups_on() if rng.random() < 0.4])
        whole(Scene(page))


def test_a_box_beside_frames_stands_in_line_with_those_inside():
    page = Logic()
    page.write("Obesity, Smoking, Stress, Alcohol, HbA1c > Type 2 diabetes")
    page.group_by_type()
    page.tidy()
    g = int(page.group[page.find("Smoking")])
    assert g >= 0 and page.group[page.find("HbA1c")] < 0
    assert page.x[page.find("HbA1c")] == page.x[page.find("Smoking")] == page.groups[g]["x"] + PAD


def test_everything_that_leads_to_one_box_ends_in_one_arrowhead():
    page = Logic()
    page.write(", ".join(f"Cause {k}" for k in range(60)) + " > Type 2 diabetes")
    page.tidy()
    w = Scene(page).ways()
    assert len(np.unique(w.tips.round(3), axis=0)) == 1
    upright = w.pieces[w.pieces[:, 0] == w.pieces[:, 2]]
    assert len(upright) and (np.abs(w.pieces[:, 2] - page.x[page.find("Type 2 diabetes")]) < 120).any()


def test_an_upright_line_goes_round_what_stands_in_its_way():
    """A comes from the left into B; C stands under B and a little further out, just where the line wants to go up."""
    box = lambda x, y: (x, y, x + BOX_W, y + BOX_H)                 # noqa: E731
    ends = lambda b: np.array([(*b, (b[1] + b[3]) / 2)])            # noqa: E731
    a, b, c = box(0, 200), box(340, 0), box(320, 80)
    w = LN.plan(ends(a), ends(b), [0], [1], np.array([a, b, c]))
    ups = w.pieces[np.abs(w.pieces[:, 1] - w.pieces[:, 3]) > 1]
    assert len(ups) == 1 and BOX_W < ups[0][0] < 320
    without = LN.plan(ends(a), ends(b), [0], [1], np.array([a, b]))
    ups = without.pieces[np.abs(without.pieces[:, 1] - without.pieces[:, 3]) > 1]
    assert ups[0][0] < 340


def test_one_above_the_other():
    """The line goes round on a free side."""
    ends = lambda b: np.array([(*b, (b[1] + b[3]) / 2)])            # noqa: E731
    a, b, between = (0, 0, 172, 28), (0, 200, 172, 228), (0, 100, 172, 128)
    w = LN.plan(ends(a), ends(b), [0], [1], np.array([a, b, between]))
    up = w.pieces[w.pieces[:, 0] == w.pieces[:, 2]]
    assert len(up) == 1 and up[0][0] > 172
    beside = (176, 90, 348, 140)                                    # a wide thing on the right: the left is shorter
    w = LN.plan(ends(a), ends(b), [0], [1], np.array([a, b, between, beside]))
    up = w.pieces[w.pieces[:, 0] == w.pieces[:, 2]]
    assert len(up) == 1 and up[0][0] < 0 and w.tips[0][2] == 1


def test_nothing_to_draw():
    assert not len(LN.plan(np.zeros((0, 5)), np.zeros((0, 5)), [], [], np.zeros((0, 4))).pieces)
    s = Scene(Logic())
    assert not len(s.ways().pieces) and not len(s.single)


def test_more_arrows_than_a_picture_can_show():
    """Beyond that number they only show for what is pointed at, so they need no way of their own beforehand."""
    rng = np.random.default_rng(1)
    page = Logic()
    page.add([f"N{k}" for k in range(3000)])
    a, b = np.sort(rng.integers(0, 3000, (2, LINES + 3000)), axis=0)
    page.connect(np.column_stack((a, b))[a != b])
    page.tidy()
    s = Scene(page)
    assert len(s.single) > LINES and not len(s.ways().pieces)
    some = s.ways_of(page.out_links(5))
    assert len(some.tips) == len(page.out_links(5)) and len(some.pieces)
