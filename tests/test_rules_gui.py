"""Numbers that depend on another node, in the window. All numbers are made up."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from dwm import io as IO
from dwm.core import linknumbers as K
from dwm.core import rules as R
from dwm.core.model import Network, Source
from test_rules import put, streets

ARC = ("rain", "jam")


@pytest.fixture(scope="module")
def app():
    from dwm.gui import theme as T
    a = QApplication.instance() or QApplication([])
    T.apply(a)
    return a


@pytest.fixture
def main(app):
    from dwm.gui import mainwindow as MW
    w = MW.MainWindow()
    w.resize(1400, 850)
    w.show()
    app.processEvents()
    yield w
    w.doc.dirty = False
    w.close()


def show(w, net, tmp_path, arc=ARC):
    path = str(tmp_path / f"{len(list(tmp_path.iterdir()))}.dwm")
    IO.save(net, path)
    w.open_path(path)
    QTest.qWait(60)
    choose(w, arc)
    return next(x for x in vars(w).values() if type(x).__name__ == "Inspector")


def choose(w, arc):
    from dwm.gui.canvas import ArcItem
    w.scene.clearSelection()
    next(i for i in w.scene.items() if isinstance(i, ArcItem) and i.arc.key == arc).setSelected(True)
    QTest.qWait(60)


def label(w, arc=ARC):
    from dwm.gui.canvas import ArcItem
    return next(i for i in w.scene.items() if isinstance(i, ArcItem) and i.arc.key == arc).label()


def lines(insp):
    return [x.text() for x in insp.page.relation.number.rules.findChildren(QLabel)]


def test_add_see_change_remove_undo(main, tmp_path):
    from dwm.gui.rulesview import RuleDialog
    net = streets()
    s = Source(citation="Made-up study", measure="OR", value="5", ci_low="4", ci_high="6")
    net.arcs[ARC].sources.append(s)
    insp = show(main, net, tmp_path)
    doc = main.doc
    rows = insp.page.relation.number.rules
    assert rows.add is not None and label(main) == "OR 5"
    rows.add.click()
    QTest.qWait(30)
    d = next(x for x in main.findChildren(RuleDialog) if x.isVisible())
    assert not d.ok.isEnabled()
    d.conds[0][0].setCurrentIndex(d.conds[0][0].findData("works"))
    assert d.ok.isEnabled() and "No effect when Works is no" in d.says.text() and len(d.bars.rows) == 4
    d.accept()
    QTest.qWait(80)
    assert doc.net.nodes["jam"].effects["rules"] == [{"when": {"rain": ["yes"], "works": ["no"]}, "of": ["rain"], "v": [1.0]}]
    assert label(main) == "OR 2 · depends" and any("depends on Works" in t for t in lines(insp))
    doc.set_evidence("works", "hard", "no")
    QTest.qWait(80)
    assert label(main) == "no effect now" and "counts now" in lines(insp)
    doc.set_evidence("rain", "hard", "yes")
    QTest.qWait(80)
    assert doc.marginal("jam")[0] == pytest.approx(0.1, abs=1e-12)
    doc.set_evidence("works", "hard", "yes")
    QTest.qWait(80)
    assert label(main) == "OR 2"
    assert "counts now" not in lines(insp) and any("general number counts" in t for t in lines(insp))
    # another number, from the paper
    d = RuleDialog(doc, ARC, None, main)
    d.form.setCurrentIndex(d.form.findData(R.INSTEAD))
    d.conds[0][0].setCurrentIndex(d.conds[0][0].findData("works"))
    d.paper.setCurrentIndex(d.paper.findData(s.uid))
    d._take_paper()
    assert d.value.text() == "5" and d.ok.isEnabled()
    d.value.setText("-3")
    d._refresh()
    assert not d.ok.isEnabled() and "above zero" in d.says.text()
    d.value.setText("5")
    assert d.apply()
    QTest.qWait(80)
    assert label(main) == "OR 5 now" and any("Made-up study" in t for t in lines(insp))
    # opening it again and pressing Use changes nothing
    for at in (0, 1):
        was = [dict(r) for r in doc.net.nodes["jam"].effects["rules"]]
        d = RuleDialog(doc, ARC, at, main)
        assert d.apply()
        assert doc.net.nodes["jam"].effects["rules"] == was
    insp.page.relation.number.rules._remove(1)
    QTest.qWait(50)
    assert len(doc.net.nodes["jam"].effects["rules"]) == 1
    doc.undo()
    QTest.qWait(50)
    assert len(doc.net.nodes["jam"].effects["rules"]) == 2 and any("OR 5" in t for t in lines(insp))
    choose(main, ("works", "jam"))
    assert any("Decides a number: Rain" in t for t in lines(insp))


def test_a_node_that_was_not_connected_and_two_conditions(main, tmp_path):
    from dwm.gui.rulesview import RuleDialog
    net = streets()
    net.add_node("season", "Season", states=("winter", "spring", "summer"))
    net.set_table("season", [0.3, 0.3, 0.4])
    net.add_node("late", "Late")
    net.add_arc("jam", "late")
    show(main, net, tmp_path)
    d = RuleDialog(main.doc, ARC, None, main)
    assert [i for _n, i in d.names] == ["works", "season"]          # nothing that comes after the child
    d.form.setCurrentIndex(d.form.findData(R.TOGETHER))
    d.conds[0][0].setCurrentIndex(0)
    d.more.click()
    d.conds[1][0].setCurrentIndex(1)
    d.kind.setCurrentIndex(d.kind.findData("risk"))
    d.value.setText("3")
    d._refresh()
    assert "now counts in the calculation" in d.says.text()
    assert d.bars.rows[0][1] == pytest.approx(0.3, abs=1e-12)       # a relative risk of 3 on 10%, although the node works with odds ratios
    assert d.apply()
    assert main.doc.net.arcs[("season", "jam")].used
    QTest.qWait(50)
    assert label(main, ("season", "jam")) .endswith("depends")


def test_no_offer_for_a_reference_arrow(main, tmp_path):
    net = streets()
    net.set_arc_used("rain", "jam", False)
    insp = show(main, net, tmp_path)
    assert insp.page.relation.number.rules.add is None


def test_no_offer_before_there_are_numbers(main, tmp_path):
    net = Network("no numbers yet")
    for i in ("rain", "jam"):
        net.add_node(i, i.title())
    net.add_arc("rain", "jam")
    insp = show(main, net, tmp_path)
    assert insp.page.relation.number.rules.add is None


def test_an_arrow_with_plain_chances(main, tmp_path):
    from dwm.gui.rulesview import RuleDialog
    net = Network("chances")
    for i in ("rain", "works", "jam"):
        net.add_node(i, i.title())
    net.set_table("rain", [0.3, 0.7])
    net.set_table("works", [0.3, 0.7])
    net.add_arc("rain", "jam")
    K.set_chances(net, "rain", "jam", {"yes": 0.3}, 0.1)            # a plain table for now
    show(main, net, tmp_path)
    d = RuleDialog(main.doc, ARC, None, main)
    d.conds[0][0].setCurrentIndex(0)
    assert d.apply()
    n = main.doc.net
    assert float(n.engine().infer({"rain": {"kind": "hard", "state": "yes"}, "works": {"kind": "hard", "state": "yes"}})["jam"][0]) == pytest.approx(0.3)
    assert float(n.engine().infer({"rain": {"kind": "hard", "state": "yes"}, "works": {"kind": "hard", "state": "no"}})["jam"][0]) == pytest.approx(0.1)


def test_a_result_that_settles_the_condition(main, tmp_path):
    """The condition is not set itself but follows from what is."""
    net = streets()
    net.add_node("sign", "Sign")
    net.add_arc("works", "sign")
    net.set_table("sign", [[1.0, 0.0], [0.0, 1.0]])
    put(net, R.ONLY)
    show(main, net, tmp_path)
    main.doc.set_evidence("sign", "hard", "no")
    QTest.qWait(100)
    assert label(main) == "no effect now"
