"""What goes together: the network's pairs against the pairs of people whose make-up is known."""
import csv
import time

import numpy as np
import pytest

from dwm.core import accuracy as A
from dwm.core import together as G
from dwm.core.model import Network


def net(tie=True):
    """Weight -> Waist (tied or not), Weight -> D, D -> Pills, and a risk factor nobody knows the rate of."""
    n = Network("pairs")
    n.add_node("w", "Weight")
    n.set_table("w", [0.4, 0.6])
    n.add_node("b", "Waist", parents=["w"] if tie else [])
    n.set_table("b", [[0.9, 0.1], [0.1, 0.9]] if tie else [0.42, 0.58])
    n.add_node("d", "D", parents=["w"])
    n.set_table("d", [[0.3, 0.7], [0.1, 0.9]])
    n.add_node("p", "Pills", parents=["d"])
    n.set_table("p", [[0.6, 0.4], [0.0, 1.0]])
    return n


def crowd(n, m, seed=1):
    from dwm.core.engine import Engine
    S = Engine(n).sample_cases(m, np.random.default_rng(seed))
    p = A.People("made", "/x", m)
    p.data = {i: v.astype(np.int16) for i, v in S.items()}
    return p


def of(r, a, b):
    return next(x for x in r.pairs if {x.a, x.b} == {a, b})


def test_both():
    assert G.both(0.3, 0.4, 1) == pytest.approx(0.12)
    for a, b, k in ((0.3, 0.4, 5), (0.01, 0.9, 0.2), (0.5, 0.5, 1e6), (0.2, 0.1, 30)):
        j = G.both(a, b, k)
        assert 0 <= j <= min(a, b) + 1e-12 and j * (1 - a - b + j) == pytest.approx(k * (a - j) * (b - j), rel=1e-6, abs=1e-9)


def test_people_of_the_network_itself_fit():
    n = net()
    r = G.compare(n, crowd(n, 40000), G.Drawn(n, "wbdp", draws=100_000))
    assert not r.problem and {x.verdict for x in r.pairs} == {G.FITS} and len(r.pairs) == 6
    x = of(r, "w", "b")
    assert (x.a, x.b, x.linked) == ("w", "b", True)
    assert x.real_with == pytest.approx(0.9, abs=0.01) and x.real_without == pytest.approx(0.1, abs=0.01)
    assert x.net_with == pytest.approx(0.9, abs=0.01) and x.net_ratio == pytest.approx(81, rel=0.1) and x.low < 81 < x.high
    assert not of(r, "b", "d").linked


def test_what_the_network_does_not_know_to_go_together():
    p = crowd(net(), 40000)
    loose = net(tie=False)
    r = G.compare(loose, p, G.Drawn(loose, "wbdp", draws=100_000))
    x = r.pairs[0]
    assert {x.a, x.b} == {"w", "b"} and x.verdict == G.WEAK and not x.linked and not x.nested
    # 36% have both, and 17% would have both if the two had nothing to do with each other
    assert x.gap == pytest.approx(0.4 * 0.42 - 0.36, abs=0.01)
    # the other way: the network ties what is not tied
    r = G.compare(net(), crowd(loose, 40000), G.Drawn(net(), "wbdp", draws=100_000))
    assert r.pairs[0].verdict == G.STRONG and r.pairs[0].gap > 0.15
    upside = net()
    upside.set_table("b", [[0.1, 0.9], [0.9, 0.1]])
    assert G.compare(upside, p, G.Drawn(upside, "wbdp", draws=100_000)).pairs[0].verdict == G.OPPOSITE


def test_rare_or_few():
    n = net()
    p = crowd(n, 90)
    r = G.compare(n, p, G.Drawn(n, "wbdp", draws=40_000))
    assert r.problem and not r.pairs
    p = A.People("nobody", "", 0, {"w": np.zeros(0, np.int16), "b": np.zeros(0, np.int16)})
    assert not G.compare(n, p).pairs
    p = crowd(n, 1000)
    p.data = {"w": p.data["w"]}
    assert "two columns" in G.compare(n, p).problem
    # a pair that is far off but rests on few people is not called wrong
    x = G.Pair("a", "b", 120, 0.2, 0.2, 0.3, 0.17, 2.0, 0.8, 5.0, 0.2, 0.2, 1.0)
    assert x.verdict == G.UNSURE


