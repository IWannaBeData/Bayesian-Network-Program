"""Version 1.3: every fault found in the review of 1.2, each with the smallest network that shows it."""
import copy
import itertools
import zipfile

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


# ------------------------------------------------------------------ Excel

def book(tmp_path, **sheets):
    from dwm.io import excel, tabular
    path = str(tmp_path / "book.xlsx")
    tabular.write_xlsx(path, [{"name": name.replace("_", " "), "rows": [list(r) for r in rows]} for name, rows in sheets.items()])
    net = excel.load(path)
    return net, " ".join(net.import_report.lines())


def test_states_that_differ_by_a_sign_are_two_states(tmp_path):
    net, said = book(tmp_path, Nodes=[["Node", "States"], ["BMI", "<30; >=30"], ["Knee pain", "yes; no"]],
                     Connections=[["From", "To"], ["BMI", "Knee pain"]],
                     Probabilities=[["Node", "When", "State", "Probability"], ["BMI", "", "<30", 0.7],
                                    ["Knee pain", "BMI = <30", "yes", 0.1], ["Knee pain", "BMI = >=30", "yes", 0.4]])
    n = net.nodes["knee_pain"]
    assert np.allclose(n.table, [[0.1, 0.9], [0.4, 0.6]]) and net.nodes["bmi"].table[0] == pytest.approx(0.7)
    net, said = book(tmp_path, Connections=[["From", "To"], ["HbA1c <7", "x"], ["HbA1c >7", "x"], ["糖尿病", "x"], ["抑うつ", "x"]])
    assert len(net.nodes) == 5


def test_names_with_the_separating_signs_inside(tmp_path):
    net, said = book(tmp_path, Nodes=[["Node"], ["Is a smoker"], ["LDL = high"], ["Cough"]],
                     Connections=[["From", "To"], ["Is a smoker", "Cough"], ["LDL = high", "Cough"]],
                     Probabilities=[["Node", "When", "State", "Probability"],
                                    ["Cough", "Is a smoker: yes; LDL = high = no", "yes", 0.3]])
    assert net.nodes["cough"].table[0, 1, 0] == pytest.approx(0.3), said


def test_a_number_for_the_no_state_is_not_given_to_yes(tmp_path):
    net, said = book(tmp_path, Nodes=[["Node"], ["A"], ["B"]], Connections=[["From", "To"], ["A", "B"]],
                     Model_numbers=[["Node", "What", "Parent", "Parent level", "State", "Value", "95% low", "95% high"],
                                    ["B", "baseline chance", "", "", "no", 0.9, 0.85, 0.95],
                                    ["B", "odds ratio", "A", "yes", "no", 0.5, 0.25, 0.8],
                                    ["B", "odds ratio", "A", "yes", "perhaps", 7, "", ""]])
    e = net.nodes["b"].effects
    assert e["baseline"] == pytest.approx([0.1, 0.9]) and e["baseline_ci"] == pytest.approx([0.05, 0.15])
    assert e["factors"]["a"]["yes"]["v"] == pytest.approx([2.0]) and e["factors"]["a"]["yes"]["hi"] == pytest.approx([4.0])
    assert "no state “perhaps”" in said


def test_a_ratio_on_an_arrow_is_about_the_parent_being_present(tmp_path):
    net, said = book(tmp_path, Nodes=[["Node", "States", "Baseline chance"], ["A", "no; yes", 0.7], ["B", "yes; no", 0.1]],
                     Connections=[["From", "To", "Ratio", "Ratio kind"], ["A", "B", 3, "OR"]])
    assert net.query("b", {"a": "yes"})["yes"] == pytest.approx(0.25)
    assert net.query("b", {"a": "no"})["yes"] == pytest.approx(0.1)


def test_a_starting_chance_on_a_node_with_arrows_is_kept(tmp_path):
    net, said = book(tmp_path, Nodes=[["Node", "Baseline chance"], ["A", 0.2], ["B", 0.1]],
                     Connections=[["From", "To", "Measure", "Value", "Used in the model"], ["A", "B", "OR", 3, "yes"]])
    assert net.query("b")["yes"] == pytest.approx(0.1) and "Use this number" in said


def test_every_ranking_column_goes_out_and_in(tmp_path):
    from dwm.io import excel
    net, said = book(tmp_path, Connections=[["From", "To"], ["A", "B"]],
                     Sources=[["From", "To", "Citation", "Journal", "Journal Impact Factor", "Number of citations", "Year", "Study type",
                               "Corrections/Retractions", "Correction notice", "My rank", "Reviewer"],
                              ["A", "B", "Example 1", "J Example", 12.3, 240, 2019, "cohort", "retracted in 2021", "doi:x", 2, "me"]])
    s = net.arcs[("a", "b")].sources[0]
    assert (s.journal, s.impact_factor, s.citations, s.year, s.study_type, s.corrections, s.correction_note, s.rank, s.custom) == \
        ("J Example", "12.3", "240", "2019", "cohort", "Retracted", "doi:x", "2", {"Reviewer": "me"})
    for k in ("Publication year", "Article type"):
        assert k in [c[1] for c in excel.SOURCE_FIELDS]
    path = str(tmp_path / "out.xlsx")
    excel.save(net, path)
    assert excel.load(path).arcs[("a", "b")].sources[0].to_dict() == s.to_dict()


