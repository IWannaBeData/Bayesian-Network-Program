"""The page of the Playground without a window: what is typed, connected, locked, taken back and laid out."""
import itertools
import json
import random
import time

import numpy as np
import pytest

from dwm.core.logic import BOX_H, BOX_W, ROW, Logic, LogicError, guess_type, neat, norm, read_text


def state(page):
    """Everything that counts on a page, whatever is left over in its arrays."""
    g = page.groups
    return {"nodes": {i: (page.names[i], float(page.x[i]), float(page.y[i]), int(page.group[i]), page.type_of(i), bool(page.locked[i]),
                          bool(page.known[i]), page.origin[i]) for i in page.live().tolist()},
            "links": {(int(page.a[k]), int(page.b[k])): bool(page.sure[k]) for k in page.links().tolist()},
            "groups": {k: tuple(sorted((a, b) for a, b in g[k].items())) for k in page.groups_on()},
            "trios": {(t["c"], frozenset((t["a"], t["b"]))): t["sure"] for t in page.trios if t["on"]},
            "flags": (page.locked_all, page.by_type, page.tidied)}


def check(page):
    """What has to be true of every page, after anything at all."""
    live = set(page.live().tolist())
    pairs = [(int(page.a[k]), int(page.b[k])) for k in page.links().tolist()]
    assert len(set(pairs)) == len(pairs), "an arrow is there twice"
    assert all(a != b and a in live and b in live for a, b in pairs), "an arrow hangs in the air"
    for i in list(live)[:12]:
        assert sorted(page.leads_to(i).tolist()) == sorted(b for a, b in pairs if a == i)
        assert sorted(page.causes(i).tolist()) == sorted(a for a, b in pairs if b == i)
        j = page.find(page.names[i])
        assert j in live and norm(page.names[j]) == norm(page.names[i])
    for t in page.trios:
        if t["on"]:
            legs = [page.link(t["c"], t[e]) for e in "ab"]
            assert min(legs) >= 0 and len({t["a"], t["b"], t["c"]} & live) == 3, "a confounder without its arrows"
            assert not t["sure"] or all(page.sure[k] for k in legs), "a known confounder on a suspected arrow"
    names = {}
    for i in sorted(live):
        names.setdefault(norm(page.names[i]), i)
    assert page._by_name() == names, "what is kept of the names is not what they are"
    kept, page._looped = page.loops(), None
    assert sorted(kept) == sorted(page.loops()), "looking only where something is new misses a circle"
    on = set(page.groups_on())
    assert {int(g) for g in page.group[page.live()] if g >= 0} <= on, "a node in a group that is gone"
    assert all(len(page.members(g)) for g in on), "an empty group"
    for g in on:
        t = page.groups[g]
        ids = page.members(g)
        assert (page.x[ids] >= t["x"] - 0.01).all() and (page.x[ids] + BOX_W <= t["x"] + t["w"] + 0.01).all()
        assert (page.y[ids] >= t["y"] - 0.01).all() and (page.y[ids] + BOX_H <= t["y"] + t["h"] + 0.01).all()


def nothing_covered(page):
    """No box on another, no frame on another, no free box under a frame."""
    ids = page.live()[~page.hidden()[page.live()]]
    rects = [(page.x[i], page.y[i], page.x[i] + BOX_W, page.y[i] + BOX_H) for i in ids if page.group[i] < 0]
    rects += [(x, y, x + w, y + h) for x, y, w, h in (page.frame(g) for g in page.groups_on())]
    for a, b in itertools.combinations(rects, 2):
        assert a[2] <= b[0] + 0.01 or b[2] <= a[0] + 0.01 or a[3] <= b[1] + 0.01 or b[3] <= a[1] + 0.01, (a, b)
    for g in page.groups_on():
        inside = page.members(g)
        for i, j in itertools.combinations(inside.tolist()[:40], 2):
            assert abs(page.x[i] - page.x[j]) >= BOX_W or abs(page.y[i] - page.y[j]) >= BOX_H


def web(n, m, seed=1):
    """A made-up page: n nodes in the order things lead to each other, m arrows."""
    rng = np.random.default_rng(seed)
    page = Logic("web")
    page.add([f"Node {k}" for k in range(n)])
    a, b = np.sort(rng.integers(0, n, (2, m)), axis=0)
    page.connect(np.column_stack((a, b))[a != b])
    return page


# ------------------------------------------------------------------ what is typed

