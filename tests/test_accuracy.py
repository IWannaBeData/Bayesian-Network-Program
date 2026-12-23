"""Test accuracy: the counts by hand, the network's side against the exact joint, files, and the window."""
import gzip
import itertools
import os

import numpy as np
import pytest

from dwm.core import accuracy as A
from dwm.core import learn as L
from dwm.core.model import ModelError, Network


def small():
    n = Network("made up")
    n.add_node("age", "Older age", states=["yes", "no"])
    n.set_table("age", [0.4, 0.6])
    n.add_node("bw", "Body weight", states=["obesity", "overweight", "neither"], parents=["age"])
    n.set_table("bw", [[0.3, 0.4, 0.3], [0.2, 0.3, 0.5]])
    n.add_node("ill", "Ill", states=["yes", "no"], parents=["age", "bw"])
    n.set_table("ill", [[0.5, 0.5], [0.35, 0.65], [0.2, 0.8], [0.25, 0.75], [0.12, 0.88], [0.05, 0.95]])
    n.add_node("sign", "Sign", states=["yes", "no"], parents=["ill"])
    n.set_table("sign", [[0.8, 0.2], [0.1, 0.9]])
    return n


def write(path, header, rows):
    text = "\n".join(",".join(f'"{x}"' if "," in str(x) else str(x) for x in r) for r in [header, *rows]) + "\n"
    if str(path).endswith(".gz"):
        with gzip.open(path, "wt", encoding="utf-8") as f:
            f.write(text)
    else:
        path.write_text(text, encoding="utf-8")
    return str(path)


def cases(net, m, seed=1, weight=False):
    ids, rows = L.generate_cases(net, m, seed=seed)
    at = {i: k for k, i in enumerate(ids)}
    head = ["Person", "Older age", "Obesity", "Overweight", "Ill", "Sign"] + (["Survey weight"] if weight else [])
    rng = np.random.default_rng(seed)
    out = []
    for k, r in enumerate(rows):
        bw = r[at["bw"]]
        out.append([k + 1, r[at["age"]], "yes" if bw == "obesity" else "no", "yes" if bw == "overweight" else "no", r[at["ill"]], r[at["sign"]]]
                   + ([round(float(rng.uniform(0.5, 3)), 3)] if weight else []))
    return head, out


def test_columns_find_their_nodes_and_states(tmp_path):
    net = small()
    t = A.read(write(tmp_path / "a.csv", ["person", " older AGE ", "Obesity", "Overweight", "Ill", "Body mass"],
                     [[1, "yes", "yes", "no", "no", 31], [2, "no", "no", "no", "yes", 22], [3, "", "no", "yes", "x", 27],
                      [4, "1", "yes", "yes", "0", 40], [5, "no", "no", "", "no", 20]]))
    assert A.match(net, t.header) == {1: ("age", None), 2: ("bw", 0), 3: ("bw", 1), 4: ("ill", None)}
    p = A.people(net, t)
    assert p.data["age"].tolist() == [0, 1, -1, 0, 1]
    # yes to both contradicts itself, no to one with the other empty is not known
    assert p.data["bw"].tolist() == [0, 2, 1, -1, -1]
    assert p.data["ill"].tolist() == [1, 0, -1, 1, 1] and p.unread == {"Ill": ["x"]}
    assert p.weight is None and p.matched["Obesity"] == "bw"


def test_shares_and_ranking_by_hand():
    w, y = np.array([1.0, 1, 2, 4]), np.array([1.0, 0, 1, 0])
    p, low, high = A.share(w, y)
    assert p == pytest.approx(3 / 8) and 0 < low < p < high < 1
    # Wilson with 10 of 100: 5.52% to 17.44%
    p, low, high = A.share(np.ones(100), np.r_[np.ones(10), np.zeros(90)])
    assert (p, round(low, 4), round(high, 4)) == (0.1, 0.0552, 0.1744)
    assert A.share(np.ones(100), np.r_[np.ones(10), np.zeros(90)], True)[1] < low
    rng = np.random.default_rng(3)
    q, y, w = rng.integers(0, 5, 60) / 5, rng.integers(0, 2, 60).astype(float), rng.uniform(0.2, 2, 60)
    num = den = 0.0
    for i, j in itertools.product(np.where(y == 1)[0], np.where(y == 0)[0]):
        den += w[i] * w[j]
        num += w[i] * w[j] * (1.0 if q[i] > q[j] else 0.5 if q[i] == q[j] else 0.0)
    assert A.ranking(q, y, w) == pytest.approx(num / den)


