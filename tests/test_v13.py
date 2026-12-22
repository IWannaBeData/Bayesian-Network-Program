"""Version 1.3: every fault found in the review of 1.2, each with the smallest network that shows it."""
import copy
import itertools

import numpy as np
import pytest

from dwm.core import definitions as D
from dwm.core import learn as L
from dwm.core import timesteps as TS
from dwm.core.merge import merge_network
from dwm.core.model import Case, ModelError, Network


def two(def_type="effects", scale="odds"):
    """smoking -> cough (made-up numbers)."""
    net = Network("t")
    net.add_node("smoking", "Smoking", cpt=[0.3, 0.7])
    net.add_node("cough", "Cough", parents=["smoking"])
    c = net.nodes["cough"]
    if def_type == "effects":
        c.effects = {"scale": scale, "baseline": [0.3, 0.7], "ref": {}, "factors": {"smoking": {"yes": {"v": [3.0]}}}}
    elif def_type == "noisy":
        c.noisy = {"leak": [0.1, 0.9], "strengths": {"smoking": {"yes": [0.5, 0.5]}}}
    elif def_type == "expression":
        c.expression = 'logistic(-2 + 1.5*(smoking == "yes"))'
    c.def_type = def_type
    net.touch_structure()
    return net


def joint(net):
    """{((node, state), ...): probability} by brute force, from the definitions alone."""
    order = net.topological_order()
    out = {}
    for combo in itertools.product(*[range(net.nodes[i].n) for i in order]):
        at = dict(zip(order, combo))
        p = 1.0
        for i in order:
            n = net.nodes[i]
            p *= D.full_cpt(net, n)[tuple(at[q] for q in n.parents) + (at[i],)]
        out[tuple(sorted((i, net.nodes[i].states[at[i]].name) for i in order))] = p
    return out


def same(a, b):
    return all(abs(a.get(k, 0.0) - b.get(k, 0.0)) < 1e-9 for k in set(a) | set(b))


# ------------------------------------------------------------------ states

@pytest.mark.parametrize("kind", ["table", "effects", "noisy", "expression"])
def test_reordering_a_parents_states_changes_no_answer(kind):
    net = two(kind)
    if kind == "table":
        net.set_table("cough", [[0.6, 0.4], [0.1, 0.9]])
    before = joint(net)
    net.move_state("smoking", 0, 1)
    assert net.nodes["smoking"].state_names == ["no", "yes"]
    assert same(before, joint(net))
    assert net.query("cough", {"smoking": "yes"})["yes"] == pytest.approx(before_given(before), abs=1e-9)


def before_given(j):
    num = sum(p for k, p in j.items() if ("smoking", "yes") in k and ("cough", "yes") in k)
    return num / sum(p for k, p in j.items() if ("smoking", "yes") in k)


def test_an_odds_ratio_survives_a_reordered_parent():
    net = two()
    net.move_state("smoking", 1, 0)
    assert net.query("cough", {"smoking": "yes"})["yes"] == pytest.approx(0.5625)


def test_reordering_the_childs_states_turns_the_odds_ratio_around():
    net = two()
    before = joint(net)
    net.move_state("cough", 0, 1)
    assert same(before, joint(net))
    assert net.nodes["cough"].effects["baseline"] == pytest.approx([0.7, 0.3])
    assert net.nodes["cough"].effects["factors"]["smoking"]["yes"]["v"] == pytest.approx([1 / 3])


@pytest.mark.parametrize("kind,scale", [("effects", "risk"), ("noisy", "odds"), ("expression", "odds")])
def test_a_reordering_the_numbers_cannot_follow_is_refused_and_undone(kind, scale):
    net = two(kind, scale)
    before, data = joint(net), net.to_dict()
    with pytest.raises(ModelError, match="Table first"):
        net.move_state("cough", 0, 1)
    assert net.to_dict() == data and same(before, joint(net))


def test_an_equation_that_counts_the_first_state_as_1_blocks_the_move():
    net = two("expression")
    net.nodes["cough"].expression = "0.1 + 0.4*smoking"
    net.touch_params(net.nodes["cough"])
    before = joint(net)
    with pytest.raises(ModelError, match="order of the states of Smoking"):
        net.move_state("smoking", 0, 1)
    assert same(before, joint(net))


@pytest.mark.parametrize("scale", ["odds", "risk"])
@pytest.mark.parametrize("kind", ["effects", "noisy", "table"])
def test_a_new_state_changes_no_answer_until_it_gets_a_number(kind, scale):
    net = two(kind, scale)
    if kind == "table":
        net.set_table("cough", [[0.6, 0.4], [0.1, 0.9]])
    before = joint(net)
    net.add_state("cough", "maybe")
    assert same(before, joint(net))
    net.add_state("smoking", "former")
    after = joint(net)
    assert same(before, after)
    assert not D.validate(net, net.nodes["cough"])