@pytest.mark.parametrize("text, names, links", [
    ("Obesity", ["Obesity"], []),
    ("Obesity, Age > Diabetes > Kidney disease", ["Obesity", "Age", "Diabetes", "Kidney disease"],
     [("Obesity", "Diabetes", True), ("Age", "Diabetes", True), ("Diabetes", "Kidney disease", True)]),
    ("Obesity; Age -> Diabetes", ["Obesity", "Age", "Diabetes"], [("Obesity", "Diabetes", True), ("Age", "Diabetes", True)]),
    ("Stress ?> Diabetes", ["Stress", "Diabetes"], [("Stress", "Diabetes", False)]),
    ("Stress ? > Diabetes", ["Stress", "Diabetes"], [("Stress", "Diabetes", False)]),
    ("Diabetes < Obesity, Age", ["Diabetes", "Obesity", "Age"], [("Obesity", "Diabetes", True), ("Age", "Diabetes", True)]),
    ("Diabetes ← Obesity", ["Diabetes", "Obesity"], [("Obesity", "Diabetes", True)]),
    ("Obesity → Diabetes", ["Obesity", "Diabetes"], [("Obesity", "Diabetes", True)]),
    ("BMI > 30", ["BMI > 30"], []),
    ("BMI >= 30 > Diabetes", ["BMI >= 30", "Diabetes"], [("BMI >= 30", "Diabetes", True)]),
    ("HbA1c <6.5% -> No diabetes", ["HbA1c <6.5%", "No diabetes"], [("HbA1c <6.5%", "No diabetes", True)]),
    ('"Meat, processed" > Diabetes', ["Meat, processed", "Diabetes"], [("Meat, processed", "Diabetes", True)]),
    ("Age 45-64 > Diabetes", ["Age 45-64", "Diabetes"], [("Age 45-64", "Diabetes", True)]),
    ("Low-carb diet", ["Low-carb diet"], []),
    ("obesity, Obesity,  OBESITY ", ["obesity"], []),
    ("Obesity > Obesity", ["Obesity"], []),
    ("Obesity > Diabetes\nobesity ?> diabetes", ["Obesity", "Diabetes"], [("Obesity", "Diabetes", True)]),
    ("Age\nObesity\n\nSmoking", ["Age", "Obesity", "Smoking"], []),
    ("- Age\n• Obesity", ["Age", "Obesity"], []),
    ("Obesity\tDiabetes\nAge\tDiabetes\tmaybe", ["Obesity", "Diabetes", "Age"], [("Obesity", "Diabetes", True), ("Age", "Diabetes", False)]),
    ("Obesity\t\tDiabetes", ["Obesity", "Diabetes"], [("Obesity", "Diabetes", True)]),
    ("> Diabetes", ["> Diabetes"], []),
    ("  ,, ; ", [], []),
    ("", [], []),
])
def test_what_a_typed_line_says(text, names, links):
    got_names, got_links = read_text(text)
    assert got_names == names
    assert sorted(got_links) == sorted(links)


def test_a_typed_line_goes_on_the_page_once():
    page = Logic()
    got = page.write("obesity, Age > Type 2 diabetes > kidney disease")
    assert [page.names[i] for i in got["nodes"]] == ["Obesity", "Age", "Type 2 diabetes", "Kidney disease"]
    assert got["links"] == 3 and got["loop"] == -1 and len(got["new"]) == 4
    again = page.write("AGE > type 2  diabetes")
    assert again["links"] == 0 and not len(again["new"]) and len(page) == 4
    page.write("Stress ?> Type 2 diabetes")
    k = page.link(page.find("stress"), page.find("type 2 diabetes"))
    assert not page.sure[k]
    page.write("Stress > Type 2 diabetes")                      # shown now
    assert page.sure[k] and len(page.links()) == 4
    page.write("Stress ?> Type 2 diabetes")                     # and that stays
    assert page.sure[k]
    assert page.write("Kidney disease > Obesity")["loop"] >= 0  # it may stand there, and is told
    check(page)
    nothing_covered(page)


@pytest.mark.parametrize("typed, kept", [("physical inactivity", "Physical inactivity"), ("pH", "pH"), ("eGFR", "eGFR"), ("hba1c", "hba1c"),
                                         ("BMI", "BMI"), ("éclairs", "Éclairs"), ("c-peptide", "c-peptide"), ("x", "x"), ("  low   income ", "Low income")])
def test_a_typed_name_begins_with_a_capital(typed, kept):
    assert neat(typed) == kept


def test_names_tell_their_type():
    for name, t in (("Smoking", "Social history"), ("Type 2 diabetes", "Diagnoses"), ("Age 45 or older", "Demographics"), ("HbA1c", "Lab work"),
                    ("Family history of diabetes", "Family history"), ("High blood pressure", "Vital signs"), ("Metformin", "Medications")):
        assert guess_type(name) == t, name
    for name, t in (("Vaping", "Social history"), ("Fatty liver", "Diagnoses"), ("South Asian", "Demographics"), ("White rice", "Social history"),
                    ("White blood cells", "Lab work"), ("Acanthosis nigricans", "Signs"), ("Snoring", "Symptoms"), ("Sleep apnea", "Diagnoses")):
        assert guess_type(name) == t, name
    assert guess_type("Quux") == ""


def test_searching_finds_the_closest_first():
    page = Logic()
    page.add(["Gestational diabetes", "Type 2 diabetes", "Diabetes", "Diabetic foot", "Age"])
    names = [page.names[i] for i in page.search("diab")]
    assert names[0] == "Diabetes" and set(names) == {"Diabetes", "Diabetic foot", "Gestational diabetes", "Type 2 diabetes"}
    assert [page.names[i] for i in page.search("2 diab")] == ["Type 2 diabetes"]
    assert page.search("") == [] and page.search("nothing like it") == []
    assert page.search("diab", 2) == page.search("diab")[:2]


