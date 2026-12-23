"""One box and only what it is connected to: what is shown, the numbers and corrections, the checks, and the window."""
import pytest

from dwm.core.model import Network, Source

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, QPointF, Qt            # noqa: E402
from PySide6.QtTest import QTest                          # noqa: E402
from PySide6.QtWidgets import QApplication                # noqa: E402

from dwm.gui import isolate as I                          # noqa: E402


def net():
    """Stroke looks at one of two boxes, depending on Smoking; the number of Age depends on Sex."""
    n = Network("made up")
    for i, name, p in (("smoke", "Smoking", 0.3), ("age", "Older age", 0.4), ("sex", "Male", 0.5), ("sport", "Sport", 0.5)):
        n.add_node(i, name)
        n.set_table(i, [p, 1 - p])
    for i, name in (("s1", "Stroke (if smoking)"), ("s0", "Stroke (if not smoking)")):
        n.add_node(i, name, parents=["age", "sport", "sex"])
        n.nodes[i].def_type = "effects"
        n.nodes[i].effects = dict({"scale": "odds", "baseline": [0.05, 0.95], "factors": {
            "age": {"yes": {"v": [3.0]}}, "sport": {"yes": {"v": [0.5]}}, "sex": {"yes": {"v": [1.0]}}}})
    n.add_node("s", "Stroke", parents=["smoke", "s1", "s0"])
    n.set_table("s", [[1, 0], [1, 0], [0, 1], [0, 1], [1, 0], [0, 1], [1, 0], [0, 1]])
    n.add_node("w", "Weakness", parents=["s"])
    n.set_table("w", [[0.6, 0.4], [0.1, 0.9]])
    paper = Source(citation="Doe 2020, Journal", measure="OR", value="3", used=True, quote="three times", url="https://example.org/x")
    n.arcs[("age", "s1")].sources = [paper]
    n.arcs[("age", "s0")].sources = [Source(citation="Roe 2021, Journal", measure="OR", value="5.8", used=True)]
    n.arcs[("smoke", "s")].label = "11.6 with smoking, 5.1 without · picks the side"
    n.nodes["s1"].effects["rules"] = [{"when": {"sex": ["yes"], "age": ["yes"]}, "of": ["age"], "v": [2.0], "source": paper.uid, "note": "Table 9"}]
    n.touch_params(n.nodes["s1"])
    n.add_arc("sport", "w", used=False)
    for k, x in enumerate(n.nodes.values()):
        x.x, x.y = 260 * (k % 3), 170 * (k // 3)
    return n


def test_what_is_shown():
    n = net()
    assert I.serves(n, "s1") == ("s", "if smoking") and I.serves(n, "s") == ("s", "") and I.serves(n, "smoke") == ("smoke", "")
    up, down = I.around(n, "s")
    # the two boxes that only serve Stroke are folded into it
    assert {x.other for x in up} == {"smoke", "age", "sport", "sex"} and [x.other for x in down] == ["w"]
    by = {x.other: x for x in up}
    age = by["age"]
    assert [m.group for m in age.numbers] == ["if not smoking", "if smoking"] and up[0] is age
    a0, a1 = age.numbers
    assert a0.printed == "5.8" and a0.text == "OR 3" and a1.printed == "" and a1.rules == [0]
    assert age.corrected and by["sport"].raises == -1 and age.raises == 1 and not by["sport"].corrected
    assert I.lines_of(n, by["sport"]) == [("", "OR 0.5", "")] and len(I.lines_of(n, age)) == 2
    assert I.changed_by(n, age) == ["Male"] and I.changes(n, by["sex"]) == ["Older age"]
    # "11.6 with, 5.1 without" is an odds ratio of 2.44
    assert by["smoke"].numbers[0].text == "11.6 with smoking, 5.1 without" and by["smoke"].numbers[0].ratio == pytest.approx(2.4417, abs=1e-3)
    # from the other side
    _, down = I.around(n, "age")
    assert [(x.other, len(x.numbers)) for x in down] == [("s", 2)]
    up, down = I.around(n, "s1")
    assert {x.other for x in up} == {"age", "sport", "sex"} and [x.other for x in down] == ["s"]
    assert [x.other for x in I.around(n, "sport")[1]] == ["s"]
    assert [(x.other, x.used) for x in I.around(n, "sport", True)[1]] == [("s", True), ("w", False)]


def test_a_ratio_turned_around_is_not_a_correction():
    n = net()
    n.arcs[("sport", "s0")].sources = [Source(citation="x", measure="OR", value="2", used=True)]        # of no sport against sport
    up, _ = I.around(n, "s")
    assert not next(x for x in up if x.other == "sport").corrected


def test_one_of_several_states_has_the_papers_number():
    n = Network("two")
    n.add_node("b", "Both", states=["both", "one", "none"])
    n.set_table("b", [0.2, 0.3, 0.5])
    n.add_node("d", "D", parents=["b"])
    n.nodes["d"].def_type = "effects"
    n.nodes["d"].effects = {"scale": "odds", "baseline": [0.1, 0.9], "factors": {"b": {"both": {"v": [4.02]}, "one": {"v": [1.5]}}}}
    n.arcs[("b", "d")].sources = [Source(citation="x", measure="OR", value="4.02", used=True)]
    assert not I.around(n, "d")[0][0].corrected
    n.arcs[("b", "d")].sources[0].value = "9"
    assert I.around(n, "d")[0][0].corrected


def test_your_judgment_is_kept(tmp_path):
    from dwm import io as IO
    n = net()
    up, _ = I.around(n, "s")
    age = up[0]
    assert I.progress(n) == (0, len([a for a in n.arcs.values() if a.used]), {}) and I.verdict(n, age) == ""
    n.arcs[age.numbers[0].key].custom[I.CHECK] = "makes sense"
    assert I.verdict(n, age) == ""                      # one of the two is still to do
    n.arcs[age.numbers[1].key].custom[I.CHECK] = "wrong"
    assert I.verdict(n, age) == "wrong" and I.progress(n)[2] == {"makes sense": 1, "wrong": 1}
    path = str(tmp_path / "n.dwm")
    IO.save(n, path)
    assert I.progress(IO.load(path)) == I.progress(n)


@pytest.fixture
def win():
    app = QApplication.instance() or QApplication([])
    from dwm.gui import mainwindow as MW
    w = MW.MainWindow(net())
    w.resize(1500, 950)
    w.show()
    w.doc.wait_for_results(20)
    for _ in range(5):
        app.processEvents()
    yield app, w
    w.doc.dirty = False
    w.close()


def on_screen(w, nid):
    it = w.scene.node_item(nid)
    return w.view.mapFromScene(it.pos() + QPointF(0, it.box().top() + 8))


def spot(board, kind, *rest):
    board.grab()
    rect = next(r for r, what, _t in board._hit if what[0] == kind and what[1:1 + len(rest)] == rest)
    return rect.center().toPoint()


def test_a_click_isolates_only_when_it_is_on(win):
    app, w = win
    v = w.view.viewport()
    assert not w.a_isolate.isChecked()                  # a small network is easier to see whole
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, on_screen(w, "age"))
    assert not w.isolated()
    w.a_isolate.setChecked(True)                        # one box was selected: it is shown at once
    assert w.isolated() and w.isolate.nid == "age"
    QTest.keyClick(w.isolate, Qt.Key.Key_Escape)
    assert not w.isolated() and w.scene.selected()[0] == ["age"]
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, on_screen(w, "s"))
    assert w.isolated() and w.isolate.nid == "s" and w.scene.selected()[0] == ["s"]
    w.a_isolate.setChecked(False)
    assert not w.isolated()
    # a box that is dragged is not isolated
    w.a_isolate.setChecked(True)
    w.show_everything()
    p = on_screen(w, "w")
    QTest.mousePress(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    for k in range(1, 6):
        QTest.mouseMove(v, p + QPoint(12 * k, 6 * k))
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p + QPoint(60, 30))
    assert not w.isolated()


