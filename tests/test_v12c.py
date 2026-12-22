"""Fixes and additions after the hands-on pass on Windows (17 December): each glitch found there has a test here."""
import os
import sys

import numpy as np
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from dwm import examples, io as IO
from dwm.core import definitions as D
from dwm.core.engine import Engine, Result
from dwm.core.layout import auto_layout, free_spot
from dwm.core.model import Network, Source
from dwm.core.sampling import SamplingRun


@pytest.fixture(scope="module")
def gui(tmp_path_factory):
    home = tmp_path_factory.mktemp("appdata")
    os.environ["APPDATA"] = str(home)
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(home))
    app = QApplication.instance() or QApplication(sys.argv[:1])
    from dwm.gui import theme
    theme.apply(app)
    return app


def pump(app, n=20, ms=0):
    for _ in range(n):
        app.processEvents()
    if ms:
        QTest.qWait(ms)
        app.processEvents()


def window(app, net=None):
    from dwm.gui.mainwindow import MainWindow
    w = MainWindow(net)
    w.resize(1400, 900)
    w.show()
    pump(app, 30, 60)
    return w


def close(w):
    w.doc.dirty = False
    w.close()


# ---------------------------------------------------------------- core

def test_ratios_are_fitted_to_the_whole_table_and_exact_tables_stay_exact():
    for key, *_ in examples.EXAMPLES:
        net = examples.by_key(key)
        for n in list(net.nodes.values()):
            if n.kind == "chance" and n.def_type == "effects" and n.effects.get("scale", "odds") == "odds":
                want = D.full_cpt(net, n).copy()
                net.set_def_type(n.id, "table")
                assert D.conversion_gap(net, n, "effects") < 1e-5
                net.set_def_type(n.id, "effects")
                assert np.abs(D.full_cpt(net, n) - want).max() < 1e-5
    rng = np.random.default_rng(4)
    net = Network("g")
    for i in range(6):
        net.add_node(f"p{i}")
    t = rng.random((2,) * 6)
    net.add_node("y", parents=[f"p{i}" for i in range(6)], cpt=np.stack([t, 1 - t], -1).reshape(-1, 2).tolist())
    y = net.nodes["y"]
    before = D.full_cpt(net, y).copy()
    gap = D.conversion_gap(net, y, "effects")
    assert 0.05 < gap < 1
    net.set_def_type("y", "effects")
    after = D.full_cpt(net, y)
    assert abs(float(np.abs(after - before).max()) - gap) < 1e-9
    # a fit to every row keeps the average of the table; reading ratios off a few rows did not
    assert abs(after[..., 0].mean() - before[..., 0].mean()) < 0.01
    assert np.abs(after - before).mean() < 0.3


def test_a_state_no_sample_showed_gets_an_error_and_an_impossible_one_does_not():
    net = Network("u")
    net.add_node("a", cpt=[1e-7, 1 - 1e-7])
    net.add_node("b", states=["x", "y", "never"], parents=["a"], cpt=[[0.5, 0.5, 0.0], [0.3, 0.7, 0.0]])
    run = SamplingRun(net, {}, rng=np.random.default_rng(1))
    run.run(4000)
    res = Result()
    run.fill(res)
    pa, sa = res.marginals["a"], res.se["a"]
    if pa[0] == 0:                                   # not drawn in 4,000 samples
        assert sa[0] == pytest.approx(1 / run.ess, rel=1e-9) and 3 * sa[0] > 1e-7
    assert res.marginals["b"][2] == 0 and res.se["b"][2] == 0


def test_a_long_arrow_goes_around_the_box_between():
    net = Network("c")
    net.add_node("C")
    net.add_node("A", parents=["C"])
    net.add_node("B", parents=["C", "A"])
    auto_layout(net)
    c, a, b = (net.nodes[i] for i in "CAB")
    assert c.x < a.x < b.x
    from dwm.gui import route as RT
    boxes = {i: (n.x - 89, n.y - 35, n.x + 89, n.y + 35) for i, n in net.nodes.items()}
    way = RT.plan(boxes, [("C", "A"), ("C", "B"), ("A", "B")])[1]
    lines = RT._segments(way.points(boxes["C"], boxes["B"]))
    assert not RT.hits(np.array([boxes["A"]]), lines).any()
    x, y = free_spot(net, c.x, c.y)
    assert all(abs(x - n.x) >= 190 or abs(y - n.y) >= 130 for n in net.nodes.values())