def test_a_new_state_on_an_equation_is_refused_with_the_reason():
    net = two("expression")
    before = joint(net)
    with pytest.raises(ModelError, match="Equation"):
        net.add_state("cough", "maybe")
    assert net.nodes["cough"].n == 2 and same(before, joint(net))


def test_a_new_state_on_a_parent_used_as_a_number_is_said():
    net = two("expression")
    net.nodes["cough"].expression = "0.1 + 0.4*smoking"
    net.touch_params(net.nodes["cough"])
    net.add_state("smoking", "former")
    assert any("as a number" in t for t in net.notices)


def test_removing_the_state_everything_is_compared_with():
    net = two()
    net.add_state("smoking", "former")          # yes, no, former
    e = net.nodes["cough"].effects
    assert e["ref"]["smoking"] == "no"
    e["factors"]["smoking"]["former"] = {"v": [2.0]}
    net.touch_params(net.nodes["cough"])
    was = {s: net.query("cough", {}, {"smoking": s})["yes"] for s in ("yes", "former")}
    net.remove_state("smoking", 1)
    now = {s: net.query("cough", {}, {"smoking": s})["yes"] for s in ("yes", "former")}
    assert now == pytest.approx(was)
    assert net.nodes["cough"].effects["ref"]["smoking"] == "former" and net.notices


def test_removing_the_last_state_of_a_three_state_odds_ratio_node():
    net = Network("t")
    net.add_node("a", "A", cpt=[0.4, 0.6])
    net.add_node("b", "B", states=["high", "mid", "low"], parents=["a"])
    b = net.nodes["b"]
    b.def_type = "effects"
    b.effects = {"scale": "odds", "baseline": [0.2, 0.3, 0.5], "ref": {}, "factors": {"a": {"yes": {"v": [4.0, 2.0]}}}}
    net.touch_structure()
    t = np.array(D.full_cpt(net, b))[:, :2]
    net.remove_state("b", 2)
    assert np.allclose(D.full_cpt(net, b), t / t.sum(axis=1, keepdims=True))


def test_renaming_a_state_follows_into_equations():
    net = two("expression")
    before = net.query("cough", {"smoking": "yes"})["yes"]
    net.rename_state("smoking", 0, 'heavy "daily" smoker')
    assert net.query("cough", {"smoking": 'heavy "daily" smoker'})["yes"] == pytest.approx(before)
    net = two("expression")
    c = net.nodes["cough"]
    c.expression = '{"yes": 0.7, "no": 0.3} if smoking == "yes" else {"yes": 0.2, "no": 0.8}'
    net.touch_params(c)
    net.rename_state("cough", 0, "present")
    assert c.expression.count('"present"') == 2 and 'smoking == "yes"' in c.expression
    assert net.query("cough", {"smoking": "yes"})["present"] == pytest.approx(0.7)


def test_states_can_swap_names():
    for kind in ("effects", "noisy", "expression"):
        net = two(kind)
        p = net.query("cough", {"smoking": "yes"})["yes"]
        net.observe("smoking", "yes")
        net.set_states("smoking", ["no", "yes"])
        assert net.evidence["smoking"]["state"] == "no"
        assert net.query("cough", {"smoking": "no"})["yes"] == pytest.approx(p)


def test_a_comparison_with_a_state_that_does_not_exist_is_reported():
    net = two("expression")
    net.nodes["cough"].expression = 'logistic(-2 + 1.5*(smoking == "sometimes"))'
    net.touch_params(net.nodes["cough"])
    assert any("sometimes" in m for m in D.validate(net, net.nodes["cough"]))


def test_findings_follow_their_states():
    net = two()
    net.observe_soft("smoking", [0.9, 0.2])
    net.cases = [Case("a", {"smoking": {"kind": "soft", "likelihood": [0.9, 0.2]}}), Case("b", {"smoking": {"kind": "hard", "state": "no"}})]
    p = net.query("cough", net.evidence)["yes"]
    net.move_state("smoking", 0, 1)
    assert net.evidence["smoking"]["likelihood"] == [0.2, 0.9] == net.cases[0].evidence["smoking"]["likelihood"]
    assert net.query("cough", net.evidence)["yes"] == pytest.approx(p)
    net.add_state("smoking", "former")
    assert net.cases[0].evidence["smoking"]["likelihood"] == [0.2, 0.9, 0.0]
    assert net.query("cough", net.cases[0].evidence)["yes"] == pytest.approx(p)
    net.remove_state("smoking", 0)              # "no"
    assert "smoking" not in net.cases[1].evidence and net.cases[1].lost == ["Smoking = no"]
    assert net.cases[0].evidence["smoking"]["likelihood"] == [0.9, 0.0]


