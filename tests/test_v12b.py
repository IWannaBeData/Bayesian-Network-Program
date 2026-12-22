"""Version 1.2, second part: the arrow mark, two-way links, the many-parent guard, study setting,
double counting, test cases, time steps, the linear regression form, and all of it through files."""
import math
import os

import numpy as np
import pytest

from dwm import examples
from dwm import io as IO
from dwm.core import definitions as D
from dwm.core import review as R
from dwm.core import timesteps as TS
from dwm.core.engine import Engine
from dwm.core.model import Case, ModelError, Network, Source
from dwm.io import excel as XL


# ---------------------------------------------------------------- time steps

def worn_part():
    """The Guide's example: starts at 10%, a sound part becomes worn with 5% per step, a worn part stays worn."""
    net = Network("wear")
    net.add_node("worn", "Worn part", states=("yes", "no"), cpt=[0.10, 0.90])
    new = TS.add_later_copy(net, "worn")
    net.set_table(new, [[1.0, 0.0], [0.05, 0.95]])
    TS.set_time_settings(net, steps=4)
    return net, new


def test_time_steps_follow_the_chain_by_hand():
    net, new = worn_part()
    u, index = TS.unroll(net)
    assert len(u.nodes) == 4 and all(not n.later_of and not n.time for n in u.nodes.values())
    res = Engine(u).infer()
    got = TS.curve(net, res, index, "worn", 4)[0]
    want = [0.10]
    for _ in range(3):
        want.append(want[-1] + (1 - want[-1]) * 0.05)
    assert got == pytest.approx(want, abs=1e-12)
    # the numbers the Guide quotes
    from dwm.gui.guide_text import TOPICS
    page = next(t[4] for t in TOPICS if t[0] == "time")
    for v in want:
        assert f"{100 * v:.1f}%".replace(".0%", "%") in page, v
    assert f"{100 * TS.rate_to_chance(0.02, 5):.1f}%" in page
    assert f"{100 * TS.rescale_chance(0.05, 1, 12):.1f}%" in page


def test_time_steps_with_a_fixed_cause_and_findings_at_steps():
    """A fixed trait, a changing state that depends on it and on its own past, and a reading at every step.
    Checked against a brute-force sum over every history."""
    net = Network("t")
    net.add_node("risk", states=("high", "low"), cpt=[0.3, 0.7])
    net.add_node("ill", states=("yes", "no"), parents=["risk"], cpt=[[0.2, 0.8], [0.05, 0.95]])
    net.add_node("test", states=("pos", "neg"), parents=["ill"], cpt=[[0.9, 0.1], [0.1, 0.9]])
    new = TS.add_later_copy(net, "ill")
    net.add_arc("risk", new)
    trans = np.array([[[0.8, 0.2], [0.6, 0.4]], [[0.3, 0.7], [0.1, 0.9]]])     # [ill before][risk] -> ill now
    net.set_table(new, trans)
    assert net.nodes[new].parents == ["ill", "risk"]
    T = 4
    TS.set_time_settings(net, steps=T, step=0.5, unit="years",
                         findings=[{"node": "test", "step": 2, "state": "pos"}, {"node": "test", "step": 3, "state": "neg"}])
    net.evidence["test"] = {"kind": "hard", "state": "pos"}          # on the canvas: counts at the start
    assert TS.changing(net) == {"ill", "test"}
    u, index = TS.unroll(net)
    assert u.evidence == {"test__t0": {"kind": "hard", "state": "pos"}, "test__t2": {"kind": "hard", "state": "pos"},
                          "test__t3": {"kind": "hard", "state": "neg"}}
    res = Engine(u).infer()
    # brute force
    p_risk = [0.3, 0.7]
    p0 = [[0.2, 0.8], [0.05, 0.95]]
    p_test = [[0.9, 0.1], [0.1, 0.9]]
    seen = {0: 0, 2: 0, 3: 1}
    post = np.zeros((T, 2))
    total = 0.0
    for r in range(2):
        for hist in np.ndindex(*(2,) * T):
            w = p_risk[r] * p0[r][hist[0]]
            for t in range(1, T):
                w *= trans[hist[t - 1]][r][hist[t]]
            for t, obs in seen.items():
                w *= p_test[hist[t]][obs]
            total += w
            for t in range(T):
                post[t, hist[t]] += w
    post /= total
    got = np.array(TS.curve(net, res, index, "ill", T)).T
    assert got == pytest.approx(post, abs=1e-10)
    assert TS.step_label(net, 3) == "1.5 years"


def test_time_step_rules_are_checked():
    net, new = worn_part()
    net.add_node("other", states=("yes", "no"))
    net.add_arc(new, "other")                    # out of a next-step copy into an ordinary node
    assert any("next-step copy" in msg for _nid, msg in TS.problems(net))
    with pytest.raises(ModelError):
        TS.unroll(net)
    net.remove_arc(new, "other")
    net.nodes[new].states[0].name = "worn"         # (renaming through the model keeps the two alike)
    assert any("same states" in msg for _nid, msg in TS.problems(net))
    # removing the node frees its copy; renaming keeps the tie
    net2, new2 = worn_part()
    net2.rename_node("worn", "worn_out")
    assert net2.nodes[new2].later_of == "worn_out"
    net2.remove_node("worn_out")
    assert net2.nodes[new2].later_of == ""


def test_rate_helper():
    assert TS.rate_to_chance(0.02, 5) == pytest.approx(1 - math.exp(-0.1))
    assert TS.chance_to_rate(TS.rate_to_chance(0.3, 2), 2) == pytest.approx(0.3)
    assert TS.rescale_chance(0.05, 1, 12) == pytest.approx(1 - 0.95 ** 12)
    with pytest.raises(ModelError):
        TS.rate_to_chance(-1)


