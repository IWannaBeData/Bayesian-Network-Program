"""A node with very many causes: exact through waves (core/waves.py), and the rest of the app with 100 causes and more."""
import math
import random
import time

import numpy as np
import pytest

from dwm.core import analysis as A
from dwm.core import definitions as D
from dwm.core import engine as E
from dwm.core import flow
from dwm.core import onepaper as OP
from dwm.core import overlap as O
from dwm.core import waves as W
from dwm.core.model import ModelError, Network
from dwm.core.sampling import InconsistentEvidence


@pytest.fixture
def always(monkeypatch):
    """Every node that can be taken apart is, however small its table."""
    monkeypatch.setattr(E, "_pays", lambda table, small: True)


def many(causes, seed=1, links=0, share=0.002, strong=0.25, **effects):
    """One outcome with many causes, some of which are linked. -> (network, outcome, [causes])"""
    rng, net = random.Random(seed), Network("many")
    ids = []
    for j in range(causes):
        n = net.add_node(f"x{j}", f"Cause {j}")
        x = rng.uniform(0.02, 0.5)
        n.table = np.array([x, 1 - x])
        ids.append(n.id)
    for a, b in [sorted(rng.sample(range(causes), 2)) for _ in range(links)]:
        n = net.nodes[ids[b]]
        if len(n.parents) < 3 and ids[a] not in n.parents:
            first = not n.parents
            net.add_arc(ids[a], n.id)
            if first:
                net.set_def_type(n.id, "effects")
                n.effects = {"scale": "odds", "baseline": [0.1, 0.9], "ref": {}, "factors": {}}
            n.effects["factors"][ids[a]] = {"yes": {"v": [math.exp(rng.gauss(0.6, 0.4))]}}
    y = net.add_node("y", "Outcome")
    net.add_arc(ids[0], "y")
    net.set_def_type("y", "effects")
    for p in ids[1:]:
        net.add_arc(p, "y")
    y.effects = {"scale": "odds", "baseline": [share, 1 - share], "ref": {},
                 "factors": {p: {"yes": {"v": [math.exp(rng.gauss(strong, 0.35))]}} for p in ids}, **effects}
    for n in net.nodes.values():
        net.touch_params(n)
    return net, y, ids


def table_of(net, limit=4e8):
    """The junction tree with whole tables."""
    return E.Compiled(net, net.topological_order(), limit)


def answers(tree, ev=None):
    """({node: its chances}, ln of the chance of what was found)"""
    like, over = tree.evidence_inputs(ev or {})
    psi, lz = tree.propagate(like, over)
    return {i: tree.var_marginal(psi, tree.var_of[i]) for i in tree.ids}, lz


def gap(a, b) -> float:
    return max(float(np.abs(np.asarray(a[i]) - np.asarray(b[i])).max()) for i in a)


# ------------------------------------------------------------------ the same answers as with whole tables

def any_network(rng) -> Network:
    """3 to 10 nodes with two or three states; most of them worked out from ratios, some with rules, ratios of 0 or own chances."""
    net, ids = Network("any"), []
    for j in range(rng.randint(3, 10)):
        n = net.add_node(f"n{j}", f"N{j}", states=["a", "b", "c"][:rng.choice([2, 2, 2, 3])])
        ids.append(n.id)
        ps = rng.sample(ids[:-1], min(len(ids) - 1, rng.choice([0, 1, 2, 3, 4, 6])))
        for p in ps:
            net.add_arc(p, n.id)
        if not ps or n.n != 2 or rng.random() < 0.25:
            shape = [net.nodes[p].n for p in n.parents]
            n.table = np.random.default_rng(rng.randrange(10 ** 9)).dirichlet(np.ones(n.n), size=shape or None).reshape(shape + [n.n])
            net.touch_params(n)
            continue
        net.set_def_type(n.id, "effects")
        scale = rng.choice(["odds", "odds", "risk"])
        b = rng.choice([1e-9, 1e-4, 0.01, 0.1, 0.5, 0.9, 1 - 1e-7]) if scale == "odds" else rng.uniform(0.0001, 0.05)
        e = n.effects = {"scale": scale, "baseline": [b, D.leftover(b)], "ref": {}, "factors": {}}
        if scale == "risk" and rng.random() < 0.6:
            e["combine"] = "own"
        other = {}                                          # {parent: its states that are not the one it is compared with}
        for p in ps:
            names = [s.name for s in net.nodes[p].states]
            e["ref"][p] = rng.choice(names)
            other[p] = [s for s in names if s != e["ref"][p]]
            e["factors"][p] = {s: {"v": [0.0 if rng.random() < 0.04 else math.exp(rng.gauss(0, 1.3))]} for s in other[p] if rng.random() < 0.95}
        for _ in range(rng.choice([0, 0, 1, 2, 3]) if len(ps) > 1 else 0):
            of = rng.sample(ps, rng.randint(1, 2))
            when = {p: [rng.choice([s.name for s in net.nodes[p].states])] for p in rng.sample(ps, rng.randint(1, min(3, len(ps))))}
            when.update({p: [rng.choice(other[p])] for p in of})
            rule = {"when": when, "of": of, "v": [math.exp(rng.gauss(0, 1))]}
            rule.update({k: True for k, often in (("times", 0.3), ("any", 0.2)) if rng.random() < often})
            e.setdefault("rules", []).append(rule)
        net.touch_params(n)
    return net


