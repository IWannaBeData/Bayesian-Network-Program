"""The graph window: reading typed and pasted points, fitting with error bars, dragging, undo. All numbers are made up."""
import math
import random

import numpy as np
import pytest

from dwm.core import definitions as D
from dwm.core import fitdata as F
from dwm.core.model import DEF_EXPR, Network, State
from dwm.io import native


@pytest.fixture(scope="module")
def gui():
    widgets = pytest.importorskip("PySide6.QtWidgets")
    yield widgets.QApplication.instance() or widgets.QApplication([])


def ranges(*ends):
    out = []
    for lo, hi in zip(ends, ends[1:]):
        s = State(f"{lo} to {hi}")
        s.lo, s.hi = lo, hi
        out.append(s)
    return out


def road():
    net = Network("road")
    net.add_node("speed", "Speed", states=ranges(0, 40, 80, 120))
    net.add_node("wet", "Wet road")
    net.add_node("dist", "Stopping distance", states=ranges(0, 30, 60, 100))
    net.add_node("crash", "Crash")
    net.add_node("kind", "Kind of road", states=("city", "country", "motorway"))
    net.add_node("noise", "Noise", states=ranges(0, 50, 70, 100))
    for a, b in (("speed", "dist"), ("speed", "crash"), ("wet", "crash"), ("kind", "noise")):
        net.add_arc(a, b)
    for i, text in (("dist", "normal(-5 + 0.7*speed, 6)"), ("crash", "logistic(-6 + 0.05*speed + 0.8*wet)"),
                    ("noise", 'normal(40 + 20*(kind == "motorway"), 9)')):
        net.set_def_type(i, DEF_EXPR)
        net.nodes[i].expression = text
    for i in ("speed", "wet", "kind"):
        net.nodes[i].basis = "reported"
    net.touch_structure()
    return net


def pts(*rows):
    return [dict(zip(F.KEYS, tuple(r) + (None,) * (4 - len(r)))) for r in rows]


# ------------------------------------------------------------------ reading

@pytest.mark.parametrize("text,plain,chance", [
    ("28", 28, .28), ("28%", .28, .28), ("0.28", .28, .28), ("0,28", .28, .28), ("1,234", 1234, None), ("1.234,5", 1234.5, None),
    ("1,234.5", 1234.5, None), ("\u22123", -3, None), (".5", .5, .5), ("1e3", 1000, None), ("1", 1, 1), ("0", 0, 0),
    ("0,123", .123, .123), ("12 kg", None, None), ("abc", None, None), ("", None, None), ("<5", None, None), ("1e999", None, None)])
def test_one_number(text, plain, chance):
    for got, want in ((F.cell(text, False), plain), (F.cell(text, True), chance)):
        assert got is None if want is None else got == pytest.approx(want)


def test_a_value_with_its_error_bar():
    assert F.with_bar("6.6 (6.1–7.1)", False) == pytest.approx((6.6, 6.1, 7.1))
    assert F.with_bar("6.6 [95% CI 6.1 to 7.1]", False) == pytest.approx((6.6, 6.1, 7.1))
    assert F.with_bar("-2 (-3 to -1)", False) == pytest.approx((-2, -3, -1))
    assert F.with_bar("6.6 +/- 0.5", False) == pytest.approx((6.6, 6.1, 7.1))
    assert F.with_bar("28 (20-36)", True) == pytest.approx((.28, .20, .36))
    assert F.with_bar("28% ± 5", True) == pytest.approx((.28, .23, .33))
    assert F.with_bar("3% ± 5%", True) == pytest.approx((.03, 0, .08))
    assert F.with_bar("6.6 (7-8)", False) is None and F.with_bar("6.6", False) is None