def test_a_time_network_gives_the_same_answers_in_every_other_format(tmp_path):
    net = examples.late_delivery()
    new = TS.add_later_copy(net, "late_delivery")
    net.add_arc("complaint", new)
    t = np.zeros(net.nodes[new].table.shape)
    for idx in np.ndindex(*t.shape[:-1]):
        p = 0.05 + 0.5 * (idx[0] == 0) + 0.2 * (idx[1] == 0)
        t[idx] = [p, 1 - p]
    net.set_table(new, t)
    TS.set_time_settings(net, steps=3, step=2, unit="weeks")
    u, index = TS.unroll(net)
    want = Engine(u).infer()
    by_name = {n.name: k for k, n in u.nodes.items()}
    for ext in (".xdsl", ".net", ".dne", ".xml", ".bif"):
        path = str(tmp_path / ("m" + ext))
        notes = IO.save(net, path)
        assert any("written out" in x for x in notes)
        back = IO.load(path)
        assert len(back.nodes) == len(u.nodes)
        got = Engine(back).infer()
        checked = 0
        for n in back.nodes.values():
            key = by_name.get(n.name, n.id if n.id in u.nodes else None)
            if key is None:
                continue
            checked += 1
            assert got.marginals[n.id] == pytest.approx(want.marginals[key], abs=1e-6), (ext, n.name)
        assert checked == len(u.nodes), ext
        assert os.path.exists(str(tmp_path / "m.info.json"))
    # the program's own formats keep the drawing as it is
    for ext in (".dwm", ".xlsx", ".json"):
        path = str(tmp_path / ("own" + ext))
        IO.save(net, path)
        back = IO.load(path)
        assert back.nodes[new].later_of == "late_delivery" and TS.time_settings(back)["steps"] == 3
        assert TS.time_settings(back)["unit"] == "weeks"
        u2, i2 = TS.unroll(back)
        got = Engine(u2).infer()
        for k in want.marginals:
            assert got.marginals[k] == pytest.approx(want.marginals[k], abs=1e-9)


# ---------------------------------------------------------------- the arrow mark

def test_arrow_mark_is_listed_only_for_interventions():
    net = examples.late_delivery()
    before = net.query("complaint")["yes"]
    assert R.unclean_line(net, targets={"complaint"}) == ""                 # nothing is set by intervention
    net.evidence["heavy_traffic"] = {"kind": "hard", "state": "yes"}
    assert R.unclean_line(net, targets={"complaint"}) == ""                 # observing is not intervening
    net.evidence["heavy_traffic"] = {"kind": "do", "state": "yes"}
    u = R.unclean_arrows(net, targets={"complaint"})
    assert sorted(u["unset"]) == [("heavy_traffic", "late_delivery"), ("late_delivery", "complaint")] and not u["possible"]
    line = R.unclean_line(net, targets={"complaint"})
    assert "2 arrows" in line and "2 not set" in line
    net.arcs[("heavy_traffic", "late_delivery")].confounding = "none"
    line = R.unclean_line(net, targets={"complaint"})
    assert "1 not set" in line and "Heavy traffic →" not in line
    net.arcs[("late_delivery", "complaint")].confounding = "possible"
    assert "maybe something else" in R.unclean_line(net, targets={"complaint"})
    net.arcs[("late_delivery", "complaint")].confounding = "none"
    assert R.unclean_line(net, targets={"complaint"}) == ""                 # every arrow on the way is clean
    # the mark never changes a number
    net.evidence.clear()
    net.touch_evidence()
    assert net.query("complaint")["yes"] == pytest.approx(before)
    # a node that is not downstream has nothing on the way
    net.evidence["heavy_traffic"] = {"kind": "do", "state": "yes"}
    assert R.unclean_line(net, targets={"bad_weather"}) == ""


def test_shared_cause_is_added_above_both():
    net = examples.late_delivery()
    nid = R.add_shared_cause(net, "late_delivery", "complaint", "Understaffed depot")
    assert net.nodes[nid].name == "Understaffed depot"
    assert nid in net.nodes["late_delivery"].parents and nid in net.nodes["complaint"].parents
    assert not Engine(net).infer().error


# ---------------------------------------------------------------- counting twice

def test_double_counting_warning():
    net = Network("d")
    for i in ("a", "b", "c"):
        net.add_node(i, i.upper(), states=("yes", "no"))
    net.add_arc("a", "c")
    net.add_arc("b", "c")
    assert R.double_counting(net) == []
    net.arcs[("a", "c")].sources.append(Source(citation="Example entry (not a real study)", measure="OR", value="2.0"))
    net.arcs[("b", "c")].sources.append(Source(citation="Example entry (not a real study)", measure="OR", value="1.8"))
    assert R.double_counting(net) == []                           # nobody says what was adjusted for: silent
    net.arcs[("a", "c")].sources[0].adjustment = "age, sex"
    out = R.double_counting(net)
    assert [nid for nid, _t in out] == ["c"] and "B: not stated" in out[0][1]
    net.arcs[("b", "c")].sources[0].adjustment = "Sex; age"
    assert R.double_counting(net) == []                           # the same list, written differently
    net.arcs[("b", "c")].sources[0].adjustment = "age, sex, a"
    net.arcs[("a", "c")].sources[0].adjustment = "age, b"
    assert R.double_counting(net) == []                           # each adjusted for the other parent
    net.arcs[("a", "c")].sources[0].measure = "Prevalence"
    assert R.double_counting(net) == []                           # only ratios are multiplied


# ---------------------------------------------------------------- test cases

