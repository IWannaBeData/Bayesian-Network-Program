"""A sweep through the whole window, the way a curious user would go through it, on several networks.

- every command of every menu, with nothing selected, with one node, two nodes, an arrow, a section, everything;
- every entry of every right-click menu (node, arrow, section, canvas);
- every button, box, list, tab and field of the Inspector, for each kind of thing it can show;
- a few hundred random mouse and keyboard actions on the canvas.

After every single step the window must still agree with the network: no error, no box missing or left over on the
canvas, every box where its node says it is, no name box out of place. At the end of each network, undo must take it
all the way back to where it started, and redo all the way forward again.

Dialogs that open are answered by a helper, once with their OK button and once with Cancel. File choosers answer with
a file in a temporary folder; links are not opened. Set DWM_SWEEP=full for a longer random walk.
"""
import json
import os
import random
import re
import sys
import traceback
import zlib

import pytest

from tests.standins import strict

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QEvent, QModelIndex, QPoint, QPointF, QSettings, Qt, QTimer                         # noqa: E402
from PySide6.QtGui import QContextMenuEvent, QDesktopServices, QFocusEvent, QMouseEvent, QWheelEvent                              # noqa: E402
from PySide6.QtTest import QTest                                                                 # noqa: E402
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSpinBox, QApplication,  # noqa: E402
                               QComboBox, QDialog, QDialogButtonBox, QFileDialog, QLineEdit, QMenu,
                               QMessageBox, QPlainTextEdit, QTabBar, QTextEdit, QWidget)

FULL = os.environ.get("DWM_SWEEP") == "full"
L, R_, NB, NM = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier


# ------------------------------------------------------------------ set-up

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
    _close_all(app)
    from dwm.gui.mainwindow import release_clipboard
    release_clipboard()                 # as the program does when it quits (see test_quit.py)


def _close_all(app):
    from dwm.gui import mainwindow as MW
    for w in list(MW.WINDOWS):
        try:
            w.doc.dirty = False
            w.close()
        except RuntimeError:
            pass
    app.processEvents()


def pump(app, n=6, ms=0):
    for _ in range(n):
        app.processEvents()
    if ms:
        QTest.qWait(ms)
        app.processEvents()


class Env:
    """Answers dialogs, file choosers and right-click menus the way the sweep asks."""

    def __init__(self, app, errors, out):
        self.app, self.errors, self.out = app, errors, out
        self.mode = "reject"            # how the next dialog is answered: "accept" (its OK button) or "reject"
        self.menu_pick = None           # which entry of the next right-click menu to choose (None: close it)
        self.menu_len = 0               # how many entries the last right-click menu had
        self.menu_labels = []
        self.urls = []
        self.printed = []               # PDF files that stood in for the printer
        self.dialogs = []               # titles of the dialogs that opened
        self.poked = []                 # controls used inside dialogs
        self._tries = {}
        self._n = 0
        self.timer = QTimer()
        self.timer.setInterval(25)
        self.timer.timeout.connect(self._tick)

    # dialogs: closed from a timer, the way a person would, one at a time
    def _tick(self):
        m = self.app.activeModalWidget()
        if m is None:
            return
        k = id(m)
        n = self._tries.get(k, 0)
        self._tries[k] = n + 1
        if n == 0:
            self.dialogs.append(m.windowTitle())
        if n % 4:
            return                      # give the dialog a moment between attempts
        QTimer.singleShot(0, lambda m=m, n=n: self._answer(m, n))

    def _answer(self, m, n):
        try:
            if not m.isVisible():
                return
            if self.mode == "poke" and n == 0 and not isinstance(m, QMessageBox):
                self._poke_dialog(m)
                if not _alive(m) or not m.isVisible():
                    return
            if self.mode in ("accept", "poke") and n < 8:
                if isinstance(m, QMessageBox):
                    b = m.defaultButton() or next((b for b in m.buttons()
                                                   if m.buttonRole(b) in (QMessageBox.ButtonRole.AcceptRole,
                                                                          QMessageBox.ButtonRole.YesRole)), None)
                    if b is not None:
                        b.click()
                        return
                box = m.findChild(QDialogButtonBox)
                if box is not None:
                    for b in box.buttons():
                        if box.buttonRole(b) in (QDialogButtonBox.ButtonRole.AcceptRole, QDialogButtonBox.ButtonRole.YesRole,
                                                 QDialogButtonBox.ButtonRole.ApplyRole) and b.isEnabled():
                            b.click()
                            return
                for b in m.findChildren(QAbstractButton):
                    if getattr(b, "isDefault", lambda: False)() and b.isEnabled() and b.isVisible():
                        b.click()
                        return
            if isinstance(m, QDialog):
                m.reject()
            else:
                m.close()
        except RuntimeError:
            pass

    def _poke_dialog(self, m):
        """Use the controls inside a dialog, as a person filling it in would, before it is answered."""
        done, steps = set(), 0
        self.mode = "accept"                       # a dialog opened from inside this one is simply answered
        try:
            while steps < 40 and _alive(m) and m.isVisible():
                todo = None
                for wd in _pokeable(m):
                    if isinstance(wd, QAbstractButton) and (isinstance(wd.parentWidget(), QDialogButtonBox) or
                                                            wd.text().replace("&", "") in ("OK", "Cancel", "Close", "Save", "Apply")):
                        continue                   # the buttons that end the dialog are pressed afterwards
                    k = _widget_key(m, wd)
                    if k not in done:
                        todo, key = wd, k
                        break
                if todo is None:
                    break
                done.add(key)
                self.poked.append(f"{m.windowTitle()}: {key}")
                trace(f"    in the dialog {m.windowTitle()}: {key}")
                try:
                    _poke(self, todo, steps)
                except RuntimeError:
                    pass
                except Exception:                  # noqa: BLE001
                    self.errors.append(traceback.format_exc())
                steps += 1
        finally:
            self.mode = "poke"

    # file choosers: a network for "open" and "merge", cases drawn from the network for data files,
    # a picture and a text file for attachments
    window = None

    def open_name(self, parent=None, title="", start="", filt="", *a, **k):
        from dwm import examples, io
        from dwm.core import learn
        t = (title or "").lower()
        self._n += 1
        if "network" in t:
            path = str(self.out / f"open{self._n}.dwm")
            io.save(examples.late_delivery(), path, companion=False)
            return path, filt
        if "data" in t or "cases" in t:
            if self.window is None:
                return "", filt
            try:
                header, rows = learn.generate_cases(self.window.doc.net, 120, seed=self._n, missing=0.1)
            except Exception:                      # noqa: BLE001  (a network that cannot be sampled: no file)
                return "", filt
            if not header:
                return "", filt
            path = str(self.out / f"cases{self._n}.csv")
            learn.write_table(path, header, rows)
            return path, filt
        return "", filt

    def open_names(self, parent=None, title="", start="", filt="", *a, **k):
        png = self.out / "picture.png"
        if not png.exists():
            from dwm import examples
            png.write_bytes(examples._bar_chart_png([0.3, 0.5, 0.2], [(43, 102, 217), (224, 160, 48), (62, 154, 153)]))
            (self.out / "notes.txt").write_text("Example notes (not a real study).", encoding="utf-8")
        return [str(png), str(self.out / "notes.txt")], filt

    def save_name(self, parent=None, title="", start="", filt="", *a, **k):
        m = re.search(r"\*(\.\w+)", filt or "")
        self._n += 1
        ext = m.group(1) if m else os.path.splitext(start or "")[1] or ".txt"
        return str(self.out / f"file{self._n}{ext}"), filt

    # right-click menus: choose the entry the sweep asked for, as a click on it would
    def menu_exec(self, menu, *a, **k):
        acts = []

        def walk(m):
            for act in m.actions():
                if act.isSeparator() or not act.isVisible():
                    continue
                if act.menu() is not None:
                    walk(act.menu())
                elif act.isEnabled():
                    acts.append(act)
        walk(menu)
        self.menu_len = len(acts)
        self.menu_labels = [x.text() for x in acts]
        pick = self.menu_pick
        if pick is None or pick >= len(acts):
            return None
        chosen = acts[pick]
        chosen.trigger()
        return chosen


