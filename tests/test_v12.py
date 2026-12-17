"""Version 1.2: low-memory sampling, rare events, error bars, scope."""
import numpy as np
import pytest

from dwm.core.engine import Engine, Result
from dwm.core.model import Network
from dwm.core.sampling import SamplingRun


def random_net(seed, n=25, maxpar=3):
    rng = np.random.default_rng(seed)
    net = Network("t")
    ids = []
    for i in range(n):
        k = int(rng.choice((2, 3)))
        net.add_node(f"n{i}", states=[f"s{j}" for j in range(k)])
        ps = list(rng.choice(ids, size=min(len(ids), int(rng.integers(0, maxpar + 1))), replace=False)) if ids else []
        for p in ps:
            net.add_arc(p, f"n{i}")
        t = rng.random(net.nodes[f"n{i}"].table.shape) ** 3 + 1e-3
        net.set_table(f"n{i}", t, normalize=True)
        ids.append(f"n{i}")
    return net, rng


def rare_net():
    net = Network("r")
    net.add_node("rf", states=["yes", "no"])
    net.set_table("rf", [0.01, 0.99])
    net.add_node("d", states=["yes", "no"])
    net.add_arc("rf", "d")
    net.set_table("d", [[1e-5, 1 - 1e-5], [1e-7, 1 - 1e-7]])
    net.add_node("s", states=["yes", "no"])
    net.add_arc("d", "s")
    net.set_table("s", [[0.9, 0.1], [0.001, 0.999]])
    net.add_node("t", states=["yes", "no"])
    net.add_arc("d", "t")
    net.set_table("t", [[0.8, 0.2], [0.01, 0.99]])
    return net


@pytest.mark.parametrize("seed", range(6))
def test_sampling_matches_exact_with_every_kind_of_finding(seed):
    net, rng = random_net(seed)
    eng = Engine(net)
    ev = {}
    for i in rng.choice(25, 3, replace=False):
        ev[f"n{i}"] = {"kind": "hard", "state": net.nodes[f"n{i}"].state_names[0]}
    ev["n5"] = {"kind": "soft", "likelihood": [0.2, 0.9, 0.5][:net.nodes["n5"].n]}
    ev["n9"] = {"kind": "do", "state": net.nodes["n9"].state_names[-1]}
    exact = eng.infer(ev)
    assert exact.method == "exact"
    r = Result()
    eng.sampling_run(ev).run(100000).fill(r)
    assert abs(r.log_pe - exact.log_pe) < 0.03
    for i in net.nodes:
        d = np.abs(r.marginals[i] - exact.marginals[i])
        assert d.max() < 0.012, (i, d)
        se = r.se[i]
        assert np.all(d <= 5 * se + 1e-9), (i, d, se)       # the error bars are honest


@pytest.mark.parametrize("ev", [{}, {"rf": {"state": "yes"}}, {"s": {"state": "yes"}},
                                {"s": {"state": "yes"}, "t": {"state": "yes"}}])
def test_rare_event_is_not_lost(ev):
    net = rare_net()
    eng = Engine(net)
    exact = eng.infer(ev)["d"][0]
    r = Result()
    eng.sampling_run(ev, targets={"d"}).run(20000).fill(r)
    got, se = r["d"][0], r.se["d"][0]
    assert got > 0
    assert abs(got - exact) <= max(5 * se, 0.02 * exact), (got, exact, se)


def test_batches_give_the_same_answer_as_one_run():
    net, rng = random_net(11)
    ev = {"n20": {"state": net.nodes["n20"].state_names[0]}}
    exact = Engine(net).infer(ev)
    run = SamplingRun(net, ev, rng=np.random.default_rng(3), memory_bytes=1)     # forces the smallest batch
    assert run.batch == 200
    run.run(40000)
    assert run.batches >= 190
    r = Result()
    run.fill(r)
    for i in net.nodes:
        assert np.abs(r.marginals[i] - exact.marginals[i]).max() < 0.02


def test_weights_far_apart_between_batches_do_not_overflow():
    net = Network("w")
    prev = None
    for i in range(400):
        net.add_node(f"c{i}", states=["a", "b"])
        if prev:
            net.add_arc(prev, f"c{i}")
            net.set_table(f"c{i}", [[0.9, 0.1], [0.2, 0.8]])
        prev = f"c{i}"
    net.add_node("leafs", states=["a", "b"])
    ev = {f"c{i}": {"state": "a"} for i in range(1, 400, 2)}
    exact = Engine(net).infer(ev)
    run = SamplingRun(net, ev, rng=np.random.default_rng(5), memory_bytes=1)
    run.run(4000)
    r = Result()
    run.fill(r)
    assert np.isfinite(r.log_pe)
    assert abs(r.log_pe - exact.log_pe) < 0.05 * abs(exact.log_pe)
    for i in net.nodes:
        assert np.all(np.isfinite(r.marginals[i]))
        assert np.abs(r.marginals[i] - exact.marginals[i]).max() < 0.05