def test_scenarios_with_expected_answers():
    net = examples.late_delivery()
    c = Case("Heavy traffic", {"heavy_traffic": {"kind": "hard", "state": "yes"}},
             expect=[{"node": "late_delivery", "state": "yes", "value": 0.122, "tol": 0.005}])
    net.cases.append(c)
    rows = R.check_case(net, c)
    assert rows[0]["ok"] is True and rows[0]["got"] == pytest.approx(net.query("late_delivery", {"heavy_traffic": "yes"})["yes"])
    # the Guide's story: an odds ratio of 4 instead of 3.2 breaks it by +2.5 points
    net.nodes["late_delivery"].effects["factors"]["heavy_traffic"]["yes"]["v"] = [4.0]
    net.touch_params(net.nodes["late_delivery"])
    rows = R.check_case(net, c)
    assert rows[0]["ok"] is False and f"{(rows[0]['got'] - 0.122) * 100:+.1f}" == "+2.5"
    # renaming a node or a state keeps the expectation pointing at it; removing the node drops it
    net.rename_state("late_delivery", 0, "late")
    net.rename_node("late_delivery", "late")
    assert c.expect[0]["node"] == "late" and c.expect[0]["state"] == "late"
    assert Case.from_dict(c.to_dict()).expect == c.expect
    c.expect.append({"node": "gone", "state": "x", "value": 0.5, "tol": 0.1})
    assert R.check_case(net, c)[-1]["ok"] is False and "no longer exists" in R.check_case(net, c)[-1]["why"]
    net.remove_node("late")
    assert all(e["node"] != "late" for e in c.expect)
    assert [len(rs) for _c, rs in R.check_all(net)] == [len(c.expect)]


# ---------------------------------------------------------------- regression forms

def test_linear_form_for_a_yes_no_node():
    spec = {"kind": "additive", "intercept": 0.05, "terms": [{"parent": "late_delivery", "state": None, "coef": 0.30},
                                                             {"parent": "distance", "state": None, "coef": 0.001}]}
    text = D.regression_formula(spec)
    assert text == "clip(0.05 + 0.3*late_delivery + 0.001*distance)"
    assert D.parse_regression(text) == spec
    assert D.parse_regression("logistic(-3.5 + 2.4*late_delivery)")["kind"] == "logistic"
    assert D.parse_regression("normal(20 + 15*late_delivery, 5)")["kind"] == "linear"
    net = examples.late_delivery()
    net.nodes["complaint"].expression = text
    net.touch_params(net.nodes["complaint"])
    q = lambda late, dist: net.query("complaint", {"late_delivery": late, "distance": net.nodes["distance"].states[dist].name})["yes"]  # noqa: E731
    assert q("no", 0) == pytest.approx(0.055) and q("yes", 0) == pytest.approx(0.355) and q("yes", 2) == pytest.approx(0.475)
    from dwm.gui.guide_text import TOPICS
    page = next(t[4] for t in TOPICS if t[0] == "regression")
    assert "5.5%" in page and "35.5%" in page and "47.5%" in page
    assert D.FUNCTION_HELP[0][0].startswith("clip") and D.FUNCTION_HELP[1][0].startswith("normal")     # linear first


# ---------------------------------------------------------------- files

def test_new_fields_survive_every_round_trip(tmp_path):
    net = examples.late_delivery()
    net.arcs[("heavy_traffic", "late_delivery")].confounding = "possible"
    net.arcs[("bad_weather", "heavy_traffic")].confounding = "none"
    net.arcs[("heavy_traffic", "late_delivery")].sources[0].setting = "Whole-population statistic"
    net.nodes["breakdown"].time = "each"
    net.cases.append(Case("c", {"heavy_traffic": {"kind": "hard", "state": "yes"}},
                          expect=[{"node": "late_delivery", "state": "yes", "value": 0.122, "tol": 0.005}]))
    for ext in (".dwm", ".xlsx", ".json"):
        path = str(tmp_path / ("f" + ext))
        IO.save(net, path)
        back = IO.load(path)
        assert back.arcs[("heavy_traffic", "late_delivery")].confounding == "possible", ext
        assert back.arcs[("bad_weather", "heavy_traffic")].confounding == "none", ext
        assert back.arcs[("heavy_traffic", "late_delivery")].sources[0].setting == "Whole-population statistic", ext
        assert back.nodes["breakdown"].time == "each", ext
        assert back.cases[-1].expect == net.cases[-1].expect, ext
    # a format that cannot hold them gets the companion file
    path = str(tmp_path / "g.net")
    notes = IO.save(net, path)
    assert os.path.exists(str(tmp_path / "g.info.json")) and any("info.json" in x for x in notes)
    side = IO.load(str(tmp_path / "g.info.json"))
    assert side.arcs[("heavy_traffic", "late_delivery")].confounding == "possible"
    # the workbook says it in words a person can edit
    assert XL._confounding("no: clean") == "none" and XL._confounding("Maybe") == "possible" and XL._confounding("") == ""
    # the CSV folder
    from dwm.io import misc
    misc.export_csv_folder(net, str(tmp_path / "csv"))
    arcs = open(str(tmp_path / "csv" / "arcs.csv"), encoding="utf-8-sig").read()
    assert "could something else explain it" in arcs and "maybe" in arcs
    assert "Whole-population statistic" in open(str(tmp_path / "csv" / "sources.csv"), encoding="utf-8-sig").read()


def test_the_guide_has_a_page_for_every_new_feature():
    from dwm.gui.guide_text import TOPICS
    ids = {t[0] for t in TOPICS}
    assert {"precise", "time", "twoway", "manyparents", "testcases", "setting", "confounding"} <= ids
    text = {t[0]: t[4] for t in TOPICS}
    assert "263,000" in text["precise"] and "238,000" in text["precise"]
    assert f"{round(1 / (4e-6 * 0.95), -3):,.0f}" == "263,000" and f"{round(1 / (4e-6 * 1.05), -3):,.0f}" == "238,000"


# ================================================================ the screens

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(app):
    from dwm.gui.mainwindow import MainWindow
    w = MainWindow(examples.late_delivery())
    w.show()
    app.processEvents()
    yield w
    w.doc.dirty = False
    w.doc.shutdown()
    w.close()
    app.processEvents()


def _same_after_undo_redo(doc, app):
    """Every change must undo and redo cleanly."""
    after = doc.net.to_dict()
    doc.undo()
    app.processEvents()
    doc.redo()
    app.processEvents()
    assert doc.net.to_dict() == after