# ------------------------------------------------------------------ confounders

def three(sure=True):
    page = Logic()
    c, a, b = page.add(["Age", "High blood pressure", "Type 2 diabetes"]).tolist()
    page.connect([(a, b)])
    return page, c, a, b, page.confound(c, a, b, sure)


def test_a_known_confounder_leads_to_both():
    page, c, a, b, k = three()
    assert page.link(c, a) >= 0 and page.link(c, b) >= 0 and page.sure[page.links()].all()
    assert page.trios_of(a, b) == [k] == page.trios_of(b, a) and page.common_causes(a, b) == [c]
    assert page.confound(c, b, a, True) == k                    # the same one, said the other way round
    page.undo()
    assert not page.trios_on() and page.link(c, a) < 0 and len(page.links()) == 1
    page.redo()
    assert page.trios_on() == [k]
    with pytest.raises(LogicError):
        page.confound(a, a, b)
    check(page)


def test_a_suspected_confounder_is_kept_apart_from_what_is_known():
    page, c, a, b, k = three(False)
    assert not page.sure[page.link(c, a)] and not page.sure[page.link(c, b)] and page.sure[page.link(a, b)]
    assert page.common_causes(a, b) == []
    page.confound(c, a, b, True)
    assert page.trios[k]["sure"] and page.sure[page.links()].all() and len(page.trios_on()) == 1
    page.confound(c, a, b, False)
    assert not page.trios[k]["sure"] and not page.sure[page.link(c, a)]
    check(page)


def test_an_arrow_that_was_there_before_the_confounder_stays_what_it_is():
    page = Logic()
    c, a, b = page.add(["C", "A", "B"]).tolist()
    page.connect([(a, b), (c, b)])
    k = page.confound(c, a, b, False)
    assert page.sure[page.link(c, b)] and not page.sure[page.link(c, a)]
    page.confound(c, a, b, True)
    page.confound(c, a, b, False)
    assert page.sure[page.link(c, b)] and not page.sure[page.link(c, a)]
    page.drop_trio(k)
    assert page.link(c, b) >= 0 and page.link(c, a) < 0         # what it brought along goes with it, and nothing else
    check(page)


def test_two_confounders_can_stand_on_the_same_arrow():
    page = Logic()
    c, a, b, d = page.add(["C", "A", "B", "D"]).tolist()
    page.connect([(a, b), (d, b)])
    k1, k2 = page.confound(c, a, b, True), page.confound(c, d, b, True)
    page.confound(c, a, b, False)
    assert page.sure[page.link(c, b)], "the other known one still needs it"
    page.confound(c, a, b, True)
    page.drop_trio(k1)
    assert page.link(c, b) >= 0 and page.link(c, a) < 0 and page.trios_on() == [k2]
    check(page)


def test_a_confounder_ends_with_one_of_its_arrows():
    for end in ("remove", "turn", "node", "maybe"):
        page, c, a, b, k = three()
        leg = page.link(c, a)
        if end == "remove":
            page.remove(links=[leg])
        elif end == "turn":
            page.turn([leg])
        elif end == "node":
            page.remove([c])
        else:
            page.set_sure([leg], False)
        assert page.trios_on() == ([k] if end == "maybe" else [])
        assert end != "maybe" or not page.trios[k]["sure"]      # only suspected now
        check(page)
        page.undo()
        assert page.trios_on() == [k] and page.trios[k]["sure"]
        check(page)


# ------------------------------------------------------------------ locks

EDITS = {"add": lambda p, i: p.add(["Something new"]), "rename": lambda p, i: p.rename(i, "Another name"), "type": lambda p, i: p.set_type([i], "Outcomes"),
         "delete": lambda p, i: p.remove([i]), "arrow in": lambda p, i: p.connect([(p.find("Smoking"), i)]),
         "delete arrow": lambda p, i: p.remove(links=p.in_links(i)[:1]), "turn": lambda p, i: p.turn(p.in_links(i)[:1]),
         "suspect": lambda p, i: p.set_sure(p.in_links(i)[:1], False), "confound": lambda p, i: p.confound(p.find("Smoking"), p.find("Age"), i),
         "write": lambda p, i: p.write("Something new > Type 2 diabetes")}


def small():
    page = Logic()
    page.write("Obesity, Age > Type 2 diabetes > Kidney disease\nSmoking")
    return page, page.find("Type 2 diabetes")


@pytest.mark.parametrize("what", list(EDITS))
def test_a_locked_page_keeps_its_logic(what):
    page, i = small()
    page.lock()
    was, steps = state(page), len(page._undo)
    with pytest.raises(LogicError):
        EDITS[what](page, i)
    assert state(page) == was and len(page._undo) == steps
    page.lock(on=False)
    EDITS[what](page, i)
    assert state(page) != was
    check(page)