def test_arrow_marks_that_begin_with_no():
    from dwm.io.excel import _confounding
    assert [_confounding(x) for x in ("not set", "not sure", "no: clean", "None", "maybe", "normal")] == ["", "possible", "none", "none", "possible", ""]


def test_a_decimal_comma_is_not_a_thousand():
    from dwm.core.measures import parse_number
    assert [parse_number(x) for x in ("1,37", "0,125", "1,234", "12,345,678", "1,234.5", "<0,05")] == [1.37, 0.125, 1234, 12345678, 1234.5, 0.05]


def test_an_error_cell_is_an_empty_cell(tmp_path):
    import re
    import zipfile
    from dwm.io import tabular
    path, made = str(tmp_path / "e.xlsx"), str(tmp_path / "made.xlsx")
    tabular.write_xlsx(made, [{"name": "s", "rows": [["a", "b"], ["PUT THE ERROR HERE", 1]]}])
    with zipfile.ZipFile(made) as src, zipfile.ZipFile(path, "w") as out:
        changed = 0
        for name in src.namelist():
            text = src.read(name)
            if name == "xl/worksheets/sheet1.xml":
                new, changed = re.subn(rb'<c r="A2".*?</c>', b'<c r="A2" t="e"><v>#N/A</v></c>', text, flags=re.S)
                text = new
            out.writestr(name, text)
    assert changed == 1                         # an error cell the way Excel stores it
    assert tabular.read_xlsx(path)[1] == ["", "1"]


# ------------------------------------------------------------------ ranking

def test_ranking_follows_the_persons_order():
    from dwm.core import ranking as R
    from dwm.core.model import Source
    net = Network("t")
    old_big = Source(citation="old", year="1999", impact_factor="40", study_type="Meta-analysis of cohort studies", citations="1,200")
    new_small = Source(citation="new", year="2022", impact_factor="3.1", study_type="randomised controlled trial", citations="9")
    bare = Source(citation="bare")
    gone = Source(citation="gone", year="2023", impact_factor="90", study_type="Systematic review", corrections="Retracted")
    all_ = [bare, gone, new_small, old_big]

    def order():
        return [s.citation for s in R.ranked(all_, net)]
    assert order() == ["old", "new", "bare", "gone"]
    R.set_settings(net, order=["year"])
    assert order() == ["gone", "new", "old", "bare"]
    R.set_settings(net, order=["corrections", "impact_factor"])
    assert order() == ["old", "new", "bare", "gone"]
    R.set_settings(net, order=["corrections", "article_type"], types=["Randomized trial", "Meta-analysis"])
    assert order()[0] == "new" and "article type" in R.reason(new_small, old_big, net)
    bare.rank = "1"
    assert order()[0] == "bare" and R.reason(bare, new_small, net).startswith("your rank 1")
    assert Network.from_dict(net.to_dict()).settings["ranking"] == net.settings["ranking"]


@pytest.mark.parametrize("text,state", [("retracted 2021", "Retracted"), ("No retraction", "None found"), ("erratum published", "Corrected"),
                                        ("not checked", ""), ("Expression of Concern", "Expression of concern"), ("", ""), ("??", ""),
                                        ("None found", "None found"), ("corrected", "Corrected")])
def test_correction_words(text, state):
    from dwm.core.ranking import correction_state
    assert correction_state(text) == state


def test_a_non_randomized_trial_is_not_a_randomized_one():
    from dwm.core.ranking import DEFAULT_TYPES, type_place
    assert type_place("non-randomized trial", DEFAULT_TYPES) is None
    assert DEFAULT_TYPES[type_place("RCT", DEFAULT_TYPES)] == "Randomized trial"
    assert DEFAULT_TYPES[type_place("systematic review with meta-analysis", DEFAULT_TYPES)] == "Systematic review and meta-analysis"


