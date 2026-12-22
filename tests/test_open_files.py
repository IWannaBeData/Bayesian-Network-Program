"""Opening a file the way a person does: the real button, menu entry or key, and Qt's real file window.

Other tests put a stand-in in place of the file window. A stand-in that takes anything hid that "Open" handed it a wrong title
(1.6.0 to 1.8.0), so here nothing is replaced."""
import os
from contextlib import contextmanager

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QLineEdit, QToolButton

from dwm import examples, io
from tests.test_gui import gui, pump  # noqa: F401


@pytest.fixture
def start(gui, tmp_path):
    from dwm.gui import mainwindow as MW
    app, errors = gui
    errors.clear()
    path = str(tmp_path / "late.dwm")
    io.save(examples.late_delivery(), path, companion=False)
    MW.settings().setValue("last_dir", str(tmp_path))
    native = QApplication.testAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, True)
    w = MW.MainWindow()
    w.show()
    pump(app, 5, 20)
    yield app, w, path, errors
    for x in list(MW.WINDOWS) + [w]:
        try:
            x.doc.dirty = False
            x.close()
        except RuntimeError:
            pass
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, native)
    pump(app, 5, 20)


@contextmanager
def answering(path, seen):
    """Answers the file window when it comes up: types the path and presses Open (or Cancel without a path). A question after it gets OK."""
    timer = QTimer(interval=20)

    def look():
        dlg = QApplication.activeModalWidget()
        if isinstance(dlg, QFileDialog):
            if not seen:
                seen.append(dlg.windowTitle())
            if path is None:
                dlg.reject()
            else:
                line = dlg.findChild(QLineEdit, "fileNameEdit")
                line.setText(path)
                dlg.accept()
        elif dlg is not None:
            seen.append(dlg.windowTitle())
            dlg.accept()
    timer.timeout.connect(look)
    timer.start()
    try:
        yield
    finally:
        timer.stop()


def file_menu(w):
    return next(a.menu() for a in w.menuBar().actions() if a.text().replace("&", "") == "File")


def click_entry(app, w, text):
    menu = file_menu(w)
    menu.popup(w.mapToGlobal(QPoint(10, 30)))
    pump(app, 3, 10)
    a = next(a for a in menu.actions() if a.text().replace("&", "") == text)
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, menu.actionGeometry(a).center())


def click_toolbar(app, w):
    b = next(b for b in w.findChildren(QToolButton) if b.defaultAction() is w.a_open and b.isVisible())
    QTest.mouseClick(b, Qt.MouseButton.LeftButton)


WAYS = {
    "toolbar button": (click_toolbar, "Open a network"),
    "File > Open": (lambda app, w: click_entry(app, w, "Open…"), "Open a network"),
    "Ctrl+O": (lambda app, w: QTest.keyClick(w, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier), "Open a network"),
    "File > Import": (lambda app, w: click_entry(app, w, "Import…"), "Import a network"),
}


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", ["dwm", "xlsx"])
def test_a_file_opens(start, way, kind):
    app, w, path, errors = start
    if kind == "xlsx":
        path = path[:-3] + "xlsx"
        io.save(examples.late_delivery(), path)
    press, title = WAYS[way]
    seen = []
    w.activateWindow()
    with answering(path, seen):
        press(app, w)
        pump(app, 10, 30)
    asked = [f"Import {os.path.basename(path)}"] if way == "File > Import" and kind == "xlsx" else []
    assert seen == [title] + asked and not errors, (seen, errors)
    assert set(w.doc.net.nodes) == set(examples.late_delivery().nodes)


@pytest.mark.parametrize("way", WAYS)
def test_cancel_changes_nothing(start, way):
    app, w, path, errors = start
    seen = []
    with answering(None, seen):
        WAYS[way][0](app, w)
        pump(app, 5, 20)
    assert seen == [WAYS[way][1]] and not errors and not w.doc.net.nodes


def test_recent_files_and_dropping_a_file(start):
    app, w, path, errors = start
    w.open_path(path)
    pump(app, 3, 10)
    w.doc.load(type(w.doc.net)(), None)
    w.recent_menu.aboutToShow.emit()
    next(a for a in w.recent_menu.actions() if a.text() == os.path.basename(path)).trigger()
    pump(app, 5, 20)
    assert not errors and w.doc.net.nodes
    w.doc.load(type(w.doc.net)(), None)
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(path)])
    w.view.dropEvent(QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    pump(app, 5, 20)
    assert not errors and w.doc.net.nodes


def test_no_button_hands_its_flag_to_a_command(gui):
    from dwm.gui import widgets as W
    got = []

    def command(title="its own"):
        got.append(title)
    for b in (W.button("a", command), W.link("b", command), W.tool("open", "c", command)):
        b.click()
    assert got == ["its own"] * 3
