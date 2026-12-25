"""What nobody gave a number for is left out of the calculation, and the answers say so. All networks and numbers here are made up."""
import html
import itertools
import os
import re

import numpy as np
import pytest

from dwm.core import analysis as A
from dwm.core import gaps as G
from dwm.core import overlap as O
from dwm.core import patients as P
from dwm.core import together as T
from dwm.core.model import DEF_EFFECTS, DEF_TABLE, ModelError, Network
from tests.util import brute_joint

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

YES, NO = {"kind": "hard", "state": "yes"}, {"kind": "hard", "state": "no"}


def yes_no_net(rng, n=6, missing=0.25, partly=0.12, opened=0.3, scales=("odds", "risk")):
    """Ratios on most arrows and tables on some; at random, a node without any number, a table that is only partly there, an arrow without
    a number."""
    net = Network("t")
    ids = [f"x{i}" for i in range(n)]
    for i, x in enumerate(ids):
        net.add_node(x, x.upper(), "chance", ("yes", "no"))
        for p in ids[:i]:
            if rng.random() < 0.45 and len(net.nodes[x].parents) < 3:
                net.add_arc(p, x)
    for x in ids:
        c = net.nodes[x]
        if not c.parents or rng.random() < 0.25:
            t = rng.dirichlet(np.ones(2), size=2 ** len(c.parents))
            blank = np.zeros(len(t), bool)
            if rng.random() < missing:
                blank[:] = True
            elif len(t) > 1 and rng.random() < partly * 4:
                blank[rng.integers(len(t))] = True
            t[blank] = 0.5
            c.def_type, c.table = DEF_TABLE, t.reshape((2,) * len(c.parents) + (2,))
        else:
            b = rng.uniform(0.02, 0.2)
            c.def_type, c.table = DEF_EFFECTS, None
            c.effects = {"scale": str(rng.choice(scales)), "baseline": [b, 1 - b], "ref": {p: "no" for p in c.parents}, "factors": {}}
            for p in c.parents:
                none = rng.random() < opened
                c.effects["factors"][p] = {} if none else {"yes": {"v": [rng.uniform(1.2, 2.0) ** rng.choice([1, 1, -1])]}}
                if none:
                    net.arcs[p, x].basis = G.NOT_KNOWN
            blank = np.array([rng.random() < missing])
        if blank.any():
            c.basis = G.NOT_KNOWN
    net.touch_structure()
    return net


def filled(net, rng, arrows=True):
    """Somebody gives every missing number; without `arrows` only those of the nodes."""
    out = net.copy()
    for x, n in out.nodes.items():
        if n.basis == G.NOT_KNOWN:
            if n.def_type == DEF_TABLE:
                t = np.array(n.table).reshape(-1, 2)
                blank = G.blank_rows(net, net.nodes[x])
                t[blank] = rng.dirichlet(np.ones(2), size=int(blank.sum()))
                if blank.all() and not arrows:
                    t[:] = t[0]
                n.table = t.reshape(np.shape(n.table))
            else:
                b = rng.uniform(0.02, 0.2)
                n.effects["baseline"] = [b, 1 - b]
            n.basis = ""
        n.invalidate()
    for (p, c), a in out.arcs.items():
        if a.basis == G.NOT_KNOWN:
            a.basis = ""
            if arrows:
                out.nodes[c].effects["factors"][p] = {"yes": {"v": [rng.uniform(1.3, 2.0)]}}
    out.touch_structure()
    return out


def give(net, rng, nodes=(), arrows=()):
    """Somebody gives these numbers and no others."""
    out = net.copy()
    for k in arrows:
        out.arcs[k].basis = ""
        if out.nodes[k[1]].effects:
            out.nodes[k[1]].effects["factors"][k[0]] = {"yes": {"v": [rng.uniform(1.3, 2.0)]}}
    for x in {*nodes, *(c for _p, c in arrows if not net.nodes[c].effects)}:        # (a table says both at once)
        n, all_there = out.nodes[x], filled(net, rng, arrows=net.nodes[x].effects is None).nodes[x]
        n.table, n.effects, n.basis = all_there.table, all_there.effects, ""
    out.touch_structure()
    return out


