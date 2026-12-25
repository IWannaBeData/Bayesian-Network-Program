"""In a network that was made from a page of the Playground, how common a node is in everybody stays what a paper or a person said, whatever is
changed around it later. Only its chance without any cause moves. All networks and numbers here are made up."""
import json
import random

import numpy as np
import pytest

from dwm.core import bring as BR
from dwm.core import gaps as G
from dwm.core import linknumbers as K
from dwm.core import onepaper as OP
from dwm.core.model import DEF_EFFECTS, ModelError, Network
from tests.test_bring import alike, by_name, chance, drawn, list_of, made, made_up_list, numbers_of, paper
from tests.test_left_out import yes_no_net

ROWS = [("Rain", "Late train", [paper("R", "RR", 2.5)]), ("Snow", "Late train", [paper("S", "HR", 1.4)])]


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def document(net):
    from dwm.gui.document import Document
    doc = Document(net)
    doc.told = []
    doc.message.connect(doc.told.append)
    return doc


def late(share=0.113, rows=ROWS, **shares):
    net, _rep = made(drawn("Rain, Snow > Late train"), list_of(rows, {"Late train": share, **shares}))
    assert BR.keep(net) == (set(), [])                  # the first look: from now on it is known how common each one is
    return net


def stays(net, name="Late train"):
    return chance(net, name), net.nodes[by_name(net)[name].id].effects["baseline"][0]


def test_a_share_typed_later_moves_only_the_chance_without_any_cause():
    net = late()
    t, rain = by_name(net)["Late train"], by_name(net)["Rain"]
    assert G.standing(net)[t.id] == G.ASSUMES and stays(net) == pytest.approx((0.113, 0.113))      # nobody said how common rain is
    OP.set_share(net, rain.id, 0.4)
    assert chance(net, "Late train") == pytest.approx(0.113 * (0.6 + 0.4 * 2.5))                   # what happened before
    assert BR.keep(net) == ({t.id}, ["Late train stays at 11.3% in everybody; without any of its causes it is 7.06% now."])
    assert stays(net) == pytest.approx((0.113, 0.113 / 1.6)) and t.stays == [0.113, pytest.approx(0.113 / 1.6)]
    assert t.basis == G.REPORTED and [s.citation for s in OP.selected(net, ("node", t.id))] == ["Example entry Late train share (not a real study)"]
    assert BR.keep(net) == (set(), [])                  # and that is all
    # its own number, typed: this one counts from now on
    OP.set_share(net, t.id, 0.2)
    assert BR.keep(net) == (set(), []) and t.stays[0] == pytest.approx(0.2)
    OP.set_share(net, by_name(net)["Snow"].id, 0.3)
    assert BR.keep(net)[0] == {t.id} and stays(net) == pytest.approx((0.2, 0.2 / 1.6 / 1.12))
    # nobody knows any more how common rain is: it is left out again
    OP.drop(net, ("node", rain.id), G.NOT_KNOWN)
    assert BR.keep(net)[0] == {t.id} and stays(net) == pytest.approx((0.2, 0.2 / 1.12))


def test_what_was_typed_as_the_chance_without_any_cause_counts_too():
    net = late(Rain=0.4)
    t = by_name(net)["Late train"]
    t.effects["baseline"] = [0.1, 0.9]
    net.touch_params(t)
    assert BR.keep(net) == (set(), []) and stays(net) == pytest.approx((0.16, 0.1))
    OP.set_share(net, by_name(net)["Rain"].id, 0.1)
    BR.keep(net)
    assert stays(net) == pytest.approx((0.16, 0.16 / 1.15))