def test_walking_through_it(win):
    app, w = win
    w.isolate_node("s")
    v, b = w.isolate, w.isolate.board
    app.processEvents()
    assert {what[1] for _r, what, _t in b._hit if what[0] == "go"} == {"smoke", "age", "sport", "sex", "w"}
    QTest.mouseClick(b, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot(b, "link", 0, 0))
    assert not v.page.isHidden() and "Older age → Stroke" in v.page.head.text()
    told = " ".join(x.text() for x in v.page.body.findChildren(type(v.page.head)))
    assert "Doe 2020" in told and "three times" in told and "Corrected" in told and "5.8" in told and "Male is yes" in told and "Table 9" in told
    v.page.verdicts["makes sense"].click()
    assert I.progress(w.doc.net)[0] == 2 and "2 of" in v.checked.text() and v.page.verdicts["makes sense"].isChecked()
    w.doc.undo()
    assert I.progress(w.doc.net)[0] == 0 and w.isolated()
    seen = set()
    for _ in range(5):
        seen.add(v.page.head.text())
        v._step(1)
    assert len(seen) == 5 and b.chosen == (0, 0)
    # setting a state here is a finding like any other
    before = float(w.doc.marginal("s")[0])
    v._act(("go", "age"))
    assert v.nid == "age" and v.page.isHidden() and w.scene.selected()[0] == ["age"]
    QTest.mouseClick(b, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot(b, "state", 0))
    w.doc.wait_for_results(20)
    assert w.doc.net.evidence["age"]["state"] == "yes" and float(w.doc.marginal("s")[0]) > before
    v.l_back.click()
    assert v.nid == "s" and not v.l_back.isEnabled()
    w.go_to_node("w")
    assert w.isolated() and v.nid == "w"
    w.go_to_arc(("s", "w"))
    assert not w.isolated()


