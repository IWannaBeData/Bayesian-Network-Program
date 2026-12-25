"""From a real network to the page of the Playground and back: nothing is lost, nothing is made up."""
import json
import random

import numpy as np
import pytest

from dwm.core import bring as BR
from dwm.core import definitions as D
from dwm.core import gaps as G
from dwm.core import linknumbers as K
from dwm.core import onepaper as OP
from dwm.core.logic import Logic, LogicError, norm
from dwm.core.model import Network, Source
from dwm.core.ranking import ranked
from dwm import io as IO
from dwm.io import native
from tests.util import random_net


# ------------------------------------------------------------------ made-up networks and lists of papers

def paper(name, measure="OR", value=2.0, lo=None, hi=None, **more):
    return Source(citation=f"Example entry {name} (not a real study)", measure=measure, value=str(value), ci_low="" if lo is None else str(lo),
                  ci_high="" if hi is None else str(hi), **more)


def common(n, share, used=True):
    """How common a node is, as an example paper says; without one it is not known."""
    n.basis = G.NOT_KNOWN
    if share:
        n.table = np.array([share, 1 - share])
        s = paper(f"{n.name} share", "prevalence", f"{100 * share:.6g}%", used=used)
        n.sources.append(s)
        n.basis, n.basis_from = G.REPORTED, s.uid


def list_of(rows, shares=()):
    """A file to pick from. rows: (from, to, [papers]) or (from, to, [papers], kind of link)"""
    net = Network("Example list")
    ids = {}
    for name in dict.fromkeys(t for r in rows for t in r[:2]):
        ids[name] = net.add_node(None, name).id
        common(net.nodes[ids[name]], dict(shares).get(name))
    for a, b, papers, *kind in rows:
        arc = net.add_arc(ids[a], ids[b], used=False)
        arc.sources = list(papers)
        if kind:
            arc.custom[BR.KIND] = kind[0]
    return net


def by_name(net):
    return {n.name: n for n in net.nodes.values()}


def arrow(net, a, b):
    ids = {norm(n.name): n.id for n in net.nodes.values()}
    return net.arcs.get((ids[norm(a)], ids[norm(b)]))


def chance(net, name, **given):
    """The chance of the first state, with what is given by name."""
    ids = by_name(net)
    ev = {ids[k.replace("_", " ")].id: {"kind": "hard", "state": v} for k, v in given.items()}
    n = ids[name]
    return float(net.engine().infer({**G.assumed(net, ev), **ev}, targets={n.id})[n.id][0])


def drawn(text, *trios):
    page = Logic("Example")
    page.write(text)
    for c, a, b, sure in trios:
        page.confound(page.ensure([c])[0][0], page.find(a), page.find(b), sure)
    return page


def logic_of(page):
    return ({page.names[i] for i in page.live()}, {(page.names[page.a[k]], page.names[page.b[k]]): bool(page.sure[k]) for k in page.links()},
            {(page.names[t["c"]], frozenset((page.names[t["a"]], page.names[t["b"]]))): t["sure"] for t in page.trios if t["on"]})


def same_as_page(net, page):
    """The network has the nodes of the page and exactly its arrows; suspected ones do not count."""
    whose = BR.owners(net)
    names = {i: net.nodes[i].name for i in net.nodes}
    assert {names[m] for m in set(whose.values())} == {page.names[i] for i in page.live()}
    sure, maybe = set(), set()
    for (p, c), a in net.arcs.items():
        x, y = names[whose[p]], names[whose[c]]
        if x != y:
            if a.used:
                sure.add((x, y))
            elif a.maybe:
                maybe.add(frozenset((x, y)))
    _n, links, _t = logic_of(page)
    assert sure == {k for k, s in links.items() if s}
    assert maybe == {frozenset(k) for k, s in links.items() if not s and not links.get((k[1], k[0]))}
    for i, n in net.nodes.items():
        for q in n.parents:
            assert net.arcs[(q, i)].used


def counts_add_up(rep, page):
    assert rep.arrows() == int(np.count_nonzero(page.sure[page.links()]))
    assert rep.suspected == int(np.count_nonzero(~page.sure[page.links()]))


def runs(net):
    """It can be calculated, saved and opened again."""
    for n in net.nodes.values():
        t = D.full_cpt(net, n)
        assert np.allclose(np.nan_to_num(t, nan=1.0 / n.n).sum(-1), 1, atol=1e-6), n.name
    net.engine().infer(G.assumed(net, {}), targets=set(net.nodes))
    assert Network.from_dict(json.loads(json.dumps(net.to_dict()))).to_dict() == net.to_dict()


# ------------------------------------------------------------------ a real network as a page

def test_the_page_of_a_network():
    net = Network("Example")
    for t in ("Obesity", "Type 2 diabetes", "Stress", "Pollution"):
        net.add_node(None, t)
    ids = {n.name: n.id for n in net.nodes.values()}
    net.add_arc(ids["Obesity"], ids["Type 2 diabetes"])
    net.add_arc(ids["Pollution"], ids["Type 2 diabetes"], used=False)       # for reference only
    net.add_maybe(ids["Stress"], ids["Obesity"])
    page = BR.to_page(net)
    assert logic_of(page) == ({"Obesity", "Type 2 diabetes", "Stress", "Pollution"},
                              {("Obesity", "Type 2 diabetes"): True, ("Stress", "Obesity"): False}, {})
    assert not page.can_undo() and [page.origin[i] for i in page.live()] == [(i,) for i in net.nodes]


def test_a_box_that_serves_another_is_folded_into_it():
    net = Network("Example")
    for t in ("Smoking", "Male", "Stroke (if smoking)", "Stroke"):
        net.add_node(None, t)
    s, m, h, k = net.nodes
    for a, b in ((s, h), (m, h), (h, k), (m, k)):
        net.add_arc(a, b)
    page = BR.to_page(net)
    assert logic_of(page)[:2] == ({"Smoking", "Male", "Stroke"}, {("Smoking", "Stroke"): True, ("Male", "Stroke"): True})
    out, rep = BR.fill(page, net)
    assert out.to_dict() == net.to_dict() and rep.kept == 2
    page.rename(page.find("Stroke"), "Brain attack")
    out, _rep = BR.fill(page, net)
    assert {n.name for n in out.nodes.values()} == {"Smoking", "Male", "Brain attack (if smoking)", "Brain attack"}
    page.remove([page.find("Brain attack")])
    out, rep = BR.fill(page, net)
    assert {n.name for n in out.nodes.values()} == {"Smoking", "Male"} and rep.gone == 1


# ------------------------------------------------------------------ and back

def shuffle(page, rng, k):
    """Random edits of the logic, without circles."""
    for _ in range(k):
        ids, links = page.live().tolist(), page.links().tolist()
        what = rng.randrange(9)
        try:
            if what == 0:
                page.add([f"New {rng.randrange(1000)}"])
            elif what in (1, 2) and len(ids) > 1:
                a, b = rng.sample(ids, 2)
                if not page.closes_loop(a, b):
                    page.connect([(a, b)], rng.random() < 0.75)
            elif what == 3 and len(ids) > 3:
                page.remove([rng.choice(ids)])
            elif what == 4 and links:
                page.remove(links=[rng.choice(links)])
            elif what == 5 and links:
                page.turn([rng.choice(links)])
            elif what == 6 and links:
                page.set_sure([rng.choice(links)], rng.random() < 0.5)
            elif what == 7 and ids:
                page.rename(rng.choice(ids), f"Called {rng.randrange(1000)}")
            elif what == 8 and links and len(ids) > 2:
                ln = rng.choice(links)
                a, b = int(page.a[ln]), int(page.b[ln])
                page.confound(rng.choice([i for i in ids if i not in (a, b)]), a, b, rng.random() < 0.5)
        except LogicError:
            continue
        while page.loops():
            page.remove(links=page.loop_links()[:1])


def by_origin(page):
    return {page.origin[i][0]: i for i in page.live().tolist() if page.origin[i]}