@pytest.fixture
def env(gui, tmp_path, monkeypatch):
    app, errors = gui
    errors.clear()
    out = tmp_path / "out"
    out.mkdir()
    e = Env(app, errors, out)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", strict(e.save_name))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", strict(e.open_name))
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", strict(e.open_names))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", strict(lambda *a, **k: str(out)))
    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(lambda url: e.urls.append(url) or True))
    # Printing goes to a PDF file in place of a real printer: an accepted print dialog must never send pages to the
    # computer's printer, and on Windows asking for a printer without a screen makes the crash reporter print a
    # "Windows fatal exception" that is handled inside Windows and harmless. (Replacing the classes in
    # PySide6.QtPrintSupport itself is not safe: PySide then crashes when it loads its classes.)
    from PySide6.QtGui import QPdfWriter
    from dwm.gui import extras

    def file_printer(dialog_parent):
        dlg = QDialog(dialog_parent)
        dlg.setWindowTitle("Print")
        e.printed.append(str(out / "printed.pdf"))
        return QPdfWriter(e.printed[-1]), dlg

    monkeypatch.setattr(extras.ReportDialog, "_printer_and_dialog", file_printer)
    # right-click menus: a menu that answers itself (patching QMenu.exec itself does not reach Qt's own method)
    class AnsweredMenu(QMenu):
        def exec(self, *a, **k):
            return e.menu_exec(self, *a, **k)
    import importlib
    for mod in ("mainwindow", "infotabs", "charts", "outline", "tables", "widgets", "canvas", "panels", "inspector",
                "definition", "relation", "evlib", "extras", "datatools", "response", "guide"):
        m = importlib.import_module(f"dwm.gui.{mod}")
        if getattr(m, "QMenu", None) is QMenu:
            monkeypatch.setattr(m, "QMenu", AnsweredMenu)
    from dwm import winshell
    for name in ("desktop_shortcut", "start_menu_shortcut", "register_file_type", "program_shortcut", "pin_hint"):
        if hasattr(winshell, name):
            monkeypatch.setattr(winshell, name, lambda *a, **k: "")
    e.timer.start()
    yield e
    e.timer.stop()
    _close_all(app)


# ------------------------------------------------------------------ networks to sweep

