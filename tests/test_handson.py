"""Fixes from using the program by hand on Windows (version 1.1.1): what a new user ran into in the first minutes.

The window tests run on Qt's "offscreen" platform, like tests/test_v11.py.
"""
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


def two_nodes(app, w):
    net = w.doc.net
    a, b = net.add_node(name="Rain"), net.add_node(name="Wet grass")
    a.x, a.y, b.x, b.y = 200, 150, 420, 360
    net.add_arc(a.id, b.id)
    w.doc.commit("setup", "structure")
    pump(app, 20, 50)
    return a, b


def new_node_by_double_click(app, w, x=300, y=250):
    v = w.view
    spot = v.mapFromScene(QPointF(x, y))
    QTest.mouseDClick(v.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
    pump(app, 10, 80)
    assert w._rename_edit is not None
    return spot


def drag(app, view, start: QPoint, end: QPoint, mods=Qt.KeyboardModifier.NoModifier):
    vp = view.viewport()
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, mods, start)
    steps = 8
    for i in range(1, steps + 1):
        p = start + (end - start) * (i / steps)
        ev = QMouseEvent(QEvent.Type.MouseMove, QPointF(p), QPointF(vp.mapToGlobal(p)), Qt.MouseButton.NoButton,
                         Qt.MouseButton.LeftButton, mods)
        QApplication.sendEvent(vp, ev)
        pump(app, 2)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, mods, end)
    pump(app, 5)


def test_deleting_a_node_while_naming_it_takes_the_name_box_too(gui):
    """Reported: delete a node and its name stays on the canvas."""
    app, errors = gui
    w = window(app)
    new_node_by_double_click(app, w)
    ed = w._rename_edit
    w.delete_selection()                    # Edit > Delete, or Delete on the right-click menu
    pump(app, 10, 30)
    assert not w.doc.net.nodes
    assert w._rename_edit is None and not ed.isVisible() if not _gone(ed) else True
    assert w.scene.ctx.renaming == ""
    # undo brings the node back with its name, and no name box comes back with it
    w.doc.undo()
    pump(app, 10, 30)
    assert len(w.doc.net.nodes) == 1 and w._rename_edit is None
    assert not errors, errors[0] if errors else ""
    w.doc.dirty = False
    w.close()


def _gone(widget) -> bool:
    try:
        widget.isVisible()
        return False
    except RuntimeError:
        return True


def test_delete_in_a_new_nodes_name_box_removes_the_node(gui):
    app, errors = gui
    w = window(app)
    new_node_by_double_click(app, w)
    QTest.keyClick(w._rename_edit, Qt.Key.Key_Delete)
    pump(app, 10, 30)
    assert not w.doc.net.nodes and w._rename_edit is None
    # renaming an existing node is different: Delete there erases letters, as in any text field
    a, b = two_nodes(app, w)
    w.rename_inline(a.id)
    pump(app, 5)
    ed = w._rename_edit
    QTest.keyClick(ed, Qt.Key.Key_Delete)
    pump(app, 5)
    assert a.id in w.doc.net.nodes and ed.text() == ""
    QTest.keyClick(ed, Qt.Key.Key_Escape)
    pump(app, 5)
    assert w.doc.net.nodes[a.id].name == "Rain"
    assert not errors, errors[0] if errors else ""
    w.doc.dirty = False
    w.close()


def test_dragging_the_background_moves_the_view(gui):
    """Reported: clicking the screen to move around did nothing."""
    app, errors = gui
    w = window(app)
    two_nodes(app, w)
    v = w.view
    v.set_zoom(1.0)
    v.centerOn(300, 250)
    pump(app, 5)
    empty = v.mapFromScene(QPointF(700, 600))
    assert not v.items(empty)
    before = v.mapToScene(v.viewport().rect().center())
    drag(app, v, empty, empty + QPoint(-150, -100))
    after = v.mapToScene(v.viewport().rect().center())
    assert after.x() - before.x() == pytest.approx(150, abs=4) and after.y() - before.y() == pytest.approx(100, abs=4)
    assert not w.scene.selectedItems()
    # Shift-drag still draws a box that selects
    v.centerOn(300, 250)
    pump(app, 5)
    tl, br = v.mapFromScene(QPointF(100, 80)), v.mapFromScene(QPointF(650, 520))
    drag(app, v, tl, br, Qt.KeyboardModifier.ShiftModifier)
    nodes, *_ = w.scene.selected()
    assert len(nodes) == 2
    # a plain click on the background clears the selection
    spot = v.mapFromScene(QPointF(800, 700))
    QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
    pump(app, 5)
    assert not w.scene.selectedItems()
    # dragging a node still moves the node, not the view
    item = w.scene.node_item(next(iter(w.doc.net.nodes)))
    x0 = item.pos().x()
    r = item.boundingRect()
    grab = v.mapFromScene(item.mapToScene(QPointF(r.left() + 30, r.top() + 14)))   # the title, away from the edge dots
    drag(app, v, grab, grab + QPoint(60, 0))
    assert item.pos().x() > x0 + 20
    assert not errors, errors[0] if errors else ""
    w.doc.dirty = False
    w.close()


