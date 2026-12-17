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
    run.run(2000, tolerance=0.05, targets={"d"}, max_samples=2_000_000)
    assert run.worst_relative_error({"d"}) <= 0.05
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
