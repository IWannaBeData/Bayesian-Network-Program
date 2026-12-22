"""The double-counting check in the window."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from dwm import io as IO
from dwm.core import definitions as D
from dwm.core import onepaper as P
from dwm.core import overlap as O
from dwm.core.model import Source
from test_overlap import many, triangle, web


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


def show(w, net, tmp_path):
    path = str(tmp_path / "n.dwm")
    IO.save(net, path)
    w.open_path(path)
    QTest.qWait(60)
    return w.sens.overlap


def press(view, text):
    QTest.qWait(30)
    b = next(b for b in view.findChildren(QPushButton) if text in b.text() and b.isVisibleTo(view))
    b.click()
    QTest.qWait(60)


def test_run_look_fix_undo(main, tmp_path):
    v = show(main, triangle("none"), tmp_path)
    main.a_overlap.trigger()
    QTest.qWait(60)
    assert main.dock_bottom.isVisible() and v.isVisible() and v.table.rowCount() == 2 and "1 not accounted for" in v.head.text()
    assert main.scene.ctx.highlight_arcs == {("Obesity", "Stroke"), ("Obesity", "Diabetes"), ("Diabetes", "Stroke")}
    assert v.table.item(0, 0).text() == "Not accounted for" and v.table.item(0, 2).text() == "Diabetes" and v.table.item(0, 3).text() == "3"
    v.table.selectRow(0)
    press(v, "Take it out")
    net = main.doc.net
    assert P.effect_of(net, "Obesity", "Stroke")[0]["v"] < 3 and "0 not accounted for" in v.head.text() and "Ctrl+Z" in v.head.text()
    assert v.current().key == ("Obesity", "Stroke") and v.current().taken_out
    main.doc.undo()
    QTest.qWait(60)
    assert P.effect_of(main.doc.net, "Obesity", "Stroke")[0]["v"] == pytest.approx(3) and "changed" in v.head.text()
    v.run()
    assert "1 not accounted for" in v.head.text()
    main.clear_highlight()
    assert main.scene.ctx.highlight_arcs is None


def test_the_arrow_says_what_is_left(main, tmp_path):
    v = show(main, triangle("none"), tmp_path)
    O.subtract(main.doc.net, "Obesity", "Stroke")
    main.doc.commit("x", "structure")
    v.run()
    main.go_to_arc(("Obesity", "Stroke"))
    QTest.qWait(60)
    from PySide6.QtWidgets import QLabel
    assert any("what is left for this arrow" in x.text() for x in main.inspector.findChildren(QLabel))
    main.sens.show_overlap(True)
    main.show_panel(main.sens)
    v.table.selectRow(next(i for i, f in enumerate(v.found) if f.key == ("Obesity", "Stroke")))
    press(v, "Put the paper's number back")
    assert P.effect_of(main.doc.net, "Obesity", "Stroke")[0]["v"] == pytest.approx(3)


def test_crossing_asks(main, tmp_path, monkeypatch):
    from dwm.gui import overlapview as V
    v = show(main, triangle("none", direct=1.1, first=20.0, second=12.0), tmp_path)
    main.a_overlap.trigger()
    QTest.qWait(60)
    v.table.selectRow(0)
    monkeypatch.setattr(V, "run_dialog", lambda d: 0)
    press(v, "Take it out")
    assert P.effect_of(main.doc.net, "Obesity", "Stroke")[0]["v"] == pytest.approx(1.1)
    monkeypatch.setattr(V, "run_dialog", lambda d: (d._pick("drop"), 1)[1])
    press(v, "Take it out")
    assert P.effect_of(main.doc.net, "Obesity", "Stroke")[0]["v"] == 1.0


def test_a_dotted_line_together_and_groups(main, tmp_path, monkeypatch):
    from dwm.gui import overlapview as V
    net = web({"A": 0.3, "B": 0.2, "C": 0.1}, [("A", "C", 2, "none"), ("B", "C", 3, "none")])
    net.add_maybe("A", "B")
    v = show(main, net, tmp_path)
    main.a_overlap.trigger()
    QTest.qWait(60)
    v.table.selectRow(0)

    def fill(d):
        d.share.setText("99%")
        d.go()
        assert d.bad.isVisibleTo(d) and "cannot be" in d.bad.text()     # said in the question, nothing changed
        d.share.setText("40%")
        d.paper.setText("A survey 2020")
        d.go()
        return d.result()
    monkeypatch.setattr(V, "run_dialog", fill)
    press(v, "Say how often they go together")
    assert main.doc.net.arcs["A", "B"].used and main.doc.net.arcs["A", "B"].sources[0].value == "40%"
    assert v.current().fix == "subtract"
    main.doc.undo()
    QTest.qWait(60)
    v.run()
    v.table.selectRow(0)

    def fill2(d):
        d.go()
        assert "all three" in d.bad.text()
        for k, x in (("a", "1.8"), ("b", "2.5"), ("both", "3.1")):
            d.boxes[k].setText(x)
        d.paper.setText("Lee 2020")
        d.go()
        return d.result()
    monkeypatch.setattr(V, "run_dialog", fill2)
    press(v, "One paper has both")
    g = next(i for i in main.doc.net.nodes if i not in "ABC")
    assert main.doc.net.nodes["C"].parents == [g] and v.found[0].status == O.YES


def test_own_chance_in_the_panel(main, tmp_path):
    v = show(main, many(), tmp_path)
    main.a_overlap.trigger()
    QTest.qWait(60)
    v.table.selectRow(0)
    press(v, "Give every cause its own chance")
    assert D.own_chances(main.doc.net.nodes["C"]) and v.found[0].status == O.YES
    v.table.selectRow(0)
    press(v, "Multiply them again")
    assert not D.own_chances(main.doc.net.nodes["C"])


def test_the_panel_survives_another_network(main, tmp_path):
    v = show(main, triangle("none"), tmp_path)
    main.a_overlap.trigger()
    QTest.qWait(60)
    show(main, many("odds"), tmp_path)
    QTest.qWait(60)
    for r in range(v.table.rowCount()):
        v.table.selectRow(r)
        for b in v.findChildren(QPushButton):
            if b.isVisibleTo(v) and "Take" in b.text():
                b.click()
    main.a_sens.trigger()
    assert main.sens.pages.currentIndex() == 0


def test_the_paper_form_keeps_the_new_fields(app):
    from dwm.gui.infotabs import SourceDialog
    net = triangle()
    s = Source(citation="Lee 2020", adjustment="age", mediated="diabetes", not_mediated="blood pressure", methods="We asked.")
    d = SourceDialog(s, None, "Edit source", net=net, files=[])
    assert d.f["mediated"].text() == "diabetes" and d.methods.toPlainText() == "We asked."
    d.f["not_mediated"].setText("smoking")
    d.methods.setPlainText("We counted.")
    out = d.result_source()
    assert (out.mediated, out.not_mediated, out.methods) == ("diabetes", "smoking", "We counted.")


def test_the_window_says_when_too_few_draws_were_usable(main, tmp_path):
    from test_rare_findings import lone, sampled
    show(main, lone(6), tmp_path)
    doc = main.doc
    res = sampled(lone(6), {"F": {"kind": "hard", "state": "yes"}}, 1000)
    doc.results, doc.stale = res, False
    doc.calcChanged.emit()
    doc.resultsChanged.emit()
    assert "Too few" in main.method_label.text() and "far off" in main.method_label.toolTip()