def test_pasted_blocks():
    got = F.read_block("Dose\tEffect\tSE\n1\t10\t2\n2\t20\t3\n\n", 0, False)
    assert got["header"] and got["pm"] and got["bars"] == "se" and not got["bad"]
    assert got["rows"][1] == {"x": 2, "y": 20, "lo": 17, "hi": 23}
    assert F.read_block("a\tb\tSD\n1\t10\t2", 0, False)["sd"]
    # one column is one unit: 12 shows that 0.5 is a percentage too
    got = F.read_block("1\t0.5\n2\t1\n3\t12", 0, True)
    assert [r["y"] for r in got["rows"]] == pytest.approx([.005, .01, .12])
    assert [r["y"] for r in F.read_block("1\t0\n2\t1", 0, True)["rows"]] == [0, 1]
    assert F.read_block("1,2\n3,4", 0, False)["rows"] == [{"x": 1, "y": 2}, {"x": 3, "y": 4}]
    assert F.read_block("1,5\n2,5", 1, False)["rows"] == [{"y": 1.5}, {"y": 2.5}]
    assert F.read_block("1 2\n3 4", 0, False)["rows"][1] == {"x": 3, "y": 4}
    got = F.read_block("1\t2\t1\t3\t99\nx\t5\t4\t6", 0, False)
    assert got["bad"] == 1 and got["rows"] == [{"x": 1, "y": 2, "lo": 1, "hi": 3}, {"x": None, "y": 5, "lo": 4, "hi": 6}]
    assert F.read_block("yes\t30%", 0, True, {"yes": 1.0})["rows"] == [{"x": 1.0, "y": .3}]
    assert F.read_block("", 0, True)["rows"] == []


def test_reading_never_fails():
    rng = random.Random(4)
    for _ in range(4000):
        t = "".join(rng.choice("0123456789.,;%±-+()[] \t\neExyz–−") for _ in range(rng.randint(0, 24)))
        for chance in (False, True):
            got = F.read_block(t, rng.randint(0, 3), chance)
            for r in got["rows"]:
                for k, v in r.items():
                    assert v is None or (math.isfinite(v) and (k == "x" or not chance or 0 <= v <= 1)), (t, r)
            F.with_bar(t, chance)
            F.spread_of(t, chance, .5)


# ------------------------------------------------------------------ fitting

def test_t_factors():
    for dof, want in ((1, 12.7062), (2, 4.3027), (3, 3.1824), (5, 2.5706), (10, 2.2281), (30, 2.0423), (500, 1.9647)):
        assert F.t975(dof) == pytest.approx(want, abs=1e-4)


def test_a_straight_line_as_in_the_textbook():
    f = F.fit(pts((1, 2), (2, 1), (3, 4), (4, 3), (5, 5)), False)          # slope 0.8, se 0.34641, 3 spare points
    assert (f["a"], f["b"], f["r2"]) == pytest.approx((.6, .8, .64))
    assert f["b_ci"] == pytest.approx((.8 - 3.18245 * .34641, .8 + 3.18245 * .34641), abs=1e-4)


def test_error_bars_decide_how_much_a_point_counts():
    """The numbers in the Guide."""
    assert F.fit(pts((0, 0), (1, 1), (2, 5)), False)["b"] == pytest.approx(2.5)
    f = F.fit(pts((0, 0, -1, 1), (1, 1, 0, 2), (2, 5, -5, 15)), False)
    assert f["weighted"] and round(f["b"], 2) == 1.09
    one_bare = F.fit(pts((0, 0, -1, 1), (1, 1, 0, 2), (2, 5)), False)
    assert not one_bare["weighted"] and one_bare["b"] == pytest.approx(2.5)
    # one standard error each way is the narrower reading of the same bar, so its interval is 1.96 times wider
    a, b = (F.fit(pts((0, 0, -1, 1), (4, 4, 3, 5), (8, 8, 7, 9)), False, bars=k)["b_ci"] for k in ("95", "se"))
    assert (b[1] - b[0]) / (a[1] - a[0]) == pytest.approx(F.Z)


def test_an_s_curve_gives_back_the_curve_it_came_from():
    g = lambda x: 1 / (1 + math.exp(-(-6 + .05 * x)))
    for bars in (False, True):
        rows = [(x, g(x)) + ((g(x - 9), g(x + 9)) if bars else ()) for x in range(0, 200, 20)]
        f = F.fit(pts(*rows), True, "s")
        assert (f["a"], f["b"]) == pytest.approx((-6, .05), rel=1e-6) and f["weighted"] is bars
    y, lo, hi = f["at"]([60, 120])
    assert (lo < y).all() and (y < hi).all() and y[1] == pytest.approx(.5)