@pytest.mark.parametrize("what", [k for k in EDITS if k != "add"])
def test_a_locked_node_keeps_its_name_its_type_and_what_leads_to_it(what):
    page, i = small()
    page.lock([i])
    was = state(page)
    with pytest.raises(LogicError, match="Type 2 diabetes is locked"):
        EDITS[what](page, i)
    assert state(page) == was
    page.connect([(i, page.find("Smoking"))])                   # what follows from it is about the other one
    page.remove([page.find("Kidney disease")])
    check(page)


def test_nothing_is_connected_with_a_node_that_is_gone():
    g = Logic()
    g.write("Obesity > Diabetes")
    a, b = g.find("Obesity"), g.find("Diabetes")
    c = int(g.add(["Age"])[0])
    g.remove([b])
    was = g.to_dict()
    for edit in (lambda: g.connect([(c, b)]), lambda: g.connect([(c, a), (b, a)]), lambda: g.confound(c, a, b), lambda: g.confound(b, a, c, False)):
        with pytest.raises(LogicError, match="not there any more"):
            edit()
        assert g.to_dict() == was and not g.trios_on()


def test_looking_at_a_locked_page_differently_always_works():
    page, i = small()
    page.lock()
    logic = state(page)["links"]
    page.move([i], 10, 20)
    page.group_by_type()
    page.fold(page.groups_on())
    page.tidy()
    page.suppose([i])
    page.no_groups()
    assert state(page)["links"] == logic and page.locked_all
    check(page)


# ------------------------------------------------------------------ taking back

def by_type(page):
    with page.step("Group by type"):
        page.group_by_type()
        page.tidy()


def random_edit(page, rng):
    """One of all the things that can be done to a page."""
    ids = page.live().tolist()
    links = page.links().tolist()
    some = rng.sample(ids, min(len(ids), rng.randint(1, 5)))
    groups = page.groups_on()
    return [lambda: page.add([f"Thing {rng.randrange(10**6)}" for _ in range(rng.randint(1, 4))], rng.randrange(900), rng.randrange(900)),
            lambda: page.connect([(rng.choice(ids), rng.choice(ids)) for _ in range(rng.randint(1, 5))], rng.random() < 0.8),
            lambda: page.connect([(rng.choice(ids), rng.choice(ids)) for _ in range(3)], [rng.random() < 0.5 for _ in range(3)]),
            lambda: page.confound(*(rng.sample(ids, 3)), rng.random() < 0.5),
            lambda: page.confound(rng.choice(ids), int(page.a[(k := rng.choice(links))]), int(page.b[k]), rng.random() < 0.5),
            lambda: page.drop_trio(rng.choice(page.trios_on())),
            lambda: page.remove(some[:2]),
            lambda: page.remove(links=rng.sample(links, 2)),
            lambda: page.turn([rng.choice(links)]),
            lambda: page.set_sure(rng.sample(links, 2), rng.random() < 0.5),
            lambda: page.rename(some[0], f"Name {rng.randrange(40)}"),
            lambda: page.set_type(some, rng.choice(["Diagnoses", "Lab work", "Something else", ""])),
            lambda: page.lock(some[:1], rng.random() < 0.3),
            lambda: page.lock(some, False),
            lambda: page.make_group(some),
            lambda: page.ungroup(rng.choice(groups)),
            lambda: page.rename_group(rng.choice(groups), f"Frame {rng.randrange(9)}"),
            lambda: page.join_group(some, rng.choice(groups + [-1])),
            lambda: page.fold([rng.choice(groups)], rng.random() < 0.5),
            lambda: by_type(page),
            lambda: page.no_groups(),
            lambda: page.tidy(rng.choice([1.0, 1.75, 2.5])),
            lambda: page.move(some, rng.randrange(-300, 300), rng.randrange(-300, 300)) if not groups else page._shift(rng, groups),
            lambda: page.write(f"Thing {rng.randrange(60)}, thing {rng.randrange(60)} > thing {rng.randrange(60)}", at=(rng.randrange(900), 0)),
            lambda: page.write(f"New {rng.randrange(99)}", some[0], rng.choice(["left", "right"])),
            lambda: page.add([page.names[some[0]]], rng.randrange(900), rng.randrange(900)),
            lambda: page.suppose(some)][rng.randrange(27)]


@pytest.mark.parametrize("seed", range(24))
def test_anything_done_can_be_taken_back_and_done_again(seed):
    rng = random.Random(seed)
    Logic._shift = lambda self, r, groups: self.move((), r.randrange(-300, 300), r.randrange(-300, 300), [r.choice(groups)])
    try:
        page = Logic("random")
        page.write("Obesity, Age > Type 2 diabetes > Kidney disease\nSmoking > Obesity")
        page.forget_history()
        seen = [state(page)]
        for _ in range(140):
            was, steps = state(page), len(page._undo)
            try:
                random_edit(page, rng)()
            except LogicError:
                assert state(page) == was and len(page._undo) == steps, "a refused edit left something behind"
                continue
            except IndexError:                      # nothing there to do it to
                assert state(page) == was
                continue
            except ValueError as e:
                assert "Sample larger" in str(e)
                assert state(page) == was
                continue
            check(page)
            if len(page._undo) > steps:
                page.keep_tidy()                    # which belongs to the step
                check(page)
                assert len(page._undo) == steps + 1
                seen.append(state(page))
            else:
                assert state(page) == was, "it changed something and cannot be taken back"
        assert len(seen) > 60
        for was in reversed(seen[:-1]):
            assert page.undo()
            assert state(page) == was
        assert not page.undo()
        for now in seen[1:]:
            assert page.redo()
            assert state(page) == now
        assert not page.redo()
        check(page)
        copy = Logic.from_dict(json.loads(json.dumps(page.to_dict())))
        check(copy)
        assert copy.to_dict() == page.to_dict()
    finally:
        del Logic._shift


