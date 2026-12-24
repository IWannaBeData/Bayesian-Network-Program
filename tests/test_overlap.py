"""The double-counting check: what it finds, what it says about each paper, and what it does when asked."""
import itertools
import json
import math

import numpy as np
import pytest

from dwm import io as IO
from dwm.core import definitions as D
from dwm.core import gaps as G
from dwm.core import linknumbers as K
from dwm.core import onepaper as P
from dwm.core import overlap as O
from dwm.core.model import ModelError, Network, Source


def web(shares: dict, arrows: list, scale="odds", papers=None) -> Network:
    """shares: {name: how common without causes}; arrows: (from, to, ratio, what the paper adjusted for)."""
    net = Network("t")
    for name, q in shares.items():
        net.add_node(name, name)
        net.set_table(name, [q, 1 - q])
    for a, b, r, adj in arrows:
        net.add_arc(a, b)
        s = Source(citation=f"{a} on {b}", measure={"odds": "OR", "risk": "RR"}[scale], value=str(r), adjustment=adj)
        net.arcs[a, b].sources.append(s)
        K.set_ratio(net, a, b, {"yes": (r, r * 0.8, r * 1.25)}, scale)
        s.used = True
    return net


def triangle(adj="none", scale="odds", direct=3.0, first=4.0, second=2.5, **kw) -> Network:
    return web({"Obesity": 0.3, "Diabetes": 0.08, "Stroke": 0.03},
               [("Obesity", "Diabetes", first, "none"), ("Diabetes", "Stroke", second, "Obesity, age"), ("Obesity", "Stroke", direct, adj)], scale)


def by_hand(net, target, given):
    """P(target = first state | given), from the full table of everything: no engine involved."""
    ids = list(net.nodes)
    tot = hit = 0.0
    for combo in itertools.product(*[range(net.nodes[i].n) for i in ids]):
        at = dict(zip(ids, combo))
        if any(at[k] != v for k, v in given.items()):
            continue
        p = 1.0
        for i in ids:
            n = net.nodes[i]
            p *= D.full_cpt(net, n)[tuple(at[q] for q in n.parents) + (at[i],)]
        tot += p
        hit += p if at[target] == 0 else 0
    return hit / tot


def odds_ratio(net, x, c, **held):
    a, b = (by_hand(net, c, {x: i, **held}) for i in (0, 1))
    return a / (1 - a) / (b / (1 - b))


def get(net, x, c):
    return next(f for f in O.check(net) if f.key == (x, c))


# ------------------------------------------------------------------ reading what a paper says

@pytest.mark.parametrize("text, name, want", [
    ("none", "Type 2 diabetes", O.NO), ("Unadjusted (univariate)", "Type 2 diabetes", O.NO), ("crude", "Smoking", O.NO),
    ("", "Type 2 diabetes", O.UNSURE), ("Adjusted", "Type 2 diabetes", O.UNSURE), ("Multivariable", "Smoking", O.UNSURE),
    ("Logistic regression", "Smoking", O.UNSURE), ("Fully adjusted", "Smoking", O.UNSURE), ("As reported", "Smoking", O.UNSURE),
    ("age, sex, BMI", "Obesity", O.YES), ("age, sex, body mass index", "Large waist", O.NO), ("age; sex; waist", "Large waist", O.YES),
    ("age and sex standardized", "Type 2 diabetes", O.NO), ("Age", "Type 2 diabetes", O.NO),
    ("age, sex, hypertension, smoking", "High blood pressure", O.YES), ("age, sex, antihypertensive drugs", "High blood pressure", O.NO),
    ("age, sex, family history of diabetes", "Type 2 diabetes", O.NO), ("age, sex, family history of diabetes", "Family history of diabetes", O.YES),
    ("age, diabetes duration", "Type 2 diabetes", O.NO), ("age, diabetes duration", "Long diabetes duration", O.YES),
    ("age, sex, prediabetes", "Type 2 diabetes", O.NO), ("age, type 1 diabetes, sex", "Type 2 diabetes", O.NO),
    ("Diabetes status, age, sex, other comorbidities", "Type 2 diabetes", O.YES), ("age, sex, other comorbidities", "Type 2 diabetes", O.UNSURE),
    ("Most studies adjusted (e.g. age, sex, hypertension)", "High blood pressure", O.UNSURE),
    ("pooled, mixed adjustment across studies", "High blood pressure", O.UNSURE),
    ("age, sex, smoking, but not adjusted for BMI", "Obesity", O.NO), ("age, sex, smoking, but not adjusted for BMI", "Current smoking", O.YES),
    ("traffic, distance, driver", "Heavy traffic", O.YES), ("traffic, distance, driver", "Night shift", O.NO),
    # a name that holds the same word can mean something narrower, or something else altogether
    ("age, sex, BMI", "Age", O.YES), ("age, sex, BMI", "Age at first period", O.NO), ("BMI, smoking, age at menarche", "Age", O.NO),
    ("BMI, smoking, age at menarche", "Age at menarche", O.YES), ("age, sex, BMI", "Mother's age at birth", O.NO), ("age, sex, smoking", "Second-hand smoke", O.NO),
    ("age, sex, second-hand smoke", "Second-hand smoke", O.YES), ("age, sex, passive smoking", "Smoking", O.NO), ("age, sex, smoking", "Smoking (ever or amount)", O.YES),
    ("age, sex, blood pressure", "High blood pressure in pregnancy", O.NO), ("age, sex, kidney function", "Kidney cancer", O.NO),
    ("age, sex, kidney function", "Kidney disease or kidney function", O.YES), ("age, sex, body mass index", "High body weight (BMI)", O.YES),
    ("age, sex, BMI", "Overweight in childhood", O.NO), ("age, sex, non-alcoholic fatty liver disease", "Alcohol", O.NO), ("age, sex, sugary drinks", "Alcohol", O.NO),
    ("sex, BMI, family income", "Family history of diabetes", O.NO), ("age, sex, sleep apnea", "Sleep length (short or long)", O.NO),
    ("age, sex, sleep apnea", "Sleep apnea", O.YES), ("age, sex, diabetes", "Gum disease (if diabetes)", O.NO), ("age, sex, HbA1c", "Low blood sugar", O.NO),
    ("age, race, sex hormones", "Sex", O.NO), ("age, sex, HDL cholesterol", "Triglyceride to HDL ratio", O.NO), ("age, sex, lipids", "HDL cholesterol", O.YES),
])
def test_adjusted_for(text, name, want):
    net = Network()
    n = net.add_node("n", name)
    assert O.covers(Source(adjustment=text), n)[0] == want


