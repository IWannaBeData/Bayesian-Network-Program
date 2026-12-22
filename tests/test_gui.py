"""The window, driven without a screen.

These start the real main window on Qt's "offscreen" platform, so they run on a machine with no display.
They are a smoke test: every Guide demo opens, evidence moves the numbers, a save comes back identical, and
every command in the palette can be triggered without an error.
"""
import os
import sys
import traceback

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QSettings, QTimer                                   # noqa: E402
from PySide6.QtTest import QTest                                               # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog               # noqa: E402

DEMOS = ["delivery", "asia", "sample", "noisy", "effects", "test", "decision", "backward", "do", "strength", "path", "voi",
         "sensitivity", "impact", "bands", "sources", "arrowinfo", "regression"]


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


def test_window_and_evidence(gui):
    app, errors = gui
    from dwm import examples
    from dwm.gui.mainwindow import MainWindow
    w = MainWindow(examples.asia())
    w.show()
    pump(app, 30, 150)
    before = dict(w.doc.results.marginals) if getattr(w.doc, "results", None) else None
    w.doc.set_evidence("smoker", "hard", "yes")
    pump(app, 30, 250)
    res = w.doc.net.engine().infer(w.doc.net.evidence if hasattr(w.doc.net, "evidence") else {})
    assert not res.error
    if before is not None:
        assert any(not np.allclose(before[k], w.doc.results.marginals[k]) for k in before)
    w.doc.undo()
    pump(app, 20, 100)
    w.doc.dirty = False
    w.close()
    assert not errors, errors[0]


@pytest.mark.parametrize("key", DEMOS)
def test_guide_demo(gui, key):
    app, errors = gui
    from dwm import examples
    from dwm.gui import mainwindow as MW
    w0 = MW.MainWindow(examples.asia())
    w0.show()
    pump(app, 20, 50)
    w = MW.run_demo(key, w0)
    pump(app, 30, 400)
    for x in {w0, w} - {None}:
        x.doc.dirty = False
        x.close()
    pump(app)
    assert not errors, errors[0]


def test_save_and_reopen(gui, tmp_path, monkeypatch):
    app, errors = gui
    from dwm import examples
    from dwm.gui.mainwindow import MainWindow
    w = MainWindow(examples.sample_web())
    w.show()
    pump(app, 30, 150)
    ref = {k: np.array(v) for k, v in w.doc.net.engine().infer({}).marginals.items()}
    path = str(tmp_path / "web.dwm")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (path, "")))
    w.save_as()
    pump(app, 20, 100)
    assert os.path.getsize(path) > 0 and not w.doc.dirty
    w2 = w.open_path(path)
    pump(app, 30, 200)
    got = w2.doc.net.engine().infer({}).marginals
    assert set(got) == set(ref)
    assert max(float(np.abs(np.array(got[k]) - ref[k]).max()) for k in ref) < 1e-12
    assert len(w2.doc.net.submodels) == len(w.doc.net.submodels)
    for x in {w, w2}:
        x.doc.dirty = False
        x.close()
    assert not errors, errors[0]


def test_every_command(gui, tmp_path, monkeypatch):
    """Trigger each command of the palette once; dialogs that open are closed again."""
    app, errors = gui
    from dwm import examples
    from dwm.gui.mainwindow import MainWindow
    out = tmp_path / "out"
    out.mkdir()
    count = iter(range(10_000))

    def fake_save(parent=None, title="", start="", filt="", *a, **k):
        import re
        m = re.search(r"\*(\.\w+)", filt or "")
        return str(out / f"file{next(count)}{m.group(1) if m else ''}"), filt

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(fake_save))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: ("", "")))
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(lambda *a, **k: ([], "")))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(out)))
    # these would reach outside the test: the Windows registry, the desktop, other programs
    skip = ("Example:", "File: New network", "Help: Put a shortcut", "Help: Add to the Start menu", "Help: Open .dwm files",
            "Help: Open the problem log")

    w = MainWindow(examples.sample_web())
    w.show()
    pump(app, 30, 150)

    def close_modal():
        m = app.activeModalWidget() or app.activePopupWidget()
        if m is not None:
            m.reject() if isinstance(m, QDialog) else m.close()

    closer = QTimer()
    closer.setInterval(50)
    closer.timeout.connect(close_modal)
    closer.start()
    failed = []
    for label, act in list(w.commands()):
        if label.startswith(skip):
            continue
        w.scene.clearSelection()
        w.go_to_node(next(iter(w.doc.net.nodes)))
        pump(app, 5)
        if not act.isEnabled():
            continue
        n0 = len(errors)
        try:
            act.trigger()
            pump(app, 10, 120)
        except Exception:                                   # noqa: BLE001
            errors.append(traceback.format_exc())
        if len(errors) > n0:
            failed.append(label)
    closer.stop()
    from dwm.gui import mainwindow as MW
    for x in list(MW.WINDOWS):
        x.doc.dirty = False
        x.close()
    pump(app)
    MW.release_clipboard()              # as the program does when it quits (see test_quit.py)
    assert not failed, f"{failed}\n{errors[0]}"