def test_tolerance_keeps_going_until_precise():
    net = rare_net()
    eng = Engine(net)
    run = eng.sampling_run({"s": {"state": "yes"}}, targets={"d"})
    run.run(2000)
    rough = run.worst_relative_error({"d"})
    run.run(2000, tolerance=rough / 4, targets={"d"}, max_samples=2_000_000)
    assert run.worst_relative_error({"d"}) <= rough / 4
    assert run.count > 2000
    p, se = run.marginal("d")
    exact = eng.infer({"s": {"state": "yes"}})["d"]
    assert abs(p[0] - exact[0]) < 5 * se[0]


def test_impossible_evidence_is_reported():
    net = Network("i")
    net.add_node("a", states=["x", "y"])
    net.set_table("a", [1.0, 0.0])
    net.add_node("b", states=["x", "y"])
    net.add_arc("a", "b")
    net.set_table("b", [[1.0, 0.0], [0.5, 0.5]])
    from dwm.core.sampling import InconsistentEvidence
    run = SamplingRun(net, {"b": {"state": "y"}})
    run.run(2000)
    with pytest.raises(InconsistentEvidence):
        run.fill(Result())


def test_scope_targets_only_touches_what_matters():
    net, rng = random_net(21, n=40)
    net.nodes["n10"].target = True
    eng = Engine(net)
    ev = {"n3": {"state": net.nodes["n3"].state_names[0]}}
    full = eng.infer(ev)
    part = eng.infer(ev, scope="targets")
    keep = eng.relevant({"n10"}, ev)
    assert set(part.marginals) == keep
    assert len(keep) < len(net.nodes)
    assert np.allclose(part["n10"], full["n10"], atol=1e-12)


# ---------------------------------------------------------------- the window with a large network