def test_a_step_that_fails_leaves_nothing_behind():
    page, i = small()
    page.lock([i])
    was = state(page)
    with pytest.raises(LogicError):
        with page.step("Several things"):
            page.add(["One", "Two"])
            page.connect([(page.find("One"), page.find("Two"))])
            page.rename(i, "Something else")
    assert state(page) == was and page.find("One") == -1 and not page._depth and page._open is None
    page.add(["One"])
    check(page)


def test_only_the_last_steps_are_kept():
    page = Logic()
    page.add(["A"])
    for k in range(700):
        page.move([0], 1, 0)
    assert len(page._undo) == 500
    while page.undo():
        pass
    assert page.x[0] == 200.0
    page.move([0], 1, 0)
    assert not page.can_redo()


# ------------------------------------------------------------------ what follows from the arrows

def test_circles_are_found():
    """Whatever was connected, turned, suspected or taken away since the last time one looked."""
    rng = random.Random(4)
    for _ in range(120):
        n = rng.randint(2, 9)
        page = Logic()
        page.add([str(k) for k in range(n)])
        for _turn in range(6):
            for _k in range(rng.randint(1, 3)):
                links = page.links().tolist()
                what = rng.randrange(5)
                if what < 2 or not links:
                    pairs = {(rng.randrange(n), rng.randrange(n)) for _ in range(rng.randint(1, 2 * n))}
                    page.connect(pairs, [rng.random() < 0.85 for _ in pairs])
                elif what == 2:
                    page.remove(links=rng.sample(links, min(len(links), 3)))
                elif what == 3:
                    page.set_sure(rng.sample(links, min(len(links), 3)), rng.random() < 0.7)
                else:
                    page.undo()
            sure = {(int(page.a[k]), int(page.b[k])) for k in page.links() if page.sure[k]}
            reach = {i: {i} for i in range(n)}
            for _k in range(n):
                for i in range(n):
                    reach[i] |= {b for a, b in sure if a in reach[i]}
            inside = {(a, b) for a, b in sure if a in reach[b]}
            assert {(int(page.a[k]), int(page.b[k])) for k in page.loop_links()} == inside
            a, b = rng.randrange(n), rng.randrange(n)
            assert page.closes_loop(a, b) == (a == b or a in reach[b])


def separated(n, arrows, i, j, known) -> bool:
    """The textbook way: two nodes tell nothing about each other when what is known cuts them apart in the drawing of their
    ancestors, with the causes of each node joined and the arrows without a direction."""
    keep = {i, j} | set(known)
    while True:
        more = {a for a, b in arrows if b in keep} - keep
        if not more:
            break
        keep |= more
    edges = {frozenset((a, b)) for a, b in arrows if a in keep and b in keep}
    for c in keep:
        edges |= {frozenset(p) for p in itertools.combinations([a for a, b in arrows if b == c], 2)}
    seen, front = {i}, [i]
    while front:
        x = front.pop()
        for y in range(n):
            if y not in seen and y not in known and frozenset((x, y)) in edges:
                seen.add(y)
                front.append(y)
    return j not in seen


def test_what_tells_something_about_what():
    rng = random.Random(8)
    for _ in range(250):
        n = rng.randint(2, 8)
        page = Logic()
        page.add([str(k) for k in range(n)])
        arrows = {(a, b) for a in range(n) for b in range(a + 1, n) if rng.random() < 0.35}
        page.connect(arrows)
        page.connect([(a, b) for a in range(n) for b in range(n) if rng.random() < 0.05 and (a, b) not in arrows], False)
        known = [k for k in range(n) if rng.random() < 0.25]
        if known:
            page.suppose(known, True)
        i = rng.randrange(n)
        told = page.tells(i)
        others = [k for k in known if k != i]
        for j in range(n):
            if j != i and j not in known:
                assert told[j] == (not separated(n, arrows, i, j, others)), (arrows, known, i, j)
        assert not told[i] and not told[known].any()


# ------------------------------------------------------------------ places

def test_tidy_runs_from_left_to_right():
    page = web(60, 90, 3)
    page.tidy()
    links = page.links()
    assert (page.x[page.b[links]] >= page.x[page.a[links]] + BOX_W).all()
    assert np.allclose((page.y[:60] / ROW) % 0.5, 0)            # on common rows, or half way between two
    nothing_covered(page)


