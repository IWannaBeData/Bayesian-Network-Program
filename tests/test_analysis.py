import math
import numpy as np
import pytest
from dwm.core import analysis as A, definitions as D
from dwm.core.model import Network
from dwm.examples import asia
from tests.util import random_net, brute_joint


def test_dsep():
    net = asia()
    assert A.d_separated(net, "visit_to_asia", "smoker", set())
    assert not A.d_separated(net, "visit_to_asia", "smoker", {"dyspnea"})
    assert A.d_separated(net, "xray", "dyspnea", {"tb_or_cancer", "bronchitis"})
    assert A.active_path(net, "visit_to_asia", "smoker", {"xray"}) is not None
    assert A.active_path(net, "visit_to_asia", "smoker", set()) is None


@pytest.mark.parametrize("seed", range(8))
def test_sensitivity_function_exact(seed):
    rng = np.random.default_rng(200 + seed)
    net = random_net(rng, n_nodes=7)
    net.observe("v6", 0)
    target = "v2"
    rows = A.sensitivity(net, target, 0)
    f0 = net.query(target)[net.nodes[target].states[0].name]
    assert rows
    for r in rows[:6] + rows[-3:]:
        n = net.nodes[r["node"]]
        idx = r["index"]
        for x in (r["lo"], r["hi"]):
            t = n.table.copy()
            old = t[idx]
            row = t[idx[:-1]].copy()
            scale = (1 - x) / (1 - old)
            row = row * scale
            row[idx[-1]] = x
            saved = n.table.copy()
            n.table[idx[:-1]] = row
            net.touch_params(n)
            got = net.query(target)[net.nodes[target].states[0].name]
            a1, a0, b1, b0 = r["coef"]
            want = (a1 * x + a0) / (b1 * x + b0)
            n.table = saved
            net.touch_params(n)
            assert math.isclose(got, want, rel_tol=1e-7, abs_tol=1e-9)
        a1, a0, b1, b0 = r["coef"]
        assert math.isclose((a1 * r["value"] + a0) / (b1 * r["value"] + b0), f0, rel_tol=1e-8)


def test_voi_matches_brute():
    rng = np.random.default_rng(5)
    net = random_net(rng, n_nodes=6)
    rows = A.value_of_information(net, "v3")
    ids, joint = brute_joint(net)
    k3 = ids.index("v3")
    for r in rows:
        kx = ids.index(r["node"])
        axes = tuple(a for a in range(len(ids)) if a not in (k3, kx))
        j = joint.sum(axis=axes)
        if kx < k3:
            j = j.T
        pt, px = j.sum(1), j.sum(0)
        mi = sum(j[a, b] * math.log2(j[a, b] / (pt[a] * px[b])) for a in range(j.shape[0]) for b in range(j.shape[1]) if j[a, b] > 0)
        assert math.isclose(r["mi"], mi, abs_tol=1e-9)


def test_reverse_arc_keeps_joint():
    rng = np.random.default_rng(11)
    for _ in range(10):
        net = random_net(rng, n_nodes=6)
        ids0, j0 = brute_joint(net)
        arcs = list(net.arcs)
        done = False
        for (p, c) in arcs:
            try:
                A.reverse_arc(net, p, c)
                done = True
                break
            except Exception:
                continue
        assert done
        ids1, j1 = brute_joint(net)
        assert ids0 == ids1
        np.testing.assert_allclose(j0, j1, atol=1e-10)