def any_findings(rng, net) -> dict:
    out = {}
    for i in rng.sample(list(net.nodes), rng.randint(0, min(4, len(net.nodes)))):
        n, kind = net.nodes[i], rng.choice(["hard", "hard", "soft", "do"])
        out[i] = {"kind": "soft", "likelihood": [rng.random() for _ in range(n.n)]} if kind == "soft" else {"kind": kind, "state": rng.choice(n.states).name}
    return out


@pytest.mark.parametrize("part", range(4))
def test_random_networks_have_the_same_answers_as_with_whole_tables(always, part):
    forms, checked, unsure = set(), 0, 0
    for seed in range(100 * part, 100 * part + 100):
        rng = random.Random(seed)
        net = any_network(rng)
        plain, tree = table_of(net), E.Compiled(net, net.topological_order(), 1e7, waves={})
        forms |= {s.form for s in tree.waves.values()}
        for ev in [{}] + [any_findings(rng, net) for _ in range(3)]:
            try:
                want, lz = answers(plain, ev)
            except InconsistentEvidence:
                with pytest.raises((InconsistentEvidence, E.Unsure)):
                    answers(tree, ev)
                continue
            try:
                got, lz2 = answers(tree, ev)
            except E.Unsure:                                # only what is all but impossible
                assert lz < math.log(1e-8), (seed, ev)
                unsure += 1
                continue
            off = 1e-13 / min(1.0, math.exp(lz))            # as many digits as the chance of the findings has leading zeros are lost
            assert gap(want, got) < off and abs(lz - lz2) < off, (seed, ev)
            checked += 1
    assert forms == {W.ODDS, W.TIMES, W.OWN} and checked > 250 and unsure < 10


def test_parents_together_with_the_node_are_the_same_too(always):
    net, y, ids = many(6, links=2)
    plain, tree = table_of(net), E.Compiled(net, net.topological_order(), 1e7, waves={})
    ev = {"y": {"kind": "hard", "state": "yes"}, "x1": {"kind": "hard", "state": "no"}}
    (a, _), (b, _) = (t.propagate(*t.evidence_inputs(ev)) for t in (plain, tree))
    linked = [i for i in ids if net.nodes[i].parents]
    assert tree.waves and linked and all(np.allclose(plain.family_marginal(a, i), tree.family_marginal(b, i), atol=1e-13) for i in linked if i in tree.family_info)


@pytest.mark.parametrize("effects", [{}, {"scale": "risk", "combine": "own"}, {"rules": [
    {"when": {"x0": ["yes"], "x1": ["yes"]}, "of": ["x0"], "v": [3.0]}, {"when": {"x2": ["yes"], "x3": ["yes"], "x4": ["no"]}, "of": ["x2", "x3"], "v": [1.4]}]}])
def test_sixteen_causes_are_taken_apart_by_themselves(effects):
    net, y, ids = many(16, links=5, **effects)
    r = net.engine().infer({"x0": {"kind": "hard", "state": "yes"}})
    assert r.method == "exact" and list(r._comp.waves) == ["y"] and r.total_table < 60_000
    want, _ = answers(table_of(net), {"x0": {"kind": "hard", "state": "yes"}})
    assert gap(want, r.marginals) < 1e-13