def test_a_fan_stands_in_one_column():
    page = Logic()
    page.write(", ".join(f"Cause {k}" for k in range(12)) + " > Type 2 diabetes")
    page.tidy()
    t = page.find("Type 2 diabetes")
    others = np.setdiff1d(page.live(), [t])
    assert len(set(page.x[others].tolist())) == 1 and page.x[t] > page.x[others[0]] + BOX_W
    assert page.y[others].min() < page.y[t] < page.y[others].max()


def test_by_type_puts_everything_in_frames():
    page = Logic()
    page.write("Obesity, Smoking, Stress, Alcohol, Age 45 or older, Male, HbA1c, Triglycerides, High blood pressure > Type 2 diabetes")
    page.group_by_type()
    page.tidy()
    names = {page.groups[g]["name"]: {page.names[i] for i in page.members(g)} for g in page.groups_on()}
    assert names["Social history"] == {"Smoking", "Stress", "Alcohol"} and "Demographics" in names and "Lab work" in names
    assert page.group[page.find("Type 2 diabetes")] < 0, "what the page is about stands by itself"
    nothing_covered(page)
    got = page.write("Vaping > Type 2 diabetes")                # a newcomer goes where it belongs
    page.file(got["new"])
    assert page.members(next(g for g in page.groups_on() if page.groups[g]["name"] == "Social history"))[-1] == got["new"][0]
    check(page)
    nothing_covered(page)
    page.fold(page.groups_on())
    page.tidy()
    nothing_covered(page)
    page.fold(page.groups_on(), False)
    nothing_covered(page)
    page.no_groups()
    assert not page.groups_on() and not page.by_type
    check(page)


KINDS = ["Social history", "Medications", "Demographics", "Lab work", "Diagnoses", "Vital signs", "Medical history", "My own", ""]


def first_layer(rng, n, follow=0):
    """Many things of all types that lead to one, some that follow from it, and a few arrows among them."""
    page = Logic("layer")
    page.add(["The outcome"], kinds=["Diagnoses"])
    few = rng.sample(KINDS, rng.randint(1, len(KINDS)))
    page.add([f"Cause {k}" for k in range(n)], kinds=[rng.choice(few) for _ in range(n)])
    page.add([f"Effect {k}" for k in range(follow)], kinds=[rng.choice(["Complications", "Outcomes", ""]) for _ in range(follow)])
    page.connect([(k, 0) for k in range(1, n + 1)], [rng.random() < 0.9 for _ in range(n)])
    page.connect([(0, k) for k in range(n + 1, n + 1 + follow)])
    page.connect([tuple(rng.sample(range(1, n + 1), 2)) for _ in range(rng.randint(0, 3) if n > 12 else 0)])
    return page


def lane(page):
    """The height at which everything runs to what the page is about."""
    return float(page.y[page.center()]) + BOX_H / 2


def test_frames_stand_in_the_order_of_a_note():
    page = Logic()
    page.write(", ".join(f"{t} {k}" for t in ("Smoking", "HbA1c", "Male", "Statins") for k in range(9)) + " > Type 2 diabetes")
    by_type(page)
    for shape in (0.8, 1.2, 1.75, 2.6):             # first those over the lane, then those below it, each from left to right
        page.tidy(shape)
        order = sorted(page.groups_on(), key=lambda g: (page.groups[g]["y"] > lane(page), page.groups[g]["x"], page.groups[g]["y"]))
        assert [page.groups[g]["name"] for g in order] == ["Demographics", "Lab work", "Medications", "Social history"]


@pytest.mark.parametrize("seed", range(12))
def test_a_page_by_type_keeps_itself_in_order(seed):
    """Whatever comes, goes or gets another type: nothing covers anything, what the page is about stays in its place, and one
    undo takes back the change and everything that made room for it."""
    rng = random.Random(seed)
    page = first_layer(rng, rng.randint(3, 60), rng.choice([0, 0, 4]))
    with page.step("Group by type"):
        page.group_by_type()
        page.tidy(rng.choice([1.2, 1.75, 2.4]))
    nothing_covered(page)
    for k in range(40):
        was, at = state(page), (float(page.x[0]), float(page.y[0]))
        what = rng.randrange(6)
        others = [i for i in page.live().tolist() if i]
        if what < 3:
            page.write(f"Newcomer {k} > The outcome")
            page.set_type([page.find(f"Newcomer {k}")], rng.choice(KINDS))
            was = None
        elif what == 3 and len(others) > 3:
            page.remove(rng.sample(others, 2))
        elif what == 4:
            page.set_type(rng.sample(others, min(3, len(others))), rng.choice(KINDS))
        elif page.groups_on():
            page.fold([rng.choice(page.groups_on())], rng.random() < 0.5)
        if page.center() != 0:
            break
        assert page.keep_tidy() and page.center() == 0
        assert (float(page.x[0]), float(page.y[0])) == pytest.approx(at)
        check(page)
        nothing_covered(page)
        frames = [page.frame(g) for g in page.groups_on()]
        if len(frames) > 1 and len({round(f[0]) for f in frames if f[0] < page.x[0]}) > 1:      # two shelves: the lane is free
            assert not any(y < lane(page) < y + h for x, y, w, h in frames if x < page.x[0])
        if was is not None and state(page) != was:
            page.undo()
            assert state(page) == was
            page.redo()


