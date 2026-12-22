"""Version 1.4: numbers nobody gave, exact values, search, counted papers. All numbers here are made up."""
import math

import numpy as np
import numpy as np
import pytest

from dwm.core import agree as AG
from dwm.core import analysis as A
from dwm.core import definitions as D
from dwm.core import find as FD
from dwm.core import gaps as G
from dwm.core.model import DEF_EFFECTS, DEF_EXPR, ModelError, Network, Source
from dwm.io import excel, native
from dwm.io import tabular as TB


@pytest.fixture(scope="module")
def gui():
    widgets = pytest.importorskip("PySide6.QtWidgets")
    yield widgets.QApplication.instance() or widgets.QApplication([])


def random_net(rng, n=6):
    net = Network("t")
    ids = [f"n{i}" for i in range(n)]
    for i, x in enumerate(ids):
        net.add_node(x, x, "chance", ("a", "b", "c")[:int(rng.integers(2, 4))])
        for p in ids[:i]:
            if rng.random() < 0.4 and len(net.nodes[x].parents) < 3:
                net.add_arc(p, x)
    for x in ids:
        fill(net, x, rng)
    return net


def fill(net, x, rng, rows=None):
    n = net.nodes[x]
    t = np.array(n.table, dtype=float).reshape(-1, n.n)
    r = rng.dirichlet(np.ones(n.n), size=len(t))
    keep = np.ones(len(t), bool) if rows is None else rows
    t[keep] = r[keep]
    n.table = t.reshape(np.shape(n.table))
    net.touch_params(n)


def test_what_is_called_known_never_depends_on_a_missing_number():
    """Fill the missing numbers in at random, many times: an answer that is not called unknown must not move, and one
    that is called unknown must."""
    rng = np.random.default_rng(5)
    moved = held = 0
    for _ in range(140):
        net = random_net(rng)
        net.settings["assume_absent"] = False
        ids = list(net.nodes)
        blank = {}
        for x in rng.choice(ids, size=int(rng.integers(1, 3)), replace=False):
            n = net.nodes[x]
            rows = rng.random(np.asarray(n.table).reshape(-1, n.n).shape[0]) < 0.6
            if not rows.any():
                rows[0] = True
            t = np.array(n.table).reshape(-1, n.n)
            t[rows] = 1.0 / n.n
            n.table = t.reshape(n.table.shape)
            net.touch_params(n)
            n.basis = G.NOT_KNOWN
            blank[x] = rows
        for x in rng.choice(ids, size=int(rng.integers(0, 4)), replace=False):
            n, how = net.nodes[x], rng.random()
            if how < 0.55:
                net.observe(x, int(rng.integers(n.n)))
            elif how < 0.75:
                net.intervene(x, int(rng.integers(n.n)))
            else:
                net.observe_soft(x, list(rng.uniform(0.1, 1, n.n)))
        said = G.standing(net)
        shown = net.engine().infer()
        answers = []
        for _k in range(4):
            trial = net.copy()
            for x, rows in blank.items():
                fill(trial, x, rng, rows)
                trial.nodes[x].basis = ""
            answers.append(trial.engine().infer())
        for x in ids:
            spread = np.ptp(np.array([a[x] for a in answers]), axis=0).max()
            if said.get(x) == G.UNKNOWN:
                assert np.isnan(shown[x]).all()
                moved += spread > 1e-9
                held += spread <= 1e-9
            else:
                assert spread < 1e-9, (x, said)
                assert np.allclose(shown[x], answers[0][x], atol=1e-9)
        pe = np.ptp([a.log_pe for a in answers])
        if not G.evidence_waits(net):
            assert pe < 1e-9
        some = next((x for x in ids if said.get(x) == G.UNKNOWN), None)
        b = G.bounds(net, some) if some else None
        if b:
            for a in answers:
                for (lo, hi), v in zip(b, a[some]):
                    assert lo - 1e-6 <= v <= hi + 1e-6
    assert moved > 200 and held < moved * 0.02


def disease_net():
    net = Network("t")
    net.add_node("cause", "Cause", "chance", ("yes", "no"))
    net.add_node("effect", "Effect", "chance", ("yes", "no"))
    net.add_arc("cause", "effect")
    net.set_def_type("effect", DEF_EFFECTS)
    e = net.nodes["effect"]
    e.effects["baseline"] = [0.05, 0.95]
    e.effects["scale"] = "odds"
    e.effects.setdefault("factors", {})["cause"] = {"yes": {"v": 3.0}}
    net.nodes["cause"].basis = G.NOT_KNOWN
    net.touch_params(e)
    return net


