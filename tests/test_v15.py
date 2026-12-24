"""Version 1.5: one selected paper per number, tentative links, data points. All numbers here are made up."""
import json
import os

import numpy as np
import pytest

from dwm.core import definitions as D
from dwm.core import flow as F
from dwm.core import gaps as G
from dwm.core import linknumbers as K
from dwm.core import onepaper as P
from dwm.core.model import ModelError, Network, Source
from dwm.io import excel as X
from dwm.io import native


def chance(net, nid, ev=None):
    return float(net.engine().infer(ev or {}, targets={nid})[nid][0])


def paper(measure, value, lo="", hi="", **more):
    return Source(citation=more.pop("citation", f"Made-up {measure} {value}"), measure=measure, value=value, ci_low=lo, ci_high=hi, **more)


def small():
    """rain -> jam <- roadworks, jam worked with odds ratios"""
    net = Network("made up")
    for i, p in (("rain", 0.3), ("works", 0.1)):
        net.add_node(i, i.title())
        net.set_table(i, [p, 1 - p])
    net.add_node("jam", "Jam")
    for i in ("rain", "works"):
        net.add_arc(i, "jam")
    K.set_ratio(net, "rain", "jam", {"yes": (3.0, 2.0, 4.5)}, "odds", 0.1)
    K.set_ratio(net, "works", "jam", {"yes": (2.0, None, None)}, "odds")
    return net


# ------------------------------------------------------------------ one number, one paper

def test_a_share_is_the_share_of_everybody():
    net = small()
    for scale in ("odds", "risk"):
        net.nodes["jam"].effects["scale"] = scale
        net.touch_params(net.nodes["jam"])
        for want in (0.02, 0.17, 0.3):
            said = P.set_share(net, "jam", want, want / 2, want * 1.2)
            assert chance(net, "jam") == pytest.approx(want, abs=1e-13) and "Without any of its causes" in said[0]
            base, (lo, hi) = net.nodes["jam"].effects["baseline"], net.nodes["jam"].effects["baseline_ci"]
            assert lo < base[0] < hi and base[0] < want and sum(base) == pytest.approx(1, abs=1e-15)
    with pytest.raises(ModelError):
        P.set_share(net, "jam", 0.0)
    before = json.dumps(net.to_dict(), default=str)
    net.nodes["rain"].basis = G.NOT_KNOWN           # a cause nobody has a rate for counts as absent
    P.set_share(net, "jam", 0.2)
    assert chance(net, "jam", G.assumed(net, {})) == pytest.approx(0.2, abs=1e-13)
    assert before != json.dumps(net.to_dict(), default=str)


def test_a_share_when_the_child_lists_no_first():
    net = Network("turned")
    net.add_node("a", "A")
    net.set_table("a", [0.4, 0.6])
    net.add_node("b", "B", states=("no", "yes"))
    net.add_arc("a", "b")
    K.set_ratio(net, "a", "b", {"yes": (4.0, 2.0, 8.0)}, "odds", 0.1)
    P.set_share(net, "b", 0.25, 0.2, 0.3)
    assert 1 - chance(net, "b") == pytest.approx(0.25, abs=1e-13)
    e = P.effect_of(net, "a", "b")
    assert len(e) == 1 and e[0]["kind"] == "odds" and [e[0][k] for k in ("v", "lo", "hi")] == pytest.approx([4, 2, 8])


def test_a_share_that_rests_on_missing_numbers_is_refused_and_changes_nothing():
    net = small()
    net.add_node("season", "Season", states=("wet", "dry"))     # no state that means "absent"
    net.add_arc("season", "rain")
    net.nodes["season"].basis = G.NOT_KNOWN
    net.set_table("rain", [[0.6, 0.4], [0.1, 0.9]])
    was = list(net.nodes["jam"].effects["baseline"])
    with pytest.raises(ModelError, match="Season"):
        P.set_share(net, "jam", 0.2)
    assert net.nodes["jam"].effects["baseline"] == was


