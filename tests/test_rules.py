"""Numbers that change with the situation (core/rules.py). All numbers here are made up."""
import copy
import itertools
import json
import os

import numpy as np
import pytest

from dwm import io as IO
from dwm.core import analysis as A
from dwm.core import definitions as D
from dwm.core import flow as F
from dwm.core import linknumbers as K
from dwm.core import overlap as O
from dwm.core import rules as R
from dwm.core import timesteps as TS
from dwm.core.merge import extract_network, merge_network
from dwm.core.model import ModelError, Network, Source
from util import brute_joint, random_net


def odds(p):
    return p / (1 - p)


def back(o):
    return o / (1 + o)


def streets(scale="odds", base=0.1):
    """rain and works -> jam"""
    net = Network("made up")
    for i, p in (("rain", 0.3), ("works", 0.2)):
        net.add_node(i, i.title())
        net.set_table(i, [p, 1 - p])
    net.add_node("jam", "Jam")
    for i, v in (("rain", 2.0), ("works", 3.0)):
        net.add_arc(i, "jam")
        K.set_ratio(net, i, "jam", {"yes": (v, v / 1.5, v * 1.5)}, scale, base)
    return net


def jam(net, rain, works):
    ev = {k: {"kind": "hard", "state": v} for k, v in (("rain", rain), ("works", works)) if v}
    return float(net.engine().infer(ev, targets={"jam"})["jam"][0])


def put(net, kind, value=None, lo=None, hi=None, on="yes", parent="rain", other="works", **more):
    r = R.make(net, kind, parent, "jam", {other: [on]}, value, lo, hi, **more)
    R.add(net, "jam", r)
    return r


COMBOS = [("yes", "yes"), ("yes", "no"), ("no", "yes"), ("no", "no")]


@pytest.mark.parametrize("kind,value,want", [       # the odds ratio against neither, for the four combinations
    (R.ONLY, None, (6, 1, 3, 1)), (R.INSTEAD, 5.0, (15, 2, 3, 1)), (R.TOGETHER, 4.0, (4, 2, 3, 1)),
    (R.EITHER, 2.5, (2.5, 2.5, 2.5, 1)), (R.TIMES, 0.5, (3, 2, 3, 1))])
def test_each_kind_by_hand(kind, value, want):
    net = streets()
    assert [jam(net, *c) for c in COMBOS] == pytest.approx([back(x / 9) for x in (6, 2, 3, 1)], abs=1e-13)
    put(net, kind, value)
    assert [jam(net, *c) for c in COMBOS] == pytest.approx([back(x / 9) for x in want], abs=1e-13)
    # with works not known, the two groups are mixed as they occur
    assert jam(net, "yes", None) == pytest.approx(0.2 * back(want[0] / 9) + 0.8 * back(want[1] / 9), abs=1e-13)
    R.remove(net, "jam", 0)
    assert "rules" not in net.nodes["jam"].effects
    assert [jam(net, *c) for c in COMBOS] == pytest.approx([back(x / 9) for x in (6, 2, 3, 1)], abs=1e-13)


def test_no_x_but_smoker_style_condition():
    """The case it was made for: the number was measured only where the other thing is there."""
    net = streets()
    put(net, R.ONLY)
    assert [jam(net, "yes", "no"), jam(net, "no", "no")] == pytest.approx([0.1, 0.1], abs=1e-15)
    assert jam(net, "yes", "yes") > jam(net, "no", "yes")


@pytest.mark.parametrize("own", [False, True])
def test_relative_risks(own):
    net = streets("risk", 0.05)
    if own:
        O.own_chance(net, "jam")
    put(net, R.TOGETHER, 4.0)
    assert [jam(net, *c) for c in COMBOS] == pytest.approx([0.2, 0.1, 0.15, 0.05], abs=1e-13)
    net = streets("risk", 0.05)
    if own:
        O.own_chance(net, "jam")
    put(net, R.INSTEAD, 4.0)
    both = 1 - 0.95 * (0.8 / 0.95) * (0.85 / 0.95) if own else 0.6
    assert jam(net, "yes", "yes") == pytest.approx(both, abs=1e-13)
    with pytest.raises(ModelError):
        put(net, R.TOGETHER, 40.0)
    assert len(net.nodes["jam"].effects["rules"]) == 1