@pytest.mark.parametrize("seed", range(30))
def test_whatever_is_done_to_the_page_the_rest_keeps_its_numbers(seed):
    rng = random.Random(seed)
    net = random_net(np.random.default_rng(seed), rng.randint(3, 9), 3, 3, 0.25, 0.4)
    for i in list(net.nodes)[::2]:
        net.nodes[i].sources.append(paper(i, "prevalence", "10%"))
    for a in list(net.arcs.values())[::2]:
        a.sources.append(paper("-".join(a.key), used=True))
    was = json.dumps(net.to_dict(), sort_keys=True, default=str)
    page = BR.to_page(net)
    out, rep = BR.fill(page, net)
    assert out.to_dict() == net.to_dict() and rep.kept == len(net.arcs) and not rep.none and not rep.changed

    shuffle(page, rng, rng.randint(1, 8))
    out, rep = BR.fill(page, net)
    assert json.dumps(net.to_dict(), sort_keys=True, default=str) == was, "the network the page came from was changed"
    same_as_page(out, page)
    counts_add_up(rep, page)
    runs(out)
    slot = by_origin(page)
    new = {(rep.ids[int(page.a[k])], rep.ids[int(page.b[k])]) for k in page.links() if page.sure[k]} - set(net.arcs)
    # an odds ratio is the same in both directions: the only number an arrow keeps when it is turned around
    around = {(p, c) for p, c in new if (c, p) in net.arcs and out.nodes[p].n == out.nodes[c].n == 2 and any(BR.usable(s) for s in net.arcs[c, p].sources)}
    for i, n in net.nodes.items():
        if i not in slot:
            assert i not in out.nodes
            continue
        m = out.nodes[i]
        kept = [q for q in n.parents if q in m.parents and (q, i) not in new]
        if len(kept) == len(n.parents):                 # nothing taken from it: what it had is what it has
            old, now = D.full_cpt(net, n), D.full_cpt(out, m)
            for q in reversed(m.parents):
                if q not in n.parents and out.arcs[q, i].basis == G.NOT_KNOWN:      # an arrow without a number changes nothing yet
                    ax = m.parents.index(q)
                    first = np.take(now, [0], axis=ax)
                    assert np.allclose(now, first, atol=1e-9)
            pick = tuple(slice(None) if q in n.parents else D.absent_state(out.nodes[q]) for q in m.parents) + (slice(None),)
            now = now[pick]
            left = [q for q in m.parents if q in n.parents]
            now = np.transpose(now, [left.index(q) for q in n.parents] + [len(left)])
            assert np.allclose(old, now, atol=1e-7) or any((q, i) in around for q in m.parents), i
            assert m.basis == n.basis or set(m.parents) != set(n.parents)
    for p, c in new:
        s = next((s for s in out.arcs[p, c].sources if s.used), None)
        if out.arcs[p, c].basis != G.NOT_KNOWN:
            assert (p, c) in around and s.measure == "OR" and s.uid in {t.uid for t in net.arcs[c, p].sources}, "a number out of nowhere"
            assert [e["v"] for e in OP.effect_of(out, p, c)] == [pytest.approx(float(s.value))] or OP.differs(out, ("arc", p, c))
    for key, a in out.arcs.items():
        if key not in new and key in net.arcs and a.used and net.arcs[key].used:
            assert a.basis == net.arcs[key].basis and [s.uid for s in a.sources] == [s.uid for s in net.arcs[key].sources]
    # once more from what came out of it: nothing changes any more
    copy = Logic.from_dict(json.loads(json.dumps(page.to_dict())))
    ids = {j: rep.ids[i] for j, i in enumerate(page.live().tolist())}
    BR.linked(copy, out, ids)
    again, rep2 = BR.fill(copy, out)
    assert again.to_dict() == out.to_dict() and rep2.arrows() == rep.arrows()
    back = BR.to_page(out)
    names, links, _trios = logic_of(page)
    assert logic_of(back)[0] == names and {k for k, s in logic_of(back)[1].items() if s} == {k for k, s in links.items() if s}


def test_a_circle_has_to_go_first():
    page = drawn("Obesity > Type 2 diabetes > Inactivity > Obesity")
    with pytest.raises(LogicError, match="Obesity → Type 2 diabetes → Inactivity → Obesity|circle"):
        BR.fill(page)
    page.set_sure([page.link(page.find("Inactivity"), page.find("Obesity"))], False)
    net, rep = BR.fill(page)
    assert rep.suspected == 1 and len(net.nodes) == 3 and rep.arrows() == 2


# ------------------------------------------------------------------ the numbers of papers

LIST = [("Obesity", "Type 2 diabetes", [paper("O1", "OR", 3.0, 2.0, 4.5, study_type="cohort"), paper("O2", "RR", 2.5, 2.0, 3.1, study_type="meta-analysis")], "Direct"),
        ("Smoking", "Type 2 diabetes", [paper("S1", "HR", 1.4, 1.3, 1.5)], "Direct"),
        ("Age", "Type 2 diabetes", [paper("A1", "OR", 4.0, 3.0, 5.0)], "Direct"),
        ("Stress", "Type 2 diabetes", [paper("X1", "mean difference", 0.3)], "Unclear"),
        ("Pollution", "Type 2 diabetes", [], "Unclear"),
        ("Risk score", "Type 2 diabetes", [paper("R1", "OR", 9.0)], "Test or score")]
SHARES = {"Type 2 diabetes": 0.113, "Obesity": 0.42, "Smoking": 0.14, "Age": 0.5}


def test_the_connections_of_a_file_to_pick_from():
    offers = BR.offers(list_of(LIST, SHARES))
    assert BR.only_papers(list_of(LIST)) and not BR.only_papers(Network("empty"))
    assert [o.kind for o in offers] == ["Direct"] * 3 + ["Unclear"] * 2 + ["Test or score"]
    o = next(o for o in offers if o.a == "Obesity")
    assert (o.b, o.papers, o.numbers) == ("Type 2 diabetes", 2, 2)
    assert next(o for o in offers if o.a == "Stress").numbers == 0


def test_numbers_come_from_the_papers_and_from_nowhere_else():
    page = drawn("Obesity, Smoking, Age, Stress, Pollution, Loud neighbors > Type 2 diabetes")
    net, rep = BR.fill(page, None, list_of(LIST, SHARES))
    same_as_page(net, page)
    counts_add_up(rep, page)
    runs(net)
    assert {(a, s.citation) for a, _b, s, _p in rep.papers} == {("Obesity", "Example entry O2 (not a real study)"), ("Smoking", "Example entry S1 (not a real study)"),
                                                               ("Age", "Example entry A1 (not a real study)")}
    why = {a: w for a, _b, w in rep.none}
    assert set(why) == {"Stress", "Pollution", "Loud neighbors"}
    assert "none of its papers" in why["Stress"] and why["Pollution"] == why["Loud neighbors"] == "no paper on it"
    assert rep.line() == "3 of 6 arrows have a number; the other 3 are marked as not known."
    for name in why:
        assert arrow(net, name, "Type 2 diabetes").basis == G.NOT_KNOWN
    t = by_name(net)["Type 2 diabetes"].id
    assert G.standing(net)[t] == G.ASSUMES and chance(net, "Type 2 diabetes") == pytest.approx(0.113)     # without those three
    given = {by_name(net)["Stress"].id: {"kind": "hard", "state": "yes"}}
    assert G.standing(net, given)[t] == G.UNKNOWN


def test_a_common_outcome_with_different_measures():
    """The share of the outcome is the one in everybody; ratios of another kind make the same change they made in their paper."""
    page = drawn("Obesity, Smoking, Age > Type 2 diabetes")
    net, rep = BR.fill(page, None, list_of(LIST, SHARES))
    assert rep.line() == "All 3 arrows have a number."
    assert chance(net, "Type 2 diabetes") == pytest.approx(0.113, abs=1e-9)
    t = by_name(net)["Type 2 diabetes"]
    base = K.starting_chance(net, t.id)
    f = t.effects["factors"]
    assert t.effects["scale"] == "odds" and f["age"]["yes"]["v"] == [4.0]
    p = base * 2.5                                              # the relative risk as the paper means it
    assert f["obesity"]["yes"]["v"][0] == pytest.approx(p / (1 - p) / (base / (1 - base)), rel=1e-6)
    assert chance(net, "Type 2 diabetes", Obesity="yes", Smoking="no", Age="no") == pytest.approx(p, rel=1e-6)
    assert OP.differs(net, ("arc", "obesity", t.id)).startswith("OR ")
    assert any("turned into" in t for t in rep.said)
    assert [s.used for s in arrow(net, "Obesity", "Type 2 diabetes").sources] == [False, True]


