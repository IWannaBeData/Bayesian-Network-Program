"""Medical mode (nodes sorted like a visit note), grouping by type, and side panels that make room."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from tests.standins import strict
from PySide6.QtWidgets import QApplication

from dwm import io as IO
from dwm.io.tabular import xlsx_first_row
from dwm.core import layout as LY
from dwm.core import medical as MD
from dwm.core.model import Network, Source, slugify as slug


@pytest.fixture(scope="module")
def app():
    from dwm.gui import theme as T
    a = QApplication.instance() or QApplication([])
    T.apply(a)
    return a


@pytest.fixture
def main(app):
    from dwm.gui import mainwindow as MW
    from dwm.gui.document import settings
    was = settings().value("medical")
    w = MW.MainWindow()
    w.resize(1500, 850)
    w.show()
    app.processEvents()
    yield w
    w.doc.dirty = False
    w.close()
    settings().setValue("medical", was if was is not None else "0")


def small() -> Network:
    net = Network("small")
    for name, kind in (("Older age", "Demographic"), ("Current smoking", "Behavior"), ("High HbA1c", "Test or biomarker"),
                       ("High fasting glucose", "Test or biomarker"), ("High systolic blood pressure", "Sign"),
                       ("Diabetes", "Disease"), ("Thirst", "Symptom"), ("Eye damage", "Complication")):
        n = net.add_node(slug(name), name)
        n.evidence_type = kind
    ids = {n.name: n.id for n in net.nodes.values()}
    for name in ("Older age", "Current smoking", "High HbA1c", "High fasting glucose", "High systolic blood pressure"):
        net.add_arc(ids[name], ids["Diabetes"])
    for name in ("Thirst", "Eye damage"):
        net.add_arc(ids["Diabetes"], ids[name])
    return net


@pytest.mark.parametrize("kind, name, want", [
    ("Demographic", "Older age", MD.DEMOGRAPHICS), ("Demographic", "Family history of diabetes", MD.FAMILY),
    ("Demographic", "Tall height", MD.VITALS), ("Symptom", "Thirst", MD.SYMPTOMS), ("Sign", "Weak grip", MD.SIGNS),
    ("Sign", "Foot deformity, callus or lost pulse", MD.SIGNS), ("Sign", "High systolic blood pressure", MD.VITALS),
    ("Disease", "High blood pressure", MD.DIAGNOSES), ("Disease", "History of coronary heart disease", MD.HISTORY),
    ("Test or biomarker", "Hemoglobin A1c", MD.LAB), ("Test or biomarker", "Abnormal ECG", MD.IMAGING),
    ("Test or biomarker", "FINDRISC of 14 or more", MD.SCORES), ("Treatment", "Metformin", MD.MEDICATIONS),
    ("Treatment", "Hysterectomy", MD.PROCEDURES), ("Treatment", "Flu vaccine", MD.IMMUNIZATIONS), ("Behavior", "Coffee", MD.SOCIAL),
    ("Risk factor", "Obesity", MD.DIAGNOSES), ("Risk factor", "Job strain", MD.SOCIAL), ("Risk factor", "High birth weight", MD.HISTORY),
    ("Risk factor", "Poor glucose control", MD.LAB), ("Outcome", "Death from any cause", MD.OUTCOMES), ("", "Penicillin allergy", MD.ALLERGIES),
    ("", "Hemoglobin A1c", MD.LAB), ("", "Late bus", ""), ("My own word", "x", "My own word"), ("lab work", "x", MD.LAB)])
def test_where_a_node_belongs(kind, name, want):
    assert MD.sort_out(kind, name) == want


def test_a_file_says_or_shows_whether_it_is_medical():
    net = small()
    assert MD.is_on(net)
    net.settings["medical"] = False
    assert not MD.is_on(net)
    plain = Network("plain")
    plain.add_node("late_bus", "Late bus").evidence_type = "Risk factor"
    assert not MD.is_on(plain)


@pytest.mark.parametrize("on", [True, False])
def test_the_switch_of_an_export_decides_about_the_column(tmp_path, on):
    net = small()
    chosen = next(n for n in net.nodes.values() if n.name == "Thirst")
    chosen.diagnostic_type = MD.HISTORY
    net.settings["medical"] = on
    path = str(tmp_path / "n.xlsx")
    IO.save(net, path)
    head = xlsx_first_row(path, "Nodes")
    assert ("Diagnostic type" in head) == on
    assert "Evidence type" in head
    back = IO.load(path)
    assert MD.is_on(back) == on
    if on:
        got = {n.name: n.diagnostic_type for n in back.nodes.values()}
        assert got["Thirst"] == MD.HISTORY and got["High HbA1c"] == MD.LAB and got["Older age"] == MD.DEMOGRAPHICS
    assert {n.name: n.evidence_type for n in back.nodes.values()} == {n.name: n.evidence_type for n in net.nodes.values()}


def test_a_type_that_was_picked_is_kept_in_the_network_file(tmp_path):
    net = small()
    next(iter(net.nodes.values())).diagnostic_type = MD.SOCIAL
    IO.save(net, str(tmp_path / "n.dwm"))
    assert next(iter(IO.load(str(tmp_path / "n.dwm")).nodes.values())).diagnostic_type == MD.SOCIAL


def test_grouped_boxes_never_overlap_and_causes_stay_on_the_left():
    net = small()
    for k in range(60):
        n = net.add_node(slug(f"Condition {k}"), f"Condition {k}")
        n.evidence_type = ("Disease", "Test or biomarker", "Symptom", "")[k % 4]
        net.add_arc(next(m.id for m in net.nodes.values() if m.name == "Diabetes"), n.id)
    LY.by_type(net, list(net.nodes), lambda i: MD.kind(net.nodes[i], True), MD.place)
    boxes = [(n.x, n.y) for n in net.nodes.values()]
    for i, (x, y) in enumerate(boxes):
        for u, v in boxes[i + 1:]:
            assert abs(x - u) >= LY.WIDE or abs(y - v) >= 71
    for a in net.arcs.values():
        assert net.nodes[a.parent].x < net.nodes[a.child].x
    at = {n.id: (n.x, n.y, 71.0) for n in net.nodes.values()}
    groups = LY.clusters(net, at, {n.id: MD.kind(n, True) for n in net.nodes.values()})
    assert sorted(t for t, _g in groups).count(MD.LAB) == 2        # those before and those after
    assert sum(len(g) for _t, g in groups) == sum(bool(MD.kind(n, True)) for n in net.nodes.values())


def texts(tree):
    out = []
    for i in range(tree.topLevelItemCount()):
        it = tree.topLevelItem(i)
        out.append((it.text(0), [it.child(k).text(0) for k in range(it.childCount())]))
    return out


def test_switching_the_mode_sorts_the_list_and_changes_no_number(main, app):
    main.open_network(small())
    main.outline.rebuild()
    assert main.a_medical.isChecked() and main.mode_label.text() == "Medical mode"
    got = texts(main.outline.tree)
    assert [t.split("  (")[0] for t, _k in got] == [MD.DEMOGRAPHICS, MD.SYMPTOMS, MD.VITALS, MD.LAB, MD.SOCIAL, MD.DIAGNOSES, MD.COMPLICATIONS]
    assert got[3][1] == ["High fasting glucose", "High HbA1c"]
    before = {k: list(v) for k, v in main.doc.results.items()} if hasattr(main.doc.results, "items") else None
    main.a_medical.trigger()
    main.outline.rebuild()
    assert not MD.is_on(main.doc.net) and main.mode_label.text() == "General mode"
    assert "Disease" in texts(main.outline.tree)[-1][0] or any(t.startswith("Disease") for t, _k in texts(main.outline.tree))
    if before is not None:
        assert before == {k: list(v) for k, v in main.doc.results.items()}
    main.doc.undo()
    app.processEvents()
    assert MD.is_on(main.doc.net) and main.a_medical.isChecked()


def test_a_folded_type_stays_folded(main):
    main.open_network(small())
    main.outline.rebuild()
    it = main.outline.tree.topLevelItem(3)
    main.outline._clicked(it, 0)
    main.outline.rebuild()
    assert not main.outline.tree.topLevelItem(3).isExpanded() and main.outline.tree.topLevelItem(2).isExpanded()
    main.outline.filter.setText("glucose")
    main.outline.rebuild()
    assert main.outline.tree.topLevelItem(0).isExpanded()


def test_the_type_is_picked_under_the_name(main, app):
    main.open_network(small())
    nid = next(n.id for n in main.doc.net.nodes.values() if n.name == "Thirst")
    main.go_to_node(nid)
    pick = main.inspector.page.kind_of_thing
    assert pick.currentText() == MD.SYMPTOMS and pick.itemText(1) == MD.DEMOGRAPHICS
    pick.setCurrentText("labs")
    pick._set()
    n = main.doc.net.nodes[nid]
    assert n.diagnostic_type == MD.LAB and n.evidence_type == "Symptom"
    pick.setCurrentText("")
    pick._set()
    assert MD.kind(n, True) == MD.SYMPTOMS
    main.set_medical(False)
    app.processEvents()
    pick = main.inspector.page.kind_of_thing
    assert pick.currentText() == "Symptom" and pick.findText("Cause") > 0 and pick.findText(MD.LAB) < 0


def test_grouping_on_the_canvas_has_frames_and_can_be_undone(main, app):
    main.open_network(small())
    was = {n.id: (n.x, n.y) for n in main.doc.net.nodes.values()}
    main.a_by_type.trigger()
    app.processEvents()
    frames = main.scene.groups.frames
    assert {t for _r, t in frames} == {MD.kind(n, True) for n in main.doc.net.nodes.values()}
    for i, (r, _t) in enumerate(frames):
        assert not any(r.intersects(q) for q, _u in frames[i + 1:])
    assert not any(k == "type" for k, _t in main.view.legend.in_use()) if hasattr(main.view, "legend") else True
    main.doc.undo()
    app.processEvents()
    assert {n.id: (n.x, n.y) for n in main.doc.net.nodes.values()} == was
    assert not main.scene.groups.frames and not main.a_by_type.isChecked()


def test_only_a_workbook_from_elsewhere_is_grouped_by_itself(tmp_path):
    from dwm.gui.mainwindow import group_when_new
    net = small()
    group_when_new(net)
    assert net.settings["by_type"]
    mine = small()
    mine.settings["roomy"] = True
    was = [(n.x, n.y) for n in mine.nodes.values()]
    group_when_new(mine)
    assert "by_type" not in mine.settings and was == [(n.x, n.y) for n in mine.nodes.values()]


def test_import_and_export_ask_with_the_switch(main, monkeypatch, tmp_path):
    from dwm.gui import mainwindow as MW
    from dwm.gui import mode
    path = str(tmp_path / "in.xlsx")
    src = small()
    src.settings["medical"] = True
    IO.save(src, path)
    seen = []

    def answer(dlg):
        seen.append((dlg.windowTitle(), dlg.medical(), dlg.grid.count()))
        dlg.switch.setChecked(False)
        return 1
    monkeypatch.setattr(mode, "run_dialog", answer)
    monkeypatch.setattr(MW, "info", lambda *a, **k: None)
    monkeypatch.setattr(MW.QFileDialog, "getOpenFileName", strict(lambda *a, **k: (path, "")))
    main.import_dialog()
    w = next(x for x in MW.WINDOWS if x.doc.net.nodes)
    assert seen[0][1] and seen[0][2] > 10 and not MD.is_on(w.doc.net)
    out = str(tmp_path / "out.xlsx")
    w.set_medical(True)
    monkeypatch.setattr(MW.QFileDialog, "getSaveFileName", strict(lambda *a, **k: (out, "")))
    w.export_format(".xlsx")
    assert MD.is_on(w.doc.net) and not MD.is_on(IO.load(out))
    monkeypatch.setattr(mode, "run_dialog", lambda dlg: 0)
    os.remove(out)
    w.export_format(".xlsx")
    assert not os.path.exists(out)


def test_the_side_panels_fold_and_become_narrow(main, app):
    main.resizeDocks([main.dock_left, main.dock_insp], [230, 380], main_horizontal())       # whatever was remembered
    app.processEvents()
    wide = main.view.width()
    main.resizeDocks([main.dock_left, main.dock_insp], [120, 260], main_horizontal())
    app.processEvents()
    assert main.dock_left.width() <= 130 and main.dock_insp.width() <= 270 and main.view.width() > wide + 60
    main.fold_left.click()
    main.fold_right.click()
    app.processEvents()
    assert not main.dock_left.isVisible() and not main.dock_insp.isVisible() and main.view.width() > main.width() - 60
    assert (main.fold_left.text(), main.fold_right.text()) == ("›", "‹")
    main.fold_left.click()
    main.fold_right.click()
    app.processEvents()
    assert main.dock_left.isVisible() and main.inspector.isVisible() and main.fold_left.text() == "‹"


def main_horizontal():
    from PySide6.QtCore import Qt
    return Qt.Orientation.Horizontal


def test_a_study_goes_where_its_node_goes():
    net = small()
    ids = {n.name: n for n in net.nodes.values()}
    s = Source()
    s.evidence_type = "Sign"
    assert MD.study_kind(s, net, ids["High systolic blood pressure"]) == MD.VITALS
    assert MD.study_kind(s, net, net.arcs[(ids["High systolic blood pressure"].id, ids["Diabetes"].id)]) == MD.VITALS
    net.settings["medical"] = False
    assert MD.study_kind(s, net, None) == "Sign"