def test_files_for_other_programs_come_back_with_names_sections_and_places(tmp_path):
    net = examples.late_delivery()
    for ext in (".net", ".bif", ".dne", ".xml"):
        path = str(tmp_path / ("late" + ext))
        IO.save(net, path)
        back = IO.load(path)
        assert back.name == net.name
        assert set(back.submodels) == set(net.submodels)
        for i, n in net.nodes.items():
            m = back.nodes[i]
            assert (m.name, m.submodel) == (n.name, n.submodel)
            assert abs(m.x - n.x) < 0.11 and abs(m.y - n.y) < 0.11
        assert "sections" in back.import_note
        got, want = Engine(back).infer(), Engine(net).infer()
        for i in net.nodes:
            if i in want.marginals:
                assert np.allclose(got.marginals[i], want.marginals[i], atol=1e-6)
        os.remove(str(tmp_path / "late.info.json"))
        alone = IO.load(path)                        # no companion: no sections, and no box hides another
        spots = {(n.submodel, round(n.x / 40), round(n.y / 30)) for n in alone.nodes.values()}
        assert len(spots) == len(alone.nodes)


def test_a_table_that_is_off_by_rounding_is_reported_in_good_grammar():
    net = Network("v")
    net.add_node("a")
    net.nodes["a"].table = np.array([0.6, 0.39])
    assert D.validate(net, net.nodes["a"]) == ["1 column of the table does not add up to 1. Until it does, the calculation scales it."]


# ---------------------------------------------------------------- formats

def test_numbers_are_never_written_as_powers_of_ten_at_ordinary_sizes(gui):
    from dwm.gui.widgets import fmt
    assert fmt(100, 3) == "100" and fmt(80.0, 3) == "80" and fmt(25, 3) == "25" and fmt(999.6, 3) == "1000"
    assert "e" not in "".join(fmt(v, d) for v in (1, 12.5, 100, 250, 999, 1000, 123456) for d in (1, 2, 3, 4))


def test_decimals_and_digits_a_sampled_answer_has_earned(gui):
    from dwm.gui import charts as C
    assert C.pct(0.98865) == "98.9%" and C.pct(0.0005, short=True) == "<0.1%" and C.pct(0.9995) == ">99.9%"
    C.set_decimals(3)
    assert C.pct(0.98865) == "98.865%" and C.pct(0.00005, short=True) == "0.005%"
    shown = [C.pct(0.98865, se=s) for s in (0.002, 0.0002, 0.00002, 0.000002)]
    assert shown == ["99%", "98.9%", "98.87%", "98.865%"]         # one more digit per hundredfold run
    assert C.pct(0.98865, se=0) == "98.865%" and C.pct(0.5, se=None) == "50.000%"
    C.set_decimals(0)
    assert C.pct(0.069) == "7%" and C.pct(0.5, 2) == "50.00%"
    C.set_decimals(1)
    assert C.pct(float("nan")) == "–" and C.pct(0) == "0%"


# ---------------------------------------------------------------- window

def test_run_all_tests_opens_the_results(gui, monkeypatch):
    app = gui
    w = window(app, examples.by_key("test"))
    net = w.doc.net
    cond = next(n for n in net.nodes.values() if not n.parents)
    test_ = next(n for n in net.nodes.values() if n.parents)
    from dwm.core.model import Case
    from dwm.gui.panels import ScenariosPanel
    panel = w.findChildren(ScenariosPanel)[0]
    net.cases.append(Case("positive test", {test_.id: {"kind": "hard", "state": test_.states[0].name}},
                          expect=[{"node": cond.id, "state": cond.states[0].name, "value": 0.2, "tolerance": 0.0005}]))
    w.doc.commit("case", "info")
    pump(app, 10, 30)
    shown = []
    from dwm.gui import testcases
    monkeypatch.setattr(testcases.TestRunDialog, "exec", lambda self: shown.append(self) or 0, raising=False)
    import dwm.gui.panels as P
    monkeypatch.setattr(P, "run_dialog", lambda dlg, *a, **k: shown.append(dlg) or 0, raising=False)
    from PySide6.QtWidgets import QPushButton
    btn = next(b for b in panel.findChildren(QPushButton) if b.text() == "Run all tests")
    btn.click()
    pump(app, 10, 30)
    assert shown, "the button must show the results, with how far off each test is"
    close(w)


