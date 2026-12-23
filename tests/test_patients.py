"""Person by person: the many-people calculation against the exact one, the columns that give the answer away, the graph's numbers."""
import numpy as np
import pytest

from dwm.core import accuracy as A
from dwm.core import learn as L
from dwm.core import patients as P
from dwm.core.engine import Engine
from dwm.core.model import Network
from tests.test_accuracy import cases, small, write
from tests.util import random_net


def exact(net, nid, facts):
    r = Engine(net).infer({i: {"kind": "hard", "state": net.nodes[i].states[s].name} for i, s in facts.items()}, targets={nid}, scope="exact")
    return np.full(net.nodes[nid].n, np.nan) if r.error else np.asarray(r.marginals[nid])


def random_people(net, nid, rng, n):
    ids, rows = L.generate_cases(net, n, seed=int(rng.integers(1 << 30)))
    data = {}
    for k, i in enumerate(ids):
        a = np.array([net.nodes[i].state_index(r[k]) for r in rows], dtype=np.int16)
        a[rng.random(n) < 0.45] = -1
        data[i] = a
    data.pop(nid)
    return data


@pytest.mark.parametrize("seed", range(12))
def test_same_chances_as_the_exact_calculation(seed):
    rng = np.random.default_rng(seed)
    net = random_net(rng, n_nodes=11, noisy_prob=0.3, effects_prob=0.3)
    nid = list(net.nodes)[int(rng.integers(len(net.nodes)))]
    data = random_people(net, nid, rng, 40)
    c = P.Crowd(net, nid)
    got, err = c.chances(data, 40, good=0.004)
    assert (c.usable > 0).all()
    for k in range(40):
        want = exact(net, nid, {i: int(a[k]) for i, a in data.items() if a[k] >= 0})
        assert np.abs(got[k] - want).max() < 5 * err[k].max() + 0.004, (k, got[k], want, err[k])


def two_sided():
    """A box that looks at one of two others, depending on a third, and one that is "either of these" (as in a joined network)."""
    n = Network("two sided")
    n.add_node("d", "Diabetes")
    n.set_table("d", [0.2, 0.8])
    for i, p in (("age", 0.3), ("smoke", 0.25)):
        n.add_node(i, i.title())
        n.set_table(i, [p, 1 - p])
    n.add_node("s1", "Stroke (if diabetes)", parents=["age"])
    n.set_table("s1", [[0.3, 0.7], [0.1, 0.9]])
    n.add_node("s0", "Stroke (if no diabetes)", parents=["age", "smoke"])
    n.set_table("s0", [[0.2, 0.8], [0.12, 0.88], [0.06, 0.94], [0.02, 0.98]])
    n.add_node("s", "Stroke", parents=["d", "s1", "s0"])
    n.set_table("s", [[1, 0], [1, 0], [0, 1], [0, 1], [1, 0], [0, 1], [1, 0], [0, 1]])
    n.add_node("h", "Heart attack", parents=["age"])
    n.set_table("h", [[0.1, 0.9], [0.02, 0.98]])
    n.add_node("any", "Any of these", parents=["s", "h"])
    n.set_table("any", [[1, 0], [1, 0], [1, 0], [0, 1]])
    return n


@pytest.mark.parametrize("nid", ["d", "s", "h", "age"])
def test_boxes_that_follow_from_others(nid):
    net = two_sided()
    data = random_people(net, nid, np.random.default_rng(3), 60)
    got, err = P.Crowd(net, nid).chances(data, 60, good=0.003)
    for k in range(60):
        want = exact(net, nid, {i: int(a[k]) for i, a in data.items() if a[k] >= 0})
        assert np.abs(got[k] - want).max() < 5 * err[k].max() + 0.003


def test_impossible_facts_have_no_answer_and_do_not_hurt_the_others():
    net = two_sided()
    data = {"s": np.array([0, 0, 1]), "any": np.array([1, 0, 1])}       # a stroke, and none of these
    got, _ = P.Crowd(net, "d").chances(data, 3, most=512)
    assert np.isnan(got[0]).all() and np.isfinite(got[1:]).all()
    assert P.Crowd(net, "d").chances({}, 0)[0].shape == (0, 2)