def test_a_few_causes_stay_one_table():
    net, *_ = many(12)
    r = net.engine().infer({})
    assert r.method == "exact" and not r._comp.waves


# ------------------------------------------------------------------ more causes than any table can have

def by_hand(net, y, ids, given=()) -> float:
    """The chance of the outcome when its causes have nothing to do with each other: the spread of the sum of their
    logarithms, put together cause by cause on a very fine grid. A step between two of its points goes to both."""
    step = 1e-4
    b = y.effects["baseline"][0]
    lo = sum(min(0.0, math.log(y.effects["factors"][p]["yes"]["v"][0])) for p in ids)
    hi = sum(max(0.0, math.log(y.effects["factors"][p]["yes"]["v"][0])) for p in ids)
    zero = int(-lo / step) + len(ids) + 1
    grid = np.zeros(zero + int(hi / step) + len(ids) + 2)
    grid[zero] = 1.0
    for p in ids:
        x, w = 1.0 if p in given else float(net.nodes[p].table[0]), math.log(y.effects["factors"][p]["yes"]["v"][0]) / step
        k = math.floor(w)
        grid = (1 - x) * grid + x * ((k + 1 - w) * np.roll(grid, k) + (w - k) * np.roll(grid, k + 1))
    u = math.log(b / (1 - b)) + (np.arange(len(grid)) - zero) * step
    return float((grid / (1 + np.exp(-u))).sum())


@pytest.mark.parametrize("causes", [40, 138, 400])
def test_more_causes_than_any_table_can_have(causes):
    net, y, ids = many(causes, seed=causes, share=0.0005 if causes < 400 else 1e-9, strong=0.15)
    t = time.perf_counter()
    r = net.engine().infer({})
    assert r.method == "exact" and time.perf_counter() - t < 5
    assert r["y"][0] == pytest.approx(by_hand(net, y, ids), rel=1e-6)
    found = {p: {"kind": "hard", "state": "yes"} for p in ids[:3]}
    assert net.engine().infer(found)["y"][0] == pytest.approx(by_hand(net, y, ids, ids[:3]), rel=1e-6)
    # and backwards, by the rule of Bayes
    p, share = ids[5], float(net.nodes[ids[5]].table[0])
    want = share * net.engine().infer({p: {"kind": "hard", "state": "yes"}})["y"][0] / r["y"][0]
    assert net.engine().infer({"y": {"kind": "hard", "state": "yes"}})[p][0] == pytest.approx(want, rel=1e-10)


def test_linked_causes_agree_with_many_drawn_people():
    net, y, ids = many(100, links=60, share=0.001, rules=[{"when": {"x0": ["yes"], "x1": ["yes"]}, "of": ["x0"], "v": [2.5]}])
    eng = net.engine()
    exact, drawn = eng.infer({"x3": {"kind": "hard", "state": "yes"}}), E.Result()
    eng._sample({"x3": {"kind": "hard", "state": "yes"}}, None, drawn, 40_000)
    off = [abs(exact[i][0] - drawn[i][0]) / drawn.se[i][0] for i in net.nodes if i in drawn.se and drawn.se[i][0] > 0]
    assert exact.method == "exact" and len(off) > 60 and max(off) < 5 and np.sqrt(np.mean(np.square(off))) < 1.4


def test_a_finding_takes_no_time():
    net, y, ids = many(138, links=60)
    eng = net.engine()
    eng.infer({})
    t = time.perf_counter()
    for i in range(5):
        eng.infer({ids[i]: {"kind": "hard", "state": "yes"}, ids[i + 20]: {"kind": "hard", "state": "no"}})
    assert (time.perf_counter() - t) / 5 < 0.5              # (about 0.01 here; before, 2 seconds for an estimate)


# ------------------------------------------------------------------ when the numbers change

