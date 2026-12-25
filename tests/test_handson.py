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


@pytest.mark.parametrize("command", ["a_select_all", "a_group", "a_dup", "a_copy", "a_layout", "a_rename", "a_play", "a_fit", "a_undo"])
def test_a_command_from_the_menu_while_a_name_is_typed(gui, command):
    """The name is kept, which draws every box anew. A command that went on with the old ones gave an error."""
    app, errors = gui
    w = window(app)
    a, b = two_nodes(app, w)
    w.scene.clearSelection()
    w.scene.node_item(a.id).setSelected(True)
    w.rename_inline(a.id)
    w._rename_edit.setText("Heavy rain")
    getattr(w, command).trigger()
    pump(app, 10, 30)
    names = {n.name for n in w.doc.net.nodes.values()}
    assert not errors, errors[0]
    assert "Rain" in names if command == "a_undo" else {"Heavy rain", "Wet grass"} <= names
    if command == "a_select_all":
        assert len(w.scene.selected()[0]) == 2
    w.doc.play_kept()
    w.doc.dirty = False
    w.close()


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
    from dwm.gui.definition import StatesEditor
    # the states are on the set-up page, not among the numbers
    assert not [e for e in w.inspector.findChildren(StatesEditor) if e.nid == b.id and e.isVisible()]
    w.inspector.show_tab("Setup")
    pump(app, 10, 40)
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
    for (x1, y1), (x2, y2) in zip(arc.pts, arc.pts[1:]):        # 7 units to the side of every piece
        off = QPointF(0, 7) if y1 == y2 else QPointF(7, 0)
        assert arc.shape().contains(QPointF((x1 + x2) / 2, (y1 + y2) / 2) + off)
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


def _name_box_matches_node(w, key) -> bool:
    it = w.scene.ctx.items[key]
    r = w.view.mapFromScene(it.mapToScene(it.name_rect())).boundingRect()
    g = w._rename_edit.geometry()
    return abs(g.left() - r.left()) <= 2 and abs(g.center().y() - r.center().y()) <= 3


def test_the_name_box_moves_with_its_node(gui):
    """Reported: drag a node and sometimes its name stays behind (the name box that was open stayed put)."""
    app, errors = gui
    w = window(app)
    new_node_by_double_click(app, w)
    nid = w.scene.ctx.renaming
    it = w.scene.ctx.items[nid]
    assert _name_box_matches_node(w, nid)
    it.setPos(it.pos() + QPointF(160, 90))            # what dragging the node does, step by step
    pump(app, 5)
    assert w._rename_edit is not None and _name_box_matches_node(w, nid)
    # and with the mouse: grab the node by its title and drag it while the name box is still open
    title = w.view.mapFromScene(it.mapToScene(QPointF(it.box().left() + 30, it.box().top() + 14)))
    before = QPointF(it.pos())
    drag(app, w.view, title, title + QPoint(-120, 60))
    pump(app, 5)
    assert (it.pos() - before).manhattanLength() > 100
    if w._rename_edit is not None and not _gone(w._rename_edit):
        assert _name_box_matches_node(w, w.scene.ctx.renaming)
    assert not errors, errors[0] if errors else ""
    w.doc.dirty = False
    w.close()


def test_double_click_and_drag_takes_the_name_box_along(gui):
    """Double-click a node's name and keep the button down to drag: the node moves and its name box moves with it."""
    app, errors = gui
    w = window(app)
    a, b = two_nodes(app, w)
    it = w.scene.ctx.items[a.id]
    vp = w.view.viewport()
    start = w.view.mapFromScene(it.mapToScene(QPointF(it.box().left() + 30, it.box().top() + 14)))
    L, NB, NM = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier
    QTest.mousePress(vp, L, NM, start)
    QTest.mouseRelease(vp, L, NM, start)
    QApplication.sendEvent(vp, QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(start), QPointF(vp.mapToGlobal(start)),
                                           L, L, NM))
    pump(app, 5, 30)
    assert w._rename_edit is not None and w.scene.ctx.renaming == a.id
    assert _name_box_matches_node(w, a.id)
    before = QPointF(it.pos())
    end = start + QPoint(140, 80)
    for i in range(1, 9):
        p = start + (end - start) * (i / 8)
        QApplication.sendEvent(vp, QMouseEvent(QEvent.Type.MouseMove, QPointF(p), QPointF(vp.mapToGlobal(p)), NB, L, NM))
        pump(app, 2)
        if w._rename_edit is not None:
            assert _name_box_matches_node(w, a.id)
    QTest.mouseRelease(vp, L, NM, end)
    pump(app, 10, 30)
    assert (it.pos() - before).manhattanLength() > 150
    assert w._rename_edit is not None and _name_box_matches_node(w, a.id)
    QTest.keyClicks(w._rename_edit, "Rainfall")
    QTest.keyClick(w._rename_edit, Qt.Key.Key_Return)
    pump(app, 10, 30)
    assert w._rename_edit is None and any(n.name == "Rainfall" for n in w.doc.net.nodes.values())
    assert not errors, errors[0] if errors else ""
    w.doc.dirty = False
    w.close()


def test_the_name_box_stays_on_its_name_when_the_view_shifts(gui):
    """Found by the long random test: zoomed far out, the whole web fits in the window and is centred in it.
    Dragging another node grows the web, the view centres it again, and the open name box used to stay behind.
    A window that changes size centres the web again too."""
    app, errors = gui
    w = window(app)
    a, b = two_nodes(app, w)
    w.view.set_zoom(0.06)
    pump(app, 10, 30)
    w.rename_inline(a.id)
    pump(app, 5)
    assert w._rename_edit is not None and _name_box_matches_node(w, a.id)
    other = w.scene.ctx.items[b.id]
    start = w.view.mapFromScene(other.mapToScene(other.boundingRect().center()))
    drag(app, w.view, start, start + QPoint(0, 240))
    pump(app, 10, 30)
    assert other.pos().y() > 2500                     # the web really grew
    if w._rename_edit is not None and not _gone(w._rename_edit):
        assert _name_box_matches_node(w, a.id)
    w.rename_inline(a.id)
    pump(app, 5)
    w.resize(1100, 700)
    pump(app, 20, 50)
    if w._rename_edit is not None and not _gone(w._rename_edit):
        assert _name_box_matches_node(w, a.id)
    w._commit_rename()
    assert not errors, errors[0] if errors else ""
    w.doc.dirty = False
    w.close()


def test_a_mistake_typed_in_the_console_stays_in_the_console(gui):
    """Found by the sweep: Python passes console errors to sys.excepthook when a program set one, and the program's
    hook reports its own errors with a "Something went wrong" box. A typo must only be printed in the console."""
    app, errors = gui
    w = window(app)
    two_nodes(app, w)
    console = w.console
    seen = []
    old = sys.excepthook
    sys.excepthook = lambda *a: seen.append(a)          # stands in for the program's own error report
    try:
        for line in ("abc", "1 +", "net['nope']", "net['rain'].p('yes')"):
            console.input.setText(line)
            console._enter()
            console.input.setText("")
            console._enter()                                # an empty line ends a pending "1 +"
            pump(app, 3)
    finally:
        sys.excepthook = old
    out = console.out.toPlainText()
    assert not seen, seen
    assert "NameError" in out and "SyntaxError" in out and "No node called 'nope'" in out and "0.5" in out
    assert not errors, errors[0] if errors else ""
    w.doc.dirty = False
    w.close()