def test_only_relative_risks_stay_relative_risks():
    rows = [("Obesity", "Type 2 diabetes", [paper("O", "RR", 2.5)]), ("Smoking", "Type 2 diabetes", [paper("S", "HR", 1.4)])]
    net, rep = BR.fill(drawn("Obesity, Smoking > Type 2 diabetes"), None, list_of(rows, SHARES))
    t = by_name(net)["Type 2 diabetes"]
    assert t.effects["scale"] == "risk" and not rep.said
    assert t.effects["factors"]["obesity"]["yes"]["v"] == [2.5] and t.effects["factors"]["smoking"]["yes"]["v"] == [1.4]
    assert chance(net, "Type 2 diabetes") == pytest.approx(0.113, abs=1e-9)
    rows[0][2][0].value = rows[1][2][0].value = "7"             # together that would be more than everybody
    net, rep = BR.fill(drawn("Obesity, Smoking > Type 2 diabetes"), None, list_of(rows, {"Type 2 diabetes": 0.2, "Obesity": 0.1, "Smoking": 0.1}))
    assert by_name(net)["Type 2 diabetes"].effects["scale"] == "odds" and rep.with_number() == 2


def test_the_paper_somebody_picked():
    page, papers = drawn("Obesity, Age > Type 2 diabetes"), list_of(LIST, SHARES)
    first = LIST[0][2][0]
    key = (norm("Obesity"), norm("Type 2 diabetes"))
    picks = {key: BR.paper_key(first)}
    net, rep = BR.fill(page, None, papers, picks)
    assert [(s.value, p) for a, _b, s, p in rep.papers if a == "Obesity"] == [("3.0", True)]
    assert by_name(net)["Type 2 diabetes"].effects["factors"]["obesity"]["yes"] == {"v": [3.0], "lo": [2.0], "hi": [4.5]}
    net.settings[BR.MADE] = True
    BR.linked(page, net, rep.ids)
    same, _rep = BR.fill(page, net, papers, picks)              # picked before: nothing new
    assert same.to_dict() == net.to_dict()
    picks[key] = BR.paper_key(LIST[0][2][1])
    now, rep = BR.fill(page, net, papers, picks, picks)
    assert [s.value for s in OP.selected(now, ("arc", "obesity", "type_2_diabetes"))] == ["2.5"]
    assert chance(now, "Type 2 diabetes") == pytest.approx(0.113, abs=1e-9)
    assert rep.with_number() == 2 and not rep.none


def test_mixed_measures_wait_until_the_outcome_has_a_share():
    page = drawn("Obesity, Smoking, Age > Type 2 diabetes")
    papers = list_of(LIST, {**SHARES, "Type 2 diabetes": 0})
    net, rep = BR.fill(page, None, papers)
    assert {a for a, *_r in rep.papers} == {"Obesity", "Smoking"} and [n for n in rep.nodes] == ["Type 2 diabetes"]
    assert rep.none == [("Age", "Type 2 diabetes", "it is an odds ratio among relative risks: first say how common Type 2 diabetes is")]
    runs(net)
    net.settings[BR.MADE] = True
    BR.linked(page, net, rep.ids)
    full, rep = BR.fill(page, net, list_of(LIST, SHARES))       # and now it has
    assert rep.line() == "All 3 arrows have a number." and not rep.nodes
    assert chance(full, "Type 2 diabetes") == pytest.approx(0.113, abs=1e-9)
    at_once, _rep = BR.fill(page, None, list_of(LIST, SHARES))
    for given in ({}, {"Obesity": "yes"}, {"Obesity": "yes", "Smoking": "yes", "Age": "yes"}, {"Age": "no", "Smoking": "no"}):
        assert chance(full, "Type 2 diabetes", **given) == pytest.approx(chance(at_once, "Type 2 diabetes", **given), abs=2e-4)


def test_a_retracted_paper_gives_no_number():
    rows = [("Obesity", "Type 2 diabetes", [paper("O", "OR", 9, corrections="Retracted"), paper("P", "OR", 2)])]
    net, rep = BR.fill(drawn("Obesity > Type 2 diabetes"), None, list_of(rows, SHARES))
    assert [s.value for _a, _b, s, _p in rep.papers] == ["2"]
    rows = [("Obesity", "Type 2 diabetes", [paper("O", "OR", 9, corrections="Retracted")])]
    net, rep = BR.fill(drawn("Obesity > Type 2 diabetes"), None, list_of(rows, SHARES))
    assert not rep.papers and arrow(net, "Obesity", "Type 2 diabetes").basis == G.NOT_KNOWN


def test_a_paper_that_compares_something_else_gives_no_number(tmp_path):
    """The file says so in a column of its own. Such a paper stays in the list, says why, and is never the number of the arrow,
    wherever it stands in the ranking."""
    top = paper("O", "HR", 0.89, impact_factor="100", custom={BR.NO_FIT: "per 5 kg less"})
    rows = [("Obesity", "Type 2 diabetes", [top, paper("P", "OR", 2, impact_factor="3"), paper("Q", "OR", 3, impact_factor="2", custom={BR.NO_FIT: "no"})])]
    papers = list_of(rows, SHARES)
    for ending in ("dwm", "xlsx"):
        path = str(tmp_path / f"papers.{ending}")
        IO.save(papers, path, companion=False)
        back = IO.load(path)
        assert [(o.papers, o.numbers) for o in BR.offers(back)] == [(3, 2)], ending
        net, rep = BR.fill(drawn("Obesity > Type 2 diabetes"), None, back)
        assert [s.value for _a, _b, s, _p in rep.papers] == ["2"], ending
        net, rep = BR.fill(drawn("Obesity > Type 2 diabetes"), None, back, picks={("obesity", "type 2 diabetes"): BR.paper_key(top)})
        assert [(a, w) for a, _b, w in rep.none] == [("Obesity", "the paper you picked does not fit the arrow (per 5 kg less)")], ending
    net, rep = BR.fill(drawn("Obesity > Type 2 diabetes"), None, list_of([rows[0][:2] + ([top],)], SHARES))
    assert [w for _a, _b, w in rep.none] == ["none of its papers has a number that fits the arrow"]
    assert arrow(net, "Obesity", "Type 2 diabetes").basis == G.NOT_KNOWN