def test_six_parent_dialog_says_how_far_the_fit_is_and_keeps_typed_numbers_by_default(gui):
    app = gui
    from dwm.gui.links import ManyParentsDialog
    rng = np.random.default_rng(4)
    net = Network("g")
    for i in range(6):
        net.add_node(f"p{i}")
    t = rng.random((2,) * 6)
    net.add_node("y", parents=[f"p{i}" for i in range(6)], cpt=np.stack([t, 1 - t], -1).reshape(-1, 2).tolist())
    dlg = ManyParentsDialog(net, "y")
    assert dlg.choice() == "table"
    from PySide6.QtWidgets import QLabel
    text = " ".join(lab.text() for lab in dlg.findChildren(QLabel))
    assert "percentage points" in text and "answers will change" in text
    fresh = Network("f")
    for i in range(6):
        fresh.add_node(f"p{i}")
    fresh.add_node("y", parents=[f"p{i}" for i in range(6)])
    dlg2 = ManyParentsDialog(fresh, "y")
    assert dlg2.choice() == "effects"
    assert "fit this form exactly" in " ".join(lab.text() for lab in dlg2.findChildren(QLabel))


def test_the_message_banner_lies_over_the_canvas_and_does_not_move_it(gui):
    app = gui
    w = window(app, examples.by_key("delivery"))
    before = (w.view.geometry(), w.view.mapToScene(40, 40))
    w.say("A message that comes and goes.")
    pump(app, 10, 30)
    assert w.toast.isVisible() and w.toast.geometry().top() == w.view.geometry().top()
    assert (w.view.geometry(), w.view.mapToScene(40, 40)) == before
    w.toast.hide()
    pump(app, 10, 30)
    assert (w.view.geometry(), w.view.mapToScene(40, 40)) == before
    w.say("")
    assert not w.toast.isVisible()
    close(w)


def test_examples_are_in_the_help_menu_and_not_on_the_start_card(gui):
    app = gui
    from dwm.gui.outline import Welcome
    from PySide6.QtWidgets import QLabel, QListWidget
    w = window(app)
    card = Welcome(w, [(k, t, d) for k, t, d, _f in examples.EXAMPLES], [])
    assert not card.findChildren(QListWidget)
    assert not any("Examples" in lab.text() for lab in card.findChildren(QLabel))
    menus = {a.text().replace("&", ""): a.menu() for a in w.menuBar().actions()}
    help_titles = [a.text() for a in menus["Help"].actions()]
    assert "Examples" in help_titles
    assert "Examples" not in [a.text() for a in menus["File"].actions()]
    ex = next(a.menu() for a in menus["Help"].actions() if a.text() == "Examples")
    assert len(ex.actions()) == len(examples.EXAMPLES)
    card.deleteLater()
    close(w)


def test_parts_of_the_node_page_open_when_asked_and_stay_that_way(gui):
    app = gui
    w = window(app, examples.by_key("delivery"))
    w.go_to_node("late_delivery")
    pump(app, 20, 60)
    page = w.inspector.page
    assert page.folds["states"].is_open() and not page.folds["parents"].is_open()
    assert "Heavy traffic" in page._parents_summary()
    assert not page.change_fold.isVisible()                      # nothing observed: nothing to compare
    page.folds["parents"].button.click()
    w.doc.set_evidence("heavy_traffic", "hard", "yes")
    pump(app, 20, 60)
    w.go_to_node("complaint")
    pump(app, 20, 60)
    page = w.inspector.page
    assert page.folds["parents"].is_open()                       # remembered from the other node
    assert page.change_fold.isVisible() and page._change_summary().startswith("yes ")
    page.change_fold.button.click()
    pump(app, 5, 20)
    assert "before" in page.change_text.text() and "points" in page.change_text.text()
    rows = page._change_rows()
    base, now = w.doc.baseline("complaint"), w.doc.marginal("complaint")
    assert rows[0][1] == pytest.approx(float(base[0])) and rows[0][2] == pytest.approx(float(now[0]))
    close(w)