def anything(net, rng, said):
    """Somebody does one thing in the network. `said`: how common each node is said to be, by name; it goes along with what is typed.
    -> the node whose chance without any cause was typed, and that chance"""
    nodes = [n for n in net.nodes.values()]
    n = rng.choice(nodes)
    arcs = [a for a in net.arcs.values() if a.used and net.nodes[a.child].def_type == DEF_EFFECTS]
    what = rng.randrange(8)
    if what == 0:
        v = round(rng.uniform(0.02, 0.5), 3)
        OP.set_share(net, n.id, v)
        said[n.name] = v
    elif what == 1 and arcs:
        a = rng.choice(arcs)
        K.set_ratio(net, a.parent, a.child, {"yes": (round(np.exp(rng.gauss(0.3, 0.5)), 2), None, None)}, rng.choice(["odds", "risk"]))
        OP.drop(net, ("arc", a.parent, a.child))
    elif what == 2 and any(a.sources for a in arcs):
        a = rng.choice([a for a in arcs if a.sources])
        OP.pick(net, ("arc", a.parent, a.child), rng.choice(a.sources))
    elif what == 3 and arcs:
        a = rng.choice(arcs)
        net.remove_arc(a.parent, a.child)
    elif what == 4:
        m = rng.choice(nodes)
        if m is not n and not net.would_cycle(m.id, n.id) and net.link_between(m.id, n.id) is None:
            net.add_arc(m.id, n.id)
    elif what == 5 and len(nodes) > 3 and rng.random() < 0.4:
        net.remove_node(n.id)
        said.pop(n.name, None)
    elif what == 6 and rng.random() < 0.6:
        OP.drop(net, ("node", n.id), G.NOT_KNOWN)
        said.pop(n.name, None)
    elif what == 7 and n.def_type == DEF_EFFECTS and n.basis != G.NOT_KNOWN:
        b = rng.uniform(0.01, 0.2)
        n.effects["baseline"] = [b, 1 - b]
        net.touch_params(n)
        return n, b
    return None, None


def as_said(net, said, near=1e-9):
    """Every node is as common as it was said to be, or waits for that. -> how many wait"""
    rests, waiting = G.standing(net), 0
    for name, share in said.items():
        n = by_name(net)[name]
        waits = (n.effects or {}).get(BR.WAITS) if n.basis == G.NOT_KNOWN else None
        if waits:
            assert waits["share"][0] == pytest.approx(share, abs=near), name
            waiting += 1
        elif rests.get(n.id) != G.UNKNOWN:
            assert n.basis != G.NOT_KNOWN, name
            assert chance(net, name) == pytest.approx(share, abs=near), name
    return waiting


def as_the_papers_say(net):
    """A paper's ratio stands on its arrow as it is, or makes the same change at the chance without any cause that is there now."""
    k = 0
    for (p, c), a in net.arcs.items():
        used, now = OP.selected(net, ("arc", p, c)), OP.effect_of(net, p, c)
        base = K.starting_chance(net, c)
        if a.basis == G.REPORTED and used and now and base is not None:
            v = used[0].number()[0]
            kind = K.kind_of(used[0].measure)
            assert now[0]["v"] == pytest.approx(v if kind == now[0]["kind"] else K.convert_ratio(v, base, now[0]["kind"]), rel=1e-7), (p, c)
            k += kind != now[0]["kind"]
    return k


def lives(net, rng, said, steps=14, near=1e-9):
    """A network goes through many hands, and is saved and opened now and then."""
    turned = 0
    for _ in range(steps):
        before = json.dumps(net.to_dict(), sort_keys=True, default=str)
        typed, base = None, None
        try:
            typed, base = anything(net, rng, said)
        except ModelError:                              # it was refused, with nothing changed
            assert json.dumps(net.to_dict(), sort_keys=True, default=str) == before
        BR.keep(net)
        if typed is not None:
            assert K.starting_chance(net, typed.id) == pytest.approx(base, rel=1e-12)
            said.pop(typed.name, None)
            if G.standing(net).get(typed.id) != G.UNKNOWN:
                said[typed.name] = chance(net, typed.name)
        for name in [t for t in said if OP.form(net, by_name(net)[t].id) != "share"]:
            del said[name]                              # it has a table now: one chance with its cause and one without, whatever share that makes
        as_said(net, said, near)
        turned += as_the_papers_say(net)
        if rng.random() < 0.2:
            net = Network.from_dict(json.loads(json.dumps(net.to_dict())))
            BR.settled(net)
        assert BR.keep(net) == (set(), [])
    return net, turned


