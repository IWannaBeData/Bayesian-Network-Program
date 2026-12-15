import math
import numpy as np
import pytest
from dwm.core.model import Network
from dwm.core import definitions as D
from tests.util import random_net, brute_joint


def brute_marginals(net, like=None, do=None):
    ids, joint = brute_joint(net, do)
    if like:
        for nid, vec in like.items():
            shape = [1] * len(ids)
            shape[ids.index(nid)] = len(vec)
            joint = joint * np.array(vec).reshape(shape)
    pe = joint.sum()
    out = {}
    for k, nid in enumerate(ids):
        axes = tuple(a for a in range(len(ids)) if a != k)
        out[nid] = joint.sum(axis=axes) / pe
    return out, pe, ids, joint


@pytest.mark.parametrize("seed", range(25))
def test_exact_matches_brute_force(seed):
    rng = np.random.default_rng(seed)
    net = random_net(rng, n_nodes=int(rng.integers(3, 10)), noisy_prob=0.25, effects_prob=0.2)
    ids = list(net.nodes)
    like, do = {}, {}
    for nid in rng.choice(ids, size=min(3, len(ids)), replace=False):
        n = net.nodes[str(nid)]
        r = rng.random()
        if r < 0.4:
            si = int(rng.integers(n.n))
            net.observe(n.id, si)
            v = np.zeros(n.n); v[si] = 1
            like[n.id] = v
        elif r < 0.7:
            v = rng.random(n.n) + 0.05
            net.observe_soft(n.id, v.tolist())
            like[n.id] = v
        else:
            si = int(rng.integers(n.n))
            net.intervene(n.id, si)
            do[n.id] = si
            v = np.zeros(n.n); v[si] = 1
            like[n.id] = v
    want, pe, _, _ = brute_marginals(net, like, do)
    res = net.engine().infer()
    assert res.method == "exact" and not res.error
    for nid in ids:
        np.testing.assert_allclose(res[nid], want[nid], atol=1e-9)
    assert math.isclose(math.exp(res.log_pe), pe, rel_tol=1e-9)


def test_noisy_chain_decomposition_matches_full_table():
    rng = np.random.default_rng(7)
    net = Network()
    parents = []
    for i in range(8):
        net.add_node(f"c{i}", states=["yes", "no"])
        net.set_table(f"c{i}", [0.1 + 0.08 * i, 0.9 - 0.08 * i])
        parents.append(f"c{i}")
    net.add_node("y", states=["severe", "mild", "none"], parents=parents)
    y = net.nodes["y"]
    y.def_type = "noisy"
    y.noisy = {"leak": [0.01, 0.04, 0.95], "strengths": {p: {"yes": rng.dirichlet([1, 1, 2]).tolist()} for p in parents}}
    net.add_node("t", states=["pos", "neg"], parents=["y"], cpt=[0.9, 0.1, 0.5, 0.5, 0.05, 0.95])
    net.touch_structure()
    net.observe("t", "pos")
    net.observe("c3", "yes")
    comp = net.engine().compiled()
    assert any(k == "chain" for k, *_ in comp.specs)
    like = {"t": [1, 0], "c3": [1, 0]}
    want, pe, _, _ = brute_marginals(net, like)
    res = net.engine().infer()
    for nid in net.nodes:
        np.testing.assert_allclose(res[nid], want[nid], atol=1e-9)


@pytest.mark.parametrize("seed", range(10))
def test_mpe(seed):
    rng = np.random.default_rng(100 + seed)
    net = random_net(rng, n_nodes=7)
    n0 = net.nodes["v6"]
    net.observe("v6", 0)
    ids, joint = brute_joint(net)
    shape = [1] * len(ids)
    v = np.zeros(n0.n); v[0] = 1
    shape[ids.index("v6")] = n0.n
    joint = joint * v.reshape(shape)
    best = np.unravel_index(int(np.argmax(joint)), joint.shape)
    assign, logp = net.engine().mpe()
    assert math.isclose(math.exp(logp), joint.max(), rel_tol=1e-9)
    got = tuple(net.nodes[i].state_index(assign[i]) for i in ids)
    assert math.isclose(joint[got], joint.max(), rel_tol=1e-9)


def test_asia():
    from dwm.examples import asia
    net = asia()
    r = net.query()
    assert abs(r["tuberculosis"]["yes"] - 0.0104) < 1e-4
    assert abs(r["lung_cancer"]["yes"] - 0.055) < 1e-4
    assert abs(r["bronchitis"]["yes"] - 0.45) < 1e-4
    assert abs(r["xray"]["abnormal"] - 0.11029) < 1e-4
    assert abs(r["dyspnea"]["yes"] - 0.43597) < 1e-4
    net["xray"].observe("abnormal")
    net["dyspnea"].observe("yes")
    net["smoker"].observe("yes")
    r = net.query()
    # classic posterior: P(lung cancer | smoker, abnormal xray, dyspnea)
    assert abs(r["lung_cancer"]["yes"] - 0.7237) < 2e-3


def test_sampling_close_to_exact():
    rng = np.random.default_rng(3)
    net = random_net(rng, n_nodes=9)
    net.observe("v8", 0)
    exact = net.engine().infer()
    res_ = type(exact)()
    eng = net.engine()
    eng._sample(net.evidence, None, res_, 200000)
    for nid in net.nodes:
        np.testing.assert_allclose(res_.marginals[nid], exact[nid], atol=0.02)
    assert abs(res_.log_pe - exact.log_pe) < 0.05


def test_inconsistent_evidence():
    net = Network()
    net.add_node("a", cpt=[1.0, 0.0])
    net.add_node("b", parents=["a"], cpt=[1, 0, 0, 1])
    net.observe("b", "no")
    res = net.engine().infer()
    assert res.error