def some_findings(net, rng):
    return {x: dict(YES if rng.random() < 0.7 else NO) for x in rng.choice(list(net.nodes), size=int(rng.integers(0, 4)), replace=False)}


def answers(net, ev):
    r = net.engine().infer(ev)
    return {x: float(r[x][0]) for x in net.nodes}


def far(a, b, least=1e-7):
    return abs(a - b) > least


def test_what_an_answer_leaves_out_and_when_there_is_none():
    """An answer without a sign never depends on a missing number. One with a star is the answer with everything that is missing left out,
    and nothing else. And no finding ever does nothing in silence: where it would change an answer if the numbers were there, it changes
    the one that is shown, or none is shown. (With odds ratios: two causes with relative risks do not tell on each other.)"""
    rng = np.random.default_rng(11)
    count, quiet, named = dict.fromkeys(("known", G.ASSUMES, "barred", "partly"), 0), 0, 0
    for turn in range(260):
        net = yes_no_net(rng, scales=("odds",) if turn % 2 else ("odds", "risk"))
        ev = some_findings(net, rng)
        said, shown = G.standing(net, ev), answers(net, ev)
        absent, shut = G.assumed(net, ev), G.open_arrows(net)
        held = {**ev, **{i: {"kind": e["kind"], "state": e["state"]} for i, e in absent.items()}}
        roots = {i: NO for i, n in net.nodes.items() if not n.parents and n.basis == G.NOT_KNOWN}
        full = [filled(net, rng) for _k in range(2)]
        all_there = [answers(f, ev) for f in full]
        left_out = [answers(filled(net, rng, arrows=False), held) for _k in range(2)]
        for x in net.nodes:
            if x in ev:
                continue
            how = said.get(x)
            if how is None:
                count["known"] += 1
                assert not any(far(shown[x], a[x], 1e-9) for a in all_there), x
            if how == G.UNKNOWN:
                assert np.isnan(shown[x])
            else:
                assert not any(far(shown[x], a[x], 1e-9) for a in left_out), (x, how)
                count[G.ASSUMES] += how == G.ASSUMES
            if x in absent:
                continue
            rests = G.rests_on(net, x, ev)
            strict = {i for i in rests[G.UNKNOWN] if i not in absent}
            for y in [y for y in ev if ev[y] == YES] if turn % 2 and how != G.UNKNOWN else ():
                less = {k: e for k, e in ev.items() if k != y}
                was = answers(net, less)[x]             # (a cause nobody has a rate for is absent, whatever is found below it)
                if not np.isnan(was) and not far(shown[x], was):
                    assert not all(far(answers(f, {**roots, **ev})[x], answers(f, {**roots, **less})[x]) for f in full), (x, y)
                    quiet += 1
            if how == G.UNKNOWN:
                assert rests[G.UNKNOWN] or rests[G.OPEN]
                if not strict:                          # only a way that is barred: with everything there it would be another answer
                    count["barred"] += 1
                    assert not turn % 2 or any(far(answers(filled(net, rng, arrows=False), held)[x], a[x]) for a in all_there), x
                else:
                    count["partly"] += 1
            if how == G.UNKNOWN:                        # giving what the note asks for is enough, if need be in a few steps
                step = net
                for _k in range(len(net.nodes) + len(shut)):
                    asks = G.rests_on(step, x, ev)
                    step = give(step, rng, asks[G.UNKNOWN], asks[G.OPEN])
                    if G.standing(step, ev).get(x) != G.UNKNOWN:
                        break
                assert not np.isnan(answers(step, ev)[x]), x
                continue
            assert (how == G.ASSUMES) == bool(rests[G.ASSUMES] or rests[G.OPEN]) or how == G.GUESS
            # whose absence it assumes: those whose rate would change it, once every arrow has a number
            most = give(net, rng, (), [k for k in shut if k[1] not in absent or net.nodes[k[1]].effects])
            for i in absent if turn % 2 else ():
                a, b = answers(give(most, rng, [i]), ev)[x], answers(most, ev)[x]
                if not np.isnan(a) and not np.isnan(b):
                    assert far(a, b, 1e-9) == (i in rests[G.ASSUMES]), (x, i)
            real = [k for k in shut if k[0] not in absent and k[1] not in absent]
            rest = give(net, rng, (), real)             # which arrows it leaves out: those that would change it if all had a number
            for k in [k for k in real if net.nodes[k[1]].effects]:
                without = rest.copy()
                without.nodes[k[1]].effects["factors"][k[0]] = {}
                without.touch_structure()
                a, b = answers(rest, ev)[x], answers(without, ev)[x]
                if not np.isnan(b):                     # (with this number it can rest on one that is missing further up)
                    moves, listed = np.isnan(a) or far(a, b, 1e-9), k in rests[G.OPEN]
                    assert listed or not moves, (x, k)
                    assert moves or not listed or not turn % 2, (x, k)
                    named += moves
    assert min(count.values()) > 60 and min(quiet, named) > 60, (count, quiet, named)


