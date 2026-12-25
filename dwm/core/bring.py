"""The way between a real network and the page of the Playground.

to_page   the logic of a network: its nodes and what leads to what, and nothing else
follow    what was added to the network since then, added to the page too
offers    the connections a file of papers has, to pick from
fill      the settled logic as a real network, with the real numbers
keep      after an edit in such a network: how common a node is in everybody stays what was said

`fill` works on a copy, so playing never touches a network. A number is only ever carried over: from the network the
page was made from, from another network, or from a study filed on the same connection. Where there is none the node
or arrow is "not known", and the report says so. What the page did not change keeps its numbers to the last digit."""
from __future__ import annotations

import copy
import time
from dataclasses import dataclass, field

import numpy as np

from . import definitions as D
from . import flow as F
from . import gaps as G
from . import linknumbers as K
from . import medical as MD
from . import onepaper as OP
from . import overlap as O
from .layout import free_spot, make_room
from .logic import Logic, LogicError, guess_type, norm
from .merge import _merge_info
from .model import CHANCE, DEF_EFFECTS, DEF_EXPR, DEF_TABLE, Arc, ModelError, Network, Node, unique_id
from .ranking import is_retracted, ranked

KNOWN, SUSPECTED = "Known confounders", "Suspected confounders"     # where an arrow of a real network keeps them
MADE = OP.MADE                              # a setting of a network that was made from a page: only such a one is written again in its place
LISTED = "from_list"                        # another: {box: the name it has in the file its numbers came from}
KIND = "Kind of link"                       # a column of the Connections sheet: Direct, Unclear, Test or score
KINDS = ("direct", "unclear", "test or score")
OTHER_WAY = "About the other direction"     # a column of a study: its arrow was turned around since
NO_FIT = "Does not fit the arrow"           # another: why its number is not one for having the first against not having it ("per 5 km more")
COMPARED = "What was compared"              # another: the two sides of its number in words ("20 a day or more against none")
ONLY = "Only about"                         # another: whom it looked at when that is not everybody ("people over 80")
WAITS = "waits"                             # how common a node with ratios is, until it can be split among its causes
YES = ("yes", "true", "x", "1")             # what somebody writes who only ticks such a column
LARGEST = 4096                              # cells of a table that is made without being asked for
LARGE = 60                                  # from this many nodes on a page is put in groups
SAME = 1e-9                                 # two shares this close are the same one
LONG = 4.0                                  # seconds, at most, in which the shares are looked after when something was changed,
MANY = 1000                                 # and so many of them, at most, where they cannot all be worked out at once


# ------------------------------------------------------------------ a network as logic

def serves(net: Network, nid: str) -> tuple[str, str]:
    """("Stroke", "if smoking") for a box "Stroke (if smoking)" that leads to "Stroke" and nothing else; else (the box, "")."""
    n = net.nodes[nid]
    if not n.name.endswith(")"):
        return nid, ""
    kids = net.children(nid)
    if len(kids) == 1:
        c = net.nodes[kids[0]]
        if n.name.startswith(c.name + " ("):
            return c.id, n.name[len(c.name) + 2:-1]
    return nid, ""


def owners(net: Network) -> dict[str, str]:
    """The box each node belongs to: itself, or X for a box "X (if ...)" that is only there to serve X."""
    out = {}
    for i in net.nodes:
        way = i
        for _ in range(9):
            up = serves(net, way)[0]
            if up == way:
                break
            way = up
        out[i] = way
    return out


def _numberless(net: Network, arcs) -> list:
    """Those of these arrows that change nothing and that nobody marked, so far. The number of an arrow can also stand on the way through a
    box that serves the node it leads to."""
    out = [a for a in arcs if a is not None and a.used and not a.basis and G.without_number(net, a)]
    if out:
        whose = owners(net)
        through = {(p, w) for h, w in whose.items() if h != w for p in net.nodes[h].parents}
        out = [a for a in out if a.key not in through]
    return out


def _parts(whose: dict) -> dict[str, list]:
    """{box: [the box, then those that serve it]}"""
    out = {i: [i] for i, m in whose.items() if m == i}
    for i, m in whose.items():
        if m != i:
            out[m].append(i)
    return out


def called(net: Network) -> dict[str, tuple]:
    """{name: the box with that name, then those that serve it}"""
    out = {}
    for m, ids in _parts(owners(net)).items():
        out.setdefault(norm(net.nodes[m].name), tuple(ids))
    return out


def current(net: Network) -> tuple[dict, set]:
    """What the page needs to know to tell later what is new: ({id: name}, arrows that count and links that may be)."""
    return {i: n.name for i, n in net.nodes.items()}, {k for k, a in net.arcs.items() if a.used or a.maybe}


def _type(net: Network, n) -> str:
    medical = MD.is_on(net)
    return MD.kind(n, medical) or (guess_type(n.name) if medical else "")


def _split(text) -> list[str]:
    return [t for t in (" ".join(p.split()) for p in str(text or "").split(";")) if t]


def only_papers(net: Network) -> bool:
    """A file to pick from: it has connections with papers, and none of them is in a calculation."""
    return bool(net.arcs) and not any(a.used or a.maybe for a in net.arcs.values())


def to_page(net: Network) -> Logic:
    """The logic of a network, tidied, in groups when it is large. Arrows that are for reference only stay behind."""
    page = Logic(net.name)
    whose = owners(net)
    parts = _parts(whose)
    mains = list(parts)
    at = {i: k for k, i in enumerate(mains)}
    page.add([net.nodes[i].name for i in mains], origins=[tuple(parts[i]) for i in mains], kinds=[_type(net, net.nodes[i]) for i in mains])
    pairs, sure = [], []
    for (p, c), a in net.arcs.items():
        x, y = at[whose[p]], at[whose[c]]
        if (a.used or a.maybe) and x != y:
            pairs.append((x, y))
            sure.append(not a.maybe)
    page.connect(pairs, sure)
    for (p, c), a in net.arcs.items():
        x, y = at[whose[p]], at[whose[c]]
        for key, known in ((KNOWN, True), (SUSPECTED, False)):
            for name in _split(a.custom.get(key)) if a.custom and x != y else ():
                z = page.find(name)
                if z >= 0 and z not in (x, y) and page.link(z, x) >= 0 and page.link(z, y) >= 0:
                    page.trios.append({"c": z, "a": x, "b": y, "sure": known, "made": (False, False), "on": True})
    sections = [s for s in net.submodels.values() if not s.parent]
    with page.step("Open"):
        if sections:
            where = {}
            for s in sections:
                inside = [at[n.id] for n in net.nodes_in(s.id, deep=True) if n.id in at]
                if inside:
                    where[s.id] = page._new_group(s.name, 0, 0)
                    page._put("group", inside, where[s.id])
        elif len(mains) >= LARGE:
            page.group_by_type()
        if len(mains) >= LARGE:
            page.fold(page.groups_on())
        page.tidy()
    page.came = current(net)
    page.forget_history()
    return page


def follow(page: Logic, net: Network) -> int:
    """The network was changed in its own window since the page was made: what is new there comes onto the page too, and
    a new name does. The page itself never loses anything this way. -> how many things came"""
    before_names, before_links = page.came or ({}, set())
    names, links = current(net)
    if page.locked_all or (names, links) == (before_names, before_links):
        return 0
    whose = owners(net)
    parts = _parts(whose)
    slot = {o: i for i in page.live().tolist() for o in page.origin[i] if o in net.nodes}
    came = 0
    with page.step("Changes made in the network"):
        fresh = []
        for m, ids in parts.items():
            i = slot.get(m, next((slot[o] for o in ids if o in slot), None))
            if i is None and m not in before_names:
                j = page.find(names[m])
                if j >= 0 and not any(o in net.nodes and norm(before_names.get(o, names[m])) == norm(names[m]) for o in page.origin[j][:1]):
                    i = j                               # drawn here first, or renamed there or here: the same thing
                    for o in page.origin[j]:
                        slot.pop(o, None)
                else:
                    fresh.append(m)
            if i is not None:
                page._set("origin", i, None, tuple(ids))
                slot.update({o: i for o in ids})
                if m in before_names and names[m] != before_names[m] == page.names[i] and page.find(names[m]) < 0 and not page.locked[i]:
                    page._set("names", i, None, names[m])
                    came += 1
        new = page.add([names[m] for m in fresh], origins=[tuple(parts[m]) for m in fresh], kinds=[_type(net, net.nodes[m]) for m in fresh])
        for m, i in zip(fresh, new.tolist()):
            slot.update({o: i for o in parts[m]})
        pairs, sure = [], []
        for p, c in links - before_links:
            x, y = slot.get(p), slot.get(c)
            if x is not None and y is not None and x != y and not page.locked[y]:
                pairs.append((x, y))
                sure.append(not net.arcs[(p, c)].maybe)
        had = len(page.links())
        page.connect(pairs, sure)
        if len(new):
            box = page.bounds(np.setdiff1d(page.live(), new))
            page._stand(new, (0.0, 0.0) if box is None else (box[0], box[3] + 60.0))
        came += len(new) + len(page.links()) - had
    page.came = (names, links)
    return came


