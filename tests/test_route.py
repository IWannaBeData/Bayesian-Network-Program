"""How the arrows run (dwm/gui/route.py), automatic layout in columns, room for the arrows, and the error bars."""
import random

import numpy as np
import pytest

from dwm.core import layout as LY
from dwm.core.model import Network
from dwm.gui import route as RT


def grid(rng, count):
    """Boxes of different heights that do not touch, some in columns and some anywhere."""
    out = {}
    for k in range(count):
        for _ in range(60):
            x, y = rng.choice((270.0 * rng.randrange(6), rng.uniform(0, 1500))), rng.uniform(0, 900)
            h = rng.choice((62.0, 71.0, 105.0, 180.0))
            r = (x - 89, y - h / 2, x + 89, y + h / 2)
            if all(r[0] > q[2] + 24 or r[2] < q[0] - 24 or r[1] > q[3] + 24 or r[3] < q[1] - 24 for q in out.values()):
                out[f"b{k}"] = r
                break
    return out


def check(points, a, b):
    assert len(points) >= 2
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        assert (abs(x1 - x2) < 0.01) != (abs(y1 - y2) < 0.01)                    # straight pieces, square corners
    (x, y), (nx, ny) = points[0], points[1]
    assert x in (a[0], a[2]) and a[1] < y < a[3] and ny == y and (nx > x) == (x == a[2])       # out of a side, outwards
    (x, y), (px, py) = points[-1], points[-2]
    assert x in (b[0], b[2]) and b[1] < y < b[3] and py == y and (px > x) == (x == b[2])       # into a side, from outside
    assert abs(px - x) >= 8                                                      # room for the head


@pytest.mark.parametrize("seed", range(40))
def test_arrows_leave_and_enter_by_the_side_whatever_the_places(seed):
    rng = random.Random(seed)
    boxes = grid(rng, rng.randrange(2, 24))
    names = list(boxes)
    arrows = list({tuple(rng.sample(names, 2)) for _ in range(rng.randrange(1, 40))}) if len(names) > 1 else []
    for look in (True, False):
        for w, (a, b) in zip(RT.plan(boxes, arrows, look), arrows):
            check(w.points(boxes[a], boxes[b]), boxes[a], boxes[b])
    for w, (a, b) in zip(RT.plan(boxes, arrows), arrows):       # a box that is dragged: the arrow follows at once
        r = boxes[b]
        dx, dy = rng.uniform(-300, 300), rng.uniform(-300, 300)
        moved = (r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy)
        points = w.points(boxes[a], moved)
        assert points[0][0] in (boxes[a][0], boxes[a][2]) and points[-1][0] in (moved[0], moved[2])


@pytest.mark.parametrize("seed", range(12))
def test_after_tidying_up_no_arrow_runs_through_a_box(seed):
    rng = random.Random(100 + seed)
    net = Network("w")
    ids = [net.add_node(f"n{k}", states=[str(i) for i in range(rng.choice((2, 2, 3, 6)))]).id for k in range(rng.randrange(4, 26))]
    for _ in range(len(ids) * 3 // 2):
        i, j = sorted(rng.sample(range(len(ids)), 2))
        if (ids[i], ids[j]) not in net.arcs:
            net.add_arc(ids[i], ids[j])
    LY.auto_layout(net)
    tall = {i: LY._tall(net, i, None) for i in ids}
    boxes = {i: (net.nodes[i].x - 89, net.nodes[i].y - tall[i] / 2, net.nodes[i].x + 89, net.nodes[i].y + tall[i] / 2) for i in ids}
    rects = np.array(list(boxes.values()))
    for i, a in enumerate(rects):
        for b in rects[:i]:
            assert a[0] >= b[2] or b[0] >= a[2] or a[1] >= b[3] + 20 or b[1] >= a[3] + 20
    arrows = list(net.arcs)
    for w, (a, b) in zip(RT.plan(boxes, arrows), arrows):
        assert net.nodes[a].x < net.nodes[b].x
        others = np.array([r for k, r in boxes.items() if k not in (a, b)]).reshape(-1, 4)
        assert not RT.hits(others, RT._segments(w.points(boxes[a], boxes[b]))).any(), (a, b)


def test_causes_of_one_node_form_a_comb_and_two_way_links_do_not_lie_on_each_other():
    boxes = {f"c{k}": (0, 110 * k, 178, 110 * k + 71) for k in range(5)}
    boxes["d"] = (294, 220, 472, 291)
    arrows = [(f"c{k}", "d") for k in range(5)]
    got = [w.points(boxes[a], boxes[b]) for w, (a, b) in zip(RT.plan(boxes, arrows), arrows)]
    assert len({p[-1] for p in got}) == 1 and len({p[-2][0] for p in got if len(p) > 2}) == 1
    assert len(got[2]) == 2                                         # the one at the same height is one straight line
    two = {"a": (0, 0, 178, 71), "b": (274, 0, 452, 71)}
    p, q = (w.points(two[a], two[b]) for w, (a, b) in zip(RT.plan(two, [("a", "b"), ("b", "a")]), [("a", "b"), ("b", "a")]))
    assert len(p) == len(q) == 2 and abs(p[0][1] - q[0][1]) >= 10


def test_a_large_network_is_planned_quickly():
    import time
    boxes = {f"n{k}": (270.0 * (k // 60), 110.0 * (k % 60), 270.0 * (k // 60) + 178, 110.0 * (k % 60) + 71) for k in range(6000)}
    rng = random.Random(1)
    names = list(boxes)
    arrows = [tuple(rng.sample(names, 2)) for _ in range(9000)]
    t = time.time()
    assert len(RT.plan(boxes, arrows, look_around=False)) == 9000
    assert time.time() - t < 4


def test_boxes_too_close_for_an_arrow_move_apart_once():
    net = Network("w")
    net.add_node("a", x=0, y=0)
    net.add_node("b", x=220, y=0, parents=["a"])
    net.add_node("c", x=440, y=100, parents=["b"])
    assert LY.make_room(net) and [round(net.nodes[i].x) for i in "abc"] == [0, 294, 588]
    net.nodes["b"].x = 200                                          # a place chosen later is left alone
    assert not LY.make_room(net) and net.nodes["b"].x == 200


def test_error_bars_are_on_by_themselves_and_match_the_analysis():
    pytest.importorskip("PySide6")
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from dwm import examples
    from dwm.core import analysis as A
    from dwm.gui.document import Document
    doc = Document(examples.late_delivery())
    for evidence in (None, ("heavy_traffic", "yes")):
        if evidence:
            doc.set_evidence(evidence[0], "hard", evidence[1])
            assert doc.band("late_delivery") is None                # never the range of an earlier question
        for _ in range(200):
            if doc.bands:
                break
            QTest.qWait(10)
        want = A.uncertainty(doc.net, runs=150)
        got = doc.band("late_delivery")
        assert np.allclose(got["lo"], want["late_delivery"]["lo"]) and np.allclose(got["hi"], want["late_delivery"]["hi"])
    assert app is not None


def test_a_missing_number_elsewhere_does_not_cost_the_error_bars():
    from dwm import examples
    from dwm.core import analysis as A
    net = examples.late_delivery()
    net.add_node("extra", "Extra").basis = "not known"
    assert A.uncertainty(net, runs=20)["_runs"] == 20