def test_pick_drop_and_pick_again():
    net = small()
    n, a = net.nodes["jam"], net.arcs[("rain", "jam")]
    s1, s2 = paper("Prevalence", "20%", "15%", "25%", population="Drivers"), paper("Prevalence", "0.3")
    n.sources += [s1, s2, paper("Mean", "12")]
    where = ("node", "jam")
    assert [s.uid for s in P.choices(net, where)] and s1 in P.choices(net, where) and n.sources[2] not in P.choices(net, where)
    P.pick(net, where, s1)
    assert P.selected(net, where) == [s1] and n.basis == G.REPORTED and n.basis_note == "Drivers"
    assert chance(net, "jam") == pytest.approx(0.2, abs=1e-13)
    P.pick(net, where, s2)
    assert P.selected(net, where) == [s2] and not s1.used and chance(net, "jam") == pytest.approx(0.3, abs=1e-13)
    assert P.drop(net, where)
    assert P.selected(net, where) == [] and n.basis == G.GUESS and chance(net, "jam") == pytest.approx(0.3, abs=1e-13)
    # an arrow
    r1, r2 = paper("OR", "2.5", "1.5", "4"), paper("HR", "1.8")
    a.sources += [r1, r2]
    arrow = ("arc", "rain", "jam")
    P.pick(net, arrow, r1)
    assert P.selected(net, arrow) == [r1] and P.effect_of(net, "rain", "jam")[0]["v"] == 2.5 and P.differs(net, arrow) == ""
    P.pick(net, arrow, r2)                      # a relative risk beside odds ratios goes in as the same change
    assert P.selected(net, arrow) == [r2] and P.differs(net, arrow).startswith("OR ")
    P.drop(net, arrow)
    assert a.basis == G.GUESS and not r2.used and P.effect_of(net, "rain", "jam")
    gone = paper("OR", "9", corrections="Retracted")
    a.sources.append(gone)
    assert gone not in P.choices(net, arrow)


def test_an_equation_is_one_paper_too():
    net = Network("equation")
    for i in ("speed", "load"):
        net.add_node(i, i.title())
        net.set_table(i, [0.5, 0.5])
    net.add_node("wear", "Wear")
    for i in ("speed", "load"):
        net.add_arc(i, "wear")
    n, where = net.nodes["wear"], ("node", "wear")
    e1 = paper("Equation", "", equation="0.1 + 0.2*Speed + 0.3*Load")
    e2 = paper("Equation", "", equation="0.1 + 0.4*speed")
    bad = paper("Equation", "", equation="0.1 + 0.4*unheard_of")
    share = paper("Prevalence", "20%")
    n.sources += [e1, e2, bad, share]
    P.pick(net, where, e1)
    assert n.def_type == "expression" and n.expression == "0.1 + 0.2*speed + 0.3*load" and P.by_equation(net, "wear")
    assert chance(net, "wear") == pytest.approx(0.35)
    assert not P.fits(net, where, share)
    ratio = paper("OR", "3")
    net.arcs[("speed", "wear")].sources.append(ratio)
    assert not P.fits(net, ("arc", "speed", "wear"), ratio)
    with pytest.raises(ModelError, match="Deselect"):
        P.pick(net, ("arc", "speed", "wear"), ratio)
    with pytest.raises(ModelError, match="cannot be used"):
        P.pick(net, where, bad)
    assert P.selected(net, where) == [e1] and chance(net, "wear") == pytest.approx(0.35)
    P.pick(net, where, e2)
    assert chance(net, "wear") == pytest.approx(0.3)
    # an equation that came without being written on the study is kept on it when it is let go
    e2.equation = ""
    P.drop(net, where)
    assert e2.equation == "0.1 + 0.4*speed" and n.basis == G.GUESS and not P.by_equation(net, "wear")
    P.pick(net, where, e2)
    assert P.selected(net, where) == [e2] and n.basis == G.REPORTED