# ------------------------------------------------------------------ connections to pick from

@dataclass
class Offer:
    """A connection a file has papers on."""
    where: tuple                # (from, to), the identifiers in that file
    a: str
    b: str
    type: str                   # of the first of the two
    kind: str                   # "Direct", "Unclear", ... as the file says
    line: str                   # the description, in a sentence
    papers: int
    numbers: int                # how many of the papers give a number that can be used
    into: str = ""              # the type of the second


def offers(net: Network) -> list[Offer]:
    """Every connection of the file, sorted by its kind, then by what it starts from, those with most papers first."""
    whose = owners(net)
    out, seen = [], {}
    for (p, c), a in net.arcs.items():
        x, y = whose[p], whose[c]
        if x == y:
            continue
        papers = len({s.citation or s.label() for s in a.sources})
        o = seen.get((x, y))
        if o is None:
            nx, ny = net.nodes[x], net.nodes[y]
            o = seen[(x, y)] = Offer((p, c), nx.name, ny.name, _type(net, nx) or guess_type(nx.name), str(a.custom.get(KIND, "") or "").strip(),
                                     a.description, 0, 0, _type(net, ny) or guess_type(ny.name))
            out.append(o)
        elif papers > o.papers:
            o.where, o.line = (p, c), a.description or o.line
        o.papers = max(o.papers, papers)
        o.numbers = max(o.numbers, sum(1 for s in a.sources if usable(s)))

    def place(o):
        k = o.kind.lower()
        return (KINDS.index(k) if k in KINDS else len(KINDS) if not k else len(KINDS) - 1, MD.place(o.type), -o.papers, o.a.casefold(), o.b.casefold())
    return sorted(out, key=place)


def _column(s, name: str, *empty) -> str:
    """What the file says about a study in one of its own columns. "" for a plain no and for the words that mean nothing there."""
    said = " ".join(str(s.custom.get(name) or "").split())
    return "" if said.casefold() in ("no", "false", "0", "-", "–", *empty) else said


def no_fit(s) -> str:
    """What the file says against the number of this study: it compares something else than the arrow does. "" when it says nothing."""
    return _column(s, NO_FIT)


def compared(s) -> str:
    """What the number of this study compares, in words."""
    return _column(s, COMPARED)


def only_about(s) -> str:
    """The people a study is about when those are not everybody. Their number is not put on everybody unless somebody picks it."""
    whom = _column(s, ONLY, "none", "nothing", "all", "everybody", "everyone", "anybody", "anyone")
    return "some people" if whom.lower() in YES else whom


def usable(s) -> bool:
    """Does this study give a number that an arrow can take as it is? An odds ratio is the same in both directions, a
    relative risk is not."""
    kind, v = K.kind_of(s.measure), s.number()[0]
    return (kind == "odds" or kind == "risk" and not s.custom.get(OTHER_WAY)) and v is not None and 0 < v < np.inf \
        and not no_fit(s) and not is_retracted(s)


def by_itself(s) -> bool:
    """May the number of this study come in without being picked?"""
    return usable(s) and not only_about(s)


def side_by_side(sources, net) -> list:
    """The studies on a connection as one reads them: first those whose number can come in by itself, then those that somebody
    has to pick, then those without a number for the arrow. Among each other they stand in the ranking of `net`."""
    return sorted(ranked(sources, net), key=lambda s: 0 if by_itself(s) else 1 if usable(s) else 2)


def first(studies: list):
    """The study whose number comes in while nobody picked one: one that the file marks as used, else the first that may."""
    return next((s for s in studies if s.used and usable(s)), None) or next((s for s in studies if by_itself(s)), None)


def whose_ranking(net: Network, other: Network | None) -> Network:
    """Papers from a file stand in the order set in the network they go into. Without one there, the order of the file counts."""
    return net if other is None or "ranking" in net.settings else other


def why_not(s) -> str:
    """Why a study is not usable, in a few words for a list. "" when it is."""
    if usable(s):
        return ""
    if is_retracted(s):
        return "retracted"
    if K.kind_of(s.measure) not in ("odds", "risk"):
        return "no single odds, risk or hazard ratio"
    if no_fit(s):
        return no_fit(s) if no_fit(s).lower() not in YES else "does not fit the arrow"
    return "for the other direction" if s.custom.get(OTHER_WAY) and s.number()[0] is not None else "no plain number"


def refused(s) -> str:
    """The same in a sentence: "The paper ..."."""
    if is_retracted(s):
        return "was retracted"
    if K.kind_of(s.measure) not in ("odds", "risk"):
        return f"gives “{s.measure or 'no measure'}”, which an arrow cannot take as it is"
    if no_fit(s):
        return "does not fit the arrow" + (f" ({why_not(s)})" if why_not(s) != "does not fit the arrow" else "")
    return "gives a relative risk for the other direction" if s.custom.get(OTHER_WAY) and s.number()[0] is not None else "gives no plain number"


def _turn(s):
    """The arrow of this study was turned around."""
    if not s.custom.pop(OTHER_WAY, None):
        s.custom[OTHER_WAY] = "yes"


def paper_key(s) -> str:
    """Which study it is, whenever the file is read again."""
    return "|".join(norm(t) for t in (s.citation or s.label(), s.measure, s.value, s.location))


def _marks(mine, theirs) -> str:
    """Mark those studies as used that are used there. -> the identifier, here, of the one the number comes from"""
    used = {paper_key(s) for s in theirs.sources if s.used}
    first = theirs.source_by_uid(theirs.basis_from) if theirs.basis_from else None
    for s in mine.sources:
        s.used = paper_key(s) in used
    return next((s.uid for s in mine.sources if first is not None and paper_key(s) == paper_key(first)), "")


def _no_number(arc: Arc):
    """It has none (any more), so no study is marked as the one in use."""
    arc.basis = arc.basis_from = ""
    for s in arc.sources:
        s.used = False


# ------------------------------------------------------------------ the numbers

@dataclass
class Report:
    """What bringing in the numbers came to."""
    ids: dict = field(default_factory=dict)         # node of the page -> its identifier in the network
    kept: int = 0                                   # arrows that have their number from the network the page came from
    copied: list = field(default_factory=list)      # (from, to): with the number they have in the other network
    papers: list = field(default_factory=list)      # (from, to, the paper, whether the person picked it)
    none: list = field(default_factory=list)        # (from, to, why there is no number)
    nodes: list = field(default_factory=list)       # names of the nodes without a number of their own
    changed: list = field(default_factory=list)     # (node, why its numbers could not stay as they were)
    suspected: int = 0
    gone: int = 0                                   # nodes of the network that are not on the page any more
    said: list = field(default_factory=list)        # what was adjusted on the way

    def with_number(self) -> int:
        return self.kept + len(self.copied) + len(self.papers)

    def arrows(self) -> int:
        return self.with_number() + len(self.none)

    def line(self) -> str:
        return how_many(self.with_number(), self.arrows())


def how_many(n: int, k: int) -> str:
    """What bringing in came to, in one sentence: n of k arrows have a number."""
    if not k:
        return "There are no arrows yet, so there are no numbers to bring in."
    if k == 1:
        return "The arrow has a number." if n else "The arrow has no number, so it is marked as not known."
    if n == k:
        return "Both arrows have a number." if k == 2 else f"All {k:,} arrows have a number."
    if not n:
        return f"{'Neither' if k == 2 else 'None'} of the {k:,} arrows has a number, so they are marked as not known."
    return (f"{n:,} of {k:,} arrows have a number; "
            + ("the other one is" if k - n == 1 else f"the other {k - n:,} are") + " marked as not known.")


def circles(page: Logic) -> list[str]:
    """Where arrows lead round in a circle, in words: a real network cannot have that."""
    out = []
    for part in page.loops():
        inside = set(part)
        way = [part[0]]
        while True:                                 # follow arrows inside the circle until a node comes up twice
            nxt = next(int(c) for c in page.leads_to(way[-1]) if int(c) in inside and page.sure[page.link(way[-1], int(c))])
            if nxt in way:
                way = way[way.index(nxt):] + [nxt]
                break
            way.append(nxt)
        out.append(" → ".join(page.names[i] for i in way))
    return out


def fill(page: Logic, base: Network | None = None, other: Network | None = None, picks: dict | None = None,
         again: dict | None = None) -> tuple[Network, Report]:
    """The logic of the page as a real network. The numbers come from `base`, the network the page was made from, and for
    what is new on the page from `other`: a network, or a file of papers. `picks` = {(from, to): paper_key} says which
    paper to use for a connection; without one it is the first in the person's own ranking. `again` holds those that were
    picked since the numbers last came in: only these change an arrow that has its number already."""
    found = circles(page)
    if found:
        raise LogicError("These arrows lead round in a circle, which a network cannot calculate:\n" + "\n".join(found[:5])
                         + "\nTake one of them out, or turn it around.")
    return _Filling(page, base, other, picks or {}, again or {}).run()