def test_a_finding_that_fits_no_state_is_never_ignored_in_silence():
    net = two()
    with pytest.raises(ModelError):
        net.engine().infer({"smoking": {"kind": "hard", "state": "sometimes"}})
    d = net.to_dict()
    d["evidence"] = {"smoking": {"kind": "soft", "likelihood": [1, 1, 1]}}
    again = Network.from_dict(d)
    assert not again.evidence and again.notices


def test_files_damaged_by_an_older_version_are_mended_and_said():
    d = two().to_dict()
    d["nodes"][1]["states"].append({"name": "maybe"})
    d["nodes"][1]["table"] = None
    net = Network.from_dict(d)
    assert net.nodes["cough"].effects["baseline"] == pytest.approx([0.05, 0.05, 0.9])
    assert any("starting chance" in t for t in net.notices)
    net.engine().infer()


def test_the_source_of_a_single_cell_stays_with_its_cell():
    net = two("table")
    net.set_table("cough", [[0.6, 0.4], [0.1, 0.9]])
    c = net.nodes["cough"]

    def cell():
        """The number each source points at."""
        out = {}
        for k, v in c.param_sources.items():
            r, j = map(int, k.split(":"))
            out[v] = float(c.table.reshape(-1, c.n)[r, j])
        return out
    c.param_sources = {"0:0": "s1", "1:1": "s2"}
    want = {"s1": 0.6, "s2": 0.9}
    net.move_state("smoking", 0, 1)
    assert cell() == want
    net.move_state("cough", 0, 1)
    assert cell() == want
    net.add_state("cough", "maybe", 0)
    assert cell() == want
    net.add_node("age", "Age", cpt=[0.5, 0.5])
    net.add_arc("age", "cough")
    assert cell() == want
    net.reorder_parents("cough", ["age", "smoking"])
    assert cell() == want


# ------------------------------------------------------------------ equations

def test_deleting_a_parent_keeps_the_rest_of_the_network_working():
    net = two("expression")
    net.add_node("age", "Age", cpt=[0.5, 0.5])
    net.add_arc("age", "cough")
    c = net.nodes["cough"]
    c.expression = "logistic(-2 + 1.5*smoking + 0.123456789*age)"
    net.touch_params(c)
    net.remove_node("smoking")
    assert c.def_type == "expression" and c.expression == "logistic(-2 + 0.123456789*age)"
    c.expression = "noisy_or(0.5*age, leak=0.1)"
    net.touch_params(c)
    t = D.full_cpt(net, c).mean(axis=0)
    net.remove_node("age")
    assert c.def_type == "table" and np.allclose(c.table, t)
    assert net.engine().infer()["cough"].sum() == pytest.approx(1)


def test_one_broken_equation_does_not_blank_the_others():
    net = two("expression")
    net.nodes["cough"].expression = "logistic(-2 + nonsense)"
    net.touch_params(net.nodes["cough"])
    with pytest.raises(ModelError):
        net.engine().infer()
    r = net.engine().infer(partial=True)
    assert "nonsense" in r.problem and r["smoking"][0] == pytest.approx(0.3) and np.isnan(r["cough"]).all()


def test_regression_coefficients_keep_every_digit():
    spec = {"kind": "logistic", "intercept": -3.123456789, "terms": [{"parent": "a", "state": 'x "y"', "coef": 0.000012345678}]}
    assert D.parse_regression(D.regression_formula(spec)) == spec


def test_names_that_mean_something_in_equations():
    net = Network("t")
    for name in ("Class", "Count", "Is", "Normal", "Max"):
        nid = net.add_node(None, name, cpt=[0.2, 0.8]).id
        c = net.add_node(None, "child of " + name, parents=[nid])
        c.def_type, c.expression = "expression", f"clip(0.1 + 0.5*{nid})"
    net.touch_structure()
    r = net.engine().infer()
    for name in ("class", "count", "is", "normal", "max"):
        assert r["child_of_" + name][0] == pytest.approx(0.2)
    with pytest.raises(ModelError):
        net.rename_node("max_", "max")


def test_renaming_a_node_leaves_quoted_state_names_alone():
    net = two("expression")
    net.nodes["cough"].expression = 'logistic(-2 + 1.5*(smoking == "smoking"))'
    net.rename_node("smoking", "tobacco")
    assert net.nodes["cough"].expression == 'logistic(-2 + 1.5*(tobacco == "smoking"))'


# ------------------------------------------------------------------ engine