@pytest.mark.parametrize("who, name, want", [
    ("people with type 2 diabetes", "Type 2 diabetes", "with"), ("Adults with T2D", "Type 2 diabetes", "with"), ("T2D patients", "Type 2 diabetes", "with"),
    ("T2D", "Type 2 diabetes", "with"), ("Saudi patients with type 2 diabetes aged >=25 years", "Type 2 diabetes", "with"),
    ("adults without diabetes", "Type 2 diabetes", "without"), ("non-diabetic adults", "Type 2 diabetes", "without"),
    ("adults without diabetes at baseline", "Type 2 diabetes", ""), ("65 prospective studies, 516,325 adults without diabetes", "Type 2 diabetes", ""),
    ("people with and without diabetes", "Type 2 diabetes", ""), ("adults, with diabetes against without", "Type 2 diabetes", ""),
    ("679,072 persons with T2D and 2,643,800 matched controls", "Type 2 diabetes", ""), ("US adults", "Type 2 diabetes", ""),
    ("people with type 1 diabetes", "Type 2 diabetes", ""), ("adults with a family history of diabetes", "Type 2 diabetes", ""),
    ("", "Type 2 diabetes", ""),
])
def test_only_among(who, name, want):
    net = Network()
    assert O.only_among(Source(population=who), net.add_node("n", name)) == want


def test_the_mediated_fields_win():
    net = Network()
    n = net.add_node("n", "High blood pressure")
    assert O.covers(Source(adjustment="age, sex", mediated="blood pressure; diabetes"), n)[0] == O.YES
    assert O.covers(Source(adjustment="age, sex, blood pressure", not_mediated="hypertension (per Smith 2020)"), n)[0] == O.NO


# ------------------------------------------------------------------ finding

def test_a_detour_is_found_and_judged():
    f = get(triangle("none"), "Obesity", "Stroke")
    assert f.status == O.NO and f.fix == "subtract" and f.ties[0].how == O.DETOUR
    assert f.arrows() == {("Obesity", "Stroke"), ("Obesity", "Diabetes"), ("Diabetes", "Stroke")}
    net = triangle("none")
    assert f.paper == pytest.approx(3.0) and f.network == pytest.approx(odds_ratio(net, "Obesity", "Stroke"), rel=1e-12) and f.network > 3.2
    f = get(triangle("age, sex, diabetes"), "Obesity", "Stroke")
    assert f.status == O.YES and not f.fix
    f = get(triangle("Adjusted"), "Obesity", "Stroke")
    assert f.status == O.UNSURE and not f.fix and "already adjusted" in f.cannot
    f = get(triangle("none"), "Diabetes", "Stroke")
    assert f.status == O.YES and f.ties[0].how == O.BEHIND


def test_a_guess_says_so():
    net = triangle("none")
    P.drop(net, ("arc", "Obesity", "Stroke"))
    f = get(net, "Obesity", "Stroke")
    assert f.status == O.UNSURE and "no paper" in f.why