def test_the_chance_of_the_findings_and_the_answers_against_the_whole_joint():
    """The same by multiplying everything out: what counts as absent is held there from outside, so it says nothing about its causes."""
    rng = np.random.default_rng(12)
    checked = 0
    for _ in range(200):
        net = yes_no_net(rng, partly=0)
        ev = some_findings(net, rng)
        absent = G.assumed(net, ev)
        ids, joint = brute_joint(net, do={i: 1 for i, e in absent.items() if e["kind"] == "do"})
        for x, e in {**ev, **absent}.items():
            keep = np.zeros(2)
            keep[net.nodes[x].state_index(e["state"])] = 1
            shape = [1] * len(ids)
            shape[ids.index(x)] = 2
            joint = joint * keep.reshape(shape)
        r, said = net.engine().infer(ev), G.standing(net, ev)
        for k, x in enumerate(ids):
            if said.get(x) != G.UNKNOWN:
                m = joint.sum(axis=tuple(j for j in range(len(ids)) if j != k))
                assert r[x][0] == pytest.approx(m[0] / m.sum(), abs=1e-10)
        if not G.evidence_waits(net, ev):
            roots = np.prod([net.nodes[i].table[1] for i, e in absent.items() if e["kind"] == "hard"])
            assert np.exp(r.log_pe) == pytest.approx(joint.sum() / roots, rel=1e-9)
            checked += bool(ev)
    assert checked > 40


def triangle(share=None, number=None):
    """Weight leads to sleep apnea and to diabetes, sleep apnea to diabetes."""
    net = Network("t")
    for x, name in (("bmi", "Weight"), ("osa", "Sleep apnea"), ("dm", "Outcome")):
        net.add_node(x, name, "chance", ("yes", "no")).basis = G.NOT_KNOWN
    for a, b in (("bmi", "osa"), ("bmi", "dm"), ("osa", "dm")):
        net.add_arc(a, b)
    for x, ratios in (("osa", {"bmi": number}), ("dm", {"bmi": 3.0, "osa": 2.0})):
        n = net.nodes[x]
        net.set_def_type(x, DEF_EFFECTS)
        n.effects = {"scale": "odds", "baseline": [0.1, 0.9], "ref": {p: "no" for p in ratios},
                     "factors": {p: {"yes": {"v": [v]}} if v else {} for p, v in ratios.items()}}
        for p, v in ratios.items():
            net.arcs[p, x].basis = "" if v else G.NOT_KNOWN
    net.nodes["dm"].basis = ""
    if share:
        for x, v in (("bmi", 0.4), ("osa", share)):
            net.nodes[x].basis = ""
            net.nodes[x].table = np.array([v, 1 - v])
        net.nodes["osa"].effects["baseline"] = [share, 1 - share]
    net.touch_structure()
    return net