def test_weights_and_missing_values():
    n = net()
    p = crowd(n, 60000)
    # people with both are asked only a quarter as often, and count four times
    two = (p.data["w"] == 0) & (p.data["b"] == 0)
    keep = ~two | (np.random.default_rng(3).random(p.n) < 0.25)
    q = A.People("w", "", int(keep.sum()), {i: v[keep] for i, v in p.data.items()}, weight=np.where(two[keep], 4.0, 1.0))
    r = G.compare(n, q, G.Drawn(n, "wbdp", draws=100_000))
    x = of(r, "w", "b")
    assert r.weighted and x.verdict == G.FITS and x.real_with == pytest.approx(0.9, abs=0.01)
    q.weight = None
    assert of(G.compare(n, q, G.Drawn(n, "wbdp", draws=100_000)), "w", "b").real_with < 0.75
    # a fasting column uses the fasting weight, the others the usual one
    q.weight, q.fasting, q.needs_fasting = np.ones(q.n), np.where(two[keep], 4.0, 1.0), {"b"}
    r = G.compare(n, q, G.Drawn(n, "wbdp", draws=100_000))
    assert of(r, "w", "b").real_with == pytest.approx(0.9, abs=0.01)
    # values missing at random change nothing
    p.data["b"] = np.where(np.random.default_rng(4).random(p.n) < 0.6, -1, p.data["b"]).astype(np.int16)
    x = of(G.compare(n, p, G.Drawn(n, "wbdp", draws=100_000)), "w", "b")
    assert x.real_with == pytest.approx(0.9, abs=0.01) and x.people == (p.data["b"] >= 0).sum() and not x.among


def test_questions_only_some_were_asked():
    n = net()
    p = crowd(n, 60000)
    p.data["p"] = np.where(p.data["d"] == 0, p.data["p"], -1).astype(np.int16)
    drawn = G.Drawn(n, "wbdp", draws=200_000)
    r = G.compare(n, p, drawn)
    assert not any({x.a, x.b} == {"d", "p"} for x in r.pairs)            # nothing to compare: all of them have D
    x = of(r, "w", "p")
    assert x.among == (("d", 0),) and x.verdict == G.FITS and x.net_with == pytest.approx(0.6, abs=0.02)
    assert x.people == (p.data["p"] >= 0).sum() and "D: yes" == G.among_words(n, x)
    assert not of(r, "w", "b").among
    # asked of some people more often than of others: nobody can say what to compare it with
    rng = np.random.default_rng(5)
    q = crowd(n, 60000)
    q.data["p"] = np.where(rng.random(q.n) < np.where(q.data["w"] == 0, 0.5, 0.1), q.data["p"], -1).astype(np.int16)
    r = G.compare(n, q, drawn)
    assert r.partial == ["p"] and not any("p" in (x.a, x.b) for x in r.pairs)


def test_one_kind_of_people_and_no_frequency():
    n = net()
    p = crowd(n, 60000)
    on = p.data["d"] == 0
    q = A.People("with D", "", int(on.sum()), {i: v[on] for i, v in p.data.items()})
    r = G.compare(n, q, G.Drawn(n, "wbdp", draws=200_000))
    assert r.same == {"d": 0} and {x.verdict for x in r.pairs} == {G.FITS} and len(r.pairs) == 3
    n.nodes["w"].basis = "not known"
    r = G.compare(n, p)
    assert r.skipped == ["w"] and not any("w" in (x.a, x.b) for x in r.pairs)


def test_part_of_the_other():
    n = net()
    p = crowd(n, 20000)
    p.data["b"] = np.where(p.data["w"] == 0, 0, 1).astype(np.int16)
    x = of(G.compare(n, p, G.Drawn(n, "wbdp", draws=100_000)), "w", "b")
    assert x.nested and x.real_with == 1 and np.isfinite(x.ratio)