def test_what_somebody_moved_stays_there():
    page = Logic()
    page.write("Obesity, Smoking, Stress, Alcohol, Age 45 or older, Male, HbA1c, Triglycerides, High blood pressure > Type 2 diabetes")
    by_type(page)
    assert page.tidied and not Logic().tidied
    page.move([page.find("HbA1c")], 400, 300)
    assert not page.tidied
    at = {i: (float(page.x[i]), float(page.y[i])) for i in page.live().tolist()}
    got = page.write("Vaping > Type 2 diabetes")
    page.file(got["new"])
    assert not page.keep_tidy()
    moved = [page.names[i] for i, was in at.items() if (float(page.x[i]), float(page.y[i])) != was]
    assert set(moved) <= {"Smoking", "Stress", "Alcohol"}, "only the frame it went into makes room"
    page.tidy()
    assert page.tidied and page.keep_tidy()


def test_what_a_small_page_is_about():
    about = lambda text: (lambda p: p.names[p.center()] if p.write(text) and p.center() >= 0 else "")(Logic())       # noqa: E731
    assert about("Obesity > Type 2 diabetes") == ""
    assert about("Obesity, Age > Type 2 diabetes") == "Type 2 diabetes"
    assert about("Obesity, Age, Sex > Type 2 diabetes\nObesity > Age") == "Type 2 diabetes"
    assert about("Obesity > Type 2 diabetes > Kidney disease") == ""            # a chain
    assert about("Type 2 diabetes > Kidney disease, Neuropathy") == "Type 2 diabetes"
    assert about("A > B > C > D > E > F") == ""
    assert about("A, B, C > D > E, F, G") == "D"
    assert about("A, B > C\nD, E > F") == ""


def test_a_frame_over_the_lane_grows_away_from_it():
    page = Logic()
    page.write(", ".join(f"{t} {k}" for t in ("Smoking", "HbA1c", "Male", "Statins") for k in range(6)) + " > Type 2 diabetes")
    by_type(page)
    over = [g for g in page.groups_on() if page.groups[g]["y"] < lane(page)]
    under = [g for g in page.groups_on() if g not in over]
    assert over and under
    was = {g: page.frame(g) for g in page.groups_on()}
    page.move([page.center()], 5, 0)                        # from here on nothing tidies itself
    for g in (over[0], under[0]):
        name = page.names[page.members(g)[0]].rsplit(" ", 1)[0]
        for k in range(20, 23):
            page.file(page.write(f"{name} {k} > Type 2 diabetes")["new"])
        x, y, w, h = page.frame(g)
        assert h > was[g][3]
        assert (y + h == pytest.approx(was[g][1] + was[g][3])) if g in over else y == was[g][1]
    nothing_covered(page)


def test_a_newcomer_leaves_the_lane_free():
    page = Logic()
    page.write(", ".join(f"{t} {k}" for t in ("Smoking", "HbA1c", "Male", "Statins") for k in range(6)) + " > Type 2 diabetes")
    by_type(page)
    page.move([page.find("Male 0")], 0, 0.5)
    for k in range(8):
        got = page.write(f"Thing {k}", page.find("Type 2 diabetes"), "left")
        i = int(got["new"][0])
        assert not page.y[i] < lane(page) < page.y[i] + BOX_H
    nothing_covered(page)


def test_new_things_cover_nothing():
    page = Logic()
    page.write("Obesity, Age > Type 2 diabetes")
    t = page.find("Type 2 diabetes")
    rng = random.Random(2)
    for k in range(60):
        page.write(f"New {k}", t, rng.choice(["left", "right"]))
        if k % 9 == 0:
            c = page.add([f"Third {k}"]).tolist()[0]
            page.confound(c, page.find(f"New {k}"), t, True)
            page.place_third(c, page.find(f"New {k}"), t)
    nothing_covered(page)
    check(page)


def test_nodes_go_from_place_to_place_inside_their_group():
    page = Logic()
    page.add([f"N{k}" for k in range(7)])
    g = page.make_group(range(7), "Frame")
    with page.step("Three columns"):
        page._pack(g, np.arange(7), 3)                      # 0 1 2 | 3 4 5 | 6
    line = lambda: [i for *_xy, i in sorted((page.x[i], page.y[i], i) for i in range(7))]            # noqa: E731
    box, steps = page.frame(g), len(page._undo)
    page.shift_inside([0], 0, -1)
    assert len(page._undo) == steps                         # it is the first already
    for ids, way, want in (([1], (0, 1), [0, 2, 1, 3, 4, 5, 6]), ([1], (0, 1), [0, 2, 3, 1, 4, 5, 6]), ([1], (0, -1), [0, 2, 1, 3, 4, 5, 6]),
                           ([0], (0, -1), [0, 2, 1, 3, 4, 5, 6]), ([0, 2], (0, 1), [1, 0, 2, 3, 4, 5, 6]), ([1], (1, 0), [0, 2, 3, 1, 4, 5, 6]),
                           ([6], (1, 0), [0, 2, 3, 1, 4, 5, 6]), ([6], (-1, 0), [0, 2, 3, 6, 1, 4, 5]), ([6], (0, 1), [0, 2, 3, 1, 6, 4, 5])):
        page.shift_inside(ids, *way)
        assert line() == want and page.frame(g) == box and len(page._undo) == steps + 1, (ids, way)
        check(page)
    page.undo()                                             # all of it is one step
    assert line() == list(range(7))