@pytest.mark.parametrize("seed", range(40))
def test_whatever_is_done_every_node_stays_as_common_as_it_was_said(seed, near=1e-9):
    rng = random.Random(9000 + seed)
    rows, shares = made_up_list(rng, gaps=0.1)
    if len(rows) < 2:
        return
    net, _rep = made(drawn("\n".join(f"{a} > {b}" for a, b, _p in rows)), list_of(rows, shares))
    BR.keep(net)
    said = {n.name: chance(net, n.name) for n in net.nodes.values() if n.basis != G.NOT_KNOWN and G.standing(net).get(n.id) != G.UNKNOWN}
    net, _turned = lives(net, rng, said, near=near)
    # and there is nothing left to do for the next time the numbers are brought in, except to give a number to what has none
    page = BR.to_page(net)
    BR.linked(page, net, {i: page.origin[i][0] for i in page.live().tolist()})
    again, rep = BR.fill(page, net)
    more = {c for (_p, c), a in net.arcs.items() if a.basis == G.NOT_KNOWN and any(BR.usable(s) for s in a.sources)}
    more |= net.descendants(more)
    x, y = numbers_of(net), numbers_of(again)
    for n in net.nodes.values():
        if n.id not in more and n.basis != G.NOT_KNOWN:
            assert alike(x[n.name], y[n.name], 1e-9), (x[n.name], y[n.name], rep.said)


# ------------------------------------------------------------------ too densely connected to be worked out exactly

@pytest.mark.parametrize("seed", range(25))
def test_people_drawn_at_random_give_the_same_shares(seed, monkeypatch):
    rng = np.random.default_rng(4400 + seed)
    net = yes_no_net(rng, n=9)
    exact = OP.Everybody(net)
    assert exact.all(set(net.nodes))
    alone = {x: OP.Everybody(net).now(x) for x in net.nodes}
    assert alone == pytest.approx(exact.known, abs=1e-12, nan_ok=True)
    monkeypatch.setattr(OP, "CELLS", 0)
    people = OP.Everybody(net)
    assert not people.all(set(net.nodes))
    drawn = {x: people.now(x) for x in net.nodes}
    assert drawn == pytest.approx(exact.known, abs=0.012, nan_ok=True)
    assert drawn == {x: pytest.approx(OP.Everybody(net).now(x), abs=1e-12, nan_ok=True) for x in reversed(list(net.nodes))}      # the same people every time
    # another number for one of them: only what it leads to is drawn again
    x = next((n for n in net.nodes.values() if not n.parents and net.children(n.id) and n.basis != G.NOT_KNOWN), None)
    if x is not None:
        x.table = np.array([0.9, 0.1])
        net.touch_params(x)
        people.forget(x.id)
        kept = set(people.drawn)
        assert not kept & ({x.id} | net.descendants([x.id]))
        again = {i: people.now(i) for i in net.nodes}
        assert again == {i: pytest.approx(OP.Everybody(net).now(i), abs=1e-12, nan_ok=True) for i in net.nodes}


@pytest.mark.parametrize("seed", range(20))
def test_a_share_can_be_split_whenever_the_answer_is_known(seed):
    """Tables of which only a part is known are no trouble where that part is all that is needed."""
    net = yes_no_net(np.random.default_rng(6600 + seed), n=8, missing=0.2, partly=0.3)
    rests = G.standing(net)
    for x, n in net.nodes.items():
        unknown = rests.get(x) == G.UNKNOWN
        assert np.isnan(OP.Everybody(net).now(x)) == unknown, x
        if n.def_type == DEF_EFFECTS and n.basis != G.NOT_KNOWN and any(OP.F.matters(net, x, p) for p in n.parents):
            try:
                OP.set_share(net, x, 0.23)
                assert not unknown and net.engine().infer(targets={x}, scope="exact")[x][0] == pytest.approx(0.23, abs=1e-9), x
            except ModelError as e:
                assert unknown or str(e).startswith("No starting chance"), x


@pytest.mark.parametrize("seed", range(8))
def test_every_node_stays_as_common_as_it_was_said_with_people_too(seed, monkeypatch):
    monkeypatch.setattr(OP, "CELLS", 0)
    test_whatever_is_done_every_node_stays_as_common_as_it_was_said(100 + seed, near=0.012)