def test_a_paper_about_some_people_waits_until_somebody_picks_it(tmp_path):
    """Its number is right for them, not for everybody. So it never comes in by itself, wherever it stands in the ranking, and is
    there to be picked."""
    few = paper("O", "OR", 9, impact_factor="100", custom={BR.ONLY: "people over 80", BR.COMPARED: "BMI 30 or more against under 25"})
    rest = [paper("P", "OR", 2, impact_factor="3", custom={BR.ONLY: "everybody"}), paper("Q", "OR", 3, impact_factor="2", custom={BR.ONLY: "no"})]
    page, pair = drawn("Obesity > Type 2 diabetes"), ("obesity", "type 2 diabetes")
    papers = list_of([("Obesity", "Type 2 diabetes", [few, *rest])], SHARES)
    for ending in ("dwm", "xlsx"):
        path = str(tmp_path / f"papers.{ending}")
        IO.save(papers, path, companion=False)
        back = IO.load(path)
        arc = arrow(back, "Obesity", "Type 2 diabetes")
        assert [(o.papers, o.numbers) for o in BR.offers(back)] == [(3, 3)], ending
        assert [s.value for s in BR.side_by_side(arc.sources, back)] == ["2", "3", "9"], ending
        assert [(BR.compared(s), BR.only_about(s)) for s in arc.sources] == [("BMI 30 or more against under 25", "people over 80"), ("", ""), ("", "")]
        net, rep = BR.fill(page, None, back)
        assert [(s.value, picked) for _a, _b, s, picked in rep.papers] == [("2", False)], ending
        net, rep = BR.fill(page, None, back, picks={pair: BR.paper_key(few)})
        assert [(s.value, picked) for _a, _b, s, picked in rep.papers] == [("9", True)] and arrow(net, "Obesity", "Type 2 diabetes").used, ending
    # nothing else is there
    young = paper("R", "OR", 4, custom={BR.ONLY: "people under 20"})
    for studies, why in (([few], "its paper is only about people over 80. Pick it if that fits"),
                         ([few, paper("S", "RR", 5, custom={BR.ONLY: "People over 80"}), paper("T", "beta", 1)],
                          "its papers are only about people over 80. Pick one if that fits"),
                         ([few, young], "each of its papers is only about some people. Pick one that fits"),
                         ([paper("U", "OR", 4, custom={BR.ONLY: "yes"})], "its paper is only about some people. Pick it if that fits")):
        net, rep = BR.fill(page, None, list_of([("Obesity", "Type 2 diabetes", studies)], SHARES))
        assert [w for _a, _b, w in rep.none] == [why]
        assert arrow(net, "Obesity", "Type 2 diabetes").basis == G.NOT_KNOWN and not any(s.used for s in arrow(net, "Obesity", "Type 2 diabetes").sources)
        runs(net)
    # the file itself says that this is the one
    few.used = True
    net, rep = BR.fill(page, None, papers)
    assert [(s.value, picked) for _a, _b, s, picked in rep.papers] == [("9", False)]


def test_papers_come_in_the_order_of_the_file_they_are_in():
    """A file can say how its papers rank. The network that is made with it goes on with that order, one that has its own keeps it,
    and the first in the order is the one whose number comes in."""
    old, new = paper("O", "OR", 2, year="1999", impact_factor="80", study_type="Cohort"), paper("P", "OR", 3, year="2024", impact_factor="4", study_type="Survey")
    papers = list_of([("Obesity", "Type 2 diabetes", [old, new]), ("Smoking", "Obesity", [paper("Q")])], SHARES)
    page = drawn("Obesity > Type 2 diabetes")
    first = lambda net, rep: ([s.value for _a, _b, s, _p in rep.papers], net.settings.get("ranking"))          # noqa: E731
    assert first(*BR.fill(page, None, papers)) == (["2"], None)
    newest = papers.settings["ranking"] = {"order": ["year"], "types": ["Survey", "Cohort"]}
    net, rep = BR.fill(page, None, papers)
    assert first(net, rep) == (["3"], newest) and net.settings["ranking"] is not newest
    assert BR.whose_ranking(Network("New"), papers) is papers and BR.whose_ranking(net, papers) is net and BR.whose_ranking(net, None) is net
    base = Network("Mine")
    base.add_node(None, "Type 2 diabetes")
    common(by_name(base)["Type 2 diabetes"], 0.11)
    assert first(*BR.fill(page, base, papers)) == (["3"], newest) and "ranking" not in base.settings
    base.settings["ranking"] = {"order": ["impact_factor"], "types": []}
    assert first(*BR.fill(page, base, papers)) == (["2"], {"order": ["impact_factor"], "types": []})


def test_why_a_paper_cannot_be_used():
    for s, few, sentence in ((paper("A", "OR", 2), "", ""), (paper("B", "OR", 2, corrections="Retracted"), "retracted", "was retracted"),
                             (paper("C", "Prevalence", "19%"), "no single odds, risk or hazard ratio", "gives “Prevalence”, which an arrow cannot take as it is"),
                             (paper("D", "OR", 2, custom={BR.NO_FIT: "yes"}), "does not fit the arrow", "does not fit the arrow"),
                             (paper("E", "RR", 2, custom={BR.NO_FIT: "men only"}), "men only", "does not fit the arrow (men only)"),
                             (paper("F", "RR", 2, custom={BR.OTHER_WAY: "yes"}), "for the other direction", "gives a relative risk for the other direction"),
                             (paper("G", "OR", "about two"), "no plain number", "gives no plain number")):
        assert BR.why_not(s) == few and (not few or BR.refused(s) == sentence) and BR.usable(s) is (not few), s.label()


def test_a_node_with_three_states_needs_a_person():
    papers = list_of(LIST, SHARES)
    papers.set_states("age", ["young", "middle", "old"])
    papers.nodes["age"].table = np.array([0.3, 0.4, 0.3])
    net, rep = BR.fill(drawn("Obesity, Age > Type 2 diabetes"), None, papers)
    assert [(a, "3 states" in w) for a, _b, w in rep.none] == [("Age", True)]
    assert by_name(net)["Age"].table.tolist() == [0.3, 0.4, 0.3]
    runs(net)


def test_an_even_split_nobody_gave_is_not_a_number():
    papers = list_of(LIST, SHARES)
    papers.nodes["smoking"].basis, papers.nodes["smoking"].table, papers.nodes["smoking"].sources = "", np.array([0.5, 0.5]), []
    net, rep = BR.fill(drawn("Smoking > Type 2 diabetes"), None, papers)
    assert "Smoking" in rep.nodes and by_name(net)["Smoking"].basis == G.NOT_KNOWN


def made(page, *files, **more):
    """The network of a page, and once more with every further file."""
    net = None
    for f in files:
        new, rep = BR.fill(page, net, f, **more)
        BR.linked(page, new, rep.ids)
        new.settings[BR.MADE] = True
        net = new
    return net, rep


def test_an_arrow_that_is_turned_around_keeps_an_odds_ratio_and_no_relative_risk():
    papers = list_of(LIST, SHARES)
    page = drawn("Obesity, Age > Type 2 diabetes")
    net, _rep = made(page, papers)
    page.turn(page.links().tolist())
    page.set_type([page.find("Obesity")], "")
    turned, rep = BR.fill(page, net, papers)
    why = {b: w for _a, b, w in rep.none}
    assert why == {"Obesity": "its paper gives a relative risk for the other direction"} or not why      # (an odds ratio may be there too)
    e = OP.effect_of(turned, "type_2_diabetes", "age")
    assert [(x["kind"], x["v"]) for x in e] == [("odds", 4.0)]
    rows = [("Obesity", "Type 2 diabetes", [paper("O2", "RR", 2.5)])]
    page = drawn("Obesity > Type 2 diabetes")
    net, rep = made(page, list_of(rows, SHARES))
    assert rep.with_number() == 1
    page.turn(page.links().tolist())
    turned, rep = BR.fill(page, net)
    assert rep.none == [("Type 2 diabetes", "Obesity", "its paper gives a relative risk for the other direction")]
    assert turned.arcs["type_2_diabetes", "obesity"].sources[0].custom == {BR.OTHER_WAY: "yes"}
    BR.linked(page, turned, rep.ids)
    turned.settings[BR.MADE] = True
    page.turn(page.links().tolist())                            # and back: it is about this direction again
    back, rep = BR.fill(page, turned)
    assert rep.with_number() == 1 and not back.arcs["obesity", "type_2_diabetes"].sources[0].custom
    assert chance(back, "Type 2 diabetes") == pytest.approx(0.113, abs=1e-9)
    # a list with the arrow drawn the other way says so too
    _net, rep = BR.fill(drawn("Type 2 diabetes > Obesity"), None, list_of(rows, SHARES))
    assert rep.none == [("Type 2 diabetes", "Obesity", "its paper gives a relative risk for the other direction")]