def test_a_group_makes_room_for_itself():
    page = Logic()
    page.add([f"N{k}" for k in range(30)], [200.0 * (k % 6) for k in range(30)], [ROW * (k // 6) for k in range(30)])
    g = page.make_group([0, 7, 14, 21, 28])
    nothing_covered(page)
    page.join_group([1, 2, 3], g)
    nothing_covered(page)
    page.make_group([4, 5, 11])
    nothing_covered(page)
    check(page)


# ------------------------------------------------------------------ files

def test_a_page_in_a_file_is_the_same_page():
    page = Logic("Mine")
    page.write("Obesity, Age, Stress > Type 2 diabetes > Kidney disease\nPollution ?> Type 2 diabetes")
    page.confound(page.find("Age"), page.find("Obesity"), page.find("Type 2 diabetes"), True)
    page.confound(page.find("Pollution"), page.find("Stress"), page.find("Type 2 diabetes"), False)
    page.remove([page.find("Kidney disease")])
    by_type(page)
    page.make_group([page.find("Stress"), page.find("Pollution")], "Mine")
    page.lock([page.find("Obesity")])
    page.suppose([page.find("Age")])
    page.extra["picks"] = [["Obesity", "Type 2 diabetes", "x"]]
    d = json.loads(json.dumps(page.to_dict()))
    copy = Logic.from_dict(d)
    assert copy.to_dict() == page.to_dict() and not copy.can_undo() and copy.edits == 0
    check(copy)
    assert [copy.names[i] for i in copy.live()] == [page.names[i] for i in page.live()]
    assert copy.groups[int(copy.group[copy.find("Stress")])]["name"] == "Mine"
    assert len(copy.trios_on()) == 2 and bool(copy.locked[copy.find("Obesity")]) and bool(copy.known[copy.find("Age")])


@pytest.mark.parametrize("junk", [
    {}, {"names": []}, {"names": ["A", "A", "", None, 5]}, {"names": ["A", "B"], "x": [1], "y": "no", "type": [0, 99], "group": [3, -8], "types": ["T"]},
    {"names": ["A", "B"], "x": [float("nan"), float("inf")], "y": [1, None]},
    {"names": ["A", "B"], "from": [0, 0, 1, 5, -1, 0], "to": [1, 1, 1, 0, 0, 0], "suspected": [0, 77, -3]},
    {"names": ["A", "B", "C"], "from": [0, 0], "to": [1, 2], "confounders": [{"node": 0, "of": [1, 2]}, {"node": 0, "of": [1]}, {"node": 1, "of": [0, 2]}, {}, 5]},
    {"names": ["A"], "groups": [{"name": "Empty"}, 7, {"x": "far", "w": None}], "locked_nodes": [0, 44], "known": [-1], "extra": 5, "came": 7, "origin": [1]},
    {"names": ["A"], "origin": [["a"]], "came": {"nodes": {"a": "A"}, "links": [["a", "b"], ["a"]]}, "confounders": 9, "groups": None, "types": None},
    {"names": ["A", "B"], "from": ["x"], "to": [0]}, {"names": "Age"}, {"names": ["A", "B"], "from": None, "to": [1], "suspected": "all"},
])
def test_a_file_somebody_wrote_by_hand_does_no_harm(junk):
    page = Logic.from_dict(junk)
    check(page)
    page.tidy()
    page.add(["Something"])
    by_type(page)
    check(page)
    json.dumps(page.to_dict())


# ------------------------------------------------------------------ tens of thousands

def test_tens_of_thousands_of_nodes_make_no_difference():
    """Far below what a person notices on an ordinary computer; the limits here leave room for a slow, busy one."""
    page = web(20_000, 60_000)

    def took(what, *args):
        t = time.perf_counter()
        what(*args)
        return time.perf_counter() - t
    assert took(page.tidy) < 3
    assert took(page.add, ["One more"]) < 0.5
    assert took(page.connect, [(20_000, 5)]) < 0.5
    assert took(page.rename, 20_000, "Another") < 0.5
    assert took(page.search, "node 199") < 0.5
    assert took(page.remove, list(range(100, 3_000))) < 1
    assert took(page.undo) < 0.5
    assert took(page.group_by_type) < 2
    assert took(page.loop_links) < 1
    assert took(lambda: Logic.from_dict(page.to_dict())) < 3
    assert len(page) == 20_001