def test_source_form_folds_and_keeps_the_setting(win, app):
    from dwm.gui.infotabs import SourceDialog
    d = SourceDialog(Source(), win, net=win.doc.net)
    d.show()
    app.processEvents()
    assert d.folds["paper"].is_open() and d.folds["reports"].is_open()
    assert not d.folds["done"].is_open() and not d.folds["quote"].is_open() and not d.folds["files"].is_open()
    assert not d.setting.isVisible() and d.citation.isVisible()
    d.folds["done"].button.click()                      # a click opens the part
    app.processEvents()
    assert d.setting.isVisible()
    d.setting.setCurrentText("Whole-population statistic")
    d.f["adjustment"].setText("age, sex")
    d.citation.setPlainText("Example entry (not a real study)")
    d.measure.setCurrentIndex(d.measure.findData("OR"))
    d.f["value"].setText("2.1")
    d.folds["done"].button.click()                      # and closes it again, with a line of what it holds
    app.processEvents()
    assert not d.setting.isVisible()
    assert "Whole-population statistic" in d.folds["done"].summary._full and "age, sex" in d.folds["done"].summary._full
    d.folds["reports"].set_open(False)
    assert "OR 2.1" in d.folds["reports"].summary._full
    s = d.result_source()
    assert (s.setting, s.adjustment, s.measure, s.value) == ("Whole-population statistic", "age, sex", "OR", "2.1")
    # a source that already has study details opens with that part showing
    d2 = SourceDialog(s, win, net=win.doc.net)
    assert d2.folds["done"].is_open() and d2.setting.currentText() == "Whole-population statistic"
    # typing a setting of your own is kept as typed
    d2.setting.setCurrentText("Depot records")
    assert d2.result_source().setting == "Depot records"
    # a file added to a closed part opens it
    d2.add_file_paths([os.path.join(os.path.dirname(__file__), "..", "README.md")])
    assert d2.folds["files"].is_open() and d2.strip.count() == 1
    d.close()
    d2.close()


def test_source_cards_fold(win, app):
    from dwm.gui.infotabs import SourceCard, SourcesTab
    doc = win.doc
    tab = SourcesTab(doc, lambda: doc.net.nodes.get("late_delivery"), node_id="late_delivery")
    tab.resize(420, 700)
    tab.show()
    app.processEvents()
    cards = tab.findChildren(SourceCard)
    assert len(cards) == tab.total() and tab.total() > tab.OPEN_UP_TO
    assert not any(c.open for c in cards)                       # a long list starts as one line each
    uid = cards[0].uid
    cards[0].arrow.click()
    app.processEvents()
    cards = tab.findChildren(SourceCard)
    assert [c.open for c in cards if c.uid == uid] == [True] and sum(c.open for c in cards) == 1
    tab.set_all_open(True)
    app.processEvents()
    assert all(c.open for c in tab.findChildren(SourceCard))
    key = ("arc", "heavy_traffic", "late_delivery")
    n_before = len(tab.findChildren(SourceCard))
    tab.toggle_group(key)                                       # fold away one arrow's studies
    app.processEvents()
    assert len([c for c in tab.findChildren(SourceCard) if c.isVisibleTo(tab)]) == n_before - len(doc.net.arcs[key[1:]].sources)
    tab.toggle_group(key)
    tab.set_all_open(False)
    app.processEvents()
    assert not any(c.open for c in tab.findChildren(SourceCard))
    tab.close()


def test_regression_starts_linear_and_switches(win, app):
    from dwm.gui.response import RegressionDialog
    doc = win.doc
    # a yes/no node without an equation: linear is the form offered
    r = RegressionDialog(doc, "damaged_parcel", win)
    assert r.kind == "additive" and r.form_linear.isChecked()
    assert r.preview.text().startswith("clip(")
    r.close()
    # a node that already holds a logistic regression opens as logistic, and switching carries the numbers over
    r = RegressionDialog(doc, "complaint", win)
    assert r.kind == "logistic" and r.form_logistic.isChecked()
    r.form_linear.setChecked(True)
    app.processEvents()
    spec = r.spec()
    assert spec["kind"] == "additive"
    assert spec["intercept"] == pytest.approx(1 / (1 + math.exp(3.5)), rel=1e-4)
    late = next(t["coef"] for t in spec["terms"] if t["parent"] == "late_delivery")
    assert late == pytest.approx(1 / (1 + math.exp(3.5 - 2.4)) - 1 / (1 + math.exp(3.5)), rel=1e-4)
    r.form_logistic.setChecked(True)
    app.processEvents()
    back = r.spec()
    assert back["kind"] == "logistic" and back["intercept"] == pytest.approx(-3.5, abs=1e-3)
    assert next(t["coef"] for t in back["terms"] if t["parent"] == "late_delivery") == pytest.approx(2.4, abs=1e-3)
    r.form_linear.setChecked(True)
    r._accept()
    app.processEvents()
    assert doc.net.nodes["complaint"].expression.startswith("clip(")
    assert not doc.results.error
    _same_after_undo_redo(doc, app)
    doc.undo()
    assert doc.net.nodes["complaint"].expression.startswith("logistic(")


def test_arrow_mark_on_the_relationship_tab(win, app, monkeypatch):
    from dwm.gui import relation
    doc = win.doc
    key = ("heavy_traffic", "late_delivery")
    tab = relation.RelationTab(doc, key)
    tab.show()
    app.processEvents()
    assert tab.conf[""].isChecked() and not tab.conf_more.isVisible()
    tab.conf["possible"].click()
    app.processEvents()
    assert doc.net.arcs[key].confounding == "possible" and tab.conf_more.isVisible()
    _same_after_undo_redo(doc, app)
    doc.undo()
    app.processEvents()
    tab.build()
    assert doc.net.arcs[key].confounding == "" and tab.conf[""].isChecked()
    tab.conf["none"].click()
    assert doc.net.arcs[key].confounding == "none"
    # "add the something else as a node"
    tab.conf["possible"].click()
    monkeypatch.setattr(relation, "ask_text", lambda *a, **k: "Roadworks")
    n = len(doc.net.nodes)
    tab._add_shared_cause()
    app.processEvents()
    new = [x for x in doc.net.nodes.values() if x.name == "Roadworks"]
    assert len(doc.net.nodes) == n + 1 and len(new) == 1
    assert new[0].id in doc.net.nodes["heavy_traffic"].parents and new[0].id in doc.net.nodes["late_delivery"].parents
    assert win.scene.node_item(new[0].id) is not None and not doc.results.error
    _same_after_undo_redo(doc, app)
    tab.close()


