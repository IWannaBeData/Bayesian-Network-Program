import importlib.util
import os
import subprocess
import sys

import numpy as np
import pytest

from dwm import io as IO
from dwm.core import definitions as D
from dwm.core.model import Network, Source, Attachment
from dwm.examples import asia
from dwm.io import code, misc
from tests.util import random_net


def same_tables(a: Network, b: Network, atol=1e-9):
    assert set(a.nodes) == set(b.nodes)
    for i, n in a.nodes.items():
        m = b.nodes[i]
        assert n.state_names == m.state_names, i
        assert set(n.parents) == set(m.parents), i
        ta, tb = D.full_cpt(a, n), D.full_cpt(b, m)
        if n.parents != m.parents:
            perm = [m.parents.index(p) for p in n.parents] + [len(n.parents)]
            tb = np.transpose(tb, perm)
        np.testing.assert_allclose(ta, tb, atol=atol, err_msg=i)


@pytest.mark.parametrize("ext", [".dwm", ".json", ".xdsl", ".net", ".bif", ".xml", ".dne"])
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_round_trip(tmp_path, ext, seed):
    rng = np.random.default_rng(seed)
    net = random_net(rng, n_nodes=7, noisy_prob=0.3, effects_prob=0.2)
    net.nodes["v1"].sources.append(Source(citation="Knol 2006", measure="RR", value="1.37", ci_low="1.14", ci_high="1.63"))
    net.nodes["v1"].custom["grade"] = "A"
    key = net.add_blob(b"\x89PNG fake")
    net.nodes["v1"].attachments.append(Attachment(name="fig1.png", mime="image/png", blob=key))
    net.add_submodel("Group A", id="grp")
    net.nodes["v2"].submodel = "grp"
    p = str(tmp_path / ("m" + ext))
    IO.save(net, p)
    back = IO.load(p)
    same_tables(net, back, atol=1e-8)
    if ext == ".dwm":
        assert back.nodes["v1"].sources[0].value == "1.37"
        assert back.blobs[key] == b"\x89PNG fake"
        assert back.nodes["v2"].submodel == "grp"
        assert back.nodes["v1"].custom == {"grade": "A"}
    if ext == ".xdsl":
        assert back.nodes["v2"].submodel == "grp"
    if ext not in (".dwm", ".json"):
        assert os.path.exists(str(tmp_path / "m.info.json"))


def test_asia_all_formats_same_answers(tmp_path):
    net = asia()
    want = net.query()
    for ext in [".xdsl", ".net", ".bif", ".xml", ".dne", ".dwm"]:
        p = str(tmp_path / ("asia" + ext))
        IO.save(net, p)
        got = IO.load(p).query()
        for k in want:
            for (s1, v1), (s2, v2) in zip(want[k].items(), got[k].items()):
                assert abs(v1 - v2) < 1e-9, (ext, k)


def test_python_export_runs(tmp_path):
    net = asia()
    p = tmp_path / "asia_model.py"
    code.save_python(net, str(p))
    spec = importlib.util.spec_from_file_location("asia_model", str(p))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    net["xray"].observe("abnormal")
    net["smoker"].observe("yes")
    want = net.query()
    got = mod.query(None, {"xray": "abnormal", "smoker": "yes"})
    for k in want:
        for s in want[k]:
            assert abs(want[k][s] - got[k][s]) < 1e-9
    soft = mod.query("lung_cancer", None, {"xray": {"abnormal": 0.8, "normal": 0.2}})
    net.clear_evidence()
    net["xray"].observe_soft({"abnormal": 0.8, "normal": 0.2})
    assert abs(soft["yes"] - net.query("lung_cancer")["yes"]) < 1e-9
    out = subprocess.run([sys.executable, str(p)], capture_output=True, text=True)
    assert out.returncode == 0 and "Lung cancer" in out.stdout


def test_other_exports(tmp_path):
    net = asia()
    for ext in [".uai", ".graphml", ".dot", ".R"]:
        IO.save(net, str(tmp_path / ("a" + ext)))
        assert os.path.getsize(str(tmp_path / ("a" + ext))) > 100
    misc.export_csv_folder(net, str(tmp_path / "csv"))
    assert set(os.listdir(str(tmp_path / "csv"))) == {"nodes.csv", "arcs.csv", "tables.csv", "sources.csv"}
    assert "TabularCPD" in code.pgmpy_source(net)


def test_rename_and_structure_edits():
    net = asia()
    want = net.query("dyspnea")
    net.rename_node("tb_or_cancer", "either")
    assert net.query("dyspnea") == want
    net.move_state("smoker", 0, 1)
    got = net.query("dyspnea")
    assert abs(got["yes"] - want["yes"]) < 1e-12
    net.reorder_parents("dyspnea", ["bronchitis", "either"])
    assert abs(net.query("dyspnea")["yes"] - want["yes"]) < 1e-12
    net.add_state("smoker", "former")
    assert abs(sum(net.query("smoker").values()) - 1) < 1e-12
    assert abs(net.query("dyspnea")["yes"] - want["yes"]) < 1e-12
    net.remove_state("smoker", 2)
    assert abs(net.query("dyspnea")["yes"] - want["yes"]) < 1e-12
    c = net.copy()
    assert c.query("dyspnea") == net.query("dyspnea")
    # reference-only arrows may run "backwards" without creating a loop
    net.add_arc("dyspnea", "smoker", used=False)
    assert "dyspnea" not in net.nodes["smoker"].parents
    with pytest.raises(Exception):
        net.add_arc("dyspnea", "smoker2")
    with pytest.raises(Exception):
        net.set_arc_used("dyspnea", "smoker", True)
    net.remove_node("either")
    assert "either" not in net.nodes and abs(sum(net.query("dyspnea").values()) - 1) < 1e-12