def odds(p):
    return p / (1 - p)


def test_a_triangle_takes_nothing_away():
    """The arrow between two causes has no number: every answer that was there without the arrow is still there."""
    net = triangle()
    assert G.standing(net, {}) == {"bmi": G.UNKNOWN, "osa": G.UNKNOWN, "dm": G.ASSUMES}
    assert answers(net, {})["dm"] == pytest.approx(0.1)
    for given, times in (({"bmi": YES}, 3), ({"osa": YES}, 2), ({"bmi": YES, "osa": YES}, 6), ({"bmi": YES, "osa": NO}, 3)):
        assert odds(answers(net, given)["dm"]) == pytest.approx(times / 9), given
    rests = G.rests_on(net, "dm", {})
    assert rests[G.ASSUMES] == ["osa", "bmi"] and rests[G.OPEN] == [] and rests[G.UNKNOWN] == []       # (the arrow rests on what is absent anyway)
    # with how common both are the arrow is the only thing that is left out, and it says so
    net = triangle(0.2)
    assert G.standing(net, {}) == {"osa": G.ASSUMES, "dm": G.ASSUMES}
    assert G.rests_on(net, "dm", {})[G.OPEN] == [("bmi", "osa")] and G.arrow_name(net, ("bmi", "osa")) == "Weight → Sleep apnea"
    # what somebody's weight says about their sleep apnea: nobody knows, and it does not go on as if it said nothing
    ev = {"bmi": YES}
    assert G.standing(net, ev) == {"osa": G.UNKNOWN, "dm": G.ASSUMES} and np.isnan(answers(net, ev)["osa"])
    assert G.rests_on(net, "osa", ev)[G.OPEN] == [("bmi", "osa")] and G.bounds(net, "osa", ev) is None
    assert G.waiting_words(net, "The answer", [], [("bmi", "osa")]) == "The answer is not known yet: there is no number for Weight → Sleep apnea."
    # "no" is what is taken for granted anyway: nothing waits for it
    assert G.UNKNOWN not in G.standing(net, {"bmi": NO}).values()
    net.arcs["bmi", "osa"].basis = ""                                   # somebody says how much
    net.nodes["osa"].effects["factors"]["bmi"] = {"yes": {"v": [4.0]}}
    net.touch_structure()
    assert G.standing(net, ev) == {} and odds(answers(net, ev)["osa"]) == pytest.approx(4 * odds(0.2))


def test_the_rule_can_be_switched_off():
    net = triangle()
    net.settings["assume_absent"] = False
    net.touch_params()
    assert G.open_arrows(net) == set() and G.assumed(net, {}) == {}
    assert set(G.standing(net, {}).values()) == {G.UNKNOWN} and np.isnan(answers(net, {})["dm"])


def test_another_way_there_counts():
    """A finding that reaches an answer by one way with numbers and by one without: the answer is there, and says which arrow it leaves out."""
    net = triangle(0.2)
    net.nodes["osa"].effects["factors"]["bmi"] = {}
    net.touch_structure()
    said = G.standing(net, {"bmi": YES})
    assert said["dm"] == G.ASSUMES and G.rests_on(net, "dm", {"bmi": YES})[G.OPEN] == [("bmi", "osa")]


# ------------------------------------------------------------------ the tools that calculate in their own way

def crowd_net():
    """A cause with a cause of its own and nobody's number for how common it is, one arrow without a number, and an outcome."""
    net = triangle(0.2)
    net.add_node("age", "Age", "chance", ("yes", "no"))
    net.nodes["age"].table = np.array([0.3, 0.7])
    net.add_arc("age", "bmi")
    n = net.nodes["bmi"]
    net.set_def_type("bmi", DEF_EFFECTS)
    n.effects = {"scale": "odds", "baseline": [0.4, 0.6], "ref": {"age": "no"}, "factors": {"age": {"yes": {"v": [2.5]}}}}
    n.basis = G.NOT_KNOWN
    net.add_node("sign", "Sign", "chance", ("yes", "no"))
    net.add_arc("dm", "sign")
    net.nodes["sign"].table = np.array([[0.7, 0.3], [0.1, 0.9]])
    net.touch_structure()
    return net