def test_a_cause_without_a_rate_counts_as_absent_and_says_so():
    net = disease_net()
    r = net.engine().infer()
    assert r["effect"][0] == pytest.approx(0.05) and np.isnan(r["cause"]).all()
    assert G.standing(net) == {"cause": "unknown", "effect": "assumes"}
    assert G.assumed_words(net, "cause") == "no Cause"
    net.observe("cause", "yes")
    assert net.engine().infer()["effect"][0] == pytest.approx(3 / 19 / (1 + 3 / 19))        # the odds of 5% are 1/19
    assert G.standing(net) == {}
    net.clear_evidence()
    net.observe("effect", "yes")                                      # how likely the cause is now needs its rate
    assert np.isnan(net.engine().infer()["cause"]).all()
    net.clear_evidence()
    net.settings["assume_absent"] = False
    net.touch_params()
    assert np.isnan(net.engine().infer()["effect"]).all()
    lo, hi = G.bounds(net, "effect")[0]
    assert lo == pytest.approx(0.05, abs=1e-6) and hi == pytest.approx(3 / 22, abs=1e-6)


def test_nothing_is_worked_out_from_a_stand_in():
    net = disease_net()
    net.settings["assume_absent"] = False
    net.touch_params()
    for f in (A.value_of_information, A.sensitivity):
        with pytest.raises(ModelError, match="not known yet.*Cause"):
            f(net, "effect")
    net.observe("effect", "yes")
    assert math.isnan(A.conflict(net)["conflict"])
    with pytest.raises(ModelError, match="Cause"):
        net.engine().mpe()
    from dwm.core import linknumbers as K
    with pytest.raises(ModelError, match="How common Cause is"):
        K.chance_without(net, "cause", {"yes": (3.0, None, None)}, "odds", 0.1)


def test_typing_the_number_makes_it_known():
    net = disease_net()
    before = G.marks(net)
    net.nodes["cause"].table = np.array([0.2, 0.8])
    net.touch_params(net.nodes["cause"])
    assert G.settle(net, before) == {} and G.standing(net) == {}


def equation_net():
    net = Network("t")
    n = net.add_node("level", "Level", "chance", ("low", "middle", "high"))
    for s, (lo, hi) in zip(n.states, ((7, 10), (10, 13), (13, 17))):
        s.lo, s.hi = lo, hi
    n.basis, n.unit, n.studied_range = G.NOT_KNOWN, "g/dL", "7.2 to 16.8"
    net.add_node("out", "Outcome", "chance", ("yes", "no"))
    net.add_arc("level", "out")
    net.set_def_type("out", DEF_EXPR)
    net.nodes["out"].expression = "logistic(2.1 - 0.31*level)"
    net.touch_params()
    return net


def test_an_exact_value_goes_into_the_equation_as_it_is(tmp_path):
    net = equation_net()
    assert np.isnan(net.engine().infer()["out"]).all()
    for v, state in ((9.5, "low"), (9.99, "low"), (10, "middle"), (16, "high"), (5, "low"), (20, "high")):
        assert net.observe_value("level", v) == state
        want = 1 / (1 + math.exp(-(2.1 - 0.31 * v)))
        assert net.engine().infer()["out"][0] == pytest.approx(want, abs=1e-12)
    p = str(tmp_path / "x.dwm")
    native.save(net, p)
    back = native.load(p)
    assert back.evidence["level"]["value"] == 20 and back.nodes["level"].studied() == (7.2, 16.8)
    net.observe("level", "low")                                      # only the range is known: its middle
    assert net.engine().infer()["out"][0] == pytest.approx(1 / (1 + math.exp(-(2.1 - 0.31 * 8.5))))