import json
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def big_net(n=900, seed=3):
    rng = np.random.default_rng(seed)
    net = Network("big")
    subs = [net.add_submodel(f"Section {s}").id for s in range(n // 50)]
    for i in range(n):
        net.add_node(f"n{i}", x=(i % 10) * 180, y=(i % 50 // 10) * 110, submodel=subs[i // 50])
    for i in range(1, n):
        for p in set(rng.integers(max(0, i - 60), i, size=min(i, 2)).tolist()):
            net.add_arc(f"n{p}", f"n{i}")
    for i in range(n):
        nd = net.nodes[f"n{i}"]
        t = rng.random(nd.table.shape) ** 3 + 0.01
        nd.table = t / t.sum(-1, keepdims=True)
    net.touch_params()
    return net


@pytest.fixture
def heavy(monkeypatch):
    import dwm.gui.document as DD
    monkeypatch.setattr(DD, "HEAVY_NODES", 300)
    return DD


def _same(doc):
    last = doc.snapshot_dict(doc._undo[-1][1])
    now = json.loads(json.dumps(doc.net.to_dict(), ensure_ascii=False))
    return last == now


def _verify_all(doc):
    for _ in range(400):
        doc._verify_some(budget=0.05, force=True)


def test_quick_undo_snapshots_hold_every_change(app, heavy):
    from dwm.core.model import Source
    from dwm.gui.document import Document
    doc = Document(big_net())
    try:
        assert doc.heavy()
        net = doc.net
        assert doc._snap_nodes["nb"] > 1 and doc._snap_arcs["nb"] > 1
        rng = np.random.default_rng(0)
        states = [json.loads(json.dumps(net.to_dict()))]
        for step in range(60):
            kind = step % 8
            nid = f"n{int(rng.integers(0, 900))}"
            n = net.nodes.get(nid)
            if kind == 0 and n is not None:
                net.observe(nid, "yes")
                doc.commit("Observe", "evidence")
            elif kind == 1 and n is not None:
                n.description = f"text {step}"
                doc.commit("Describe", "info")
            elif kind == 2:
                doc.add_node("chance", 5.0, 5.0)
            elif kind == 3 and n is not None:
                t = rng.random(n.table.shape) + 0.1
                net.set_table(nid, t, normalize=True)
                doc.commit("Table", "params")
            elif kind == 4 and n is not None:
                doc.rename_node(nid, f"Renamed {step}")
            elif kind == 5 and n is not None and len(net.nodes) > 850:
                net.remove_node(nid)
                doc.commit("Delete", "structure")
            elif kind == 6:
                a = list(net.arcs.values())[int(rng.integers(0, len(net.arcs)))]
                a.relation = "causes"
                a.notes = f"note {step}"
                doc.commit("Arrow", "info")
            elif kind == 7 and n is not None:
                n.x += 10
                doc.commit("Move", "look")
            assert _same(doc), f"step {step} (kind {kind}) was not recorded"
            states.append(json.loads(json.dumps(net.to_dict())))
        # a change that leaves no mark (a list changed in place on a node nobody selected) is found in idle time
        n = doc.net.nodes["n17"]
        n.sources.append(Source(citation="Example entry (not a real study)"))
        doc.commit("Hidden", "info")
        if not _same(doc):
            _verify_all(doc)
        assert _same(doc)
        states.append(json.loads(json.dumps(doc.net.to_dict())))
        # undo all the way back and redo all the way forward
        for want in reversed(states[:-1]):
            doc.undo()
            assert json.loads(json.dumps(doc.net.to_dict())) == want
        for want in states[1:]:
            doc.redo()
            assert json.loads(json.dumps(doc.net.to_dict())) == want
        # after the undos and redos, new edits are still recorded
        doc.net.nodes["n3"].notes = "after"
        doc.commit("Note", "info")
        assert _same(doc)
    finally:
        doc.shutdown()


def test_large_network_is_calculated_in_the_background(app, heavy, tmp_path):
    from dwm.gui.mainwindow import MainWindow
    w = MainWindow(big_net(1200, seed=5))
    doc = w.doc
    try:
        assert doc.heavy() and doc.calculating()
        assert doc.wait_for_results(120)
        r = doc.results
        assert r is not None and not r.error and len(r.marginals) == 1200
        doc.net.observe("n7", "yes")
        doc.commit("Observe", "evidence")
        assert doc.calculating() and doc.stale
        assert "earlier" in w.method_label.text().lower()
        assert doc.wait_for_results(120) and not doc.stale
        assert doc.results["n7"][0] == 1.0
        if doc.results.method != "exact":
            doc.net.nodes["n1100"].target = True
            doc.run_precise(0.01, 60000)
            assert doc.wait_for_results(300)
        path = str(tmp_path / "big.dwm")
        assert w._write(path)
        from dwm import io as IO
        net2 = IO.load(path)
        assert net2.kept and "results" in net2.kept
        w2 = MainWindow(net2, path)       # as File > Open does from a window that already holds a network
        try:
            assert not w2.doc.calculating()
            assert w2.doc.results is not None and len(w2.doc.results.marginals) == 1200
            assert np.allclose(w2.doc.results["n9"], doc.results["n9"])
        finally:
            w2.doc.shutdown()
            w2._closing = True
            w2.close()
    finally:
        doc.shutdown()
        doc.dirty = False
        w.close()


def test_stop_keeps_answers_and_the_run_can_be_continued(app, heavy):
    from dwm.gui.document import Document
    net = big_net(1500, seed=9)
    for i in range(1, 1500, 3):                       # tangle it so that sampling is needed
        for j in (i + 37, i + 211, i + 613):
            if j < 1500 and (f"n{i}", f"n{j}") not in net.arcs and len(net.nodes[f"n{j}"].parents) < 6:
                net.add_arc(f"n{i}", f"n{j}")
    net.settings["samples"] = 4000
    net.settings["memory_fraction"] = 0.0001
    doc = Document(net)
    try:
        assert doc.wait_for_results(300)
        if doc.results.method == "exact":
            pytest.skip("this machine solves the test network exactly")
        net.nodes["n1400"].target = True
        doc.run_precise(0.0005, 400000)
        from PySide6.QtCore import QCoreApplication
        t0 = time.time()
        while (doc.job is None or doc.job.run_obj is None or doc.job.run_obj.count < 4000) and time.time() - t0 < 120:
            QCoreApplication.processEvents()
            time.sleep(0.01)
        doc.stop_job()
        assert doc.wait_for_results(120)
        assert doc.results is not None and doc.results.samples >= 4000
        assert doc.saved_run is not None and doc.precise
        before = doc.results.samples
        doc.precise["max_samples"] = before + 8000
        doc.continue_run()
        assert doc.wait_for_results(300)
        assert doc.results.samples > before
    finally:
        doc.shutdown()