def test_numbers_that_need_more_waves_get_them():
    net, y, ids = many(20, strong=0.1)
    eng = net.engine()
    eng.infer({})
    first = eng.compiled().waves["y"].waves
    for p in ids:
        y.effects["factors"][p]["yes"]["v"] = [40.0]
    y.effects["baseline"] = [1e-14, 1 - 1e-14]
    net.touch_params(y)
    r = eng.infer({})
    assert eng.compiled().waves["y"].waves > first and r["y"][0] == pytest.approx(by_hand(net, y, ids), rel=1e-6)
    # a small change keeps the tree
    tree = eng.compiled()
    y.effects["factors"]["x0"]["yes"]["v"] = [30.0]
    net.touch_params(y)
    assert eng.compiled() is tree and eng.infer({})["y"][0] == pytest.approx(by_hand(net, y, ids), rel=1e-6)


def test_relative_risks_above_100_percent_are_calculated_another_way():
    net, y, ids = many(18, scale="risk", share=0.001, strong=0.1)
    eng = net.engine()
    assert eng.infer({})._comp.waves["y"].form == W.TIMES
    for p in ids:
        y.effects["factors"][p]["yes"]["v"] = [4.0]                             # 0.001 x 4^18: a chance has to stop at 100%
    net.touch_params(y)
    r = eng.infer({})
    want, _ = answers(table_of(net))
    assert r.method == "exact" and not r._comp.waves and gap(want, r.marginals) < 1e-12
    y.effects["factors"] = {p: {"yes": {"v": [1.1]}} for p in ids}              # and back
    net.touch_params(y)
    assert eng.infer({})._comp.waves


def test_a_run_with_other_numbers_for_one_node():
    """The error bars: the node is replaced for one calculation only."""
    net, y, ids = many(18)
    eng, other = net.engine(), y.clone() if hasattr(y, "clone") else None
    before = eng.infer({})["y"][0]
    if other is None:
        import copy
        other = copy.copy(y)
        other.effects = copy.deepcopy(y.effects)
    other.effects["factors"] = {p: {"yes": {"v": [30.0]}} for p in ids}         # more waves than the tree has
    got = eng.infer({}, node_overrides={"y": other})["y"][0]
    y.effects, kept = other.effects, y.effects
    net.touch_params(y)
    assert got == pytest.approx(eng.infer({})["y"][0], rel=1e-12) and got > before
    y.effects = kept
    net.touch_params(y)
    assert eng.infer({})["y"][0] == pytest.approx(before, rel=1e-12)


def test_what_is_all_but_impossible_is_worked_out_with_the_whole_table():
    """Waves cancel out: when next to nothing is left, no digit is right. That is noticed."""
    net, y, ids = many(17, share=1e-15, strong=0.0)
    ev = {"y": {"kind": "hard", "state": "yes"}}
    tree = net.engine().compiled()
    with pytest.raises(E.Unsure):
        answers(tree, ev)
    r = net.engine().infer(ev)
    want, lz = answers(table_of(net), ev)
    assert r.method == "exact" and gap(want, r.marginals) < 1e-12 and r.log_pe == pytest.approx(lz, abs=1e-9)
    # with so many causes that there is no whole table it is an estimate, and says so
    net, y, ids = many(60, share=1e-15, strong=0.0)
    assert net.engine().infer(ev).method == "sampling"


def test_the_most_likely_picture():
    net, y, ids = many(17, links=4)
    assert net.engine().compiled().waves
    states, ln_p = net.engine().mpe({})[:2]
    want = table_of(net)
    for i in net.nodes:                                     # no single change makes it likelier
        for s in ("yes", "no"):
            ev = {j: {"kind": "hard", "state": s if j == i else states[j]} for j in net.nodes}
            assert answers(want, ev)[1] <= ln_p + 1e-9
    assert states["y"] == "no" and answers(want, {j: {"kind": "hard", "state": s} for j, s in states.items()})[1] == pytest.approx(ln_p)
    net, *_ = many(60)
    with pytest.raises(ModelError, match="most probable explanation"):
        net.engine().mpe({})


# ------------------------------------------------------------------ the rest of the app with 100 causes and more

