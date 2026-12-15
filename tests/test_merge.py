"""Merging networks and taking a selection out as its own network."""
import numpy as np

from dwm import Network, examples
from dwm.core.merge import extract_network, merge_network


def _other():
    net = Network("Other")
    net.add_node("smoker", "Smoker")                       # same identifier as in Asia
    net.add_node("air_pollution", "Air pollution")
    net.add_node("cough", "Chronic cough")
    net.add_arc("smoker", "cough")
    net.add_arc("air_pollution", "cough")
    net.set_table("smoker", [0.2, 0.8])
    net.set_table("air_pollution", [0.3, 0.7])
    net.set_table("cough", [[[0.7, 0.3], [0.5, 0.5]], [[0.3, 0.7], [0.05, 0.95]]])
    return net


def test_merge_matches_by_identifier_and_keeps_existing_numbers():
    net = examples.asia()
    before = {k: np.array(v) for k, v in net.engine().infer({}).marginals.items()}
    other = _other()
    rep = merge_network(net, other)
    assert rep["matched"] == ["smoker"]
    assert sorted(rep["added"]) == ["air_pollution", "cough"]
    assert rep["arcs"] == 2 and not rep["reference"] and not rep["reset"]
    after = net.engine().infer({}).marginals
    for k, v in before.items():
        assert np.allclose(after[k], v, atol=1e-12)                   # nothing that was here moved
    assert np.allclose(net.nodes["cough"].table, other.nodes["cough"].table)
    # the newcomer hangs off Asia's own Smoker (50%), not the other file's (20%)
    want = 0.5 * (0.3 * 0.7 + 0.7 * 0.5) + 0.5 * (0.3 * 0.3 + 0.7 * 0.05)
    assert abs(after["cough"][0] - want) < 1e-12


def test_merge_does_not_touch_a_table_that_exists_here():
    net = examples.asia()
    other = Network("Other")
    other.add_node("occupational_dust", "Occupational dust")
    other.add_node("bronchitis", "Bronchitis")
    other.add_arc("occupational_dust", "bronchitis")
    table = net.nodes["bronchitis"].table.copy()
    rep = merge_network(net, other)
    assert rep["reference"] == [("occupational_dust", "bronchitis")]
    assert net.arcs[("occupational_dust", "bronchitis")].used is False
    assert net.nodes["bronchitis"].parents == ["smoker"]
    assert np.array_equal(net.nodes["bronchitis"].table, table)
    assert not net.engine().infer({}).error


def test_merge_resets_a_table_whose_parent_has_other_states_here():
    net = Network("Mine")
    net.add_node("severity", "Severity", states=("mild", "moderate", "severe"))
    other = Network("Other")
    other.add_node("severity", "Severity")                  # two states there, three here
    other.add_node("admission", "Admission")
    other.add_arc("severity", "admission")
    other.set_table("admission", [[0.9, 0.1], [0.2, 0.8]])
    rep = merge_network(net, other)
    assert rep["reset"] == ["admission"]
    assert net.nodes["admission"].table.shape == (3, 2)
    assert not net.engine().infer({}).error


def test_merge_brings_sections_and_adds_missing_sources():
    net = examples.sample_web()
    other = examples.sample_web()
    first = next(iter(other.nodes.values()))
    from dwm import Source
    first.sources.append(Source(citation="Example entry (not a real paper)", measure="OR", value="1.5"))
    sub = other.add_submodel("Extra section")
    extra = other.add_node("extra_node", "Extra node")
    extra.submodel = sub.id
    n_sources = len(net.nodes[first.id].sources)
    rep = merge_network(net, other)
    assert rep["added"] == ["extra_node"] and rep["submodels"] == 1 and rep["sources"] == 1
    assert len(net.nodes[first.id].sources) == n_sources + 1
    assert net.nodes["extra_node"].submodel == sub.id
    # merging the same file again changes nothing more
    rep2 = merge_network(net, other)
    assert not rep2["added"] and rep2["sources"] == 0 and rep2["submodels"] == 0


def test_extract_keeps_only_the_selection():
    net = examples.asia()
    part = extract_network(net, ["smoker", "lung_cancer", "bronchitis", "dyspnea"], "Part")
    assert set(part.nodes) == {"smoker", "lung_cancer", "bronchitis", "dyspnea"}
    assert part.nodes["dyspnea"].parents == ["bronchitis"]              # the parent outside the selection is gone
    assert part.nodes["dyspnea"].table.shape == (2, 2)
    res = part.engine().infer({})
    assert not res.error
    full = net.engine().infer({})
    for k in ("smoker", "lung_cancer", "bronchitis"):                   # their own parents all came along
        assert np.allclose(res[k], full[k], atol=1e-12)
    assert set(net.nodes) == set(examples.asia().nodes)                 # the original is untouched


def test_extract_keeps_the_sections_in_use():
    net = examples.sample_web()
    sub = next(iter(net.submodels))
    inside = [n.id for n in net.nodes_in(sub, deep=True)]
    part = extract_network(net, inside)
    assert set(part.nodes) == set(inside)
    assert sub in part.submodels
    assert all(s == sub or sub in part.submodel_path(s) for s in part.submodels)
    assert not part.engine().infer({}).error
