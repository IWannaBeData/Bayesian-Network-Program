"""The simple panel in the window: one selected paper per number, a guess instead, and lines that say "maybe"."""
import os
import sys
import traceback

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QSettings                                            # noqa: E402
from PySide6.QtTest import QTest                                                # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit                  # noqa: E402

from dwm.core.model import Network, Source                                      # noqa: E402
from dwm.core import linknumbers as K                                           # noqa: E402
from dwm.core import onepaper as P                                              # noqa: E402
from dwm.gui.tables import CptView                                              # noqa: E402


@pytest.fixture(scope="module")
def gui(tmp_path_factory):
    home = tmp_path_factory.mktemp("appdata")
    os.environ["APPDATA"] = str(home)
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(home))
    app = QApplication.instance() or QApplication(sys.argv[:1])
    from dwm.gui import theme
    theme.apply(app)
    errors = []
    old_hook = sys.excepthook
    sys.excepthook = lambda k, v, tb: errors.append("".join(traceback.format_exception(k, v, tb)))
    yield app, errors
    sys.excepthook = old_hook
    from dwm.gui import mainwindow as MW
    for w in list(MW.WINDOWS):
        w.doc.dirty = False
        w.close()
    app.processEvents()


def pump(app, ms=60):
    for _ in range(12):
        app.processEvents()
    QTest.qWait(ms)


def paper(cite, measure, value, lo="", hi="", equation=""):
    s = Source(citation=cite, measure=measure, value=value, ci_low=lo, ci_high=hi)
    s.equation = equation
    return s


def small():
    """Rain (30%, from a paper) -> Late bus (a paper: 20% of everybody; odds ratio 3 on the arrow, from a paper)."""
    net = Network("bus")
    for i, name in (("rain", "Rain"), ("late", "Late bus")):
        net.add_node(i, name)
        net.set_table(i, [0.5, 0.5])
    net.add_arc("rain", "late")
    a, b, c, d = (paper("Adams 2020", "Prevalence", "30%"), paper("Brown 2021", "OR", "3", "2", "4.5"),
                  paper("Clark 2022", "RR", "2"), paper("Davis 2019", "Prevalence", "20%", "18%", "22%"))
    net.nodes["rain"].sources += [a, paper("Evans 2018", "Prevalence", "40%")]
    net.arcs["rain", "late"].sources += [b, c]
    net.nodes["late"].sources += [d]
    P.pick(net, ("node", "rain"), a)
    K.set_chance(net, "late", 0.1)
    P.pick(net, ("arc", "rain", "late"), b)
    P.pick(net, ("node", "late"), d)
    return net


def window(app, net):
    from dwm.gui.mainwindow import MainWindow
    w = MainWindow(net)
    w.resize(1300, 900)
    w.show()
    pump(app, 120)
    return w


def close(w):
    w.doc.dirty = False
    w.close()


def items(picker):
    return [picker.box.itemText(i) for i in range(picker.box.count()) if picker.box.itemText(i)]


def choose(app, picker, starts):
    i = next(i for i in range(picker.box.count()) if picker.box.itemText(i).startswith(starts))
    picker.box.setCurrentIndex(i)
    picker.box.activated.emit(i)
    pump(app)


def typed_in(widget):
    """Boxes somebody could type a number in."""
    return [e for e in widget.findChildren(QLineEdit) if e.isVisible() and not e.isReadOnly()]


def test_a_selected_paper_leaves_nothing_else_to_fill_in(gui):
    app, errors = gui
    w = window(app, small())
    m = w.doc.marginal("late")
    assert m[0] == pytest.approx(0.2, abs=1e-9)                  # the paper's number, everybody together
    for nid in ("rain", "late"):
        w.go_to_node(nid)
        pump(app)
        num = w.inspector.page.number
        assert not typed_in(num) and not [v for v in num.findChildren(CptView) if v.isVisible()] and not num.other.isVisible()
        assert num.picker.off.isVisible()
    w.go_to_arc(("rain", "late"))
    pump(app)
    num = w.inspector.page.relation.number
    assert not typed_in(num) and num.picker.box.currentText().startswith("Brown 2021   OR 3")
    close(w)
    assert not errors, errors[0]


def test_letting_go_keeps_the_number_as_a_guess_and_opens_the_box(gui):
    app, errors = gui
    w = window(app, small())
    w.go_to_node("rain")
    pump(app)
    num = w.inspector.page.number
    before = w.doc.marginal("late").tolist()
    num.picker.off.click()
    pump(app)
    num = w.inspector.page.number
    n = w.doc.net.nodes["rain"]
    assert n.basis == "guess" and not any(s.used for s in n.sources) and num.picker.box.currentText() == "Just a guess"
    assert not num.picker.off.isVisible() and num.edit.text() == "30%"
    assert w.doc.marginal("late").tolist() == before
    num.edit.setText("50%")
    num.edit.editingFinished.emit()
    pump(app)
    assert w.doc.marginal("rain")[0] == pytest.approx(0.5) and w.doc.net.nodes["rain"].basis == "guess"
    choose(app, w.inspector.page.number.picker, "Evans 2018")
    assert w.doc.marginal("rain")[0] == pytest.approx(0.4) and w.inspector.page.number.picker.off.isVisible()
    choose(app, w.inspector.page.number.picker, "Not known")
    assert w.doc.net.nodes["rain"].basis == "not known" and w.inspector.page.number.picker.box.currentText() == "Not known"
    for _ in range(4):
        w.doc.undo()
        pump(app, 20)
    assert w.doc.net.nodes["rain"].sources[0].used and w.doc.marginal("late").tolist() == before
    close(w)
    assert not errors, errors[0]