def test_people_get_the_same_answers_as_one_at_a_time():
    """Predicting many people at once draws at random what is not known about them, and leaves out the same things."""
    net = crowd_net()
    assert G.assumed(net, {})["bmi"]["kind"] == "do"
    cols, many = ["bmi", "osa", "age", "sign"], list(itertools.product([0, 1, -1], repeat=4))
    data = {c: np.array([r[k] for r in many]) for k, c in enumerate(cols)}
    got, error = P.Crowd(net, "dm").chances(data, len(many), draws=20_000, most=40_000)
    seen = 0
    for r, v, e in zip(many, got[:, 0], error[:, 0]):
        ev = {c: YES if s == 0 else NO for c, s in zip(cols, r) if s >= 0}
        want = answers(net, ev)["dm"]
        if np.isnan(want):                              # (a finding whose way there is barred: the test asks for the best guess it can give)
            continue
        assert v == pytest.approx(want, abs=max(5 * e, 1e-9)), ev
        seen += 1
    assert seen > 60


def test_pairs_of_things_are_counted_without_what_is_left_out():
    net = crowd_net()
    drawn = T.Drawn(net, list(net.nodes), draws=200_000)
    assert "bmi" not in drawn.ids                       # nobody knows how common it is, so nothing is said about it
    n, both = drawn.counts()
    for a, b in itertools.combinations(drawn.ids, 2):
        first = answers(net, {})[a]
        then = answers(net, {a: YES})[b]
        if not np.isnan(then):
            assert both[drawn.place[a], drawn.place[b]] / n == pytest.approx(first * then, abs=0.005), (a, b)
    assert both[drawn.place["age"], drawn.place["dm"]] / n == pytest.approx(0.3 * answers(net, {})["dm"], abs=0.005)       # age says nothing yet


def test_which_numbers_matter_most_leaves_the_same_things_out():
    net = crowd_net()
    rows = A.sensitivity(net, "dm")
    assert {r["node"] for r in rows if r["range"] > 1e-9} == {"dm", "osa"}      # nothing of the node that counts as absent, nor of its cause
    known = net.copy()
    known.nodes["bmi"].basis = ""
    known.touch_structure()
    assert {"bmi", "age"} <= {r["node"] for r in A.sensitivity(known, "dm") if r["range"] > 1e-9}


def test_a_check_that_needs_an_arrow_names_it():
    net = triangle(0.2)
    with pytest.raises(ModelError, match="There is no number for Weight → Sleep apnea"):
        O._chance(net, "osa", {"bmi": YES})
    assert O._chance(net, "osa", {}) == pytest.approx(0.2)


@pytest.mark.parametrize("seed", range(30))
def test_the_answer_about_one_node_does_not_need_the_rest(seed):
    """What only counts as absent matters where it lies above the question or a finding, and nowhere else."""
    rng = np.random.default_rng(700 + seed)
    net = yes_no_net(rng, n=8)
    ids = list(net.nodes)
    for k in range(3):
        ev = {str(i): {"kind": str(rng.choice(["hard", "do"])), "state": str(rng.choice(["yes", "no"]))} for i in rng.choice(ids, k, replace=False)}
        whole = net.engine().infer(ev)
        for x in ids:
            one = net.engine().infer(ev, targets={x}, scope="exact")
            assert set(one.marginals) == {x, *ev} | net.ancestors({x, *ev})
            assert one[x] == pytest.approx(whole[x], abs=1e-12, nan_ok=True) and one.log_pe == pytest.approx(whole.log_pe, abs=1e-9)


# ------------------------------------------------------------------ what the window says about it