def test_no_tie_no_finding():
    net = web({"A": 0.3, "B": 0.2, "C": 0.1}, [("A", "C", 2, "none"), ("B", "C", 3, "none")])
    assert O.check(net) == [] and "Nothing is counted twice" in O.summary([])


def test_an_arrow_without_a_number_makes_no_detour():
    net = triangle("none")
    K.set_ratio(net, "Obesity", "Diabetes", {"yes": (1.0, None, None)}, "odds")
    assert O.check(net) == []


def test_a_shared_cause():
    arrows = [("Z", "A", 5, "none"), ("Z", "B", 5, "none"), ("A", "C", 2, "none"), ("B", "C", 3, "Z")]
    net = web({"Z": 0.3, "A": 0.1, "B": 0.1, "C": 0.05}, arrows)
    a, b = get(net, "A", "C"), get(net, "B", "C")
    assert (a.status, a.ties[0].how) == (O.NO, O.SHARED) and b.status == O.YES and "what they share" in b.why
    # B's paper held Z still, so its number is compared among people who are alike in Z
    assert b.network == pytest.approx(odds_ratio(net, "B", "C", Z=1), rel=1e-12)


def test_a_tentative_line():
    net = web({"A": 0.3, "B": 0.2, "C": 0.1}, [("A", "C", 2, "none"), ("B", "C", 3, "age, A")])
    line = net.add_maybe("A", "B", "they overlap")
    a, b = get(net, "A", "C"), get(net, "B", "C")
    assert a.status == O.NO and a.ties[0].how == O.MAYBE and not a.fix and "How often" in a.cannot
    assert b.status == O.YES
    line.found = "not connected"
    assert O.check(net) == []


def test_a_table_and_an_equation_hold_them_together():
    net = triangle("none")
    net.set_def_type("Stroke", "table")
    f = get(net, "Obesity", "Stroke")
    assert f.status == O.YES and "combination" in f.why and not f.fix
    net = triangle("none")
    n = net.nodes["Stroke"]
    n.expression = "logistic(-3 + 0.5*Obesity + 0.4*Diabetes)"
    net.set_def_type("Stroke", "expression")
    assert get(net, "Obesity", "Stroke").status == O.YES


def test_looking_changes_nothing():
    for net in (triangle("none"), triangle("Adjusted", "risk")):
        before = json.dumps(net.to_dict(), sort_keys=True, default=str)
        for f in O.check(net):
            assert O.explain(net, f)
        assert json.dumps(net.to_dict(), sort_keys=True, default=str) == before


# ------------------------------------------------------------------ taking it out

@pytest.mark.parametrize("scale", ["odds", "risk"])
def test_subtract_gives_the_papers_number_once(scale):
    net = triangle("none", scale)
    share, before = by_hand(net, "Stroke", {}), net.to_dict()
    said = O.subtract(net, "Obesity", "Stroke")
    a, b = (by_hand(net, "Stroke", {"Obesity": i}) for i in (0, 1))
    got = a / b if scale == "risk" else a / (1 - a) / (b / (1 - b))
    assert got == pytest.approx(3.0, rel=1e-9)
    assert by_hand(net, "Stroke", {}) == pytest.approx(share, rel=1e-9)
    left = P.effect_of(net, "Obesity", "Stroke")[0]
    assert 1 < left["v"] < 3 and left["lo"] / left["v"] == pytest.approx(0.8) and f"{left['v']:.3g}" in said
    assert P.effect_of(net, "Diabetes", "Stroke")[0]["v"] == pytest.approx(2.5)      # an adjusted number is never touched
    f = get(net, "Obesity", "Stroke")
    assert f.status == O.YES and f.taken_out and f.paper == pytest.approx(3) and not f.fix
    with pytest.raises(ModelError):
        O.subtract(net, "Obesity", "Stroke")
    O.put_back(net, "Obesity", "Stroke")
    assert P.effect_of(net, "Obesity", "Stroke")[0]["v"] == pytest.approx(3) and get(net, "Obesity", "Stroke").status == O.NO
    was = Network.from_dict(before)
    for i in itertools.product((0, 1), repeat=2):
        assert by_hand(net, "Stroke", dict(zip(("Obesity", "Diabetes"), i))) == pytest.approx(
            by_hand(was, "Stroke", dict(zip(("Obesity", "Diabetes"), i))), rel=1e-8)


def test_the_starting_chance_stays_when_that_is_the_papers_number():
    net = triangle("none")
    n = net.nodes["Stroke"]
    n.sources.append(Source(citation="x", measure="Prevalence", value="3%", used=True))
    O.subtract(net, "Obesity", "Stroke")
    assert n.effects["baseline"][0] == pytest.approx(0.03, abs=1e-12)
    assert odds_ratio(net, "Obesity", "Stroke") == pytest.approx(3.0, rel=1e-9)