def _big_network():
    """Two hundred nodes in four sections, with a few of each kind of node."""
    from dwm.core.model import Network
    rnd = random.Random(7)
    net = Network("Big sweep")
    ids = []
    for s in range(4):
        sub = net.add_submodel(name=f"Part {s + 1}", x=200 + s * 260, y=120)
        for i in range(50):
            n = net.add_node(name=f"N{s}_{i}")
            n.x, n.y = 60 + (i % 10) * 190, 60 + (i // 10) * 150
            n.submodel = sub.id
            ids.append(n.id)
            for p in rnd.sample(ids[max(0, len(ids) - 30):-1], k=min(2, len(ids) - 1)):
                try:
                    net.add_arc(p, n.id)
                except Exception:               # noqa: BLE001  (a repeat: skip it)
                    pass
    return net


def networks():
    from dwm import examples
    from dwm.core.model import Network
    out = [("empty", lambda: Network("Untitled")), ("late delivery", examples.late_delivery),
           ("decision", examples.decision_example)]
    if FULL:
        out += [("sample", examples.sample_web), ("asia", examples.asia), ("screening", examples.screening_test), ("noisy", examples.noisy_example),
                ("effects", examples.effects_example), ("big", _big_network)]
    return out


def open_window(app, net, env=None):
    from dwm.gui.mainwindow import MainWindow
    w = MainWindow(net)
    if env is not None:
        env.window = w
    w.resize(1400, 900)
    w.show()
    pump(app, 20, 60)
    return w


# ------------------------------------------------------------------ what must always hold

TRACE = os.environ.get("DWM_SWEEP_TRACE", "")


def trace(where: str):
    if TRACE:
        with open(TRACE, "a", encoding="utf-8") as f:
            f.write(where + "\n")


COLLECT = os.environ.get("DWM_SWEEP_COLLECT", "")     # a file: note every problem and go on, instead of stopping


def check(env, w, where: str):
    """The window agrees with the network."""
    if not COLLECT:
        return _check(env, w, where)
    try:
        _check(env, w, where)
    except AssertionError as e:
        with open(COLLECT, "a", encoding="utf-8") as f:
            f.write("=" * 100 + "\n" + str(e)[-3000:] + "\n")
        env.errors.clear()


def _check(env, w, where: str):
    from dwm.gui.canvas import ArcItem, NodeItem, SubmodelItem
    from dwm.gui.mainwindow import RenameEdit
    app = env.app
    pump(app, 4)
    if env.errors:
        raise AssertionError(f"error after {where}:\n{env.errors[0]}")
    sc, net = w.scene, w.doc.net
    view = sc.ctx.submodel
    assert not view or view in net.submodels, f"{where}: the canvas shows a section that no longer exists"
    want_nodes = {n.id for n in net.nodes.values() if n.submodel == view}
    items = [it for it in sc.items() if isinstance(it, NodeItem)]
    have = [it.nid for it in items]
    assert len(have) == len(set(have)), f"{where}: a node is drawn twice"
    assert set(have) == want_nodes, (f"{where}: canvas and network disagree; extra {sorted(set(have) - want_nodes)[:5]}, "
                                     f"missing {sorted(want_nodes - set(have))[:5]}")
    for it in items:
        n = net.nodes[it.nid]
        assert abs(it.pos().x() - n.x) < 1.5 and abs(it.pos().y() - n.y) < 1.5, \
            f"{where}: node {n.name} drawn at {it.pos().x():.0f},{it.pos().y():.0f} but stored at {n.x:.0f},{n.y:.0f}"
    want_subs = {s.id for s in net.submodels.values() if s.parent == view}
    have_subs = [it.sid for it in sc.items() if isinstance(it, SubmodelItem)]
    assert sorted(have_subs) == sorted(want_subs), f"{where}: sections on the canvas disagree with the network"
    for key, it in sc.ctx.items.items():
        assert it.scene() is sc, f"{where}: {key} is listed but not on the canvas"
    for it in sc.items():
        if isinstance(it, ArcItem):
            assert it.src.scene() is sc and it.dst.scene() is sc, f"{where}: an arrow ends at a box that is gone"
            for a in it.arcs_:
                assert a.key in net.arcs, f"{where}: an arrow on the canvas is not in the network"
    # the in-place name box: only while a name is being typed, and over that name
    eds = [e for e in w.view.viewport().findChildren(RenameEdit) if e.isVisible()]
    if sc.ctx.renaming:
        assert len(eds) == 1 and w._rename_edit is eds[0], f"{where}: name being typed but no name box"
        it = sc.ctx.items.get(sc.ctx.renaming)
        assert it is not None, f"{where}: the name box belongs to a box that is gone"
        r = w.view.mapFromScene(it.mapToScene(it.name_rect())).boundingRect()
        g = eds[0].geometry()
        assert abs(g.left() - r.left()) <= 2 and abs(g.center().y() - r.center().y()) <= 3, \
            (f"{where}: the name box is not over its node's name: box {g.getRect()}, name {r.getRect()}, "
             f"node {sc.ctx.renaming} at {it.pos().x():.0f},{it.pos().y():.0f}, zoom {w.view.zoom():.3f}, "
             f"scroll {w.view.horizontalScrollBar().value()},{w.view.verticalScrollBar().value()}")
    else:
        assert not eds, f"{where}: a name box is left on the canvas"
    # the network itself is sound: it saves and reads back the same
    from dwm.core.model import Network
    d = net.to_dict()
    assert Network.from_dict(json.loads(json.dumps(d))).to_dict() == d, f"{where}: the network does not read back the same"


def close_extra_windows(env, keep):
    from dwm.gui import mainwindow as MW
    for tl in QApplication.topLevelWidgets():
        if tl in keep or isinstance(tl, QMenu) or not tl.isVisible():
            continue
        try:
            if isinstance(tl, MW.MainWindow):
                tl.doc.dirty = False
            tl.close()
        except RuntimeError:
            pass
    pump(env.app, 3)


def undo_redo_all(env, w, start: dict, where: str, reopened: bool = False):
    """Undo everything, then redo everything. `reopened`: a command opened another network in this window (an example
    opens in an empty window), which starts a new history, so undo cannot go back past it."""
    doc = w.doc
    # Redo goes as far forward as the history reaches: past the present when some steps were just undone.
    end = (json.loads(json.dumps(doc.snapshot_dict(doc._redo[0][1]), ensure_ascii=False)) if doc._redo
           else json.loads(json.dumps(doc.net.to_dict(), ensure_ascii=False)))
    # The undo list keeps the last 300 steps. Once the oldest have dropped off, its first entry is no longer the
    # network as it was opened, and undoing everything cannot reach the start.
    whole = doc._undo[0][0] == "Open"
    stray = []                                        # nothing may record a change while undo and redo run
    real_commit = doc.commit

    def spy(*a, **k):
        stray.append(f"{a[:1]} from\n" + "".join(traceback.format_stack(limit=14)[:-1]))
        return real_commit(*a, **k)

    doc.commit = spy
    try:
        n = 0
        while doc.can_undo() and n < 400:
            doc.undo()
            n += 1
        pump(env.app, 4)
        assert not stray, f"{where}: a change was recorded while undoing: {stray[0]}"
        check(env, w, f"{where}: undo all")
        trace(f"{where}: undid {n} steps, whole history kept: {whole}")
        if whole and not reopened:
            got = doc.net.to_dict()
            assert got == start, f"{where}: undoing everything did not bring back the start: {_differences(start, got)}"
        while doc.can_redo():
            doc.redo()
        pump(env.app, 4)
        assert not stray, f"{where}: a change was recorded while redoing: {stray[0]}"
        check(env, w, f"{where}: redo all")
        got = json.loads(json.dumps(doc.net.to_dict(), ensure_ascii=False))
        assert got == end, f"{where}: redoing everything did not bring back the end: {_differences(end, got)}"
    finally:
        del doc.commit


def recorded(env, w, where: str):
    """Every change to the network is an undo step: once an action is over, the network is what the last step holds
    (a name still being typed is not over yet)."""
    if w._rename_edit is not None:
        return
    doc = w.doc
    last = doc.snapshot_dict(doc._undo[-1][1])
    now = json.loads(json.dumps(doc.net.to_dict(), ensure_ascii=False))
    if last != now:
        msg = f"{where}: a change was not recorded for undo: {_differences(last, now)}"
        if not COLLECT:
            raise AssertionError(msg)
        with open(COLLECT, "a", encoding="utf-8") as f:
            f.write("=" * 100 + "\n" + msg + "\n")


def _differences(want, got, path="", out=None, limit=12):
    """Where two saved networks differ, as short 'path: wanted -> got' lines."""
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(want, dict) and isinstance(got, dict):
        for k in sorted(set(want) | set(got), key=str):
            if want.get(k, "<missing>") != got.get(k, "<missing>"):
                _differences(want.get(k, "<missing>"), got.get(k, "<missing>"), f"{path}.{k}", out, limit)
    elif (isinstance(want, list) and isinstance(got, list) and want and got
          and all(isinstance(x, dict) and "id" in x for x in want + got)):
        _differences({x["id"]: x for x in want}, {x["id"]: x for x in got}, path, out, limit)
    elif isinstance(want, list) and isinstance(got, list) and len(want) == len(got):
        for i, (a, b) in enumerate(zip(want, got)):
            if a != b:
                _differences(a, b, f"{path}[{i}]", out, limit)
    else:
        out.append(f"{path}: {str(want)[:80]} -> {str(got)[:80]}")
    return out


# ------------------------------------------------------------------ selections

def selections(w):
    """Ways of having something selected, as (label, function that selects it)."""
    from dwm.gui.canvas import ArcItem, NodeItem, SubmodelItem
    net = w.doc.net
    out = [("nothing", lambda: None)]
    kinds = {}
    for n in net.nodes.values():
        if n.submodel == "":
            kinds.setdefault((n.kind, getattr(n, "def_type", "")), n.id)
    for (kind, dt), nid in list(kinds.items())[:4]:
        out.append((f"a {kind} node ({dt})", lambda nid=nid: _select_keys(w, [nid])))
    top = [n.id for n in net.nodes.values() if n.submodel == ""]
    if len(top) >= 2:
        out.append(("two nodes", lambda: _select_keys(w, top[:2])))
    out.append(("an arrow", lambda: _select_first(w, ArcItem)))
    out.append(("a section", lambda: _select_first(w, SubmodelItem)))
    out.append(("everything", lambda: [it.setSelected(True) for it in w.scene.items()
                                       if isinstance(it, (NodeItem, SubmodelItem, ArcItem))]))
    if not FULL:                                   # the everyday run: the main cases only
        keep = {"nothing", "two nodes", "an arrow", "everything"}
        firsts = [x for x in out if x[0].startswith("a ") and "node" in x[0]][:1]
        out = [x for x in out if x[0] in keep] + firsts
    return out


def _select_keys(w, keys):
    for k in keys:
        it = w.scene.ctx.items.get(k)
        if it is not None:
            it.setSelected(True)


def _select_first(w, cls):
    for it in w.scene.items():
        if isinstance(it, cls) and not getattr(it, "aggregated", False):
            it.setSelected(True)
            return


# ------------------------------------------------------------------ 1. every command

SKIP_COMMANDS = ("File: Exit", "Help: Put a shortcut", "Help: Add to the Start menu", "Help: Open .dwm files")


@pytest.mark.parametrize("name,make", networks(), ids=[n for n, _ in networks()])
def test_every_command_in_every_situation(env, name, make):
    app = env.app
    w = open_window(app, make(), env)
    keep = {w}
    loads = []
    w.doc.loaded.connect(lambda: loads.append(1))
    for sel_label, select in selections(w):
        # each situation starts from the network as it was opened (Duplicate and Paste would otherwise keep doubling it)
        w._cancel_rename()
        w.doc.load(make())
        pump(app, 4)
        loads.clear()
        start = w.doc.net.to_dict()
        for mode in ("reject", "accept", "poke") if sel_label in ("nothing", "two nodes") else ("reject", "accept"):
            for label, act in list(w.commands()):
                if label.startswith(SKIP_COMMANDS):
                    continue
                if label.startswith(("Example:", "File: New network", "Help: Three-minute tour")) and (sel_label != "nothing" or mode != "reject"):
                    continue                       # these open new windows; once is enough
                w._cancel_rename()
                if w.scene.ctx.submodel:
                    w.enter_submodel("")
                w.scene.clearSelection()
                select()
                pump(app, 2)
                if not act.isEnabled():
                    continue
                env.mode = mode
                where = f"{name} / {sel_label} / {label} ({mode})"
                trace(where)
                try:
                    act.trigger()
                except Exception:                  # noqa: BLE001
                    env.errors.append(traceback.format_exc())
                pump(app, 4, 30)
                close_extra_windows(env, keep)
                if w.playing():                    # the Playground hides the menus, so nobody chooses the next command from there
                    assert w.playground.isVisible() and not w.menuBar().isVisible(), where
                    w.playground.a_back.trigger()
                    pump(app, 4)
                check(env, w, where)
        w._cancel_rename()
        undo_redo_all(env, w, start, f"{name} / {sel_label}", reopened=bool(loads))
    w.doc.dirty = False
    w.close()


# ------------------------------------------------------------------ 2. every right-click menu entry

@pytest.mark.parametrize("name,make", networks(), ids=[n for n, _ in networks()])
def test_every_right_click_entry(env, name, make):
    from dwm.gui.canvas import ArcItem, SubmodelItem
    app = env.app
    w = open_window(app, make(), env)
    start = w.doc.net.to_dict()
    keep = {w}
    spot = QPoint(300, 300)

    def targets():
        net = w.doc.net
        out = []
        for nid in [n.id for n in net.nodes.values() if n.submodel == ""][:3]:
            out.append((f"node {nid}", lambda nid=nid: w.node_menu(nid, spot) if nid in w.doc.net.nodes else None))
        arcs = [it for it in w.scene.items() if isinstance(it, ArcItem)]
        for it in arcs[:2]:
            if it.aggregated:
                keys = [a.key for a in it.arcs_]
                out.append(("bundle", lambda keys=keys: w.bundle_menu(keys, spot)))
            else:
                key = it.arc.key
                out.append((f"arrow {key}", lambda key=key: w.arc_menu(key, spot) if key in w.doc.net.arcs else None))
        for it in [i for i in w.scene.items() if isinstance(i, SubmodelItem)][:1]:
            sid = it.sid
            out.append((f"section {sid}", lambda sid=sid: w.submodel_menu(sid, spot) if sid in w.doc.net.submodels else None))
        out.append(("canvas", lambda: w.canvas_menu(QPointF(500, 400), spot)))
        return out

    for tlabel, _ in targets():
        for mode in ("reject", "accept", "poke"):
            pick = 0
            while pick < 40:
                current = dict(targets())
                if tlabel not in current:
                    break
                w._cancel_rename()
                if w.scene.ctx.submodel:
                    w.enter_submodel("")
                env.menu_pick = None
                current[tlabel]()                  # open once to count the entries
                if pick >= env.menu_len:
                    break
                label = env.menu_labels[pick]
                env.menu_pick = pick
                env.mode = mode
                where = f"{name} / right-click {tlabel} / {label} ({mode})"
                trace(where)
                try:
                    current[tlabel]()
                except Exception:                  # noqa: BLE001
                    env.errors.append(traceback.format_exc())
                env.menu_pick = None
                pump(app, 4, 30)
                close_extra_windows(env, keep)
                check(env, w, where)
                pick += 1
    undo_redo_all(env, w, start, name)
    w.doc.dirty = False
    w.close()


# ------------------------------------------------------------------ 3. every control of the Inspector

TEXTS = ("0.3", "abc", "", "-1", "1e9", "0.2 to 0.4")


def _widget_key(root, wd):
    path = []
    x = wd
    while x is not None and x is not root:
        p = x.parentWidget()
        if p is None:
            break
        sibs = [c for c in p.children() if isinstance(c, QWidget) and type(c) is type(x)]
        path.append(f"{type(x).__name__}{sibs.index(x) if x in sibs else '?'}")
        x = p
    text = ""
    for attr in ("text", "placeholderText", "toolTip"):
        try:
            text = getattr(wd, attr)() or text
            if text:
                break
        except Exception:                          # noqa: BLE001
            pass
    return "/".join(reversed(path)) + "|" + text[:40]


def _pokeable(root):
    out = []
    for wd in root.findChildren(QWidget):
        try:
            if not wd.isVisibleTo(root) or not wd.isVisible() or not wd.isEnabled():
                continue
        except RuntimeError:
            continue
        par = wd.parentWidget()
        if isinstance(par, (QComboBox, QAbstractSpinBox)) or isinstance(wd, QTabBar) and False:
            continue
        if isinstance(wd, QLineEdit) and (wd.isReadOnly() or isinstance(par, (QComboBox, QAbstractSpinBox))):
            continue
        if isinstance(wd, (QAbstractButton, QComboBox, QLineEdit, QAbstractSpinBox, QTabBar, QPlainTextEdit, QTextEdit,
                           QAbstractItemView)):
            if isinstance(wd, QAbstractButton) and type(wd).__name__ == "QToolButton" and isinstance(par, QTabBar):
                continue                           # the scroll arrows of a tab bar
            out.append(wd)
    return out


def _poke(env, wd, step: int):
    """Use one control the way a person would."""
    app = env.app
    if isinstance(wd, QTabBar):
        for i in range(wd.count()):
            wd.setCurrentIndex(i)
            pump(app, 2)
        wd.setCurrentIndex(step % max(1, wd.count()))
    elif isinstance(wd, QComboBox):
        for i in range(min(wd.count(), 6)):
            wd.setCurrentIndex(i)
            pump(app, 2)
            if not _alive(wd) or not wd.isVisible():
                return
    elif isinstance(wd, QAbstractButton):
        wd.click()
    elif isinstance(wd, QLineEdit):
        for t in TEXTS[: 3 if step % 2 else 6]:
            if not _alive(wd) or not wd.isVisible():
                return
            wd.selectAll()
            QTest.keyClicks(wd, t)
            QTest.keyClick(wd, Qt.Key.Key_Return)
            pump(app, 2)
            if _alive(wd) and wd.isVisible():
                QApplication.sendEvent(wd, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.TabFocusReason))
                pump(app, 2)
    elif isinstance(wd, QAbstractSpinBox):
        wd.stepUp()
        pump(app, 2)
        if _alive(wd):
            wd.stepDown()
            wd.stepDown()
            QTest.keyClick(wd, Qt.Key.Key_Return)
    elif isinstance(wd, (QPlainTextEdit, QTextEdit)):
        if wd.isReadOnly():
            return
        QTest.keyClicks(wd, " note")
        QApplication.sendEvent(wd, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.TabFocusReason))
    elif isinstance(wd, QAbstractItemView):
        model = wd.model()
        if model is None:
            return
        top = QModelIndex()
        for r in range(min(model.rowCount(top), 3)):       # pick a row, then open it as a double-click would
            ix = model.index(r, 0, top)
            wd.setCurrentIndex(ix)
            pump(app, 1)
            if not _alive(wd) or wd.model() is not model:
                return
            wd.doubleClicked.emit(ix)
            wd.activated.emit(ix)
            pump(app, 2)
            if not _alive(wd) or wd.model() is not model or not wd.isVisible():
                return
        for r in range(min(model.rowCount(top), 2)):
            for c in range(min(_columns(model), 3)):
                ix = model.index(r, c, top)
                if not (model.flags(ix) & Qt.ItemFlag.ItemIsEditable):
                    continue
                for t in ("0.5", "abc", ""):
                    model.setData(ix, t, Qt.ItemDataRole.EditRole)
                    pump(app, 1)
                    if not _alive(wd) or wd.model() is not model:
                        return
                    ix = model.index(r, c, top)


