"""The error bars of a network whose answers are estimated are worked out beside the window, which must not stand still for them."""
import sys
import time

import pytest
from PySide6.QtWidgets import QApplication

from dwm.core import engine as E
from dwm.core.model import Network


def network(name="Example", share=0.2) -> Network:
    net = Network(name)
    net.add_node("a", "A", cpt=[share, 1 - share])
    net.add_node("b", "B", parents=["a"])
    net.set_def_type("b", "effects")
    net.nodes["b"].effects = {"scale": "odds", "baseline": [0.1, 0.9], "ref": {}, "factors": {"a": {"yes": {"v": [3.0], "lo": [2.0], "hi": [4.5]}}}}
    net.touch_params(net.nodes["b"])
    return net


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    app = QApplication.instance() or QApplication(sys.argv[:1])
    from dwm.gui import mainwindow as MW
    from dwm.gui import theme
    theme.apply(app)
    monkeypatch.setattr(E.Engine, "max_total", property(lambda self: 1.0))      # nothing is small enough to be calculated exactly
    before = list(MW.WINDOWS)
    w = MW.MainWindow(network())
    w.show()
    app.processEvents()
    yield w
    for x in [x for x in MW.WINDOWS if x not in before]:
        x.doc.dirty = False
        x.close()
    app.processEvents()


def wait(seconds):
    """The window goes on (QTest.qWait would keep other threads from working)."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.002)


def until(true, seconds=20.0):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it never came"
        wait(0.004)


def test_they_come_by_themselves_and_follow_a_change(window):
    doc = window.doc
    assert doc.results.method == "sampling"
    until(lambda: doc.bands is not None)
    b = doc.band("b")
    assert b["lo"][0] < doc.marginal("b")[0] < b["hi"][0] and doc.bands["_runs"] >= 12
    before = b["mean"][0]
    doc.set_evidence("a", "hard", 0)
    assert doc.bands is None
    until(lambda: doc.bands is not None)
    assert doc.band("b")["mean"][0] > before + 0.05


def test_a_change_while_they_are_worked_out(window, monkeypatch):
    from dwm.core import analysis as A
    doc, step, slow = window.doc, A.Redraws.step, []
    monkeypatch.setattr(A.Redraws, "step", lambda self: (time.sleep(0.05), slow.append(1), step(self))[2])
    until(lambda: doc.bands is not None)
    for state in (0, 1, 0, 1, 0):                           # nobody waits for them, and those for an earlier click are never shown
        t = time.monotonic()
        doc.set_evidence("a", "hard", state)
        assert time.monotonic() - t < 0.5 and doc.bands is None
        until(lambda: doc._band_job is not None)
        wait(0.06)
    n = len(slow)
    until(lambda: doc.bands is not None)
    assert doc.band("b")["mean"][0] == pytest.approx(0.25, abs=0.03) and doc._bands_key == (doc.net.struct_rev, doc.net.param_rev, doc.net.evid_rev)
    assert len(slow) - n < 40
    doc.set_show_bands(False)
    assert doc.bands is None
    doc.set_evidence("a", "hard", 1)
    wait(0.15)
    assert doc.bands is None and doc._band_job is None
    doc.set_show_bands(True)
    until(lambda: doc.bands is not None)


def test_the_window_takes_another_network_or_closes_meanwhile(window, monkeypatch):
    from dwm.core import analysis as A
    from dwm.gui.calcjob import BandJob
    doc, step = window.doc, A.Redraws.step
    monkeypatch.setattr(A.Redraws, "step", lambda self: (time.sleep(0.05), step(self))[1])
    doc.set_evidence("a", "hard", 0)
    until(lambda: doc._band_job is not None)
    doc.load(network("Another", share=0.6), None)
    until(lambda: doc.bands is not None)
    assert doc.net.name == "Another" and doc.band("a")["mean"][0] == pytest.approx(0.6, abs=0.02)
    doc.set_evidence("a", "hard", 0)
    until(lambda: doc._band_job is not None)
    doc.dirty = False
    window.close()
    until(lambda: not BandJob.RUNNING)


def test_a_mistake_in_the_numbers_is_told_once(window, monkeypatch):
    from dwm.core import analysis as A
    doc, told = window.doc, []
    until(lambda: doc.bands is not None)
    doc.message.connect(told.append)

    def broken(self):
        raise ValueError("no such number")
    monkeypatch.setattr(A.Redraws, "step", broken)
    doc.set_evidence("a", "hard", 0)
    until(lambda: told)
    wait(0.1)
    assert told == ["Error bars could not be computed: no such number"] and doc.bands is None and doc._band_job is None