def test_both_unadjusted_are_solved_together():
    net = web({"A": 0.3, "B": 0.1, "C": 0.05}, [("A", "B", 4, "none"), ("A", "C", 3, "none"), ("B", "C", 3, "none")])
    O.subtract(net, "A", "C")
    O.subtract(net, "B", "C")
    assert odds_ratio(net, "A", "C") == pytest.approx(3, rel=1e-8) and odds_ratio(net, "B", "C") == pytest.approx(3, rel=1e-8)
    assert all(f.status == O.YES for f in O.check(net))
    O.put_back(net, "A", "C")
    assert odds_ratio(net, "B", "C") == pytest.approx(3, rel=1e-8) and P.effect_of(net, "A", "C")[0]["v"] == pytest.approx(3)


def test_same_answer_as_the_checked_method():
    """The reference method (proved to have one answer) on four overlapping factors, written out here once more."""
    q, r, sh = [0.4, 0.2], [3.6, 2.33], 0.105
    both = 0.18
    rows = np.array(list(itertools.product([1, 0], repeat=2)), float)
    w = np.array([both, q[0] - both, q[1] - both, 1 - q[0] - q[1] + both])

    def withf(qi, ratio):
        lo, hi = 0.0, 1.0
        for _ in range(200):
            a = (lo + hi) / 2
            o = a / (1 - a) * ratio
            lo, hi = (a, hi) if qi * o / (1 + o) + (1 - qi) * a < sh else (lo, a)
        return o / (1 + o)
    F = np.c_[np.ones(4), rows]
    t = np.array([sh, q[0] * withf(q[0], r[0]), q[1] * withf(q[1], r[1])])
    b = np.array([-2.0, 0, 0])
    for _ in range(200):
        p = 1 / (1 + np.exp(-F @ b))
        b = b - np.linalg.solve((F * (w * p * (1 - p))[:, None]).T @ F, F.T @ (w * p) - t)
    net = web({"A": q[0], "B": q[1], "C": 0.05}, [("A", "C", r[0], "none"), ("B", "C", r[1], "none")])
    P.set_share(net, "C", sh)
    net.add_maybe("A", "B")
    O.together(net, "A", "B", both / q[0])
    assert by_hand(net, "B", {}) == pytest.approx(q[1]) and by_hand(net, "B", {"A": 0}) == pytest.approx(both / q[0])
    share = by_hand(net, "C", {})
    n = net.nodes["C"]
    O.subtract(net, "A", "C", "keep")
    O.subtract(net, "B", "C", "keep")
    assert share == pytest.approx(sh, rel=1e-9) and by_hand(net, "C", {}) == pytest.approx(sh, rel=1e-9)
    assert [P.effect_of(net, x, "C")[0]["v"] for x in "AB"] == pytest.approx(list(np.exp(b[1:])), rel=1e-6)
    assert n.effects["baseline"][0] == pytest.approx(1 / (1 + math.exp(-b[0])), rel=1e-6)


def test_a_detour_that_gives_more_than_the_paper():
    net = triangle("none", direct=1.1, first=20.0, second=12.0)
    before = json.dumps(net.to_dict(), sort_keys=True, default=str)
    with pytest.raises(O.Crosses) as e:
        O.subtract(net, "Obesity", "Stroke")
    assert "more than the paper" in str(e.value) and json.dumps(net.to_dict(), sort_keys=True, default=str) == before
    O.subtract(net, "Obesity", "Stroke", "drop")
    assert P.effect_of(net, "Obesity", "Stroke")[0]["v"] == 1.0
    f = get(net, "Obesity", "Stroke")
    assert f.taken_out
    O.put_back(net, "Obesity", "Stroke")
    assert P.effect_of(net, "Obesity", "Stroke")[0]["v"] == pytest.approx(1.1)
    O.subtract(net, "Obesity", "Stroke", "keep")
    assert odds_ratio(net, "Obesity", "Stroke") == pytest.approx(1.1, rel=1e-8)


def test_a_number_changed_afterwards_is_said():
    net = triangle("none")
    O.subtract(net, "Obesity", "Stroke")
    net.nodes["Stroke"].effects["factors"]["Obesity"]["yes"]["v"] = [2.0]
    net.touch_params(net.nodes["Stroke"])
    f = get(net, "Obesity", "Stroke")
    assert f.status == O.UNSURE and "changed afterwards" in f.why and not f.fix
    O.put_back(net, "Obesity", "Stroke")
    assert P.effect_of(net, "Obesity", "Stroke")[0]["v"] == pytest.approx(3)