def _columns(model) -> int:
    try:
        return model.columnCount(QModelIndex())
    except TypeError:                              # a list model: one column
        return 1


def _alive(wd) -> bool:
    try:
        wd.isVisible()
        return True
    except RuntimeError:
        return False


@pytest.mark.parametrize("name,make", networks(), ids=[n for n, _ in networks()])
def test_every_inspector_control(env, name, make):
    app = env.app
    w = open_window(app, make(), env)
    start = w.doc.net.to_dict()
    keep = {w}
    root = w.inspector
    for sel_label, select in selections(w):
        for mode in ("accept", "reject", "poke"):
            env.mode = mode
            done = set()
            steps = 0
            limit = 260 if FULL else 140
            while steps < limit:
                w._cancel_rename()
                if w.scene.ctx.submodel:
                    w.enter_submodel("")
                if steps == 0:
                    w.scene.clearSelection()
                    select()
                    pump(app, 4)
                todo = None
                for wd in _pokeable(root):
                    k = _widget_key(root, wd)
                    if k not in done:
                        todo, key = wd, k
                        break
                if todo is None:
                    break
                done.add(key)
                where = f"{name} / {sel_label} / Inspector {key} ({mode})"
                trace(where)
                try:
                    _poke(env, todo, steps)
                except RuntimeError:
                    pass                           # the control went away while it was used: fine
                except Exception:                  # noqa: BLE001
                    env.errors.append(traceback.format_exc())
                pump(app, 3, 10)
                close_extra_windows(env, keep)
                check(env, w, where)
                steps += 1
    undo_redo_all(env, w, start, name)
    w.doc.dirty = False
    w.close()