def test_search_reads_findings():
    net = equation_net()
    net.add_node("type_2_diabetes", "Type 2 diabetes", "chance", ("yes", "no"))
    net.add_node("diabetes_type", "Diabetes type", "chance", ("one", "two"))

    def best(text):
        return [FD.words_for(h[0]) if h else None for h in FD.read(net, text)]
    assert best("level 9.5") == ["Level = 9.5 g/dL"] and best("LEVEL = 9.5 g/dl") == ["Level = 9.5 g/dL"]
    assert best("level 9.5g/dL") == ["Level = 9.5 g/dL"]
    assert best("level 9.5 kg") == [None]                             # another unit is not taken for this one
    assert best("type 2 diabetes yes, level high") == ["Type 2 diabetes = yes", "Level = high"]
    assert best("type 2 diabetes positive") == ["Type 2 diabetes = yes"]
    assert best("type 2 diabetes") == [None] and best("diabetes") == [None]
    assert best("outcome maybe") == [None] and FD.read(net, "") == []
    assert [n.id for n in FD.nodes_named(net, "diabetes")][:2] == ["diabetes_type", "type_2_diabetes"]


def study(c, v, lo="", hi="", m="OR", **k):
    return Source(citation=c, paper_id=c, measure=m, value=str(v), ci_low=str(lo), ci_high=str(hi), **k)


def test_papers_are_counted_and_compared():
    net = disease_net()
    a = net.arcs[("cause", "effect")]
    a.sources = [study("A", 1.9, 1.5, 2.4, impact_factor="12.1", year="2020"), study("B", 1.1, 0.9, 1.3, impact_estimate="3", year="2023"),
                 study("A", 1.8, 1.4, 2.3), study("C", 0.4, 0.3, 0.6, m="Prevalence")]
    s = AG.summary(a, net)
    assert (s["papers"], s["studies"], s["state"], s["top"].citation) == (3, 4, "disagree", "A")
    assert s["used"] is None
    a.sources = [study("A", 1.9, 1.5, 2.4), study("B", 1.7, 1.2, 2.2, used=True, why="Largest study")]
    s = AG.summary(a, net)
    assert s["state"] == "agree" and s["why"] == "Largest study"
    a.sources = [study("A", 1.9), study("B", 1.7)]
    assert AG.summary(a, net)["state"] == "not compared"


def test_a_workbook_says_what_is_not_known(tmp_path):
    p = str(tmp_path / "w.xlsx")
    TB.write_xlsx(p, [{"name": n, "rows": r} for n, r in (
        ("Nodes", [["Node", "ID", "States", "Baseline chance", "Baseline status", "Reference state", "Evidence type", "Unit",
                    "State numbers", "Defined by", "Equation"],
                   ["Group", "", "Worldwide; East; West", "", "not known", "Worldwide", "Demographic", "", "", "", ""],
                   ["Sugar", "", "yes, no", "", "", "", "Disease", "", "", "", ""],
                   ["Eyes", "", "yes, no", "", "", "", "", "", "", "", ""],
                   ["Coin", "", "yes, no", 0.5, "", "", "", "", "", "", ""],
                   ["Blood level", "", "low, high", "", "", "", "", "g/dL", "7 to 11; 11 to 17", "", ""],
                   ["Mood", "", "yes, no", "", "", "", "", "", "", "equation", "logistic(2.1 - 0.31*Blood level)"]]),
        ("Connections", [["From", "To", "Used in calculation"], ["Group", "Sugar", "yes"], ["Sugar", "Eyes", "yes"],
                         ["Blood level", "Mood", "yes"]]),
        ("Probabilities", [["Node", "When", "State", "Probability"], ["Sugar", "Group = Worldwide", "yes", 0.105],
                           ["Sugar", "Group = East", "yes", 0.5], ["Eyes", "Sugar = yes", "yes", 0.27]]))])
    for net in (excel.load(p), None):
        if net is None:
            again = str(tmp_path / "again.xlsx")
            excel.save(excel.load(p), again)
            net = excel.load(again)
        assert net.import_report.lines() == []
        r = net.engine().infer()
        assert r["sugar"][0] == pytest.approx(0.105) and np.isnan(r["eyes"]).all() and r["coin"][0] == 0.5
        assert G.standing(net) == {"group": "unknown", "sugar": "assumes", "eyes": "unknown", "blood_level": "unknown", "mood": "unknown"}
        assert G.assumed_words(net, "group") == "Group = Worldwide"
        net.observe("group", "East")
        assert net.engine().infer()["sugar"][0] == 0.5 and "sugar" not in G.standing(net)     # a reported 50% stays one
        net.observe("group", "West")
        assert np.isnan(net.engine().infer()["sugar"]).all()
        net.observe("sugar", "yes")
        assert net.engine().infer()["eyes"][0] == pytest.approx(0.27)
        net.observe_value("blood_level", 9.5)
        assert net.engine().infer()["mood"][0] == pytest.approx(1 / (1 + math.exp(0.845)))
        kinds = {(g["kind"], g["name"]) for g in G.gaps(net)}
        assert ("number", "Eyes") in kinds and ("number", "Coin") not in kinds