def _select(app, w, ids):
    w.scene.clearSelection()
    for i in ids:
        w.scene.node_item(i).setSelected(True)
    pump(app, 5)


def test_arrange_lines_boxes_up(gui):
    app, errors = gui
    from dwm import examples
    from dwm.gui.mainwindow import ARRANGE, MainWindow
    w = MainWindow(examples.asia())
    w.show()
    pump(app, 30, 150)
    ids = ["tuberculosis", "lung_cancer", "bronchitis"]
    nodes = w.doc.net.nodes
    for i, (x, y) in zip(ids, [(100, 200), (330, 260), (900, 230)]):
        nodes[i].x, nodes[i].y = x, y
    w.doc.commit("setup", "structure")
    pump(app, 10)
    _select(app, w, ids)
    w.arrange("vcenter")
    _select(app, w, ids)
    assert len({round(w.doc.net.nodes[i].y, 6) for i in ids}) == 1
    w.arrange("hspace")
    _select(app, w, ids)
    left, mid, right = (w.scene.ctx.items[i] for i in ids)
    xs = [w.doc.net.nodes[i].x for i in ids]
    gap1 = (xs[1] - mid.size().width() / 2) - (xs[0] + left.size().width() / 2)
    gap2 = (xs[2] - right.size().width() / 2) - (xs[1] + mid.size().width() / 2)
    assert abs(gap1 - gap2) < 1e-6
    for how, *_rest in ARRANGE:
        _select(app, w, ids)
        w.arrange(how)
    assert w.doc.undo_label() == "Arrange"
    w.doc.dirty = False
    w.close()
    assert not errors, errors[0]


def test_add_a_test_gives_the_textbook_answer(gui):
    app, errors = gui
    from dwm import examples
    from dwm.gui import extras
    from dwm.gui.mainwindow import MainWindow
    w = MainWindow(examples.by_key("test"))
    w.show()
    pump(app, 30, 150)
    prior = float(w.doc.marginal("condition")[0])
    new = extras.add_test_node(w.doc, "condition", "Second test", 0.90, 0.95)
    pump(app, 20, 200)
    assert list(w.doc.net.nodes[new].parents) == ["condition"]
    w.doc.set_evidence(new, "hard", "positive")
    pump(app, 20, 250)
    expect = 0.90 * prior / (0.90 * prior + 0.05 * (1 - prior))
    assert abs(float(w.doc.marginal("condition")[0]) - expect) < 1e-9
    w.doc.dirty = False
    w.close()
    assert not errors, errors[0]


def test_report_views_and_extract(gui, tmp_path):
    app, errors = gui
    from dwm import examples
    from dwm.gui import extras
    from dwm.gui import mainwindow as MW
    w = MW.MainWindow(examples.sample_web())
    w.show()
    pump(app, 30, 200)
    net = w.doc.net
    td = extras.report_document(w.doc, list(net.nodes), net.name)
    text = td.toPlainText()
    assert all(n.name in text for n in net.nodes.values())
    out = tmp_path / "report.pdf"
    extras.write_pdf(td.clone(), str(out))
    assert out.read_bytes()[:5] == b"%PDF-"
    for key in ("prob", "change", "target", "status", "tag", ""):
        w.set_heat(key)
        pump(app, 10, 60)
    w.highlight_unverified()
    pump(app, 10, 60)
    ids = [i for i in net.nodes if w.scene.node_item(i) is not None][:3]     # boxes in the view that is open
    assert len(ids) == 3
    _select(app, w, ids)
    n_windows = len(MW.WINDOWS)
    w.extract_selection()
    pump(app, 20, 200)
    assert len(MW.WINDOWS) == n_windows + 1
    assert set(MW.WINDOWS[-1].doc.net.nodes) == set(ids)
    assert set(w.doc.net.nodes) == set(net.nodes)
    for x in list(MW.WINDOWS):
        x.doc.dirty = False
        x.close()
    pump(app)
    assert not errors, errors[0]


def test_every_guide_page_has_a_worked_example():
    from dwm.gui import guide_text
    lists_only = {"shortcuts"}                       # a plain list of keys, nothing to work through
    missing = [t[0] for t in guide_text.TOPICS if "<b>Example.</b>" not in t[4] and t[0] not in lists_only]
    assert not missing, missing
    assert all(t[5] in DEMOS for t in guide_text.TOPICS if t[5])