def test_counts_as_error_bars_match_a_logistic_regression():
    """Two groups, 30 of 100 and 60 of 100: the log odds ratio and its interval have a closed form."""
    lor, se = math.log(.6 / .4) - math.log(.3 / .7), math.sqrt(1 / 30 + 1 / 70 + 1 / 60 + 1 / 40)
    s = lambda e: 1 / (1 + math.exp(-e))
    rows = [(x, p, s(math.log(p / (1 - p)) - F.Z * d), s(math.log(p / (1 - p)) + F.Z * d))
            for x, p, d in ((0, .3, math.sqrt(1 / 30 + 1 / 70)), (1, .6, math.sqrt(1 / 60 + 1 / 40)))]
    f = F.fit(pts(*rows), True, "s")
    assert f["b"] == pytest.approx(lor) and f["b_ci"] == pytest.approx((lor - F.Z * se, lor + F.Z * se), rel=1e-6)


def test_what_cannot_be_fitted_says_why():
    for rows, chance, line in ((((1, 2),), False, "straight"), (((1, 2), (1, 3)), False, "straight"),
                               (((1, 0), (2, 0)), True, "s"), (((1, 1), (2, 1)), True, "s"),
                               (((1, 0), (2, 0), (3, 1)), True, "s"), (((1, 0), (2, .5)), True, "s")):
        f = F.fit(pts(*rows), chance, line)
        assert not f["ok"] and f["why"]
    f = F.fit(pts((1, 2), (2, 4)), False)
    assert f["ok"] and f["b"] == pytest.approx(2) and f["b_ci"] is None


def test_fitting_never_fails():
    rng = np.random.default_rng(8)
    for _ in range(3000):
        n, chance = int(rng.integers(0, 8)), bool(rng.random() < .6)
        rows = []
        for _i in range(n):
            x = float(rng.choice([0, 1, 1e-9, 1e9, rng.normal() * 10.0 ** rng.integers(-3, 6)]))
            y = float(rng.choice([0, 1, rng.random(), rng.random() ** 9])) if chance else float(rng.normal() * 10.0 ** rng.integers(-6, 7))
            row = (x, y)
            if rng.random() < .8:
                d = float(rng.choice([0, 1e-9, .1, 5])) * (1 if chance else abs(y) + 1)
                row = (x, y, max(0, y - d), min(1, y + d)) if chance else (x, y, y - d, y + d)
            rows.append(row)
        with np.errstate(all="raise", under="ignore"):
            f = F.fit(pts(*rows), chance, str(rng.choice(["s", "straight"])), str(rng.choice(["95", "se"])))
        if f["ok"]:
            assert math.isfinite(f["a"]) and math.isfinite(f["b"])
            y, lo, hi = f["at"]([0.0, 1.0])
            assert np.isfinite(y).all() and (lo is None or (not np.isnan(lo).any() and (lo <= hi).all()))
        else:
            assert f["why"]


def test_damaged_points_in_a_file_are_ignored():
    net = road()
    n = net.nodes["dist"]
    for junk in ({"speed": 3}, {"speed": {"points": "x"}}, {"speed": {"points": [1, None, {"x": "a", "y": float("nan")}, {"x": 1, "y": True}]}}):
        n.graph_data = junk
        assert all(p["y"] is None for p in F.stored(n, "speed")["points"])


# ------------------------------------------------------------------ the window

def show(gui, nid="dist", pid=None, net=None):
    from dwm.gui.document import Document
    from dwm.gui.graph import open_graph
    doc = Document(net or road())
    w = open_graph(doc, nid, pid)
    w.resize(980, 600)
    settle(gui)
    return doc, w


def settle(gui):
    for _ in range(4):
        gui.processEvents()


def put(w, r, c, text):
    w.table.item(r, c).setText(text)


def spot(w, x, y):
    return w.chart.to_px(x, y).toPoint()