def test_all_data_sets_together():
    n = net(tie=False)
    drawn = G.Drawn(n, "wbdp", draws=100_000)
    rs = [G.compare(n, crowd(net(), m, s), drawn) for s, m in ((1, 5000), (2, 30000), (3, 900))]
    r = G.pooled(rs)
    x = of(r, "w", "b")
    assert (x.sets, x.agree, x.verdict) == (3, 3, G.WEAK) and x.people == 35900 and r.people == 35900
    assert x.ratio == pytest.approx(81, rel=0.15) and x.low < x.ratio < x.high and x.real_with == pytest.approx(0.36 / 0.42, abs=0.02)
    assert G.pooled(rs[:1]) is None
    one, two = G.rows(n, [r, *rs])
    assert len(one) == 5 and all(len(k) == len(one[0]) for k in one) and all(len(k) == len(two[0]) for k in two)
    assert sum(one[1][3:8]) == one[1][2]


def test_stop():
    n = net()
    with pytest.raises(InterruptedError):
        G.Drawn(n, "wb").counts(progress=lambda k, of: k < 40000)


# ------------------------------------------------------------------ the window
def test_window(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QFileDialog
    from dwm.gui import accuracyview as V
    from dwm.gui.document import Document
    from tests.standins import strict
    app = QApplication.instance() or QApplication([])
    n = net(tie=False)
    paths = []
    for s in (1, 2):
        p = crowd(net(), 4000, s)
        path = tmp_path / f"people {s}.csv"
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow([n.nodes[i].name for i in p.data])
            w.writerows(zip(*[["yes" if x == 0 else "no" for x in v] for v in p.data.values()]))
        paths.append(str(path))
    monkeypatch.setattr(G, "DRAWS", 60_000)
    monkeypatch.setattr(G.Drawn.__init__, "__defaults__", (60_000, 20261223))
    doc = Document(n)
    d = V.AccuracyDialog(doc)

    def wait():
        end = time.time() + 60
        while d.job is not None and time.time() < end:
            app.processEvents()
            time.sleep(0.005)
        assert d.job is None
    d.show()
    d.load(paths)
    wait()
    d.mode.setCurrentIndex(d.mode.findData("pairs"))
    d._mode_picked()
    assert d.l_outcome.isHidden() and d.outcome.isHidden() and d.many.isHidden() and d.b_run.isEnabled() and d.about.isHidden()
    d.run()
    wait()
    assert d.table.rowCount() == 3 and d.table.item(0, 2).text() == "6" and d.table.horizontalHeaderItem(4).text() == "Too weak"
    assert not d.pair_scroll.isHidden() and d.persons.isHidden() and d.scroll.isHidden() and "counted twice" in d.reading.text()
    assert all(x.verdict != G.FITS for x in d.pairs.rows) and {d.pairs.rows[0].a, d.pairs.rows[0].b} == {"w", "b"}
    d.wrong.setChecked(False)
    assert len(d.pairs.rows) == 6
    d.about.setCurrentIndex(d.about.findData("p"))
    d._show()
    assert len(d.pairs.rows) == 3 and "Pills" in d.pairs.title
    assert not d.grab().isNull() and len(d.pairs._hit) == 3
    d.table.setCurrentCell(1, 0)
    assert len(d.pairs.rows) == 3 and d.about.currentData() == "p"
    out = str(tmp_path / "r.xlsx")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", strict(lambda *a, **k: (out, "")))
    d.save()
    assert "Saved" in d.said.text()
    d._picture().copy_image()
    # and back to the other tests
    d.mode.setCurrentIndex(0)
    d._mode_picked()
    assert not d.results and not d.outcome.isHidden() and d.pair_scroll.isHidden() and d.table.horizontalHeaderItem(6).text() == "Slope"
    d.done(0)
    e = V.AccuracyDialog(doc)
    e.done(0)
    doc.shutdown()
