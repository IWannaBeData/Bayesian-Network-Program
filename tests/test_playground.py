"""The Playground in the window, used by a hand that types, clicks and drags: adding and connecting, the card, confounders,
isolating, the list of papers, the lock and the real numbers, saving and closing. The network one started from never changes."""
import json
import os
import random
import shutil
import sys
import time
import traceback

import numpy as np
import pytest

from dwm import io as IO
from dwm.core import bring as BR
from dwm.core import gaps as G
from dwm.core import onepaper as OP
from dwm.core.logic import BOX_H, BOX_W, ROW, Logic, norm
from dwm.core.model import Network
from dwm.io import choices as CH
from tests.standins import strict
from tests.test_bring import alike, arrow, by_name, chance, list_of, logic_of, made_up_list, numbers_of, paper, runs, same_as_page
from tests.test_choices import workbook
from tests.test_logic import nothing_covered, state

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSizeF, Qt                                                          # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent, QMouseEvent                                               # noqa: E402
from PySide6.QtTest import QTest                                                                                # noqa: E402
from PySide6.QtWidgets import (QAbstractButton, QApplication, QDialog, QFileDialog, QLabel, QLineEdit, QMessageBox,     # noqa: E402
                               QPlainTextEdit)

L, R, NB = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.MouseButton.NoButton
NM, SHIFT, CTRL = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.ControlModifier
Key = Qt.Key


# ------------------------------------------------------------------ the hand

class Hand:
    """A window with the Playground open, and what a person does in it. Names stand for the boxes that carry them."""

    def __init__(self, app, net=None, size=(1480, 900), path=None):
        from dwm.gui.mainwindow import MainWindow
        self.app, self.said = app, []
        w = MainWindow(net, path) if net is not None else MainWindow()
        w.resize(*size)
        w.show()
        self.take(w)
        if not w.playing():
            w.a_play.trigger()
        self.wait()

    def take(self, w):
        """Go on in this window."""
        self.w = w
        if not hasattr(w, "_heard"):
            w._heard, tell = self.said, w.say

            def say(text, action=None):
                self.said.append(text)
                return tell(text, action)
            w.say = say
        return self

    v = property(lambda self: self.w.playground)
    f = property(lambda self: self.w.playground.field)
    page = property(lambda self: self.w.playground.page)
    card = property(lambda self: self.w.playground.card)
    papers = property(lambda self: self.w.playground.papers)
    net = property(lambda self: self.w.doc.net)

    def wait(self, n=4):
        for _ in range(n):
            self.app.processEvents()
        return self

    def until(self, true, seconds=20.0):
        end = time.monotonic() + seconds
        while not true():
            assert time.monotonic() < end, "it never came"
            QTest.qWait(5)
        return self

    def answers(self):
        """The network is calculated beside the window when that takes a while, which on a busy computer it does."""
        return self.wait().until(lambda: not self.w.doc.calculating()).wait()

    # ---- typing
    def type(self, widget, text, enter=True):
        widget.setFocus()
        for t in text:                                      # QTest only knows the keys of an English keyboard
            QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, 0, NM, t))
        self.app.processEvents()
        if enter:
            QTest.keyClick(widget, Key.Key_Return)
        return self.wait()

    def add(self, text):
        return self.type(self.v.name, text)

    def key(self, k, mods=NM, on=None):
        QTest.keyClick(on or self.f, k, mods)
        return self.wait()

    # ---- the pointer
    def mouse(self, what, pos, button=L, keys=NM, held=NB):
        kind = {"press": QEvent.Type.MouseButtonPress, "release": QEvent.Type.MouseButtonRelease, "move": QEvent.Type.MouseMove,
                "double": QEvent.Type.MouseButtonDblClick}[what]
        down = button if what in ("press", "double") else held if what == "move" else NB
        pos = QPointF(pos)
        QApplication.sendEvent(self.f, QMouseEvent(kind, pos, QPointF(self.f.mapToGlobal(pos)), NB if what == "move" else button, down, keys))

    def at(self, name) -> QPointF:
        """The middle of a box, or a place given as it is."""
        if isinstance(name, (QPointF, QPoint)):
            return QPointF(name)
        i, s = self.i(name), self.f.scene()
        assert s.shown[i], f"{name} is not in sight"
        return self.f.screen(float(s.x[i]) + BOX_W / 2, float(s.y[i]) + BOX_H / 2)

    def dot(self, name) -> QPointF:
        """The dot at the right side of a box, which shows when the pointer is there."""
        i, s = self.i(name), self.f.scene()
        self.mouse("move", self.at(name))
        return self.f.screen(float(s.x[i]) + BOX_W, float(s.y[i]) + BOX_H / 2) + QPointF(3, 0)

    def on(self, a, b) -> QPointF:
        """A place on an arrow where no other runs."""
        ln, s = self.ln(a, b), self.f.scene()
        self.f.hot = None
        for x0, y0, x1, y1 in s.ways_of(np.array([ln])).pieces.tolist():
            for t in (0.5, 0.3, 0.7, 0.15, 0.85, 0.05, 0.95):
                pos = self.f.screen(x0 + t * (x1 - x0), y0 + t * (y1 - y0))
                if self.f.hit(pos) == ("link", ln):
                    return pos
        raise AssertionError(f"there is no free place on {a} → {b}")

    def empty(self, x=0.97, y=0.97) -> QPointF:
        """A place with nothing on it."""
        was, self.f.hot = self.f.hot, None
        try:
            for dx in range(0, 90, 7):
                for dy in range(0, 90, 7):
                    pos = QPointF(self.f.width() * abs(x - dx / 100), self.f.height() * abs(y - dy / 100))
                    if self.f.hit(pos) is None and not (self.card.isVisible() and self.card.geometry().contains(self.f.mapTo(self.v, pos.toPoint()))):
                        return pos
        finally:
            self.f.hot = was
        raise AssertionError("the page is full")

    def click(self, where, keys=NM, button=L, on=None):
        if on is not None:                                  # something beside the page
            QTest.mouseClick(on, button, keys, QPointF(where).toPoint())
            return self.wait()
        pos = self.at(where)
        self.mouse("move", pos, keys=keys)
        self.mouse("press", pos, button, keys)
        self.mouse("release", pos, button, keys)
        return self.wait()

    def double(self, where):
        pos = self.at(where)
        self.click(pos)
        self.mouse("double", pos)
        self.mouse("release", pos)
        return self.wait()

    def drag(self, a, b, keys=NM, let_go=True):
        a, b = self.at(a), self.at(b)
        self.mouse("move", a)
        self.mouse("press", a, keys=keys)
        for t in (0.1, 0.4, 0.8, 1.0):
            self.mouse("move", a + (b - a) * t, keys=keys, held=L)
        if let_go:
            self.mouse("release", b, keys=keys)
        return self.wait()

    def row(self, lst, words, cross=False, left=False):
        """Click a row of a list, or the cross at its end, or the box in front of it."""
        k = next((k for k, r in enumerate(lst.model_.rows) if (r[1] if lst is self.papers.list else r[0]) == words), None)
        assert k is not None, f"{words} is not in the list: {[r[1] if lst is self.papers.list else r[0] for r in lst.model_.rows]}"
        at = lst.model_.index(k)
        lst.scrollTo(at)
        r = lst.visualRect(at)
        x = r.right() - 6 if cross else 12 if left else r.left() + 60
        return self.click(QPointF(x, r.center().y()), on=lst.viewport())

    def tick(self, words):
        return self.row(self.papers.list, words, left=True)

    def menu(self, words, where):
        """Right click somewhere; choose a line of the menu, or give the lines there are."""
        self.v._open_menu = None
        self.click(where, button=R)
        m, lines = self.v._open_menu, {}
        if m is None:                                       # the click ended something else
            return self if words else []

        def look(menu):
            for a in menu.actions():
                if a.menu() is not None:
                    look(a.menu())
                elif a.text():
                    lines[a.text()] = a
        look(m)
        if words is None:
            m.close()
            self.wait()
            return list(lines)
        assert words in lines, f"{words} is not in the menu: {list(lines)}"
        lines[words].trigger()
        m.close()
        return self.wait()

    def write(self, text, enter=True):
        """Type in the field that is open on the page."""
        e = self.f._edit[0]
        assert e.isVisible()
        e.selectAll()
        QTest.keyClicks(e, text)
        QTest.keyClick(e, Key.Key_Return if enter else Key.Key_Escape)
        self.wait()
        assert self.f._edit is None                         # and it is closed, not open again
        return self

    # ---- what is there
    def i(self, name) -> int:
        i = name if isinstance(name, int) else self.page.find(name)
        assert i >= 0, f"{name} is not on the page"
        return i

    def ln(self, a, b) -> int:
        ln = self.page.link(self.i(a), self.i(b))
        assert ln >= 0, f"there is no arrow {a} → {b}"
        return ln

    def names(self) -> set:
        return logic_of(self.page)[0]

    def arrows(self) -> dict:
        return logic_of(self.page)[1]

    def trios(self) -> dict:
        return logic_of(self.page)[2]

    def picked(self) -> list:
        return sorted(self.page.names[i] for i in self.f.selected())

    def rows(self, lst) -> list:
        return [r[0] for r in lst.rows]


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication(sys.argv[:1])
    from dwm.gui import theme
    theme.apply(a)
    return a


@pytest.fixture
def hand(app, tmp_path, monkeypatch):
    """Opens windows, answers what they ask, and sees to it that nothing went wrong out of sight."""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from dwm.gui import mainwindow as MW
    from dwm.gui.document import settings
    settings().remove("play_papers")
    errors, old = [], sys.excepthook
    sys.excepthook = lambda k, v, tb: errors.append("".join(traceback.format_exception(k, v, tb)))
    before = list(MW.WINDOWS)
    answer(monkeypatch)                                     # a question nobody expected is a mistake, and not a test that waits forever
    yield lambda net=None, **kw: Hand(app, net, **kw)
    for w in [w for w in MW.WINDOWS if w not in before]:
        w.doc.dirty = False
        w.doc.play_kept()
        w.close()
    app.processEvents()
    sys.excepthook = old
    assert not errors, errors[0]


def answer(monkeypatch, *words):
    """The next questions are answered with these buttons (or texts), one after the other. -> the questions, as they come"""
    from dwm.gui import mainwindow, playcard, playground, widgets
    left, asked = list(words), []

    def dialog(dlg):
        asked.append(dlg.text() if isinstance(dlg, QMessageBox) else dlg.windowTitle())
        assert left, f"nobody expected a question: {asked[-1]}"
        want = left.pop(0)
        if isinstance(dlg, QMessageBox):
            if not dlg.buttons():                           # only something to read
                assert want == "OK", asked[-1]
                return 0
            b = next((b for b in dlg.buttons() if b.text().replace("&", "") == want), None)
            assert b is not None, f"{want} is not among {[b.text() for b in dlg.buttons()]}"
            b.click()
            return 0
        fields = dlg.findChildren(QPlainTextEdit) or dlg.findChildren(QLineEdit)
        if want is None or not fields:
            return QDialog.DialogCode.Rejected
        (fields[0].setPlainText if isinstance(fields[0], QPlainTextEdit) else fields[0].setText)(want)
        return QDialog.DialogCode.Accepted
    for m in (mainwindow, playcard, playground, widgets):
        if hasattr(m, "run_dialog"):
            monkeypatch.setattr(m, "run_dialog", dialog)
    return asked


def files(monkeypatch, open_=(), save=()):
    """What the file windows give, one after the other."""
    o, s = list(open_), list(save)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", strict(lambda *a, **k: (str(o.pop(0)) if o else "", "")))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", strict(lambda *a, **k: (str(s.pop(0)) if s else "", "")))


LIST = [("Obesity", "Type 2 diabetes", [paper("O1", "OR", 3.0, 2.5, 3.6, used=True, adjustment="Age; Smoking"),
                                        paper("O2", "RR", 2.0, 1.8, 2.2, adjustment="Smoking")], "Direct"),
        ("Smoking", "Type 2 diabetes", [paper("S1", "OR", 1.4, 1.3, 1.5, used=True, adjustment="Obesity")], "Direct"),
        ("Family history", "Type 2 diabetes", [paper("F1", "HR", 1.7, 1.5, 2.0, used=True)], "Direct"),
        ("Short sleep", "Type 2 diabetes", [paper("L1", "OR", 1.2, 0.9, 1.6)], "Unclear"),
        ("Low vitamin D", "Type 2 diabetes", [paper("V1", "mean difference", 4.2)], "Unclear"),
        ("Age", "Obesity", [paper("A1", "OR", 1.5, 1.4, 1.6, used=True)], "Direct")]
SHARES = {"Type 2 diabetes": 0.11, "Obesity": 0.4, "Smoking": 0.2, "Family history": 0.3, "Short sleep": 0.3, "Age": 0.5}


def list_file(folder, rows=LIST, shares=SHARES, name="papers.dwm"):
    path = str(folder / name)
    IO.save(list_of(rows, shares), path, companion=False)
    return path