def test_a_paper_is_marked_as_the_one_in_use_only_while_its_number_stands_there():
    """An arrow with a number becomes a suspected one, then a known one is drawn the other way: its paper stays with it, unmarked."""
    rows, key, back = [("Obesity", "Type 2 diabetes", [paper("O2", "RR", 2.5)])], ("obesity", "type_2_diabetes"), ("type_2_diabetes", "obesity")
    page = drawn("Obesity > Type 2 diabetes")
    net, _rep = made(page, list_of(rows, SHARES))
    marks = lambda n, k: (n.arcs[k].basis, [s.used for s in n.arcs[k].sources])          # noqa: E731
    assert marks(net, key) == (G.REPORTED, [True])
    page.set_sure(page.links().tolist(), False)
    maybe, _rep = BR.fill(page, net)
    assert maybe.arcs[key].maybe and marks(maybe, key) == ("", [False])
    page.connect([(page.find("Type 2 diabetes"), page.find("Obesity"))])
    both, rep = BR.fill(page, net)                              # suspected this way and known that way, in one go
    assert rep.none == [("Type 2 diabetes", "Obesity", "its paper gives a relative risk for the other direction")]
    assert marks(both, back) == (G.NOT_KNOWN, [False])
    page.remove(links=[page.link(page.find("Type 2 diabetes"), page.find("Obesity"))])
    page.set_sure(page.links().tolist(), True)
    again, rep = BR.fill(page, maybe)
    assert rep.with_number() == 1 and marks(again, key) == (G.REPORTED, [True])
    assert chance(again, "Type 2 diabetes") == pytest.approx(0.113, abs=1e-9)


def test_a_node_with_a_new_name_is_what_its_name_says():
    """Another word for the same thing keeps its papers. A name the file has papers of its own for gets those."""
    papers, page = list_of(LIST, SHARES), drawn("Obesity, Smoking > Type 2 diabetes")
    net, _rep = made(page, papers)
    page.rename(page.find("Obesity"), "Body size")
    net, rep = made(page, papers)                               # nothing there yet: a file does not know this word
    assert [t[:2] for t in rep.none] == [("Body size", "Type 2 diabetes")]
    page = drawn("Obesity, Smoking > Type 2 diabetes")
    net, _rep = made(page, papers)
    page.rename(page.find("Obesity"), "Body size")
    net, rep = BR.fill(page, net, papers)
    BR.linked(page, net, rep.ids)
    same_as_page(net, page)
    assert OP.selected(net, ("arc", "obesity", "type_2_diabetes"))[0].value == "2.5" and rep.line() == "Both arrows have a number." and not rep.changed
    page.rename(page.find("Body size"), "Age")                  # by way of its own word: the papers were on obesity
    net, rep = BR.fill(page, net, papers)
    BR.linked(page, net, rep.ids)
    same_as_page(net, page)
    straight, _rep = made(drawn("Age, Smoking > Type 2 diabetes"), papers)
    assert alike(numbers_of(net), numbers_of(straight)) and arrow(net, "Age", "Type 2 diabetes").sources[0].value == "4.0"
    assert rep.changed == [("Age", "it was “Body size” before and has the numbers of its new name now")]
    call(page, page.find("Age"), "Smoking")                     # two that swap their names
    net, rep = BR.fill(page, net, papers)
    BR.linked(page, net, rep.ids)
    same_as_page(net, page)
    assert alike(numbers_of(net), numbers_of(straight)) and len(rep.changed) == 2
    call(page, page.find("Type 2 diabetes"), "Pollution")       # nothing is known about what is the outcome now
    net, rep = BR.fill(page, net, papers)
    same_as_page(net, page)
    assert rep.with_number() == 0 and len(rep.none) == 2 and "Pollution" in rep.nodes


def test_the_papers_belong_to_the_name_they_are_filed_under():
    """Two nodes never show the same paper because one of them was called like the other before."""
    papers = list_of(LIST, SHARES)
    page = drawn("Obesity, Smoking > Type 2 diabetes")
    net, _rep = made(page, papers)
    page.write("Loud neighbors > Type 2 diabetes")
    call(page, page.find("Obesity"), "Loud neighbors")          # swapped with one nobody knows anything about
    net, rep = BR.fill(page, net, papers)
    BR.linked(page, net, rep.ids)
    same_as_page(net, page)
    straight, _rep = made(drawn("Obesity, Smoking, Loud neighbors > Type 2 diabetes"), papers)
    assert alike(numbers_of(net), numbers_of(straight)) and [t[0] for t in rep.none] == ["Loud neighbors"]
    page.rename(page.find("Obesity"), "Body size")              # another word for it, and it keeps them
    net, rep = BR.fill(page, net, papers)
    BR.linked(page, net, rep.ids)
    assert [t[0] for t in rep.none] == ["Loud neighbors"] and arrow(net, "Body size", "Type 2 diabetes").basis == G.REPORTED
    page.write("Obesity > Type 2 diabetes")                     # until there is a node of the old name again
    net, rep = BR.fill(page, net, papers)
    same_as_page(net, page)
    assert sorted(t[0] for t in rep.none) == ["Body size", "Loud neighbors"] and arrow(net, "Obesity", "Type 2 diabetes").basis == G.REPORTED
    assert rep.changed == [("Body size", "its numbers were about “Obesity” and did not stay with the new name")]


def test_names_that_are_swapped_on_the_page_of_a_network():
    """The same for a network of its own, without any file: Heat keeps the numbers of Heat."""
    net = list_of([])
    for name, share in (("Heat", 0.2), ("Noise", 0.6), ("Outcome", 0.1)):
        common(net.add_node(None, name), share)
    for name, v in (("heat", 2.0), ("noise", 5.0)):
        net.add_arc(name, "outcome")
    c = net.nodes["outcome"]
    c.def_type, c.effects = "effects", D.default_effects(net, c, "odds")
    for name, v in (("heat", 2.0), ("noise", 5.0)):
        c.effects["factors"][name] = {"yes": {"v": [v]}}
    net.touch_structure()
    page = BR.to_page(net)
    call(page, page.find("Heat"), "Noise")
    out, rep = BR.fill(page, net)
    same_as_page(out, page)
    assert {n.name: (float(n.table[0]) if n.table is not None else 0) for n in out.nodes.values()} == {"Heat": 0.2, "Noise": 0.6, "Outcome": 0}
    assert {out.nodes[p].name: OP.effect_of(out, p, "outcome")[0]["v"] for p in out.nodes["outcome"].parents} == {"Heat": 2.0, "Noise": 5.0}
    assert not rep.none and out.nodes["heat"].name == "Heat"
    page = BR.to_page(net)
    page.remove([page.find("Noise")])
    page.rename(page.find("Heat"), "Noise")                     # one goes, and the other takes its name
    out, rep = BR.fill(page, net)
    same_as_page(out, page)
    assert OP.effect_of(out, "noise", "outcome")[0]["v"] == 5.0 and "heat" not in out.nodes
    page = BR.to_page(net)
    page.rename(page.find("Heat"), "High temperature")          # only another word for it
    out, rep = BR.fill(page, net)
    assert OP.effect_of(out, "heat", "outcome")[0]["v"] == 2.0 and not rep.changed


def test_half_of_everybody_is_a_number_like_any_other():
    net, rep = made(drawn("Obesity > Type 2 diabetes"), list_of(LIST, {"Type 2 diabetes": 0.5, "Obesity": 0.5}))
    assert chance(net, "Type 2 diabetes") == pytest.approx(0.5, abs=1e-9) and by_name(net)["Obesity"].table.tolist() == [0.5, 0.5]
    assert not rep.nodes


def test_a_cause_nobody_has_a_share_for_is_left_out_until_there_is_one():
    """Obesity has a cause, and nobody said how common it is: it counts as absent. Once somebody says it, the share of what it leads to is
    split anew, and stays as its paper says."""
    rows = LIST + [("Inactivity", "Obesity", [paper("I", "OR", 1.9)])]
    page = drawn("Inactivity > Obesity\nObesity, Smoking, Age > Type 2 diabetes")
    without = {k: v for k, v in SHARES.items() if k != "Obesity"}
    net, rep = made(page, list_of(rows, {**without, "Inactivity": 0.3}))
    t, o = by_name(net)["Type 2 diabetes"], by_name(net)["Obesity"]
    assert not rep.none and not [x for x in rep.said if "How common" in x] and t.basis == G.REPORTED and [s.used for s in t.sources] == [True]
    assert chance(net, "Type 2 diabetes") == pytest.approx(0.113, abs=1e-9) and G.standing(net) == {o.id: G.UNKNOWN, t.id: G.ASSUMES}
    assert G.assumed(net)[o.id]["kind"] == "do"                         # it passes nothing on, up or down
    assert chance(net, "Inactivity", Type_2_diabetes="yes") == pytest.approx(0.3, abs=1e-12)
    before = t.effects["baseline"][0]
    o.effects["baseline"], o.basis = [0.35, 0.65], G.GUESS              # somebody gives it in the network, and nothing else is needed
    net.touch_structure()
    full, rep = BR.fill(page, net)
    t = by_name(full)["Type 2 diabetes"]
    assert not rep.none and t.basis == G.REPORTED and [s.used for s in t.sources] == [True] and t.effects["baseline"][0] < before
    assert chance(full, "Type 2 diabetes") == pytest.approx(0.113, abs=1e-9) and set(G.standing(full).values()) == {G.GUESS}
    assert chance(full, "Inactivity", Type_2_diabetes="yes") > 0.3