@pytest.mark.parametrize("weight", [False, True])
def test_every_group_against_a_plain_count(tmp_path, weight):
    net = small()
    head, rows = cases(net, 3000, weight=weight)
    p = A.people(net, A.read(write(tmp_path / "b.csv.gz", head, rows)))
    t = A.test(net, p, "ill")
    assert not t.problem and set(t.factors) == {"age", "bw"} and t.people == 3000 and t.left_out == 0 and t.weighted is weight
    assert len(t.groups) == 6
    table = {("yes", "obesity"): .5, ("yes", "overweight"): .35, ("yes", "neither"): .2, ("no", "obesity"): .25, ("no", "overweight"): .12,
             ("no", "neither"): .05}
    total = off = same = 0.0
    wt = lambda r: r[6] if weight else 1.0              # noqa: E731
    everyone = sum(wt(r) for r in rows if r[4] == "yes") / sum(wt(r) for r in rows)
    for g in t.groups:
        k = dict(g.known)
        a, b = net.nodes["age"].states[k["age"]].name, net.nodes["bw"].states[k["bw"]].name
        mine = [r for r in rows if r[1] == a and (r[2], r[3]) == {"obesity": ("yes", "no"), "overweight": ("no", "yes"), "neither": ("no", "no")}[b]]
        real = sum(wt(r) for r in mine if r[4] == "yes") / sum(wt(r) for r in mine)
        assert g.people == len(mine) and g.cases == sum(r[4] == "yes" for r in mine)
        assert g.real == pytest.approx(real) and g.network == pytest.approx(table[a, b]) and g.low <= g.real <= g.high
        s = sum(wt(r) for r in mine)
        total, off, same = total + s, off + s * abs(real - table[a, b]), same + s * abs(real - everyone)
    assert t.real == pytest.approx(everyone) and t.miss == pytest.approx(off / total) and t.miss_same == pytest.approx(same / total)
    # the data come from this very network: it must do well, and better than one chance for all
    assert t.miss < 0.03 < t.miss_same and sum(g.inside for g in t.groups) >= 4 and 0.65 < t.ranking < 0.85
    assert t.groups == sorted(t.groups, key=lambda g: (dict(g.known)[t.factors[0]] == 0 if t.factors[0] == "age" else 0))


def test_what_is_known_can_be_chosen(tmp_path):
    net = small()
    head, rows = cases(net, 2000)
    p = A.people(net, A.read(write(tmp_path / "c.csv", head, rows)))
    assert A.test(net, p, "ill", allowed=["age"]).factors == ["age"]
    t = A.test(net, p, "ill", allowed=["sign", "age"])                  # also what comes after it
    assert set(t.factors) == {"sign", "age"}
    ev = {"sign": {"kind": "hard", "state": "yes"}, "age": {"kind": "hard", "state": "no"}}
    g = next(g for g in t.groups if dict(g.known) == {"sign": 0, "age": 1})
    assert g.network == pytest.approx(net.engine().infer(ev)["ill"][0])
    # nothing before it in the table: what follows from it is used
    del p.data["age"], p.data["bw"]
    assert A.test(net, p, "ill").factors == ["sign"]


def test_what_everybody_shares_is_told_to_the_network(tmp_path):
    net = small()
    head, rows = cases(net, 4000)
    p = A.people(net, A.read(write(tmp_path / "old.csv", head, [r for r in rows if r[1] == "yes"])))
    t = A.test(net, p, "ill")
    assert t.factors == ["bw"] and t.same == (("age", 0),)
    assert {dict(g.known)["bw"]: round(g.network, 6) for g in t.groups} == {0: .5, 1: .35, 2: .2}
    assert A.group_words(net, t.same) == "Older age"


def test_a_column_that_is_part_of_the_outcome_is_left_out(tmp_path):
    net = small()
    head, rows = cases(net, 1500)
    for r in rows:
        if r[1] == "yes":
            r[4] = "yes"
    p = A.people(net, A.read(write(tmp_path / "d.csv", head, rows)))
    assert "age" not in A.test(net, p, "ill").factors and A.test(net, p, "ill", allowed=["age"]).factors == ["age"]


def test_problems_are_said_in_words(tmp_path):
    net = small()
    p = A.people(net, A.read(write(tmp_path / "e.csv", ["Older age", "Ill"], [["yes", "no"]] * 80)))
    assert "nothing to compare" in A.test(net, p, "ill").problem and A.outcomes(net, [p]) == []
    assert "no column" in A.test(net, p, "sign").problem
    p = A.people(net, A.read(write(tmp_path / "f.csv", ["Older age", "Ill"], [["yes", "no"], ["no", "yes"]])))
    assert "Only 2 people" in A.test(net, p, "ill").problem
    p = A.people(net, A.read(write(tmp_path / "g.csv", ["Older age", "Ill"], [["yes", "no"], ["no", "yes"], ["no", "no"]] * 7)))
    t = A.test(net, p, "ill")                                          # few people: ranked, but no groups to compare
    assert not t.problem and t.people == 21 and not t.compared and t.miss != t.miss and t.ranking == t.ranking
    with pytest.raises(ModelError):
        A.read(write(tmp_path / "h.csv", ["Ill"], []))
    net.add_node("new", "New", states=["yes", "no"], parents=["age"])
    net.nodes["new"].basis = "not known"
    p = A.people(net, A.read(write(tmp_path / "i.csv", ["Older age", "New"], [["yes", "no"], ["no", "yes"]] * 50)))
    t = A.test(net, p, "new")
    assert "no number" in t.problem or not t.problem