def real_network():
    """A small network with numbers of its own, as somebody made it."""
    net = list_of(LIST, SHARES)
    page = Logic("Example")
    page.write("Obesity, Smoking > Type 2 diabetes")
    page.write("Age > Obesity")
    page.write("Type 2 diabetes > Thirst")
    made, _rep = BR.fill(page, None, net)
    made.settings.pop(BR.MADE, None)
    made.name = "Mine"
    for k, n in enumerate(made.nodes.values()):
        n.x, n.y = 240 * (k % 3), 170 * (k // 3)
    return made


def same(net) -> dict:
    """Everything in a network, as a file would hold it."""
    return json.loads(json.dumps(net.to_dict()))


# ------------------------------------------------------------------ adding and finding

def test_an_empty_page_is_built_by_typing(hand):
    h = hand()
    assert h.w.playing() and not len(h.page) and not h.w.menuBar().isVisible() and not h.w.main_bar.isVisible()
    h.add("Obesity, Smoking > Type 2 diabetes")
    assert h.names() == {"Obesity", "Smoking", "Type 2 diabetes"} and h.v.name.text() == ""
    assert h.arrows() == {("Obesity", "Type 2 diabetes"): True, ("Smoking", "Type 2 diabetes"): True}
    h.add("Type 2 diabetes > Kidney disease").add("Stress ?> Obesity").add("Age")
    assert h.arrows() == {("Obesity", "Type 2 diabetes"): True, ("Smoking", "Type 2 diabetes"): True,
                          ("Type 2 diabetes", "Kidney disease"): True, ("Stress", "Obesity"): False}
    assert h.picked() == ["Age"] and h.v.count() == "6 nodes · 3 arrows · 1 suspected" and h.w.count_label.text() == h.v.count()
    s, ids = h.f.scene(), h.page.live()                     # what leads to something stands to the left of it, and nothing on top of another
    assert s.x[h.i("Obesity")] < s.x[h.i("Type 2 diabetes")] < s.x[h.i("Kidney disease")]
    for i in ids:
        for j in ids:
            assert i == j or abs(s.x[i] - s.x[j]) >= BOX_W or abs(s.y[i] - s.y[j]) >= BOX_H
    # everything typed can be taken back, one line after the other, and comes again
    end = logic_of(h.page)
    for k in (5, 4, 3, 0):
        h.v.a_undo.trigger()
        h.wait()
        assert len(h.page) == k
    assert not h.v.a_undo.isEnabled()
    while h.v.a_redo.isEnabled():
        h.v.a_redo.trigger()
        h.wait()
    assert logic_of(h.page) == end


def test_the_field_knows_what_is_on_the_page(hand):
    h = hand()
    h.add("Obesity, Smoking, Sleep apnea > Type 2 diabetes")
    e, c = h.v.name, h.v.choices
    h.type(e, "obe", enter=False)
    assert c.isVisible() and [r[2] for r in c.rows] == ["Add “obe”", "Obesity"]
    h.key(Key.Key_Down, on=e).key(Key.Key_Return, on=e)     # the second line: go there
    assert h.picked() == ["Obesity"] and len(h.page) == 4 and not c.isVisible() and e.text() == ""
    h.type(e, "OBESITY")                                    # the whole name, written differently: the same node
    assert h.picked() == ["Obesity"] and len(h.page) == 4
    # Tab finishes a name inside a longer line
    h.type(e, "Snoring > sleep a", enter=False)
    c.setCurrentRow(1)
    h.key(Key.Key_Tab, on=e)
    assert e.text() == "Snoring > Sleep apnea" and not c.isVisible()
    h.key(Key.Key_Return, on=e)
    assert h.arrows()[("Snoring", "Sleep apnea")] is True
    # a click on a line of the list
    h.type(e, "smok", enter=False)
    r = c.visualItemRect(c.item(1))
    h.click(QPointF(r.center()), on=c.viewport())
    assert h.picked() == ["Smoking"] and e.text() == ""
    # Esc: first the list goes, then the text, then the page has the keys
    h.type(e, "abc", enter=False).key(Key.Key_Escape, on=e)
    assert not c.isVisible() and e.text() == "abc"
    h.key(Key.Key_Escape, on=e)
    assert e.text() == "" and e.hasFocus()
    h.key(Key.Key_Escape, on=e)
    assert h.f.hasFocus() and len(h.page) == 5


def test_names_with_commas_and_signs(hand):
    h = hand()
    h.add('"Fruit, fresh", BMI ≥ 30, HbA1c >= 6.5 > Type 2 diabetes')
    assert h.names() == {"Fruit, fresh", "BMI ≥ 30", "HbA1c >= 6.5", "Type 2 diabetes"} and len(h.arrows()) == 3
    h.type(h.v.name, "Diet > fruit", enter=False)
    h.v.choices.setCurrentRow(1)
    h.key(Key.Key_Tab, on=h.v.name)
    assert h.v.name.text() == 'Diet > "Fruit, fresh"'
    h.key(Key.Key_Return, on=h.v.name)
    assert h.arrows()[("Diet", "Fruit, fresh")] is True and len(h.page) == 5


def test_a_list_from_the_clipboard(hand, monkeypatch):
    h = hand()
    clip = QGuiApplication.clipboard()
    clip.setText("Obesity\nSmoking\n\nAge\n")
    h.key(Key.Key_V, CTRL, on=h.v.name)                     # pasted where one types: the lines are not one long name
    assert h.names() == {"Obesity", "Smoking", "Age"} and h.v.name.text() == "" and h.picked() == ["Age", "Obesity", "Smoking"]
    clip.setText("Obesity\tType 2 diabetes\nSmoking\tType 2 diabetes")
    h.f.setFocus()
    h.v.a_paste.trigger()
    h.wait()
    assert set(h.arrows()) == {("Obesity", "Type 2 diabetes"), ("Smoking", "Type 2 diabetes")}
    assert "1 node and 2 arrows. 2 names were there already." in h.said[-1]
    clip.setText("Sleep")
    h.key(Key.Key_V, CTRL, on=h.v.name)                     # a single line is text like any other
    assert h.v.name.text() == "Sleep" and len(h.page) == 4
    h.v.name.clear()
    # the same through the menu, in a window of its own
    answer(monkeypatch, "Snow > Accident\nIce ?> Accident", None)
    h.v.a_list.trigger()
    assert h.arrows()[("Snow", "Accident")] is True and h.arrows()[("Ice", "Accident")] is False
    h.v.a_list.trigger()                                    # Cancel
    assert len(h.page) == 7
    # copied names can be pasted in another window, arrows as two columns
    h.f.select([h.i("Snow"), h.i("Ice")])
    h.v.a_copy.trigger()
    assert clip.text() == "Snow\nIce"
    h.f.select(links=[h.ln("Snow", "Accident")])
    h.v.a_copy.trigger()
    assert clip.text() == "Snow\tAccident"


def test_undo_in_a_field_with_nothing_typed_is_about_the_page(hand):
    h = hand()
    h.add("Obesity, Smoking > Type 2 diabetes").add("Age")
    e = h.v.name
    e.setFocus()
    e.setText("")
    assert not e.isUndoAvailable()
    QTest.keyClick(e, Key.Key_Z, CTRL)
    h.wait()
    assert h.names() == {"Obesity", "Smoking", "Type 2 diabetes"}
    QTest.keyClicks(e, "abc")
    QTest.keyClick(e, Key.Key_Z, CTRL)                      # something is typed: that is taken back
    h.wait()
    assert h.names() == {"Obesity", "Smoking", "Type 2 diabetes"} and e.text() != "abc"


# ------------------------------------------------------------------ on the page itself

def test_an_arrow_is_dragged_from_the_dot(hand):
    h = hand()
    h.add("Obesity").add("Smoking").add("Type 2 diabetes")
    h.drag(h.dot("Obesity"), "Type 2 diabetes")
    assert h.arrows() == {("Obesity", "Type 2 diabetes"): True} and h.f.sel_links == [h.ln("Obesity", "Type 2 diabetes")] and h.card.what == "link"
    h.drag(h.dot("Smoking"), "Type 2 diabetes", keys=SHIFT)
    assert h.arrows()[("Smoking", "Type 2 diabetes")] is False
    # let go beside everything: a new node at that place
    where = h.empty(0.6, 0.9)
    x, y = h.f.world(where)
    h.drag(h.dot("Obesity"), where)
    h.write("High blood pressure")
    i = h.i("High blood pressure")
    assert h.arrows()[("Obesity", "High blood pressure")] is True and h.picked() == ["High blood pressure"]
    assert abs(h.page.y[i] + BOX_H / 2 - y) < BOX_H and abs(h.page.x[i] - x) < BOX_W
    # let go on itself, taken back with Esc, or nothing typed: nothing happens
    was = logic_of(h.page)
    h.drag(h.dot("Smoking"), "Smoking")
    h.drag(h.dot("Smoking"), "Obesity", let_go=False).key(Key.Key_Escape)
    h.mouse("release", h.at("Obesity"))
    h.drag(h.dot("Smoking"), h.empty()).write("Nothing", enter=False)
    h.wait()
    assert logic_of(h.page) == was and h.f._edit is None
    # the other way round as well: it may stand there while one thinks, and is said
    h.drag(h.dot("Type 2 diabetes"), "Obesity")
    assert h.arrows()[("Type 2 diabetes", "Obesity")] is True and "circle" in h.said[-1] and len(h.f.loop_links()) == 2
    h.f.select(links=[h.ln("Obesity", "High blood pressure")])
    h.wait()
    h.card.b_turn.click()
    h.wait()
    assert ("High blood pressure", "Obesity") in h.arrows() and ("Obesity", "High blood pressure") not in h.arrows()
    h.f.select(links=[h.ln("Type 2 diabetes", "Obesity")])
    h.wait()
    h.card.b_turn.click()                                   # but not twice the same
    h.wait()
    assert h.arrows()[("Type 2 diabetes", "Obesity")] is True and "already" in h.said[-1]


def test_arrows_from_several_nodes_at_once(hand):
    h = hand()
    h.add("Obesity").add("Smoking").add("Age").add("Type 2 diabetes")
    h.click("Obesity").click("Smoking", keys=SHIFT).click("Age", keys=CTRL)
    assert h.picked() == ["Age", "Obesity", "Smoking"] and h.card.what == "many"
    h.drag(h.dot("Smoking"), "Type 2 diabetes")
    assert set(h.arrows()) == {(a, "Type 2 diabetes") for a in ("Obesity", "Smoking", "Age")}
    h.v.a_undo.trigger()                                    # one step
    assert h.arrows() == {}
    # the same from the card
    h.wait()
    h.click("Obesity").click("Smoking", keys=SHIFT)
    h.type(h.card.many_right, "Heart attack")
    h.type(h.card.many_left, "Poverty")
    assert set(h.arrows()) == {(a, "Heart attack") for a in ("Obesity", "Smoking")} | {("Poverty", b) for b in ("Obesity", "Smoking")}


def test_double_click_and_names(hand):
    h = hand()
    where = h.empty(0.4, 0.4)
    h.double(where).write("Obesity")
    assert h.names() == {"Obesity"} and h.picked() == ["Obesity"]
    h.double(h.empty(0.7, 0.4)).write("Smoking > Lung disease")
    assert h.arrows() == {("Smoking", "Lung disease"): True}
    h.double("Obesity").write("Weight")
    assert h.names() == {"Weight", "Smoking", "Lung disease"}
    h.double("Weight").write("smoking")                     # that name is taken
    assert h.names() == {"Weight", "Smoking", "Lung disease"} and "smoking" in h.said[-1].lower()
    h.double(h.empty(0.8, 0.8)).write("weight")             # it is there: go to it
    assert h.picked() == ["Weight"] and len(h.page) == 3 and "already" in h.said[-1]
    h.double("Weight").write("Body weight", enter=False)    # Esc
    assert "Weight" in h.names()
    # a click elsewhere ends the typing and keeps it
    h.double("Weight")
    e = h.f._edit[0]
    e.selectAll()
    QTest.keyClicks(e, "Body weight")
    h.click(h.empty())
    assert "Body weight" in h.names() and h.f._edit is None


def test_keys_that_mean_nothing_in_a_field_do_nothing_to_the_page(hand):
    h = hand()
    h.add("Obesity > Type 2 diabetes")
    h.double("Obesity")
    was = h.page.to_dict()
    e = h.f._edit[0]
    QTest.keyClicks(e, "Overweight")
    for k in (Key.Key_Up, Key.Key_Down, Key.Key_PageUp, Key.Key_F2, Key.Key_Insert):
        QTest.keyClick(e, k)
        h.wait()
        assert h.page.to_dict() == was and h.f._edit[0] is e and e.text() == "Overweight", k
    QTest.keyClick(e, Key.Key_Enter)
    assert h.f._edit is None and "Overweight" in h.names()


def test_moving_with_the_pointer_and_the_keys(hand):
    h = hand()
    h.add("Obesity, Smoking > Type 2 diabetes")
    x, y = h.page.x[:3].copy(), h.page.y[:3].copy()
    h.click("Obesity")
    i = h.i("Obesity")
    h.drag("Obesity", h.at("Obesity") + QPointF(60, 90))
    z = h.f.z
    assert h.page.x[i] == pytest.approx(x[i] + 60 / z, abs=1.5) and h.page.y[i] == pytest.approx(y[i] + 90 / z, abs=1.5)
    assert [h.page.x[k] for k in range(3) if k != i] == [x[k] for k in range(3) if k != i]
    here = h.page.x[i], h.page.y[i]
    h.key(Key.Key_Right).key(Key.Key_Right).key(Key.Key_Down, SHIFT)
    assert (h.page.x[i], h.page.y[i]) == (here[0] + 20, here[1] + 1)
    h.v.a_undo.trigger()                                    # the keys together are one step
    assert (h.page.x[i], h.page.y[i]) == here
    h.v.a_undo.trigger()
    assert (h.page.x[i], h.page.y[i]) == (x[i], y[i])
    # taken back while it is held
    h.drag("Obesity", h.at("Obesity") + QPointF(60, 90), let_go=False).key(Key.Key_Escape)
    h.mouse("release", h.at("Obesity"))
    assert (h.page.x[i], h.page.y[i]) == (x[i], y[i])


def test_everything_stays_in_view_in_a_window_of_another_size(hand):
    """Until somebody moves or zooms the view: then it stays where it was put."""
    h = hand()
    h.add(", ".join(f"Cause {k}" for k in range(1, 40)) + " > The outcome")
    h.v.a_tidy.trigger()
    h.wait()
    for size in ((900, 600), (1010, 700), (800, 560)):       # no larger than any screen
        z = h.f.z
        h.w.resize(*size)
        h.wait()
        assert h.f.all_in_view() and h.f.z != z
    h.v.a_papers.trigger()                                  # the list beside the page takes some of its width
    h.wait()
    assert h.papers.isVisible() and h.f.all_in_view()
    h.f.zoom_by(1.25)
    view = h.f.z, h.f.ox, h.f.oy
    h.w.resize(1300, 800)
    h.wait()
    assert (h.f.z, h.f.ox, h.f.oy) == view


def test_the_page_moves_no_more_than_needed(hand):
    """A box that is partly out of sight, or that the card would cover, comes into the free part of the window. The rest of the
    page goes with it only that far. One that is far away comes to the middle."""
    h = hand(size=(1000, 680))
    h.add("Obesity, Smoking > Type 2 diabetes")
    f, wide = h.f, h.f.width() - h.f.beside
    here = lambda name: (h.at(name).x() - BOX_W / 2 * f.z, h.at(name).y() - BOX_H / 2 * f.z)        # noqa: E731
    f.z, f.ox, f.oy = 1.0, 0.0, 0.0
    place = lambda name, x, y: h.page.move([h.i(name)], x - h.page.x[h.i(name)], y - h.page.y[h.i(name)])     # noqa: E731
    for x, y, to_x, to_y in ((wide - 40, 200, wide - BOX_W - 8, 200), (300, f.height() - 10, 300, f.height() - BOX_H - 8),
                             (-20, 300, 8, 300), (200, 150, 200, 150), (wide + 60, -5, wide - BOX_W - 8, 8)):
        place("Smoking", x, y)
        f.changed()
        f.z, f.ox, f.oy = 1.0, 0.0, 0.0
        h.v._go_to(h.i("Smoking"))
        h.wait()
        assert here("Smoking") == pytest.approx((to_x, to_y), abs=0.5) and h.picked() == ["Smoking"], (x, y)
    place("Smoking", 5000, 3000)
    f.changed()
    h.v._go_to(h.i("Smoking"))
    h.wait()
    assert here("Smoking") == pytest.approx((wide / 2 - BOX_W / 2, f.height() / 2 - BOX_H / 2), abs=0.5)


def test_names_can_be_read_in_small_boxes(hand, monkeypatch):
    """Two hundred nodes in a small window: every box says its name, as much of it as there is room for, and the pointer shows the rest."""
    h = hand(size=(1366, 768))
    names = [f"Rather long name of cause {k} of the outcome" for k in range(1, 200)] + ["Sex"]
    h.v.put_list("\n".join(f"{t}\tThe outcome" for t in names))
    h.f.select()
    h.v.a_tidy.trigger()
    h.wait()
    assert 0.38 <= h.f.z < 0.8 and h.f.all_in_view()
    i, sex = h.i(names[7]), h.i("Sex")
    short, *_rest = h.f._short(i)
    assert short.startswith("Rather long") and short.endswith("…") and h.f._fm3.height() <= BOX_H * h.f.z + 3
    assert h.f._fm3.horizontalAdvance(short) <= BOX_W * h.f.z - 8
    assert h.f._cut(i) and h.f._short(sex)[0] == "Sex" and not h.f._cut(sex)
    was = h.f.grab().toImage()
    h.mouse("move", h.at(names[7]))
    h.wait()
    now = h.f.grab().toImage()
    over = h.at(names[7]) - QPointF(0, BOX_H * h.f.z / 2 + 14)
    assert was != now and now.pixelColor(over.toPoint()) != was.pixelColor(over.toPoint())      # the whole name stands over the box
    # with room again it is written in full, on two lines
    h.f.zoom_by(1.0 / h.f.z)
    assert "".join(h.f._words(i)[1:]).replace("…", "") and not h.f._words(sex)[-1].endswith("…")
    # the numbers and the lock have their place too
    h.v.fit()
    h.page.lock([sex])
    h.f.changed()
    h.f.grab()
    h.v.a_lock.trigger()
    answer(monkeypatch, "Go on without")
    h.v.bring(True)
    h.answers()
    h.v.fit()
    h.wait()
    assert h.v.numbers and h.f.z < 0.8
    text, _state, wide = h.f._short(i)[1:]
    assert text and wide > 0 and h.f._fm3.horizontalAdvance(h.f._short(i)[0]) + wide <= BOX_W * h.f.z - 8
    h.f.grab()


def test_what_it_is_all_about_says_its_whole_name_in_small_boxes(hand):
    h = hand(size=(1366, 768))
    end = "The outcome that all of these lead to"
    h.v.put_list("\n".join(f"Cause {k}\t{end}" for k in range(1, 121)))
    h.f.select()
    h.v.a_tidy.trigger()
    h.wait()
    f, page, i = h.f, h.page, h.i(end)

    def ink(r):
        """How many places in a part of the window are dark."""
        im = f.grab().toImage()
        return sum(im.pixelColor(x, y).lightness() < 110 for x in range(int(r.x()), int(r.right())) for y in range(int(r.y()), int(r.bottom())))
    assert 0.38 <= f.z < 0.8 and f._short(i)[0].endswith("…") and f._above == {i} and not f._cut(i) and f._last_ones().tolist() == [i]
    c = f.screen(float(page.x[i]), float(page.y[i]))
    inside = QRectF(c.x() + 12 * f.z + 2, c.y() + 2, BOX_W * f.z - 12 * f.z - 6, BOX_H * f.z - 4)
    assert ink(QRectF(c.x(), c.y() - 15, 120, 14)) > 40 and ink(inside) == 0        # above its box, and not in it as well
    h.click(end)
    assert f._above == {i} and ink(QRectF(c.x(), c.y() - 15, 120, 14)) > 40 and ink(inside) == 0
    # with a box right above there is no room for it, so it stands in the box as far as it fits
    f.do(page.add, ["Right above"], float(page.x[i]), float(page.y[i]) - ROW)
    h.f.select()
    h.wait()
    f.grab()
    if f.z < 0.8:
        assert f._above == set() and f._cut(i) and ink(QRectF(f.screen(float(page.x[i]), float(page.y[i])) + QPointF(12 * f.z + 2, 2), inside.size())) > 20
    # and with room for whole names nothing stands above
    f.zoom_by(1.0 / f.z)
    f.grab()
    assert f._above == set()


def test_a_page_with_very_many_nodes(hand):
    """All of it is in view, arrows show for what is pointed at, and nothing takes long. (The bar is far above what it takes, for
    a computer that is busy with other tests.)"""
    n = 12_000
    page = Logic("many")
    page.add([f"Thing {k}" for k in range(n)], kinds=[["Lab work", "Diagnoses", "Symptoms"][k % 3] for k in range(n)])
    page.connect([(k, k + 1 + k % 97) for k in range(n - 100)] + [(k, k + 200) for k in range(0, n - 200, 2)])
    page.forget_history()
    net = Network("many")
    net.page = page
    h = hand(net)
    assert h.f.all_in_view() and h.v.count().startswith("Arrows show for the node you point at") and "12,000 nodes" in h.v.count()
    took = {}

    def timed(what, do):
        t = time.perf_counter()
        do()
        h.wait()
        h.f.repaint()
        took[what] = time.perf_counter() - t
    timed("by type", h.v.a_type.trigger)
    assert len(h.page.groups_on()) == 3 and h.f.all_in_view()
    timed("add", lambda: h.add("Something new > Thing 5000"))
    assert h.page.link(h.i("Something new"), h.i("Thing 5000")) >= 0 and h.picked() == ["Something new"]
    for name in ("Something new", "Thing 5000"):
        assert QRectF(h.f.rect()).contains(h.at(name))
    h.f.select()
    h.v._go_to(h.i("Thing 5000"))
    h.f.select()
    h.wait()
    timed("click", lambda: h.click("Thing 5000"))
    assert h.picked() == ["Thing 5000"]
    timed("drag", lambda: h.drag("Thing 5000", h.at("Thing 5000") + QPointF(8, 8)))
    timed("isolate", h.v.isolate)
    assert h.f.focus is not None and h.f.all_in_view() and not h.v.count().startswith("Arrows")
    timed("back", h.v.isolate)
    for _ in range(3):
        timed("undo", h.v.a_undo.trigger)
    assert not h.page.by_type and len(h.page) == n
    timed("lock", h.v.a_lock.trigger)
    assert max(took.values()) < 2.0, took


def test_several_nodes_are_chosen_with_a_box(hand):
    h = hand()
    h.add("Obesity, Smoking, Age > Type 2 diabetes")
    a, b = h.at("Obesity"), h.at("Age")
    s = h.f.scene()
    left = min(h.f.screen(float(s.x[h.i(t)]), float(s.y[h.i(t)])).x() for t in ("Obesity", "Smoking", "Age")) - 20
    top, low = min(a.y(), b.y()) - 40, max(a.y(), b.y()) + 40
    h.drag(QPointF(left, top), QPointF(a.x() + 10, low), keys=SHIFT)
    assert h.picked() == ["Age", "Obesity", "Smoking"]
    h.key(Key.Key_Delete)
    assert h.names() == {"Type 2 diabetes"} and "3 nodes and 3 arrows" in h.said[-1]
    h.v.a_undo.trigger()
    assert len(h.arrows()) == 3
    h.wait()
    h.f.setFocus()
    h.v.a_all.trigger()
    assert len(h.picked()) == 4
    h.click(h.empty())
    assert h.picked() == [] and h.card.what is None and not h.card.isVisible()


def test_moving_and_zooming_the_view_changes_nothing(hand):
    h = hand()
    h.add("Obesity, Smoking > Type 2 diabetes")
    was, edits, x = json.dumps(h.page.to_dict()), h.page.edits, h.f.ox
    h.drag(h.empty(), h.empty() + QPointF(-140, -60))
    assert h.f.ox == pytest.approx(x + 140 / h.f.z, abs=0.5) and h.f.mode is None
    h.f.zoom_by(0.3)
    h.key(Key.Key_Plus).key(Key.Key_Minus)
    h.key(Key.Key_F)
    assert json.dumps(h.page.to_dict()) == was and h.page.edits == edits
    for t in ("Obesity", "Smoking", "Type 2 diabetes"):
        assert h.f.rect().contains(h.at(t).toPoint())


# ------------------------------------------------------------------ the card

def test_the_card_of_a_node(hand):
    h = hand()
    h.add("Obesity, Smoking > Type 2 diabetes > Kidney disease")
    h.click("Type 2 diabetes")
    c = h.card
    assert c.isVisible() and c.what == "node" and c.name.text() == "Type 2 diabetes"
    assert h.rows(c.causes.list) == ["Obesity", "Smoking"] and h.rows(c.effects.list) == ["Kidney disease"]
    assert c.causes.head.text() == "Leads to it (2)" and not c.chance.isVisible() and not c.states.isVisible()
    # a cause and an effect by typing, new or known
    h.type(c.causes.edit, "Age").type(c.causes.edit, "Short sleep, Stress").type(c.effects.edit, "Blindness")
    assert {a for a, b in h.arrows() if b == "Type 2 diabetes"} == {"Obesity", "Smoking", "Age", "Short sleep", "Stress"}
    assert h.arrows()[("Type 2 diabetes", "Blindness")] is True and h.picked() == ["Type 2 diabetes"]
    assert h.page.x[h.i("Age")] < h.page.x[h.i("Type 2 diabetes")] < h.page.x[h.i("Blindness")]
    # the cross takes the arrow away and leaves the node
    h.row(c.causes.list, "Stress", cross=True)
    assert ("Stress", "Type 2 diabetes") not in h.arrows() and "Stress" in h.names() and "Stress" not in h.rows(c.causes.list)
    # its name and its type
    c.name.setFocus()
    c.name.selectAll()
    h.type(c.name, "Diabetes, type 2")
    assert "Diabetes, type 2" in h.names() and h.picked() == ["Diabetes, type 2"]
    c.name.setFocus()
    c.name.selectAll()
    h.type(c.name, "Obesity")                               # taken: it stays as it was
    assert "Diabetes, type 2" in h.names() and c.name.text() == "Diabetes, type 2" and "Obesity" in h.said[-1]
    k = c.kind.findData("Diagnoses")
    c.kind.setCurrentIndex(k)
    c.kind.activated.emit(k)
    h.wait()
    assert h.page.type_of(h.i("Diabetes, type 2")) == "Diagnoses"
    # a row opens its arrow, and the arrow leads back
    h.row(c.causes.list, "Smoking")
    assert c.what == "link" and h.f.sel_links == [h.ln("Smoking", "Diabetes, type 2")]
    c.end_b.click()
    h.wait()
    assert h.picked() == ["Diabetes, type 2"]
    c.b_delete.click()
    h.wait()
    assert "Diabetes, type 2" not in h.names() and c.what is None


def test_the_card_does_not_hide_what_it_is_about(hand):
    h = hand(size=(1000, 640))
    h.add("Obesity, Smoking, Age > Type 2 diabetes")
    h.v.a_tidy.trigger()

    def hidden(name) -> bool:
        return h.card.isVisible() and h.card.geometry().adjusted(-2, -2, 2, 2).contains(h.f.mapTo(h.v, h.at(name).toPoint()))
    # a page that fits beside the card is shown beside it
    for name in ("Type 2 diabetes", "Obesity"):
        h.click(name)
        assert h.card.isVisible() and h.card.x() > h.v.width() / 2 and not any(hidden(n) for n in h.names()), name
    # where the card would lie: it goes to the other side, so that a double click still meets the box
    where = QPointF(h.f.width() - 150, 60)
    h.click(h.empty())
    h.drag("Smoking", where, let_go=False)
    assert not h.card.isVisible()                           # out of the way during the drag
    h.mouse("release", where)
    h.wait()
    assert h.card.isVisible() and h.card.x() < h.v.width() / 3 and not hidden("Smoking")
    n = len(h.page)
    h.double("Smoking")
    h.write("Tobacco")
    assert "Tobacco" in h.names() and len(h.page) == n
    # it does not jump away under somebody who types in it
    h.type(h.card.causes.edit, "Stress", enter=False)
    h.f.ox += 400
    h.card.fit()
    assert h.card.x() < h.v.width() / 3
    QTest.keyClick(h.card.causes.edit, Key.Key_Return)
    h.wait()
    assert ("Stress", "Tobacco") in h.arrows()
    h.click(h.empty(0.6, 0.9))
    h.click("Obesity")
    assert h.card.x() > h.v.width() / 2


def test_lines_are_equally_thick_at_every_scaling(hand, tmp_path, monkeypatch):
    """Windows shows everything at 125 or 150 % on many screens. A line is as thick there wherever it runs."""
    h = hand(size=(1000, 640))
    h.add("Obesity, Smoking, Age, Stress, Snoring > Type 2 diabetes")
    h.v.a_tidy.trigger()
    h.f.oy += 0.37                                          # and wherever the page stands
    h.f.update()
    a = h.f.screen(float(h.f.scene().right[h.i("Obesity")]) + 12, 0).x()
    for scale in (1.0, 1.25, 1.5, 1.75, 2.0):
        im = h.f.image(scale).toImage()
        runs_, x = [], int(a * scale)
        was = None
        for y in range(im.height()):                        # down along the arrows that leave the boxes, one under the other
            dark = im.pixelColor(x, y).lightness() < 215
            if dark and not was:
                runs_.append(0)
            if dark:
                runs_[-1] += 1
            was = dark
        assert len(runs_) == 5 and set(runs_) == {max(1, int(scale + 0.5))}, (scale, runs_)


def test_one_of_their_own_types(hand, monkeypatch):
    h = hand()
    h.add("Rain, Snow > Late bus")
    answer(monkeypatch, "Weather", None)
    h.click("Rain").click("Snow", keys=SHIFT)
    box = h.card.many_kind
    last = box.count() - 1
    assert box.itemText(last) == "Another type…"
    box.setCurrentIndex(last)
    box.activated.emit(last)
    h.wait()
    assert h.page.type_of(h.i("Rain")) == h.page.type_of(h.i("Snow")) == "Weather" and h.page.type_of(h.i("Late bus")) != "Weather"
    assert h.card.many_kind.currentData() == "Weather"
    h.click("Late bus")
    box = h.card.kind
    assert box.findData("Weather") >= 0
    box.setCurrentIndex(box.count() - 1)
    box.activated.emit(box.count() - 1)                     # Cancel: as before
    h.wait()
    assert box.currentData() == (h.page.type_of(h.i("Late bus")) or "")


def test_the_card_of_an_arrow(hand):
    h = hand()
    h.add("Obesity, Smoking > Type 2 diabetes")
    h.click(h.on("Obesity", "Type 2 diabetes"))
    c = h.card
    assert c.what == "link" and (c.end_a.text(), c.leads.text(), c.end_b.text()) == ("Obesity", "leads to", "Type 2 diabetes")
    assert c.link_switch.known.isChecked()
    c.link_switch.maybe.click()
    h.wait()
    assert h.arrows()[("Obesity", "Type 2 diabetes")] is False and c.leads.text() == "is suspected to lead to" and c.link_switch.maybe.isChecked()
    c.b_turn.click()
    h.wait()
    assert h.arrows()[("Type 2 diabetes", "Obesity")] is False and c.end_a.text() == "Type 2 diabetes"
    h.v.a_undo.trigger()
    h.wait()
    c.link_switch.known.click()
    h.wait()
    assert h.arrows()[("Obesity", "Type 2 diabetes")] is True
    # two arrows at once
    h.f.select(links=[h.ln("Obesity", "Type 2 diabetes"), h.ln("Smoking", "Type 2 diabetes")])
    h.wait()
    assert c.what == "links" and c.links_head.text() == "2 arrows"
    c.links_switch.maybe.click()
    h.wait()
    assert set(h.arrows().values()) == {False}
    h.row(c.link_list, "Smoking → Type 2 diabetes")
    assert c.what == "link"
    c.b_remove.click()
    h.wait()
    assert set(h.arrows()) == {("Obesity", "Type 2 diabetes")} and c.what is None


def test_a_circle_is_said_and_shown(hand):
    h = hand()
    h.add("Obesity > Type 2 diabetes > Depression")
    h.click("Depression")
    h.type(h.card.effects.edit, "Obesity")
    assert h.arrows()[("Depression", "Obesity")] is True and "circle" in h.said[-1] and len(h.f.loop_links()) == 3
    h.v.a_lock.trigger()
    h.wait()
    assert "circle" in h.said[-1]
    h.v.b_bring.click()                                     # it cannot be calculated: the arrows are shown
    h.wait()
    assert not h.net.nodes and len(h.f.sel_links) == 3 and "circle" in h.said[-1]
    h.v.a_lock.trigger()
    h.f.select(links=[h.ln("Depression", "Obesity")])
    h.wait()
    h.card.link_switch.maybe.click()                        # suspected ones never count, so that is no circle
    h.wait()
    assert not len(h.f.loop_links())


# ------------------------------------------------------------------ confounders

def test_a_confounder_by_clicking(hand):
    h = hand()
    h.add("Obesity, Age > Type 2 diabetes")
    h.v.a_known.trigger()
    assert h.f.trio == {"sure": True, "ends": []} and not h.card.isVisible()
    h.click(h.on("Obesity", "Type 2 diabetes"))
    assert h.f.trio["ends"] == [h.i("Obesity"), h.i("Type 2 diabetes")]
    h.click("Age")
    known = ("Age", frozenset(("Obesity", "Type 2 diabetes")))
    assert h.f.trio is None and h.trios() == {known: True} and h.arrows()[("Age", "Obesity")] is True
    assert h.card.what == "link" and h.rows(h.card.known.list) == ["Age"] and h.card.known.head.text() == "Known confounders (1)"
    # a suspected one that is not on the page yet; the arrow is selected, so only the third thing is asked for
    h.v.a_maybe.trigger()
    assert len(h.f.trio["ends"]) == 2
    h.click(h.empty()).write("Poverty")
    maybe = ("Poverty", frozenset(("Obesity", "Type 2 diabetes")))
    assert h.trios() == {known: True, maybe: False} and h.arrows()[("Poverty", "Obesity")] is False and h.arrows()[("Poverty", "Type 2 diabetes")] is False
    assert h.rows(h.card.maybe.list) == ["Poverty"]
    # each is one step back
    h.v.a_undo.trigger()
    h.wait()
    assert h.trios() == {known: True} and "Poverty" not in h.names()
    h.v.a_undo.trigger()
    h.wait()
    assert h.trios() == {} and ("Age", "Obesity") not in h.arrows()


def test_a_node_that_goes_while_a_confounder_is_picked(hand):
    """Picking begins, then Undo takes one of the two nodes back: there is nothing left to pick for."""
    h = hand()
    h.add("Rain, Snow, Wind")
    h.add("Obesity > Type 2 diabetes")
    h.click(h.on("Obesity", "Type 2 diabetes"))
    h.v.a_known.trigger()
    h.wait()
    assert h.f.trio is not None and not h.card.isVisible()
    h.v.a_undo.trigger()
    h.wait()
    assert h.f.trio is None and h.names() == {"Rain", "Snow", "Wind"}
    h.click("Rain")
    assert h.trios() == {} and h.picked() == ["Rain"] and h.card.what == "node"
    # the same for two nodes without an arrow, one of them deleted with the key
    h.f.select([h.i("Rain"), h.i("Snow")])
    h.v.a_maybe.trigger()
    h.key(Key.Key_Delete)
    assert h.f.trio is None and h.names() == {"Wind"}
    # asked for without an arrow: picking goes on, whatever comes and goes
    h.v.a_known.trigger()
    h.v.a_undo.trigger()
    assert h.f.trio is not None
    h.key(Key.Key_Escape)
    assert h.f.trio is None


def test_the_page_changes_during_a_drag(hand, monkeypatch):
    """A key pressed while the button is held: what the pointer was doing ends, and nothing half done stays."""
    h = hand()
    h.add("Rain > Snow")
    h.add("Wind")
    for grab, keys in (("Wind", CTRL), ("dot", CTRL), ("Rain", CTRL)):
        was = len(h.page)
        h.drag(h.dot("Wind") if grab == "dot" else grab, h.empty(), let_go=False)
        assert h.f.mode in ("move", "wire")
        h.key(Key.Key_Z, keys)
        assert h.f.mode is None and len(h.page) < was or grab == "Rain"
        h.f.grab()
        h.mouse("release", h.empty())
        h.wait()
        h.key(Key.Key_Y, keys)
        assert len(h.page) == was and h.f._drag is None and h.f._edit is None
    QGuiApplication.clipboard().setText("Fog\nHail\nMist > Rain")
    h.drag("Rain", h.empty(), let_go=False)                 # more nodes than there were when the drag began
    h.v.a_paste.trigger()
    h.wait()
    h.f.grab()
    h.mouse("move", h.empty(0.5, 0.9), held=L)
    h.mouse("release", h.empty(0.5, 0.9))
    h.wait()
    assert {"Fog", "Hail", "Mist"} <= h.names() and h.f.mode is None
    while h.page.can_undo():
        h.v.a_undo.trigger()
    assert not len(h.page)


def test_a_confounder_of_two_nodes(hand):
    h = hand()
    h.add("Ice cream").add("Drowning").add("Summer")
    h.v.a_known.trigger()
    h.click("Ice cream").click("Drowning").click("Summer")  # no arrow between the two: two clicks say which they are
    assert h.trios() == {("Summer", frozenset(("Ice cream", "Drowning"))): True}
    assert h.arrows() == {("Summer", "Ice cream"): True, ("Summer", "Drowning"): True}
    # Esc or a right click ends it, and the card is back
    h.click("Summer")
    assert h.card.isVisible()
    h.v.a_known.trigger()
    h.wait()
    assert not h.card.isVisible()
    h.key(Key.Key_Escape)
    assert h.f.trio is None and h.card.isVisible()
    h.v.a_known.trigger()
    h.click(h.empty(), button=R)
    assert h.f.trio is None and len(h.trios()) == 1
    # through the menu of two nodes
    h.add("Heat")
    h.click("Ice cream").click("Drowning", keys=SHIFT)
    h.menu("Add a suspected confounder of the two", "Drowning")
    h.click("Heat")
    assert h.trios()[("Heat", frozenset(("Ice cream", "Drowning")))] is False


def test_confounders_from_the_card(hand):
    h = hand()
    h.add("Obesity, Age, Smoking > Type 2 diabetes").add("Smoking > Obesity")
    h.click(h.on("Obesity", "Type 2 diabetes"))
    c = h.card
    # what leads to both is offered
    assert c.could.isVisible() and h.rows(c.ideas) == ["Smoking"]
    h.row(c.ideas, "Smoking")
    trio = ("Smoking", frozenset(("Obesity", "Type 2 diabetes")))
    assert h.trios() == {trio: False} and h.rows(c.maybe.list) == ["Smoking"] and not c.ideas.isVisible()
    assert h.arrows()[("Smoking", "Obesity")] is True       # that arrow was known, and stays so
    h.row(c.maybe.list, "Smoking")                          # a click turns it into a known one, and back
    assert h.trios() == {trio: True} and h.rows(c.known.list) == ["Smoking"]
    h.type(c.known.edit, "Age, Poverty")
    assert set(h.trios()) == {trio, ("Age", trio[1]), ("Poverty", trio[1])} and h.rows(c.known.list) == ["Age", "Poverty", "Smoking"]
    h.row(c.known.list, "Poverty", cross=True)
    assert set(h.trios()) == {trio, ("Age", trio[1])}
    # the node itself says so
    h.click("Smoking")
    assert c.sides.isVisible() and "Obesity" in c.sides.text() and "Type 2 diabetes" in c.sides.text()
    # and so does the arrow that is a side of the triangle
    h.f.select(links=[h.ln("Smoking", "Obesity")])
    h.wait()
    assert c.leg.isVisible() and "Smoking is a known confounder of" in c.leg.text()
    c.leg.linkActivated.emit(str(h.ln("Obesity", "Type 2 diabetes")))
    h.wait()
    assert h.f.sel_links == [h.ln("Obesity", "Type 2 diabetes")]
    # deleting the third node takes its triangle along; undoing brings both back
    h.click("Age").key(Key.Key_Delete)
    assert set(h.trios()) == {trio}
    h.v.a_undo.trigger()
    assert set(h.trios()) == {trio, ("Age", trio[1])}


def test_a_node_cannot_confound_itself_and_the_same_one_is_not_added_twice(hand):
    h = hand()
    h.add("Obesity, Age > Type 2 diabetes")
    h.click(h.on("Obesity", "Type 2 diabetes"))
    was = logic_of(h.page)
    h.type(h.card.known.edit, "Obesity")
    assert logic_of(h.page) == was and h.said and h.card.known.edit.text() == "Obesity"     # it stays there to be corrected
    h.card.known.edit.clear()
    h.type(h.card.known.edit, "Age").type(h.card.known.edit, "Age").type(h.card.maybe.edit, "Age")
    assert len(h.trios()) == 1


# ------------------------------------------------------------------ one node, groups, types

def test_isolating_and_moving_on(hand):
    h = hand()
    h.add("Obesity, Smoking > Type 2 diabetes > Kidney disease").add("Age > Obesity").add("Rain > Umbrella")
    view = h.f.z, h.f.ox, h.f.oy
    h.click("Type 2 diabetes")
    view = h.f.z, h.f.ox, h.f.oy
    h.card.b_isolate.click()
    h.wait()
    assert h.f.focus is not None and {h.page.names[i] for i in h.f.scene().ids} == {"Obesity", "Smoking", "Type 2 diabetes", "Kidney disease"}
    assert h.card.b_isolate.text() == "Show everything"
    h.click("Obesity")                                      # a neighbor: on to that one
    assert h.f.focus.center == h.i("Obesity") and {h.page.names[i] for i in h.f.scene().ids} == {"Age", "Obesity", "Type 2 diabetes"}
    # it can be worked on meanwhile
    h.type(h.card.causes.edit, "Poverty")
    assert "Poverty" in {h.page.names[i] for i in h.f.scene().ids} and h.f.focus.center == h.i("Obesity")
    x, y = h.page.x.copy(), h.page.y.copy()
    h.drag("Obesity", h.at("Obesity") + QPointF(80, 80))    # an arrangement for looking is not moved around
    assert np.array_equal(x, h.page.x) and np.array_equal(y, h.page.y)
    h.key(Key.Key_Escape)
    assert h.f.focus is None and (h.f.z, h.f.ox, h.f.oy) == pytest.approx(view) and h.picked() == ["Obesity"]
    # double click on a neighbor: moved on once, and no name is being typed over
    h.v.isolate()
    h.wait()
    pos = h.at("Type 2 diabetes")
    h.click(pos)
    h.mouse("double", pos)
    h.mouse("release", pos)
    h.wait()
    assert h.f.focus.center == h.i("Type 2 diabetes") and h.f._edit is None
    # the node in the middle goes: everything again
    h.f.select([h.i("Type 2 diabetes")])
    h.key(Key.Key_Delete)
    assert h.f.focus is None and "Type 2 diabetes" not in h.names()


def test_groups(hand):
    h = hand()
    h.add("Obesity, Smoking, Age > Type 2 diabetes")
    h.click("Obesity").click("Smoking", keys=SHIFT)
    h.v.a_group.trigger()
    h.wait()
    h.write("Habits")
    g = h.f.sel_group
    assert g >= 0 and h.page.groups[g]["name"] == "Habits" and h.card.what == "group" and h.card.group_count.text() == "2 nodes"
    assert sorted(h.page.names[i] for i in h.page.members(g)) == ["Obesity", "Smoking"]
    h.card.b_fold.click()
    h.wait()
    assert h.page.groups[g]["folded"] and not h.f.scene().shown[h.i("Obesity")] and h.card.b_fold.text() == "Open"
    # finding a node in a folded group opens it
    h.add("Obesity")
    assert not h.page.groups[g]["folded"] and h.picked() == ["Obesity"]
    # dragged in, dragged out
    fx, fy, fw, fh = h.f.scene().frames[g]
    h.drag("Age", h.f.screen(fx + fw / 2, fy + fh - 8))
    assert h.page.group[h.i("Age")] == g
    h.drag("Age", h.empty())
    assert h.page.group[h.i("Age")] == -1
    # a frame is moved with everything in it
    fx, fy, fw, _fh = h.f.scene().frames[g]
    x, y = h.page.x[h.i("Obesity")], h.page.y[h.i("Obesity")]
    a = h.f.screen(fx + fw * 0.7, fy + 10)
    h.drag(a, a + QPointF(40, 70))
    assert (h.page.x[h.i("Obesity")] - x, h.page.y[h.i("Obesity")] - y) == pytest.approx((40 / h.f.z, 70 / h.f.z), abs=1.5)
    h.f.select(group=g)
    h.wait()
    h.card.group_name.setFocus()
    h.card.group_name.selectAll()
    h.type(h.card.group_name, "Everyday life")
    assert h.page.groups[g]["name"] == "Everyday life"
    h.card.b_members.click()
    h.wait()
    assert h.picked() == ["Obesity", "Smoking"]
    h.v.a_ungroup.trigger()
    assert not h.page.groups_on() and len(h.page) == 4
    # one node is no group
    h.click("Age")
    h.v.a_group.trigger()
    assert not h.page.groups_on() and "Select" in h.said[-1]


def test_by_type_there_and_back(hand):
    h = hand()
    h.add("Obesity, Smoking, Walking, Age, Sex, High blood pressure > Type 2 diabetes")
    h.v.set_type([h.i("Smoking"), h.i("Walking")], "Social history")
    h.v.set_type([h.i("Age"), h.i("Sex")], "Demographics")
    h.wait()
    h.v.a_type.trigger()                                    # a type with a single node needs no frame
    h.wait()
    assert h.page.by_type and h.v.a_type.isChecked() and {"Social history", "Demographics"} <= {h.page.groups[g]["name"] for g in h.page.groups_on()}
    # what is new goes where its type is
    n = len(h.page.groups_on())
    h.add("Alcohol")
    h.v.set_type([h.i("Alcohol")], "Social history")
    h.wait()
    assert h.page.group[h.i("Alcohol")] == h.page.group[h.i("Smoking")] and len(h.page.groups_on()) in (n, n + 1)
    h.v._fill_menu()
    names = [a.text() for a in h.v.menu.actions()]
    assert "Fold every group" in names
    h.v.fold_all(True)
    assert not h.f.scene().shown[h.i("Smoking")]
    h.v.fold_all(False)
    h.v.a_type.trigger()
    h.wait()
    assert not h.page.by_type and not h.page.groups_on() and not h.v.a_type.isChecked()


FIRST = ["Obesity > Type 2 diabetes", "Smoking > Type 2 diabetes", "Age 45 or older, Male > Type 2 diabetes", "Alcohol > Type 2 diabetes",
         "HbA1c > Type 2 diabetes", "High blood pressure > Type 2 diabetes", "Triglycerides > Type 2 diabetes", "Stress > Type 2 diabetes",
         "Statins, Sleep apnea, Fatty liver > Type 2 diabetes", "Shift work, Low education > Type 2 diabetes"]


def frames_of(h) -> dict:
    """Every group with what is in it."""
    return {h.page.groups[g]["name"]: {h.page.names[i] for i in h.page.members(g)} for g in h.page.groups_on()}


def test_by_type_keeps_itself_in_order_while_one_types(hand):
    """The groups come, grow and close up by themselves, everything stays in view, and one step back takes back all of it."""
    h = hand()
    h.v.a_type.trigger()                                    # on the empty page already
    h.wait()
    assert h.page.by_type and h.v.a_type.isChecked()
    was = [state(h.page)]
    for text in FIRST:
        h.add(text)
        nothing_covered(h.page)
        assert h.f.all_in_view(), text
        was.append(state(h.page))
    assert h.page.tidied and h.page.names[h.page.center()] == "Type 2 diabetes"
    assert frames_of(h) == {"Social history": {"Smoking", "Alcohol", "Stress", "Shift work", "Low education"}, "Demographics": {"Age 45 or older", "Male"},
                            "Lab work": {"HbA1c", "Triglycerides"}, "Diagnoses": {"Obesity", "Sleep apnea", "Fatty liver"}}
    for want in reversed(was[:-1]):
        h.v.a_undo.trigger()
        h.wait()
        assert state(h.page) == want
    for want in was[1:]:
        h.v.a_redo.trigger()
        h.wait()
        assert state(h.page) == want
    # taken away: the group closes up, and one that is left with a single node goes
    h.click("Male").key(Key.Key_Delete)
    nothing_covered(h.page)
    assert "Demographics" not in frames_of(h) and h.page.group[h.i("Age 45 or older")] == -1
    h.v.a_undo.trigger()
    assert state(h.page) == was[-1]


def test_a_node_goes_into_another_group_and_the_page_stays_in_order(hand):
    h = hand()
    h.v.a_type.trigger()
    for text in FIRST:
        h.add(text)
    h.v.fit()
    was, g = state(h.page), int(h.page.group[h.i("Smoking")])
    fx, fy, fw, fh = h.f.scene().frames[g]
    h.drag("Obesity", h.f.screen(fx + fw / 2, fy + fh - 6))
    assert h.page.type_of(h.i("Obesity")) == "Social history" and "Obesity" in frames_of(h)["Social history"] and h.page.tidied
    nothing_covered(h.page)
    h.v.a_undo.trigger()                                    # one step, with all that made room
    assert state(h.page) == was
    # moved to a free place it stays there, and the rest does not move for what comes next
    h.drag("HbA1c", h.empty())
    assert not h.page.tidied
    at = {h.page.names[i]: (float(h.page.x[i]), float(h.page.y[i])) for i in h.page.live().tolist()}
    h.add("Sex > Type 2 diabetes")
    moved = {name for name, p in at.items() if (float(h.page.x[h.i(name)]), float(h.page.y[h.i(name)])) != p}
    assert moved <= frames_of(h)["Demographics"] and not h.page.tidied
    h.v.a_tidy.trigger()
    assert h.page.tidied and "HbA1c" in frames_of(h)["Lab work"]
    nothing_covered(h.page)


def test_boxes_go_to_their_new_places_before_ones_eyes(hand):
    from dwm.gui import field as F
    from dwm.gui.document import settings
    h = hand()
    settings().setValue("motion", "on")
    for text in FIRST:
        h.add(text)
    h.until(lambda: h.f._glide is None)
    before = h.f.scene()
    h.v.a_type.trigger()
    assert h.f._glide is not None and h.f._glide[0] is before
    now = h.f.scene()                                       # what is under the pointer is where it will stand
    i = h.i("Obesity")
    assert (now.x[i], now.y[i]) == (h.page.x[i], h.page.y[i]) != (before.x[i], before.y[i]) and h.f.hit(h.at("Obesity")) == ("node", i)
    # half way: every box is between where it was and where it goes, and nothing on the page is touched
    kept = state(h.page)
    half = F.Scene(h.page, None, None, (before, 0.5))
    ids = h.page.live()
    assert np.allclose(half.x[ids], (before.x[ids] + now.x[ids]) / 2) and np.allclose(half.y[ids], (before.y[ids] + now.y[ids]) / 2)
    h.f.grab()
    assert h.f.scene() is now and state(h.page) == kept
    h.until(lambda: h.f._glide is None, 5)
    there = h.f.grab().toImage()
    h.f._glide = None
    h.f.refresh()
    assert there == h.f.grab().toImage()                    # and it ends with the true picture
    h.v.a_type.trigger()
    assert h.f._glide is not None
    h.click("Smoking")                                      # a click does not wait for it
    assert h.f._glide is None and h.picked() == ["Smoking"]
    settings().setValue("motion", "off")
    h.v.a_type.trigger()
    assert h.f._glide is None


def test_supposing_something_is_known(hand):
    h = hand()
    h.add("Obesity > Type 2 diabetes > Thirst").add("Rain > Umbrella")
    h.menu("Suppose it is known", "Obesity")
    told = h.f.told()
    assert {h.page.names[i] for i in np.flatnonzero(told)} == {"Type 2 diabetes", "Thirst"} and "2 other nodes" in h.said[-1]
    h.menu("Suppose it is known", "Umbrella")
    assert {h.page.names[i] for i in np.flatnonzero(h.f.told())} == {"Type 2 diabetes", "Thirst", "Rain"}
    h.menu("Suppose nothing is known", h.empty())
    assert h.f.told() is None or not h.f.told().any()


# ------------------------------------------------------------------ the list of papers

def test_connections_are_picked_from_a_file(hand, tmp_path, monkeypatch):
    h = hand()
    path = list_file(tmp_path)
    h.v.a_papers.trigger()
    h.wait()
    assert h.papers.isVisible() and h.papers.start.isVisible() and h.v.a_papers.isChecked()
    files(monkeypatch, open_=["", path])
    b = next(b for b in h.papers.start.findChildren(QAbstractButton) if b.isVisible())
    b.click()                                               # the file window is closed again: nothing
    assert h.papers.net is None and h.papers.start.isVisible()
    b.click()
    h.wait()
    rows = [(r[0], r[1]) for r in h.papers.list.model_.rows]
    assert len([r for r in rows if r[0] == "offer"]) == len(LIST) and ("offer", "Obesity → Type 2 diabetes") in rows
    assert h.papers.file.toolTip() == "papers" and not h.papers.start.isVisible() and h.papers.b_change.isVisible()
    assert not len(h.page)
    h.tick("Obesity → Type 2 diabetes")
    assert h.arrows() == {("Obesity", "Type 2 diabetes"): True} and h.card.what == "link" and h.card.paper.text() == "2 papers"
    assert h.papers.lower.isVisible() and h.papers.title.text() == "Obesity → Type 2 diabetes" and len(h.papers.studies.papers) == 2
    h.tick("Obesity → Type 2 diabetes")                     # and off again, with the nodes that hung on nothing else
    assert not len(h.page)
    # a whole kind at once
    head = next(r[1] for r in rows if r[0] == "head" and r[1].startswith("Direct"))
    of_it = next(r[2] for r in h.papers.list.model_.rows if r[1] == head)
    h.tick(head)
    assert len(h.arrows()) == len(of_it) and set(h.arrows().values()) == {True}
    h.tick(head)
    assert not len(h.page)
    # what nobody is sure of comes in as suspected
    h.tick("Short sleep → Type 2 diabetes")
    assert h.arrows() == {("Short sleep", "Type 2 diabetes"): False}
    # find one
    h.type(h.papers.find, "smok", enter=False)
    assert [r[1] for r in h.papers.list.model_.rows if r[0] == "offer"] == ["Smoking → Type 2 diabetes"]
    h.tick("Smoking → Type 2 diabetes")
    h.papers.find.clear()
    assert set(h.arrows()) == {("Short sleep", "Type 2 diabetes"), ("Smoking", "Type 2 diabetes")}
    # the page and the list go together: an arrow deleted on the page is no longer ticked, one drawn there is
    h.f.select(links=[h.ln("Smoking", "Type 2 diabetes")])
    h.key(Key.Key_Delete)
    o = {(o.a, o.b): o for o in h.papers.offers}
    assert not h.papers.ticked(o[("Smoking", "Type 2 diabetes")])
    h.add("Obesity > Type 2 diabetes")
    assert h.papers.ticked(o[("Obesity", "Type 2 diabetes")])
    # a click on an arrow shows its papers
    h.click(h.on("Short sleep", "Type 2 diabetes"))
    assert h.papers.title.text() == "Short sleep → Type 2 diabetes"
    h.v.a_papers.trigger()
    assert not h.papers.isVisible() and not h.v.a_papers.isChecked()


def test_what_papers_adjusted_for_is_offered_as_a_confounder(hand, tmp_path):
    h = hand()
    h.v.load_papers(list_file(tmp_path))
    h.wait()
    h.tick("Obesity → Type 2 diabetes")
    rows = {r[0]: r for r in h.card.ideas.rows}
    assert set(rows) == {"Smoking", "Age"} and "adjusted for in 2 papers" in rows["Smoking"][2] and "1 paper" in rows["Age"][2]
    h.row(h.card.ideas, "Smoking")
    assert h.trios() == {("Smoking", frozenset(("Obesity", "Type 2 diabetes"))): False}
    assert "Smoking" not in h.rows(h.card.ideas) and h.rows(h.card.maybe.list) == ["Smoking"]


def test_papers_that_say_bmi_mean_the_node_called_bmi(hand, tmp_path):
    """Two nodes that papers write about in the same words: the one whose name holds those words is meant, and not the arrow's own."""
    end = "Type 2 diabetes"
    said = ["Age, body mass index", "Age, BMI, sex", "BMI", "obesity"]
    papers = lambda k: [paper(f"Example {k}{i}", "OR", "1.4 (1.1-1.8)", adjustment=t) for i, t in enumerate(said)]         # noqa: E731
    rows = [(name, end, papers(name[0])) for name in ("Body fat share", "High body weight (BMI)", "Smoking", "Age")]
    h = hand()
    h.v.load_papers(list_file(tmp_path, rows, {}))
    h.wait()
    for name, others in (("Smoking", {"High body weight (BMI)": 4, "Age": 2}), ("High body weight (BMI)", {"Age": 2}),
                         ("Body fat share", {"High body weight (BMI)": 4, "Age": 2})):
        assert dict(h.v._adjusted(next(o for o in h.papers.offers if o.a == name))) == others, name


def test_a_file_that_is_no_list_is_refused(hand, tmp_path, monkeypatch):
    h = hand()
    asked = answer(monkeypatch, "OK", "OK")
    bad = tmp_path / "broken.dwm"
    bad.write_bytes(b"not a network")
    assert not h.v.load_papers(str(bad)) and "broken.dwm" in asked[0]
    lone = Network("Lone")
    lone.add_node(None, "A")
    IO.save(lone, str(tmp_path / "lone.dwm"), companion=False)
    assert not h.v.load_papers(str(tmp_path / "lone.dwm")) and h.papers.net is None and not h.page.extra.get("papers")


def test_a_list_that_is_opened_as_a_file_gets_an_empty_page_beside_it(hand, tmp_path):
    from dwm.gui.mainwindow import WINDOWS
    path = list_file(tmp_path)
    net = IO.load(path)
    before = len(WINDOWS)
    h = hand(net, path=path)
    was = same(net)
    assert not h.w.playing() and len(WINDOWS) == before + 2
    other = WINDOWS[-1]
    first = h.w
    h.take(other)
    assert h.w.playing() and not len(h.page) and h.papers.isVisible() and len(h.papers.offers) == len(LIST)
    h.tick("Obesity → Type 2 diabetes")
    first.a_play.trigger()                                  # once more: the same window, not another
    h.wait()
    assert len(WINDOWS) == before + 2 and len(h.arrows()) == 1 and same(net) == was


def test_a_list_made_to_pick_from_opens_on_an_empty_page(hand, tmp_path):
    """It says where one decides, so there is nothing to look at on the canvas. The file itself is never written to."""
    from dwm.gui.mainwindow import WINDOWS
    net = list_of(LIST, SHARES)
    net.settings[CH.SETTING] = "Decide - v*.xlsx"
    for name in ("papers.dwm", "papers.xlsx"):
        IO.save(net, str(tmp_path / name), companion=False)
    path = str(tmp_path / "papers.dwm")
    was = open(path, "rb").read()
    h = hand()
    h.v.leave()
    h.wait()
    before = len(WINDOWS)
    assert not h.w.playing() and h.w.open_path(path) is h.w     # in the empty window
    h.wait()
    assert h.w.playing() and not len(h.page) and h.papers.isVisible() and len(h.papers.offers) == len(LIST) and h.w.doc.path is None
    assert h.w.open_path(path) is h.w and len(WINDOWS) == before
    h.wait()
    h.tick("Obesity → Type 2 diabetes")
    w = h.w.open_path(str(tmp_path / "papers.xlsx"))            # there is something on the page now: another window
    h.wait()
    assert w is not h.w and len(WINDOWS) == before + 1 and w.playing() and not len(w.playground.page) and len(w.playground.papers.offers) == len(LIST)
    assert len(h.arrows()) == 1 and open(path, "rb").read() == was
    del net.settings[CH.SETTING]
    IO.save(net, str(tmp_path / "plain.dwm"), companion=False)
    w = h.w.open_path(str(tmp_path / "plain.dwm"))
    h.wait()
    assert not w.playing() and len(w.doc.net.nodes) == len(net.nodes)       # any other network opens as it is


# ------------------------------------------------------------------ the lock

def test_nothing_changes_on_a_locked_page(hand, tmp_path):
    h = hand()
    h.v.load_papers(list_file(tmp_path))
    h.add("Obesity, Smoking > Type 2 diabetes").add("Age")
    h.click(h.on("Obesity", "Type 2 diabetes"))
    h.type(h.card.known.edit, "Smoking")
    h.v.a_lock.trigger()
    h.wait()
    was = logic_of(h.page)
    assert h.page.locked_all and h.v.b_bring.isVisible() and h.v.a_lock.text() == "Unlock" and not h.v.a_known.isEnabled()
    c = h.card
    assert not c.link_switch.isVisible() and not c.known.edit.isVisible() and not c.b_turn.isVisible() and not c.b_remove.isVisible()
    # typing only finds
    h.add("Something new").add("Obesity > Something")
    assert logic_of(h.page) == was
    h.v.name.clear()
    h.add("Smoking")
    assert h.picked() == ["Smoking"]
    assert c.name.isReadOnly() and not c.kind.isEnabled() and not c.causes.edit.isVisible() and not c.b_delete.isVisible() and not c.b_lock.isVisible()
    # neither the keys, nor the pointer, nor the list
    h.key(Key.Key_Delete)
    h.click(h.on("Obesity", "Type 2 diabetes")).key(Key.Key_Delete)
    s = h.f.scene()
    dot = h.f.screen(float(s.x[h.i("Age")]) + BOX_W, float(s.y[h.i("Age")]) + BOX_H / 2)
    h.drag(dot + QPointF(-3, 0), "Obesity")
    h.double(h.empty())
    assert h.f._edit is None
    h.double("Smoking")
    assert h.f._edit is None
    h.tick("Family history → Type 2 diabetes")
    QGuiApplication.clipboard().setText("One\nTwo")
    h.v.paste()
    h.v.a_known.trigger()
    h.f.start_trio(True)
    assert h.f.trio is None and logic_of(h.page) == was
    for where in ("Smoking", h.on("Obesity", "Type 2 diabetes"), h.empty()):
        assert not {"Delete", "Rename", "Turn around", "Known", "Only suspected", "Add a node here", "Paste names", "Lock"} & set(h.menu(None, where))
    # it can still be looked at from every side: moved, by type, isolated
    h.v.a_type.trigger()
    h.v.a_type.trigger()
    h.v.a_tidy.trigger()
    h.click("Obesity")
    h.v.isolate()
    h.key(Key.Key_Escape)
    assert logic_of(h.page) == was
    h.v.a_lock.trigger()
    h.wait()
    h.add("Something new")
    assert "Something new" in h.names()


def test_a_single_node_is_locked(hand):
    h = hand()
    h.add("Obesity > Type 2 diabetes > Thirst")
    h.click("Type 2 diabetes")
    h.card.b_lock.click()
    h.wait()
    assert h.page.locked[h.i("Type 2 diabetes")] and h.card.name.isReadOnly() and not h.card.causes.edit.isVisible() and h.card.effects.edit.isVisible()
    was = logic_of(h.page)
    h.key(Key.Key_Delete)
    assert logic_of(h.page) == was and "locked" in h.said[-1].lower()
    h.add("Smoking > Type 2 diabetes")
    assert ("Smoking", "Type 2 diabetes") not in h.arrows() and h.v.name.text() == "Smoking > Type 2 diabetes"
    h.v.name.clear()
    h.click("Type 2 diabetes")
    h.type(h.card.effects.edit, "Tiredness")                # what it leads to is the business of the other node
    assert ("Type 2 diabetes", "Tiredness") in h.arrows()
    h.menu("Unlock", "Type 2 diabetes")
    h.add("Smoking > Type 2 diabetes")
    assert ("Smoking", "Type 2 diabetes") in h.arrows()


# ------------------------------------------------------------------ the real numbers

def bring(h):
    """Lock, and bring in the real numbers."""
    h.v.a_lock.trigger()
    h.wait()
    assert h.v.b_bring.isVisible() and h.v.b_bring.isEnabled()
    h.v.b_bring.click()
    return h.answers()


def first_layer(hand, tmp_path, size=(1480, 900)):
    h = hand(size=size)
    h.v.load_papers(list_file(tmp_path))
    h.wait()
    for t in ("Obesity", "Smoking", "Family history", "Short sleep"):
        h.tick(f"{t} → Type 2 diabetes")
    h.add("Loud neighbors > Type 2 diabetes")
    h.f.select()
    return h.wait()


def test_the_real_numbers_come_in(hand, tmp_path):
    h = first_layer(hand, tmp_path)
    assert not h.v.numbers and not h.v.b_bring.isVisible()
    h.v.a_lock.trigger()
    h.wait()
    h.v.b_bring.click()
    h.answers()
    assert h.v.numbers and not h.v.b_bring.isVisible() and h.w.playing() and not h.v.a_known.isEnabled()
    net = h.net
    assert set(by_name(net)) == h.names() and net.settings[BR.MADE] is True
    assert arrow(net, "Obesity", "Type 2 diabetes").used and arrow(net, "Smoking", "Type 2 diabetes").used
    assert not arrow(net, "Short sleep", "Type 2 diabetes").used and arrow(net, "Short sleep", "Type 2 diabetes").maybe
    # one arrow has no paper: nothing is made up for it, and the card says which
    assert arrow(net, "Loud neighbors", "Type 2 diabetes").basis == G.NOT_KNOWN
    c = h.card
    assert c.what == "told" and "3 of 4" in c.told_line.text() and h.rows(c.missing) == ["Loud neighbors → Type 2 diabetes"]
    # in the boxes: the share of each, "!" where it is not known
    v = {h.page.names[i]: h.v._value(i) for i in h.page.live().tolist()}
    assert v["Obesity"] == ("40.0%", "") and v["Type 2 diabetes"] == ("11.0%", "") and v["Loud neighbors"] == ("!", "missing")
    marks = {k: h.v._mark(h.ln(*k)) for k in h.arrows()}
    assert marks[("Obesity", "Type 2 diabetes")] == "OR 3.0" and marks[("Family history", "Type 2 diabetes")] == "HR 1.7"
    assert marks[("Loud neighbors", "Type 2 diabetes")] == "!" and marks[("Short sleep", "Type 2 diabetes")] == ""
    h.row(c.missing, "Loud neighbors → Type 2 diabetes")
    assert c.what == "link" and "No number yet" in c.paper.text() and c.b_give.isVisible()
    # suppose somebody is obese: a click on the state, and everything follows
    h.click("Obesity")
    yes = h.rows(c.states)[0]
    before = h.v._value(h.i("Type 2 diabetes"))[0]
    h.row(c.states, yes)
    assert h.v._value(h.i("Obesity"))[1] == "set" and h.v._value(h.i("Type 2 diabetes"))[0] != before
    want = chance(net, "Type 2 diabetes", Obesity=by_name(net)["Obesity"].states[0].name)
    assert want > 0.15 and h.v._value(h.i("Type 2 diabetes"))[0] == f"{100 * want:.1f}%"
    h.f.select()
    h.wait()
    assert c.b_clear.isVisible()
    c.b_clear.click()
    h.wait()
    assert not h.net.evidence and h.v._value(h.i("Type 2 diabetes"))[0] == before


def test_many_missing_numbers_are_listed_when_one_asks(hand, tmp_path, monkeypatch):
    """With very many the card is short, so that it does not lie over the answer, and names them when one clicks."""
    net = list_of([(f"Thing {k}", "Late delivery", [paper(f"T{k}", value=2.0)] if k < 3 else []) for k in range(12)], {"Late delivery": 0.1})
    IO.save(net, str(tmp_path / "papers.dwm"), companion=False)
    h = hand()
    h.v.load_papers(str(tmp_path / "papers.dwm"))
    h.v.add_offers(h.papers.offers)
    h.wait()
    bring(h)
    c, line = h.card, h.card.told_line
    assert c.what == "told" and not c.missing.isVisible() and "3 of 12 arrows" in line.text() and ">the other 9</a>" in line.text()
    short = c.height()
    line.linkActivated.emit("them")
    h.wait()
    assert c.missing.isVisible() and len(h.rows(c.missing)) == 9 and c.height() > short + 100
    # from far out, where only the most connected ones say their name, the answer has its number there too
    tags, f = [], h.f
    monkeypatch.setattr(type(f), "_tag", lambda self, p, r, text, color=None: tags.append(text))
    f.zoom_by(0.2)
    f.grab()
    assert tags == ["Late delivery  10.0%"]
    h.v.fit()
    h.row(c.missing, "Thing 7 → Late delivery")
    assert c.what == "link"
    h.f.select()
    h.wait()
    assert c.missing.isVisible()                                # as one left it
    line.linkActivated.emit("them")
    h.wait()
    assert not c.missing.isVisible() and c.height() == short
    # wherever the answer stands, the card does not lie over it
    f, i = h.f, h.i("Late delivery")
    for right in (True, False):
        f.ox = float(h.page.x[i]) - (f.width() - 180 if right else 20) / f.z
        f.oy = float(h.page.y[i]) - 60 / f.z
        h.v.settle()
        h.wait()
        box, card = QRectF(f.screen(float(h.page.x[i]), float(h.page.y[i])), QSizeF(BOX_W * f.z, BOX_H * f.z)), QRectF(c.geometry()).translated(-f.x(), -f.y())
        assert not card.intersects(box) and (card.x() < 100) == right


def test_what_bringing_in_came_to_is_said_in_a_natural_way():
    said = [BR.how_many(n, k) for n, k in ((0, 0), (0, 1), (1, 1), (0, 2), (1, 2), (2, 2), (3, 12), (0, 1200), (1200, 1200))]
    assert said == ["There are no arrows yet, so there are no numbers to bring in.", "The arrow has no number, so it is marked as not known.", "The arrow has a number.",
                    "Neither of the 2 arrows has a number, so they are marked as not known.", "1 of 2 arrows have a number; the other one is marked as not known.",
                    "Both arrows have a number.", "3 of 12 arrows have a number; the other 9 are marked as not known.",
                    "None of the 1,200 arrows has a number, so they are marked as not known.", "All 1,200 arrows have a number."]


def test_the_card_says_what_a_chance_leaves_out(hand, tmp_path):
    """A confounder between two predictors, without a number on the arrow between them: the outcome keeps its chance, and says so."""
    h = first_layer(hand, tmp_path)
    h.menu("Add a known confounder", h.on("Smoking", "Type 2 diabetes"))
    h.click("Obesity")
    assert h.trios() and ("Obesity", "Smoking") in h.arrows()
    bring(h)
    c, t2d = h.card, h.i("Type 2 diabetes")
    assert h.v._value(t2d)[0] == "11.0%"
    h.click("Type 2 diabetes")
    said = c.chance.text()
    assert "Assumes no Loud neighbors: nobody said how common that is." in said and "Leaves out" in said and "Obesity → Smoking" in said
    assert "Loud neighbors → Type 2 diabetes" not in said       # (nobody has loud neighbors here, so its number makes no difference)
    # a finding that would come along that arrow only: the answer waits, and says for what
    h.click("Obesity")
    h.row(c.states, h.rows(c.states)[0])
    assert h.v._value(h.i("Smoking"))[0] == "!" and h.v._value(t2d)[0] not in ("!", "11.0%")
    h.click("Smoking")
    assert c.chance.text() == "It waits for a number: Obesity → Smoking."
    # and with the number it is there
    a = arrow(h.net, "Obesity", "Smoking")
    from dwm.core import linknumbers as K
    K.set_ratio(h.net, a.parent, a.child, {h.net.nodes[a.parent].states[0].name: (2.0, None, None)}, "odds")
    h.w.doc.commit("Type a ratio", "params")
    h.answers()
    assert h.v._value(h.i("Smoking"))[0].endswith("%")
    h.click("Type 2 diabetes")
    assert "Leaves out" not in c.chance.text()


def test_a_share_says_what_it_is_the_share_of(hand, tmp_path):
    """"Traffic 30%" says nothing. In a small box there is room for the number only."""
    net = list_of([(x, "Late delivery", [paper(x, value=2.0)]) for x in ("Traffic", "Rain", "Driver")], {"Traffic": 0.3, "Rain": 0.2, "Driver": 0.4, "Late delivery": 0.1})
    ids = {n.name: n.id for n in net.nodes.values()}
    net.set_states(ids["Traffic"], ["heavy", "light"])
    net.set_states(ids["Driver"], ["new to the route", "not new"])
    IO.save(net, str(tmp_path / "papers.dwm"), companion=False)
    h = hand()
    h.v.load_papers(str(tmp_path / "papers.dwm"))
    h.v.add_offers(h.papers.offers)
    h.wait()
    bring(h)
    assert {x: h.v._value(h.i(x)) for x in h.names()} == {"Traffic": ("heavy 30.0%", ""), "Rain": ("20.0%", ""), "Driver": ("40.0%", ""), "Late delivery": ("10.0%", "")}
    h.f.grab()
    h.f.zoom_by(0.55)
    h.f.grab()
    assert h.f._short(h.i("Traffic"))[1:3] == ("30.0%", "")
    h.click("Traffic")
    h.row(h.card.states, h.rows(h.card.states)[1])              # what was set stands there whole
    assert h.f._short(h.i("Traffic"))[1:3] == ("light", "set") == h.v._value(h.i("Traffic"))


def test_another_paper_can_give_the_number(hand, tmp_path):
    h = first_layer(hand, tmp_path)
    bring(h)
    share = chance(h.net, "Type 2 diabetes")
    h.click(h.on("Obesity", "Type 2 diabetes"))
    c, st = h.card, h.papers.studies
    assert c.paper.text().startswith("OR 3") and "O1" in c.paper.text() and h.papers.used_paper().value == "3.0"
    k = next(k for k, s in enumerate(st.papers) if s.value == "2.0")
    h.click(QPointF(15, k * st.TALL + 15), on=st)           # the mark in front of the other paper
    h.answers()
    assert h.papers.used_paper().value == "2.0" and h.v._mark(h.ln("Obesity", "Type 2 diabetes")) == "RR 2.0"
    assert h.f.sel_links == [h.ln("Obesity", "Type 2 diabetes")] and c.what == "link" and c.paper.text().startswith("RR 2.0")
    yes = by_name(h.net)["Obesity"].states[0].name
    no = by_name(h.net)["Obesity"].states[1].name
    assert chance(h.net, "Type 2 diabetes", Obesity=yes) / chance(h.net, "Type 2 diabetes", Obesity=no) == pytest.approx(2.0, rel=0.12)
    assert chance(h.net, "Type 2 diabetes") == pytest.approx(share, abs=1e-6)          # how common it is comes from its own paper
    # unlocked and locked again with nothing changed: they are the same numbers
    h.v.a_lock.trigger()
    h.wait()
    assert not h.v.numbers and h.f.values is None and not h.v.b_bring.isVisible()
    h.v.a_lock.trigger()
    h.wait()
    assert h.v.numbers and h.f.values is not None
    # another paper picked while it is unlocked: they have to come in again
    h.v.a_lock.trigger()
    h.wait()
    h.click(QPointF(15, (1 - k) * st.TALL + 15), on=st)
    h.v.a_lock.trigger()
    h.wait()
    assert not h.v.numbers and h.v.b_bring.isVisible()
    h.v.b_bring.click()
    h.answers()
    assert h.v._mark(h.ln("Obesity", "Type 2 diabetes")) == "OR 3.0" and h.v.numbers


def test_a_paper_that_does_not_fit_stays_in_the_list_and_gives_no_number(hand, tmp_path):
    from dwm.gui import playpapers as PP
    more = paper("O0", "OR", 9.0, 8.0, 10.0, impact_factor="99", custom={BR.NO_FIT: "per 10 kg more"}, n="2,310 adults", adjustment="nothing",
                 study_type="Follow-up study", population="<b>Adults</b> in one town", comparator="10 kg less", quote="Nine times  as often\n(8 to 10).")
    rows = [(a, b, [more, *(paper(s.citation, s.measure, s.value, s.ci_low, s.ci_high) for s in studies)] if a == "Obesity" else studies, kind)
            for a, b, studies, kind in LIST]
    h = hand()
    h.v.load_papers(list_file(tmp_path, rows))
    h.add("Obesity > Type 2 diabetes")
    bring(h)
    ln = h.ln("Obesity", "Type 2 diabetes")
    h.click(h.on("Obesity", "Type 2 diabetes"))
    st = h.papers.studies
    k = next(k for k, s in enumerate(st.papers) if s.value == "9.0")
    assert len(st.papers) == 3 and k == 2 and h.v._mark(ln) == "OR 3.0"             # first in the ranking, and yet last here and not taken
    under = QPointF(200, k * st.TALL + 30)
    QApplication.sendEvent(st, QMouseEvent(QEvent.Type.MouseMove, under, QPointF(st.mapToGlobal(under)), NB, NB, NM))
    tip = st.toolTip()
    assert "&lt;b&gt;Adults&lt;/b&gt; in one town<br>Compared with: 10 kg less<br>" in tip and "“Nine times as often (8 to 10).”" in tip
    assert PP.facts(st.papers[k]) == "Follow-up study · 2,310 adults · adjusted for: nothing"
    assert PP.facts(paper("X", n="21,306", adjustment="age,\n sex")) == "N = 21,306 · adjusted for: age, sex" and PP.facts(paper("X")) == ""
    opened = []
    h.papers.open_paper = opened.append
    h.click(QPointF(15, k * st.TALL + 15), on=st)           # where the mark of another paper is: here it opens the paper
    h.answers()
    assert opened == [st.papers[k]] and h.v._mark(ln) == "OR 3.0" and h.papers.used_paper().value == "3.0"


def test_a_paper_says_what_it_compared_and_waits_when_it_is_about_some_people(hand, tmp_path, monkeypatch):
    """What was compared stands in its row and on the arrow. A paper about some people only is marked, comes after those about
    everybody, gives no number by itself, and gives it when it is picked."""
    from dwm.gui import playpapers as PP
    sides = "A body mass index of 30 or more, measured at home by a nurse, against one between 18.5 and 25"
    few = paper("O9", "OR", 9.0, 8.0, 10.0, impact_factor="99", custom={BR.ONLY: "people over 80", BR.COMPARED: "Heavy against light"}, comparator="Light")
    odd = paper("O8", "beta", 1.2, impact_factor="98", custom={BR.COMPARED: "Each kilogram more"})
    lone = paper("S9", "OR", 5.0, 4.0, 6.0, custom={BR.ONLY: "people over 80"})
    rows = [("Obesity", "Type 2 diabetes", [few, odd, paper("O1", "OR", 3.0, 2.5, 3.6, custom={BR.COMPARED: sides}), paper("O2", "RR", 2.0, 1.8, 2.2)], "Direct"),
            ("Smoking", "Type 2 diabetes", [lone], "Direct")]
    h = hand()
    h.v.load_papers(list_file(tmp_path, rows))
    h.add("Obesity, Smoking > Type 2 diabetes")
    h.click(h.on("Obesity", "Type 2 diabetes"))
    c, st, ln = h.card, h.papers.studies, h.ln("Obesity", "Type 2 diabetes")
    assert [s.value for s in st.papers] == ["3.0", "2.0", "9.0", "1.2"] and h.papers.used_paper().value == "3.0"
    assert st.tops == [0, 77, 137, 231, 308] and st.height() == 308
    st.grab()

    def tip(k, x=200):
        under = QPointF(x, st.tops[k + 1] - 6)                              # low in its row: a line more moves everything below it
        for at in (QPointF(x, -5), under):
            QApplication.sendEvent(st, QMouseEvent(QEvent.Type.MouseMove, at, QPointF(st.mapToGlobal(at)), NB, NB, NM))
        return st.toolTip()

    assert sides in tip(0) and "Compared with" not in tip(2) and "Heavy against light<br>Only about people over 80<br>" in tip(2)
    assert "Only about" not in tip(0) and tip(2, 15) == "Use the number of this paper" and "Each kilogram more" in tip(3, 15)
    assert PP.whom(few) == "Only about people over 80" and PP.whom(rows[0][2][2]) == ""
    bring(h)
    # the arrow without a paper about everybody has no number, and says what to do
    assert h.v._mark(ln) == "OR 3.0" and h.v._mark(h.ln("Smoking", "Type 2 diabetes")) == "!"
    assert h.rows(c.missing) == ["Smoking → Type 2 diabetes"]
    h.click(h.on("Smoking", "Type 2 diabetes"))
    said = " ".join(c.paper.text().split())
    assert said == "No number yet: its paper is only about people over 80. Pick it if that fits" and h.papers.used_paper() is None
    h.click(QPointF(15, 15), on=st)
    h.answers()
    assert h.v._mark(h.ln("Smoking", "Type 2 diabetes")) == "OR 5.0" and h.papers.used_paper() is st.papers[0]
    assert c.paper.text().split("\n")[2:] == ["Only about people over 80"] and not c.b_give.isVisible()
    # what was compared is on the card in full, in lines that fit
    h.click(h.on("Obesity", "Type 2 diabetes"))
    lines = c.paper.text().split("\n")
    assert lines[0].startswith("OR 3.0") and " ".join(lines[2:]) == sides and len(lines) > 3
    assert all(c.paper.fontMetrics().horizontalAdvance(t) <= c.paper.width() for t in lines) and c.rect().contains(c.paper.geometry())
    h.click(QPointF(15, st.tops[2] + 15), on=st)
    h.answers()
    assert h.v._mark(ln) == "OR 9.0" and c.paper.text().split("\n")[2:] == ["Heavy against light", "Only about people over 80"]
    # the window with everything about a paper says so as well
    from dwm.gui import playground
    said = []
    monkeypatch.setattr(playground, "run_dialog", lambda d: said.append([x.text() for x in d.findChildren(QLabel) if "number in use" in x.text() or "Cannot" in x.text()]))
    for k in (2, 0, 3):
        h.click(QPointF(200, st.tops[k] + 15), on=st)
    assert said == [["This is the number in use"], ["Not the number in use"], ["Cannot be used: no single odds, risk or hazard ratio"]]


def test_the_mark_stays_on_the_paper_whose_number_is_there(hand, tmp_path):
    """Numbers that are on an arrow stay when the file is changed or another file is opened. The list beside it says whose number
    it is: not the one that would come first now, and none when it is from none of these papers."""
    h = first_layer(hand, tmp_path)
    bring(h)
    h.click(h.on("Obesity", "Type 2 diabetes"))
    ln, used = h.ln("Obesity", "Type 2 diabetes"), lambda: getattr(h.papers.used_paper(), "value", None)
    assert used() == "3.0"
    better = paper("O0", "OR", 7.0, 6.0, 8.0, impact_factor="99")
    rows = [(a, b, [better, *(paper(s.citation.split()[2], s.measure, s.value, s.ci_low, s.ci_high) for s in studies)] if a == "Obesity" else studies, kind)
            for a, b, studies, kind in LIST]
    h.v.load_papers(list_file(tmp_path, rows, name="newer.dwm"))
    h.click(h.on("Smoking", "Type 2 diabetes")).click(h.on("Obesity", "Type 2 diabetes"))
    st = h.papers.studies
    assert [s.value for s in st.papers] == ["7.0", "3.0", "2.0"] and used() == "3.0" == h.v._said(h.v.arc(ln))[0].split()[1]
    h.click(QPointF(15, st.tops[0] + 15), on=st)
    h.answers()
    assert used() == "7.0" and h.v._mark(ln) == "OR 7.0"
    # picked while the page is open: marked at once, and in the network when the numbers come in again
    h.v.a_lock.trigger()
    h.wait()
    h.click(QPointF(15, st.tops[2] + 15), on=st)
    assert used() == "2.0" and h.v._said(h.v.arc(ln))[0].startswith("OR 7.0")
    h.v.a_lock.trigger()
    h.wait()
    h.v.b_bring.click()
    h.answers()
    assert used() == "2.0" and h.v._mark(ln) == "RR 2.0"
    # a file that has papers on the same connection, but not this one
    h.v.load_papers(list_file(tmp_path, [("Obesity", "Type 2 diabetes", [paper("X1", "OR", 4.0), paper("X2", "OR", 5.0)])], name="other.dwm"))
    h.click(h.on("Smoking", "Type 2 diabetes")).click(h.on("Obesity", "Type 2 diabetes"))
    assert [s.value for s in st.papers] == ["4.0", "5.0"] and h.papers.used_paper() is None and h.v._mark(ln) == "RR 2.0"


def test_another_ranking_puts_the_papers_in_another_order(hand, tmp_path):
    """The file says how its papers rank. The network takes that over, and from then on what is set there counts, in the list too."""
    old, new = paper("O1", "OR", 2.0, year="1999", impact_factor="80"), paper("O2", "OR", 3.0, year="2024", impact_factor="4")
    lst = list_of([("Obesity", "Type 2 diabetes", [old, new]), ("Smoking", "Type 2 diabetes", [paper("S1", "OR", 1.5), paper("S2", "OR", 1.6, year="2000")])], SHARES)
    lst.settings["ranking"] = {"order": ["year"], "types": []}
    path = str(tmp_path / "list.dwm")
    IO.save(lst, path, companion=False)
    h = hand()
    h.v.load_papers(path)
    h.add("Obesity > Type 2 diabetes")
    h.click(h.on("Obesity", "Type 2 diabetes"))
    st = h.papers.studies
    assert [s.value for s in st.papers] == ["3.0", "2.0"] and h.papers.used_paper().value == "3.0"
    bring(h)
    assert h.net.settings["ranking"] == {"order": ["year"], "types": []} and h.v._mark(h.ln("Obesity", "Type 2 diabetes")) == "OR 3.0"
    from dwm.core import ranking as RK
    RK.set_settings(h.net, ["impact_factor"])
    h.w.doc.commit("Rank studies", "info")
    h.v.settle()
    assert [s.value for s in st.papers] == ["2.0", "3.0"] and h.papers.used_paper().value == "3.0"      # in another place, and still the one in use


def test_unlock_change_and_bring_in_again(hand, tmp_path):
    h = first_layer(hand, tmp_path)
    bring(h)
    was = {n.name: n.id for n in h.net.nodes.values()}
    obese = arrow(h.net, "Obesity", "Type 2 diabetes").sources[0].value
    h.v.a_lock.trigger()
    h.wait()
    assert h.f.values is None and h.v.a_known.isEnabled() and not h.v.b_bring.isVisible()      # the numbers are out of sight
    h.f.select(links=[h.ln("Loud neighbors", "Type 2 diabetes")])
    h.key(Key.Key_Delete)
    h.click("Loud neighbors").key(Key.Key_Delete)
    h.tick("Age → Obesity")
    h.v.a_lock.trigger()
    h.wait()
    assert h.v.b_bring.isVisible() and not h.v.numbers      # they are not those of this page any more
    h.v.b_bring.click()
    h.answers()
    now = {n.name: n.id for n in h.net.nodes.values()}
    assert set(now) == h.names() and all(now[t] == was[t] for t in now if t in was) and "Age" in now
    assert arrow(h.net, "Obesity", "Type 2 diabetes").sources[0].value == obese and arrow(h.net, "Age", "Obesity").used
    assert chance(h.net, "Type 2 diabetes") == pytest.approx(0.11, abs=1e-6)
    assert not h.card.missing.isVisible()


def test_numbers_go_with_the_name_when_a_node_comes_back(hand, tmp_path):
    """The page says what it said when the numbers came in, so they show again. Which node has which is told by the names."""
    h = first_layer(hand, tmp_path)
    bring(h)

    def shown(name):
        h.click(name)
        return h.v._value(h.i(name))[0], h.v._mark(h.ln(name, "Type 2 diabetes")), h.rows(h.card.states)

    was = {t: shown(t) for t in ("Obesity", "Smoking", "Family history")}
    assert was["Obesity"][:2] == ("40.0%", "OR 3.0") and was["Smoking"][:2] == ("20.0%", "OR 1.4")
    kept = same(h.net)
    # deleted, and typed again
    h.v.a_lock.trigger()
    h.click("Smoking").key(Key.Key_Delete)
    assert "Smoking" not in h.names()
    h.add("Smoking > Type 2 diabetes")
    h.v.a_lock.trigger()
    h.wait()
    assert h.v.numbers and {t: shown(t) for t in was} == was
    # two nodes get each other's names
    h.v.a_lock.trigger()
    h.wait()
    for old, name in (("Obesity", "For now"), ("Smoking", "Obesity"), ("For now", "Smoking")):
        h.double(old).write(name)
    assert not h.v.numbers
    h.v.a_lock.trigger()
    h.wait()
    assert h.v.numbers and {t: shown(t) for t in was} == was and same(h.net) == kept
    # what is set on the page is set for the right one, and that one is shown in the network
    h.click("Smoking")
    h.row(h.card.states, h.rows(h.card.states)[0])
    ids = by_name(h.net)
    assert set(h.net.evidence) == {ids["Smoking"].id} and h.v._value(h.i("Smoking"))[1] == "set" and h.v._value(h.i("Obesity"))[1] == ""
    h.v.leave()
    h.wait()
    assert h.w.scene.selected()[0] == [ids["Smoking"].id]
    # two boxes change their names in the network: the page shows what is there under each name
    ids["Smoking"].name, ids["Obesity"].name = "Obesity", "Smoking"
    h.w.doc.commit("Rename", "structure")
    h.w.play()
    h.answers()
    assert h.v.numbers and h.v._mark(h.ln("Smoking", "Type 2 diabetes")) == "OR 3.0" and h.v._value(h.i("Smoking"))[1] == ""


def test_a_node_becomes_another_one_of_the_list(hand, tmp_path):
    """Its new name is on the list too: the arrow then has the number of that one, not of what it was before."""
    h = first_layer(hand, tmp_path)
    h.click("Family history").key(Key.Key_Delete)
    bring(h)
    assert h.v._mark(h.ln("Obesity", "Type 2 diabetes")) == "OR 3.0"
    h.v.a_lock.trigger()
    h.wait()
    h.double("Obesity").write("Family history")
    bring(h)
    assert h.v._mark(h.ln("Family history", "Type 2 diabetes")) == "HR 1.7" and h.v._value(h.i("Family history"))[0] == "30.0%"
    assert "Obesity" not in by_name(h.net) and any("Obesity" in t for t in h.page.extra["report"]["said"])
    h.click(h.on("Family history", "Type 2 diabetes"))
    assert h.card.paper.text().startswith("HR 1.7") and "F1" in h.card.paper.text() and len(h.v.arc(h.ln("Family history", "Type 2 diabetes")).sources) == 1
    # another word for the same thing keeps them
    h.v.a_lock.trigger()
    h.wait()
    h.double("Family history").write("Parents with it")
    bring(h)
    assert h.v._mark(h.ln("Parents with it", "Type 2 diabetes")) == "HR 1.7" and h.v._value(h.i("Parents with it"))[0] == "30.0%"


def test_what_was_typed_in_the_network_stays(hand, tmp_path):
    """A paper somebody added there by hand, and the number it gives, are still there when the page changed and the numbers
    came in again."""
    h = first_layer(hand, tmp_path)
    bring(h)
    h.v.a_back.trigger()
    h.wait()
    doc = h.w.doc
    arc = arrow(doc.net, "Loud neighbors", "Type 2 diabetes")
    s = paper("H1", "OR", 1.25, 1.1, 1.4)
    arc.sources.append(s)
    OP.pick(doc.net, ("arc",) + arc.key, s)
    doc.commit("Number of the arrow", "params")
    h.w.a_play.trigger()
    h.answers()
    assert h.v._mark(h.ln("Loud neighbors", "Type 2 diabetes")) == "OR 1.25"
    assert not h.card.missing.isVisible() and h.card.told_line.text() == "All 4 arrows have a number."
    h.v.a_lock.trigger()
    h.wait()
    h.tick("Age → Obesity")
    bring(h)
    arc = arrow(h.net, "Loud neighbors", "Type 2 diabetes")
    assert [t.citation for t in arc.sources if t.used] == [s.citation] and arc.basis == G.REPORTED
    ids = by_name(h.net)
    assert OP.effect_of(h.net, ids["Loud neighbors"].id, ids["Type 2 diabetes"].id)[0]["v"] == pytest.approx(1.25)
    assert arrow(h.net, "Age", "Obesity").used and not h.v.arc(h.ln("Obesity", "Type 2 diabetes")).basis == G.NOT_KNOWN


def test_what_was_decided_in_excel_goes_on_the_page_with_one_click(hand, tmp_path):
    """The list names the workbook one decides in. Whoever comes back from Excel finds what was marked there, and one click puts it on the page."""
    net, book = list_of(LIST, SHARES), tmp_path / "Decide - v01.xlsx"
    net.settings[CH.SETTING] = "Decide - v*.xlsx"
    IO.save(net, str(tmp_path / "papers.dwm"), companion=False)
    workbook(book, {name: "" for name in ("Obesity", "Smoking", "Short sleep")})
    h = hand()
    h.v.load_papers(str(tmp_path / "papers.dwm"))
    h.wait()
    line = h.papers.b_wanted
    assert not line.isVisible()                                 # nothing is decided yet

    def decide(late, **marks):
        workbook(book, {k.replace("_", " "): v for k, v in marks.items()})
        os.utime(book, (time.time() + late, time.time() + late))
        QApplication.sendEvent(h.w, QEvent(QEvent.Type.WindowActivate))         # back from Excel
        h.wait()
    decide(5, Obesity="Put it in", Smoking="Put it in", Short_sleep="Leave it out", Family_history="Not sure yet", Wind="Put it in")
    assert line.isVisible() and line.text() == "Put in the 2 you chose in Excel" and line.toolTip() == "Smoking\nObesity\nNot in this list: Wind"
    assert not len(h.page)                                      # nothing goes there by itself
    h.click(QPointF(line.width() / 2, line.height() / 2), on=line)
    assert set(h.arrows()) == {("Obesity", "Type 2 diabetes"), ("Smoking", "Type 2 diabetes")} and not line.isVisible()
    h.tick("Smoking → Type 2 diabetes")                         # taken off again by hand
    assert line.text() == "Put in the one you chose in Excel" and line.isVisible()
    line.click()
    h.wait()
    assert len(h.arrows()) == 2 and not line.isVisible()
    h.key(Key.Key_Z, CTRL)
    assert len(h.arrows()) == 1 and line.isVisible()
    # another decision; a workbook that cannot be read at this moment leaves things as they were
    decide(10, Obesity="Put it in", Smoking="Leave it out", Short_sleep="Put it in")
    assert line.toolTip() == "Short sleep" and len(h.arrows()) == 1
    book.write_bytes(b"half of it")
    os.utime(book, (time.time() + 15, time.time() + 15))
    QApplication.sendEvent(h.w, QEvent(QEvent.Type.WindowActivate))
    h.wait()
    assert line.toolTip() == "Short sleep"
    decide(20, Obesity="Put it in")
    assert not line.isVisible() and h.names() == {"Obesity", "Type 2 diabetes"}     # what was put in stays, whatever Excel says later
    # a locked page stays as it is
    decide(25, Short_sleep="Put it in")
    h.v.a_lock.trigger()
    h.wait()
    line.click()
    h.wait()
    assert len(h.arrows()) == 1 and "locked" in h.said[-1]


def test_many_go_on_the_page_at_once_in_order(hand, tmp_path):
    """From the top down in the order of their list; and when they are more than two columns hold, in frames by type."""
    names = [f"{w} {k:02}" for k in range(24) for w in ("Storm", "Road")]
    net = list_of([(x, "Late delivery", [paper(x, value=1.5)]) for x in names] + [("Late start", "Late delivery", [])])
    for n in net.nodes.values():
        n.evidence_type = n.name.split()[0]
    for n in net.nodes.values():                                # in the workbook the roads stand in one line
        if n.evidence_type == "Road":
            net.arcs[(n.id, by_name(net)["Late delivery"].id)].custom[CH.UNDER] = "Roads"
    net.settings[CH.SETTING] = "Decide.xlsx"
    IO.save(net, str(tmp_path / "papers.dwm"), companion=False)
    workbook(tmp_path / "Decide.xlsx", {"Roads": "Put it in", "Storm 03": "Put it in", "Storm 01": "Put it in", "Storm 02": "Put it in"})
    h = hand()
    h.v.load_papers(str(tmp_path / "papers.dwm"))
    h.wait()
    line, page = h.papers.b_wanted, h.page
    assert line.text() == "Put in the 4 you chose in Excel" and "Roads (24)" in line.toolTip().split("\n")
    line.click()
    h.wait()
    order = [o.a for o in h.papers.offers if page.find(o.a) >= 0]
    assert len(order) == 27 and not page.by_type
    at = {x: (-page.x[h.i(x)], page.y[h.i(x)]) for x in order}
    assert sorted(order, key=at.get) == order                   # the nearest column first, each from the top down
    nothing_covered(page)
    h.key(Key.Key_Z, CTRL)
    assert not len(page)
    h.add("Late delivery")
    h.v.add_offers(h.papers.offers)
    h.wait()
    assert len(page) == 50 and page.by_type and {page.groups[g]["name"] for g in page.groups_on()} == {"Storm", "Road"}
    nothing_covered(page)
    assert h.f.all_in_view()
    h.key(Key.Key_Z, CTRL)
    assert h.names() == {"Late delivery"} and not page.by_type and not page.groups_on()
    # the same with a few there already, unless somebody gave one of them its place by hand
    for by_hand in (False, True, "double-click"):
        while page.can_undo():
            h.key(Key.Key_Z, CTRL)
        h.v.add_offers(h.papers.offers[:3])
        h.v.add_offers(h.papers.offers[3:5])
        h.wait()
        assert len(page) == 6 and page.tidied and not page.by_type
        if by_hand is True:
            h.f.do(page.move, [h.i(h.papers.offers[0].a)], -300, 40)
        elif by_hand:
            h.f.do(page.add, ["Somewhere else"], -900, 300)
            h.f.new_node(-900, 400)
            h.write("Here")
        at = {i: (float(page.x[i]), float(page.y[i])) for i in page.live().tolist()}
        h.v.add_offers([o for o in h.papers.offers if page.find(o.a) < 0])
        h.wait()
        assert page.by_type == (not by_hand) and len(page) == 50 + 2 * (by_hand == "double-click")
        assert not by_hand or all((float(page.x[i]), float(page.y[i])) == was for i, was in at.items())
        nothing_covered(page)
        assert by_hand or h.f.all_in_view()


def test_the_file_of_papers_was_changed_meanwhile(hand, tmp_path):
    h = first_layer(hand, tmp_path)
    bring(h)
    assert h.rows(h.card.missing) == ["Loud neighbors → Type 2 diabetes"] and h.card.b_look.isVisible()
    time.sleep(0.02)
    list_file(tmp_path, LIST + [("Loud neighbors", "Type 2 diabetes", [paper("N1", "OR", 1.1, used=True)], "Direct")], dict(SHARES, **{"Loud neighbors": 0.1}))
    os.utime(tmp_path / "papers.dwm", (time.time() + 5, time.time() + 5))
    h.card.b_look.click()
    h.answers()
    assert arrow(h.net, "Loud neighbors", "Type 2 diabetes").sources[0].value == "1.1" and not h.card.missing.isVisible()
    assert h.v._mark(h.ln("Loud neighbors", "Type 2 diabetes")) == "OR 1.1"
    # it is gone: that is said, and nothing is lost
    was = same(h.net)
    os.remove(tmp_path / "papers.dwm")
    h.v.bring()
    h.answers()
    assert same(h.net)["nodes"] == was["nodes"]


def test_the_folder_of_page_and_papers_was_moved(hand, tmp_path, monkeypatch):
    from dwm.core import places
    from dwm.gui.document import settings
    monkeypatch.setattr(places, "_moved", {})
    for d in ("Downloads/Papers", "Downloads/Networks"):
        os.makedirs(tmp_path / d)
    h = hand()
    h.v.load_papers(list_file(tmp_path / "Downloads" / "Papers"))
    h.add("Obesity > Type 2 diabetes")
    h.wait()
    assert h.w._write(str(tmp_path / "Downloads" / "Networks" / "page.dwm"))
    h.w.doc.play_kept()
    os.rename(tmp_path / "Downloads", tmp_path / "Project")
    now = str(tmp_path / "Project" / "Papers" / "papers.dwm")
    h2 = hand()
    h2.take(h2.w.open_path(str(tmp_path / "Project" / "Networks" / "page.dwm")))
    h2.wait()
    assert h2.w.playing() and sorted(h2.page.names) == ["Obesity", "Type 2 diabetes"]
    h2.v.show_list()
    h2.wait()
    assert h2.papers.net is not None and h2.papers.path == now and h2.page.extra["papers"] == now
    # a new page asks for the list that was used last, wherever it is by now
    settings().setValue("play_papers", str(tmp_path / "Downloads" / "Papers" / "papers.dwm"))
    places._moved.clear()
    h3 = hand()
    h3.v.show_list()
    h3.wait()
    assert h3.papers.net is not None and h3.papers.path == now


def test_without_a_file_every_arrow_waits_for_a_number(hand, tmp_path, monkeypatch):
    h = hand()
    h.add("Obesity, Smoking > Type 2 diabetes")
    h.v.a_lock.trigger()
    h.wait()
    asked = answer(monkeypatch, "Cancel", "Go on without")
    h.v.b_bring.click()
    h.wait()
    assert not h.net.nodes and not h.v.numbers and asked == ["Open the file with the papers on these connections: a workbook or a network."]
    h.v.b_bring.click()
    h.answers()
    assert len(h.net.nodes) == 3 and h.v.numbers
    assert h.card.what == "told" and h.card.told_line.text() == "Neither of the 2 arrows has a number, so they are marked as not known."
    assert all(a.basis == G.NOT_KNOWN for a in h.net.arcs.values()) and {h.v._value(i)[0] for i in h.page.live().tolist()} == {"!"}
    # one asks for the file after all
    h2 = hand()
    h2.add("Obesity, Smoking > Type 2 diabetes")
    h2.v.a_lock.trigger()
    answer(monkeypatch, "Open a file…")
    files(monkeypatch, open_=[list_file(tmp_path)])
    h2.v.bring()
    h2.answers()
    assert h2.v.numbers and arrow(h2.net, "Obesity", "Type 2 diabetes").sources[0].value == "3.0"


# ------------------------------------------------------------------ a network that is there already

def test_the_network_one_started_from_is_never_changed(hand):
    from dwm.gui.mainwindow import WINDOWS
    net = real_network()
    was = same(net)
    h = hand(net)
    assert h.names() == set(by_name(net)) and len(h.arrows()) == 4 and not h.v.numbers and h.f.values is None
    h.add("Stress > Type 2 diabetes")
    h.f.select(links=[h.ln("Smoking", "Type 2 diabetes")])
    h.key(Key.Key_Delete)
    h.double("Thirst").write("Great thirst")
    h.v.a_type.trigger()
    h.v.a_lock.trigger()
    h.wait()
    assert same(h.net) == was and not h.w.doc.dirty and h.w.doc.play_dirty
    first, before = h.w, len(WINDOWS)
    h.v.b_bring.click()
    h.answers()
    assert len(WINDOWS) == before + 1 and same(first.doc.net) == was and not first.playground.numbers
    h.take(WINDOWS[-1])
    assert h.w.playing() and h.v.numbers and h.w.doc.dirty
    assert set(by_name(h.net)) == {"Obesity", "Smoking", "Age", "Type 2 diabetes", "Great thirst", "Stress"}
    assert arrow(h.net, "Obesity", "Type 2 diabetes").sources[0].value == "3.0" and arrow(h.net, "Stress", "Type 2 diabetes").basis == G.NOT_KNOWN
    a = arrow(h.net, "Smoking", "Type 2 diabetes")
    assert a is None or not a.used
    # both windows can go on, each with its own page
    h.v.a_lock.trigger()
    h.add("Only here")
    assert "Only here" not in {first.playground.page.names[i] for i in first.playground.page.live()}


def test_what_changes_in_the_network_shows_on_the_page(hand):
    h = hand(real_network())
    h.add("Stress > Type 2 diabetes")
    h.v.a_back.trigger()
    h.wait()
    assert not h.w.playing() and h.w.menuBar().isVisible() and h.w.main_bar.isVisible()
    doc = h.w.doc
    n = doc.net.add_node(None, "Tiredness")
    doc.net.add_arc(by_name(doc.net)["Type 2 diabetes"].id, n.id)
    doc.commit("Add", "structure")
    h.w.a_play.trigger()
    h.wait()
    assert {"Tiredness", "Stress"} <= h.names() and ("Type 2 diabetes", "Tiredness") in h.arrows() and "Stress" not in by_name(doc.net)
    assert "on the page now" in h.said[-1]


def test_going_back_keeps_what_is_selected(hand):
    net = real_network()
    h = hand(net)
    ids = {name: n.id for name, n in by_name(net).items()}
    h.click("Obesity")
    h.key(Key.Key_P, CTRL)
    assert not h.w.playing() and h.w.scene.selected()[0] == [ids["Obesity"]]
    h.w.a_play.trigger()
    h.wait()
    h.click(h.on("Smoking", "Type 2 diabetes"))
    h.v.a_back.trigger()
    h.wait()
    assert not h.w.playing() and h.w.scene.selected()[:2] == ([], [(ids["Smoking"], ids["Type 2 diabetes"])])


def test_the_canvas_behind_the_page_rests(hand):
    """What the canvas still had to do is about the network as it was. It waits while the Playground is open, and it is right
    again afterwards."""
    h = hand(real_network())
    w, doc = h.w, h.w.doc
    ids = {name: n.id for name, n in by_name(doc.net).items()}
    h.v.a_back.trigger()
    h.answers()                                             # a change is marked against the answers before it
    doc.set_evidence(ids["Obesity"], "hard", 0)
    marks = w.scene.changes
    h.until(lambda: len(marks.by_node) > 1)
    other = hand()                                          # another window, which can change the look of this one
    w.a_play.trigger()
    h.wait()
    doc.net = list_of([("Rain", "Wet", [paper("R1", "OR", 2.0, 1.5, 2.5, used=True)], "Direct")], {})
    doc.commit("Something else", "structure")
    h.wait()
    marks.clear()                                           # as the marks do by themselves after a while
    w.scene.settle_labels()
    other.w.set_look("decimals", 1)
    h.wait()
    h.v.a_back.trigger()
    h.answers()
    assert {it.nid for it in w.scene.ctx.items.values()} == set(doc.net.nodes) and not w.scene.asleep
    w.grab()


def test_the_inspector_behind_the_page_catches_up(hand):
    """It does not follow every change while nobody sees it. When one comes back it shows the network as it is."""
    h = hand(real_network())
    w, doc = h.w, h.w.doc
    ids = {name: n.id for name, n in by_name(doc.net).items()}
    h.v.a_back.trigger()
    h.answers()
    w.scene.clearSelection()
    w.scene.ctx.items[ids["Obesity"]].setSelected(True)
    h.wait()
    assert w.inspector.sel[0] == (ids["Obesity"],) and not w.inspector.asleep
    w.a_play.trigger()
    h.wait()
    page = w.inspector.page
    assert w.inspector.asleep
    doc.net.nodes[ids["Obesity"]].name = "Body fat"
    doc.commit("Rename", "structure")
    doc.set_evidence(ids["Smoking"], "hard", 0)
    h.answers()
    assert w.inspector.missed and w.inspector.page is page  # nothing was done yet
    h.v.a_back.trigger()
    h.answers()
    assert not w.inspector.asleep and not w.inspector.missed and w.inspector.page is not page
    assert "Body fat" in {e.text() for e in w.inspector.page.findChildren(QLineEdit)}
    # and one whose node went meanwhile lets go of it
    w.a_play.trigger()
    h.wait()
    doc.net.remove_node(ids["Obesity"])
    doc.commit("Delete", "structure")
    h.answers()
    h.v.a_back.trigger()
    h.answers()
    assert ids["Obesity"] not in w.inspector.sel[0]
    w.grab()


def test_the_error_bars_behind_the_page_rest(hand):
    """To work them out the network is calculated many times. While nobody sees them they wait."""
    h = hand(real_network())
    doc = h.w.doc
    ids = {name: n.id for name, n in by_name(doc.net).items()}
    h.v.a_back.trigger()
    h.answers().until(lambda: doc.bands is not None)
    h.w.a_play.trigger()
    h.wait()
    doc.set_evidence(ids["Smoking"], "hard", 0)
    h.answers()
    QTest.qWait(60)
    assert doc.bands is None and doc._redraws is None
    h.v.a_back.trigger()
    h.answers().until(lambda: doc.bands is not None)
    assert doc.band(ids["Type 2 diabetes"]) is not None


def test_another_network_opens_while_marks_show_what_changed(hand):
    """The marks belong to boxes that are gone by then. (This gave an error before there was a Playground, too.)"""
    h = hand(real_network())
    h.v.a_back.trigger()
    h.answers()
    w = h.w
    for stay in (False, True):
        w.doc.set_evidence(next(n.id for n in w.doc.net.nodes.values() if not n.parents), "hard", 0)
        h.until(lambda: w.scene.changes.by_node)
        if stay:
            w.a_play.trigger()
            h.wait()
        w.doc.load(list_of([("Rain", "Wet", [paper("R1", "OR", 2.0, 1.5, 2.5, used=True)], "Direct")], {"Rain": 0.3, "Wet": 0.4}))
        h.answers()
        assert not w.playing() and not w.scene.changes.by_node and set(w.scene.ctx.items) == set(w.doc.net.nodes)
        w.grab()


def test_start_again_from_the_network(hand, monkeypatch):
    h = hand(real_network())
    h.add("Stress > Type 2 diabetes")
    h.f.select([h.i("Thirst")])
    h.key(Key.Key_Delete)
    asked = answer(monkeypatch, "Cancel", "Start again")
    h.v._fill_menu()
    assert "Start again from the network" in [a.text() for a in h.v.menu.actions()]
    h.v.a_again.trigger()
    assert "Stress" in h.names()
    h.v.a_again.trigger()
    h.wait()
    assert h.names() == set(by_name(h.net)) and len(h.arrows()) == 4 and len(asked) == 2


# ------------------------------------------------------------------ files and windows

def test_a_page_is_saved_and_opened_again(hand, tmp_path, monkeypatch):
    from dwm.gui.mainwindow import MainWindow
    h = first_layer(hand, tmp_path)
    h.click(h.on("Obesity", "Type 2 diabetes"))
    h.type(h.card.known.edit, "Smoking")
    h.click("Smoking")
    h.card.b_lock.click()
    h.v.a_type.trigger()
    h.wait()
    assert h.w.doc.title().endswith("•") and h.w.doc.unsaved
    path = str(tmp_path / "first layer.dwm")
    files(monkeypatch, save=[path])
    h.v.a_save.trigger()
    h.wait()
    assert os.path.exists(path) and not h.w.doc.unsaved and not h.w.doc.title().endswith("•")
    was, page = logic_of(h.page), h.page.to_dict()
    w = MainWindow(IO.load(path), path)
    w.show()
    h2 = Hand.__new__(Hand)
    h2.app, h2.said = h.app, []
    h2.take(w).wait()
    assert w.playing() and logic_of(h2.page) == was and h2.page.by_type and h2.page.locked[h2.i("Smoking")] and not h2.page.can_undo()
    assert h2.papers.isVisible() and len(h2.papers.offers) == len(LIST) and not w.doc.unsaved
    now = h2.page.to_dict()
    assert all(now[k] == page[k] for k in ("names", "x", "y", "group", "from", "to", "groups"))
    # with the numbers in it, too
    bring(h2)
    h2.v.a_save.trigger()
    h2.wait()
    w3 = MainWindow(IO.load(path), path)
    w3.show()
    h3 = Hand.__new__(Hand)
    h3.app, h3.said = h.app, []
    h3.take(w3).answers()
    assert w3.playing() and h3.v.numbers and h3.card.what == "told" and same(h3.net) == same(h2.net)
    assert h3.v._mark(h3.ln("Obesity", "Type 2 diabetes")) == "OR 3.0"


def test_nothing_is_lost_when_a_window_closes(hand, tmp_path, monkeypatch):
    from dwm.gui.mainwindow import WINDOWS
    h = hand()
    asked = answer(monkeypatch, "Cancel", "Save", "Don’t save")
    h.w.close()                                             # nothing on it: no question
    assert h.w not in WINDOWS and not asked
    h = hand()
    h.add("Obesity > Type 2 diabetes")
    h.w.close()
    assert h.w in WINDOWS and len(asked) == 1
    path = str(tmp_path / "kept.dwm")
    files(monkeypatch, save=[path])
    h.w.close()
    assert h.w not in WINDOWS and logic_of(IO.load(path).page)[1] == {("Obesity", "Type 2 diabetes"): True}
    h = hand()
    h.add("Obesity > Type 2 diabetes")
    h.w.close()
    assert h.w not in WINDOWS and len(asked) == 3


def test_what_was_not_saved_is_kept_for_a_crash(hand):
    h = hand()
    h.w.autosave()
    p = h.w._autosave_path()
    assert not os.path.exists(p)
    h.add("Obesity > Type 2 diabetes")
    h.w.autosave()
    assert logic_of(IO.load(p).page)[1] == {("Obesity", "Type 2 diabetes"): True}


def test_a_page_comes_back_after_a_crash(hand, tmp_path, monkeypatch):
    """The program was gone all at once: the next start offers the page, and it opens as a page."""
    from dwm import app as APP
    from dwm.gui import mainwindow as MW
    h = first_layer(hand, tmp_path)
    bring(h)
    h.w.autosave()
    p = h.w._autosave_path()
    left = os.path.join(os.path.dirname(p), "p999999999-1.dwm")     # as if by a copy of the program that is no more
    os.replace(p, left)
    monkeypatch.setattr(QMessageBox, "exec", lambda box: next(b for b in box.buttons() if b.text() == "Recover").click())
    first = hand().w
    _first, opened = APP._recover_autosaves(first)
    h.wait()
    w = MW.WINDOWS[-1]
    assert opened and w is not h.w and w.playing() and w.doc.dirty and not w.doc.path and not os.path.exists(left)
    assert snapshot(w.playground.page) == snapshot(h.page) and w.playground.numbers and same(w.doc.net)["nodes"] == same(h.net)["nodes"]
    asked = answer(monkeypatch, "Cancel")                       # it is nowhere but here: closing asks
    assert not w.close() and len(asked) == 1 and w.isVisible()


def test_the_same_page_opens_in_the_right_window(hand, tmp_path, monkeypatch):
    """New page, open a file, and which window a dialog belongs to."""
    from dwm.gui import mainwindow as MW
    h = hand()
    h.add("Obesity > Type 2 diabetes")
    n = len(MW.WINDOWS)
    h.v.a_new.trigger()
    h.wait()
    assert len(MW.WINDOWS) == n + 1 and MW.WINDOWS[-1].playing() and not len(MW.WINDOWS[-1].playground.page)
    path = str(tmp_path / "real.dwm")
    IO.save(real_network(), path, companion=False)
    files(monkeypatch, open_=[path])
    h.v.a_open.trigger()                                    # this page is not empty: another window, as a page
    h.wait()
    w = MW.WINDOWS[-1]
    assert len(MW.WINDOWS) == n + 2 and w.doc.path == path and w.playing() and len(w.playground.page) == 5 and len(h.page) == 2


def test_the_window_in_front_is_found(hand):
    from dwm.gui import mainwindow as MW
    a, b = hand().w, hand().w
    for w in (a, b, a):
        w.raise_()
        w.activateWindow()
        for _ in range(5):
            QApplication.processEvents()
        if QApplication.activeWindow() is w:                # without a screen no window may come to the front
            assert MW.current_main() is w
    a.close()
    QApplication.processEvents()
    assert MW.current_main() is b


def test_the_page_in_a_dark_window_and_in_a_narrow_one(hand, tmp_path):
    from dwm.gui import theme as T
    h = first_layer(hand, tmp_path, size=(1000, 640))
    tb = h.v.bar
    assert h.v._roomy is False and h.v.name.isVisible() and h.v.name.width() >= 170
    for a in (h.v.a_back, h.v.a_undo, h.v.a_known, h.v.a_maybe, h.v.a_tidy, h.v.a_type, h.v.a_papers, h.v.a_lock):
        b = tb.widgetForAction(a)
        assert b.isVisible() and tb.rect().contains(b.geometry()), a.text()
    assert h.v.b_more.isVisible() and tb.rect().contains(h.v.b_more.geometry())
    h.v.a_lock.trigger()
    h.wait()
    assert h.v.b_bring.isVisible() and tb.rect().contains(h.v.b_bring.geometry()) and tb.rect().contains(h.v.b_more.geometry())
    h.v.a_lock.trigger()
    h.click("Type 2 diabetes")
    assert h.v.rect().contains(h.card.geometry())
    for i in range(30):
        h.page.write(f"Cause {i} > Type 2 diabetes")
    h.f.changed()
    h.wait()
    assert h.v.rect().contains(h.card.geometry()) and h.card.b_delete.isVisible() and h.card.rect().contains(h.card.b_delete.mapTo(h.card, h.card.b_delete.rect().center()))
    corner = lambda: h.f.grab().toImage().pixelColor(3, 3).lightness()                     # noqa: E731
    assert corner() > 200
    h.w.set_look("look_theme", "night")
    try:
        h.wait()
        assert corner() < 90
    finally:
        h.w.set_look("look_theme", T.DEFAULT_THEME)
    h.wait()
    assert corner() > 200


def test_nothing_on_the_bar_slides_out_of_sight(hand, tmp_path):
    """What does not fit on a tool bar is hidden behind its end, and at that end stand Lock, the real numbers and the menu. In a
    window of any width, and with larger letters, the words of the other commands go first, and then the field gives way."""
    h = first_layer(hand, tmp_path)
    tb, v = h.v.bar, h.v

    def fits(shut):
        there = [tb.widgetForAction(a) for a in tb.actions() if a.isVisible() and not a.isSeparator()]
        assert (v.b_bring in there) is shut and v.b_more in there and tb.widgetForAction(v.a_lock) in there
        return all(b.isVisible() and tb.rect().contains(b.geometry()) for b in there)
    words = {}
    for shut in (False, True):
        for wide in (*range(1920, 760, -40), 750, 1500, 1920):
            h.w.resize(wide, 700)
            h.wait()
            assert h.w.width() == wide and fits(shut), (wide, shut)
            words.setdefault(wide, set()).add(v._roomy)
            assert v.name.width() >= (240 if v._roomy else 90)
        v.a_lock.trigger()
        h.wait()
    assert words[1920] == {True} and words[1000] == {False} and all(len(one) == 1 for one in words.values())     # locking changes no other word
    least = min(wide for wide, one in words.items() if True in one)
    old = tb.font()
    try:
        big = tb.font()
        big.setPointSizeF(big.pointSizeF() * 1.4)
        for b in tb.findChildren(QAbstractButton):
            b.setFont(big)
        v.setFont(big)                                      # the window is told that its letters are other ones
        v.a_lock.trigger()
        h.w.resize(least, 700)
        h.wait()
        assert fits(True) and not v._roomy
        h.w.resize(2600, 700)
        h.wait()
        assert fits(True) and v._roomy
    finally:
        v.setFont(old)


def test_a_picture_and_the_guide(hand, tmp_path, monkeypatch):
    h = first_layer(hand, tmp_path)
    files(monkeypatch, save=["", str(tmp_path / "page.png")])
    h.v.a_picture.trigger()
    h.v.a_picture.trigger()
    assert os.path.getsize(tmp_path / "page.png") > 5000
    h.v.a_guide.trigger()
    h.wait()
    assert h.w.dock_guide.isVisible() and h.w.guide.current == "playground" and h.w.playing()


# ------------------------------------------------------------------ anything, in any order

SEEDS = range(*map(int, os.environ.get("DWM_SEEDS", "0:3").split(":")))         # DWM_SEEDS=100:200 for a longer look


def snapshot(page) -> str:
    """Everything that can be undone."""
    return json.dumps({k: v for k, v in page.to_dict().items() if k != "extra"}, sort_keys=True)


class Restless(Hand):
    """A hand that does whatever comes to its mind."""
    words = ["Obesity", "Smoking", "Stress", "Snoring", "Age", "Coffee", "Walking", "Type 2 diabetes", "Thirst", "Rain"]

    def ready(self, rng, monkeypatch, tmp_path):
        self.rng = rng
        from dwm.gui import mainwindow, playcard, playground, widgets

        def dialog(dlg):                                    # whatever is asked: No, or a name
            if isinstance(dlg, QMessageBox):
                for b in dlg.buttons():
                    if b.text().replace("&", "") in ("Cancel", "OK", "Don’t save"):
                        b.click()
                return 0
            for e in dlg.findChildren(QLineEdit):
                e.setText(rng.choice(["Weather", "Habits"]))
            return QDialog.DialogCode.Accepted
        for m in (mainwindow, playcard, playground, widgets):
            if hasattr(m, "run_dialog"):
                monkeypatch.setattr(m, "run_dialog", dialog)
        files(monkeypatch, save=[str(tmp_path / f"p{k}.png") for k in range(100)])
        QGuiApplication.clipboard().setText("Coffee\nTea > Rain\nStress ?> Snoring")
        return self

    def somewhere(self) -> QPointF:
        f, rng, ids = self.f, self.rng, self.f.scene().ids
        if len(ids) and rng.random() < 0.7:
            return self.at(int(rng.choice(ids.tolist())))
        return QPointF(rng.uniform(0, f.width()), rng.uniform(0, f.height()))

    def in_the_card(self):
        c, rng = self.card, self.rng
        if not c.isVisible():
            return
        spots = [b for b in (c.b_lock, c.b_isolate, c.b_delete, c.b_group, c.b_lock_many, c.b_delete_many, c.link_switch.known, c.link_switch.maybe,
                             c.b_turn, c.b_remove, c.links_switch.known, c.links_switch.maybe, c.b_remove_all, c.b_fold, c.b_members, c.b_ungroup,
                             c.end_a, c.end_b, c.b_clear, c.b_look) if b.isVisible() and b.isEnabled()]
        lists = [x for x in (c.causes.list, c.effects.list, c.known.list, c.maybe.list, c.ideas, c.link_list, c.states, c.missing) if x.isVisible() and x.rows]
        fields = [x for x in (c.causes.edit, c.effects.edit, c.known.edit, c.maybe.edit, c.many_left, c.many_right) if x.isVisible()]
        some = [k for k, x in (("b", spots), ("l", lists), ("f", fields)) if x]
        kind = rng.choice(some) if some else ""
        if kind == "b":
            rng.choice(spots).click()
        elif kind == "l":
            x = rng.choice(lists)
            self.row(x, rng.choice(x.rows)[0], cross=rng.random() < 0.3)
        elif kind == "f":
            self.type(rng.choice(fields), rng.choice(self.words))

    def act(self):
        rng, v, f, k = self.rng, self.v, self.f, self.rng.random()
        if k < 0.12:
            self.add(rng.choice(["{}", "{} > {}", "{}, {} > {}", "{} ?> {}"]).format(*[rng.choice(self.words) for _ in range(3)]))
        elif k < 0.30:
            self.click(self.somewhere(), keys=rng.choice([NM, NM, NM, SHIFT, CTRL]))
        elif k < 0.40:
            self.drag(self.somewhere(), self.somewhere(), keys=rng.choice([NM, NM, SHIFT]))
        elif k < 0.46 and len(f.scene().ids):
            i = int(rng.choice(f.scene().ids.tolist()))
            self.drag(self.dot(i), self.somewhere(), keys=rng.choice([NM, SHIFT]))
        elif k < 0.50:
            self.double(self.somewhere())
        elif k < 0.70:
            self.in_the_card()
        elif k < 0.78:
            where = self.somewhere()
            for _ in range(2):                              # the first may only end what was going on
                lines = self.menu(None, where)
            if lines:
                self.menu(rng.choice(lines), where)
        elif k < 0.86:
            rng.choice([v.a_known, v.a_maybe, v.a_tidy, v.a_type, v.a_fit, v.a_group, v.a_ungroup, v.a_isolate, v.a_all, v.a_copy, v.a_papers,
                        v.a_picture]).trigger()
        elif k < 0.90:
            self.key(rng.choice([Key.Key_Delete, Key.Key_Escape, Key.Key_Return, Key.Key_F2, Key.Key_Left, Key.Key_Up, Key.Key_Plus, Key.Key_Minus,
                                 Key.Key_F]))
        elif k < 0.94:
            rng.choice([v.a_undo, v.a_redo]).trigger()
        elif k < 0.96:
            v.a_lock.trigger()
        elif k < 0.97:
            self.there_and_back()
        elif k < 0.98:                                      # something else happens while the button is held
            self.drag(rng.choice([self.somewhere, lambda: self.dot(int(rng.choice(f.scene().ids.tolist())))])() if len(f.scene().ids)
                      else self.somewhere(), self.somewhere(), keys=rng.choice([NM, SHIFT]), let_go=False)
            rng.choice([v.a_undo, v.a_redo, v.a_tidy, v.a_type, v.a_paste, v.a_lock, v.a_isolate, v.a_known, v.a_all, v.a_group]).trigger()
            self.key(rng.choice([Key.Key_Delete, Key.Key_Escape, Key.Key_Left, Key.Key_F]))
            self.mouse("move", self.somewhere(), held=L)
            self.mouse("release", self.somewhere())
        elif self.papers.isVisible() and self.papers.list.model_.rows:
            self.tick(rng.choice(self.papers.list.model_.rows)[1])
        if f._edit is not None:
            self.write(rng.choice(self.words), enter=rng.random() < 0.8)
        return self.wait(2)

    def there_and_back(self):
        """Over to the network, where something is set or selected, and back."""
        w, doc, rng = self.w, self.w.doc, self.rng
        self.v.a_back.trigger()
        self.wait()
        boxes = w.scene.ctx.items
        assert not w.playing() and set(boxes) == set(doc.net.nodes)
        if boxes and rng.random() < 0.7:
            doc.toggle_evidence(rng.choice(sorted(boxes)), 0)
            self.wait()
        if boxes and rng.random() < 0.3:
            w.go_to_node(rng.choice(sorted(boxes)))
            self.wait()
        if rng.random() < 0.3:
            w.grab()
        w.a_play.trigger()
        self.wait()

    def fits(self, step):
        """What stands beside the page is about what is selected on it, and the page can be kept in a file."""
        f, page, v = self.f, self.page, self.v
        ids, links = f.selected(), f.sel_links
        assert all(page.alive[i] for i in ids) and all(page.on[ln] for ln in links), step
        assert f.mode is None and (f.focus is None or page.alive[f.focus.center]), step
        if f.trio is None:
            what = ("group" if f.sel_group >= 0 else "link" if len(links) == 1 and not len(ids) else "links" if links else
                    "node" if len(ids) == 1 else "many" if len(ids) else "told" if v.numbers else None)
            assert (self.card.what, self.card.isVisible()) == (what, what is not None), step
            assert what is None or v.rect().contains(self.card.geometry()), step
        assert v.count() == self.w.count_label.text(), step
        assert (f.values is not None) == v.numbers and v.b_bring.isVisible() == (page.locked_all and not v.numbers), step
        assert snapshot(Logic.from_dict(json.loads(snapshot(page)))) == snapshot(page), step

    def all_the_way(self, action, more) -> str:
        k = 0
        while more():
            assert k < 3000 and action.isEnabled()
            action.trigger()
            self.wait(1)
            k += 1
        return snapshot(self.page)


@pytest.mark.parametrize("seed", SEEDS)
def test_whatever_somebody_does(hand, app, tmp_path, monkeypatch, seed):
    """A few hundred things in any order, on a page that began as a real network: no error, the card says what is selected,
    the network is as it was, and everything can be undone and done again."""
    rng = random.Random(seed)
    net = real_network()
    known = lambda n: {k: v for k, v in same(n).items() if k != "evidence"}              # noqa: E731
    was = known(net)
    h = Restless(app, net, size=rng.choice([(1480, 900), (1100, 700)])).ready(rng, monkeypatch, tmp_path)
    h.v.load_papers(list_file(tmp_path))
    start = snapshot(h.page)
    for step in range(220):
        h.act()
        h.fits(step)
        assert known(h.net) == was, step
    end = h.all_the_way(h.v.a_redo, h.page.can_redo)
    assert h.all_the_way(h.v.a_undo, h.page.can_undo) == start
    assert h.all_the_way(h.v.a_redo, h.page.can_redo) == end


@pytest.mark.parametrize("seed", SEEDS)
def test_a_layer_is_built_in_any_order_and_the_numbers_are_right(hand, app, tmp_path, monkeypatch, seed):
    """From an empty page, with a list of papers beside it, locked, filled, unlocked and changed again and again. Whenever the
    numbers show they are those of the papers on this very page, the same as if it had been filled only once."""
    from dwm.gui.mainwindow import WINDOWS, MainWindow
    rng = random.Random(1000 + seed)
    h = Restless(app).ready(rng, monkeypatch, tmp_path)
    lst = list_of(LIST, SHARES) if rng.random() < 0.6 else list_of(*made_up_list(rng))
    path = str(tmp_path / "list.dwm")
    monkeypatch.setattr("dwm.gui.playground.MANY", rng.choice([3, 38]))
    lst.settings[CH.SETTING] = "Decide.xlsx"
    for a in lst.arcs.values():
        if rng.random() < 0.3:
            a.custom[CH.UNDER] = "Several things"
    listed = {CH.listed_as(lst, o) for o in BR.offers(lst)} | {"Not in the list"}
    IO.save(lst, path, companion=False)
    late = [0]

    def decide():
        """Somebody goes to Excel, decides, saves and comes back."""
        late[0] += 5
        workbook(tmp_path / "Decide.xlsx", {x: rng.choice(("Put it in", "Leave it out", "Not sure yet", "")) for x in sorted(listed)})
        os.utime(tmp_path / "Decide.xlsx", (time.time() + late[0],) * 2)
        QApplication.sendEvent(h.w, QEvent(QEvent.Type.WindowActivate))
        h.wait()
    if rng.random() < 0.5:
        decide()
    h.words = [n.name for n in lst.nodes.values()][:7] + ["Rain", "Noise"]
    h.v.load_papers(path)
    times, called, known = 0, {}, {norm(n.name) for n in lst.nodes.values()}
    for step in range(200):
        page, papers, k = h.page, h.papers, rng.random()
        if k < 0.10 and papers.isVisible():
            h.tick(rng.choice(papers.list.model_.rows)[1])
        elif k < 0.16 and papers.isVisible() and papers.lower.isVisible() and papers.studies.papers:
            h.click(QPointF(15, rng.choice(papers.studies.tops[:-1]) + 15), on=papers.studies)
        elif k < 0.24 and page.locked_all and len(page):
            if h.v.b_bring.isVisible():
                h.v.b_bring.click()
                h.answers()
        elif k < 0.30 and len(page) > 1:
            h.v.a_lock.trigger()
            h.wait()
        elif k < 0.32 and h.net.nodes:
            h.there_and_back()
        elif k < 0.34:
            decide()
        elif k < 0.38 and papers.b_wanted.isVisible():
            line, free = papers.b_wanted, not page.locked_all and not page.locked[page.live()].any()
            h.click(QPointF(line.width() / 2, line.height() / 2), on=line)
            assert not free or not papers.waiting() and all(papers.ticked(o) for o in papers.wanted), step
        else:
            h.act()
        h.fits(step)
        assert WINDOWS[-1] is h.w, step                     # what is made from the page stays in its window
        if h.v.numbers:
            times += 1
            net = h.net
            same_as_page(net, h.page)
            fresh, _rep = BR.fill(Logic.from_dict(h.page.to_dict()), None, IO.load(path), h.v.picks())
            for n in net.nodes.values():
                called.setdefault(n.id, set()).add(norm(n.name))
            if all(norm(n.name) in known or not called[n.id] & known for n in net.nodes.values()):
                assert alike(numbers_of(net), numbers_of(fresh)), step      # (one keeps its papers under a name the file does not know)
            for ln in h.page.links().tolist():              # and what the arrow says is the number of the paper that is marked
                o = papers.offer_of(ln) if papers.net is not None else None
                arc = h.v.arc(ln)
                if o is not None and arc.used and arc.basis != G.NOT_KNOWN:
                    assert h.v._mark(ln) == papers.used_paper(o).short().split(" (")[0] or len(papers.used_paper(o).short()) > 18, step
    if times:
        runs(h.net)
        h.w.doc.path = str(tmp_path / "again.dwm")
        assert h.w.save()
        w = MainWindow()
        w.show()
        w.open_path(shutil.copy(h.w.doc.path, str(tmp_path / "a copy.dwm")))
        h.wait(6)
        assert WINDOWS[-1] is w and not w.doc.dirty
        there, here = same(w.doc.net), same(h.net)
        there.pop("name"), here.pop("name")                 # one without a name is called like its file
        assert w.playing() and snapshot(w.playground.page) == snapshot(h.page) and there == here and w.playground.numbers == h.v.numbers