def test_a_test_takes_one_paper_for_each_of_its_two_numbers():
    net = Network("check")
    net.add_node("fault", "Fault")
    net.set_table("fault", [0.1, 0.9])
    net.add_node("alarm", "Alarm")
    net.add_arc("fault", "alarm")
    where, a = ("arc", "fault", "alarm"), net.arcs[("fault", "alarm")]
    se, sp = paper("Sensitivity", "90%"), paper("Specificity", "0.8")
    a.sources += [se, sp]
    assert P.choices(net, where) == [se, sp]
    P.pick(net, where, se)
    P.pick(net, where, sp)
    assert P.selected(net, where) == [se, sp]
    assert chance(net, "alarm") == pytest.approx(0.1 * 0.9 + 0.9 * 0.2)


# ------------------------------------------------------------------ tentative links

def test_a_tentative_link_never_changes_a_number(tmp_path):
    net = small()
    net.add_node("noise", "Noise")
    net.set_table("noise", [0.4, 0.6])
    evs = [{}, {"jam": {"kind": "hard", "state": "yes"}}, {"rain": {"kind": "hard", "state": "no"}}]
    before = [{i: chance(net, i, ev) for i in net.nodes} for ev in evs]
    a = net.add_maybe("rain", "works", "Both are more common in autumn")
    net.add_maybe("jam", "noise")
    assert a.maybe and not a.used and net.link_between("works", "rain") is a
    assert [{i: chance(net, i, ev) for i in net.nodes} for ev in evs] == before
    assert net.nodes["works"].parents == [] and net.children("rain") == ["jam"]
    for x, y in (("rain", "works"), ("works", "rain"), ("rain", "jam"), ("jam", "rain")):
        with pytest.raises(ModelError, match="already connected"):
            net.add_maybe(x, y)
    assert "maybe connected" in F.why_still(net, "jam", "noise")["text"]
    kinds = [(g["kind"], g["name"]) for g in G.gaps(net)]
    assert ("maybe", "Rain – Works") in kinds and ("apart", "Noise") in kinds
    a.found = "not connected"
    assert ("maybe", "Rain – Works") not in [(g["kind"], g["name"]) for g in G.gaps(net)]
    a.sources.append(paper("OR", "1.4"))
    again = Network.from_dict(json.loads(json.dumps(net.to_dict(), default=str)))
    b = again.arcs[("rain", "works")]
    assert b.maybe and not b.used and b.found == "not connected" and b.sources[0].value == "1.4"
    p = str(tmp_path / "n.dwm")
    native.save(net, p)
    assert native.load(p).arcs[("rain", "works")].maybe


def test_a_tentative_link_becomes_an_arrow_either_way():
    for x, y in (("rain", "works"), ("works", "rain")):
        net = small()
        a = net.add_maybe("rain", "works")
        a.sources.append(paper("OR", "2"))
        got = net.add_arc(x, y)
        assert got is a and not a.maybe and a.used and a.key == (x, y) and net.nodes[y].parents == [x]
        assert (y, x) not in net.arcs and net.arcs[(x, y)].sources
    net = small()                               # one that would close a loop stays what it is
    net.add_arc("rain", "works")
    net.add_node("late", "Late")
    net.add_arc("works", "late")
    a = net.add_maybe("late", "rain")
    with pytest.raises(ModelError, match="loop"):
        net.add_arc("late", "rain")
    assert a.maybe and net.arcs[("late", "rain")] is a