def test_a_risk_factor_without_a_rate_counts_as_absent_unless_known():
    net = two_sided()
    net.nodes["smoke"].basis = "not known"
    net.touch() if hasattr(net, "touch") else None
    c = P.Crowd(net, "s")
    got, _ = c.chances({"d": np.array([1, 1, 1]), "age": np.array([0, 0, 0]), "smoke": np.array([-1, 0, 1])}, 3)
    assert got[:, 0] == pytest.approx([0.12, 0.2, 0.12], abs=1e-9)


def test_for_scripts():
    net = two_sided()
    r = P.ask(net, "d", 0, [{"s": 0, "age": 0}, {"s": 0, "age": 0}, {}])
    assert r[0] == r[1] and r[2][0] == pytest.approx(0.2, abs=1e-9)
    assert r[0][0] == pytest.approx(exact(net, "d", {"s": 0, "age": 0})[0], abs=0.02) and r[0][2] > 100


def table(tmp_path, m=6000, seed=1, change=None, weight=False):
    net = small()
    head, rows = cases(net, m, seed=seed, weight=weight)
    if change:
        head, rows = change(head, rows)
    return net, A.people(net, A.read(write(tmp_path / f"t{seed}.csv", head, rows)))


def test_a_right_network_lies_on_the_diagonal(tmp_path):
    net, p = table(tmp_path)
    t = P.test_people(net, p, "ill")
    assert not t.problem and t.people == t.of == 6000 and t.impossible == 0
    assert set(t.used) == {"age", "bw", "sign"} and not t.left_out and t.known == pytest.approx(3)
    assert abs(t.real - t.network) < 0.015 and t.miss < 0.025
    lo, hi = t.line.slope_range
    assert lo < 1 < hi and abs(t.line.start) < 0.15
    assert t.brier < t.brier_same and 0.7 < t.ranking < 1
    # the dots by hand
    for b in t.bins:
        m = (t.chance >= b.low) & (t.chance < b.high)
        assert b.people == m.sum() and b.cases == t.has[m].sum() and b.real == pytest.approx(t.has[m].mean())
    assert sum(b.people for b in t.bins) == 6000
    # the chances are those of the exact calculation
    for k in (0, 17, 401):
        want = exact(net, "ill", {i: int(a[k]) for i, a in p.data.items() if i != "ill"})[0]
        assert t.chance[k] == pytest.approx(want, abs=1e-6)


def test_a_wrong_network_does_not(tmp_path):
    net, p = table(tmp_path)
    net.set_table("sign", [[0.99, 0.01], [0.02, 0.98]])         # far too sure of the sign
    t = P.test_people(net, p, "ill")
    assert t.line.slope_range[1] < 0.7 and t.miss > 0.08


def test_some_of_the_people_weights_and_choice(tmp_path):
    net, p = table(tmp_path, weight=True)
    t = P.test_people(net, p, "ill", most=500, allowed=["age"])
    assert t.people == 500 and t.of == 6000 and t.weighted and t.used == ["age"] and set(t.left_out) == {"bw", "sign"}
    assert len(np.unique(t.row)) == 500 and t.real == pytest.approx(np.average(t.has, weights=t.weight))
    again = P.test_people(net, p, "ill", most=500, allowed=["age"])
    assert (again.row == t.row).all() and (again.chance == t.chance).all()


def test_columns_that_give_the_outcome_away(tmp_path):
    def change(head, rows):
        k, s = head.index("Ill"), head.index("Sign")
        return head, [r[:s] + [("yes" if i % 2 else "no") if r[k] == "yes" else ""] for i, r in enumerate(rows)]
    net, p = table(tmp_path, change=change)
    assert P.giveaways(net, p, "ill", 0) == {"sign": "only filled in for people with the outcome"}

    def never(head, rows):
        k, s = head.index("Ill"), head.index("Sign")
        return head, [r[:s] + ["no" if r[k] == "yes" else "yes" if i % 3 else "no"] for i, r in enumerate(rows)]
    net, p = table(tmp_path, change=never, seed=2)
    assert P.giveaways(net, p, "ill", 0) == {"sign": "nobody with Sign: yes has the outcome"}
    t = P.test_people(net, p, "ill", leave_out=["age"])
    assert t.left_out == {"sign": "nobody with Sign: yes has the outcome", "age": "left out by you"} and t.used == ["bw"]
    net, p = table(tmp_path, seed=3)
    assert P.giveaways(net, p, "ill", 0) == {}