def test_a_share_waits_until_it_can_be_split_among_the_causes():
    """How common obesity is, is known for the inactive only: until the rest is there too, the share of what it leads to cannot be split."""
    base = Network("Example")
    for name in ("Inactivity", "Obesity"):
        common(base.add_node(None, name), 0.3 if name == "Inactivity" else None)
    base.add_arc("inactivity", "obesity")
    o = base.nodes["obesity"]
    o.table, o.basis = np.array([[0.6, 0.4], [0.5, 0.5]]), G.NOT_KNOWN
    base.touch_structure()
    page = BR.to_page(base)
    page.write("Obesity, Smoking, Age > Type 2 diabetes")
    base.settings[BR.MADE] = True
    net, rep = BR.fill(page, base, list_of(LIST, {k: v for k, v in SHARES.items() if k != "Obesity"}))
    BR.linked(page, net, rep.ids)
    t = by_name(net)["Type 2 diabetes"]
    assert t.basis == G.NOT_KNOWN and t.effects[BR.WAITS]["share"][0] == 0.113 and not any(s.used for s in t.sources)
    assert rep.said == ["How common Obesity is, is not known, so the share of Type 2 diabetes in everybody cannot be split. Give that first."]
    assert rep.none == [("Age", "Type 2 diabetes", "it is an odds ratio among relative risks: the starting chance of Type 2 diabetes has to be known first")]
    o = by_name(net)["Obesity"]
    o.table, o.basis = np.array([[0.6, 0.4], [0.35, 0.65]]), G.GUESS    # somebody gives the rest in the network, and nothing else is needed
    o.invalidate()
    net.touch_structure()
    full, rep = BR.fill(page, net)
    t = by_name(full)["Type 2 diabetes"]
    assert not rep.none and not rep.said[1:] and t.basis == G.REPORTED and [s.used for s in t.sources] == [True] and BR.WAITS not in t.effects
    assert chance(full, "Type 2 diabetes") == pytest.approx(0.113, abs=1e-9)


def test_how_common_a_node_is_stays_whatever_leads_to_it():
    """Also when somebody typed it, and when something further up changes."""
    rows = LIST + [("Inactivity", "Obesity", [paper("I", "OR", 1.9)])]
    papers = list_of(rows, {**SHARES, "Inactivity": 0.3})
    page = drawn("Obesity, Smoking > Type 2 diabetes > Fatigue")
    net, _rep = made(page, papers)
    n = by_name(net)["Fatigue"]
    n.basis, n.def_type = G.GUESS, "effects"                            # typed in the network: 20% of everybody
    n.effects, n.table = {"scale": "odds", "baseline": [0.2, 0.8], "ref": {"type_2_diabetes": "no"}, "factors": {"type_2_diabetes": {"yes": {"v": [2.0]}}}}, None
    net.arcs["type_2_diabetes", "fatigue"].basis = G.GUESS
    net.touch_structure()
    OP.set_share(net, "fatigue", 0.2)
    n.basis = G.GUESS
    assert chance(net, "Fatigue") == pytest.approx(0.2, abs=1e-12)
    for text in ("Inactivity > Obesity", "Age > Type 2 diabetes", "Stress > Fatigue"):
        page.write(text)
        net, rep = BR.fill(page, net, papers)
        BR.linked(page, net, rep.ids)
        net.settings[BR.MADE] = True
        for name, share in (("Obesity", 0.42), ("Type 2 diabetes", 0.113), ("Fatigue", 0.2)):
            assert chance(net, name) == pytest.approx(share, abs=1e-9), (text, name)
    page.remove([page.find("Obesity")])
    net, rep = BR.fill(page, net, papers)
    assert chance(net, "Type 2 diabetes") == pytest.approx(0.113, abs=1e-9) and chance(net, "Fatigue") == pytest.approx(0.2, abs=1e-9)
    assert by_name(net)["Fatigue"].basis == G.GUESS and OP.effect_of(net, "type_2_diabetes", "fatigue")[0]["v"] == 2.0


def test_in_the_window_the_share_can_come_after_the_ratios():
    """The risk factors have their numbers already, and then somebody types how common the outcome is, or picks a paper."""
    rows = [("Obesity", "Type 2 diabetes", [paper("O", "RR", 2.5)]), ("Smoking", "Type 2 diabetes", [paper("S", "HR", 1.4)]), ("Pollution", "Type 2 diabetes", [])]
    for text, by_paper in (("Obesity, Smoking > Type 2 diabetes", False), ("Obesity, Smoking > Type 2 diabetes", True), ("Obesity, Smoking, Pollution > Type 2 diabetes", True)):
        net, rep = BR.fill(drawn(text), None, list_of(rows, {"Obesity": 0.42, "Smoking": 0.14, "Pollution": 0.3}))
        t = by_name(net)["Type 2 diabetes"]
        assert t.basis == G.NOT_KNOWN and rep.with_number() == 2
        if by_paper:
            t.sources.append(paper("share", "prevalence", "11.3%"))
            OP.pick(net, ("node", t.id), t.sources[0])
        else:
            OP.set_share(net, t.id, 0.113)
        assert t.basis != G.NOT_KNOWN and t.effects["baseline"][0] == pytest.approx(0.113 / (0.58 + 0.42 * 2.5) / (0.86 + 0.14 * 1.4), rel=1e-6)
        assert chance(net, "Type 2 diabetes") == pytest.approx(0.113, abs=1e-9)
        assert G.standing(net) == ({t.id: G.ASSUMES} if "Pollution" in text else {})        # one arrow still has no number: it is left out


def test_a_ratio_that_cannot_be_right_with_the_share_is_left_out_and_said():
    rows = [("Obesity", "Type 2 diabetes", [paper("O", "RR", 7)]), ("Smoking", "Type 2 diabetes", [paper("S", "RR", 1.2)])]
    net, rep = BR.fill(drawn("Obesity, Smoking > Type 2 diabetes"), None, list_of(rows, {"Type 2 diabetes": 0.6, "Obesity": 0.05, "Smoking": 0.2}))
    assert len(rep.none) == 1 and rep.none[0][0] == "Obesity" and "a relative risk of 7 on a starting chance of" in rep.none[0][2] and "passes 100%" in rep.none[0][2]
    t = by_name(net)["Type 2 diabetes"]
    assert rep.with_number() == 1 and G.standing(net)[t.id] == G.ASSUMES and t.effects["factors"]["obesity"] == {}
    assert chance(net, "Type 2 diabetes") == pytest.approx(0.6, abs=1e-9)
    # the same number with a common risk factor: high, but it fits
    net, rep = BR.fill(drawn("Obesity, Smoking > Type 2 diabetes"), None, list_of(rows, {"Type 2 diabetes": 0.3, "Obesity": 0.3, "Smoking": 0.2}))
    assert not rep.none and chance(net, "Type 2 diabetes") == pytest.approx(0.3, abs=1e-9)


def test_a_share_written_in_percent_counts_too():
    papers = list_of(LIST, SHARES)
    s = papers.nodes["type_2_diabetes"].sources[0]
    s.measure, s.value = "%", "11.3"
    page = drawn("Obesity > Type 2 diabetes")
    net, _rep = made(page, papers)
    page.write("Age > Type 2 diabetes")
    net, _rep = BR.fill(page, net, papers)
    assert chance(net, "Type 2 diabetes") == pytest.approx(0.113, abs=1e-9)