def test_another_number_elsewhere_shows_up():
    net = triangle("none")
    O.subtract(net, "Obesity", "Stroke")
    K.set_ratio(net, "Obesity", "Diabetes", {"yes": (15.0, None, None)}, "odds")
    f = get(net, "Obesity", "Stroke")
    assert f.status == O.NO and f.fix == "subtract"
    O.subtract(net, "Obesity", "Stroke")
    assert odds_ratio(net, "Obesity", "Stroke") == pytest.approx(3, rel=1e-8)


def test_selecting_the_paper_again_starts_over():
    net = triangle("none")
    O.subtract(net, "Obesity", "Stroke")
    a = net.arcs["Obesity", "Stroke"]
    P.pick(net, ("arc", "Obesity", "Stroke"), a.sources[0])
    assert a.overlap == {} and P.effect_of(net, "Obesity", "Stroke")[0]["v"] == pytest.approx(3)


def test_renaming_a_state_keeps_the_note():
    net = triangle("none")
    O.subtract(net, "Obesity", "Stroke")
    net.rename_state("Obesity", 0, "present")
    assert get(net, "Obesity", "Stroke").taken_out


def test_unknown_shares_are_said_not_guessed():
    net = triangle("none")
    other = net.add_node("W", "Weather")
    net.set_table("W", [0.5, 0.5])
    net.add_arc("W", "Diabetes")
    K.set_ratio(net, "W", "Diabetes", {"yes": (3, None, None)}, "odds")
    other.basis = G.NOT_KNOWN
    net.settings["assume_absent"] = False
    f = get(net, "Obesity", "Stroke")
    assert f.status == O.NO and not f.fix and "Weather is, is not known" in f.cannot


def test_a_child_that_lists_no_first():
    net = Network()
    for name, st in (("X", ("no", "yes")), ("Y", ("yes", "no")), ("C", ("no", "yes"))):
        net.add_node(name, name, states=st)
    net.set_table("X", [0.7, 0.3])
    net.set_table("Y", [0.1, 0.9])
    net.set_table("C", [0.95, 0.05])
    for a, b, r in (("X", "Y", 5), ("Y", "C", 3), ("X", "C", 4)):
        net.add_arc(a, b)
        s = Source(citation="p", measure="OR", value=str(r), adjustment="none")
        net.arcs[a, b].sources.append(s)
        K.set_ratio(net, a, b, {"yes": (r, None, None)}, "odds")
        s.used = True
    f = get(net, "X", "C")
    assert f.status == O.NO and f.paper == pytest.approx(4) and f.network > 4
    O.subtract(net, "X", "C")
    a, b = (1 - by_hand(net, "C", {"X": i}) for i in (1, 0))
    assert a / (1 - a) / (b / (1 - b)) == pytest.approx(4, rel=1e-8)


def test_random_networks_come_out_right():
    rng = np.random.default_rng(4)
    done = 0
    for _ in range(60):
        r = [float(np.exp(rng.uniform(0.1, 1.6))) for _ in range(6)]
        net = web({"A": rng.uniform(.05, .5), "B": rng.uniform(.05, .4), "M": rng.uniform(.02, .3), "C": rng.uniform(.01, .2)},
                  [("A", "M", r[0], "none"), ("B", "M", r[1], "none"), ("M", "C", r[2], "A, B, age"), ("A", "C", r[3], "none"), ("B", "C", r[4], "none")])
        share = by_hand(net, "C", {})
        for x in "AB":
            if get(net, x, "C").fix:
                O.subtract(net, x, "C", "keep")
        if all(net.arcs[x, "C"].overlap for x in "AB"):
            done += 1
            for x, v in (("A", r[3]), ("B", r[4])):
                assert odds_ratio(net, x, "C") == pytest.approx(v, rel=1e-7)
            assert by_hand(net, "C", {}) == pytest.approx(share, rel=1e-7)
    assert done > 25


# ------------------------------------------------------------------ groups, together

def test_the_groups_of_a_paper():
    net = web({"A": 0.3, "B": 0.2, "C": 0.1, "D": 0.4}, [("A", "C", 2, "none"), ("B", "C", 3, "none"), ("D", "C", 1.5, "none")])
    net.add_maybe("A", "B")
    share = by_hand(net, "C", {})
    g = O.groups(net, "A", "B", "C", 1.8, 2.5, 3.1, "odds", Source(citation="Lee 2020", measure="OR", value="3.1"))
    assert net.nodes["C"].parents == ["D", g] and not net.arcs["A", "C"].used and len(net.arcs["A", "C"].sources) == 1
    o = {k: (lambda p: p / (1 - p))(by_hand(net, "C", {"A": k[0], "B": k[1]})) for k in itertools.product((0, 1), repeat=2)}
    # the ratios hold among people who are alike in D
    o = {k: (lambda p: p / (1 - p))(by_hand(net, "C", {"A": k[0], "B": k[1], "D": 1})) for k in o}
    assert [o[k] / o[1, 1] for k in ((0, 1), (1, 0), (0, 0))] == pytest.approx([1.8, 2.5, 3.1])
    assert by_hand(net, "C", {}) == pytest.approx(share)
    assert get(net, g, "C").kind == "groups" and get(net, g, "C").status == O.YES