def test_not_known_can_count_as_no(tmp_path):
    def change(head, rows):
        s = head.index("Sign")
        return head, [r[:s] + [r[s] if r[s] == "yes" else ""] for r in rows]
    net, p = table(tmp_path, change=change)
    t = P.test_people(net, p, "ill", assume_no=["sign"])
    whole = P.test_people(*table(tmp_path), "ill")
    assert t.chance == pytest.approx(whole.chance, abs=1e-9)


def test_problems_are_said(tmp_path):
    net, p = table(tmp_path, m=200)
    q = A.People("x", "x", 200, {k: v for k, v in p.data.items() if k != "ill"})
    assert "no column" in P.test_people(net, q, "ill").problem
    q = A.People("x", "x", 200, {**p.data, "ill": np.zeros(200, dtype=np.int16)})
    assert "Everybody or nobody" in P.test_people(net, q, "ill").problem
    with pytest.raises(InterruptedError):
        P.test_people(net, p, "ill", progress=lambda done, of: False)


def test_regression_against_a_known_answer():
    rng = np.random.default_rng(5)
    q = rng.uniform(0.02, 0.98, 40000)
    x = np.log(q / (1 - q))
    y = (rng.random(len(q)) < 1 / (1 + np.exp(-(-0.5 + 0.6 * x)))).astype(float)
    f = P.regression(q, y, np.ones(len(q)))
    assert f.start == pytest.approx(-0.5, abs=0.05) and f.slope == pytest.approx(0.6, abs=0.03)
    mid, lo, hi = f.at(0.5)
    assert lo < mid < hi and mid == pytest.approx(1 / (1 + np.exp(0.5)), abs=0.01)
    twice = P.regression(np.r_[q, q], np.r_[y, y], np.ones(2 * len(q)))        # a weight of 2 is not twice the people
    heavy = P.regression(q, y, np.full(len(q), 2.0))
    assert heavy.slope == pytest.approx(f.slope) and heavy.cov == pytest.approx(f.cov) and twice.cov == pytest.approx(f.cov / 2)
    assert P.regression(np.full(10, 0.3), np.r_[1, np.zeros(9)], np.ones(10)) is None


def test_all_data_sets_together_and_the_report(tmp_path):
    net, p = table(tmp_path, m=1500)
    _, q = table(tmp_path, m=1000, seed=2)
    a, b = P.test_people(net, p, "ill"), P.test_people(net, q, "ill")
    both = P.pooled([a, b])
    assert both.people == 2500 and sum(x.cases for x in both.bins) == a.has.sum() + b.has.sum()
    assert P.pooled([a]) is None
    one, two, three = P.person_rows(net, [a, b])
    assert len(one) == 3 and all(len(r) == len(one[0]) for r in one) and all(len(r) == len(two[0]) for r in two)
    assert len(three) == 1 + 2 * 3


# ------------------------------------------------------------------ the window
from tests.test_accuracy import win as _win          # noqa: E402

win = _win