class _Filling:
    def __init__(self, page, base, other, picks, again):
        self.page, self.picks, self.again, self.rep = page, picks, again, Report()
        self.net = base.copy() if base is not None else Network(page.name or "Untitled")
        self.among = OP.Everybody(self.net)
        self.has_base = base is not None and bool(base.nodes)
        self.made = self.has_base and bool(self.net.settings.get(MADE))
        self.edited = set(changed(base)[0]) if self.made else set()     # what was changed in the network since its shares were looked after
        self.net.notices = []
        self.other = other
        self.nodes = page.live().tolist()
        self.sure, self.maybe = {}, {}                  # {(from, to): link}
        for ln in page.links().tolist():
            (self.sure if page.sure[ln] else self.maybe)[(int(page.a[ln]), int(page.b[ln]))] = ln
        self.causes = {}
        for a, b in self.sure:
            self.causes.setdefault(b, []).append(a)

    def run(self):
        if self.other is not None and "ranking" in self.other.settings:     # papers go on standing in the order they had in the list
            self.net.settings.setdefault("ranking", copy.deepcopy(self.other.settings["ranking"]))
        if not self.has_base:
            self.net.settings["medical"] = True if any(t in MD.TYPES for t in self.page.kinds) else self.net.settings.get("medical", False)
        self.typed = self.typed_shares() if self.made else {}
        self.moved = set()                              # nodes of the page with other causes or numbers than before
        self.identify()
        slot = {m: i for i, m in self.at.items()}
        self.edited = {slot[self.whose[m]] for m in self.edited if self.whose.get(m) in slot}
        self.take_out()
        self.new_nodes()
        self.names_and_types()
        self.new_shares()
        self.other_papers()
        self.new_arrows()
        self.confounders()
        self.look_over()
        if not self.has_base:                           # so that it opens again the way it was left
            make_room(self.net)
        self.rep.said += [t for t in self.net.notices if t not in self.rep.said]
        self.net.notices = []
        return self.net, self.rep

    # ---- who is who
    def identify(self):
        """Which box of the network each node of the page is: the one it stood for so far, whatever it is called now. But
        when the network or the file of papers knows something else by its name, it is that: numbers go with the name."""
        page, net = self.page, self.net
        whose = self.whose = owners(net)
        mains = {norm(net.nodes[m].name): m for m in dict.fromkeys(whose.values())}
        theirs = {}                                     # what the other network calls its boxes
        if self.other is not None:
            for m in dict.fromkeys(owners(self.other).values()):
                theirs.setdefault(norm(self.other.nodes[m].name), m)
        came, listed = (page.came or ({}, set()))[0], dict(net.settings.get(LISTED) or {})
        name = {i: norm(page.names[i]) for i in self.nodes}
        stood = {i: next((whose[o] for o in page.origin[i] if o in whose), None) for i in self.nodes}
        at, taken = {}, set()

        def match(i, m, fits=True):
            if fits and i not in at and m is not None and m not in taken:
                at[i] = m
                taken.add(m)

        # a box with numbers from a file belongs to the node that has the name it has there
        filed = {m: norm(t) for m, t in listed.items() if m in net.nodes}
        entry = {t: m for m, t in filed.items()}
        for i in self.nodes:
            match(i, stood[i], name[i] == filed.get(stood[i]))
        for i in self.nodes:
            match(i, entry.get(name[i]))
        for i in self.nodes:
            m, now = stood[i], name[i]
            if m is not None:
                was = norm(came.get(m, net.nodes[m].name))
                match(i, m, (now == was or mains.get(now, m) == m) and (now not in theirs or filed.get(m, was if was in theirs else now) == now))
        for i in self.nodes:
            m, now = mains.get(name[i]), name[i]
            match(i, m, now not in theirs or filed.get(m, now) == now)
        self.match = {i: theirs[name[i]] for i in self.nodes if name[i] in theirs}     # what it is in the other network

        number = {whose[i] for i, n in net.nodes.items() if n.basis != G.NOT_KNOWN}
        number |= {whose[i] for k, a in net.arcs.items() if a.used and a.basis != G.NOT_KNOWN for i in k}
        for i in self.nodes:
            m = stood[i]
            if m in number and at.get(i) != m:
                was = came.get(m, net.nodes[m].name)
                self.rep.changed.append((page.names[i], f"it was “{was}” before and has the numbers of its new name now" if i in at or i in self.match
                                         else f"its numbers were about “{listed.get(m, was)}” and did not stay with the new name"))
        free = set(net.nodes)
        for i in self.nodes:
            if i not in at:
                m = self.match.get(i)
                at[i] = m if m is not None and m not in free else unique_id(page.names[i], free)
                free.add(at[i])
        self.at = at
        self.rep.ids = dict(at)
        self.part = self.aligned() if self.other is not None else None
        listed = {m: listed[m] for m in at.values() if m in listed} | {at[i]: page.names[i] for i in self.match if at[i] not in number}
        if listed or LISTED in net.settings:
            net.settings[LISTED] = listed

    def aligned(self) -> Network:
        """A copy of the other network in which everything on the page has the identifier it has here."""
        part = self.other.copy()
        G.flag_blank(part)                                      # an even split that nobody gave is not a number
        want = {m: self.at[i] for i, m in self.match.items() if m != self.at[i]}
        taken = set(part.nodes) | set(self.net.nodes) | set(self.at.values())
        for m, new in list(want.items()):
            if new in part.nodes and new not in want:           # somebody else has that name there: out of the way
                spare = unique_id(new + "_other", taken)
                taken.add(spare)
                part.rename_node(new, spare)
        for m in list(want):                                    # two may swap their names, so by way of a third
            spare = unique_id(m + "_moving", taken)
            taken.add(spare)
            part.rename_node(m, spare)
            want[spare] = want.pop(m)
        for m, new in want.items():
            part.rename_node(m, new)
        mine = set(self.at.values())
        for i in [i for i in part.nodes if i in self.net.nodes and i not in mine]:
            spare = unique_id(i + "_other", taken)              # a box that is something else in the other network
            taken.add(spare)
            part.rename_node(i, spare)
        return part

    # ---- what the page no longer has
    def take_out(self):
        page, net, rep = self.page, self.net, self.rep
        if not self.has_base:
            return
        known, links = page.came or ({}, set())
        slot = {m: i for i, m in self.at.items()}
        before = {i: list(n.parents) for i, n in net.nodes.items()}
        for m in [m for m, w in self.whose.items() if w == m and m not in slot]:
            if m in known:
                rep.gone += 1
                for i in [i for i, w in self.whose.items() if w == m]:
                    self.moved |= {slot[w] for w in (self.whose[c] for c in net.children(i)) if w in slot}
                    net.remove_node(i)
        self.have = {}
        self.turned = {}                                # (from, to) as on the page -> the arrow that pointed the other way
        for (p, c) in list(net.arcs):
            a = net.arcs[(p, c)]
            x, y = slot.get(self.whose[p]), slot.get(self.whose[c])
            if x is None or y is None or x == y:
                continue
            if (x, y) in self.sure:
                if a.used:
                    self.have[(x, y)] = True
            elif (x, y) in self.maybe:
                if a.used:
                    net.set_arc_used(p, c, False)
                    _no_number(a)
                    self.moved.add(y)
                a.maybe = True
                self.have[(x, y)] = True
            elif (a.used or a.maybe) and ((p, c) in links or (y, x) in self.sure or (y, x) in self.maybe):
                if a.maybe and (y, x) in self.maybe:
                    self.have[(y, x)] = True            # a link that may be has no direction
                    continue
                if (y, x) in self.sure or (y, x) in self.maybe:
                    self.turned.setdefault((y, x), a)
                if a.used:
                    self.moved.add(y)
                net.remove_arc(p, c)
        for i, was in before.items():
            n = net.nodes.get(i)
            if n is None or n.kind != CHANCE or n.def_type != DEF_TABLE:
                continue
            lost = [q for q in was if q not in n.parents]
            if lost and n.basis != G.NOT_KNOWN and not K.is_blank(net, i):
                # the table is now an average nobody reported
                n.basis, n.basis_from, n.basis_note = G.GUESS, "", ""
                names = [self.known_name(q) for q in lost]
                rep.changed.append((n.name, f"its table was averaged over {', '.join(names[:3])}, which no longer "
                                            f"lead{'s' if len(names) == 1 else ''} to it, and counts as a guess now"))

    def known_name(self, nid) -> str:
        n = self.net.nodes.get(nid)
        return n.name if n is not None else (self.page.came or ({}, set()))[0].get(nid, nid)

    # ---- what is new on the page
    def new_nodes(self):
        """Make the nodes the network does not have."""
        page, net, part = self.page, self.net, self.part
        self.fresh = [i for i in self.nodes if self.at[i] not in net.nodes]
        if part is not None:
            for k, data in part.blobs.items():
                net.blobs.setdefault(k, data)
            for tag, color in part.tag_colors.items():
                net.tag_colors.setdefault(tag, color)
            their = owners(part)
            their_parts = _parts(their)
        self.partly = {}                                # those whose definition in the other network is for other causes
        whole = []
        for i in self.fresh:
            nid = self.at[i]
            if i not in self.match:
                net.add_node(nid, page.names[i], CHANCE, ("yes", "no")).basis = G.NOT_KNOWN
                continue
            theirs = part.nodes[nid]
            outside = {their[q] for m in their_parts[nid] for q in part.nodes[m].parents if their[q] != nid}
            mine = {self.at[a] for a in self.causes.get(i, ())}
            if outside == mine or not outside:
                whole.append((i, their_parts[nid]))
                if outside:
                    continue
                self.partly[i] = "share"
            else:
                self.partly[i] = "effects" if theirs.def_type == DEF_EFFECTS and len(their_parts[nid]) == 1 else "other"
            n = Node.from_dict(theirs.to_dict())
            n.parents, n.submodel, n.later_of = [], "", ""
            if self.partly[i] != "share":
                n.def_type, n.effects, n.noisy, n.expression, n.param_sources, n.given_even = DEF_TABLE, None, None, "", {}, []
                n.table = n.table_lo = n.table_hi = None
                n.basis, n.basis_from, n.basis_note = G.NOT_KNOWN, "", ""
                for s in n.sources:
                    s.used = False
            net.nodes[nid] = n
            net._children = None
            if n.table is None and n.kind == CHANCE and n.def_type == DEF_TABLE:
                net._reset_table(n)
        # a definition that comes over whole, with the boxes that serve it and the arrows between them
        for i, ids in whole:
            if i in self.partly:
                continue
            for m in ids:
                n = Node.from_dict(part.nodes[m].to_dict())
                n.submodel = ""
                n.later_of = n.later_of if n.later_of in net.nodes or n.later_of in self.at.values() else ""
                net.nodes[m] = n
        net._children = None
        for i, ids in whole:
            if i in self.partly:
                continue
            ok = True
            for m in ids:
                n = net.nodes[m]
                for q in n.parents:
                    ok = ok and q in net.nodes and net.fit_parent_states(n, q, part.nodes[q].state_names)
                    net.arcs[(q, m)] = Arc.from_dict(part.arcs[(q, m)].to_dict()) if (q, m) in part.arcs else Arc(q, m)
            if ok:
                for a in self.causes.get(i, ()):
                    self.rep.copied.append((page.names[a], page.names[i]))
            else:                                       # a cause has other states here: the numbers do not fit it
                for m in ids:
                    n = net.nodes[m]
                    n.def_type, n.effects, n.noisy, n.expression, n.param_sources = DEF_TABLE, None, None, "", {}
                    try:
                        net._reset_table(n)
                    except ModelError:
                        n.def_type, n.effects = DEF_EFFECTS, D.default_effects(net, n)
                    n.basis, n.basis_from = G.NOT_KNOWN, ""
                self.rep.changed.append((page.names[i], "its causes have other states in the other network, so its numbers did not come along"))
                for a in self.causes.get(i, ()):
                    self.rep.none.append((page.names[a], page.names[i], "its states differ from those in the other network"))
        self.whole = {i for i, _ids in whole if i not in self.partly}
        net.touch_structure()
        self.places()

    def places(self):
        """New nodes stand where they stand on the page, in the larger measure of the network's own picture."""
        page, net = self.page, self.net
        if not self.fresh:
            return
        old = [i for i in self.nodes if i not in set(self.fresh)]
        sx, sy = 1.58, 3.3
        if old and self.has_base:
            i = min(old, key=lambda k: page.x[k])
            n = net.nodes[self.at[i]]
            dx, dy = n.x - page.x[i] * sx, n.y - page.y[i] * sy
        else:
            dx = 100.0 - min(float(page.x[i]) for i in self.nodes) * sx
            dy = 80.0 - min(float(page.y[i]) for i in self.nodes) * sy
        for i in self.fresh:
            n = net.nodes[self.at[i]]
            x, y = float(page.x[i]) * sx + dx, float(page.y[i]) * sy + dy
            if old and self.has_base and len(self.fresh) <= 400:
                n.x = n.y = -1e9
                x, y = free_spot(net, x, y)
            n.x, n.y = x, y
            for m in [m for m in net.nodes if m not in self.whose and serves(net, m)[0] == n.id and m != n.id] if i in self.whole else ():
                net.nodes[m].x, net.nodes[m].y = x - 300.0, y

    def names_and_types(self):
        page, net = self.page, self.net
        for i in self.nodes:
            n, name, t = net.nodes[self.at[i]], page.names[i], page.type_of(i)
            if n.name != name:
                for m, w in self.whose.items():         # the boxes that serve it carry its name too
                    if w == n.id and m != n.id and m in net.nodes and net.nodes[m].name.startswith(n.name + " ("):
                        net.nodes[m].name = name + net.nodes[m].name[len(n.name):]
                n.name = name
            if t and t != _type(net, n):
                n.diagnostic_type = t

    def arrow(self, p: str, c: str) -> Arc:
        """p -> c in the calculation. The page has no circles, so none has to be looked for."""
        net = self.net
        a = net.link_between(p, c)
        if a is not None:
            if a.parent != p:
                for s in a.sources:
                    _turn(s)
            del net.arcs[a.key]
            a.parent, a.child, a.maybe, a.found = p, c, False, ""
        else:
            a = Arc(p, c)
        a.used = True
        net.arcs[(p, c)] = a
        net._attach_parent(net.nodes[c], net.nodes[p])
        net._children = None
        return a

    def new_shares(self):
        """Nodes of the network that nobody gave a number, and for which the other network has one now."""
        page, net, part = self.page, self.net, self.part
        self.late = {}                                  # {node of the page: [its share in everybody, from, to]}
        for i, m in self.at.items():
            n = net.nodes[m]
            if n.basis == G.NOT_KNOWN and n.def_type == DEF_EFFECTS and n.effects.get(WAITS):
                self.late[i] = n.effects[WAITS]["share"]
        if part is None:
            return
        fresh = set(self.fresh)
        for i, m in self.at.items():
            n, theirs = net.nodes[m], part.nodes.get(m)
            if i in fresh or i not in self.match or theirs is None or n.basis != G.NOT_KNOWN or theirs.basis == G.NOT_KNOWN \
                    or n.kind != CHANCE or theirs.kind != CHANCE or n.state_names != theirs.state_names or theirs.later_of or n.later_of:
                continue
            if not theirs.parents and theirs.def_type == DEF_TABLE:
                if not n.parents and n.def_type == DEF_TABLE:
                    n.table, n.table_lo, n.table_hi = (None if t is None else np.array(t) for t in (theirs.table, theirs.table_lo, theirs.table_hi))
                elif n.n == 2 and n.def_type == DEF_EFFECTS:
                    self.late[i] = self.share_of(theirs)
                else:
                    continue
            elif n.n == 2 and theirs.def_type == DEF_EFFECTS and (n.def_type == DEF_EFFECTS or not n.parents) and self.their_share(theirs):
                self.late[i] = self.their_share(theirs)
                if n.def_type == DEF_TABLE:
                    t = np.array(n.table, dtype=float)
                    yes = K.outcome(net, m)
                    t[yes], t[1 - yes] = self.late[i][0], 1.0 - self.late[i][0]
                    n.table = t
                    del self.late[i]
            else:
                continue
            _merge_info(n, theirs)
            n.basis, n.basis_from, n.basis_note = theirs.basis, _marks(n, theirs), theirs.basis_note
            n.invalidate()
            net.touch_params(n)
            self.moved.add(i)

    @staticmethod
    def share_of(n) -> list:
        """A two-state node without causes that change it: how common it is, from, to."""
        yes = 1 if D.absent_state(n) == 0 else 0
        v, lo, hi = (None if t is None else float(np.asarray(t, dtype=float).reshape(-1, 2)[0, yes]) for t in (n.table, n.table_lo, n.table_hi))
        return [v] + [t if t is not None and np.isfinite(t) else None for t in (lo, hi)]

    def new_arrows(self):
        page, net, rep = self.page, self.net, self.rep
        have = getattr(self, "have", {})
        rep.suspected = len(self.maybe)
        todo, idle = {}, {a.key for a in _numberless(net, [net.arcs.get((self.at[a], self.at[b])) for a, b in have])}
        for a, b in self.sure:
            if b in self.whole:
                continue
            if (a, b) in have:
                arc = net.arcs.get((self.at[a], self.at[b]))
                if (self.at[a], self.at[b]) in idle:
                    arc.basis = G.NOT_KNOWN
                    rep.none.append((page.names[a], page.names[b], "it makes no difference in the network, and nothing says why"))
                    continue
                if arc is None or arc.basis != G.NOT_KNOWN:
                    rep.kept += 1
                    continue
                if not K.offer(net, arc.parent, arc.child):     # there is something in the numbers that this must not replace
                    rep.none.append((page.names[a], page.names[b], "it is marked as not known in the network"))
                    continue
            todo.setdefault(b, []).append(a)
        # While the shares are worked out, an arrow without a number changes nothing. It is marked as not known again
        # below, and with it everything that rests on it.
        self.open = {k: a for k, a in net.arcs.items() if a.used and a.basis == G.NOT_KNOWN}
        for a in self.open.values():
            a.basis = ""
        some = set(todo) | set(self.late)
        self.among = OP.Everybody(net)
        if self.made:                                   # how common a node is in everybody stays as it was, whatever is new above it
            split = {i for i, m in self.at.items() if (n := net.nodes[m]).kind == CHANCE and n.n == 2 and n.def_type == DEF_EFFECTS}
            self.among.all({self.at[i] for i in split - some - self.moved})
            some |= split
        for b in self.causes_first(some):
            c = net.nodes[self.at[b]]
            if b in todo:
                self.among.forget(c.id)
                self.lead_in(b, todo[b])
            elif b in self.late:
                self.numbers(c, {}, None, self.late[b], {})
            elif c.kind == CHANCE and c.n == 2 and c.def_type == DEF_EFFECTS:
                share = self.kept_share(c) if c.basis != G.NOT_KNOWN else None
                if b not in self.moved and (share is None or abs(self.everybody(c) - share[0]) < SAME) and not (b in self.edited and self.stale(c, share)):
                    continue
                self.numbers(c, {}, None, share, {})
            self.among.forget(c.id)
        for a in self.open.values():
            a.basis = G.NOT_KNOWN
        for (a, b) in self.maybe:
            if (a, b) in have:
                continue
            p, c = self.at[a], self.at[b]
            arc = net.link_between(p, c) or net.arcs.get((c, p))
            if arc is None:
                arc = net.add_maybe(p, c)
            elif not arc.used:
                arc.maybe = True
            else:
                continue
            self.info(arc, arc.parent, arc.child, (a, b))
        net.touch_structure()

    def causes_first(self, some: set) -> list:
        """These nodes of the page, what leads to others before them: a share is worked out from the shares of the causes."""
        out, seen = [], set()
        for i in sorted(some):
            stack = [(i, False)]
            while stack:
                j, back = stack.pop()
                if back:
                    if j in some:
                        out.append(j)
                elif j not in seen:
                    seen.add(j)
                    stack.append((j, True))
                    stack += [(k, False) for k in self.causes.get(j, ()) if k not in seen]
        return out

    def info(self, arc: Arc, p: str, c: str, key: tuple | None = None):
        """The papers, pictures and notes that belong to an arrow: from the other network, and from the arrow that
        pointed the other way before."""
        there = self.part.arcs if self.part is not None else {}
        for a in (there.get((p, c)), there.get((c, p)), getattr(self, "turned", {}).get(key)):
            if a is None:
                continue
            fresh = {s.uid for s in arc.sources}
            _merge_info(arc, a)
            for s in arc.sources:
                if s.uid not in fresh:
                    s.used = False
                    if a.parent != p:
                        _turn(s)
            for k in ("description", "notes", "relation", "confounding", "status", "grade"):
                if getattr(a, k, "") and not getattr(arc, k, ""):
                    setattr(arc, k, getattr(a, k))

    def lead_in(self, b: int, causes: list):
        """New arrows into one node, and what numbers there are for them."""
        page, net, part, rep = self.page, self.net, self.part, self.rep
        c = net.nodes[self.at[b]]
        parents = [self.at[a] for a in causes]
        names = {self.at[a]: page.names[a] for a in causes}
        blank = c.kind == CHANCE and (G.bare(net, c) or K.is_blank(net, c.id))
        share = self.late.get(b)                        # how common it is in everybody, when somebody said so
        if c.kind == CHANCE and c.n == 2 and c.def_type == DEF_TABLE and not blank and OP.form(net, c.id) == "share":
            share = self.share_of(c)
        theirs = part.nodes.get(c.id) if part is not None and b in self.match else None
        if theirs is not None and self.partly.get(b) == "effects":
            share = self.their_share(theirs)
        joining = [p for p in parents if p not in c.parents]
        cells = c.n * int(np.prod([float(net.nodes[p].n) for p in list(c.parents) + joining])) if c.kind == CHANCE else 0
        if c.kind == CHANCE and (blank or share is not None) and not c.parents and (c.n == 2 or cells > LARGEST):
            waits = (c.effects or {}).get(WAITS)
            c.def_type, c.effects = DEF_EFFECTS, D.default_effects(net, c, "odds")
            c.table = c.table_lo = c.table_hi = None
            c.param_sources = {}
            if waits:
                c.effects[WAITS] = waits
            if share is not None:
                self.start(c, share[0])
        elif c.kind == CHANCE and c.def_type == DEF_TABLE and joining and cells > LARGEST:
            gap = D.conversion_gap(net, c, DEF_EFFECTS)
            if gap is not None and gap < 0.0005:
                net.set_def_type(c.id, DEF_EFFECTS)
            else:                                       # its table has no room for one more: filed, but not counted
                for a, p in zip(causes, parents):
                    if p in joining:
                        arc = net.arcs.get((p, c.id)) or net.add_arc(p, c.id, used=False)
                        self.info(arc, p, c.id, (a, b))
                        _no_number(arc)
                        arc.maybe, arc.basis = False, G.NOT_KNOWN
                        why = f"the table of {c.name} has no room for another cause, so the arrow is for reference only"
                    else:
                        why = "no paper with a number for it"
                    rep.none.append((names[p], c.name, why))
                return
        ready = {}
        for a, p in zip(causes, parents):
            arc = self.arrow(p, c.id) if p in joining else net.arcs[(p, c.id)]
            self.info(arc, p, c.id, (a, b))
            _no_number(arc)
            self.open[(p, c.id)] = arc
            ready[p] = arc
        net.touch_structure()
        c.invalidate()
        if c.kind != CHANCE:
            return
        done, why = self.numbers(c, ready, theirs, share, names)
        for p in parents:
            if p not in done:
                rep.none.append((names[p], c.name, why.get(p, "no paper with a number for it")))

    def their_share(self, theirs) -> list | None:
        """How common a node is in the other network with nothing entered."""
        try:
            v = K.shares_of(self.part, theirs.id)[K.outcome(self.part, theirs.id)]
        except (ModelError, KeyError):
            return None
        return [float(v), None, None] if v == v and 0 < v < 1 else None

    def start(self, c, chance: float):
        v = chance if K.outcome(self.net, c.id) == 0 else 1.0 - chance
        c.effects["baseline"] = [v, D.leftover(v)]
        c.invalidate()

    def numbers(self, c, arrows: dict, theirs, share, names) -> tuple[set, dict]:
        """Numbers on the new arrows into c: what the other network calculates with, else the chosen paper's. `share` is how
        common c is in everybody; None leaves it as it is. -> (the arrows that have one now, {the others: why not})"""
        net, rep = self.net, self.rep
        done, why = set(), {}
        if c.n != 2:
            return done, {p: f"{c.name} has {c.n} states, so it has to be said which one the number is about" for p in arrows}
        ratios, papers = {}, {}                         # {cause: (kind, {its state: (value, from, to)}, the paper, state it is compared with)}
        for p, arc in arrows.items():
            q = net.nodes[p]
            f = ((theirs.effects or {}).get("factors") or {}).get(p) if theirs is not None and theirs.def_type == DEF_EFFECTS else None
            if f and net.nodes[p].state_names == self.part.nodes[p].state_names and theirs.state_names == c.state_names:
                scale = theirs.effects.get("scale", "odds")
                ratios[p] = (scale, {s: tuple(None if d.get(k) is None else float(np.atleast_1d(d[k])[0]) for k in ("v", "lo", "hi"))
                                     for s, d in f.items() if d.get("v") is not None}, None, (theirs.effects.get("ref") or {}).get(p))
                continue
            s, picked = self.paper(arc, names[p], c.name)
            if s is None:
                why[p] = picked
            elif q.n != 2:
                why[p] = f"{q.name} has {q.n} states, so it has to be said which one the number is about"
            else:
                ratios[p] = (K.kind_of(s.measure), {q.states[K.present_state(net, p)].name: s.number()}, s, None)
                papers[p] = (s, picked)
        again = self.from_papers(c, arrows) if self.made else {}
        if share is None and c.def_type == DEF_EFFECTS and c.basis != G.NOT_KNOWN and (ratios or self.made):
            share = self.kept_share(c)
            if share is not None and not ratios and not again and abs(self.everybody(c) - share[0]) < 1e-9:
                return done, why
        if not ratios and not again:
            if share is not None:
                self.settle(c, share)
            return done, why
        active = [q for q in c.parents if q not in arrows and q not in again and F.matters(net, c.id, q)]
        if c.def_type != DEF_EFFECTS:
            # it has numbers of its own in another form: they only move over when that changes nothing
            if c.def_type == DEF_EXPR or c.param_sources or not K.offer(net, next(iter(ratios)), c.id):
                for p in ratios:
                    why[p] = f"{c.name} has {'an equation' if c.def_type == DEF_EXPR else 'numbers'} of its own that a ratio cannot be added to"
                return done, why
            if K.is_blank(net, c.id):
                c.def_type, c.effects = DEF_EFFECTS, D.default_effects(net, c, "odds")
                c.table = c.table_lo = c.table_hi = None
                net.touch_structure()
                c.invalidate()
            else:
                net.set_def_type(c.id, DEF_EFFECTS)
        was = c.effects.get("scale", "odds")
        ratios = {**again, **ratios}
        out = {}                                        # {cause: why its number does not fit}
        known = share is not None or c.basis != G.NOT_KNOWN
        first = f"first say how common {c.name} is"

        def drop(p):                                    # at once: the share is split among those that are left
            del ratios[p]
            c.effects.setdefault("factors", {})[p] = {}
            c.invalidate()
        while ratios:
            scale = was if active else self.scale_for(c, ratios, share, known)
            if not known:
                for p in [p for p in ratios if ratios[p][0] != scale]:
                    drop(p)
                    one, others = ("a relative risk", "odds ratios") if scale == "odds" else ("an odds ratio", "relative risks")
                    out[p] = (f"it is {one} among {others}: " if ratios or active else "") + first
            c.effects["scale"] = scale
            bad = self.fit(c, ratios, scale, share)
            if bad is None:                             # the share cannot be split among the causes yet
                known, share, first = False, None, f"the starting chance of {c.name} has to be known first"
                continue
            if not bad:
                break
            out.update(bad)
            for p in bad:
                drop(p)
        for p, reason in out.items():
            if p in arrows:
                why[p] = reason
            else:
                self.lose(p, c, reason)
        if not ratios and share is not None:
            self.settle(c, share)
        turned = sorted(p for p in ratios if ratios[p][0] != scale)
        if turned and (scale != was or any(p in arrows for p in turned)):
            word = "odds ratio" if scale == "odds" else "relative risk"
            rep.said.append(f"{c.name}: {len(turned)} number{'s were' if len(turned) > 1 else ' was'} turned into {'' if len(turned) > 1 else 'the '}"
                            f"{word}{'s' if len(turned) > 1 else ''}, to fit the others. When no other cause is there, "
                            f"{'they make' if len(turned) > 1 else 'it makes'} the same change.")
        for p, (_k, _r, s, _ref) in ratios.items():
            if p not in arrows:
                continue
            arc = arrows[p]
            done.add(p)
            self.open.pop((p, c.id), None)
            if s is None:
                there = self.part.arcs.get((p, c.id))
                arc.basis, arc.basis_from = (there.basis, _marks(arc, there)) if there is not None else ("", "")
                rep.copied.append((names[p], c.name))
            else:
                for s2 in arc.sources:
                    s2.used = s2 is s
                arc.basis, arc.basis_from = G.REPORTED, s.uid
                rep.papers.append((names[p], c.name, s, papers[p][1]))
        net.touch_structure()
        c.invalidate()
        return done, why

    def scale_for(self, c, ratios: dict, share: list | None, known: bool = True) -> str:
        """What the papers' ratios go in as: odds ratios, or relative risks when all of them are."""
        kinds = [r[0] for r in ratios.values()]
        if K.outcome(self.net, c.id) == 1:              # the ratios are kept for the first state, here the one that means "no"
            return "odds"
        if known:
            return "risk" if set(kinds) == {"risk"} and not self.passes(c, ratios, share) else "odds"
        # a ratio can wait for the starting chance, a changed one cannot
        return "risk" if kinds.count("risk") > kinds.count("odds") else "odds"

    def stale(self, c, share: list | None) -> bool:
        """Would the papers in use give other numbers on the arrows into c by now? A ratio that was turned into the kind of its
        neighbors makes the change its paper gives at one starting chance only."""
        net = self.net
        ratios = self.from_papers(c, ()) if self.made and c.basis != G.NOT_KNOWN else {}
        if not ratios:
            return False
        was = c.effects.get("scale", "odds")
        if not any(q not in ratios and F.matters(net, c.id, q) for q in c.parents) and self.scale_for(c, ratios, share) != was:
            return True
        base = K.starting_chance(net, c.id)
        if base is None:
            return False
        if base >= min((1 / max(v[0] for v in r[1].values()) for r in ratios.values() if r[0] == "risk"), default=1.0):
            return True                                 # it takes somebody past 100%
        for p, r in ratios.items():
            now = c.effects["factors"][p]
            for level, f in self.as_factor(c, r, was, base).items() if r[0] != was else ():
                if abs(f["v"][0] - float(np.atleast_1d(now[level]["v"])[0])) > SAME * f["v"][0]:
                    return True
        return False

    def from_papers(self, c, but) -> dict:
        """The ratios c calculates with already, as the papers they come from give them, so that it makes no difference in
        which order papers are brought in. Not among them is what was typed by hand or changed since."""
        net, out = self.net, {}
        if c.def_type != DEF_EFFECTS or c.effects.get("rules"):
            return out
        for p in c.parents:
            arc = net.arcs.get((p, c.id))
            if p in but or arc is None or arc.overlap or (p, c.id) in self.open or net.nodes[p].n != 2:
                continue
            used, now = OP.selected(net, ("arc", p, c.id)), OP.effect_of(net, p, c.id)
            if len(used) != 1 or K.kind_of(used[0].measure) not in ("odds", "risk"):
                continue                                # (a paper that would not be offered can still have been chosen by hand)
            s = used[0]
            kind, number = K.kind_of(s.measure), s.number()
            v = number[0]
            if v is None or not 0 < v < np.inf:
                continue
            level = net.nodes[p].states[K.present_state(net, p)].name
            if (p, c.id) not in self.fresh:
                if len(now) != 1:
                    continue
                level, x = now[0]["level"], now[0]["v"]
                if kind == now[0]["kind"] and number[1] is None and now[0]["lo"] is not None:
                    number = (v, now[0]["lo"], now[0]["hi"])        # the paper gives no range, so this one was typed
                # turned into the kind of its neighbors it lies further from 1 as an odds ratio, nearer as a relative risk
                far = abs(np.log(x)) - abs(np.log(v))
                if kind == now[0]["kind"]:
                    if abs(far) > 0.005 or (x - 1) * (v - 1) < 0:
                        continue
                elif (x - 1) * (v - 1) < 0 or (far if kind == "risk" else -far) < -1e-9:
                    continue
            out[p] = (kind, {level: number}, s, (c.effects.get("ref") or {}).get(p))
        return out

    def lose(self, p: str, c, reason: str):
        """An arrow had a number that no longer fits: it is without one from now on."""
        rep, arc = self.rep, self.net.arcs[(p, c.id)]
        self.open[(p, c.id)] = arc
        _no_number(arc)
        name = self.net.nodes[p].name
        mine = next((r for r in rep.papers if r[:2] == (name, c.name)), None)
        if mine is not None:
            rep.papers.remove(mine)
        else:
            rep.kept -= 1
        rep.none.append((name, c.name, reason))

    def fit(self, c, ratios: dict, scale: str, share: list | None) -> dict | None:
        """Put the ratios on their arrows and, with a `share`, find the starting chance at which everybody together comes
        to it. A ratio of the other kind makes the change its paper gives at that very starting chance, so the two are
        found together. -> {cause: why its number cannot be right}, or None when the share cannot be split yet"""
        net = self.net
        tops = {p: 1 / max(v[0] for v in r[1].values()) for p, r in ratios.items() if r[0] == "risk"}
        top = min(tops.values(), default=1.0)

        def put(base):
            for p, r in ratios.items():
                self.put(c, p, r, scale, None if base is None else min(max(base, 1e-12), min(top, 1.0) * (1 - 1e-9)))
        base = K.starting_chance(net, c.id) if share is None else share[0]
        put(base)
        if share is not None:
            if not self.settle(c, share, put if any(r[0] != scale for r in ratios.values()) else None):
                return None
            base = K.starting_chance(net, c.id)
        if base is not None and base >= top:
            worst = min(tops, key=tops.get)
            return {worst: f"a relative risk of {1 / tops[worst]:.3g} on a starting chance of {base * 100:.3g}% passes 100%"}
        if base is not None and base > 1 - 1e-9 and share is not None:
            self.wait(c, share, (c.basis, c.basis_from, c.basis_note), f"No starting chance of {c.name} gives its share with the numbers on its arrows.")
            return None
        return {}

    def passes(self, c, ratios, share) -> bool:
        """Would relative risks take somebody who has everything past 100%?"""
        chance = share[0] if share is not None else K.starting_chance(self.net, c.id) or 0.0
        for _k, by_state, _s, _r in ratios.values():
            chance *= max([v[0] for v in by_state.values()] + [1.0])
        return chance > 1.0

    def put(self, c, p: str, ratio: tuple, scale: str, base: float | None):
        """One ratio onto an arrow, as an odds ratio or relative risk, whichever its neighbors are."""
        _kind, by_state, _s, ref = ratio
        fs, q = self.as_factor(c, ratio, scale, base), self.net.nodes[p]
        if ref is not None:
            c.effects.setdefault("ref", {})[p] = ref
        elif len(by_state) == 1:
            c.effects.setdefault("ref", {})[p] = q.states[D.absent_state(q)].name
        c.effects.setdefault("factors", {})[p] = fs
        c.invalidate()

    def as_factor(self, c, ratio: tuple, scale: str, base: float | None) -> dict:
        """{state of the cause: what stands on its arrow for this ratio}"""
        kind, by_state, s, _ref = ratio
        turned = K.outcome(self.net, c.id) == 1 and s is not None   # a paper speaks of the outcome being there; the first state here is "no"
        out = {}
        for state, (v, lo, hi) in by_state.items():
            vals = [v, lo, hi] if lo is not None and hi is not None and 0 < lo <= v <= hi and lo < hi else [v]
            if kind != scale:
                vals = [K.convert_ratio(x, base, scale) for x in vals if scale == "risk" or x * base < 1]
            if turned:
                vals = [1 / x for x in ([vals[0], vals[2], vals[1]] if len(vals) == 3 else vals[:1])]
            out[state] = {"v": [float(vals[0])]}
            if len(vals) == 3:
                out[state].update(lo=[float(vals[1])], hi=[float(vals[2])])
        return out

    def reported_share(self, c) -> list | None:
        """How common a node is in everybody, when a paper that is in use says so."""
        used = OP.selected(self.net, ("node", c.id))
        if not used or OP.form(self.net, c.id) != "share":
            return None
        kind = K.kind_of(used[0].measure)
        if kind != "chance" and (kind or "%" not in f"{used[0].measure}{used[0].value}"):
            return None
        v = K.share(used[0])
        return list(v) if v[0] is not None and 0 < v[0] < 1 else None

    def typed_shares(self) -> dict:
        """{node: how common it is in everybody} where a paper does not say so, or no longer: it stays too, whatever leads there."""
        net, out, ask = self.net, {}, []
        for n in net.nodes.values():
            if n.kind == CHANCE and n.n == 2 and n.def_type == DEF_EFFECTS and n.basis != G.NOT_KNOWN:
                v = said_share(net, n)
                if v is None and (n.stays or self.reported_share(n) is None):
                    ask.append(n)
                elif v is not None and 0 < v < 1:
                    out[n.id] = [v, None, None]
        self.among.all({n.id for n in ask})
        for n in ask:
            v = self.share_now(n)
            if v is not None and 0 < v < 1:
                out[n.id] = [v, None, None]
        return out

    def share_now(self, n) -> float | None:
        """How common a node is with nothing entered; None when it rests on a number that nobody gave."""
        try:
            v = self.everybody(n)
        except ModelError:                              # there is a mistake in its numbers, or in those of something above it
            return None
        return v if v == v else None

    def everybody(self, c) -> float:
        """How common a two-state node is now, with nothing entered."""
        v = self.among.now(c.id)
        return v if K.outcome(self.net, c.id) == 0 else 1.0 - v

    def kept_share(self, c) -> list | None:
        """How common a node is in everybody, when that is to stay whatever leads to it."""
        share = self.reported_share(c)
        if self.made:
            said = self.typed.get(c.id)
            return share if share and (said is None or abs(said[0] - share[0]) < SAME) else said
        # in a network that did not come from a page the paper's share may stand for something else
        return None if share is None or abs(self.everybody(c) - share[0]) > 0.0005 else share

    def settle(self, c, share: list, at=None) -> bool:
        """The starting chance at which everybody together comes to `share`; the share waits when there is none yet.
        `at`: see OP.set_share."""
        net = self.net
        waits = (c.effects or {}).get(WAITS) if c.basis == G.NOT_KNOWN else None
        basis = tuple(waits["basis"]) if waits else (c.basis, c.basis_from, c.basis_note)
        net.touch_structure()
        try:
            OP.set_share(net, c.id, *share, at=at, among=self.among)
        except ModelError as e:
            self.wait(c, share, basis, str(e))
            return False
        if c.effects:
            c.effects.pop(WAITS, None)
        c.basis, c.basis_from, c.basis_note = basis if basis[0] != G.NOT_KNOWN else (G.WORKED_OUT, "", "")
        if waits:
            for s in c.sources:
                s.used = s.uid == c.basis_from
        return True

    def wait(self, c, share: list, basis: tuple, why: str):
        """The share of a node cannot be split among its causes yet: it is kept, and the node counts as not known."""
        if c.effects:
            c.effects[WAITS] = {"share": list(share), "basis": list(basis)}
        c.basis, c.basis_from, c.basis_note = G.NOT_KNOWN, "", ""
        for s in c.sources:
            s.used = False
        text = why if c.name in why else f"{c.name}: {why}"
        if text not in self.rep.said:
            self.rep.said.append(text)

    def paper(self, arc: Arc, a: str, b: str):
        """(the study to use, whether it was picked) or (None, why there is none)."""
        mine = [s for s in side_by_side(arc.sources, self.net) if usable(s)]
        key = self.picks.get((norm(a), norm(b)))
        if key:
            s = next((s for s in arc.sources if paper_key(s) == key), None)
            if s is not None:
                return (s, True) if usable(s) else (None, f"the paper you picked {refused(s)}")
        if mine:
            theirs = self.part.arcs.get(arc.key) if self.part is not None else None
            marked = {paper_key(s) for s in theirs.sources if s.used} if theirs is not None else set()
            s = next((s for s in mine if paper_key(s) in marked), mine[0] if by_itself(mine[0]) else None)
            if s is not None:
                return s, False
            whom = only_about(mine[0])
            return None, (f"its paper is only about {whom}. Pick it if that fits" if len(mine) == 1 else
                          f"its papers are only about {whom}. Pick one if that fits" if len({norm(only_about(s)) for s in mine}) == 1 else
                          "each of its papers is only about some people. Pick one that fits")
        if any(s.custom.get(OTHER_WAY) and K.kind_of(s.measure) == "risk" for s in arc.sources):
            return None, "its paper gives a relative risk for the other direction"
        if any(no_fit(s) and K.kind_of(s.measure) in ("odds", "risk") for s in arc.sources):
            return None, "none of its papers has a number that fits the arrow"
        if arc.sources:
            return None, "none of its papers gives an odds ratio, relative risk or hazard ratio"
        return None, "no paper on it"

    def other_papers(self):
        """Another paper was picked for an arrow that has its number already."""
        page, net, rep = self.page, self.net, self.rep
        self.fresh = set()                              # arrows whose number comes from another paper now, and is still to be put in
        for (a, b) in getattr(self, "have", {}):
            key = self.again.get((norm(page.names[a]), norm(page.names[b])))
            p, c = self.at[a], self.at[b]
            arc = net.arcs.get((p, c))
            if not key or arc is None or not arc.used or arc.basis == G.NOT_KNOWN:
                continue
            self.info(arc, p, c)
            s = next((s for s in arc.sources if paper_key(s) == key), None)
            if s is None or s in OP.selected(net, ("arc", p, c)):
                continue
            n = net.nodes[c]
            try:
                if not usable(s):
                    raise ModelError(f"the paper {refused(s)}")
                if self.made and n.def_type == DEF_EFFECTS and n.n == net.nodes[p].n == 2 and not n.effects.get("rules"):
                    for s2 in arc.sources:
                        s2.used = s2 is s
                    arc.basis, arc.basis_from, arc.overlap = G.REPORTED, s.uid, {}
                    self.fresh.add((p, c))
                else:
                    OP.pick(net, ("arc", p, c), s)
                self.moved.add(b)
                rep.papers.append((page.names[a], page.names[b], s, True))
                rep.kept -= 1
            except ModelError as e:
                rep.said.append(f"{page.names[a]} → {page.names[b]} keeps its number: {e}")

    # ---- confounders, and what the whole comes to
    def confounders(self):
        """An arrow says what confounds it. It counts as clean only when the paper adjusted for every known confounder
        and nothing else is suspected."""
        page, net = self.page, self.net
        by_link = {}
        for k in page.trios_on():
            t = page.trios[k]
            by_link.setdefault(frozenset((t["a"], t["b"])), []).append(t)
        slot = {m: i for i, m in self.at.items()}
        for (p, c), a in net.arcs.items():
            x, y = slot.get(p), slot.get(c)
            trios = by_link.get(frozenset((x, y)), []) if x is not None and y is not None else []
            for key, sure in ((KNOWN, True), (SUSPECTED, False)):
                names = "; ".join(sorted(page.names[t["c"]] for t in trios if t["sure"] == sure))
                if names:
                    a.custom[key] = names
                elif key in a.custom:
                    del a.custom[key]
            if trios and a.used:
                used = OP.selected(net, ("arc", p, c))
                open_ = [t for t in trios if not t["sure"] or not used or O.covers(used[0], net.nodes[self.at[t["c"]]])[0] != O.YES]
                a.confounding = "possible" if open_ else "none"

    def look_over(self):
        net, rep = self.net, self.rep
        rep.nodes = [net.nodes[self.at[i]].name for i in self.nodes if net.nodes[self.at[i]].basis == G.NOT_KNOWN]
        net.touch_structure()