def test_a_tangled_network(app):
    """Fifty nodes with twelve causes each. The shares stay there too, and what was not touched keeps its numbers."""
    rng = random.Random(5)
    names = [f"Thing {i}" for i in range(50)]
    rows = [(a, b, [paper(f"{a} {b}", rng.choice(["OR", "RR"]), round(rng.uniform(1.1, 1.6), 2))])
            for i, b in enumerate(names) if i > 12 for a in rng.sample(names[:i], 12)]
    shares = {n: round(rng.uniform(0.03, 0.3), 3) for n in names}
    files, page = list_of(rows, shares), drawn("\n".join(f"{a} > {b}" for a, b, _p in rows))
    net, rep = BR.fill(page, None, files)
    tree = net.engine().compiled_for({by_name(net)["Thing 49"].id})
    assert len(rep.papers) == len(rows) and (tree is None or tree.total_table > 10 * OP.CELLS)
    net.settings[BR.MADE] = True
    BR.linked(page, net, rep.ids)

    def common(net, near=1e-9):
        """As common as they were said to be, among the people they were worked out with, and among others."""
        among = OP.Everybody(net)
        assert {n.name: among.now(n.id) for n in net.nodes.values()} == pytest.approx(shares, abs=near)
        others = net.engine().sample_cases(30_000, np.random.default_rng(1))
        assert {n.name: float((others[n.id] == 0).mean()) for n in net.nodes.values()} == pytest.approx(shares, abs=0.015)
    common(net)
    doc = document(net)
    assert doc.told == [] and all(n.stays[0] == pytest.approx(shares[n.name]) for n in net.nodes.values())
    for name in ("Thing 3", "Thing 20", "Thing 48"):
        shares[name] = 0.4
        OP.set_share(doc.net, by_name(doc.net)[name].id, 0.4)
        doc.commit("Type how common it is", "structure")
        common(doc.net)
    net = doc.net
    again, rep = BR.fill(page, net)
    assert numbers_of(again) == numbers_of(net)
    page.write("Thing 30 > Something new; Something new > Thing 40")
    more, rep = BR.fill(page, net)
    assert [t[:2] for t in rep.none] == [("Thing 30", "Something new"), ("Something new", "Thing 40")]
    was, now = numbers_of(net), numbers_of(more)
    assert all(now[n] == was[n] for n in names if n != "Thing 40")
    assert by_name(more)["Thing 40"].effects["baseline"] == pytest.approx(by_name(net)["Thing 40"].effects["baseline"], rel=1e-9)


# ------------------------------------------------------------------ in the window: typing, undo, files

def test_typing_undoing_and_saving(app, tmp_path):
    from dwm import io
    from dwm.gui.document import Document
    net, _rep = made(drawn("Rain, Snow > Late train; Late train > Late for work"),
                     list_of(ROWS + [("Late train", "Late for work", [paper("W", "OR", 4.0)])], {"Late train": 0.113, "Late for work": 0.05}))
    doc = document(net)
    t, w, rain, snow = (by_name(net)[k].id for k in ("Late train", "Late for work", "Rain", "Snow"))
    assert net.nodes[t].stays == pytest.approx([0.113, 0.113]) and not doc.dirty
    seen = [doc.net.to_dict()]
    for nid, share in ((rain, 0.4), (snow, 0.25), (t, 0.2), (rain, 0.1)):
        OP.set_share(doc.net, nid, share)
        doc.commit("Type how common it is", "structure")
        seen.append(doc.net.to_dict())
    assert chance(doc.net, "Late train") == pytest.approx(0.2) and chance(doc.net, "Late for work") == pytest.approx(0.05)
    assert doc.told[0].startswith("Late train stays at 11.3% in everybody; without any of its causes it is 7.06% now.")
    assert doc.told[-1].startswith("Late train stays at 20%") and doc.told[2].startswith("Late for work stays at 5%")
    for k in (3, 2, 1, 0):
        doc.undo()
        assert doc.net.to_dict() == seen[k]
    for k in (1, 2, 3, 4):
        doc.redo()
        assert doc.net.to_dict() == seen[k]
    doc.undo()
    OP.set_share(doc.net, snow, 0.5)                    # something else instead
    doc.commit("Type how common it is", "structure")
    assert chance(doc.net, "Late train") == pytest.approx(0.2) and chance(doc.net, "Late for work") == pytest.approx(0.05)
    file = str(tmp_path / "net.dwm")
    doc.net.save(file)
    back = Document(io.load(file), file)
    assert back.net.to_dict() == doc.net.to_dict() and back.net.nodes[t].stays == [0.2, pytest.approx(0.2 / (0.6 + 0.4 * 2.5) / 1.2)]
    OP.set_share(back.net, rain, 0.7)
    back.commit("Type how common it is", "structure")
    assert chance(back.net, "Late train") == pytest.approx(0.2)