def test_renaming_and_reordering_keep_the_even_row_that_was_reported():
    net = Network("t")
    for i in ("a", "b", "c"):
        net.add_node(i, i, "chance", ("yes", "no"))
    net.add_arc("a", "c")
    net.add_arc("b", "c")
    c = net.nodes["c"]
    c.basis, c.given_even = G.NOT_KNOWN, [{"a": "yes", "b": "no"}]
    net.reorder_parents("c", ["b", "a"])
    assert list(G.blank_rows(net, c)) == [True, True, False, True]            # b = no, a = yes
    net.rename_state("b", 1, "never")
    assert list(G.blank_rows(net, c)) == [True, True, False, True]
    back = Network.from_dict(net.to_dict())
    assert list(G.blank_rows(back, back.nodes["c"])) == [True, True, False, True]


def test_old_files_with_even_numbers_open_as_not_known():
    net = Network("t")
    net.add_node("x", "X", "chance", ("yes", "no"))
    net.add_node("y", "Y", "chance", ("yes", "no"))
    net.set_table("y", [0.2, 0.8])
    assert G.flag_blank(net) == 1 and net.nodes["x"].basis == G.NOT_KNOWN and net.nodes["y"].basis == ""




def test_boxes_without_a_place_are_spread_out():
    from dwm.core import layout as LY
    net = Network("Made up")
    subs = [net.add_submodel(f"Part {i}").id for i in range(4)]
    for i, s in enumerate(subs):
        net.add_node(f"n{i}", f"N{i}", x=100.0 * i, y=0.0, submodel=s)
        net.add_node(f"m{i}", f"M{i}", x=100.0 * i + 300, y=0.0, submodel=s)
    assert LY.spread(net) == 4
    assert len({(s.x, s.y) for s in net.submodels.values()}) == 4
    assert [(net.nodes[f"n{i}"].x, net.nodes[f"m{i}"].x) for i in range(4)] == [(100.0 * i, 100.0 * i + 300) for i in range(4)]
    assert LY.spread(net) == 0                                  # places people chose are never touched
    net.nodes["m0"].x, net.nodes["m0"].y = net.nodes["n0"].x, net.nodes["n0"].y
    net.add_node("k0", "K0", x=900.0, y=0.0, submodel=subs[0])
    assert LY.spread(net) == 1 and (net.nodes["n0"].x, net.nodes["k0"].x) == (0.0, 900.0)


def test_codes_for_words_are_picked_by_name_and_measurements_are_typed():
    net = Network("Made up")
    a = net.add_node("a", "Late", states=("yes", "no"))
    a.states[0].value, a.states[1].value = 1.0, 0.0
    b = net.add_node("b", "Load", states=("low", "high"))
    assert not a.measured() and not b.measured()
    b.states[0].value, b.states[1].value = 5.0, 12.0
    assert b.measured()
    c = net.add_node("c", "Count", states=("0", "1", "2"))
    for i, s in enumerate(c.states):
        s.value = float(i)
    assert c.measured()
    a.unit = "kg"
    assert a.measured()


def test_long_lists_of_missing_files_become_one_line():
    from dwm.io.excel import Report
    rep = Report()
    rep.note("Row 4 names a node that is not there.")
    for i in range(1200):
        rep.note(f"The file “p{i}.png” was not found next to the workbook, so it was not attached.", "file-missing")
    rep.note("The PDF “x.pdf” was not found.", "pdf-missing")
    out = rep.brief()
    assert out[0].startswith("Row 4") and out[1].startswith("1,200 pictures or files not found") and "x.pdf" in out[2]