def test_a_single_click_selects_and_a_double_click_observes(gui):
    """Picking a node up by its bars entered a finding by accident; now only a double-click on a state does."""
    app, errors = gui
    w = window(app)
    a, b = two_nodes(app, w)
    v = w.view
    item = w.scene.node_item(a.id)
    row_y = None
    r = item.boundingRect()
    for dy in range(int(r.top()), int(r.bottom())):
        if item.state_row_at(QPointF(r.center().x(), dy)) == 0:
            row_y = dy
            break
    assert row_y is not None
    spot = v.mapFromScene(item.mapToScene(QPointF(r.center().x(), row_y + 2)))
    QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
    pump(app, 10, 30)
    assert not w.doc.net.evidence and item.isSelected()
    QTest.mouseDClick(v.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
    pump(app, 10, 30)
    assert w.doc.net.evidence.get(a.id, {}).get("state") == a.states[0].name
    QTest.mouseDClick(v.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
    pump(app, 10, 30)
    assert a.id not in w.doc.net.evidence
    assert not errors, errors[0] if errors else ""
    w.doc.dirty = False
    w.close()


def test_a_new_state_goes_last_and_its_name_opens(gui):
    app, errors = gui
    w = window(app)
    a, b = two_nodes(app, w)
    item = w.scene.node_item(b.id)
    w.scene.clearSelection()
    item.setSelected(True)
    pump(app, 20, 60)
    page = w.inspector.findChild(QtWidgets.QWidget, None)
    from dwm.gui.definition import StatesEditor
    eds = [e for e in w.inspector.findChildren(StatesEditor) if e.nid == b.id and e.isVisible()]
    assert eds
    eds[0]._add()
    pump(app, 20, 60)
    n = w.doc.net.nodes[b.id]
    assert [s.name for s in n.states][:2] == ["yes", "no"] and n.n == 3
    eds = [e for e in w.inspector.findChildren(StatesEditor) if e.nid == b.id and e.isVisible()]
    tw = eds[0].tw
    ed = tw.findChild(QLineEdit)
    assert ed is not None and ed.isVisible() and tw.currentRow() == 2     # typing goes straight into the new name
    ed.setText("maybe")
    QTest.keyClick(ed, Qt.Key.Key_Return)
    pump(app, 10, 30)
    assert w.doc.net.nodes[b.id].states[2].name == "maybe"
    assert not errors, errors[0] if errors else ""
    w.doc.dirty = False
    w.close()


def test_an_arrow_is_easy_to_click(gui):
    app, errors = gui
    w = window(app)
    a, b = two_nodes(app, w)
    arc = next(i for i in w.scene.items() if type(i).__name__ == "ArcItem")
    mid = (arc.p1 + arc.p2) / 2
    d = arc.p2 - arc.p1
    ln = (d.x() ** 2 + d.y() ** 2) ** 0.5
    off = QPointF(-d.y() / ln * 8, d.x() / ln * 8)      # 8 units to the side of the line
    assert arc.shape().contains(mid + off)
    assert not errors, errors[0] if errors else ""
    w.doc.dirty = False
    w.close()


def test_measures_are_spelled_out_but_stored_short(gui):
    app, errors = gui
    from dwm.core.model import Source
    from dwm.gui import infotabs as IT
    from PySide6.QtWidgets import QComboBox
    combo = QComboBox()
    combo.setEditable(True)
    for m in ["", "OR", "Prevalence"]:
        combo.addItem(IT.MEASURE_NAMES.get(m, m), m)
    combo.setCurrentIndex(1)
    assert combo.currentText() == "OR: odds ratio" and IT._measure_code(combo) == "OR"
    combo.setCurrentText("Number needed to treat")
    assert IT._measure_code(combo) == "Number needed to treat"
    s = Source(citation="Test entry (not a real study)")
    assert s.label() == "Test entry (not a real study)"
    assert not errors, errors[0] if errors else ""