def test_impact_conflict_uncertainty_utilities():
    net = asia()
    net["xray"].observe("abnormal")
    net["dyspnea"].observe("yes")
    imp = A.evidence_impact(net, "lung_cancer", "yes")
    assert len(imp["findings"]) == 2 and imp["posterior"] > imp["prior"]
    c = A.conflict(net)
    assert c["n"] == 2
    n = net.nodes["lung_cancer"]
    n.table_lo = np.full(n.table.shape, np.nan)
    n.table_hi = np.full(n.table.shape, np.nan)
    n.table_lo[0, 0], n.table_hi[0, 0] = 0.05, 0.2
    u = A.uncertainty(net, runs=60)
    assert u["lung_cancer"]["lo"][0] < u["lung_cancer"]["mean"][0] < u["lung_cancer"]["hi"][0]
    # decisions
    net.add_node("treat", kind="decision", states=["treat", "wait"])
    net.add_node("benefit", kind="utility")
    net.add_arc("treat", "benefit")
    net.add_arc("lung_cancer", "benefit")
    net.set_table("benefit", [80, -10, 0, 0])
    eu = A.expected_utilities(net)
    p = net.query("lung_cancer")["yes"]
    assert math.isclose(eu["treat"]["treat"], 80 * p - 10 * (1 - p), rel_tol=1e-9)
    assert eu["treat"]["wait"] == 0


def test_expressions_and_influence():
    net = Network()
    net.add_node("smoker", cpt=[0.3, 0.7])
    net.add_node("obesity", cpt=[0.4, 0.6])
    net.add_node("dz", parents=["smoker", "obesity"])
    n = net.nodes["dz"]
    n.def_type = "expression"
    n.expression = "odds_ratio(0.1, 2.0 if smoker else 1, 3.0 if obesity == 'yes' else 1)"
    net.touch_structure()
    t = D.full_cpt(net, n)
    o = 0.1 / 0.9
    assert math.isclose(t[0, 0, 0], o * 6 / (1 + o * 6))
    assert math.isclose(t[1, 1, 0], 0.1)
    n.expression = "noisy_or(0.6*smoker, 0.3*obesity, leak=0.05)"
    net.touch_params(n)
    t = D.full_cpt(net, n)
    assert math.isclose(t[0, 0, 0], 1 - 0.95 * 0.4 * 0.7)
    s, sign = A.influence(net, "smoker", "dz")
    assert s > 0 and sign == 1
    n.expression = "__import__('os')"
    net.touch_params(n)
    assert D.validate(net, n)
    # effects node equals expression
    net.set_def_type("dz", "table")
    n.def_type = "effects"
    n.effects = {"scale": "odds", "baseline": [0.1, 0.9], "factors": {"smoker": {"yes": {"v": [2.0]}}, "obesity": {"yes": {"v": [3.0]}}}}
    net.touch_structure()
    t = D.full_cpt(net, n)
    assert math.isclose(t[0, 0, 0], o * 6 / (1 + o * 6))
    rows = A.sensitivity(net, "dz", "yes")
    assert any(r["kind"] == "effects" for r in rows)
    g = A.goal_seek(net, "dz", "yes", 0.5)
    assert isinstance(g, list)


def test_a_node_set_by_intervention_does_not_join_its_causes():
    """Observing a common effect links its causes; setting it from outside (an intervention) does not, because the
    arrows into it are cut. Show connection uses this."""
    from dwm.core import analysis as A
    from dwm.core.model import Network
    net = Network("collider")
    p1, p2, x = net.add_node(name="P1"), net.add_node(name="P2"), net.add_node(name="X")
    net.add_arc(p1.id, x.id)
    net.add_arc(p2.id, x.id)
    assert A.active_path(net, p1.id, p2.id, observed=set()) is None
    assert A.active_path(net, p1.id, p2.id, observed={x.id}) == [p1.id, x.id, p2.id]
    assert A.active_path(net, p1.id, p2.id, observed={x.id}, cut={x.id}) is None
    assert A.d_separated(net, p1.id, p2.id, observed={x.id}, cut={x.id})
    assert not A.d_separated(net, p1.id, p2.id, observed={x.id})
    # a chain through the set node is blocked too, and the node itself is still reached from below
    y = net.add_node(name="Y")
    net.add_arc(x.id, y.id)
    assert A.active_path(net, p1.id, y.id, observed={x.id}, cut={x.id}) is None
    assert A.active_path(net, x.id, y.id, observed=set(), cut={x.id}) == [x.id, y.id]