# ------------------------------------------------------------------ a share stays

def said_share(net: Network, n) -> float | None:
    """How common a node is said to be in everybody (Node.stays), as long as its own number was not changed since."""
    if not n.stays:
        return None
    now = _own_number(net, n)
    return n.stays[0] if now is not None and abs(now - n.stays[1]) <= SAME * max(abs(now), SAME) else None


def _own_number(net: Network, n) -> float | None:
    """The first state's chance without any cause; None where the chances are not made up like that."""
    try:
        if n.def_type == DEF_EFFECTS:
            return float(D._effects_base(net, n)[0])
        if any(F.matters(net, n.id, p) is not False for p in n.parents):
            return None
        return float(D.cond_dist(net, n, np.zeros((1, len(n.parents)), dtype=np.int64))[0][0])
    except (ModelError, ValueError, TypeError):
        return None


def _prints(net: Network) -> dict:
    """{node: a print of everything its chances depend on, given what leads to it}, to tell what was changed."""
    absent = G.assumed(net, {})
    return {n.id: hash((n.kind, n.def_type, n.basis == G.NOT_KNOWN, absent.get(n.id, {}).get("state"), tuple(n.parents), n.expression,
                        tuple((s.name, s.value, s.lo, s.hi) for s in n.states), repr(n.effects), repr(n.noisy),
                        None if n.table is None else np.asarray(n.table, dtype=float).tobytes())) for n in net.nodes.values()}