def test_an_arrow_takes_another_paper_or_a_guess(gui):
    app, errors = gui
    w = window(app, small())
    w.go_to_arc(("rain", "late"))
    pump(app)
    rel = lambda: w.inspector.page.relation.number
    choose(app, rel().picker, "Clark 2022")
    arc = w.doc.net.arcs["rain", "late"]
    assert [s.used for s in arc.sources] == [False, True]
    e = P.effect_of(w.doc.net, "rain", "late")
    assert e[0]["kind"] == "risk" and e[0]["v"] == pytest.approx(2)
    choose(app, rel().picker, "Just a guess")
    arc = w.doc.net.arcs["rain", "late"]
    assert arc.basis == "guess" and not any(s.used for s in arc.sources)
    assert P.effect_of(w.doc.net, "rain", "late")[0]["v"] == pytest.approx(2)        # the number itself stays
    assert rel().change.isVisible()
    close(w)
    assert not errors, errors[0]


def test_new_paper_offers_only_what_fits_and_is_used_at_once(gui, monkeypatch):
    app, errors = gui
    from dwm.gui import infotabs
    w = window(app, small())
    seen = {}

    def fill(dlg):
        seen["m"] = [dlg.measure.itemText(i) for i in range(dlg.measure.count())]
        dlg.citation.setPlainText("Fox 2023")
        dlg.f["value"].setText("25%")
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(infotabs, "run_dialog", fill)
    w.go_to_node("rain")
    pump(app)
    choose(app, w.inspector.page.number.picker, "New paper")
    assert seen["m"] and not [x for x in seen["m"] if x.startswith(("OR", "RR", "HR"))]
    assert w.doc.marginal("rain")[0] == pytest.approx(0.25)
    assert w.inspector.page.number.picker.box.currentText().startswith("Fox 2023")
    close(w)
    assert not errors, errors[0]


def test_an_equation_is_shown_as_an_equation(gui):
    app, errors = gui
    net = small()
    s = paper("Green 2024", "", "", equation="logistic(-2 + 1.5*Rain)")
    net.nodes["late"].sources.append(s)
    w = window(app, net)
    w.go_to_node("late")
    pump(app)
    choose(app, w.inspector.page.number.picker, "Green 2024")
    from PySide6.QtWidgets import QLabel
    num = w.inspector.page.number
    shown = [x.text() for x in num.findChildren(QLabel) if x.objectName() == "equation"]
    assert shown == ["Late bus = logistic(-2 + 1.5*Rain)"]
    assert not typed_in(num) and not num.other.isVisible() and num.graph.isVisible()
    w.go_to_arc(("rain", "late"))
    pump(app)
    assert not w.inspector.page.relation.number.picker.isVisible()                  # the equation says it all
    w.go_to_node("late")
    pump(app)
    w.inspector.page.number.picker.off.click()
    pump(app)
    assert w.doc.net.nodes["late"].expression and w.doc.net.nodes["late"].basis == "guess"
    close(w)
    assert not errors, errors[0]


def test_a_maybe_line_changes_nothing_and_becomes_an_arrow_when_asked(gui, monkeypatch):
    app, errors = gui
    net = small()
    net.add_node("jam", "Traffic jam")
    net.set_table("jam", [0.2, 0.8])
    w = window(app, net)
    before = {n: w.doc.marginal(n).tolist() for n in w.doc.net.nodes}
    w.scene.clearSelection()
    for n in ("rain", "jam"):
        w.scene.node_item(n).setSelected(True)
    w.a_link_maybe.trigger()
    pump(app)
    a = w.doc.net.link_between("rain", "jam")
    assert a.maybe and {n: w.doc.marginal(n).tolist() for n in w.doc.net.nodes} == before
    page = w.inspector.page
    assert type(page).__name__ == "MaybePage"
    page.why.setPlainText("Both come with bad weather")
    page.why.committed.emit("Both come with bad weather")
    page.found["connected"].setChecked(True)
    pump(app)
    a = w.doc.net.link_between("rain", "jam")
    assert a.found == "connected" and a.description == "Both come with bad weather"
    w.set_setting("show_maybe", False)
    pump(app)
    assert type(w.inspector.page).__name__ != "MaybePage"        # hidden: nothing is selected any more
    w.set_setting("show_maybe", True)
    w.go_to_arc(a.key)
    pump(app)
    monkeypatch.setattr(w, "fix_arrow", lambda *a: None)
    w.inspector.page.arrows[0].click()
    pump(app)
    a = w.doc.net.arcs[a.key]
    assert not a.maybe and a.used and w.doc.net.nodes[a.key[1]].parents == [a.key[0]]
    close(w)
    assert not errors, errors[0]