def test_a_value_typed_into_an_equation_is_no_gap():
    net = Network("Made up")
    for x, st in (("age", ("20 to 40", "40 to 60")), ("other", ("yes", "no"))):
        net.add_node(x, x, states=st).basis = "not known"
    for s, (lo, hi) in zip(net.nodes["age"].states, ((20.0, 40.0), (40.0, 60.0))):
        s.lo, s.hi = lo, hi
    net.add_node("risk", "Risk", states=("yes", "no"))
    net.add_arc("age", "risk")
    net.nodes["risk"].def_type, net.nodes["risk"].expression = DEF_EXPR, "logistic(-4 + 0.05*age)"
    assert G.is_input(net, net.nodes["age"]) and not G.is_input(net, net.nodes["other"])
    assert [g["name"] for g in G.gaps(net) if g["kind"] == "number"] == ["other"]
    assert G.standing(net)["risk"] == "unknown"                 # the answer still says that it waits
    net.add_node("child", "Child", states=("yes", "no"))
    net.add_arc("age", "child")
    assert not G.is_input(net, net.nodes["age"])                # something else needs its rate


def test_pictures_come_before_other_files_and_say_whose_they_are(gui):
    pytest.importorskip("PySide6")
    from dwm.core.model import Attachment
    from dwm.gui.document import Document
    from dwm.gui.infotabs import FiguresTab
    net = Network("Made up")
    a, b = Source(citation="Early A. Made up. 2001."), Source(citation="Later B. Made up. 2002.", used=True)
    n = net.add_node("x", "X")
    n.sources += [a, b]
    n.attachments += [Attachment(name="one.pdf", mime="application/pdf", path="one.pdf", source=a.uid),
                      Attachment(name="two.png", mime="image/png", path="two.png", source=a.uid),
                      Attachment(name="three.png", mime="image/png", path="three.png", source=b.uid)]
    tab = FiguresTab(Document(net), lambda: n)
    texts = [tab.list.item(i).text() for i in range(3)]
    assert [t.split("\n")[1] for t in texts] == ["three.png", "two.png", "one.pdf"]
    assert texts[0].split("\n")[0] == b.label()


def test_an_equation_for_a_measurement_gives_its_number():
    from dwm.core import definitions as D
    net = Network("Made up")
    net.add_node("x", "X", states=("0 to 100", "100 to 200"))
    y = net.add_node("y", "Y", states=("low", "mid", "high"))
    net.add_arc("x", "y")
    for s, (lo, hi) in zip(y.states, ((0.0, 5.0), (5.0, 10.0), (10.0, 20.0))):
        s.lo, s.hi = lo, hi
    y.def_type, y.expression = DEF_EXPR, "3.5 + 0.02*x"
    assert D.expression_number(net, y, {"x": 150}) == pytest.approx(6.5)
    y.expression = "normal(3.5 + 0.02*x, 1)"
    assert D.expression_number(net, y, {"x": 150}) is None
    r = net.add_node("r", "R", states=("yes", "no"))
    net.add_arc("x", "r")
    r.def_type, r.expression = DEF_EXPR, "logistic(0.01*x)"
    assert D.expression_number(net, r, {"x": 150}) is None


def test_the_study_in_use_stands_on_top_with_its_reason(gui):
    pytest.importorskip("PySide6")
    from dwm.gui.document import Document
    from dwm.gui.infotabs import SourceCard, SourcesTab
    from PySide6.QtWidgets import QLabel
    net = Network("Made up")
    net.add_node("a", "A"), net.add_node("b", "B")
    arc = net.add_arc("a", "b")
    arc.sources += [Source(citation=f"Paper{i} A. Made up. 2001.", year="2001", measure="OR", value="2", impact_factor=str(100 - i))
                    for i in range(90)]
    tab = SourcesTab(Document(net), lambda: arc)

    def cards():
        return [tab.cards.itemAt(i).widget().uid for i in range(tab.cards.count())
                if isinstance(tab.cards.itemAt(i).widget(), SourceCard)]
    assert cards() == [s.uid for s in arc.sources[:30]]
    arc.sources[60].used, arc.sources[60].why = True, "It has both numbers."
    tab.build()
    assert cards() == [arc.sources[60].uid] + [s.uid for s in arc.sources[:30]]
    assert any("number 61 of 90 in the order. It has both numbers." in x.text() for x in tab.holder_w.findChildren(QLabel))
    arc.sources[60].used, arc.sources[0].used = False, True
    tab.build()
    assert cards() == [s.uid for s in arc.sources[:30]]                 # already first: the plain list


def _ranges(net, nid, ends, **kw):
    n = net.add_node(nid, states=[f"{a} to {b}" for a, b in zip(ends, ends[1:])], **kw)
    for s, a, b in zip(n.states, ends, ends[1:]):
        s.lo, s.hi = float(a), float(b)
    return n