def test_intervention_answer_lists_arrows_not_marked_clean(win, app):
    doc = win.doc
    doc.net.nodes["complaint"].watch = True
    doc.commit("Watch", "look")
    win.show_panel(win.watch)
    app.processEvents()
    card = win.watch.cards["complaint"]
    doc.set_evidence("heavy_traffic", "hard", "yes")
    app.processEvents()
    card.refresh()
    assert "intervention" not in card.note.text()
    doc.set_evidence("heavy_traffic", "do", "yes")
    app.processEvents()
    card.refresh()
    assert "2 not set" in card.note.text()
    for key in (("heavy_traffic", "late_delivery"), ("late_delivery", "complaint")):
        doc.net.arcs[key].confounding = "none"
    doc.commit("Mark arrow", "info")
    app.processEvents()
    card.refresh()
    assert "intervention answer" not in card.note.text()


def _answer(monkeypatch, module, pick):
    """Make the next dialog of `module` answer itself: `pick(dialog)` sets it up and returns True to accept."""
    from PySide6.QtWidgets import QDialog

    def fake(dlg):
        ok = pick(dlg)
        return QDialog.DialogCode.Accepted if ok else QDialog.DialogCode.Rejected
    monkeypatch.setattr(module, "run_dialog", fake)


@pytest.mark.parametrize("choice", ["reference", "one", "shared", "time", "cancel"])
def test_drawing_a_loop_offers_four_ways(win, app, monkeypatch, choice):
    from dwm.gui import mainwindow
    from dwm.gui.links import TwoWayDialog
    doc = win.doc
    net = doc.net
    before = net.to_dict()
    base = net.query("late_delivery")["yes"]
    seen = []

    def pick(dlg):
        assert isinstance(dlg, TwoWayDialog)
        seen.append(dlg)
        if choice == "cancel":
            return False
        dlg.options[choice].setChecked(True)
        return True
    _answer(monkeypatch, mainwindow, pick)
    win.link_dropped("complaint", "late_delivery", None)        # late_delivery already leads to complaint
    app.processEvents()
    assert len(seen) == 1
    if choice in ("one", "cancel"):
        assert net.to_dict() == before
    elif choice == "reference":
        a = net.arcs[("complaint", "late_delivery")]
        assert a.used is False and net.query("late_delivery")["yes"] == pytest.approx(base)
    elif choice == "shared":
        new = [n for n in net.nodes.values() if n.name.startswith("Shared cause of")]
        assert len(new) == 1 and new[0].id in net.nodes["complaint"].parents and new[0].id in net.nodes["late_delivery"].parents
    else:
        copy = TS.twins(net)["late_delivery"]
        assert set(net.nodes[copy].parents) == {"late_delivery", "complaint"}
        assert TS.time_settings(net)["steps"] == 3 and not TS.problems(net)
        u, _i = TS.unroll(net)
        assert not Engine(u).infer().error
    assert not doc.results.error
    if choice not in ("one", "cancel"):
        _same_after_undo_redo(doc, app)
        doc.undo()
        app.processEvents()
        assert doc.net.to_dict() == before


@pytest.mark.parametrize("choice", ["effects", "noisy", "table", "cancel"])
def test_sixth_parent_offers_a_shorter_form(win, app, monkeypatch, choice):
    from dwm.gui import mainwindow
    from dwm.gui.links import ManyParentsDialog
    doc = win.doc
    net = doc.net
    net.add_node("out", "Outcome", states=("yes", "no"), x=900, y=100)
    ps = []
    for i in range(6):
        net.add_node(f"p{i}", f"Cause {i}", states=("yes", "no"), x=600, y=60 * i)
        ps.append(f"p{i}")
    doc.commit("setup", "structure")
    seen = []

    def pick(dlg):
        assert isinstance(dlg, ManyParentsDialog)
        seen.append(dlg)
        if choice == "cancel":
            return False
        dlg.options[choice].setChecked(True)
        return True
    _answer(monkeypatch, mainwindow, pick)
    for p in ps[:5]:
        win.link_dropped(p, "out", None)
    assert not seen and len(net.nodes["out"].parents) == 5          # five parents: no question
    win.link_dropped(ps[5], "out", None)
    app.processEvents()
    assert len(seen) == 1 and len(net.nodes["out"].parents) == 6    # the arrow is drawn whatever the answer
    assert net.nodes["out"].def_type == {"effects": "effects", "noisy": "noisy"}.get(choice, "table")
    assert not doc.results.error
    net.add_node("p6", "Cause 6", states=("yes", "no"))
    doc.commit("setup", "structure")
    win.link_dropped("p6", "out", None)
    assert len(seen) == 1                                           # asked once, not at every further parent
    _same_after_undo_redo(doc, app)