def test_article_types_on_one_line_count_the_same(tmp_path):
    from dwm.core import ranking as R
    from dwm.core.model import Source
    from dwm.io import excel as EX
    types = ["Meta-analysis", " Cohort ;Follow-up  study; ", "Survey"]
    assert [R.type_place(t, types) for t in ("Follow-up study", "a cohort", "Survey", "Meta-analysis", "Letter", "non-cohort")] == [1, 1, 2, 0, None, None]
    net = Network("t")
    net.add_node("a", "A")
    net.nodes["a"].sources += [Source(citation=c, study_type=t, impact_factor=i) for c, t, i in (
        ("s", "Survey", "50"), ("f", "Follow-up study", "3"), ("c", "Cohort", "9"), ("m", "Meta-analysis", "1"), ("g", "Follow-up study", "12"))]
    R.set_settings(net, ["article_type", "impact_factor"], types)
    assert [s.citation for s in R.ranked(net.nodes["a"].sources, net)] == ["m", "g", "c", "f", "s"]
    assert R.type_names(net) == ["Meta-analysis", "Cohort", "Follow-up study", "Survey"]
    assert Network.from_dict(net.to_dict()).settings["ranking"]["types"] == ["Meta-analysis", "Cohort ;Follow-up  study;", "Survey"]
    EX.save(net, str(tmp_path / "t.xlsx"))
    with zipfile.ZipFile(tmp_path / "t.xlsx") as z:         # in the workbook each one stands by itself in the list to pick from
        assert any("Meta-analysis,Cohort,Follow-up study,Survey" in z.read(n).decode() for n in z.namelist() if n.startswith("xl/worksheets/"))


# ------------------------------------------------------------------ using a study's number

def study(measure, value, lo="", hi=""):
    from dwm.core.model import Source
    return Source(citation="Example (made up)", measure=measure, value=value, ci_low=lo, ci_high=hi)


def test_a_study_puts_its_odds_ratio_into_the_math():
    from dwm.core import linknumbers as K
    net = Network("t")
    net.add_node("traffic", "Traffic", cpt=[0.1, 0.9])
    net.add_node("delay", "Delay", parents=["traffic"])
    s = study("OR", "2", "1.5", "2.7")
    net.arcs[("traffic", "delay")].sources.append(s)
    where = ("arc", "traffic", "delay")
    with pytest.raises(ModelError, match="How common"):
        K.use_study(net, where, s)
    K.use_study(net, where, s, base=0.08)
    assert s.used
    assert net.query("delay", {"traffic": "no"})["yes"] == pytest.approx(0.08)
    assert net.query("delay", {"traffic": "yes"})["yes"] == pytest.approx(2 * 0.08 / 0.92 / (1 + 2 * 0.08 / 0.92))
    K.use_study(net, where, s, base=0.08, overall=True)
    assert net.query("delay")["yes"] == pytest.approx(0.08)
    t = study("RR", "3")
    net.arcs[("traffic", "delay")].sources.append(t)
    K.use_study(net, where, t, base=0.08)
    assert t.used and not s.used and net.query("delay", {"traffic": "yes"})["yes"] == pytest.approx(0.24)


def test_a_second_ratio_of_the_other_kind_means_the_same_change():
    from dwm.core import linknumbers as K
    net = two()                                 # cough: 30%, OR 3 for smoking
    net.add_node("cold", "Cold", cpt=[0.2, 0.8])
    net.add_arc("cold", "cough")
    said = K.set_ratio(net, "cold", "cough", {"yes": (2.0, 1.5, 2.5)}, "risk")
    assert "odds ratios" in said[0]
    assert net.query("cough", {"smoking": "no", "cold": "yes"})["yes"] == pytest.approx(0.6)
    assert net.query("cough", {"smoking": "yes", "cold": "no"})["yes"] == pytest.approx(0.5625)
    before = net.to_dict()
    with pytest.raises(ModelError, match="100%"):
        K.set_ratio(net, "cold", "cough", {"yes": (4.0, None, None)}, "risk")
    assert net.to_dict() == before


def test_prevalence_and_test_accuracy():
    from dwm.core import linknumbers as K
    net = Network("t")
    net.add_node("flu", "Flu")
    net.add_node("test", "Test", states=["positive", "negative"], parents=["flu"])
    K.use_study(net, ("node", "flu"), study("Prevalence", "5%", "3%", "8%"))
    K.use_study(net, ("arc", "flu", "test"), study("Sensitivity", "0.9"))
    K.use_study(net, ("arc", "flu", "test"), study("Specificity", "95", "90", "98"))
    assert net.query("flu")["yes"] == pytest.approx(0.05) and net.nodes["flu"].table_hi[0] == pytest.approx(0.08)
    assert np.allclose(net.nodes["test"].table, [[0.9, 0.1], [0.05, 0.95]])
    assert net.nodes["test"].table_hi[1, 0] == pytest.approx(0.1)