def test_groups_that_do_not_fit_change_nothing():
    net = web({"A": 0.3, "B": 0.2, "C": 0.4}, [("A", "C", 1.5, "none"), ("B", "C", 1.2, "none")], "risk")
    before = json.dumps(net.to_dict(), sort_keys=True, default=str)
    with pytest.raises(ModelError):
        O.groups(net, "A", "B", "C", 1.5, 1.2, 9, "risk")
    with pytest.raises(ModelError):
        O.together(net, "A", "B", 0.99)
    assert json.dumps(net.to_dict(), sort_keys=True, default=str) == before


def test_together_the_other_way_round():
    """B has causes, so the arrow that says how often they go together starts at B."""
    net = web({"Z": 0.3, "A": 0.3, "B": 0.1, "C": 0.1}, [("Z", "B", 3, "none"), ("A", "C", 2, "none"), ("B", "C", 3, "none")])
    net.add_maybe("A", "B")
    qb = by_hand(net, "B", {})
    said = O.together(net, "A", "B", 0.25, Source(citation="survey", measure="Proportion", value="25%"))
    assert "25%" in said and net.arcs["B", "A"].used and ("A", "B") not in net.arcs
    assert by_hand(net, "B", {"A": 0}) == pytest.approx(0.25) and by_hand(net, "A", {}) == pytest.approx(0.3) and by_hand(net, "B", {}) == pytest.approx(qb)
    assert get(net, "A", "C").status == O.NO and get(net, "A", "C").fix == "subtract"


def test_together_with_a_cause_that_has_causes_too():
    net = web({"Y": 0.4, "Z": 0.3, "A": 0.2, "B": 0.1, "C": 0.1},
              [("Y", "A", 2, "none"), ("Z", "B", 3, "none"), ("A", "C", 2, "none"), ("B", "C", 3, "none")])
    qa, qb = by_hand(net, "A", {}), by_hand(net, "B", {})
    O.together(net, "A", "B", 0.4)
    assert by_hand(net, "B", {"A": 0}) == pytest.approx(0.4) and by_hand(net, "B", {}) == pytest.approx(qb) and by_hand(net, "A", {}) == pytest.approx(qa)


# ------------------------------------------------------------------ never past 100%

def many(scale="risk"):
    return web({"A": 0.3, "B": 0.2, "D": 0.5, "C": 0.2}, [("A", "C", 3, "none"), ("B", "C", 2.5, "none"), ("D", "C", 0.5, "none")], scale)


def test_every_cause_its_own_chance():
    net = many()
    f = next(f for f in O.check(net) if f.kind == "limit")
    assert f.status == O.NO and f.fix == "own" and by_hand(net, "C", {"A": 0, "B": 0, "D": 1}) == 1.0
    O.own_chance(net, "C")
    at = lambda a, b, d: by_hand(net, "C", {"A": a, "B": b, "D": d})
    assert at(1, 1, 1) == pytest.approx(0.2) and at(0, 1, 1) == pytest.approx(0.6) and at(1, 0, 1) == pytest.approx(0.5) and at(1, 1, 0) == pytest.approx(0.1)
    assert at(0, 0, 1) == pytest.approx(1 - 0.8 * (0.4 / 0.8) * (0.5 / 0.8)) and at(0, 0, 0) == pytest.approx(at(0, 0, 1) / 2)
    assert next(f for f in O.check(net) if f.kind == "limit").status == O.YES
    assert net.engine().infer({"A": {"state": "yes"}, "B": {"state": "yes"}})["C"][0] < 1
    O.own_chance(net, "C", False)
    assert by_hand(net, "C", {"A": 0, "B": 0, "D": 1}) == 1.0


def test_odds_ratios_never_pass_100():
    assert not any(f.kind == "limit" for f in O.check(many("odds")))


def test_one_cause_alone_past_100_is_said():
    net = many()
    net.nodes["C"].effects["factors"]["A"]["yes"]["v"] = [8.0]
    net.touch_params(net.nodes["C"])
    O.own_chance(net, "C")
    f = next(f for f in O.check(net) if f.kind == "limit")
    assert f.status == O.NO and "one cause alone" in f.why and by_hand(net, "C", {"A": 0, "B": 0, "D": 1}) <= 1


def test_subtract_with_own_chances():
    net = triangle("none", "risk")
    O.own_chance(net, "Stroke")
    O.subtract(net, "Obesity", "Stroke")
    assert by_hand(net, "Stroke", {"Obesity": 0}) / by_hand(net, "Stroke", {"Obesity": 1}) == pytest.approx(3, rel=1e-8)