def test_a_rule_at_work_shows_the_number_in_force(win):
    app, w = win
    w.doc.set_evidence("sex", "hard", "yes")
    w.doc.wait_for_results(20)
    w.isolate_node("s")
    assert w.doc.at_work("age", "s1") == ("rule", [0])
    assert not w.isolate.grab().isNull()


def test_changes_while_it_is_open(win):
    app, w = win
    w.isolate_node("s")
    v = w.isolate
    v._act(("link", 0, 3))
    w.doc.delete(arcs=[("sport", "s1"), ("sport", "s0")])
    assert len(v.board.sides[0]) == 3 and v.board.chosen is None and v.page.isHidden()
    v._reference()
    v.order.setCurrentIndex(1)
    v._ordered(1)
    v.grab()
    w.doc.delete(["s"])
    assert not w.isolated()
    w.doc.undo()
    w.isolate_node("s")
    w.doc.load(Network("empty"))
    assert not w.isolated() and w.isolate.nid is None


def test_many_boxes_and_the_picture(win, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog
    from tests.standins import strict
    app, w = win
    n = w.doc.net
    for k in range(30):
        n.add_node(f"c{k}", f"Cause number {k} with a name that is far too long for its box", parents=["s"])
        n.set_table(f"c{k}", [[0.5, 0.5], [0.1 + k / 100, 0.9 - k / 100]])
    w.doc.commit("more")
    w.isolate_node("s")
    b = w.isolate.board
    assert len(b.visible(1)) == I.FIRST
    w.isolate._act(("more", 1))
    assert len(b.visible(1)) == 31 and b.minimumHeight() > 1000
    for width in (700, 1100, 1900):
        w.isolate.resize(width, 800)
        w.isolate.grab()
    w.isolate._act(("more", 1))
    assert len(b.visible(1)) == I.FIRST
    pm = b.render_pixmap()
    assert pm.height() == int((b.tall() + 16) * 2)
    out = str(tmp_path / "x.png")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", strict(lambda *a, **k: (out, "")))
    w.isolate.b_save.click()
    w.isolate.b_copy.click()
    assert (tmp_path / "x.png").stat().st_size > 5000 and not QApplication.clipboard().pixmap().isNull()
    import dwm.gui.mainwindow as MW
    assert len(n.nodes) < MW.MANY_NODES
    big = Network("big")
    for k in range(MW.MANY_NODES + 1):
        big.add_node(f"x{k}", f"X {k}")
    w.doc.dirty = False
    w.doc.load(big)
    assert w.a_isolate.isChecked() and "isolate" not in big.settings


def test_double_click_and_renaming(win):
    app, w = win
    w.a_isolate.setChecked(True)
    w.show_everything()
    QTest.mouseClick(w.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, on_screen(w, "s"))
    b = w.isolate.board
    at = spot(b, "go", "age")
    QTest.mouseClick(b, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
    assert w.isolate.nid == "s"                         # the second half of a double click
    b._until = 0
    QTest.mouseClick(b, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
    assert w.isolate.nid == "age"
    w.rename_inline("age")
    assert not w.isolated() and w._rename_edit is not None and w._rename_edit.isVisible()
    w._cancel_rename()


def test_it_does_not_switch_itself_on_while_building(win):
    import dwm.gui.mainwindow as MW
    app, w = win
    for k in range(MW.MANY_NODES + 1):
        w.doc.net.add_node(f"n{k}", f"N {k}")
    w.doc.commit("many")
    w.doc.undo()
    w.doc.redo()
    assert len(w.doc.net.nodes) > MW.MANY_NODES and not w.a_isolate.isChecked()


def test_the_number_in_force_with_what_is_known():
    n = net()
    s1 = n.nodes["s1"]
    s1.effects["rules"] = [{"when": {"sex": ["yes"], "age": ["yes"]}, "of": ["age"], "v": [2.0]},
                           {"when": {"sex": ["yes"], "sport": ["yes"], "age": ["yes"]}, "of": ["age"], "v": [1.5]}]
    n.touch_params(s1)
    age = next(x for x in I.around(n, "s")[0] if x.other == "age")
    num1 = age.numbers[1]
    assert I.in_force(n, num1) == "" and I.changed_by(n, age) == ["Male", "Sport"]
    n.evidence["sex"] = {"kind": "hard", "state": "yes"}
    assert I.situation(n, num1) == ([0], [1], ["Sport"]) and I.in_force(n, num1) == ""     # it still depends on Sport
    n.evidence["sport"] = {"kind": "hard", "state": "yes"}
    assert I.in_force(n, num1) == "OR 1.5" and I.changed_by(n, age) == []                   # the closest rule
    n.evidence["sport"]["state"] = "no"
    assert I.in_force(n, num1) == "OR 2"
    n.evidence["sex"]["state"] = "no"
    assert I.situation(n, num1) == ([], [], []) and I.in_force(n, num1) == "" and age.corrected


def test_ranges_and_the_other_side():
    n = Network("three")
    n.add_node("w", "Weight", states=["high", "some", "none"])
    n.set_table("w", [0.2, 0.3, 0.5])
    n.add_node("m", "Sex", states=["male", "female"])
    n.set_table("m", [0.5, 0.5])
    n.add_node("d", "D", parents=["w", "m"])
    d = n.nodes["d"]
    d.def_type = "effects"
    d.effects = {"scale": "odds", "baseline": [0.1, 0.9], "factors": {
        "w": {"high": {"v": [2.15]}, "some": {"v": [1.23]}}, "m": {"male": {"v": [3.44]}}}}
    n.touch_params(d)
    n.arcs[("w", "d")].sources = [Source(citation="x", measure="RR", value=v, used=True) for v in ("1.8", "4.1")]
    n.arcs[("m", "d")].sources = [Source(citation="y", measure="OR", value="0.68", used=True)]
    n.arcs[("m", "d")].description = "Number: female: OR 0.68 (0.6 to 0.76)."
    by = {x.other: x.numbers[0] for x in I.around(n, "d")[0]}
    assert (by["w"].printed, by["w"].text) == ("RR 1.8 to 4.1", "OR 1.23 to 2.15")
    assert by["m"].printed == "1.47"                    # men against women, like the number that is used
    d.effects["factors"]["m"]["male"]["v"] = [1 / 0.68]
    n.touch_params(d)
    assert I.around(n, "d")[0][-1].numbers[0].printed == "" or not next(x for x in I.around(n, "d")[0] if x.other == "m").corrected


def test_whether_an_arrow_matters_is_kept_until_something_changes():
    from dwm.core import flow
    n = net()
    assert flow.matters(n, "s1", "age") is True and flow.matters(n, "s1", "sex") is True
    n.nodes["s1"].effects["factors"]["age"]["yes"]["v"] = [1.0]
    n.nodes["s1"].effects["rules"] = []
    n.touch_params(n.nodes["s1"])
    assert flow.matters(n, "s1", "age") is False and flow.matters(n.copy(), "s1", "sport") is True
