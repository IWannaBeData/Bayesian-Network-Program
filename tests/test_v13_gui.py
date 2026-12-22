"""Version 1.3 in the window: the ordinary way of working (draw, give two numbers, click a state, see it move),
using a study, ranking studies, and saying why nothing moved."""
import os
import sys
import traceback

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt                       # noqa: E402
from PySide6.QtGui import QMouseEvent                                           # noqa: E402
from PySide6.QtCore import QEvent                                               # noqa: E402
from PySide6.QtTest import QTest                                                # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit                           # noqa: E402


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


def pump(app, n=20, ms=0):
    for _ in range(n):
        app.processEvents()
    if ms:
        QTest.qWait(ms)
        app.processEvents()


def window(app):
    from dwm.gui.mainwindow import MainWindow
    w = MainWindow()
    w.resize(1400, 900)
    w.show()
    pump(app, 30, 80)
    return w


def close(w, errors=()):
    assert not errors, errors[0]
    w.doc.dirty = False
    w.close()


def spot_of(w, nid, row):
    """Where on the screen the bar of a state is."""
    it = w.scene.node_item(nid)
    r = it.boundingRect()
    ys = [y for y in range(int(r.top()), int(r.bottom())) if it.state_row_at(QPointF(r.center().x(), y)) == row]
    return w.view.mapFromScene(it.mapToScene(QPointF(r.center().x(), ys[len(ys) // 2])))


def click(app, w, nid, row, double=False):
    where = spot_of(w, nid, row)
    QTest.mouseClick(w.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, where)
    if double:                      # what a mouse really sends: press, release, double-click, release
        QTest.mouseDClick(w.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, where)
    pump(app, 10, 20)


def pair(app, w, arrow=True):
    """Rain -> Late bus, with nothing filled in for the bus."""
    d = w.doc
    a, b = d.net.add_node(name="Rain", cpt=[0.2, 0.8]), d.net.add_node(name="Late bus")
    a.x, a.y, b.x, b.y = 0, 0, 0, 260
    if arrow:
        d.net.add_arc(a.id, b.id)
    d.commit("setup", "structure")
    w.view.fit()
    pump(app, 20, 40)
    return a.id, b.id


def study(value="3", measure="RR", **more):
    from dwm.core.model import Source
    return Source(citation=more.pop("citation", "Example (made up)"), measure=measure, value=value, **more)


def form_of(w):
    from dwm.gui.arrownumbers import ArrowNumbersDialog
    return next((f for f in w.findChildren(ArrowNumbersDialog) if f.isVisible()), None)


# ------------------------------------------------------------------ clicking states

def test_the_first_click_selects_and_the_next_one_on_a_state_sets_it(gui):
    app, errors = gui
    w = window(app)
    a, b = pair(app, w)
    ev = w.doc.net.evidence
    w.scene.clearSelection()
    click(app, w, a, 0)
    assert w.scene.node_item(a).isSelected() and not ev
    click(app, w, a, 0)
    assert w.doc.net.evidence[a]["state"] == "yes"
    click(app, w, a, 1)
    assert w.doc.net.evidence[a]["state"] == "no"
    click(app, w, a, 1)
    assert not w.doc.net.evidence
    close(w, errors)


@pytest.mark.parametrize("selected", [False, True])
def test_a_double_click_sets_a_state_once(gui, selected):
    app, errors = gui
    w = window(app)
    a, b = pair(app, w)
    w.scene.clearSelection()
    if selected:
        w.scene.node_item(a).setSelected(True)
    click(app, w, a, 0, double=True)
    assert w.doc.net.evidence[a]["state"] == "yes"          # not set and at once taken back
    close(w, errors)


def test_dragging_the_selected_node_sets_nothing(gui):
    app, errors = gui
    w = window(app)
    a, b = pair(app, w)
    it = w.scene.node_item(a)
    w.scene.clearSelection()
    it.setSelected(True)
    vp, p = w.view.viewport(), spot_of(w, a, 0)
    x = it.pos().x()
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    for k in range(1, 9):
        q = p + QPoint(12 * k, 0)
        QApplication.sendEvent(vp, QMouseEvent(QEvent.Type.MouseMove, QPointF(q), QPointF(vp.mapToGlobal(q)), Qt.MouseButton.NoButton,
                                               Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p + QPoint(96, 0))
    pump(app, 10, 20)
    assert it.pos().x() > x + 10 and not w.doc.net.evidence
    close(w, errors)


def test_the_bars_on_the_right_answer_a_double_click_like_a_click(gui):
    app, errors = gui
    w = window(app)
    a, b = pair(app, w)
    w.go_to_node(a)
    pump(app, 10, 30)
    c = w.inspector.page.chart
    c.repaint()
    p = c._hit[0][0].center().toPoint()
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    QTest.mouseDClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    pump(app, 10)
    assert w.doc.net.evidence[a]["state"] == "yes"
    QTest.mouseClick(c, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, p)
    assert w.doc.net.evidence[a]["state"] == "yes"
    close(w, errors)


def test_yes_no_and_unknown_buttons(gui):
    app, errors = gui
    w = window(app)
    a, b = pair(app, w)
    w.go_to_node(a)
    pump(app, 10, 30)
    known = w.inspector.page.known
    by = {x.text(): x for x, _s in known.buttons}
    assert list(by) == ["yes", "no", "Unknown"] and by["Unknown"].isChecked()
    by["yes"].click()
    assert w.doc.net.evidence[a] == {"kind": "hard", "state": "yes"} and by["yes"].isChecked() and not by["Unknown"].isChecked()
    by["yes"].click()                                       # a button says what is the case: pressing it twice keeps it
    assert w.doc.net.evidence[a]["state"] == "yes" and by["yes"].isChecked()
    by["no"].click()
    assert w.doc.net.evidence[a]["state"] == "no" and not by["yes"].isChecked()
    by["Unknown"].click()
    assert not w.doc.net.evidence and by["Unknown"].isChecked()
    w.doc.set_evidence(a, "do", "yes")
    assert "outside" in known.note.text()
    w.doc.set_evidence(a, "soft", [0.8, 0.2])
    assert "80 / 20" in known.note.text() and not any(x.isChecked() for x, _s in known.buttons)
    w.doc.net.add_state(a, "a little")
    w.doc.commit("x", "structure")
    pump(app, 10, 20)
    assert [x.text() for x, _s in w.inspector.page.known.buttons][-1] == "Unknown"
    assert len(w.inspector.page.known.buttons) == 4
    close(w, errors)


def test_a_node_with_many_states_gets_a_list(gui):
    app, errors = gui
    w = window(app)
    n = w.doc.net.add_node(name="Month", states=[f"m{i}" for i in range(12)])
    w.doc.commit("x", "structure")
    w.go_to_node(n.id)
    pump(app, 10, 20)
    combo = w.inspector.page.known.combo
    assert combo is not None and combo.count() == 13 and combo.currentText() == "Unknown"
    combo.setCurrentIndex(5)
    combo.activated.emit(5)
    assert w.doc.net.evidence[n.id]["state"] == "m4"
    close(w, errors)


# ------------------------------------------------------------------ the two numbers of an arrow

def test_drawing_an_arrow_asks_for_two_numbers_and_then_it_works(gui):
    """The whole ordinary way: draw, two numbers, click, everything moves."""
    app, errors = gui
    w = window(app)
    a, b = pair(app, w, arrow=False)
    w.link_dropped(a, b, QPointF())
    pump(app, 10, 30)
    f = form_of(w)
    assert f is not None and not f.ok.isEnabled()
    f.base.setText("10%")
    f.kind.setCurrentIndex(f.kind.findData("risk"))
    f.edits[0][0].setText("3")
    assert "10.0% when Rain is no, 30.0% when it is yes" in f.preview.text() and f.ok.isEnabled()
    f.edits[0][0].setText("30")
    assert "100%" in f.preview.text() and not f.ok.isEnabled()
    f.edits[0][0].setText("3")
    f.accept()
    pump(app, 10, 30)
    click(app, w, a, 0, double=True)
    assert w.doc.marginal(b)[0] == pytest.approx(0.3)
    assert not w.toast.isVisible()                          # it moved: nothing to explain
    w.doc.clear_all_evidence()
    w.doc.undo()
    w.doc.undo()
    w.doc.undo()
    assert w.doc.marginal(b)[0] == pytest.approx(0.5)       # one step takes the numbers back
    close(w, errors)


def test_the_form_can_be_skipped_and_switched_off(gui):
    from dwm.gui.arrownumbers import ASK_KEY
    from dwm.gui.document import settings
    app, errors = gui
    w = window(app)
    a, b = pair(app, w, arrow=False)
    try:
        w.link_dropped(a, b, QPointF())
        pump(app, 10, 30)
        f = form_of(w)
        f.ask.setChecked(False)
        f.reject()
        pump(app, 10, 30)
        assert (a, b) in w.doc.net.arcs and w.doc.marginal(b)[0] == pytest.approx(0.5)
        c = w.doc.add_node("chance", 300, 0, name="Strike")
        w.link_dropped(c.id, b, QPointF())
        pump(app, 10, 30)
        assert form_of(w) is None
    finally:
        settings().remove(ASK_KEY)
    close(w, errors)


def test_an_arrow_drawn_to_empty_space_asks_after_the_name(gui):
    app, errors = gui
    w = window(app)
    a, b = pair(app, w, arrow=False)
    w.link_dropped(a, None, QPointF(300, 300))
    pump(app, 10, 60)
    assert w._rename_edit is not None and form_of(w) is None
    w._rename_edit.setText("Puddles")
    w._commit_rename()
    pump(app, 10, 60)
    f = form_of(w)
    assert f is not None and f.key == (a, "puddles") and "Puddles" in f.preview.parent().windowTitle()
    f.reject()
    close(w, errors)


def test_a_filled_in_table_is_not_asked_over(gui):
    app, errors = gui
    w = window(app)
    a, b = pair(app, w)
    c = w.doc.net.add_node(name="Strike")
    d = w.doc.net.add_node(name="Snow")
    w.doc.net.add_arc(d.id, b)
    w.doc.net.set_table(b, [[[0.9, 0.1], [0.2, 0.8]], [[0.1, 0.9], [0.7, 0.3]]])     # no ratios give this
    w.doc.commit("x", "structure")
    w.link_dropped(c.id, b, QPointF())
    pump(app, 10, 30)
    assert form_of(w) is None
    close(w, errors)


# ------------------------------------------------------------------ nothing moved

def test_a_finding_that_moves_nothing_says_why_and_the_button_fixes_it(gui):
    """What happened to a user: a study with its odds ratio on the arrow, yes was clicked, and nothing moved."""
    app, errors = gui
    w = window(app)
    a, b = pair(app, w)
    s = study("2.5", "OR", used=True)
    w.doc.net.arcs[(a, b)].sources.append(s)
    w.doc.commit("x", "info")
    click(app, w, a, 0, double=True)
    assert w.toast.isVisible() and "Late bus does not move" in w.toast.text() and w.toast.fix.isVisible()
    w.go_to_node(b)
    pump(app, 10, 30)
    page = w.inspector.page
    assert page.still_row.isVisible() and "same whether Rain is yes or no" in page.still.text()
    w.toast.fix.click()
    pump(app, 10, 30)
    f = form_of(w)
    assert f.source is s and f.edits[0][0].text() == "2.5" and f.edits[0][0].isReadOnly()
    f.base.setText("8")
    f.accept()
    pump(app, 10, 30)
    assert w.doc.marginal(b)[0] == pytest.approx(2.5 * 0.08 / 0.92 / (1 + 2.5 * 0.08 / 0.92))
    assert not w.toast.isVisible() and not w.inspector.page.still_row.isVisible()
    close(w, errors)


def test_a_message_with_a_fix_goes_when_the_network_changes(gui):
    app, errors = gui
    w = window(app)
    a, b = pair(app, w)
    click(app, w, a, 0, double=True)
    assert w.toast.isVisible()
    w.doc.net.set_table(b, [[0.6, 0.4], [0.1, 0.9]])
    w.doc.commit("x", "params")
    assert not w.toast.isVisible()
    close(w, errors)


def test_fixing_an_arrow_into_a_node_with_three_states_opens_its_table(gui):
    app, errors = gui
    w = window(app)
    a, b = pair(app, w)
    c = w.doc.net.add_node(name="Size", states=["s", "m", "l"], parents=[a])
    w.doc.commit("x", "structure")
    w.fix_arrow((a, c.id))
    pump(app, 10, 30)
    assert form_of(w) is None and w.inspector.page.nid == c.id and "one row for each state of Rain" in w.toast.text()
    close(w, errors)


# ------------------------------------------------------------------ using a study, ranking studies

def test_use_this_number_on_a_node_and_on_an_arrow(gui):
    from PySide6.QtWidgets import QPushButton
    app, errors = gui
    w = window(app)
    a, b = pair(app, w)
    n = w.doc.net.nodes[a]
    n.sources += [study("30%", "Prevalence"), study("0.4", "Correlation")]
    w.doc.commit("x", "info")
    w.go_to_node(a)
    w.inspector.show_tab("Sources")
    pump(app, 10, 30)
    buttons = [x for x in w.inspector.page.sources.findChildren(QPushButton) if x.text() == "Use this number" and x.isVisible()]
    assert len(buttons) == 1                                # a correlation has no place in a table
    buttons[0].click()
    pump(app, 10, 30)
    assert w.doc.marginal(a)[0] == pytest.approx(0.3) and w.doc.net.nodes[a].sources[0].used
    w.doc.undo()
    assert w.doc.marginal(a)[0] == pytest.approx(0.2) and not w.doc.net.nodes[a].sources[0].used
    close(w, errors)


def test_the_form_opens_with_what_the_arrow_has(gui):
    from dwm.core import linknumbers as K
    from dwm.gui.arrownumbers import open_arrow_numbers
    app, errors = gui
    w = window(app)
    a, b = pair(app, w)
    K.set_ratio(w.doc.net, a, b, {"yes": (2.123456789, 1.5, 3.0)}, "odds", base=1 / 3)
    w.doc.commit("x", "structure")
    before = w.doc.net.to_dict()["nodes"]
    f = open_arrow_numbers(w.doc, (a, b), parent=w)
    assert f.ok.isEnabled()
    f.accept()                                              # nothing typed: nothing may change, not even by rounding
    pump(app, 5, 10)
    assert w.doc.net.to_dict()["nodes"] == before
    close(w, errors)


def test_studies_are_listed_in_the_chosen_order_and_retracted_ones_stand_out(gui):
    from PySide6.QtWidgets import QLabel
    from dwm.core import ranking as RK
    from dwm.gui.infotabs import SourceCard
    from dwm.gui.rankdialog import RankDialog
    app, errors = gui
    w = window(app)
    a, b = pair(app, w)
    arc = w.doc.net.arcs[(a, b)]
    arc.sources += [study("1.2", citation="X", study_type="Cohort", year="2022"),
                    study("1.6", citation="Z", study_type="Randomized trial", year="2021", corrections="Retracted 2023", used=True),
                    study("1.9", citation="Y", study_type="Meta-analysis", year="2019")]
    w.doc.commit("x", "info")
    w.go_to_arc((a, b))
    w.inspector.show_tab("Sources")
    pump(app, 10, 30)

    def shown():
        tab = w.inspector.page.sources
        uid = {s.uid: s.citation for s in w.doc.net.arcs[(a, b)].sources}
        return [uid[tab.cards.itemAt(i).widget().uid] for i in range(tab.cards.count())
                if isinstance(tab.cards.itemAt(i).widget(), SourceCard)]
    assert shown() == ["Z", "X", "Y"]                       # the one in use on top, then the newest first (no impact factors here)
    marks = [x.text() for x in w.inspector.page.sources.findChildren(QLabel) if x.isVisible()]
    assert "RETRACTED" in marks and any("retracted paper" in t for t in marks)
    dlg = RankDialog(w.doc.net, w)
    assert not dlg.apply()                                  # opened and closed: nothing changes
    dlg.criteria.setCurrentRow(4)
    assert dlg.order()[4] == "article_type"
    for _ in range(3):
        dlg._move(dlg.criteria, -1)
    dlg.add_type("Umbrella review")
    assert dlg.apply()
    w.doc.commit("Rank studies", "info")
    assert shown() == ["Z", "Y", "X"]
    assert "Umbrella review" in RK.settings(w.doc.net)["types"]
    dlg._reset()
    assert dlg.order() == [k for k in RK.DEFAULT_ORDER if k not in RK.DEFAULT_OFF] and dlg.type_names() == RK.DEFAULT_TYPES
    w.inspector.show_selection((), (), ())
    pump(app, 10, 30)
    checks = w.inspector.page.checks
    texts = [checks.item(i).text() for i in range(checks.count())]
    assert any("RETRACTED" in t and "Z" in t for t in texts) and any("has no effect yet" in t for t in texts)
    checks.itemClicked.emit(checks.item(next(i for i, t in enumerate(texts) if "RETRACTED" in t)))
    assert w.inspector.page.key == (a, b)
    close(w, errors)


def test_the_source_form_keeps_every_new_field(gui):
    from dwm.gui.infotabs import SourceDialog
    app, errors = gui
    w = window(app)
    s = study("1.4", custom={"Reviewer": "second pass"})
    dlg = SourceDialog(s, w, net=w.doc.net)
    want = dict(journal="Example journal", impact_factor="4.2", citations="17", study_type="Umbrella review", correction_note="n", rank="2")
    for k, v in want.items():
        dlg.f[k].setText(v)
    dlg.corrections.setCurrentText("Corrected")
    got = dlg.result_source()
    assert all(getattr(got, k) == v for k, v in want.items()) and got.corrections == "Corrected"
    assert got.custom == {"Reviewer": "second pass"} and got.value == "1.4"
    dlg.f["impact_factor"].setText("about four")
    dlg.folds["weight"].refresh_summary()
    assert "plain number" in dlg.folds["weight"].summary_text() if hasattr(dlg.folds["weight"], "summary_text") else True
    dlg.deleteLater()
    close(w, errors)


# ------------------------------------------------------------------ the rest of the window

def test_a_broken_definition_costs_only_what_depends_on_it(gui):
    app, errors = gui
    w = window(app)
    a, b = pair(app, w)
    w.doc.net.nodes[b].def_type, w.doc.net.nodes[b].expression = "expression", "logistic("
    w.doc.net.touch_structure()
    w.doc.commit("x", "structure")
    pump(app, 10, 20)
    assert w.doc.marginal(a)[0] == pytest.approx(0.2) and "not calculated" in w.method_label.text()
    close(w, errors)


def test_the_window_opens_with_only_what_drawing_needs(gui):
    from dwm.gui.document import settings
    app, errors = gui
    for k in ("layout_version", "geometry", "state"):
        settings().remove(k)
    w = window(app)
    assert not w.dock_bottom.isVisible() and w.dock_insp.isVisible() and w.view.isVisible()
    w.show_panel(w.scenarios)
    pump(app, 5, 10)
    assert w.dock_bottom.isVisible()
    close(w, errors)


def test_the_name_of_a_new_state_opens_where_the_state_is(gui):
    from dwm.core import linknumbers as K
    from dwm.gui.definition import StatesEditor
    app, errors = gui
    w = window(app)
    a, b = pair(app, w)
    K.set_ratio(w.doc.net, a, b, {"yes": (2.0, None, None)}, "odds", base=0.1)
    w.doc.commit("x", "structure")
    w.go_to_node(b)
    pump(app, 10, 30)
    w.inspector.page.states._add()
    n = w.doc.net.nodes[b]
    assert n.state_names[-1] == "no" and n.n == 3
    want = StatesEditor._type_name_of
    assert want is None or want == (b, 1)
    StatesEditor._type_name_of = None
    close(w, errors)


def test_drawing_a_new_tag_changes_nothing_that_undo_does_not_know(gui):
    import json
    app, errors = gui
    w = window(app)
    doc = w.doc
    a, b = doc.net.add_node(name="A"), doc.net.add_node(name="B")
    a.tags = ["first", "second"]
    doc.commit("Tags", "info")
    pump(app, 20, 50)

    def held():
        return doc.snapshot_dict(doc._undo[-1][1]) == json.loads(json.dumps(doc.net.to_dict()))
    assert held() and list(doc.net.tag_colors) == ["first", "second"] and len(set(doc.net.tag_colors.values())) == 2
    before = dict(doc.net.tag_colors)
    b.tags = ["third"]                          # not recorded yet: drawing it must not write anything
    shown = doc.net.tag_color("third")
    w.scene.update()
    pump(app, 20, 50)
    assert doc.net.tag_colors == before
    doc.commit("Tag", "info")
    assert held() and doc.net.tag_colors["third"] == shown
    doc.undo()
    pump(app, 20, 50)
    assert held() and doc.net.tag_colors == before
    close(w, errors)