def test_the_workbook_keeps_tentative_links_points_and_equations(tmp_path):
    net = small()
    net.add_maybe("works", "rain", "Same season").notes = "ask"
    a = net.arcs[("works", "rain")]
    a.sources.append(paper("OR", "1.4", "1.1", "1.8"))
    net.nodes["jam"].sources.append(paper("Equation", "", equation="0.1 + 0.2*rain"))
    net.nodes["jam"].graph_data = {"rain": {"points": [{"x": 1.0, "y": 0.25, "lo": 0.2, "hi": 0.3, "from": "equation"},
                                                       {"x": 0.0, "y": 0.1, "lo": None, "hi": None}], "bars": "se", "line": "s"}}
    p = str(tmp_path / "n.xlsx")
    X.save(net, p)
    back = X.load(p)
    b = back.arcs[("works", "rain")]
    assert b.maybe and not b.used and b.description == "Same season" and b.notes == "ask" and b.sources[0].value == "1.4"
    assert back.nodes["jam"].graph_data == net.nodes["jam"].graph_data
    assert back.nodes["jam"].sources[0].equation == "0.1 + 0.2*rain"
    assert not back.import_report.lines() if hasattr(back, "import_report") else True
    assert chance(back, "jam") == pytest.approx(chance(net, "jam"), abs=1e-14)


def test_maybe_rows_as_a_person_types_them(tmp_path):
    from dwm.io import tabular as TB
    p = str(tmp_path / "typed.xlsx")
    TB.write_xlsx(p, [
        {"name": "Nodes", "rows": [["Node", "Baseline chance"], ["Rain", "30%"], ["Jam", "10%"], ["Works", "5%"], ["Noise", "2%"]]},
        {"name": "Connections", "rows": [["From", "To"], ["Rain", "Jam"]]},
        {"name": "Maybe connected", "rows": [["Node A", "Node B", "Why", "Status"], ["Rain", "Works", "seasonal", "To check"],
                                             ["Jam", "Rain", "", ""], ["Jam", "Nothing like it", "", ""], ["Noise", "Jam", "", "Connected"],
                                             ["Works", "rain", "", ""]]},
        {"name": "Sources", "rows": [["From", "To", "Citation", "Measure", "Value"], ["Works", "Rain", "Made up 2020", "OR", "1.3"]]}])
    net = X.load(p)
    maybe = {k: a for k, a in net.arcs.items() if a.maybe}
    assert set(maybe) == {("rain", "works"), ("noise", "jam")} and maybe[("noise", "jam")].found == "connected"
    assert maybe[("rain", "works")].sources[0].value == "1.3" and len(net.arcs) == 3
    assert net.nodes["jam"].parents == ["rain"]


def test_points_follow_a_renamed_node_and_survive_a_lost_arrow():
    net = small()
    net.nodes["jam"].graph_data = {"rain": {"points": [{"x": 1.0, "y": 0.2, "lo": None, "hi": None}], "bars": "95", "line": "straight"}}
    net.remove_arc("rain", "jam")
    net.rename_node("rain", "rainfall")
    assert list(net.nodes["jam"].graph_data) == ["rainfall"]


# ------------------------------------------------------------------ what a study gives

def test_how_a_number_was_worked_out_does_not_change_what_it_is():
    for text, kind in (("Pooled OR (random effects)", "odds"), ("OR (multivariate)", "odds"), ("Adjusted HR (Cox)", "risk"),
                       ("Summary relative risk", "risk"), ("prevalence (%)", "chance"), ("Prevalence % (pooled, random effects)", "chance"),
                       ("Prevalence (comparative, world-standardised) (%)", "chance"), ("sensitivity (%)", "sensitivity"),
                       ("Pooled RR per 1-SD increase (random effects)", ""), ("OR (per 5 kg)", ""), ("Prevalence per 100,000 (pooled)", ""),
                       ("RRR (female-to-male ratio of relative risks)", ""), ("Prevalence (range across studies)", ""), ("incidence rate (%)", ""),
                       ("Women-to-men ratio of RRs", ""), ("count", ""), ("", ""), ("pooled", ""), ("RR, high against low", ""),
                       ("Odds ratio (OR)", "odds"), ("Adjusted odds ratio (aOR)", "odds"), ("OR (odds ratio)", "odds"), ("Hazard ratio (HR)", "risk"),
                       ("Pooled relative risk (RR) (random effects)", "risk"), ("Incidence rate ratio (IRR)", "risk"), ("Odds ratio (RR)", ""),
                       ("Relative risk ratio (RRR)", ""), ("Odds ratio (OR), lowest to highest", ""), ("Hazard ratio (HR) per 5 kg", "")):
        assert K.kind_of(text) == kind, text
    assert K.like_rr("Hazard ratio (HR)") and not K.like_rr("Relative risk (RR)")