@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def readable(w) -> tuple[list, dict]:
    """(the sentences in a part of the window, its links and buttons)"""
    from PySide6.QtWidgets import QLabel, QPushButton
    return [html.unescape(re.sub("<[^>]+>", "", x.text())) for x in w.findChildren(QLabel)], {b.text(): b for b in w.findChildren(QPushButton)}


def beside(net, nid, ev=None):
    """The note beside a node with these findings. -> (its sentences, its links, where they went)"""
    from dwm.gui.document import Document
    from dwm.gui.knowledge import StandingNote
    doc, went = Document(net), []
    for i, e in (ev or {}).items():
        doc.toggle_evidence(i, net.nodes[i].state_index(e["state"]))
    note = StandingNote(doc, nid, went.append, went.append, lambda: went.append("enter"))
    note.refresh()
    return *readable(note), went


def test_the_note_beside_a_node_says_what_is_left_out(app):
    text, links, went = beside(triangle(0.2), "dm")     # nobody has a number for how weight leads to sleep apnea
    assert text == ["Leaves out: Weight → Sleep apnea. Nobody gave a number for it yet.", "Go to:"]
    links["Weight → Sleep apnea"].click()
    assert went == [("bmi", "osa")]
    text, links, went = beside(triangle(), "dm")        # or for how common the two are
    assert text[0] in ("Assumes: no Weight, no Sleep apnea. Nobody gave a rate for them. Set them to see the difference.",
                       "Assumes: no Sleep apnea, no Weight. Nobody gave a rate for them. Set them to see the difference.")
    links["Weight"].click()
    assert went == ["bmi"] and set(links) == {"Weight", "Sleep apnea"}
    # sleep apnea tells nothing about weight as long as nobody has a number for that
    text, links, went = beside(triangle(0.2), "bmi", {"osa": YES})
    assert text == ["Not known. Weight rests on numbers nobody has given yet.", "It waits for:"]
    links["Weight → Sleep apnea"].click()
    assert went == [("bmi", "osa")]
    assert beside(triangle(0.2, 2.0), "dm")[0] == []    # nothing is missing


def test_the_list_of_gaps_turns_it_off_and_on(app):
    from dwm.gui.document import Document
    from dwm.gui.knowledge import GapsPanel
    doc = Document(triangle(0.2))
    panel = GapsPanel(doc)
    panel.refresh()
    chance = doc.marginal("dm")[0]
    assert panel.absent.isChecked() and doc.standing("dm") == G.ASSUMES and 0.1 < chance < 0.3
    assert panel.table.item(0, 0).text() == "Weight → Sleep apnea" and [g["kind"] for g in panel.rows].count("link") == 1
    panel.absent.click()
    assert doc.net.settings["assume_absent"] is False and doc.standing("dm") == G.UNKNOWN and np.isnan(doc.marginal("dm")).all()
    panel.refresh()
    panel.absent.click()
    assert doc.standing("dm") == G.ASSUMES and doc.marginal("dm")[0] == pytest.approx(chance)


def test_the_words_at_the_pointer(app):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtWidgets import QGraphicsSceneHoverEvent
    from dwm.gui.canvas import NodeItem
    from dwm.gui.mainwindow import MainWindow

    def words(net):
        w = MainWindow(net=net)
        it = next(i for i in w.scene.items() if isinstance(i, NodeItem) and i.nid == "dm")
        box = it.box()
        for y in range(int(box.top()), int(box.bottom())):
            if it.state_row_at(QPointF(box.center().x(), y)) == 0:
                e = QGraphicsSceneHoverEvent(QEvent.Type.GraphicsSceneHoverMove)
                e.setPos(QPointF(box.center().x(), y))
                it.hoverMoveEvent(e)
                break
        text = it.toolTip()
        w.doc.dirty = False
        w.close()
        return text
    assert "\n* Leaves out Weight → Sleep apnea: no number yet" in words(triangle(0.2))
    assert "Leaves out" not in words(triangle(0.2, 2.0))