def changed(net: Network) -> tuple[set, dict]:
    """(the nodes whose numbers or causes were changed since the shares were last looked after, the prints of all as they are now)"""
    now, was = _prints(net), net.__dict__.get("_looked") or {}
    return {i for i, p in now.items() if was.get(i) != p}, now


def settled(net: Network):
    """All is as it should stay (a file just opened, a step taken back): only what is changed from here on counts."""
    net.__dict__["_looked"] = _prints(net)


def keep(net: Network) -> tuple[set, list[str]]:
    """After an edit in a network that was made from a page: how common a node is in everybody stays what a paper or the person said,
    when something that leads to it has other numbers now, or something else leads to it. Only its chance without any cause moves, as when
    the numbers are brought in. What was changed on the node itself counts from then on.
    An arrow that was drawn without a number is marked as not known.
    -> (the nodes where something was changed for that, what there is to say about it)"""
    if not net.settings.get(MADE) or net.settings.get("assume_absent") is False:
        return set(), []
    return _Keeping(net).run()


class _Keeping(_Filling):
    """The same work without a page: the network is there, and only what no longer adds up is put right."""

    def __init__(self, net):
        self.net, self.rep, self.part, self.made, self.among = net, Report(), None, True, OP.Everybody(net)
        self.open, self.fresh, self.typed = {}, set(), {}

    def run(self) -> tuple[set, list[str]]:
        net = self.net
        edited, now = changed(net)
        if not edited:
            net.__dict__["_looked"] = now
            return set(), []
        first, done = net.__dict__.get("_looked") is None, set()
        for a in _numberless(net, [net.arcs.get((p, i)) for i in edited for p in net.nodes[i].parents]):
            a.basis = G.NOT_KNOWN                       # drawn in the network itself: it waits for its number like any arrow of the page
            done.add(a.child)
        todo, due = edited | net.descendants(edited), []
        for n in (net.nodes[i] for i in net.topological_order() if i in todo):
            two = n.kind == CHANCE and n.n == 2 and not n.later_of
            if two and n.def_type == DEF_EFFECTS and (n.basis != G.NOT_KNOWN or n.effects.get(WAITS)):
                due.append(n)
                continue
            own = _own_number(net, n) if two and n.basis != G.NOT_KNOWN else None
            self.note(n, None if own is None else own if K.outcome(net, n.id) == 0 else 1.0 - own)
        moved, until = [], time.monotonic() + LONG
        if not self.among.all({n.id for n in due}) and len(due) > MANY:
            until = 0.0
        for n in due:
            if time.monotonic() > until:
                settled(net)
                return done, ["This network is too large to look after how common everything is at each change. "
                              "The rest is put right the next time the real numbers are brought in."]
            share, waits = self.share_now(n), n.effects.get(WAITS) if n.basis == G.NOT_KNOWN else None
            if share is None and not waits:             # it rests on a number that nobody gave
                continue
            want, told = list(waits["share"]) if waits else self.wanted(n, first), len(self.rep.said)
            stays = not waits and (want is None or abs(want[0] - share) < SAME)
            old = stays and not first and n.id in edited and self.stale(n, want or [share, None, None])
            if stays and not old:
                self.note(n, share if want is None else want[0])
                continue
            had = n.stays[1] if n.stays else None
            self.put_right(n, want)
            done.add(n.id)
            self.among.forget(n.id)
            if n.basis == G.NOT_KNOWN:
                self.note(n, None)
                if waits:
                    del self.rep.said[told:]            # it waited before: that was said then
            else:
                self.note(n, self.everybody(n) if want is None else want[0])
                if not old:
                    if had is None or not n.stays or abs(n.stays[1] - had) > SAME:
                        moved.append(n)
                elif len(self.rep.said) == told and any(r[0] != n.effects["scale"] for r in self.from_papers(n, ()).values()):
                    kinds = ("odds ratios", "relative risks")
                    self.rep.said.append("The {} on the arrows into {} that stand for {} were worked out again for its new chance without any cause.".format(
                        kinds[n.effects["scale"] == "risk"], n.name, kinds[n.effects["scale"] != "risk"]))
        settled(net)
        return done, self.words(moved)

    def note(self, n, share: float | None):
        """From now on this is how common n is said to be in everybody; None: nobody says so."""
        own = None if share is None else _own_number(self.net, n)
        stays = [] if own is None else [share, own]
        if stays != n.stays:
            n.stays = stays

    def wanted(self, n, first: bool) -> list | None:
        """How common a node is to be in everybody; None: as it is now."""
        said, paper = said_share(self.net, n), None if first else self.reported_share(n)
        if n.stays or first:
            if said is None or not 0 < said < 1:
                return None
            return paper if paper and abs(paper[0] - said) < SAME else [said, None, None]
        return paper

    def kept_share(self, c) -> list | None:
        return None                                     # (without a share the chance without any cause was typed, and that one stays)

    def put_right(self, n, share: list | None):
        arcs = [a for a in self.net.arcs.values() if a.child == n.id]
        was = [(h, copy.deepcopy({k: v for k, v in h.__dict__.items() if k in ("effects", "basis", "basis_from", "basis_note")}),
                [s.used for s in h.sources]) for h in [n, *arcs]]
        try:
            self.numbers(n, {}, None, share, {})
            for a in self.open.values():                # they lost their number just now
                a.basis = G.NOT_KNOWN
        except ModelError:                              # as it was, then; the paper's number is still there to be seen
            for h, d, used in was:
                h.__dict__.update(d)
                for s, u in zip(h.sources, used):
                    s.used = u
            self.net.touch_params(n)
        self.open = {}

    def words(self, moved) -> list[str]:
        out = [f"{a} → {b} is without a number now: {why}." for a, b, why in self.rep.none] + self.rep.said
        if len(moved) == 1:
            n = moved[0]
            out.append(f"{n.name} stays at {n.stays[0] * 100:.3g}% in everybody; without any of its causes it is "
                       f"{(K.starting_chance(self.net, n.id) or 0.0) * 100:.3g}% now.")
        elif moved:
            out.append(f"{moved[0].name} and {len(moved) - 1} more stay as common as they were; what moved is their chances without any cause.")
        return out


def linked(page: Logic, net: Network, ids: dict):
    """From now on the page stands for this network."""
    parts = _parts(owners(net))
    for i, m in ids.items():
        page.origin[i] = tuple(parts.get(m, (m,)))
    page.came = current(net)