def test_a_measure_with_its_own_abbreviation_is_called_by_it():
    """The words of the paper stay as they are; where there is little room they are shortened the way it does."""
    for text, brief in (("Odds ratio (OR)", "OR"), ("Adjusted odds ratio (aOR)", "aOR"), ("Hazard ratio (HR)", "HR"), ("Relative risk ratio (RRR)", "RRR"),
                        ("AUC (area under the curve)", "AUC"), ("Negative likelihood ratio (LR-)", "LR-"), ("OR", "OR"), ("Share with it (US)", "Share with it (US)"),
                        ("Prevalence (%)", "Prevalence (%)"), ("Odds ratio (OR), lowest to highest", "Odds ratio (OR), lowest to highest"), ("", "")):
        s = Source(measure=text, value="2.3", ci_low="1.5", ci_high="3.1")
        assert s.called() == brief and s.measure == text and s.brief() == f"{brief} 2.3".strip() and s.short() == f"{brief} 2.3 (1.5–3.1)".strip(), text
    assert Source(citation="Words only").short() == "" and Source(measure="%", value="15.8", ci_low="14", ci_high="17").short() == "15.8% (14–17)"
    net = Network()
    for name in ("Smoking", "Cancer"):
        net.add_node(None, name)
    arc = net.add_arc("smoking", "cancer")
    arc.sources = [Source(citation="Example entry (not a real study)", measure="Odds ratio (OR)", value="2.3", ci_low="1.5", ci_high="3.1", used=True)]
    assert arc.auto_label(net) == "OR 2.3"


def test_a_share_in_percent_is_read_in_percent():
    for measure, value, want in (("Prevalence (%)", "0.5", 0.005), ("Prevalence", "0.5", 0.5), ("Prevalence", "36", 0.36),
                                 ("Prevalence", "0.5%", 0.005), ("prevalence (%)", "36", 0.36), ("Prevalence", "1", 1.0)):
        assert K.share(paper(measure, value))[0] == pytest.approx(want), (measure, value)
    net = small()
    s = paper("Prevalence (%)", "0.5", "0.4", "0.6")
    net.nodes["rain"].sources.append(s)
    P.pick(net, ("node", "rain"), s)
    assert chance(net, "rain") == pytest.approx(0.005) and net.nodes["rain"].table_lo[0] == pytest.approx(0.004)


def test_a_share_on_an_arrow_only_replaces_another_share():
    net = Network("shares")
    net.add_node("a", "A")
    net.set_table("a", [0.5, 0.5])
    net.add_node("b", "B")
    net.add_arc("a", "b")
    where, arc = ("arc", "a", "b"), net.arcs[("a", "b")]
    s1, s2 = paper("Prevalence (%)", "30"), paper("Pooled prevalence", "0.4")
    arc.sources += [s1, s2]
    assert P.choices(net, where) == []
    net.set_table("b", [[0.3, 0.7], [0.1, 0.9]])
    s1.used, arc.basis_from = True, s1.uid
    assert set(s.uid for s in P.choices(net, where)) == {s1.uid, s2.uid}
    said = P.pick(net, where, s2)
    assert P.selected(net, where) == [s2] and "when A is yes" in said[0] and len(said) == 1
    assert np.allclose(net.nodes["b"].table, [[0.4, 0.6], [0.1, 0.9]])