def drag(w, a, b, release=True):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    QTest.mousePress(w.chart, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
    for t in (.3, .7, 1):
        at = QPointF(a) + (QPointF(b) - QPointF(a)) * t
        w.chart.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, at, w.chart.mapToGlobal(at), Qt.MouseButton.NoButton,
                                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    if release:
        QTest.mouseRelease(w.chart, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b)


def test_typing_saving_and_undo(gui, tmp_path):
    doc, w = show(gui)
    before = doc.marginal("dist").copy()
    assert w.chart.curve and w.chart.curve[1][-1] == pytest.approx(79)
    put(w, 0, 0, "20")
    put(w, 0, 1, "10 (7-13)")
    put(w, 1, 0, "60")
    put(w, 1, 1, "41")
    put(w, 1, 2, "±4")
    assert w.table.item(1, 3).text() == "45" and w.fit["weighted"]
    assert doc.net.nodes["dist"].graph_data["speed"]["points"][1] == {"x": 60, "y": 41, "lo": 37, "hi": 45}
    assert np.array_equal(before, doc.marginal("dist"))                     # points do not enter the math
    put(w, 1, 1, "lots")
    assert w.table.item(1, 1).text() == "41" and "not a number" in w.problem.text()
    path = str(tmp_path / "a.dwm")
    native.save(doc.net, path)
    assert native.load(path).nodes["dist"].graph_data == doc.net.nodes["dist"].graph_data
    for _ in range(5):
        doc.undo()
        settle(gui)
    assert not w.data["points"] and w.table.item(0, 0).text() == "" and w.fit is None
    doc.redo()
    settle(gui)
    assert w.table.item(0, 0).text() == "20"
    w.close()


def test_keys_as_in_a_spreadsheet(gui):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLineEdit
    doc, w = show(gui)
    t = w.table
    t.setFocus()
    t.setCurrentCell(0, 0)
    for text in ("1", "2"):
        QTest.keyClicks(t, text)
        QTest.keyClick(t.viewport().findChildren(QLineEdit)[-1], Qt.Key.Key_Return)
        settle(gui)
    assert [p["x"] for p in w.data["points"]] == [1, 2] and t.currentRow() == 2     # Enter goes down
    settle(gui)
    assert w.isVisible()
    QGuiApplication.clipboard().setText("1\t10\n2\t0.123456789012\n3\t30\n")
    t.setCurrentCell(0, 0)
    QTest.keyClick(t, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert [p["y"] for p in w.data["points"]] == [10, 0.123456789012, 30]
    t.setCurrentCell(1, 1)
    QTest.keyClick(t, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert QGuiApplication.clipboard().text() == "0.123456789012"           # every digit, not the ones shown
    put(w, 1, 1, t.item(1, 1).text())
    assert w.data["points"][1]["y"] == 0.123456789012
    QTest.keyClick(t, Qt.Key.Key_Delete)
    assert w.data["points"][1]["y"] is None and "needs both" in w.problem.text() and w.fit["n"] == 2
    QGuiApplication.clipboard().setText("\n".join(f"{i}\t{i * 2 + (i % 3)}" for i in range(3000)))
    t.setCurrentCell(0, 0)
    t.paste()
    assert len(w.data["points"]) == 3000 and w.fit["b"] == pytest.approx(2, abs=.01)
    w.close()


def test_dragging_a_point_and_its_bar(gui):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    doc, w = show(gui)
    w.table.setCurrentCell(0, 0)
    w._pasted("20\t10\t5\t15\n60\t40\t30\t50\n100\t70\t60\t80")
    steps = len(doc._undo)
    w.chart.over = 59.0                     # the guide line of the mouse before the drag
    drag(w, spot(w, 60, 40), spot(w, 60, 60))
    assert w.chart.over is None
    p = w.data["points"][1]
    assert p["y"] == pytest.approx(60, abs=1) and p["hi"] - p["lo"] == pytest.approx(20) and p["x"] == pytest.approx(60, abs=1)
    assert len(doc._undo) == steps + 1 and float(w.table.item(1, 1).text()) == pytest.approx(p["y"])
    drag(w, spot(w, 20, 15), spot(w, 20, 25))
    assert w.data["points"][0]["hi"] == pytest.approx(25, abs=1) and w.data["points"][0]["y"] == 10
    drag(w, spot(w, 20, 5), spot(w, 20, 40))
    assert w.data["points"][0]["lo"] == 10                                  # the low end stops at the point
    doc.undo()
    settle(gui)
    keep = [dict(q) for q in w.data["points"]]
    drag(w, spot(w, 100, 70), spot(w, 70, 20), release=False)
    assert w.data["points"] != keep
    QTest.keyClick(w, Qt.Key.Key_Escape)                                    # takes the drag back, does not close
    assert w.data["points"] == keep and w.isVisible()
    QTest.mouseRelease(w.chart, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(5, 5))
    assert w.data["points"] == keep
    steps = len(doc._undo)
    QTest.mouseClick(w.chart, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot(w, 100, 70))
    assert len(doc._undo) == steps and w.table.currentRow() == 2            # a click only selects
    QTest.mouseDClick(w.chart, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot(w, 40, 65))
    assert len(w.data["points"]) == 4 and w.data["points"][3]["y"] == pytest.approx(65, abs=1)
    w.close()


def test_my_line_goes_into_the_node(gui):
    doc, w = show(gui)
    w._from_equation()
    assert len(w.data["points"]) == 7 and "not measured" in w.result.text()
    assert w.fit["b"] == pytest.approx(.7) and w.fit["a"] == pytest.approx(-5)
    w._empty()
    w.table.setCurrentCell(0, 0)
    w._pasted("0\t0\n50\t51\n100\t99")
    w._use()
    settle(gui)
    n = doc.net.nodes["dist"]
    spec = D.parse_regression(n.expression)
    assert spec["sd"] == 6 and spec["terms"][0]["coef"] == pytest.approx(.99) and n.basis == "worked out"
    assert not w.use.isEnabled()
    assert w.chart.curve[1][-1] == pytest.approx(w.fit["at"]([120])[0][0], abs=1e-4)
    doc.undo()
    settle(gui)
    assert doc.net.nodes["dist"].expression == "normal(-5 + 0.7*speed, 6)" and w.use.isEnabled()
    w.close()


def test_a_yes_no_node_and_several_parents(gui):
    doc, w = show(gui, "crash", "speed")
    w._from_equation()
    assert w.shape() == "s" and not w.use.isEnabled() and "other parents" in w.result.text()
    put(w, 0, 1, "20")
    assert w.data["points"][0]["y"] == .2 and "from" not in w.data["points"][0]
    put(w, 0, 1, "140")
    assert "between 0% and 100%" in w.problem.text() and w.data["points"][0]["y"] == .2
    w._option("line", "straight")
    assert w.fit["line"] == "straight"
    from dwm.gui.graph import open_graph
    assert open_graph(doc, "crash", "wet") is w                             # one window per node
    assert [n for _x, n in w.chart.names] == ["yes", "no"] and len(w.chart.dots) == 2 and not w.data["points"]
    put(w, 0, 0, "Yes")
    put(w, 0, 1, "30%")
    assert w.data["points"][0]["x"] == 1 and w.table.item(0, 0).text() == "yes"
    w._want = "speed"
    w.refresh()
    assert len(w.data["points"]) == 7 and w.data["line"] == "straight"
    w.close()


def test_named_states_have_no_line(gui):
    doc, w = show(gui, "noise")
    assert len(w.chart.dots) == 3 and w.chart.dots[2][1] == pytest.approx(60)
    put(w, 0, 0, "city")
    put(w, 0, 1, "45")
    put(w, 1, 0, "motorway")
    put(w, 1, 1, "61")
    assert w.fit is None and "no line" in w.result.text()
    w.close()


def test_the_window_follows_the_network(gui):
    from dwm.gui import graph
    doc, w = show(gui)
    put(w, 0, 0, "20")
    put(w, 0, 1, "10")
    doc.rename_node("dist", "Braking distance", "braking")
    doc.rename_node("speed", "Pace", "pace")
    settle(gui)
    assert w.nid == "braking" and "Pace" in w.windowTitle() and w.data["points"] and graph._windows(doc) == {"braking": w}
    assert w.equation.text() == "Braking distance = normal(-5 + 0.7*Pace, 6)"
    n = doc.net.nodes["braking"]
    n.expression = "normal(1 + 0.5*pace, 6)"
    doc.net.touch_params(n)
    doc.commit("Edit formula", "params")
    settle(gui)
    assert w.chart.curve[1][-1] == pytest.approx(61)
    doc.delete(["braking"])
    settle(gui)
    assert w.gone and not graph._windows(doc)
    doc.undo()
    settle(gui)
    assert graph.open_graph(doc, "pace") is None                            # no parents, nothing to draw
    w = graph.open_graph(doc, "braking")
    assert w.data["points"][0]["y"] == 10
    doc.load(road())
    settle(gui)
    assert w.gone and not graph._windows(doc)


def test_the_value_that_is_set_is_marked(gui):
    doc, w = show(gui)
    assert w.chart.here is None
    doc.set_value("speed", 70)
    settle(gui)
    assert w.chart.here == pytest.approx((70, 44)) and w.chart.grab().width() > 0
    doc.clear_all_evidence()
    settle(gui)
    assert w.chart.here is None
    w.close()
    doc, w = show(gui, "crash")
    assert w._want == "speed"               # the parent with numbers comes first
    w.close()


def test_pictures_and_themes(gui):
    from dwm.gui import theme as T
    doc, w = show(gui)
    w.table.setCurrentCell(0, 0)
    w._pasted("20\t10\t5\t15\n60\t40\t30\t50\n1e300\t70\t60\t80")
    for name in T.THEMES:
        T.set_look("", "default", name)
        assert not w.chart.render_pixmap().isNull()
    w.close()


def test_anything_at_random(gui):
    """Many edits, drags, undos and changes of the network in between: the table, the file and the picture agree."""
    from PySide6.QtCore import QPoint
    from dwm.gui.graph import open_graph
    rng = random.Random(11)
    from dwm.gui.document import Document
    doc = Document(road())
    where = [("dist", "speed"), ("crash", "speed"), ("crash", "wet"), ("noise", "kind")]
    w = open_graph(doc, *where[0])
    words = ["", "5", "28%", "0.4", "-3", "yes", "city", "abc", "6 (5-7)", "3 ± 1", "±2", "1,5", "120", "1e12"]
    for step in range(900):
        do = rng.random()
        if do < .4:
            put(w, rng.randrange(8), rng.randrange(4), rng.choice(words))
        elif do < .5:
            w.table.setCurrentCell(rng.randrange(8), rng.randrange(4))
            w._pasted("\n".join("\t".join(rng.choice(words) for _ in range(rng.randint(1, 4))) for _ in range(rng.randint(1, 4))))
        elif do < .7:
            a = QPoint(rng.randrange(w.chart.width()), rng.randrange(w.chart.height()))
            live = [p for p in w.data["points"] if F.drawable(p, w.chart.chance)]
            if live:
                p = rng.choice(live)
                a = spot(w, p["x"], p["y"])
            drag(w, a, QPoint(rng.randrange(w.chart.width()), rng.randrange(w.chart.height())), release=rng.random() < .9)
            if w.chart.hold and rng.random() < .5:
                w.reject()
        elif do < .76:
            doc.undo()
        elif do < .8:
            doc.redo()
        elif do < .85:
            w._wiped([(rng.randrange(8), rng.randrange(4)) for _ in range(3)])
        elif do < .88:
            w._option("bars", rng.choice(["95", "se"]))
        elif do < .91 and w.chart.chance:
            w._option("line", rng.choice(["straight", "s"]))
        elif do < .93:
            w._from_equation()
        elif do < .95 and w.formula():
            w._use()
        elif do < .97:
            w.chart.let_go()
            w = open_graph(doc, *rng.choice(where))
        else:
            doc.toggle_evidence("wet", rng.randrange(2))
        if w.chart.hold:
            w.chart.let_go()
        settle(gui)
        assert not w.gone
        n, pts_ = doc.net.nodes[w.nid], w.data["points"]
        assert F.stored(n, w._want)["points"] == pts_ == w.chart.points, step
        for r in range(w.table.rowCount()):
            p = pts_[r] if r < len(pts_) else {}
            assert [w.table.item(r, c).text() for c in range(4)] == [w._text(k, p.get(k)) for k in F.KEYS]
        D.full_cpt(doc.net, n)
        w.chart.grab()
    w.close()