def test_look_choices_change_colors_and_decimals_and_are_kept(gui):
    app = gui
    from dwm.gui import charts as C, theme as T
    from dwm.gui.document import settings
    w = window(app, examples.by_key("delivery"))
    w.set_look("look_accent", "teal")
    w.set_look("look_canvas", "paper")
    w.set_look("decimals", 3)
    pump(app, 10, 30)
    assert T.ACCENT == T.ACCENTS["teal"][1] and T.BAR == T.ACCENTS["teal"][4] and T.CANVAS == T.CANVASES["paper"][1]
    assert C.DECIMALS == 3 and settings().value("look_accent") == "teal" and int(settings().value("decimals")) == 3
    assert w.grab().width() > 0
    labels = [label for label, _a in w.commands()]
    assert any(l.startswith("Look: Accent color") for l in labels) and any("Decimals" in l for l in labels)
    w.set_look("look_accent", "blue")
    w.set_look("look_canvas", "default")
    w.set_look("decimals", 1)
    assert T.ACCENT == "#2B66D9" and C.DECIMALS == 1
    close(w)


def test_typing_a_bare_number_above_one_says_how_it_was_read(gui):
    app = gui
    from dwm.gui.tables import CptView
    w = window(app, examples.by_key("test"))
    root = next(n for n in w.doc.net.nodes.values() if not n.parents and n.def_type == "table")
    w.go_to_node(root.id)
    pump(app, 20, 60)
    page = w.inspector.page
    page.number.picker.deselect()                                # no paper: the other ways of giving numbers are there
    page.number.other.set_open(True)
    pump(app, 5, 20)
    view = next(v for v in w.inspector.findChildren(CptView) if v.isVisible())
    model = view.model()
    col = next(c for c in range(model.columnCount()) if model.is_value_col(c))
    index = model.index(0, col)
    delegate = view.itemDelegate()
    from PySide6.QtWidgets import QLineEdit
    ed = QLineEdit()
    ed.setText("abc")
    delegate.setModelData(ed, model, index)
    assert "not a number" in w.toast.text() and w.toast.isVisible()
    ed.setText("0.25")
    delegate.setModelData(ed, model, index)
    assert not w.toast.isVisible()                               # the refusal is gone with the good entry
    ed.setText("1.5")
    delegate.setModelData(ed, model, index)
    assert "read as 1.5%" in w.toast.text()
    assert float(root.table.reshape(-1)[0]) == pytest.approx(0.015)
    close(w)


def test_search_puts_whole_word_matches_first_and_says_section(gui):
    app = gui
    w = window(app, examples.by_key("delivery"))
    pal = w.palette
    pal._search("export r script")
    first = pal.list.item(0).text()
    assert "R script" in first, first
    pal._search("road")
    texts = [pal.list.item(i).text() for i in range(pal.list.count())]
    assert any("section" in t for t in texts) and not any("submodel" in t for t in texts)
    close(w)


def test_one_paper_in_two_places_keeps_its_own_facts_in_step(gui):
    from dwm.gui.infotabs import same_paper_elsewhere
    net = Network("s")
    net.add_node("a")
    net.add_node("b", parents=["a"])
    one = Source(citation="Example entry (not a real study)", doi="10.0000/example", setting="", value="2.0")
    two = Source(citation="Example entry (not a real study)", doi="10.0000/example", setting="", value="3.1")
    other = Source(citation="Another example entry (not a real study)", doi="10.0000/other", setting="Registry")
    net.nodes["a"].sources.append(one)
    net.arcs[("a", "b")].sources += [two, other]
    before = one.to_dict()
    one.setting, one.year, one.value = "General population", "2020", "2.5"
    assert same_paper_elsewhere(net, before, one) == 1
    assert (two.setting, two.year, two.value) == ("General population", "2020", "3.1")     # its own number stays
    assert other.setting == "Registry" and other.year == ""