def test_confounders_are_written_on_the_arrow_and_come_back():
    page = drawn("Obesity, Smoking > Type 2 diabetes", ("Age", "Obesity", "Type 2 diabetes", True), ("Stress", "Obesity", "Type 2 diabetes", False))
    net, rep = BR.fill(page, None, list_of(LIST, SHARES))
    a = arrow(net, "Obesity", "Type 2 diabetes")
    assert a.custom[BR.KNOWN] == "Age" and a.custom[BR.SUSPECTED] == "Stress"
    assert rep.suspected == 2 and arrow(net, "Age", "Obesity").used and not (arrow(net, "Stress", "Obesity") or arrow(net, "Obesity", "Stress")).used
    assert logic_of(BR.to_page(net)) == logic_of(page)
    page.drop_trio(page.trios_on()[0])
    BR.linked(page, net, rep.ids)
    net, _rep = BR.fill(page, net)
    assert BR.KNOWN not in arrow(net, "Obesity", "Type 2 diabetes").custom and arrow(net, "Obesity", "Type 2 diabetes").custom[BR.SUSPECTED] == "Stress"


def test_a_confounded_link_is_clean_when_its_paper_adjusted_for_it():
    page = drawn("Obesity > Type 2 diabetes", ("Age", "Obesity", "Type 2 diabetes", True))
    for words, mark in (("Age; sex", "none"), ("sex", "possible"), ("", "possible")):
        rows = [("Obesity", "Type 2 diabetes", [paper("O", "OR", 3, adjustment=words)]), ("Age", "Type 2 diabetes", [paper("A", "OR", 3)])]
        net, _rep = BR.fill(page, None, list_of(rows, SHARES))
        assert arrow(net, "Obesity", "Type 2 diabetes").confounding == mark


# ------------------------------------------------------------------ any list of papers at all

def made_up_list(rng, share_all=False, gaps=0.25):
    names = [f"Cause {k}" for k in range(rng.randint(3, 9))]
    outcome = "Outcome"
    rows = []
    for k, a in enumerate(names):
        for b in names[k + 1:] + [outcome] * 3:
            if rng.random() < (0.8 if b == outcome else 0.15) and not any(r[:2] == (a, b) for r in rows):
                papers = []
                for j in range(rng.randint(0 if gaps else 1, 3)):
                    v = round(np.exp(rng.gauss(0.4, 0.7)), 2)
                    odd = rng.random() < gaps
                    measure = rng.choice(["mean difference", "beta", "sensitivity", ""]) if odd else rng.choice(["OR", "RR", "HR", "aOR", "odds ratio"])
                    papers.append(paper(f"{a}-{b}-{j}", measure, v if rng.random() > 0.05 or not gaps else "not given", round(v * 0.8, 3) or None, round(v * 1.3, 3),
                                        study_type=rng.choice(["cohort", "meta-analysis", "case-control", ""]), year=str(rng.randint(1990, 2026)),
                                        corrections="Retracted" if rng.random() < 0.05 * (gaps > 0) else "",
                                        custom={k: t for k, t, often in ((BR.ONLY, "people over 80", 0.2 * (gaps > 0)), (BR.COMPARED, "much against little", 0.4),
                                                                         (BR.NO_FIT, "per 5 more", 0.1 * (gaps > 0))) if rng.random() < often}))
                rows.append((a, b, papers))
    shares = {n: round(rng.uniform(0.02, 0.6), 3) for n in names + [outcome] if share_all or rng.random() < 0.7}
    shares = {n: s if n != outcome else min(s, 0.3) for n, s in shares.items()}
    return rows, shares


@pytest.mark.parametrize("seed", range(40))
def test_any_list_of_papers(seed):
    rng = random.Random(seed)
    rows, shares = made_up_list(rng)
    if not rows:
        return
    page = Logic("Any")
    for a, b, _p in rows:
        if rng.random() < 0.8:
            page.write(f"{a} > {b}")
    page.write("Something of my own > Outcome")
    links = page.links().tolist()
    ln = rng.choice(links)
    if rng.random() < 0.5:
        page.confound(page.ensure(["Hidden thing"])[0][0], int(page.a[ln]), int(page.b[ln]), rng.random() < 0.5)
    papers = list_of(rows, shares)
    if rng.random() < 0.5:
        papers.settings["ranking"] = {"order": rng.sample(["year", "article_type", "corrections"], rng.randint(0, 3)), "types": ["case-control", "cohort"]}
    was = json.dumps(papers.to_dict(), sort_keys=True, default=str)
    net, rep = BR.fill(page, None, papers)
    assert json.dumps(papers.to_dict(), sort_keys=True, default=str) == was, "the file of papers was changed"
    same_as_page(net, page)
    counts_add_up(rep, page)
    runs(net)
    given = {(a, b): p for a, b, p in rows}
    numbered = {(a, b): s for a, b, s, _p in rep.papers}
    for k in page.links().tolist():
        if not page.sure[k]:
            continue
        a, b = page.names[page.a[k]], page.names[page.b[k]]
        arc = arrow(net, a, b)
        good = [s for s in ranked(given.get((a, b), []), papers) if BR.usable(s) and not s.custom.get(BR.ONLY)]
        if (a, b) in numbered:
            assert good and numbered[(a, b)].citation == good[0].citation, "not the first of the usable papers"
            assert [s.citation for s in arc.sources if s.used] == [good[0].citation] and arc.basis == G.REPORTED
            c = by_name(net)[b]
            v = c.effects["factors"][arc.parent]["yes"]["v"][0]
            kind, said = K.kind_of(good[0].measure), good[0].number()[0]
            if kind == c.effects["scale"]:
                assert v == pytest.approx(said)
            else:
                assert v == pytest.approx(K.convert_ratio(said, K.starting_chance(net, c.id), c.effects["scale"]), rel=1e-6)
                assert OP.differs(net, ("arc",) + arc.key) or abs(v - said) < 0.01
        else:
            assert arc.basis == G.NOT_KNOWN and not any(s.used for s in arc.sources)
            why = next(w for x, y, w in rep.none if (x, y) == (a, b))
            assert good or "paper" in why, (why, [s.short() for s in given.get((a, b), [])])
    st = G.standing(net)
    for name, share in shares.items():
        n = by_name(net).get(name)
        if n is not None and st.get(n.id) != G.UNKNOWN and not any(name in t for t in rep.said if "turned into" not in t):
            assert chance(net, name) == pytest.approx(share, abs=1e-6), (name, rep.said)
    for n in net.nodes.values():
        assert n.basis == G.NOT_KNOWN or n.name in shares, "a share out of nowhere"
    BR.linked(page, net, rep.ids)
    net.settings[BR.MADE] = True
    again, rep2 = BR.fill(page, net, papers)
    assert rep2.arrows() == rep.arrows() and rep2.with_number() >= rep.with_number()


@pytest.mark.parametrize("seed", range(25))
def test_numbers_that_come_later_end_up_the_same(seed):
    """First a file in which some papers and shares are still missing, then the full one: the same as the full one at once."""
    rng = random.Random(1000 + seed)
    rows, shares = made_up_list(rng, True, 0.0)
    if not rows:
        return
    page = Logic("Later")
    for a, b, _p in rows:
        page.write(f"{a} > {b}")
    some = [(a, b, p if rng.random() < 0.6 else []) for a, b, p in rows]
    few = {n: s for n, s in shares.items() if rng.random() < 0.6}
    straight, rep = BR.fill(page, None, list_of(rows, shares))
    net, rep1 = BR.fill(page, None, list_of(some, few))
    net.settings[BR.MADE] = True
    BR.linked(page, net, rep1.ids)
    full, rep2 = BR.fill(page, net, list_of(rows, shares))
    assert rep2.with_number() == rep.with_number(), (rep.none, rep2.none, rep.said, rep2.said)
    if rep.none or any("cannot" in t or "too" in t for t in rep.said + rep2.said):
        return
    for name in shares:
        if name in by_name(full):
            assert chance(full, name) == pytest.approx(chance(straight, name), abs=1e-5), name
    a = by_name(straight)["Outcome"].effects, by_name(full)["Outcome"].effects
    if a[0]["scale"] == a[1]["scale"]:
        for p, f in a[0]["factors"].items():
            assert a[1]["factors"][p]["yes"]["v"][0] == pytest.approx(f["yes"]["v"][0], rel=1e-3)