def test_the_window_person_by_person(win, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFileDialog
    from dwm.gui import accuracyview as V
    from dwm.io.tabular import read_xlsx
    from tests.standins import strict
    app, w, d = win
    d.mode.setCurrentIndex(0)
    d._mode_picked()
    files = []
    for k in range(2):
        head, rows = cases(w.doc.net, 2500 - 1000 * k, seed=k)
        head, rows = head + ["Color"], [r + ["red"] for r in rows]
        files.append(write(tmp_path / f"set {k}.csv", head, rows))
    files.append(write(tmp_path / "short.csv", ["Older age", "Ill"], [["yes", "no"]] * 5))
    d.load(files)
    d.wait()
    d.outcome.setCurrentIndex(d.outcome.findData("ill"))
    assert not d.many.isHidden() and d.persons.isHidden() and "everything" in d.l_known.text()
    d.b_run.click()
    d.wait()
    assert set(d.results) == {*files, V.ALL} and d.table.item(0, 0).text() == "All data sets"
    assert d.results[files[0]].people == V.SOME and d.results[V.ALL].people == V.SOME + 1500
    assert not d.persons.isHidden() and d.persons.test is d.results[V.ALL] and "really have it" in d.reading.text()
    assert not d.persons.render_pixmap().isNull() and d.persons._hit
    for k in range(d.table.rowCount()):
        d.table.setCurrentCell(k, 0)
        d.grab()
    assert "Only 5" in d.reading.text() and d.persons.isHidden() and not d.l_copy.isEnabled()
    d.table.setCurrentCell(1, 0)
    assert d.persons.test is d.results[files[0]] and d.l_columns.isEnabled()
    out = str(tmp_path / "result.xlsx")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", strict(lambda *a, **k: (out, "")))
    d.b_save.click()
    assert [r[0] for r in read_xlsx(out, "Data sets")] == ["Data set", "All data sets", "set 0", "set 1", "short"]
    assert len(read_xlsx(out, "Calibration")) == 1 + sum(len(x.bins) for x in d.results.values())
    assert read_xlsx(out, "Columns used")[0][0] == "Data set"
    # everybody, and only what is ticked
    d.many.setCurrentIndex(d.many.count() - 1)
    k = V.KnownDialog(w.doc.net, "ill", d.active(), None, d, True, {"sign": "because"}, False)
    k.auto.setChecked(False)
    assert not k.ok.isEnabled() and any("gives the answer away" in k.list.item(j).text() for j in range(k.list.count()))
    for j in range(k.list.count()):
        k.list.item(j).setCheckState(Qt.CheckState.Checked)
    assert k.ok.isEnabled() and len(k.choice()) == 3
    d.factors = ["age"]
    d.b_run.click()
    d.wait()
    assert d.results[files[0]].people == 2500 and d.results[files[0]].used == ["age"]
    # to groups and back
    d.mode.setCurrentIndex(1)
    d._mode_picked()
    assert not d.results and d.persons.isHidden() and d.many.isHidden()
    d.b_run.click()
    d.wait()
    assert d.chart.sections and V.ALL not in d.results
    d.mode.setCurrentIndex(0)
    d._mode_picked()
    d.b_run.click()
    d.stop()
    d.wait()
    d.b_run.click()
    d.close()
    assert d.job is None


def test_a_percentage_reads_as_one():
    from dwm.core.model import Source
    assert Source(measure="%", value="15.8").short() == "15.8%" and Source(measure="%", value="15.8%").short() == "15.8%"
    assert Source(measure="OR", value="2").short() == "OR 2" and Source(measure="%").short() == "%"


def test_a_group_without_a_case_gives_nothing_away():
    from dwm.core.accuracy import People
    from dwm.core.model import Network
    n = Network("few")
    n.add_node("a", "Age group", states=["18 to 24", "25 to 64", "65 or older"])
    n.set_table("a", [0.2, 0.4, 0.4])
    for i in ("x", "ill"):
        n.add_node(i, i)
        n.set_table(i, [0.3, 0.7])
    age = np.repeat([0, 1, 2], 1000).astype(np.int16)
    ill = np.where((age > 0) & (np.arange(3000) % 4 == 0), 0, 1).astype(np.int16)
    p = People("t", "", 3000, {"a": age, "x": np.where(age == 0, 0, 1).astype(np.int16), "ill": ill})
    assert P.giveaways(n, p, "ill", 0) == {"x": "nobody with x: yes has the outcome"}
    n.nodes["x"].diagnostic_type = "Demographics"
    assert P.giveaways(n, p, "ill", 0) == {}
    p.data["a"] = np.where(ill == 0, 2, 0).astype(np.int16)              # a state that is the outcome still does
    assert list(P.giveaways(n, p, "ill", 0)) == ["a"]