# ------------------------------------------------------------------ 4. random use of the canvas

def _mouse(vp, kind, p, button=L, buttons=L, mods=NM):
    QApplication.sendEvent(vp, QMouseEvent(kind, QPointF(p), QPointF(vp.mapToGlobal(p)), button, buttons, mods))


def _drag(app, vp, a: QPoint, b: QPoint, mods=NM, button=L):
    _mouse(vp, QEvent.Type.MouseButtonPress, a, button, button, mods)
    for i in range(1, 7):
        _mouse(vp, QEvent.Type.MouseMove, a + (b - a) * (i / 6), NB, button, mods)
        pump(app, 1)
    _mouse(vp, QEvent.Type.MouseButtonRelease, b, button, NB, mods)
    pump(app, 2)


def _random_spot(rnd, w, on_node_bias=0.6):
    """A point on the screen: often on a node (its title, a state row or an edge dot), sometimes on the background."""
    from dwm.gui.canvas import NodeItem, SubmodelItem
    vp = w.view.viewport()
    boxes = [it for it in w.scene.items() if isinstance(it, (NodeItem, SubmodelItem))]
    if boxes and rnd.random() < on_node_bias:
        it = rnd.choice(boxes)
        b = it.box()
        local = rnd.choice([QPointF(b.left() + 30, b.top() + 12), QPointF(0, b.top() + it.box().height() * 0.6),
                            QPointF(b.right(), 0), QPointF(0, b.bottom()), QPointF(b.left() + 5, b.bottom() - 6)])
        p = w.view.mapFromScene(it.mapToScene(local))
        if vp.rect().contains(p):
            return p
    return QPoint(rnd.randint(5, vp.width() - 5), rnd.randint(5, vp.height() - 5))