def numbers_of(net):
    """Everything there is to say about the numbers, by name."""
    name = {i: n.name for i, n in net.nodes.items()}
    out = {}
    for n in net.nodes.values():
        e = n.effects or {}
        out[n.name] = (n.basis, e.get("scale") if any(e.get("factors", {}).values()) else "", K.starting_chance(net, n.id) if n.basis != G.NOT_KNOWN else None,
                       {name[p]: [(x["level"], x["kind"], x["v"]) for x in OP.effect_of(net, p, n.id)] for p in n.parents},
                       {name[p]: (net.arcs[p, n.id].basis, [s.citation for s in net.arcs[p, n.id].sources if s.used]) for p in n.parents})
    return out


def alike(x, y, off=1e-6):
    if isinstance(x, dict):
        return isinstance(y, dict) and set(x) == set(y) and all(alike(x[k], y[k], off) for k in x)
    if isinstance(x, (list, tuple)):
        return len(x) == len(y) and all(alike(p, q, off) for p, q in zip(x, y))
    return abs(x - y) <= off * max(abs(x), abs(y)) if isinstance(x, float) and isinstance(y, float) else x == y


def call(page, i, name):
    """Another name for a node; when a second node has it, the two swap."""
    j, was = page.find(name), page.names[i]
    if j >= 0 and j != i:
        page.rename(j, "On its way")
    page.rename(i, name)
    if j >= 0 and j != i:
        page.rename(j, was)


@pytest.mark.parametrize("seed", range(40))
def test_it_makes_no_difference_in_how_many_steps(seed):
    """Drawing, bringing in, drawing on, picking other papers, with files in which something is still missing: what comes
    out follows from the page, the papers and the picks, not from the way there."""
    rng = random.Random(5000 + seed)
    rows, shares = made_up_list(rng, True, 0.0)
    if len(rows) < 3:
        return
    page, net, picks = Logic("Steps"), None, {}
    listed = sorted({t for r in rows for t in r[:2]})
    for _ in range(rng.randint(2, 5)):
        for a, b, _p in rng.sample(rows, rng.randint(1, len(rows))):
            a, b = page.ensure([a, b])[0]
            if page.link(a, b) < 0 and page.link(b, a) < 0 and not page.closes_loop(a, b):
                page.connect([(a, b)], rng.random() < 0.85)
        for _k in range(rng.randint(0, 3)):
            links, ln = page.links().tolist(), None
            if links:
                ln = rng.choice(links)
                what = rng.randrange(6)
                if what == 0:
                    page.remove(links=[ln])
                elif what == 5:
                    call(page, int(rng.choice((page.a, page.b))[ln]), rng.choice(listed + ["In my own words"]))
                elif what == 1:
                    page.turn([ln])
                elif what == 2:
                    page.set_sure([ln], rng.random() < 0.8)
                elif what == 3 and len(page.live()) > 4:
                    page.remove([int(page.a[ln])])
                elif page.link(int(page.b[ln]), page.find("Something of my own")) < 0:
                    page.write(f"Something of my own > {page.names[page.b[ln]]}")
        while page.loops():
            page.remove(links=page.loop_links()[:1])
        again = {}
        for a, b, p in rows:
            if rng.random() < 0.2:
                again[norm(a), norm(b)] = BR.paper_key(rng.choice(p))
        picks.update(again)
        some = [(a, b, [s for s in p if rng.random() < 0.7]) for a, b, p in rows]
        few = {n: s for n, s in shares.items() if rng.random() < 0.6}
        was = json.dumps(net.to_dict(), sort_keys=True, default=str) if net else ""
        new, rep = BR.fill(page, net, list_of(some, few), picks, again)
        assert not net or json.dumps(net.to_dict(), sort_keys=True, default=str) == was
        counts_add_up(rep, page)
        same_as_page(new, page)
        net = Network.from_dict(json.loads(json.dumps(new.to_dict())))      # saved and opened in between
        net.settings[BR.MADE] = True
        BR.linked(page, net, rep.ids)
    i = page.find("In my own words")                    # it kept the papers of the name it had before, which a file cannot know
    if i >= 0:
        free = [t for t in listed if page.find(t) < 0]
        if free and len(page.live()) > 1:
            page.rename(i, rng.choice(free))
        else:
            page.remove([i])
    full, rep = BR.fill(page, net, list_of(rows, shares), picks, picks)
    if any("passes 100%" in t[2] or "among" in t[2] for t in rep.none):
        return              # a number that does not fit (any more) was let go; which one that was is not known any more
    # at once: with the papers that ended up in use
    used = {(norm(full.nodes[p].name), norm(full.nodes[c].name)): BR.paper_key(s) for (p, c), a in full.arcs.items() for s in a.sources if s.used}
    straight, rep2 = BR.fill(page, None, list_of(rows, shares), used)
    counts_add_up(rep, page)
    assert sorted(t[:2] for t in rep.none) == sorted(t[:2] for t in rep2.none), (rep.none, rep2.none)
    x, y = numbers_of(full), numbers_of(straight)
    for name in y:
        assert alike(x[name], y[name]), (name, x[name], y[name])
    st = G.standing(full)
    for name, share in shares.items():
        n = by_name(full).get(name)
        if n is not None and st.get(n.id) != G.UNKNOWN and n.basis != G.NOT_KNOWN:
            assert chance(full, name) == pytest.approx(share, abs=1e-9), name


# ------------------------------------------------------------------ the network goes on changing

def test_what_is_added_to_the_network_comes_onto_the_page():
    net = random_net(np.random.default_rng(3), 5, 2, 2)
    page = BR.to_page(net)
    assert BR.follow(page, net) == 0 and not page.can_undo()
    n = net.add_node(None, "Something new")
    net.add_arc(n.id, "v0")
    net.nodes["v1"].name = "Has a name now"
    assert BR.follow(page, net) == 3
    assert page.link(page.find("Something new"), page.find("v0")) >= 0 and page.find("Has a name now") >= 0
    page.rename(page.find("v2"), "My own name")
    net.nodes["v2"].name = "Theirs"
    page.remove([page.find("v3")])
    assert BR.follow(page, net) == 0 and page.find("My own name") >= 0 and page.find("v3") < 0
    out, _rep = BR.fill(page, net)
    assert out.nodes["v2"].name == "My own name" and "v3" not in out.nodes
    page.lock()
    net.add_node(None, "Too late")
    assert BR.follow(page, net) == 0 and page.find("Too late") < 0
    page.lock(on=False)
    assert BR.follow(page, net) == 1


def test_a_name_that_is_new_on_both_sides():
    """A node gets another name on the page, and a node of that name is made in the network: that is the one."""
    page = drawn("Obesity, Smoking > Type 2 diabetes")
    net, _rep = made(page, list_of(LIST, SHARES))
    page.rename(page.find("Obesity"), "Long hours")
    n = net.add_node(None, "Long hours")
    net.add_arc(n.id, "type_2_diabetes")
    BR.follow(page, net)
    assert len(page.live()) == 3 and page.origin[page.find("Long hours")] == (n.id,)
    out, _rep = BR.fill(page, net)
    same_as_page(out, page)
    assert "obesity" not in out.nodes and n.id in out.nodes


def test_a_page_and_its_network_in_one_file(tmp_path):
    page = drawn("Obesity, Age > Type 2 diabetes", ("Age", "Obesity", "Type 2 diabetes", True))
    net, rep = BR.fill(page, None, list_of(LIST, SHARES))
    BR.linked(page, net, rep.ids)
    net.page = page
    native.save(net, str(tmp_path / "a.dwm"))
    back = native.load(str(tmp_path / "a.dwm"))
    assert back.to_dict() == net.to_dict() and logic_of(back.page) == logic_of(page)
    out, rep = BR.fill(back.page, back)
    assert out.to_dict() == net.to_dict() and rep.kept == 2 and rep.none == [("Age", "Obesity", "no paper on it")]