def test_other_kinds_of_file(tmp_path):
    from dwm.io.tabular import write_xlsx
    want = [["yes", "no"], ["no", "yes"]]
    write_xlsx(str(tmp_path / "a.xlsx"), [{"name": "People", "rows": [["Older age", "Ill"], *want]}])
    (tmp_path / "b.csv").write_bytes("\ufeffOlder age;Ill\r\nyes;no\r\n\r\nno;yes\r\n".encode("utf-8"))
    (tmp_path / "c.tsv").write_text("Older age\tIll\nyes\tno\nno\tyes\n", encoding="utf-16")
    (tmp_path / "~$a.xlsx").write_bytes(b"")
    (tmp_path / "note.md").write_text("x")
    files = A.files_in(str(tmp_path))
    assert [os.path.basename(f) for f in files] == ["a.xlsx", "b.csv", "c.tsv"]
    for f in files:
        t = A.read(f)
        assert t.header == ["Older age", "Ill"] and t.n == 2
        assert [[v[c[r]] for c, v in t.columns] for r in range(2)] == want


# ------------------------------------------------------------------ the window
@pytest.fixture
def win(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    import time
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from dwm.gui import mainwindow as MW
    from dwm.gui.accuracyview import AccuracyDialog
    w = MW.MainWindow(small())
    d = AccuracyDialog(w.doc, w)
    assert d.mode.currentData() is True
    d.mode.setCurrentIndex(1)           # these are about groups; person by person is in test_patients.py
    d._mode_picked()

    def wait():
        end = time.time() + 60
        while d.job is not None and time.time() < end:
            app.processEvents()
            time.sleep(0.005)
        assert d.job is None
    d.wait = wait
    d.show()
    yield app, w, d
    d.close()
    w.doc.dirty = False
    w.close()


def test_the_window_tests_several_data_sets(win, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFileDialog
    from dwm.gui import accuracyview as V
    from dwm.io.tabular import read_xlsx
    from tests.standins import strict
    app, w, d = win
    assert not d.b_run.isEnabled() and not d.b_save.isEnabled()
    folder = tmp_path / "people"
    folder.mkdir()
    for k in range(3):
        write(folder / f"set {k}.csv", *cases(w.doc.net, 900 + 300 * k, seed=k))
    write(folder / "other.csv", ["Color"], [["red"]] * 5)
    write(folder / "zz broken.csv", [], [])
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", strict(lambda *a, **k: str(folder)))
    d.b_folder.click()
    d.wait()
    assert [t.name for t in d.kept["tables"]] == ["other", "set 0", "set 1", "set 2"] and "zz broken" in d.said.text()
    d.outcome.setCurrentIndex(d.outcome.findData("ill"))
    d.table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
    assert d.outcome.currentData() == "ill" and "2 data sets" in d.outcome.currentText()
    d.b_run.click()
    d.wait()
    assert [os.path.basename(p) for p in d.results] == ["set 1.csv", "set 2.csv"]
    d.table.setCurrentCell(3, 0)
    t = next(iter(list(d.results.values())[1:]))
    assert d.table.item(3, 1).text() == "1,500" and d.table.item(3, 4).text() == f"{100 * t.miss:.1f} points"
    assert d.chart.sections and sum(len(r) for _h, r in d.chart.sections) == len(t.compared) and "off by" in d.reading.text()
    assert not d.chart.render_pixmap().isNull()
    d.grab()
    out = str(tmp_path / "result.xlsx")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", strict(lambda *a, **k: (out, "")))
    d.b_save.click()
    assert [r[0] for r in read_xlsx(out, "Data sets")] == ["Data set", "set 1", "set 2"] and len(read_xlsx(out, "Groups")) == 1 + sum(
        len(x.groups) for x in d.results.values())
    # what was chosen is what is used, and closing the window during a test is fine
    d.factors = ["age"]
    d.b_run.click()
    d.wait()
    assert all(x.factors == ["age"] for x in d.results.values())
    k = V.KnownDialog(w.doc.net, "ill", d.active(), None, d)
    assert k.choice() is None and k.ok.isEnabled()
    k.auto.setChecked(False)
    assert not k.ok.isEnabled()
    k.list.item(0).setCheckState(Qt.CheckState.Checked)
    assert k.ok.isEnabled() and len(k.choice()) == 1
    d.b_run.click()
    d.close()
    assert d.job is None
    # the files are still there when the window is opened again
    again = V.AccuracyDialog(w.doc, w)
    assert again.table.rowCount() == 4 and again.b_run.isEnabled()
    again.table.setCurrentCell(0, 0)
    again.l_remove.click()
    assert again.table.rowCount() == 3 and (folder / "other.csv").exists()
    again.close()


def test_a_column_can_be_matched_by_hand(win, tmp_path):
    from dwm.gui import accuracyview as V
    app, w, d = win
    head, rows = cases(w.doc.net, 400)
    head[4] = "Sick"
    d.load([write(tmp_path / "x.csv", head, rows)])
    d.wait()
    assert d.outcome.findData("ill") < 0
    t = d.kept["tables"][0]
    c = V.ColumnsDialog(w.doc.net, t, d._mapping(t), d)
    b = c.boxes[4]
    b.setCurrentIndex(b.findText("Ill"))
    assert c.changed() == {"sick": ("ill", None)}
    d.kept["names"].update(c.changed())
    d._match()
    assert d.outcome.findData("ill") >= 0
    d.outcome.setCurrentIndex(d.outcome.findData("ill"))
    d.b_run.click()
    d.wait()
    assert d.results[t.path].people == 400


def test_only_some_of_the_people(win, tmp_path):
    app, w, d = win
    head, rows = cases(w.doc.net, 1200)
    head = head + ["Type 1 diabetes", "Type 2 diabetes"]
    rows = [r + ["yes" if k % 10 == 0 else "no", "yes" if k % 3 == 0 else "no"] for k, r in enumerate(rows)]
    a = write(tmp_path / "with.csv", head, rows)
    b = write(tmp_path / "without.csv", head[:6], [r[:6] for r in rows])
    t = A.read(a)
    assert A.meant_for("People who have diabetes: Stroke", [t]) == ("Type 2 diabetes", "yes") and A.meant_for("Stroke", [t]) is None
    assert A.meant_for("People with asthma: Stroke", [t]) is None
    assert ("Older age", "no") in A.choices([t]) and not any(h == "Person" for h, _v in A.choices([t]))
    w.doc.net.name = "People who have diabetes: Ill"
    d.load([a, b])
    d.wait()
    assert d.who.currentText() == "Type 2 diabetes: yes"
    d.outcome.setCurrentIndex(d.outcome.findData("ill"))
    d.b_run.click()
    d.wait()
    assert list(d.results) == [a] and d.results[a].people == 400
    assert d.results[a].cases == sum(r[4] == "yes" for r in rows if r[7] == "yes")
    assert "nobody" in d.table.item(1, 2).text()
    d.who.setCurrentIndex(0)
    d.who.activated.emit(0)
    d.b_run.click()
    d.wait()
    assert [r.people for r in d.results.values()] == [1200, 1200]


def test_exact_numbers_go_into_the_ranges_of_a_node():
    from dwm.core import accuracy as A
    from dwm.core.model import Network
    n = Network("ages")
    n.add_node("a", "Age group", states=["18 to 24", "25-34", "35 or older"])
    n.set_table("a", [0.2, 0.3, 0.5])
    n.add_node("s", "Smoking", states=["yes", "no"])
    n.set_table("s", [0.2, 0.8])
    assert A.spans(n.nodes["a"]) == [(18, 25), (25, 35), (35, float("inf"))] and A.spans(n.nodes["s"]) is None
    codes = np.arange(6)

    def table(header, columns):
        return A.Table("/x", "x", header, 6, [(codes, list(v)) for v in columns])
    ages, coarse = ["18", "24.9", "25", "34.0", "80", ""], ["18 to 34"] * 4 + ["35 or older", ""]
    smokes = ["yes", "no"] * 3
    p = A.people(n, table(["Age", "Smoking"], [ages, smokes]))
    assert p.data["a"].tolist() == [0, 0, 1, 1, 2, -1] and p.matched["Age"] == "a"
    for order in (("Age", "Age group"), ("Age group", "Age")):          # coarser groups than the network's give way
        p = A.people(n, table([*order], [ages if h == "Age" else coarse for h in order]))
        assert p.data["a"].tolist() == [0, 0, 1, 1, 2, -1] and p.matched == {"Age": "a"} and not p.unread
    fine = ["18 to 24"] * 3 + ["35 or older"] * 3                         # and fitting ones stay
    p = A.people(n, table(["Age", "Age group"], [ages, fine]))
    assert p.data["a"].tolist() == [0, 0, 0, 2, 2, 2] and p.matched == {"Age group": "a"}
    n.nodes["a"].states[1].name = "20 to 34"                              # ranges that overlap are no ranges
    assert A.spans(n.nodes["a"]) is None