@pytest.mark.parametrize("seed", list(range(6 if FULL else 3)))
def test_random_use_of_the_canvas(env, seed):
    from dwm import examples
    app = env.app
    rnd = random.Random(seed)
    w = open_window(app, [examples.late_delivery, examples.sample_web, examples.decision_example][seed % 3](), env)
    start = w.doc.net.to_dict()
    keep = {w}
    vp = w.view.viewport()
    steps = 1500 if FULL else 260
    log = []
    for step in range(steps):
        action = rnd.choice(["click", "click", "dclick", "dclick", "drag", "drag", "link", "pan", "box", "wheel", "key",
                             "key", "type", "right", "home", "undo"])
        env.mode = rnd.choice(["accept", "reject"])
        trace(f"seed {seed} step {step} {action}")
        try:
            if action == "click":
                p = _random_spot(rnd, w)
                QTest.mouseClick(vp, L, NM, p)
            elif action == "dclick":
                p = _random_spot(rnd, w)
                QTest.mousePress(vp, L, NM, p)
                QTest.mouseRelease(vp, L, NM, p)
                _mouse(vp, QEvent.Type.MouseButtonDblClick, p)
                if rnd.random() < 0.4:             # and keep the button down to drag
                    _drag(app, vp, p, p + QPoint(rnd.randint(-150, 150), rnd.randint(-120, 120)))
                else:
                    _mouse(vp, QEvent.Type.MouseButtonRelease, p, L, NB)
            elif action == "drag":
                p = _random_spot(rnd, w, 0.9)
                _drag(app, vp, p, p + QPoint(rnd.randint(-200, 200), rnd.randint(-160, 160)))
            elif action == "link":
                _drag(app, vp, _random_spot(rnd, w, 1.0), _random_spot(rnd, w, 0.7))
            elif action == "pan":
                p = _random_spot(rnd, w, 0.0)
                _drag(app, vp, p, p + QPoint(rnd.randint(-200, 200), rnd.randint(-200, 200)))
            elif action == "box":
                p = _random_spot(rnd, w, 0.0)
                _drag(app, vp, p, p + QPoint(rnd.randint(50, 400), rnd.randint(50, 300)),
                      Qt.KeyboardModifier.ShiftModifier)
            elif action == "wheel":
                p = _random_spot(rnd, w, 0.3)
                d = rnd.choice([-240, -120, 120, 240])
                QApplication.sendEvent(vp, QWheelEvent(QPointF(p), QPointF(vp.mapToGlobal(p)), QPoint(), QPoint(0, d), NB, NM,
                                                       Qt.ScrollPhase.NoScrollPhase, False))
            elif action == "key":
                key, mods = rnd.choice([(Qt.Key.Key_Delete, NM), (Qt.Key.Key_Escape, NM), (Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier),
                                        (Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier), (Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier),
                                        (Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier), (Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier),
                                        (Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier), (Qt.Key.Key_Left, NM), (Qt.Key.Key_F2, NM),
                                        (Qt.Key.Key_Return, NM)])
                target = w._rename_edit if (w._rename_edit is not None and rnd.random() < 0.5) else w.view
                QTest.keyClick(target, key, mods)
            elif action == "type":
                if w._rename_edit is not None:
                    QTest.keyClicks(w._rename_edit, rnd.choice(["Rain", "x", " 2", "Wet grass"]))
                    if rnd.random() < 0.6:
                        QTest.keyClick(w._rename_edit, rnd.choice([Qt.Key.Key_Return, Qt.Key.Key_Escape, Qt.Key.Key_Delete]))
            elif action == "right":
                env.menu_pick = rnd.randint(0, 12)
                p = _random_spot(rnd, w)
                QApplication.sendEvent(vp, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, p, vp.mapToGlobal(p)))
                env.menu_pick = None
            elif action == "home":
                if w.scene.ctx.submodel:
                    w.enter_submodel("")
            elif action == "undo":
                (w.doc.undo if rnd.random() < 0.7 else w.doc.redo)()
        except Exception:                          # noqa: BLE001
            env.errors.append(traceback.format_exc())
        log.append(action)
        pump(app, 3, 5)
        close_extra_windows(env, keep)
        check(env, w, f"seed {seed}, step {step} ({action}); last steps {log[-8:]}")
        recorded(env, w, f"seed {seed}, step {step} ({action}); last steps {log[-8:]}")
        if step % 250 == 249 and step + 1 < steps:
            # The undo list keeps 300 steps, so a long run checks undo in stretches: undo and redo everything since
            # the last stretch, then start a fresh history from here.
            w._cancel_rename()
            pump(app, 3)
            undo_redo_all(env, w, start, f"seed {seed}, steps up to {step}")
            w.doc.load(w.doc.net)
            pump(app, 3)
            start = w.doc.net.to_dict()
    w._cancel_rename()
    pump(app, 3)
    undo_redo_all(env, w, start, f"seed {seed}")
    w.doc.dirty = False
    w.close()