# ------------------------------------------------------------------ files

@pytest.mark.parametrize("ending", ["dwm", "xlsx"])
def test_everything_is_kept_in_files(tmp_path, ending):
    net = triangle("none", "risk")
    s = net.arcs["Obesity", "Stroke"].sources[0]
    s.mediated, s.not_mediated, s.methods = "smoking", "diabetes (per Lee 2020)", "We asked 300 people.\nThen we counted."
    O.own_chance(net, "Stroke")
    O.subtract(net, "Obesity", "Stroke")
    path = str(tmp_path / f"a.{ending}")
    IO.save(net, path)
    back = IO.load(path)
    f = get(back, "Obesity", "Stroke")
    assert f.taken_out and f.status == O.YES and f.paper == pytest.approx(3) and D.own_chances(back.nodes["Stroke"])
    t = back.arcs["Obesity", "Stroke"].sources[0]
    assert (t.mediated, t.not_mediated, t.methods) == (s.mediated, s.not_mediated, s.methods)
    assert by_hand(back, "Stroke", {"Obesity": 0}) == pytest.approx(by_hand(net, "Stroke", {"Obesity": 0}), rel=1e-12)


# ------------------------------------------------------------------ very large networks, and numbers solved along the way

def test_a_node_with_very_many_arrows(tmp_path):
    from dwm.io import excel, native
    net = web({f"P{i}": 0.1 for i in range(50)} | {"C": 0.01}, [])
    net.nodes["C"].sources.append(Source(citation="x", measure="Prevalence", value="1%", used=True))
    with pytest.raises(ModelError, match="table would need"):           # a table has no room; nothing is half done
        for i in range(50):
            net.add_arc(f"P{i}", "C")
    k = len(net.nodes["C"].parents)
    assert 15 < k < 30 and sum(a.child == "C" for a in net.arcs.values()) == k
    for i in range(k):
        net.remove_arc(f"P{i}", "C")
    net.set_def_type("C", "noisy")
    for i in range(50):
        net.add_arc(f"P{i}", "C")
        net.nodes["C"].noisy["strengths"][f"P{i}"] = {"yes": [0.05, 0.95]}
    assert net.nodes["C"].table is None
    again = Network.from_dict(json.loads(json.dumps(net.to_dict(), default=str)))
    native.save(again, str(tmp_path / "a.dwm"))
    again = native.load(str(tmp_path / "a.dwm"))
    want = 1 - (1 - net.nodes["C"].noisy["leak"][0]) * (1 - 0.1 * 0.05) ** 50
    assert len(again.nodes["C"].parents) == 50 and float(again.engine().infer()["C"][0]) == pytest.approx(want)
    with pytest.raises(ModelError, match="table would need"):
        again.set_def_type("C", "table")
    assert again.nodes["C"].def_type == "noisy"
    excel.save(again, str(tmp_path / "a.xlsx"))
    book = excel.load(str(tmp_path / "a.xlsx"))
    book = book[0] if isinstance(book, tuple) else book
    assert len(book.nodes["C"].parents) == 50 and float(book.engine().infer()["C"][0]) == pytest.approx(want)
    again.set_def_type("C", "effects")
    assert Network.from_dict(again.to_dict()).nodes["C"].def_type == "effects"
    again.add_state("P3", "maybe")
    again.remove_state("P3", 1)
    again.remove_arc("P4", "C")
    O.check(again)


def test_the_check_on_a_network_too_large_for_exact_answers():
    import random
    import time
    rnd = random.Random(1)
    net = web({f"n{i}": 0.1 for i in range(120)}, [])
    for i in range(1, 120):
        for j in rnd.sample(range(max(0, i - 60), i), min(i, 8)):
            net.add_arc(f"n{j}", f"n{i}")
            K.set_ratio(net, f"n{j}", f"n{i}", {"yes": (1.2, None, None)}, "odds")
            net.arcs[f"n{j}", f"n{i}"].sources.append(Source(citation="x", measure="OR", value="1.2", adjustment="none", used=True))
    net.settings["memory_limit_gb"] = 0.001
    t = time.monotonic()
    found = O.check(net)
    assert time.monotonic() - t < 40 and any(f.status == O.NO and "too large" in f.cannot for f in found)