def test_one_yes_no_parent_the_node_holds_the_chance_without_it():
    net = Network("two rows")
    net.add_node("a", "A")
    net.set_table("a", [0.5, 0.5])
    net.add_node("b", "B")
    net.add_arc("a", "b")
    assert P.form(net, "b") == "share"
    net.set_table("b", [[0.3, 0.7], [0.1, 0.9]])
    assert P.form(net, "b") == "without"
    s = paper("Prevalence", "20%", "15%", "30%")
    net.nodes["b"].sources.append(s)
    said = P.pick(net, ("node", "b"), s)
    n = net.nodes["b"]
    assert np.allclose(n.table, [[0.3, 0.7], [0.2, 0.8]]) and "without A" in said[0]
    assert np.allclose(n.table_lo[1], [0.15, 0.7]) and np.allclose(n.table_hi[1], [0.3, 0.85])


def test_a_paper_on_the_arrow_that_gave_both_numbers_is_named_on_the_node():
    net = Network("both")
    net.add_node("a", "A")
    net.set_table("a", [0.5, 0.5])
    net.add_node("b", "B")
    net.add_arc("a", "b")
    net.set_table("b", [[0.3, 0.7], [0.1, 0.9]])
    s = paper("Proportion", "0.3")
    net.arcs["a", "b"].sources.append(s)
    n = net.nodes["b"]
    n.param_sources = {"0:0": s.uid, "1:0": s.uid}
    assert P.cited(net, "b") is s
    P.drop(net, ("node", "b"))
    assert P.cited(net, "b") is None and n.param_sources == {"0:0": s.uid} and n.basis == "guess"
    assert np.allclose(n.table, [[0.3, 0.7], [0.1, 0.9]])


def two(expression, ranges=True):
    from dwm.core import definitions as D
    net = Network("two")
    net.add_node("a", "A")
    net.set_table("a", [0.25, 0.75])
    net.add_node("b", "B")
    net.add_arc("a", "b")
    b = net.nodes["b"]
    if ranges:
        for s, (lo, hi) in zip(b.states, ((0, 5), (5, 12))):
            s.lo, s.hi = lo, hi
    net.set_def_type("b", "expression")
    b.expression = expression
    b.invalidate()
    net.touch_structure()
    return net, D.full_cpt(net, b)


def test_a_quantity_in_two_ranges_takes_the_value_of_its_equation():
    from dwm.core import analysis as A
    from dwm.core import definitions as D
    net, t = two("2 + 6*a")                                 # a: 8, in 5 to 12; not a: 2, in 0 to 5
    assert t.tolist() == [[0, 1], [1, 0]]
    assert net.engine().infer({}, targets={"b"})["b"].tolist() == pytest.approx([0.75, 0.25])
    assert A.response(net, "b", "a")["expected"].tolist() == [8, 2]
    assert D.expression_number(net, net.nodes["b"], {"a": 1}) == 8
    assert two("20*a - 3")[1].tolist() == [[0, 1], [1, 0]]                 # beyond the ends: the nearest range


def test_what_says_it_is_a_chance_stays_a_chance():
    for f, yes, no in (("logistic(-1 + 2*a)", 0.7310585786300049, 0.2689414213699951), ("clip(0.2 + 0.3*a)", 0.5, 0.2),
                       ("iff(a, logistic(0), clip(0.1))", 0.5, 0.1), ("noisy_or(0.6*a)", 0.6, 0.0)):
        assert np.allclose(two(f)[1][:, 0], [yes, no], atol=1e-12), f
    assert np.allclose(two("0.2 + 0.3*a", ranges=False)[1][:, 0], [0.5, 0.2])                 # yes/no: as before
    assert np.allclose(two("7*a", ranges=False)[1][:, 0], [1, 0])
    assert np.allclose(two("[0.3, 0.7]")[1], [[0.3, 0.7]] * 2)