# ------------------------------------------------------------------ 5. every control of the other panels

@pytest.mark.parametrize("name,make", networks(), ids=[n for n, _ in networks()])
def test_every_panel_control(env, name, make):
    from PySide6.QtWidgets import QDockWidget
    app = env.app
    w = open_window(app, make(), env)
    start = w.doc.net.to_dict()
    keep = {w}
    net = w.doc.net
    docks = [d for d in w.findChildren(QDockWidget) if d.widget() is not None and d.widget() is not w.inspector
             and not w.inspector.isAncestorOf(d.widget())]
    first = next((n.id for n in net.nodes.values() if n.submodel == ""), None)
    from PySide6.QtWidgets import QStackedWidget, QTabWidget
    for dock in docks:
        for situation in ("plain", "with a finding"):
            if situation == "with a finding":
                if first is None:
                    continue
                w.doc.toggle_evidence(first, 0)
            dock.show()
            dock.raise_()
            pump(app, 4, 20)
            root = dock.widget()
            # the pages of the panel: a tab widget's tabs, or a stack of pages under a separate tab bar
            stacks = [t for t in root.findChildren(QStackedWidget)
                      if not any(o is not t and o.isAncestorOf(t) for o in root.findChildren(QStackedWidget))]
            outer = [t.parentWidget() if isinstance(t.parentWidget(), QTabWidget) else t for t in stacks]
            pages = [(t, i) for t in outer for i in range(t.count())] or [(None, 0)]
            done = set()
            for tabs, index in pages:
                steps = 0
                while steps < (200 if FULL else 90):
                    w._cancel_rename()
                    if w.scene.ctx.submodel:
                        w.enter_submodel("")
                    if not _alive(root):
                        break
                    if not root.isVisible():
                        dock.show()
                    if tabs is not None and _alive(tabs) and tabs.currentIndex() != index:
                        tabs.setCurrentIndex(index)
                    if first is not None and not w.scene.selectedItems():
                        _select_keys(w, [first])
                    pump(app, 2)
                    todo = None
                    for wd in _pokeable(root):
                        if tabs is not None and isinstance(wd, QTabBar) and wd.parentWidget() is tabs:
                            continue                   # the pages are visited one by one here
                        k = _widget_key(root, wd)
                        if k not in done:
                            todo, key = wd, k
                            break
                    if todo is None:
                        break
                    done.add(key)
                    env.mode = ("accept", "reject", "poke")[steps % 3]
                    page = ""
                    if tabs is not None and _alive(tabs):
                        page = tabs.tabText(index) if isinstance(tabs, QTabWidget) else type(tabs.widget(index)).__name__
                    where = f"{name} / {dock.windowTitle()} {page} ({situation}) / {key} ({env.mode})"
                    trace(where)
                    try:
                        _poke(env, todo, steps)
                    except RuntimeError:
                        pass
                    except Exception:                  # noqa: BLE001
                        env.errors.append(traceback.format_exc())
                    pump(app, 3, 10)
                    close_extra_windows(env, keep)
                    check(env, w, where)
                    steps += 1
    undo_redo_all(env, w, start, name)
    w.doc.dirty = False
    w.close()