def test_targets_recalculate_and_uncalculated_nodes_show_a_dash(gui):
    app = gui
    from dwm.gui import charts as C
    w = window(app, examples.by_key("delivery"))
    net = w.doc.net
    net.settings["scope"] = "targets"
    for n in net.nodes.values():
        n.target = False
    net.nodes["heavy_traffic"].target = True
    w.doc.commit("scope", "structure")
    pump(app, 30, 120)
    outside = next(i for i in net.nodes if w.doc.marginal(i) is None or np.isnan(w.doc.marginal(i)[0]))
    w.go_to_node(outside)
    pump(app, 20, 60)
    w.toggle_flag("target")
    pump(app, 30, 120)
    m = w.doc.marginal(outside)
    assert m is not None and not np.isnan(m[0])                  # marking it a target calculates it at once
    assert C.pct(float("nan")) == "–"
    close(w)


def test_file_dialogs_start_in_a_real_folder(gui, tmp_path):
    from dwm.gui.document import settings
    from dwm.gui.mainwindow import start_folder
    st = settings()
    st.remove("last_dir")
    st.remove("export_dir")
    assert os.path.isdir(start_folder("last_dir"))
    st.setValue("export_dir", str(tmp_path))
    assert start_folder("last_dir") == str(tmp_path) == start_folder("export_dir")
    st.setValue("last_dir", str(tmp_path / "gone"))
    assert start_folder("last_dir") == str(tmp_path)
    st.remove("last_dir")
    st.remove("export_dir")


# ---------------------------------------------------------------- second hands-on pass on Windows (17 December)

def test_reference_arrows_and_state_names_come_back_from_other_programs_files(tmp_path):
    net = examples.sample_web()
    refs = [k for k, a in net.arcs.items() if not a.used]
    assert refs, "the health example has an arrow kept for reference only"
    count = lambda n: sum(len(a.sources) for a in n.arcs.values()) + sum(len(x.sources) for x in n.nodes.values())
    for ext in (".net", ".bif", ".dne", ".xdsl"):
        p = str(tmp_path / ("h" + ext))
        IO.save(net, p)
        back = IO.load(p)
        assert set(back.arcs) == set(net.arcs), ext
        assert [k for k, a in back.arcs.items() if not a.used] == refs, ext
        assert count(back) == count(net), ext
        for i, n in net.nodes.items():
            assert [s.label or s.name for s in back.nodes[i].states] == [s.label or s.name for s in n.states], (ext, i)
            assert [s.name for s in back.nodes[i].states] == [s.name for s in n.states], (ext, i)
        from dwm.core.engine import Engine as _E
        a, b = _E(net).infer(), _E(back).infer()
        for i in net.nodes:
            if a.marginals.get(i) is not None:
                assert np.allclose(a.marginals[i], b.marginals[i], atol=1e-6), (ext, i)
        assert "arrows for reference" in back.import_note


def test_right_button_selects_what_is_under_it_before_the_menu(gui):
    from PySide6.QtCore import Qt
    w = window(gui, examples.late_delivery())
    try:
        nid = next(iter(w.doc.net.nodes))
        other = [i for i in w.doc.net.nodes if i != nid and w.doc.net.nodes[i].submodel == w.doc.net.nodes[nid].submodel]
        w.enter_submodel(w.doc.net.nodes[nid].submodel)
        pump(gui)
        w.scene.ctx.items[other[0]].setSelected(True)
        it = w.scene.ctx.items[nid]
        pos = w.view.mapFromScene(it.sceneBoundingRect().center())
        QTest.mousePress(w.view.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos)
        pump(gui)
        assert w.scene.selected()[0] == [nid]
        assert w.inspector.sel[0] == (nid,)
        QTest.mouseRelease(w.view.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos)
    finally:
        w.doc.dirty = False
        w.close()


def test_space_does_not_stay_held_and_the_name_box_closes_with_the_selection(gui):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFocusEvent
    from PySide6.QtCore import QEvent
    w = window(gui, examples.screening_test())
    try:
        w.view.setFocus()
        QTest.keyPress(w.view, Qt.Key.Key_Space)
        assert w.view._space
        w.view.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut))
        assert not w.view._space
        a, b = list(w.doc.net.nodes)[:2]
        w.scene.clearSelection()
        w.scene.ctx.items[a].setSelected(True)
        w.rename_inline(a)
        pump(gui)
        assert w._rename_edit is not None
        w.scene.clearSelection()
        w.scene.ctx.items[b].setSelected(True)
        pump(gui)
        assert w._rename_edit is None and not w.scene.ctx.renaming
        w.rename_inline(b)
        pump(gui)
        w.key_action("escape")
        pump(gui)
        assert w._rename_edit is None
        assert w.scene.selected()[0] == [b]          # Escape closed the name box first, the selection stays
        w.rename_inline(b)
        pump(gui)
        w._pressed_on_canvas("")
        assert w._rename_edit is None
    finally:
        w.doc.dirty = False
        w.close()