def _measure_net(expression):
    net = Network("Measure")
    x = _ranges(net, "x", [50, 90, 100, 126, 160, 220, 400])
    z = _ranges(net, "z", [0, 2, 10])
    y = _ranges(net, "y", [3, 5, 6, 6.5, 8, 10, 16])
    net.add_arc(x.id, y.id)
    net.add_arc(z.id, y.id)
    y.def_type, y.expression = "expression", expression
    return net


@pytest.mark.parametrize("expression", ["3 + 0.025*x + 0.1*z", "normal(3 + 0.025*x + 0.1*z, 0.7)",
                                        "iff(x > 100, 3 + 0.025*x + 0.1*z, 3 + 0.025*x + 0.1*z)"])
def test_the_graph_of_a_numeric_equation_shows_its_own_value_not_the_middle_of_a_range(expression):
    net = _measure_net(expression)
    w = {"z": np.array([0.25, 0.75])}                           # z averages 0.25 * 1 + 0.75 * 6 = 4.75
    r = A.response(net, "y", "x", weights=w)
    for x, got in zip(r["x_values"], r["expected"]):
        assert got == pytest.approx(3 + 0.025 * x + 0.475, abs=1e-12)
    if "iff" not in expression:
        assert set(r["x_values"]) <= set(r["curve"]["x"])
        for x, got in zip(r["curve"]["x"], r["curve"]["y"]):
            assert got == pytest.approx(3 + 0.025 * x + 0.475, abs=1e-12)
    typed = A.response(net, "y", "x", weights={"z": np.array([0.0, 1.0])}, numbers={"z": 2.5})
    assert typed["expected"][0] == pytest.approx(3 + 0.025 * 70 + 0.25, abs=1e-12)      # 2.5 as typed, not 6


def test_the_line_passes_through_the_dots_with_many_other_parents():
    net = Network("Many")
    x = _ranges(net, "x", [0, 10, 30, 80])
    others = [_ranges(net, f"p{k}", [0, 1, 2, 3, 4]) for k in range(4)]
    y = net.add_node("y", states=["yes", "no"])
    for n in [x] + others:
        net.add_arc(n.id, y.id)
    y.def_type, y.expression = "expression", "logistic(-8 + 0.05*x + p0 + 0.8*p1 + 0.6*p2 + 0.4*p3)"
    r = A.response(net, "y", "x")
    for v, got in zip(r["x_values"], r["dist"][:, 0]):
        assert r["curve"]["y"][r["curve"]["x"].index(v)] == pytest.approx(got, abs=1e-12)


def test_an_equation_for_two_ranges_is_a_measurement_unless_it_says_it_is_a_chance():
    net = _measure_net("0.4")
    n = _ranges(net, "two", [0, 5, 9])
    n.def_type, n.expression = "expression", "clip(0.4)"
    assert D.expression_number(net, n, {}) is None
    assert net.query("two", {})["0 to 5"] == pytest.approx(0.4)
    n.expression = "6.5"
    net.touch_structure()
    n.invalidate()
    assert D.expression_number(net, n, {}) == 6.5
    assert net.query("two", {})["0 to 5"] == 0


def test_names_under_the_graph_never_touch(gui):
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QFontMetricsF
    from dwm.gui import theme as T
    from dwm.gui.response import ResponseChart
    c, fm, plot = ResponseChart(), QFontMetricsF(T.font(8.5)), QRectF(44, 4, 300, 150)
    for ends in ([50, 90, 100, 126, 160, 220, 400], [400, 220, 160, 126, 100, 90, 50], [0.1, 1, 3, 10, 30, 100, 1000], [1, 0, -1]):
        c.x_names = [f"{a} to {b}" for a, b in zip(ends, ends[1:])]
        mids = [(a + b) / 2 for a, b in zip(ends, ends[1:])]
        lo, hi = min(mids), max(mids)
        placed = c._labels(fm, [plot.left() + 8 + (m - lo) / (hi - lo) * 284 for m in mids], plot)
        spans = sorted((x - w / 2, x + w / 2) for x, w, _i in placed)
        assert len(spans) >= 2 and all(a[1] < b[0] for a, b in zip(spans, spans[1:]))


def _dies(net, ev):
    from dwm.core.engine import InconsistentEvidence
    try:
        r = net.engine().infer({k: {"kind": "hard", "state": s} for k, s in ev.items()})
    except InconsistentEvidence:
        return True
    return bool(r.error)