def test_the_closest_rule_wins():
    net = streets()
    net.add_node("snow", "Snow")
    net.set_table("snow", [0.1, 0.9])
    net.add_arc("snow", "jam")
    K.set_ratio(net, "snow", "jam", {"yes": (1.5, None, None)}, "odds")
    put(net, R.INSTEAD, 5.0)
    R.add(net, "jam", R.make(net, R.INSTEAD, "rain", "jam", {"works": ["yes"], "snow": ["yes"]}, 7.0))
    R.add(net, "jam", R.make(net, R.EITHER, "rain", "jam", {"snow": ["yes"]}, 9.0))
    n = net.nodes["jam"]

    def ratio(r, w, s):
        return odds(float(D.cond_dist(net, n, np.array([[r, w, s]]))[0][0])) * 9
    assert ratio(0, 0, 0) == pytest.approx(7 * 3 * 1.5)
    assert ratio(0, 0, 1) == pytest.approx(5 * 3)
    assert ratio(0, 1, 0) == pytest.approx(9)           # one for either stands in for both, not twice
    assert ratio(0, 1, 1) == pytest.approx(9)
    assert ratio(1, 0, 0) == pytest.approx(9 * 3)
    assert ratio(1, 1, 1) == pytest.approx(1)


def slow(net, n, row):
    """The same calculation, one row at a time and written differently: the definition in words."""
    d = n.effects
    st = {p: net.nodes[p].states[i].name for p, i in zip(n.parents, row)}
    own = {}
    for p in n.parents:
        f = d["factors"].get(p, {}).get(st[p])
        own[p] = np.array(f["v"] if f else [1.0] * (n.n - 1), dtype=float)
    rules = [(i, r) for i, r in enumerate(d.get("rules", []))]
    rules.sort(key=lambda x: (-(len(x[1]["when"]) if not x[1].get("any") else 1 / (1 + len(x[1]["when"]))), x[0]))
    holds = [r for _i, r in rules if (any if r.get("any") else all)(st[p] in s for p, s in r["when"].items())]
    gone, total = set(), np.ones(n.n - 1)
    for r in holds:
        if not r.get("times") and not gone & set(r["of"]):
            gone |= set(r["of"])
            total *= r["v"]
    for r in holds:
        if r.get("times") and r["of"][0] not in gone:
            total *= r["v"]
    for p in n.parents:
        if p not in gone:
            total *= own[p]
    b = np.array(d["baseline"]) / sum(d["baseline"])
    w = b[:-1] * total
    if d["scale"] == "risk":
        return np.append(w / max(1.0, w.sum()), max(0.0, 1 - w.sum()))
    return np.append(w, b[-1]) / (w.sum() + b[-1])


def add_random_rules(rng, net):
    k = 0
    for n in net.nodes.values():
        if n.def_type != "effects" or len(n.parents) < 2:
            continue
        for _ in range(int(rng.integers(1, 5))):
            ps = [str(p) for p in rng.choice(n.parents, size=int(rng.integers(2, len(n.parents) + 1)), replace=False)]
            mode = rng.integers(0, 4)
            when = {p: [str(s) for s in rng.choice(net.nodes[p].state_names[:-1], size=int(rng.integers(1, net.nodes[p].n)), replace=False)]
                    for p in ps}
            if mode == 0:
                q = ps[-1]
                when[q] = [str(rng.choice(net.nodes[q].state_names))]
            r = {"when": when, "of": ps[:1] if mode in (0, 3) else ps, "v": np.exp(rng.normal(0, 1, n.n - 1)).tolist()}
            if mode == 2:
                r["any"] = True
            if mode == 3:
                r["times"] = True
            assert D.rule_problem(net, n, r) == ""
            n.effects.setdefault("rules", []).append(r)
            k += 1
        n.invalidate()
    net.touch_structure()
    return k


def test_random_networks_against_the_slow_way_and_the_whole_joint():
    rng = np.random.default_rng(5)
    seen = 0
    for _ in range(60):
        net = random_net(rng, 7, 4, 3, 0.0, 0.8)
        seen += add_random_rules(rng, net)
        for n in net.nodes.values():
            if n.def_type == "effects":
                cfg = D.all_configs(net.parent_cards(n))
                got = D.cond_dist(net, n, cfg)
                assert np.allclose(got, [slow(net, n, r) for r in cfg], atol=1e-12)
        ids, J = brute_joint(net)
        ev = str(rng.choice(ids))
        s = int(rng.integers(net.nodes[ev].n))
        cut = np.take(J, s, axis=ids.index(ev))
        if cut.sum() <= 1e-12:
            continue
        ans = net.engine().infer({ev: {"kind": "hard", "state": net.nodes[ev].states[s].name}})
        rest = [i for i in ids if i != ev]
        for i in rest:
            m = cut.sum(axis=tuple(a for a, x in enumerate(rest) if x != i)) / cut.sum()
            assert np.allclose(ans[i], m, atol=1e-10)
        again = Network.from_dict(json.loads(json.dumps(net.to_dict(), default=str)))
        for i in ids:
            assert np.array_equal(D.full_cpt(net, net.nodes[i]), D.full_cpt(again, again.nodes[i]))
    assert seen > 100