def test_undo_back_to_the_saved_state_leaves_nothing_to_save(gui, tmp_path):
    w = window(gui, examples.screening_test())
    try:
        p = str(tmp_path / "t.dwm")
        IO.save(w.doc.net, p)
        w.doc.path = p
        w.doc.mark_saved()
        nid = next(iter(w.doc.net.nodes))
        w.doc.rename_node(nid, "Another name")
        assert w.doc.dirty
        w.doc.undo()
        assert not w.doc.dirty
        w.doc.redo()
        assert w.doc.dirty
        w.doc.undo()
        w.doc.rename_node(nid, "A third name")      # the saved state is still one undo away
        w.doc.undo()
        assert not w.doc.dirty
        w.doc.rename_node(nid, "X")
        w.doc.mark_saved()
        w.doc.undo()
        assert w.doc.dirty
        w.doc.rename_node(nid, "Y")                 # the saved state is now off the list
        w.doc.undo()
        assert w.doc.dirty
        # a file that was just opened: its snapshot may be completed in the background, it is still the saved state
        from dwm.gui.mainwindow import MainWindow
        w2 = MainWindow(IO.load(p), p)
        w2.show()
        pump(gui, 30, 200)
        n2 = next(iter(w2.doc.net.nodes))
        w2.doc.rename_node(n2, "Other")
        pump(gui, 10, 200)
        assert w2.doc.dirty
        w2.doc.undo()
        assert not w2.doc.dirty
        w2.close()
    finally:
        w.doc.dirty = False
        w.close()


def test_axis_ticks_small_numbers_and_one_point_read_well(gui):
    from dwm.gui import charts as CH
    CH.set_decimals(3)
    try:
        assert CH.tick_pct(1.0) == "100%" and CH.tick_pct(0.025) == "2.5%" and CH.tick_pct(0) == "0%"
    finally:
        CH.set_decimals(1)
    assert CH.plain(2.4e-05) == "0.000024" and "e" not in CH.plain(7.1e-07)
    assert CH.points(1.0) == "1 point" and CH.points(2.5) == "2.5 points"
    w = window(gui)
    try:
        w.doc.net.add_node("a", "A", states=["yes", "no"], cpt=[0.5, 0.5])
        w.doc.commit("Add", "structure")
        pump(gui)
        assert w.count_label.text().startswith("1 node ·")
    finally:
        w.doc.dirty = False
        w.close()


def test_a_narrow_window_keeps_every_toolbar_button_and_hides_the_overview_map(gui):
    from PySide6.QtCore import Qt
    w = window(gui, examples.sample_web())
    try:
        assert w._roomy and w._search_button.minimumWidth() == 190
        w.resize(900, 700)
        pump(gui, 30, 60)
        assert not w._roomy
        assert all(b.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly for b in w._worded)
        assert w._search_button.minimumWidth() == 0
        if w.view.viewport().width() < 2.5 * w.minimap.width():
            assert not w.minimap.isVisibleTo(w.view)
        w.resize(1400, 900)
        pump(gui, 30, 60)
        assert w._roomy and all(b.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon for b in w._worded)
        assert any(c[0] == "Run all tests" or getattr(c, "name", "") == "Run all tests" or "Run all tests" in str(c)
                   for c in w.commands())
    finally:
        w.doc.dirty = False
        w.close()


def test_a_look_change_rebuilds_the_node_page_and_table_bars_follow_the_accent(gui):
    from dwm.gui import theme as T
    w = window(gui, examples.screening_test())
    try:
        nid = list(w.doc.net.nodes)[-1]
        w.scene.ctx.items[nid].setSelected(True)
        pump(gui)
        before = w.inspector.page
        w.set_look("look_accent", "teal")
        pump(gui)
        assert w.inspector.page is not before and w.inspector.sel[0] == (nid,)
        assert T.BAR == T.ACCENTS["teal"][4]
    finally:
        w.set_look("look_accent", "blue")
        w.doc.dirty = False
        w.close()