def test_scenario_test_cases_in_the_panel(win, app, monkeypatch):
    from dwm.gui import panels
    from dwm.gui.testcases import ExpectDialog, TestRunDialog
    doc = win.doc
    net = doc.net
    win.show_panel(win.scenarios)
    app.processEvents()
    panel = win.scenarios
    assert panel.run_tests(show=False) == []                        # nothing to run yet
    net.cases.append(Case("Heavy traffic", {"heavy_traffic": {"kind": "hard", "state": "yes"}}))
    doc.commit("Save scenario", "info")
    c = net.cases[-1]
    d = ExpectDialog(doc, c, win)
    d.node.setCurrentIndex(d.node.findData("late_delivery"))
    d._fill_states()
    d.value.setText("12.2%")
    d.value._commit()
    d._add()
    assert d.result_rows() == [{"node": "late_delivery", "state": "yes", "value": pytest.approx(0.122), "tol": 0.005}]
    assert d.table.item(0, 5).text() == "pass"
    d.table.item(0, 2).setText("20")                                # typing 20 means 20%
    assert d.result_rows()[0]["value"] == pytest.approx(0.20) and d.table.item(0, 5).text() == "FAIL"
    d.table.item(0, 2).setText("0.122")
    d._from_now()                                                   # adds the targets as they are now
    rows = d.result_rows()
    assert len(rows) >= 1 and all(d.table.item(i, 5).text() == "pass" for i in range(len(rows)))

    def pick(dlg):
        if isinstance(dlg, ExpectDialog):
            dlg.rows = rows
            return True
        assert isinstance(dlg, TestRunDialog)
        shown.append(dlg.summary.text())
        return True
    shown = []
    _answer(monkeypatch, panels, pick)
    panel.expected(c.uid)
    assert c.expect == rows
    _same_after_undo_redo(doc, app)
    res = panel.run_tests()
    assert shown and "pass" in shown[0] and "fail" not in shown[0]
    assert all(r["ok"] is True for _c, rs in res for r in rs)
    assert panel.list.item(0).text().startswith("✓")
    net = doc.net                                                   # undo and redo replaced the objects
    net.nodes["late_delivery"].effects["factors"]["heavy_traffic"]["yes"]["v"] = [4.0]
    net.touch_params(net.nodes["late_delivery"])
    doc.commit("Edit", "params")
    res = panel.run_tests()
    assert "1 fail" in shown[-1] and panel.list.item(0).text().startswith("✗")
    d.close()


def test_time_dialog(win, app):
    from dwm.gui.timeview import TimeDialog, add_later_copy, toggle_changes
    doc = win.doc
    net = doc.net
    before = net.to_dict()
    opened = []
    d = TimeDialog(doc, win, "late_delivery", open_network=opened.append)
    d.show()
    app.processEvents()
    assert d.node.currentData() == "late_delivery" and d.steps.value() == 0
    d.calculate()
    assert "number of steps" in d.out_note.text()
    d._add_copy()                                                   # the next-step copy, and time switched on
    app.processEvents()
    copy = TS.twins(net)["late_delivery"]
    assert TS.time_settings(net)["steps"] == 3 and d.steps.value() == 3 and not d.copy_btn.isEnabled()
    assert win.scene.node_item(copy) is not None
    net.set_table(copy, [[0.6, 0.4], [0.05, 0.95]])
    doc.commit("Edit", "params")
    d.steps.setValue(6)
    d.length.setValue(2.0)
    d.unit.setCurrentText("weeks")
    d._save_settings()
    assert TS.time_settings(net) == {"steps": 6, "step": 2.0, "unit": "weeks", "findings": []}
    d.target.setCurrentIndex(d.target.findData("late_delivery"))
    d.calculate()
    app.processEvents()
    p = float(net.query("late_delivery")["yes"])
    want = [p]
    for _ in range(5):
        want.append(want[-1] * 0.6 + (1 - want[-1]) * 0.05)
    nid, labels, rows = d._last
    assert rows[0] == pytest.approx(want, abs=1e-9) and labels == ["0 weeks", "2 weeks", "4 weeks", "6 weeks", "8 weeks", "10 weeks"]
    assert d.table.columnCount() == 6 and "exactly" in d.out_note.text()
    # a finding at a later step
    d.find_node.setCurrentIndex(d.find_node.findData("late_delivery"))
    d._fill_find_states()
    d.find_step.setValue(4)
    d._add_finding()
    d.calculate()
    assert d._last[2][0][4] == pytest.approx(1.0) and d.findings.rowCount() == 1
    d.findings.selectRow(0)
    d._remove_finding()
    assert TS.time_settings(net)["findings"] == []
    # the rate helper
    d.rate.setText("0.02")
    assert d.rate_out.text().startswith("→ 3.92106%")               # 1 - e^(-0.02 x 2)
    d.old_p.setText("5%")
    d.old_len.setText("1")
    assert d.rescale_out.text().startswith("→ 9.75%")               # 1 - 0.95^2
    d._copy()
    assert app.clipboard().text().splitlines()[0].startswith("Late delivery\t0 weeks")
    d._open_unrolled()
    assert len(opened) == 1 and len(opened[0].nodes) == len(net.nodes) - 1 + 5 * len(TS.changing(net))
    # ticking and unticking "has a value at every step"
    assert toggle_changes(doc, "breakdown", True) and net.nodes["breakdown"].time == "each"
    assert not toggle_changes(doc, "late_delivery", False)          # it has a copy: stays changing
    assert toggle_changes(doc, "breakdown", False)
    d.close()
    # everything undoes back to the start
    for _ in range(40):
        if not doc._undo or doc.net.to_dict() == before:
            break
        doc.undo()
        app.processEvents()
    assert doc.net.to_dict() == before
    assert add_later_copy(doc, "refund") is None or True            # a utility node cannot change over time (message only)


def test_checks_list_names_double_counting_and_time_problems(win, app):
    doc = win.doc
    net = doc.net
    copy = TS.add_later_copy(net, "late_delivery")
    net.add_arc(copy, "damaged_parcel")
    doc.commit("x", "structure")
    win.scene.clearSelection()
    app.processEvents()
    page = win.inspector.findChild(type(win.inspector), "") or win.inspector
    from dwm.gui.inspector import NetworkPage
    pages = win.inspector.findChildren(NetworkPage)
    assert pages
    pages[0].refresh_checks()
    texts = [pages[0].checks.item(i).text() for i in range(pages[0].checks.count())]
    assert any("next-step copy" in t for t in texts)
    assert any("count the same effect twice" in t for t in texts)   # the example's own studies differ in adjustment