# ------------------------------------------------------------------ what is refused

def test_what_cannot_be_used_is_refused_and_changes_nothing():
    net = streets()
    before = json.dumps(net.to_dict(), default=str)
    for f in (lambda: R.make(net, R.INSTEAD, "rain", "jam", {}, 2.0), lambda: R.make(net, R.INSTEAD, "rain", "jam", {"rain": ["yes"]}, 2.0),
              lambda: R.make(net, R.INSTEAD, "rain", "jam", {"works": ["maybe"]}, 2.0), lambda: R.make(net, R.INSTEAD, "rain", "jam", {"works": ["yes"]}),
              lambda: R.make(net, R.INSTEAD, "rain", "jam", {"works": ["yes", "no"]}, 2.0), lambda: R.make(net, R.INSTEAD, "rain", "jam", {"works": ["yes"]}, -1.0),
              lambda: R.make(net, "sometimes", "rain", "jam", {"works": ["yes"]}, 2.0),
              lambda: put(net, R.EITHER, 2.0, on="no")):       # it would hold when no cause is present
        with pytest.raises(ModelError):
            f()
    assert json.dumps(net.to_dict(), default=str) == before
    put(net, R.INSTEAD, 5.0)
    with pytest.raises(ModelError, match="already"):
        put(net, R.INSTEAD, 6.0)
    # a circle cannot be drawn
    net.add_node("late", "Late")
    net.add_arc("jam", "late")
    before = json.dumps(net.to_dict(), default=str)
    with pytest.raises(ModelError):
        R.add(net, "jam", {"when": {"rain": ["yes"], "late": ["yes"]}, "of": ["rain"], "v": [2.0]})
    assert json.dumps(net.to_dict(), default=str) == before


def test_a_broken_rule_in_a_file_is_ignored_and_said():
    net = streets()
    want = [jam(net, *c) for c in COMBOS]
    for r in ({"when": {"gone": ["yes"], "rain": ["yes"]}, "of": ["rain"], "v": [2.0]}, {"when": {"works": ["yes"]}, "of": ["rain"], "v": [2.0]},
              {"when": {"rain": ["huh"]}, "of": ["rain"], "v": [2.0]}, {"when": {"rain": ["yes"], "works": ["yes"]}, "of": ["rain"], "v": ["x"]},
              {"when": {"rain": "yes", "works": "yes"}, "of": "rain"}):
        d = net.to_dict()
        next(n for n in d["nodes"] if n["id"] == "jam")["effects"]["rules"] = [r, "nonsense"]
        bad = Network.from_dict(d)
        assert [jam(bad, *c) for c in COMBOS] == want
        assert any("not used" in t for t in D.cautions(bad, bad.nodes["jam"]))
    d = net.to_dict()           # the short way of writing one
    next(n for n in d["nodes"] if n["id"] == "jam")["effects"]["rules"] = [{"when": {"rain": "yes", "works": "yes"}, "of": "rain", "v": 5}]
    good = Network.from_dict(d)
    assert jam(good, "yes", "yes") == pytest.approx(back(15 / 9)) and not D.cautions(good, good.nodes["jam"])


def test_it_draws_the_arrow_it_needs():
    net = streets()
    net.add_node("winter", "Winter")
    net.set_table("winter", [0.25, 0.75])
    before = jam(net, "yes", "no")
    said = R.add(net, "jam", R.make(net, R.INSTEAD, "rain", "jam", {"winter": ["yes"]}, 5.0))
    assert "Winter → Jam" in said[0] and net.arcs[("winter", "jam")].used
    assert F.matters(net, "jam", "winter") is True
    assert jam(net, "yes", "no") == pytest.approx(0.75 * before + 0.25 * back(5 / 9))
    assert jam(net, "no", "no") == pytest.approx(0.1)


# ------------------------------------------------------------------ edits elsewhere