def test_a_file_from_before(app):
    """Version 1.11.0 did not write down how common each node is said to be: what it is when the file is opened counts."""
    net, _rep = made(drawn("Rain, Snow > Late train"), list_of(ROWS, {"Late train": 0.113}))
    d = net.to_dict()
    assert not any(n.get("stays") for n in d["nodes"])
    doc = document(Network.from_dict(d))
    assert doc.told == [] and by_name(doc.net)["Late train"].stays == pytest.approx([0.113, 0.113])
    OP.set_share(doc.net, by_name(doc.net)["Rain"].id, 0.4)
    doc.commit("Type how common it is", "structure")
    assert chance(doc.net, "Late train") == pytest.approx(0.113)


@pytest.mark.parametrize("off", ("not from a page", "the rule is off"))
def test_other_networks_are_left_alone(off, app):
    net, _rep = made(drawn("Rain, Snow > Late train"), list_of(ROWS, {"Late train": 0.113, "Snow": 0.2}))
    if off == "not from a page":
        del net.settings[BR.MADE]
    else:
        net.settings["assume_absent"] = False
        OP.set_share(net, by_name(net)["Rain"].id, 0.2)
        BR.settled(net)
        net.nodes[by_name(net)["Late train"].id].stays = []
    doc = document(net)
    base = by_name(net)["Late train"].effects["baseline"]
    OP.set_share(doc.net, by_name(doc.net)["Rain"].id, 0.4)
    doc.commit("Type how common it is", "structure")
    assert by_name(doc.net)["Late train"].effects["baseline"] == base and doc.told == []
    assert not any(n.stays for n in doc.net.nodes.values()) and BR.keep(doc.net) == (set(), [])


def test_an_arrow_drawn_in_the_network_waits_for_its_number(app):
    """It is marked like one of the page, so it changes nothing, the answer says that it is left out, and the next time the numbers are
    brought in it gets one."""
    rows = ROWS + [("Rain", "Snow", [paper("RS", "OR", 3.0)])]
    files = list_of(rows, {"Late train": 0.113, "Rain": 0.4, "Snow": 0.25})
    page = drawn("Rain, Snow > Late train")
    net, rep = BR.fill(page, None, files)
    net.settings[BR.MADE] = True
    doc = document(net)
    a = doc.add_arc(by_name(net)["Rain"].id, by_name(net)["Snow"].id)
    assert a.basis == G.NOT_KNOWN and G.open_arrows(net) == {a.key}
    assert chance(net, "Late train") == pytest.approx(0.113) and G.rests_on(net, by_name(net)["Late train"].id)[G.OPEN] == [a.key]
    page = BR.to_page(net)
    BR.linked(page, net, {i: page.origin[i][0] for i in page.live().tolist()})
    full, rep = BR.fill(page, net, files)
    assert [t[:2] for t in rep.papers] == [("Rain", "Snow")] and OP.effect_of(full, *a.key)[0]["v"] == 3.0
    assert chance(full, "Snow") == pytest.approx(0.25) and chance(full, "Late train") == pytest.approx(0.113)