def test_reading_many_arrows_at_once_gives_the_same_numbers():
    rng = np.random.default_rng(4)
    for k in range(12):
        e = lambda: float(np.exp(rng.uniform(-0.8, 1.6)))
        net = web({"Z": 0.3, "A": 0.2, "B": 0.15, "M": 0.1, "C": 0.05},
                  [("Z", "A", e(), "none"), ("Z", "B", e(), "none"), ("A", "M", e(), "none"), ("B", "M", e(), "none"), ("M", "C", e(), "none"),
                   ("A", "C", e(), ("none", "Z")[k % 2]), ("B", "C", e(), "none"), ("Z", "C", e(), "none")], ("odds", "risk")[k % 3 == 0])
        m = O._Map(net)
        for f in O.check(net):
            if f.kind == "arrow" and f.network:
                held = O._held(net, m, f.parent, f.child)
                assert f.network == pytest.approx(O.network_ratios(net, f.parent, f.child, held)["yes"], rel=1e-9)


@pytest.mark.parametrize("paper", [False, True])
def test_together_keeps_how_common_the_result_is(paper):
    net = web({"A": 0.4, "B": 0.4, "C": 0.05, "D": 0.1}, [("A", "C", 5, "none"), ("B", "C", 5, "none"), ("C", "D", 3, "none")])
    if paper:
        net.nodes["C"].sources.append(Source(citation="x", measure="Prevalence", value="10.5%", used=True))
    P.set_share(net, "C", 0.105)
    d = by_hand(net, "D", {})
    net.add_maybe("A", "B")
    O.together(net, "A", "B", 0.8)
    assert by_hand(net, "C", {}) == pytest.approx(0.105, rel=1e-9) and by_hand(net, "D", {}) == pytest.approx(d, rel=1e-9)
    for x in "AB":
        O.subtract(net, x, "C", "keep")
    assert by_hand(net, "C", {}) == pytest.approx(0.105, rel=1e-9)


def test_together_gives_the_other_arrows_their_papers_number_again():
    def odds(net, x, c):
        a, b = by_hand(net, c, {x: 0}), by_hand(net, c, {x: 1})
        return a / (1 - a) / (b / (1 - b))
    for said, solved in (("none", True), ("A", False), ("", False)):
        net = web({"Y": 0.4, "Z": 0.3, "A": 0.2, "B": 0.1}, [("Y", "A", 2, "none"), ("Z", "B", 4.48, said)])
        qb = by_hand(net, "B", {})
        text = O.together(net, "A", "B", 0.4)
        assert by_hand(net, "B", {"A": 0}) == pytest.approx(0.4) and by_hand(net, "B", {}) == pytest.approx(qb)
        if solved:
            assert odds(net, "Z", "B") == pytest.approx(4.48, rel=1e-9) and get(net, "Z", "B").status == O.YES
        else:
            assert P.effect_of(net, "Z", "B")[0]["v"] == pytest.approx(4.48)
        assert ("does not say" in text) == (said == "")


def test_an_arrow_solved_along_the_way_never_turns_round_in_silence():
    """Two arrows with ways in both directions: whichever ends up the other way than its paper is named."""
    rng = np.random.default_rng(5)
    stopped = kept = 0
    for _ in range(60):
        e = lambda lo, hi: float(np.exp(rng.uniform(lo, hi) * rng.choice([-1, 1])))
        net = web({"A": 0.3, "B": 0.2, "M": 0.1, "C": 0.05},
                  [("A", "M", e(0.8, 2.5), "none"), ("A", "B", e(0.8, 2.5), "none"), ("M", "C", e(0.3, 1.5), "A, B"), ("B", "M", e(0, 1.8), "none"),
                   ("A", "C", e(0.1, 1), "none"), ("B", "C", e(0.3, 2), "none")])
        papers = {x: P.effect_of(net, x, "C")[0]["v"] for x in "AB"}
        for x in "BA":
            try:
                O.subtract(net, x, "C")
            except O.Crosses as err:
                stopped += 1
                assert err.parent in papers
                O.subtract(net, x, "C", "drop")
            except ModelError:
                continue
            for y in "AB":
                v = P.effect_of(net, y, "C")[0]["v"]
                assert math.log(v) * math.log(papers[y]) > -1e-6
            kept += 1
    assert stopped > 3 and kept > 20


@pytest.mark.parametrize("measure", ["OR", "OR (prevalent, matched case-control)", "odds of the event, crude"])
def test_a_number_corrected_by_hand_is_not_taken_for_the_papers(measure):
    net = triangle("none")
    O.subtract(net, "Obesity", "Stroke")
    a = net.arcs["Obesity", "Stroke"]
    said = a.overlap["paper"]["yes"]["v"]
    a.overlap = {}                                  # as in a file that was corrected elsewhere
    s = O.study_of(net, ("Obesity", "Stroke"))
    s.measure = measure
    f = get(net, "Obesity", "Stroke")
    assert f.status == O.YES and f.paper == pytest.approx(said) and not f.fix
    K.set_ratio(net, "Obesity", "Stroke", {"yes": (1.4, None, None)}, "odds")
    s.used = True
    assert not get(net, "Obesity", "Stroke").fix