def test_rules_follow_names_states_and_arrows():
    net = streets()
    put(net, R.INSTEAD, 5.0, 4.0, 6.0)
    want = [jam(net, *c) for c in COMBOS]
    net.rename_node("works", "digging")
    net.rename_state("digging", 0, "on")
    r = net.nodes["jam"].effects["rules"][0]
    assert r["when"] == {"rain": ["yes"], "digging": ["on"]}
    assert D.full_cpt(net, net.nodes["jam"])[..., 0].ravel() == pytest.approx(want)
    twin = net.copy()
    twin.remove_arc("digging", "jam")
    assert "rules" not in twin.nodes["jam"].effects
    twin = net.copy()
    twin.remove_node("rain")
    assert "rules" not in twin.nodes["jam"].effects
    m = Network("other")
    m.add_node("rain", "Something else")
    merge_network(m, net)
    k = next(n for n in m.nodes.values() if n.name == "Jam")
    assert not D.cautions(m, k) and len(D.rules_of(k)) == 1
    part = extract_network(net, ["rain", "jam"])
    assert not D.cautions(part, part.nodes["jam"])


def test_states_of_parents_and_child():
    net = streets()
    net.add_node("kind", "Kind", states=("a", "b", "c"))
    net.set_table("kind", [0.2, 0.3, 0.5])
    net.add_arc("kind", "jam")
    K.set_ratio(net, "rain", "jam", {"yes": (2.0, None, None)}, "odds")
    net.nodes["jam"].effects["factors"]["kind"] = {"a": {"v": [1.5]}, "b": {"v": [1.2]}}
    R.add(net, "jam", {"when": {"rain": ["yes"], "kind": ["a", "b"]}, "of": ["rain"], "v": [5.0]})
    R.add(net, "jam", {"when": {"kind": ["a"], "works": ["yes"]}, "of": ["kind", "works"], "v": [8.0], "lo": [6.0], "hi": [9.0]})
    before = D.full_cpt(net, net.nodes["jam"]).copy()
    a = net.copy()
    a.remove_state("kind", 0)
    assert D.full_cpt(a, a.nodes["jam"]) == pytest.approx(before[:, :, 1:], abs=1e-13)
    assert len(D.rules_of(a.nodes["jam"])) == 1
    a = net.copy()              # the state the others are compared with goes: everything else stays as it was
    a.remove_state("kind", 2)
    after = D.full_cpt(a, a.nodes["jam"])
    assert after[1, 1] == pytest.approx(before[1, 1, :2], abs=1e-13)
    assert after[1, 0, 0] == pytest.approx(before[1, 0, 0], abs=1e-13)
    a = net.copy()              # the child's states the other way round
    a.move_state("jam", 0, 1)
    assert D.full_cpt(a, a.nodes["jam"])[..., ::-1] == pytest.approx(before, abs=1e-13)


def test_a_child_that_lists_no_first():
    net = Network("turned")
    for i in "ab":
        net.add_node(i, i.upper())
        net.set_table(i, [0.4, 0.6])
    net.add_node("c", "C", states=("no", "yes"))
    for i in "ab":
        net.add_arc(i, "c")
        K.set_ratio(net, i, "c", {"yes": (2.0, None, None)}, "odds", 0.1)
    R.add(net, "c", R.make(net, R.TOGETHER, "a", "c", {"b": ["yes"]}, 6.0, 5.0, 8.0))
    n = net.nodes["c"]
    assert D.full_cpt(net, n)[0, 0, 1] == pytest.approx(back(6 / 9))
    assert R.ratios(net, n, D.rules_of(n)[0])[0] == pytest.approx((6.0, 5.0, 8.0))
    assert "OR 6" in R.words(net, n, D.rules_of(n)[0])


# ------------------------------------------------------------------ which one is at work

def test_at_work():
    net = streets()
    assert R.at_work(net, "rain", "jam", {}) == ("own", [])
    put(net, R.ONLY)
    put(net, R.TIMES, 1.5)
    f = lambda **k: R.at_work(net, "rain", "jam", k)       # noqa: E731
    assert f() == ("open", []) and f(works="no") == ("rule", [0]) and f(works="yes") == ("rule", [1])
    assert f(works="no", rain="no") == ("rule", [0])
    assert R.at_work(net, "works", "jam", {}) == ("own", [])
    net = streets()
    put(net, R.EITHER, 2.5)
    assert R.at_work(net, "rain", "jam", {}) == R.at_work(net, "works", "jam", {}) == ("rule", [0])
    net.evidence = {"rain": {"kind": "hard", "state": "yes"}}
    assert R.known_states(net) == {"rain": "yes"}
    net.nodes["works"].basis = "not known"
    assert R.known_states(net) == {"rain": "yes", "works": "no"}