def test_a_number_typed_on_an_arrow_without_one_counts(app):
    """In the list of ratios of a node, and in a table."""
    from dwm.gui.definition import EffectsEditor
    from dwm.gui.widgets import NumberEdit
    net = late(Rain=0.4, Snow=0.2)
    net.add_node("wind", "Wind").table = np.array([0.3, 0.7])
    t = by_name(net)["Late train"]
    doc = document(net)
    a = doc.add_arc("wind", t.id)
    assert a.basis == G.NOT_KNOWN and G.standing(net) == {t.id: G.ASSUMES}
    ed = EffectsEditor(doc, t.id)
    fields = [e for e in ed.findChildren(NumberEdit) if not e.probability and e.width() >= 64 and e.placeholderText() in ("", "?")]
    empty = [e for e in fields if e.placeholderText() == "?"]
    assert len(empty) == 1 and empty[0].text() == ""
    empty[0].setText("2")
    empty[0].editingFinished.emit()
    assert a.basis == "" and OP.effect_of(doc.net, *a.key)[0]["v"] == 2.0 and G.standing(net) == {}
    assert chance(doc.net, "Late train") == pytest.approx(0.113)


def test_the_list_of_ratios_of_a_node(app):
    """The papers decide which kind of ratio it holds; a number that is typed is no longer the paper's; a missing one shows as "?"."""
    from dwm.gui.definition import EffectsEditor
    from dwm.gui.widgets import NumberEdit
    doc = document(late(Rain=0.4, Snow=0.2))
    t, rain = by_name(doc.net)["Late train"], by_name(doc.net)["Rain"]
    key = (rain.id, t.id)

    def fields():
        ed = EffectsEditor(doc, t.id)
        return ed, [e for e in ed.findChildren(NumberEdit) if e.width() >= 64]
    ed, _f = fields()
    assert ed.rb_risk.isChecked()
    ed.rb_odds.setChecked(True)
    assert t.effects["scale"] == "risk" and doc.told == ["Late train keeps relative risks: that is what fits the papers its numbers come from."]
    assert OP.effect_of(doc.net, *key)[0]["v"] == 2.5 and chance(doc.net, "Late train") == pytest.approx(0.113)
    # the ratio of rain, typed
    ed, all_ = fields()
    mine = next(e for e in all_ if not e.probability and e.text() == "2.5")
    mine.setText("4")
    mine.editingFinished.emit()
    assert OP.effect_of(doc.net, *key)[0]["v"] == 4.0 and OP.selected(doc.net, ("arc", *key)) == [] and doc.net.arcs[key].sources
    assert chance(doc.net, "Late train") == pytest.approx(0.113)
    # the chance without any cause, typed
    ed, all_ = fields()
    base = next(e for e in all_ if e.probability)
    base.setText("5%")
    base.editingFinished.emit()
    assert t.effects["baseline"][0] == 0.05 and t.stays == pytest.approx([0.05 * 2.2 * 1.08, 0.05])
    # nobody said how common it is: there is no number to be seen, not even the one that stands in for it, and that one can be typed too
    OP.drop(doc.net, ("node", t.id), G.NOT_KNOWN)
    doc.commit("Not known", "params")
    ed, all_ = fields()
    base = next(e for e in all_ if e.probability)
    assert base.text() == "" and base.placeholderText() == "?" and G.standing(doc.net)[t.id] == G.UNKNOWN
    stand_in = t.effects["baseline"][0]
    base.setText(f"{stand_in * 100:.17g}%")
    base.editingFinished.emit()
    assert t.basis == "" and t.effects["baseline"][0] == pytest.approx(stand_in)
    assert G.standing(doc.net) == {t.id: G.GUESS} and doc.net.arcs[key].basis == G.GUESS       # (the ratio without a paper)


def test_a_table_typed_by_hand_counts(app):
    net, _rep = made(drawn("Rain > Mood"), list_of([("Rain", "Mood", [])], {"Rain": 0.4}))
    m = by_name(net)["Mood"]
    net.set_states(m.id, ["good", "so so", "bad"])
    doc = document(net)
    a = net.arcs[by_name(net)["Rain"].id, m.id]
    assert a.basis == G.NOT_KNOWN and G.standing(net).get(m.id) == G.UNKNOWN
    net.set_table(m.id, [[0.2, 0.3, 0.5], [0.6, 0.3, 0.1]])
    doc.commit("Edit probability", "params")
    assert a.basis == "" and G.standing(doc.net) == {}
    assert chance(doc.net, "Mood") == pytest.approx(0.4 * 0.2 + 0.6 * 0.6)