def test_a_finding_that_cannot_happen_is_always_refused():
    """Relative risks that reach 100% leave nothing for the last state: not even 1e-16."""
    rng = np.random.default_rng(3)
    tried = 0
    for _ in range(600):
        k = int(rng.integers(2, 6))
        net = Network("t")
        net.add_node("a", states=["yes", "no"])
        net.add_node("b", states=["yes", "no"])
        c = net.add_node("c", states=[f"s{i}" for i in range(k)])
        net.add_arc("a", "c")
        net.add_arc("b", "c")
        base = rng.dirichlet(np.ones(k) * 3).round(2)
        base[-1] = round(1 - base[:-1].sum(), 2)
        if base.min() <= 0:
            continue
        exactly = rng.random() < 0.5                    # just 100%, or more than that
        ratio = float(1 / base[:-1].sum()) if exactly else float(rng.uniform(1.01, 6)) / float(base[:-1].sum())
        c.def_type = "effects"
        c.effects = {"scale": "risk", "baseline": base.tolist(), "ref": {"a": "no", "b": "no"},
                     "factors": {"a": {"yes": {"v": [ratio] * (k - 1)}}, "b": {"yes": {"v": [1.0] * (k - 1)}}}}
        net.touch_params(c)
        row = D.cond_dist(net, c, np.array([[0, 0]]))[0]
        assert row[-1] == 0 and row.sum() == pytest.approx(1, abs=1e-14)
        assert _dies(net, {"a": "yes", "c": f"s{k - 1}"}) and not _dies(net, {"a": "no", "c": f"s{k - 1}"})
        tried += 1
    assert tried > 400


def test_a_starting_chance_of_zero_stays_zero_whatever_the_odds_ratio():
    for base, gone in (([0.0, 0.4, 0.6], "s0"), ([0.3, 0.7, 0.0], "s2")):
        net = Network("t")
        net.add_node("a", states=["yes", "no"])
        c = net.add_node("c", states=["s0", "s1", "s2"])
        net.add_arc("a", "c")
        c.def_type = "effects"
        c.effects = {"scale": "odds", "baseline": base, "ref": {"a": "no"}, "factors": {"a": {"yes": {"v": [3.0, 0.2]}}}}
        net.touch_params(c)
        assert _dies(net, {"c": gone}) and not _dies(net, {"c": "s1"})
        w = np.array([base[0] * 3, base[1] * 0.2, base[2]])
        assert D.cond_dist(net, c, np.array([[0]]))[0] == pytest.approx(w / w.sum(), abs=1e-15)


@pytest.mark.parametrize("expression, impossible", [
    ("0.7*a + 0.2*b + 0.1", "no"), ("0.3 - 0.1*a - 0.1*b - 0.1", "yes"), ("clip(0.1*a + 0.2*b + 0.7)", "no"),
    ("[0.7*a + 0.2*b + 0.1, 1 - 0.7*a - 0.2*b - 0.1]", "no"), ("relative_risk(0.35, 1/0.35)", "no"),
    ("odds_ratio(0, 5)", "yes"), ("odds_ratio(1, 0.2)", "no")])
def test_an_equation_that_reaches_0_or_100_percent_leaves_no_crumb(expression, impossible):
    net = Network("t")
    for i in "ab":
        net.add_node(i, states=["yes", "no"])
    c = net.add_node("c", states=["yes", "no"])
    net.add_arc("a", "c")
    net.add_arc("b", "c")
    c.def_type, c.expression = "expression", expression
    net.touch_params(c)
    assert _dies(net, {"a": "yes", "b": "yes", "c": impossible})


@pytest.mark.parametrize("expression, chance", [("logistic(-46)", 1 / (1 + math.exp(46))), ("exp(-40)", math.exp(-40)),
                                                ("0.00001*0.00001*0.00001*0.00001", 1e-20), ("2 ** -60", 2.0 ** -60)])
def test_a_really_tiny_chance_is_kept(expression, chance):
    net = Network("t")
    c = net.add_node("c", states=["yes", "no"])
    c.def_type, c.expression = "expression", expression
    net.touch_params(c)
    assert D.cond_dist(net, c, np.zeros((1, 0), int))[0, 0] == pytest.approx(chance, rel=1e-12)
    assert not _dies(net, {"c": "yes"})