def test_why_nothing_moved():
    from dwm.core import flow as F
    net = Network("t")
    for i in ("a", "b", "c", "d"):
        net.add_node(i, i.upper(), cpt=[0.3, 0.7])
    net.add_arc("a", "b")
    net.observe("a", "yes")
    w = F.why_still(net, "a", "b")
    assert w["arrow"] == ("a", "b") and "same whether A is yes or no" in w["text"]
    net.set_table("b", [[0.6, 0.4], [0.1, 0.9]])
    net.add_arc("b", "c")
    net.set_table("c", [[0.6, 0.4], [0.1, 0.9]])
    net.observe("b", "yes")
    assert "B lies between" in F.why_still(net, "a", "c")["text"]
    net.clear_evidence("b")
    net.add_arc("d", "b")
    net.set_table("b", [[[0.6, 0.4], [0.3, 0.7]], [[0.5, 0.5], [0.1, 0.9]]])
    assert "separate causes of B" in F.why_still(net, "a", "d")["text"]
    assert "No arrows" in F.why_still(Network.from_dict({"nodes": [{"id": "x"}, {"id": "y"}]}), "x", "y")["text"]


def test_a_regression_read_from_text_keeps_every_term():
    net = Network("t")
    net.add_node("a", "A")
    net.add_node("b", "B", states=["x", "y", "z"])
    net.add_node("c", "C", states=["lo", "hi"])
    net.nodes["c"].states[0].value, net.nodes["c"].states[1].value = 1, 5
    n = net.add_node("n", "N", parents=["a", "b", "c"])
    n.def_type = "expression"
    n.expression = 'logistic(-1 + 2*(a == "no") + 0.5*(b == "z") + 0.3*b + 0.7*(c == "hi") - 0.1*c)'
    net.touch_structure()
    want = np.array(D.full_cpt(net, n))
    n.expression = D.regression_formula(D.plain_terms(net, n, D.parse_regression(n.expression)))
    net.touch_params(n)
    assert np.allclose(D.full_cpt(net, n), want)


@pytest.mark.parametrize("kind", ["odds", "risk"])
def test_a_ratio_is_about_the_outcome_whichever_state_comes_first(kind):
    from dwm.core import linknumbers as K
    got = []
    for states in (["yes", "no"], ["no", "yes"]):
        net = Network("t")
        net.add_node("a", "A", cpt=[0.2, 0.8])
        net.add_node("b", "B", states=states, parents=["a"])
        K.set_ratio(net, "a", "b", {"yes": (3.0, 2.0, 4.0)}, kind, base=0.1)
        assert K.starting_chance(net, "b") == pytest.approx(0.1)
        assert net.query("b", {"a": "no"})["yes"] == pytest.approx(0.1)
        got.append(net.query("b", {"a": "yes"})["yes"])
        f = net.nodes["b"].effects["factors"]["a"]["yes"]
        assert f["lo"][0] < f["v"][0] < f["hi"][0]
        K.set_chance(net, "a", 0.3)
        assert net.query("a")["yes"] == pytest.approx(0.3)
    assert got[0] == pytest.approx(got[1]) and got[0] > 0.2


@pytest.mark.parametrize("states", [["yes", "no"], ["no", "yes"]])
def test_plain_chances_on_an_arrow(states):
    from dwm.core import linknumbers as K
    net = Network("t")
    net.add_node("a", "A", cpt=[0.2, 0.8])
    net.add_node("b", "B", states=states, parents=["a"])
    assert K.offer(net, "a", "b")
    K.set_chances(net, "a", "b", {"yes": 0.4}, 0.1)
    assert not K.offer(net, "a", "b")
    assert net.query("b", {"a": "yes"})["yes"] == pytest.approx(0.4)
    assert net.query("b", {"a": "no"})["yes"] == pytest.approx(0.1)
    net.add_node("c", "C", cpt=[0.5, 0.5])
    net.add_arc("c", "b")
    K.set_chances(net, "c", "b", {"yes": 0.2}, 0.1)         # on top of the first cause, as the same change
    assert net.query("b", {"a": "no", "c": "yes"})["yes"] == pytest.approx(0.2)
    assert net.query("b", {"a": "yes", "c": "no"})["yes"] == pytest.approx(0.4)


def test_what_is_said_after_a_finding_that_reaches_nothing():
    from dwm.core import flow as F
    net = Network("t")
    net.add_node("a", "A", cpt=[0.2, 0.8])
    net.add_node("b", "B", cpt=[0.3, 0.7])
    net.observe("a", "yes")
    assert "not connected" in F.after_finding(net, "a")["text"]
    net.add_arc("a", "b", used=False)
    assert "reference" in F.after_finding(net, "a")["text"]
    net.set_arc_used("a", "b", True)
    w = F.after_finding(net, "a")
    assert w["arrow"] == ("a", "b") and w["text"].startswith("B does not move")
    net.set_table("b", [[0.6, 0.4], [0.1, 0.9]])
    assert F.after_finding(net, "a") is None