@pytest.mark.parametrize("causes", [70, 150])
def test_every_arrow_makes_a_difference_and_has_a_strength(causes):
    net, y, ids = many(causes, strong=0.7)
    y.effects["factors"][ids[7]] = {"yes": {"v": [1.0]}}                        # but this one
    net.touch_params(y)
    OP.set_share(net, "y", 0.1)
    assert [p for p in ids if not D.effects_matter(net, y, p)] == [ids[7]]
    assert flow.flat_arrows(net) == [(ids[7], "y")]
    s = {p: v for (p, _c), v in A.all_influences(net).items()}
    ratio = {p: y.effects["factors"][p]["yes"]["v"][0] for p in ids}
    assert len(s) == causes and s[ids[7]] == (pytest.approx(0, abs=1e-12), 0)
    assert all(way == (1 if ratio[p] > 1 else -1) for p, (_x, way) in s.items() if p != ids[7])
    assert s[max(ratio, key=ratio.get)][0] > 0.9 * max(x for x, _way in s.values()) > 0.05


def test_an_arrow_matters_by_its_ratio_and_not_by_the_chances():
    net, y, ids = many(3)
    for share in (1e-12, 0.3, 1 - 1e-12):                   # where the outcome is certain either way, chances show nothing
        y.effects["baseline"] = [share, 1 - share]
        net.touch_params(y)
        assert all(D.effects_matter(net, y, p) for p in ids)
    y.effects["factors"] = {ids[0]: {"yes": {"v": [2.0]}}, ids[1]: {"yes": {"v": [1.0]}}, ids[2]: {}}
    y.effects["rules"] = [{"when": {ids[0]: ["yes"], ids[2]: ["yes"]}, "of": [ids[0]], "v": [3.0]}]
    net.touch_params(y)
    assert [D.effects_matter(net, y, p) for p in ids] == [True, False, True]    # the last one changes the first one's number


def test_strengths_from_drawn_people_are_about_those_from_every_row():
    net, y, ids = many(8, strong=0.8, share=0.05)
    every, drawn = A.all_influences(net, max_configs=10 ** 6), A.all_influences(net, max_configs=64)
    assert every.keys() == drawn.keys() and all(abs(every[k][0] - drawn[k][0]) < 0.12 and every[k][1] == drawn[k][1] for k in every)


def test_rows_of_a_table_can_be_only_the_first_ones():
    assert len(D.all_configs([2] * 200, 50)) == 50 and len(D.all_configs([2, 3], 50)) == 6
    assert D.all_configs([2, 3, 2]).tolist() == D.all_configs([2, 3, 2], 12).tolist()
    assert D.all_configs([2] * 70, 5).tolist() == [[0] * 67 + [(k >> 2) & 1, (k >> 1) & 1, k & 1] for k in range(5)]


def test_how_common_an_outcome_is_can_be_typed_after_its_causes():
    """How common it is in everybody is known, the chance of those without any cause follows."""
    net, y, ids = many(138, links=40, share=0.001)
    exact = net.engine().infer({})["y"][0]
    assert OP.Everybody(net).share("y")() == pytest.approx(exact, rel=1e-9)
    t = time.perf_counter()
    OP.set_share(net, "y", 0.115)
    assert time.perf_counter() - t < 5 and net.engine().infer({})["y"][0] == pytest.approx(0.115, abs=1e-6)


@pytest.mark.parametrize("scale", ["odds", "risk"])
def test_what_a_study_would_find_is_the_same_whether_the_causes_share_a_table_or_not(monkeypatch, scale):
    net, y, ids = many(16, links=9, strong=0.6, scale=scale, combine="own" if scale == "risk" else "")
    assert sum(bool(net.nodes[i].parents) for i in ids) > 3
    held = {ids[2]: {"kind": "hard", "state": "no"}}
    apart = O._Reader(net)
    got = {(p, bool(h)): apart.ratios(p, "y", h) for p in ids for h in ({}, held) if p not in h}
    assert net.engine().compiled().waves and any("given" in k for k in apart.done)
    monkeypatch.setattr(E, "TABLE", 10 ** 9)
    net.touch_structure()
    whole = O._Reader(net)
    assert not net.engine().compiled().waves
    for (p, h), r in got.items():
        assert r["yes"] == pytest.approx(whole.ratios(p, "y", held if h else {})["yes"], rel=1e-10)
        assert r["yes"] == pytest.approx(O.network_ratios(net, p, "y", held if h else {})["yes"], rel=1e-10)
