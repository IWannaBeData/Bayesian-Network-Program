import numpy as np
from dwm.core import learn as L
from dwm.examples import asia


def test_update_recovers_truth_and_scores(tmp_path):
    truth = asia()
    hdr, rows = L.generate_cases(truth, 6000, seed=1)
    p = tmp_path / "cases.csv"
    L.write_table(str(p), hdr, rows)
    h2, r2 = L.read_table(str(p))
    net = asia()
    net.set_table("lung_cancer", [0.5, 0.5, 0.5, 0.5])
    net.set_table("bronchitis", [0.5, 0.5, 0.5, 0.5])
    data = L.encode(net, h2, r2)
    assert set(data) == set(net.nodes)
    prop = L.update_from_data(net, data, prior_weight=5)
    L.apply_update(net, prop)
    np.testing.assert_allclose(net.nodes["bronchitis"].table, truth.nodes["bronchitis"].table, atol=0.04)
    np.testing.assert_allclose(net.nodes["lung_cancer"].table, truth.nodes["lung_cancer"].table, atol=0.03)
    sc = L.score_cases(net, {k: v[:400] for k, v in data.items()}, "bronchitis")
    assert sc["accuracy"] > 0.6 and 0.5 < sc["auc"] <= 1
    hdr3, out = L.batch_infer(net, {k: v[:5] for k, v in data.items()}, ["lung_cancer"])
    assert len(out) == 5 and len(hdr3) == 2


def test_em_with_missing():
    truth = asia()
    hdr, rows = L.generate_cases(truth, 1500, seed=2, missing=0.15)
    net = asia()
    net.set_table("bronchitis", [0.5, 0.5, 0.5, 0.5])
    data = L.encode(net, hdr, rows)
    prop = L.update_from_data(net, data, nodes=["bronchitis"], prior_weight=2, max_iter=6)
    new = prop["bronchitis"]["new"]
    np.testing.assert_allclose(new, truth.nodes["bronchitis"].table, atol=0.08)