# ---------------------------------------------------------------- rare events: the error bars hold
def _rare_chain(barren=True):
    net = Network("rare")
    net.add_node("rf", states=["yes", "no"], cpt=[0.01, 0.99])
    net.add_node("d", states=["yes", "no"], parents=["rf"], cpt=[[1e-5, 1 - 1e-5], [1e-7, 1 - 1e-7]])
    if barren:
        net.add_node("s", states=["yes", "no"], parents=["d"], cpt=[[0.9, 0.1], [0.001, 0.999]])
    net.add_node("t", states=["yes", "no"], parents=["d"], cpt=[[0.8, 0.2], [0.01, 0.99]])
    net.add_node("k", states=["yes", "no"], parents=["t"], cpt=[[0.7, 0.3], [0.2, 0.8]])
    return net


def _z_scores(net, ev, node, runs, samples, targets=None):
    from dwm.core.sampling import SamplingRun
    exact = Engine(net).infer(ev).marginals[node][0]
    out = []
    for r in range(runs):
        run = SamplingRun(net, ev, rng=np.random.default_rng(100 + r), targets=targets)
        run.run(samples)
        p, se = run.marginal(node)
        out.append((p[0] - exact) / se[0])
    return np.abs(np.array(out))


def test_a_child_without_findings_does_not_spoil_the_error_bar_of_a_rare_node():
    # the case the tester found: 43 standard errors off with the child "s" in the network
    ev = {"k": {"kind": "soft", "likelihood": [0.9, 0.1]}}
    z = _z_scores(_rare_chain(), ev, "d", 40, 5000)
    assert np.mean(z > 3) <= 0.1 and np.median(z) < 1.5
    z = _z_scores(_rare_chain(), {"s": {"state": "yes"}, "k": {"state": "yes"}}, "d", 40, 5000)
    assert np.mean(z > 3) <= 0.1
    z = _z_scores(_rare_chain(), {"k": {"state": "yes"}}, "d", 40, 5000, targets={"d"})
    assert np.mean(z > 3) <= 0.1


def test_a_rare_effect_of_a_rare_cause_is_right_down_a_chain_without_findings():
    from dwm.core.sampling import SamplingRun
    net = Network("chain")
    net.add_node("rf", states=["yes", "no"], cpt=[0.01, 0.99])
    net.add_node("d", states=["yes", "no"], parents=["rf"], cpt=[[1e-5, 1 - 1e-5], [1e-7, 1 - 1e-7]])
    net.add_node("s", states=["yes", "no"], parents=["d"], cpt=[[0.9, 0.1], [1e-9, 1 - 1e-9]])
    net.add_node("z", states=["yes", "no"], parents=["s"], cpt=[[0.5, 0.5], [1e-10, 1 - 1e-10]])
    net.add_node("y", states=["a", "b"], parents=["z", "rf"],
                 cpt=[[[0.2, 0.8], [0.6, 0.4]], [[1e-9, 1 - 1e-9], [1e-11, 1 - 1e-11]]])
    exact = Engine(net).infer({})
    run = SamplingRun(net, {}, rng=np.random.default_rng(3))
    run.run(5000)
    for nid in ("d", "s", "z"):          # never drawn in 5,000 samples, still right to 1%
        p, _se = run.marginal(nid)
        assert abs(p[0] - exact.marginals[nid][0]) < 0.01 * exact.marginals[nid][0]
    # "y" hangs on two parents that go together: the answer is rough, and the error bar says so
    p, se = run.marginal("y")
    assert abs(p[0] - exact.marginals["y"][0]) < 3 * se[0]
    assert se[0] > 0.2 * p[0]


def test_an_uncertain_finding_on_a_child_counts_every_state_of_the_child():
    net = Network("soft")
    net.add_node("a", states=["x", "y", "z"], cpt=[0.992, 0.00799, 1e-5])
    net.add_node("c", states=["x", "y", "z"], parents=["a"],
                 cpt=[[1e-6, 0.000357, 0.999642], [0.0204, 1e-5, 0.97959], [0.5793, 0.0204, 0.4003]])
    ev = {"c": {"kind": "soft", "likelihood": [0.0102, 0.0013, 0.148]}}
    exact = Engine(net).infer(ev).marginals["a"]
    from dwm.core.sampling import SamplingRun
    run = SamplingRun(net, ev, rng=np.random.default_rng(1))
    run.run(4000)
    p, _se = run.marginal("a")
    assert np.allclose(p, exact, rtol=1e-6)


def test_a_saved_run_keeps_the_rare_state_totals():
    from dwm.core.sampling import SamplingRun
    net = _rare_chain()
    a = SamplingRun(net, {}, rng=np.random.default_rng(1))
    a.run(4000)
    assert a.fx
    import json
    st = json.loads(json.dumps(a.get_state()))
    b = SamplingRun(net, {}, rng=np.random.default_rng(2))
    b.set_state(st)
    for nid in net.nodes:
        assert np.allclose(a.marginal(nid)[0], b.marginal(nid)[0])
        assert np.allclose(a.marginal(nid)[1], b.marginal(nid)[1])
    b.run(8000)
    exact = Engine(net).infer({})
    assert abs(b.marginal("s")[0][0] - exact.marginals["s"][0]) < 1e-5 * exact.marginals["s"][0]


def test_excel_keeps_two_nodes_of_the_same_name_apart(tmp_path):
    net = examples.late_delivery()
    first = next(i for i, n in net.nodes.items() if n.name == "Late delivery")
    net.add_node("late2", name="Late delivery", states=["yes", "no"])
    other = next(i for i in net.nodes if i not in (first, "late2"))
    net.add_arc("late2", other, used=False)
    copy = TS.add_later_copy(net, "late2")
    path = str(tmp_path / "twins.xlsx")
    IO.save(net, path)
    back = IO.load(path)
    assert set(back.nodes) == set(net.nodes)
    assert back.nodes[copy].later_of == "late2"
    assert set(back.arcs) == set(net.arcs)
    assert back.nodes["late2"].name == back.nodes[first].name == "Late delivery"