def test_words():
    net = streets()
    n = net.nodes["jam"]
    say = lambda *a, **k: R.words(net, n, R.make(net, a[0], "rain", "jam", {"works": [k.get("on", "yes")]}, *a[1:]), k.get("parent", ""))  # noqa: E731
    assert say(R.ONLY, parent="rain") == "No effect when Works is no"
    assert say(R.INSTEAD, 1.2, on="no", parent="rain") == "OR 1.2 when Works is no"
    assert say(R.INSTEAD, 1.2) == "Rain: OR 1.2 when Works is yes"
    assert say(R.TOGETHER, 3.4) == "OR 3.4 for Rain and Works together"
    assert say(R.EITHER, 3.4) == "OR 3.4 for Rain and/or Works"
    assert say(R.TIMES, 1.4, parent="rain") == "× 1.4 when Works is yes"


# ------------------------------------------------------------------ files and the other tools

def test_workbook_round_trip(tmp_path):
    rng = np.random.default_rng(11)
    for i in range(12):
        net = random_net(rng, 6, 4, 3, 0.0, 0.9)
        add_random_rules(rng, net)
        p = os.path.join(tmp_path, f"n{i}.xlsx")
        IO.save(net, p)
        again = IO.load(p)
        for nid, n in net.nodes.items():
            assert D.full_cpt(again, again.nodes[nid]) == pytest.approx(D.full_cpt(net, n), abs=1e-9), (i, nid)
            assert len(D.rules_of(again.nodes[nid])) == len(D.rules_of(n))
    net = streets()
    s = Source(citation="Made up", measure="OR", value="5")
    net.arcs[("rain", "jam")].sources.append(s)
    put(net, R.INSTEAD, 5.0, 4.0, 6.0, source=s.uid, note="only in the north")
    put(net, R.ONLY)
    p = os.path.join(tmp_path, "s.xlsx")
    IO.save(net, p)
    again = IO.load(p)
    assert again.nodes["jam"].effects["rules"] == net.nodes["jam"].effects["rules"]
    assert R.source_of(again, "jam", again.nodes["jam"].effects["rules"][0]).citation == "Made up"