def test_calculating_only_the_targets_follows_every_change():
    rng = np.random.default_rng(3)
    net = Network("t")
    net.add_node("a", "A", cpt=[0.3, 0.7])
    net.add_node("b", "B", cpt=[0.6, 0.4])
    net.add_node("c", "C", parents=["a", "b"], cpt=rng.dirichlet([1, 1], 4))
    net.add_node("x", "X", parents=["c"], cpt=rng.dirichlet([1, 1], 2))
    net.nodes["c"].target = True
    net.settings["scope"] = "targets"
    eng = net.engine()

    def check():
        want = net.engine().__class__(net).infer(scope="all")["c"]
        assert np.allclose(eng.infer()["c"], want)
    check()
    net.reorder_parents("c", ["b", "a"])
    check()
    net.add_node("d", "D", cpt=[0.1, 0.9])
    net.add_arc("d", "c")
    net.set_table("c", rng.dirichlet([1, 1], 8))
    check()
    net.add_state("a", "maybe")
    check()


def test_a_row_that_does_not_add_up_does_not_bend_the_nodes_above_it():
    net = Network("t")
    net.add_node("a", "A", cpt=[0.5, 0.5])
    net.add_node("b", "B", states=["x", "y", "z"], parents=["a"], cpt=[[0.5, 0.5, 0.5], [0.2, 0.3, 0.5]])
    r = net.engine().infer()
    assert r["a"][0] == pytest.approx(0.5)
    assert r["b"][0] == pytest.approx(0.5 * (1 / 3 + 0.2))
    assert any("add up" in m for m in D.validate(net, net.nodes["b"]))
    net.nodes["b"].table[0] = np.nan
    net.touch_params(net.nodes["b"])
    with pytest.raises(ModelError, match="empty"):
        net.engine().infer()


def test_relative_risks_that_pass_100_percent_are_said():
    net = two(scale="risk")
    assert not D.cautions(net, net.nodes["cough"])
    net.nodes["cough"].effects["factors"]["smoking"]["yes"]["v"] = [4.0]
    assert "120%" in D.cautions(net, net.nodes["cough"])[0]


# ------------------------------------------------------------------ merging, data, time

@pytest.mark.parametrize("kind", ["table", "effects", "noisy"])
def test_merging_onto_a_parent_with_its_states_the_other_way_round(kind):
    other = two(kind)
    if kind == "table":
        other.set_table("cough", [[0.6, 0.4], [0.1, 0.9]])
    want = other.query("cough", {"smoking": "yes"})["yes"]
    net = Network("mine")
    net.add_node("smoking", "Smoking", states=["no", "yes"], cpt=[0.8, 0.2])
    rep = merge_network(net, other)
    assert not rep["reset"]
    assert net.query("cough", {"smoking": "yes"})["yes"] == pytest.approx(want)


def test_merging_onto_a_parent_with_other_states_starts_the_table_again():
    net = Network("mine")
    net.add_node("smoking", "Smoking", states=["current", "never"], cpt=[0.8, 0.2])
    rep = merge_network(net, two())
    assert rep["reset"] == ["cough"] and net.nodes["cough"].def_type == "table"


def test_reading_yes_no_and_none_in_data():
    net = Network("t")
    n = net.add_node("a", "A", states=["no", "yes"])
    assert [L.encode_value(n, x) for x in ("1", "0", "true", "neg", "Yes", "")] == [1, 0, 1, 0, 1, -1]
    n = net.add_node("p", "P", states=["present", "absent"])
    assert [L.encode_value(n, x) for x in ("1", "0", "yes", "no")] == [0, 1, 0, 1]
    n = net.add_node("s", "S", states=["severe", "mild", "none"])
    assert [L.encode_value(n, x) for x in ("none", "None", "na")] == [2, 2, -1]


def test_learning_twice_uses_the_rows_of_this_time():
    net = two("table")
    net.set_table("cough", [[0.6, 0.4], [0.1, 0.9]])
    full = {"smoking": np.array([0, 0, 1, 1] * 5), "cough": np.array([0, 1, 1, 1] * 5)}
    for seed in range(30):
        rng = np.random.default_rng(seed)
        data = {k: np.where(rng.random(20) < 0.3, -1, v) for k, v in full.items()}
        a = L.update_from_data(net, data)
        b = L.update_from_data(copy.deepcopy(net.copy()), {k: v.copy() for k, v in data.items()})
        assert np.allclose(a["cough"]["new"], b["cough"]["new"])


def test_time_steps_leave_quoted_states_alone():
    net = Network("t")
    net.add_node("flare", "Flare", states=["flare", "calm"], cpt=[0.3, 0.7])
    TS.add_later_copy(net, "flare")
    n = net.nodes["flare_next"]
    n.def_type, n.expression = "expression", '0.8 if flare == "flare" else 0.1'
    TS.set_time_settings(net, steps=3)
    big, index = TS.unroll(net)
    p = 0.3
    r = big.engine().infer()
    for s in range(3):
        assert r[index[("flare", s)]][0] == pytest.approx(p)
        p = 0.8 * p + 0.1 * (1 - p)