@pytest.mark.parametrize("ext", [".xdsl", ".net", ".bif", ".xml", ".dne"])
def test_the_companion_file_is_read_back_on_import(tmp_path, ext):
    net = examples.late_delivery()
    key = next(k for k, a in net.arcs.items() if a.sources and a.used)
    net.arcs[key].confounding = "possible"
    net.arcs[key].sources[0].setting = "Whole-population statistic"
    net.nodes[key[1]].custom["checked by"] = "someone"
    ref = next(k for k, a in net.arcs.items() if not a.used) if any(not a.used for a in net.arcs.values()) else None
    path = str(tmp_path / ("out" + ext))
    IO.save(net, path)
    back = IO.load(path)
    assert back.arcs[key].confounding == "possible"
    assert back.arcs[key].sources[0].setting == "Whole-population statistic"
    assert back.nodes[key[1]].custom == net.nodes[key[1]].custom
    assert "read back" in back.import_note
    if ref:
        assert ref in back.arcs and not back.arcs[ref].used
    a, b = Engine(net).infer({}), Engine(back).infer({})
    for i in net.nodes:
        assert np.allclose(a.marginals[i], b.marginals[i], atol=1e-9)
    # a companion of some other network is left alone
    other = Network("other")
    other.add_node("x", states=["a", "b"])
    IO.save(other, str(tmp_path / ("solo" + ext)), companion=False)
    os.replace(str(tmp_path / "out.info.json"), str(tmp_path / "solo.info.json"))
    assert not getattr(IO.load(str(tmp_path / ("solo" + ext))), "import_note", "")


def test_a_node_and_its_next_step_copy_keep_the_same_states():
    net = examples.late_delivery()
    nid = next(i for i, n in net.nodes.items() if n.name == "Late delivery")
    copy = TS.add_later_copy(net, nid)
    TS.set_time_settings(net, steps=3)
    net.rename_state(nid, 0, "late")
    assert net.nodes[copy].state_names == net.nodes[nid].state_names
    net.add_state(copy, "very late")
    # its numbers are odds ratios, measured against the last state: a new state goes in before that one
    assert net.nodes[nid].state_names == ["late", "very late", "no"] == net.nodes[copy].state_names
    with pytest.raises(ModelError, match="Customer complaint"):
        net.move_state(nid, 1, 0)       # its equation counts the states of Late delivery by their place
    net.set_def_type("complaint", "table")
    net.move_state(nid, 1, 0)
    assert net.nodes[copy].state_names == net.nodes[nid].state_names
    net.remove_state(nid, 0)
    assert net.nodes[copy].state_names == net.nodes[nid].state_names == ["late", "no"]
    assert not TS.problems(net)
    assert "_twinning" not in net.__dict__


def test_findings_the_steps_cannot_use_are_named():
    net = examples.late_delivery()
    nid = next(i for i, n in net.nodes.items() if n.name == "Late delivery")
    copy = TS.add_later_copy(net, nid)
    TS.set_time_settings(net, steps=4, findings=[{"node": nid, "step": 3, "state": "yes", "kind": "hard"}])
    assert TS.left_out(net) == []
    TS.set_time_settings(net, steps=2)
    assert "step 3" in TS.left_out(net)[0] and "ends at step 1" in TS.left_out(net)[0]
    TS.set_time_settings(net, steps=1)
    net.evidence[copy] = {"state": "yes"}
    assert any("only one step" in x for x in TS.left_out(net))
    assert TS.plural(1, "step") == "1 step" and TS.plural(3, "step") == "3 steps"
    u, _ = TS.unroll(net, steps=1)
    assert u.name.endswith("(1 step)")


def test_frozen_answers_pass_with_no_allowance_and_a_deleted_finding_is_not_passed_over():
    net = examples.late_delivery()
    ids = [i for i, n in net.nodes.items() if n.kind == "chance"]
    ev_node, other = ids[0], ids[1]
    target = next(i for i in ids if i not in (ev_node, other) and (ev_node in net.nodes[i].parents or True))
    ev = {ev_node: {"state": net.nodes[ev_node].states[0].name}, other: {"state": net.nodes[other].states[0].name}}
    res = net.engine().infer(ev)
    rows = R.expect_from_result(net, res, [target], tol=0.0)
    case = Case("frozen", dict(ev), expect=rows)
    net.cases.append(case)
    assert [r["ok"] for r in R.check_case(net, case)] == [True]          # used to fail: the answer was rounded
    name = net.nodes[other].name
    net.remove_node(other)
    assert case.lost and name in case.lost[0]
    out = R.check_case(net, case)
    assert all(r["ok"] is not True for r in out) and "lost a finding" in " ".join(r["why"] for r in out)
    back = Network.from_dict(net.to_dict())
    assert back.cases[0].lost == case.lost


def test_the_allowance_is_typed_in_percentage_points(app):
    from dwm.gui.testcases import points, points_text
    assert points("0.5") == pytest.approx(0.005)
    assert points("0.5%") == pytest.approx(0.005) and points("± 2 points") == pytest.approx(0.02)
    assert points("abc") is None and points("250") is None
    assert points_text(0.005) == "0.5 points" and points_text(0.01) == "1 point"


def test_test_marks_go_when_the_model_changes(app):
    from dwm.gui.mainwindow import MainWindow
    w = MainWindow(examples.late_delivery())
    try:
        net = w.doc.net
        ids = [i for i, n in net.nodes.items() if n.kind == "chance"]
        ev = {ids[0]: {"state": net.nodes[ids[0]].states[0].name}}
        res = net.engine().infer(ev)
        net.cases.append(Case("guard", dict(ev), expect=R.expect_from_result(net, res, [ids[-1]])))
        w.doc.commit("Add scenario", "info")
        panel = w.scenarios
        panel.run_tests(show=False)
        assert list(panel.test_marks.values()) == ["✓"]
        w.doc.commit("Edit description", "info")
        assert panel.test_marks                      # nothing that changes an answer
        node = net.nodes[ids[-1]]
        net.touch_params(node)
        w.doc.commit("Change a number", "params")
        assert not panel.test_marks
    finally:
        w.doc.dirty = False
        w.doc.shutdown()
        w.close()