def test_a_right_click_gets_its_menu_even_when_no_menu_request_arrives(gui):
    from PySide6.QtCore import Qt
    w = window(gui, examples.screening_test())
    try:
        got = []
        w.scene.node_menu.disconnect()
        w.scene.node_menu.connect(lambda nid, pos: got.append(nid))
        ids = list(w.doc.net.nodes)
        for nid in ids + ids[:1]:
            it = w.scene.ctx.items[nid]
            pos = w.view.mapFromScene(it.sceneBoundingRect().center())
            # press and release only, as on a system where the menu request went missing
            QTest.mousePress(w.view.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos)
            QTest.mouseRelease(w.view.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos)
            pump(gui, 10, 30)
            assert w.scene.selected()[0] == [nid]
        assert got == ids + ids[:1]
        # with the request arriving as well (before or after the release) there is still one menu per click
        from PySide6.QtGui import QContextMenuEvent
        got.clear()
        it = w.scene.ctx.items[ids[1]]
        pos = w.view.mapFromScene(it.sceneBoundingRect().center())
        QTest.mousePress(w.view.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos)
        QApplication.sendEvent(w.view.viewport(), QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, w.view.viewport().mapToGlobal(pos)))
        QTest.mouseRelease(w.view.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos)
        pump(gui, 10, 30)
        QTest.mousePress(w.view.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos)
        QTest.mouseRelease(w.view.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos)
        QApplication.sendEvent(w.view.viewport(), QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, w.view.viewport().mapToGlobal(pos)))
        pump(gui, 10, 30)
        assert got == [ids[1], ids[1]]
        w.scene.clearSelection()
        pump(gui)
        assert w.outline.tree.currentItem() is None
    finally:
        w.doc.dirty = False
        w.close()


def test_nothing_flashes_up_as_a_window_of_its_own_and_a_lost_release_ends_the_drag(gui):
    """On Windows a part that is shown before it sits in its page is a window for an instant; the program loses
    the focus for that instant and a menu that has just opened closes again."""
    from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QMenu, QWidget
    from dwm.gui.mainwindow import MainWindow
    strays = []

    class Watch(QObject):
        def eventFilter(self, o, e):
            if (isinstance(o, QWidget) and e.type() == QEvent.Type.Show and o.isWindow()
                    and not isinstance(o, (QDialog, QMenu, MainWindow))):
                strays.append(type(o).__name__)
            return False

    watch = Watch()
    gui.installEventFilter(watch)
    try:
        for key in ("sample", "delivery", "decision"):
            w = window(gui, examples.by_key(key))
            strays.clear()
            for nid in list(w.doc.net.nodes):
                w.go_to_node(nid)
                pump(gui, 4)
                tabs = getattr(w.inspector.page, "tabs", None)
                for i in range(tabs.count() if tabs is not None else 0):
                    tabs.setCurrentIndex(i)
                    pump(gui, 2)
            for k in list(w.doc.net.arcs):
                w.scene.clearSelection()
                for it in w.scene.items():
                    if getattr(it, "arc", None) is not None and it.arc.key == k:
                        it.setSelected(True)
                        break
                pump(gui, 4)
            w.scene.clearSelection()
            pump(gui, 4, 50)
            assert not strays, f"{key}: shown as windows of their own: {sorted(set(strays))}"
            if key == "sample":
                # a drag of the background whose release never reaches the canvas ends with the next plain move
                vp = w.view.viewport()
                spot = next(QPoint(x, y) for x in range(10, vp.width(), 25) for y in range(10, vp.height(), 25)
                            if not w.view.items(QPoint(x, y)))
                QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
                assert w.view._pan is not None
                h = w.view.horizontalScrollBar().value()
                move = QMouseEvent(QEvent.Type.MouseMove, QPointF(spot + QPoint(60, 40)), QPointF(vp.mapToGlobal(spot + QPoint(60, 40))),
                                   Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
                QApplication.sendEvent(vp, move)
                assert w.view._pan is None and w.view.horizontalScrollBar().value() == h
            w.doc.dirty = False
            w.close()
    finally:
        gui.removeEventFilter(watch)