def test_a_workbook_typed_by_hand(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Nodes"
    for r in (["Node", "States"], ["Rain, heavy", "yes; no"], ["Works", "yes; no"], ["Season", "winter; spring; summer"], ["Jam", "yes; no"]):
        ws.append(r)
    ws = wb.create_sheet("Connections")
    for r in (["From", "To", "Used in calculation"], ["Rain, heavy", "Jam", "yes"], ["Works", "Jam", "yes"], ["Season", "Jam", "yes"]):
        ws.append(r)
    ws = wb.create_sheet("Model numbers")
    for r in (["Node", "What", "Parent", "Parent level", "Value", "95% low", "95% high", "Only when"],
              ["Jam", "baseline chance", "", "", "10%", "", "", ""],
              ["Jam", "odds ratio", "Rain, heavy", "yes", 2, "", "", ""], ["Jam", "OR", "Works", "yes", 3, "", "", ""],
              ["Jam", "odds ratio", "Rain, heavy", "yes", 1, "", "", "Works = no"],
              ["Jam", "odds ratio, times", "Works", "", 1.5, 1.2, 1.9, "Season is winter or spring"],
              ["Jam", "OR, together", "", "", 9, "", "", "Rain, heavy = yes; Works = yes; Season = winter"],
              ["Jam", "odds ratio", "Rain, heavy", "yes", 4, "", "", "Moon = full"],
              ["Jam", "odds ratio, sideways", "Rain, heavy", "yes", 4, "", "", "Works = no"]):
        ws.append(r)
    p = os.path.join(tmp_path, "hand.xlsx")
    wb.save(p)
    net = IO.load(p)
    n = net.nodes["jam"] if "jam" in net.nodes else next(x for x in net.nodes.values() if x.name == "Jam")
    at = {net.nodes[q].name: i for i, q in enumerate(n.parents)}

    def ratio(r, w, s):
        row = [0] * 3
        row[at["Rain, heavy"]], row[at["Works"]], row[at["Season"]] = r, w, s
        return odds(float(D.cond_dist(net, n, np.array([row]))[0][0])) * 9
    assert ratio(0, 1, 2) == pytest.approx(1) and ratio(0, 0, 2) == pytest.approx(6) and ratio(1, 0, 0) == pytest.approx(4.5)
    assert ratio(0, 0, 0) == pytest.approx(9) and ratio(0, 0, 1) == pytest.approx(2 * 4.5)
    said = " ".join(str(x) for x in net.import_report.notes) if hasattr(net.import_report, "notes") else ""
    assert "Moon" in said and "sideways" in said


def test_intervals_sensitivity_and_copies():
    net = streets()
    put(net, R.INSTEAD, 5.0, 4.0, 6.0)
    put(net, R.ONLY)
    n = net.nodes["jam"]
    rng = np.random.default_rng(1)
    vals = [D.perturbed(net, n, rng).effects["rules"][0]["v"][0] for _ in range(400)]
    assert np.std(np.log(vals)) == pytest.approx(np.log(6 / 4) / 3.92, rel=0.15) and n.effects["rules"][0]["v"] == [5.0]
    rows = A._natural_params(net, n)
    mine = [r for r in rows if "Works is yes" in r[1]]
    assert len(mine) == 1 and mine[0][2:5] == (5.0, 4.0, 6.0)
    m = copy.copy(n)
    mine[0][6](m, 7.0)
    assert m.effects["rules"][0]["v"] == [7.0] and n.effects["rules"][0]["v"] == [5.0]
    assert n.has_uncertainty()
    d = TS._remap(n.to_dict(), "x", {"rain": "rain2"})
    assert d["effects"]["rules"][0]["of"] == ["rain2"] and n.effects["rules"][0]["of"] == ["rain"]


def test_the_double_counting_check_keeps_its_hands_off():
    net = streets()
    put(net, R.INSTEAD, 5.0)
    assert "change with the situation" in O._fits(net, "jam")
    before = json.dumps(net.to_dict(), default=str)
    O.check(net)
    assert json.dumps(net.to_dict(), default=str) == before
    net = streets("risk", 0.3)
    put(net, R.TOGETHER, 2.0)
    assert not [f for f in O.check(net) if f.kind == "limit"] and not D.cautions(net, net.nodes["jam"])     # 3 × 2 would pass 100%, together they do not


def test_the_shapes_papers_come_in(tmp_path):
    """A number for a group that is two things at once, one for each age band, and a combination against none of it, while
    the other causes still count on top; also after the workbook."""
    net = streets()
    net.add_node("band", "Band", states=("young", "middle", "old", "oldest"))
    net.set_table("band", [0.4, 0.3, 0.2, 0.1])
    net.add_node("side", "Side", states=("left", "right"))
    net.set_table("side", [0.5, 0.5])
    for p in ("band", "side"):
        net.add_arc(p, "jam")
    e = net.nodes["jam"].effects
    e["ref"]["band"] = "young"
    e["factors"]["band"] = {"middle": {"v": [1.5]}, "old": {"v": [2.0]}, "oldest": {"v": [4.0]}}
    bands = {"young": 3.02, "middle": 2.23, "old": 2.19, "oldest": 1.43}
    for b, v in bands.items():
        R.add(net, "jam", R.make(net, R.INSTEAD, "rain", "jam", {"band": [b]}, v, note="as printed"))
    R.add(net, "jam", R.make(net, R.INSTEAD, "rain", "jam", {"band": ["old"], "side": ["left"]}, 1.25, 1.1, 1.4))
    R.add(net, "jam", R.make(net, R.TOGETHER, "rain", "jam", {"works": ["yes"], "side": ["right"], "band": ["oldest"]}, 9.0))
    path = os.path.join(tmp_path, "s.xlsx")
    IO.save(net, path)
    for m in (net, IO.load(path)):
        n = m.nodes["jam"]
        t = D.full_cpt(m, n)[..., 0]
        at = {p: i for i, p in enumerate(n.parents)}

        def ratio(**k):
            row = [0] * 4
            for p, s in k.items():
                row[at[p]] = m.nodes[p].state_index(s)
            return odds(t[tuple(row)]) * 9
        own = {"young": 1, "middle": 1.5, "old": 2, "oldest": 4}
        for b, v in bands.items():
            assert ratio(rain="yes", works="no", band=b, side="right") == pytest.approx(v * own[b])
            assert ratio(rain="no", works="no", band=b, side="right") == pytest.approx(own[b])
        assert ratio(rain="yes", works="yes", band="old", side="left") == pytest.approx(1.25 * 2 * 3)      # works still counts on top
        assert ratio(rain="yes", works="yes", band="oldest", side="right") == pytest.approx(9)
