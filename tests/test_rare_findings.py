"""Estimated answers when the findings hardly ever occur together: they must rest on enough draws, or say that they do not."""
import numpy as np
import pytest

from dwm.core.engine import Engine
from dwm.core.model import Network
from dwm.core.sampling import InconsistentEvidence


def switch(seed, k=4):
    """Effects that are worked out by one node or another, depending on a condition: S decides whether E follows "if S" or
    "if not S" (the way a network holds numbers that only count in some people)."""
    rng = np.random.default_rng(seed)
    net = Network()
    roots = []
    for i in range(5):
        roots.append(net.add_node(f"R{i}").id)
        q = rng.uniform(0.05, 0.6)
        net.set_table(f"R{i}", [q, 1 - q])

    def noisy_table(nid, parents, low, high):
        net.add_node(nid)
        for p in parents:
            net.add_arc(p, nid)
        t = rng.uniform(low, high, (2,) * len(parents))
        net.set_table(nid, np.stack([t, 1 - t], axis=-1))
    noisy_table("S", list(rng.choice(roots, 3, replace=False)), 0.02, 0.6)
    for e in range(k):
        noisy_table(f"In{e}", list(rng.choice(roots + [f"E{j}" for j in range(e)], 2, replace=False)), 0.005, 0.2)
        noisy_table(f"Out{e}", list(rng.choice(roots, 2, replace=False)), 0.002, 0.05)
        net.add_node(f"E{e}")
        for p in ("S", f"In{e}", f"Out{e}") if e % 2 else ("S", f"Out{e}", f"In{e}"):
            net.add_arc(p, f"E{e}")
        t = np.zeros((2, 2, 2, 2))
        for s in range(2):
            for a in range(2):
                for b in range(2):
                    i, o = (a, b) if e % 2 else (b, a)
                    yes = i if s == 0 else o
                    t[s, a, b, yes] = 1.0
        net.set_table(f"E{e}", t)
    return net


def sampled(net, ev, m=20000, targets=None):
    eng = Engine(net)
    run = eng.sampling_run(ev, targets=targets)
    run.run(m)
    from dwm.core.engine import Result
    res = Result()
    run.fill(res)
    res.method = "sampling"
    return res


@pytest.mark.parametrize("seed", range(12))
def test_findings_behind_a_switch(seed):
    net = switch(seed)
    rng = np.random.default_rng(100 + seed)
    hard = lambda s: {"kind": "hard", "state": s}
    ev = {"S": hard(("yes", "no")[seed % 2])}
    for e in rng.choice(4, 3, replace=False):
        ev[f"E{e}"] = hard("yes")
    if seed % 3 == 0:
        ev.pop("S")
    if seed % 4 == 0:
        ev["R0"] = {"kind": "soft", "likelihood": [0.8, 0.3]}
    if seed % 5 == 0:
        ev["In1"] = {"kind": "do", "state": "no"}
    exact = net.engine().infer(ev)
    assert exact.method == "exact"
    if exact.error:                         # these findings cannot go together: the run finds that too
        with pytest.raises(InconsistentEvidence):
            sampled(net, ev)
        return
    res = sampled(net, ev, targets={"E0"} if seed % 2 else None)
    assert res.log_pe == pytest.approx(exact.log_pe, abs=0.12)
    assert res.ess >= 400 and not res.weak
    room = 0.004 if "S" in ev else 0.02     # with the condition open, a 1% way to the findings may go undrawn
    for i, p in exact.marginals.items():
        assert np.all(np.abs(res.marginals[i] - p) <= 5 * res.se[i] + room), (i, p, res.marginals[i], res.se[i])


def test_what_a_finding_implies_is_fixed():
    net = switch(1)
    run = Engine(net).sampling_run({"S": {"kind": "hard", "state": "no"}, "E1": {"kind": "hard", "state": "yes"}})
    assert run.fixed["Out1"] == 0 and "In1" not in run.fixed


def lone(n):
    """F is likely only when n rare things come together, and each one that is missing makes it 500 times rarer."""
    net = Network()
    for i in range(n):
        net.add_node(f"A{i}")
        net.set_table(f"A{i}", [0.05, 0.95])
        net.add_node(f"B{i}")
        net.add_arc(f"A{i}", f"B{i}")
        net.set_table(f"B{i}", [[0.9, 0.1], [0.01, 0.99]])
    net.add_node("F")
    for i in range(n):
        net.add_arc(f"B{i}", "F")
    t = 0.9 * 0.002 ** np.indices((2,) * n).sum(axis=0)
    net.set_table("F", np.stack([t, 1 - t], axis=-1))
    return net


def test_goes_on_until_enough_draws_are_usable_or_says_so():
    net = lone(3)
    ev = {"F": {"kind": "hard", "state": "yes"}}
    res = sampled(net, ev, 2000)
    assert res.samples > 2000
    exact = net.engine().infer(ev)
    if not res.weak:
        assert res["A0"][0] == pytest.approx(exact["A0"][0], abs=0.15)
    net = lone(6)
    res = sampled(net, ev, 1000)
    assert res.samples == 10000 and "far off" in res.weak and type(res).from_dict(res.to_dict()).weak
    assert not sampled(net, {}, 1000).weak and sampled(net, {}, 1000).samples == 1000


def test_a_risk_factor_nobody_knows_does_not_make_findings_rarer():
    net = Network()
    net.add_node("A")
    net.set_table("A", [0.25, 0.75])
    for i in range(6):
        net.add_node(f"U{i}").basis = "not known"
    net.add_node("B")
    net.add_arc("A", "B")
    for i in range(6):
        net.add_arc(f"U{i}", "B")
    t = np.full((2,) * 7, 0.5)
    t[(0,) + (1,) * 6], t[(1,) + (1,) * 6] = 0.4, 0.1
    net.set_table("B", np.stack([t, 1 - t], axis=-1))
    ev = {"B": {"kind": "hard", "state": "yes"}}
    want = np.log(0.25 * 0.4 + 0.75 * 0.1)
    assert net.engine().infer(ev).log_pe == pytest.approx(want)
    assert net.engine().infer({}).log_pe == pytest.approx(0)
    assert sampled(net, ev).log_pe == pytest.approx(want, abs=0.03) and sampled(net, {}).log_pe == pytest.approx(0)
    assert net.engine().infer(ev)["A"][0] == pytest.approx(0.1 / 0.175) == pytest.approx(sampled(net, ev)["A"][0], abs=0.02)
    states, p = net.engine().mpe(ev)
    assert states["A"] == "yes" and p == pytest.approx(np.log(0.1))


def test_marked_targets_in_a_large_network_assume_the_same(monkeypatch):
    """The background run works out targets exactly and the rest by drawing: both take an unknown risk factor as absent."""
    from dwm.gui.calcjob import CalcJob
    net = Network()
    net.add_node("U").basis = "not known"
    net.add_node("B")
    net.add_arc("U", "B")
    net.set_table("B", [[0.9, 0.1], [0.2, 0.8]])
    net.nodes["B"].target = True
    want = net.engine().infer({})["B"][0]
    monkeypatch.setattr(Engine, "compiled", lambda self: None)
    job = CalcJob(net, 2000)
    res = job._work()
    assert res.method == "mixed" and want == pytest.approx(0.2) and res["B"][0] == pytest.approx(0.2)
