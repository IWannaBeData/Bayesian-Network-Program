"""A network to think with: names, connections, groups and confounders, and no numbers at all.

This is what the Playground shows. Everything lives in plain arrays instead of one object per node, so that tens of
thousands of nodes can be drawn, moved, joined, deleted and brought back without a wait:

    nodes   slot 0 .. n-1: names[], x[], y[], group[], kind[], locked[], alive[], origin[]
    links   slot 0 .. m-1: a[] -> b[], sure[] (a known link, or only a suspected one)
    groups  a frame with a title that keeps its nodes in tidy columns; folded, it is one box
    trios   a confounder c of the link between a and b: c leads to both. Known or suspected.

A slot is never used twice. Deleting only takes the node or link out of the living ones, which is what makes undo
instant and exact: every edit is a list of (what, where, before, after).

Nothing here knows about Qt, and nothing here changes a real network (see core/bring.py for the way back)."""
from __future__ import annotations

import hashlib
import heapq
import re

import numpy as np

from . import medical as MD

BOX_W, BOX_H = 172.0, 28.0          # a node
GAP_X, GAP_Y = 24.0, 10.0           # between two nodes: room for a few lines
ROW = BOX_H + GAP_Y                 # nodes stand on common rows, so that lines can pass between them (core/lanes.py)
PAD, HEAD = 14.0, 34.0              # a group: its margin, and the height of its title
FOLD_W, FOLD_H = 200.0, 48.0        # a group that is folded away
LANE = 120.0                        # between two steps of the flow: room for the arrows
STACK = 30.0                        # between two groups that stand one above the other
HISTORY, HISTORY_BYTES = 500, 400_000_000
FORMAT = 1


def norm(text) -> str:
    return " ".join(str(text or "").split()).casefold()


def natural(text: str) -> tuple:
    """Sorts "Stage 2" before "Stage 10"."""
    return tuple((0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", text.casefold()) if t)


def neat(name: str) -> str:
    """A typed name begins with a capital: "physical inactivity" becomes "Physical inactivity". Names such as eGFR, pH or
    hba1c stay as they were typed."""
    name = " ".join(name.split())
    first = name.split(" ")[0]
    return name[:1].upper() + name[1:] if len(first) > 1 and first.isalpha() and first.islower() else name


_TELLS = (("Diagnoses", r"\b(apnoea|apnea)\b"),
          ("Signs", r"\b(acanthosis|skin tags?|xanthoma\w*|o?edema|rash|hirsutism)\b"),
          ("Family history", r"\b(family history|parents?|mother|father|siblings?|twin)\b"),
          ("Procedures", r"\b(surgery|transplant\w*|\w{3,}(ectomy|plasty))\b"),
          ("Medications", r"\b(metformin|insulin (therapy|treatment|use)|statins?|\w+statin|steroids?|\w*corticoids?|antipsychotics?|thiazides?|"
                          r"\w+ blockers?|\w+gliptins?|\w+gliflozins?|\w+glutide|aspirin|warfarin|antidepressants?|medications?|drugs?)\b"),
          ("Symptoms", r"\b(thirst\w*|\w*uria|urinat\w+|pain|fatigue|tired\w*|nausea|itch\w*|blurred|numb\w*|hunger|headaches?|cough|fever|"
                       r"dizz\w+|short\w* of breath|weakness|insomnia|snor\w+)\b"),
          ("Lab work", r"\b(uric acid|urate|adiponectin|leptin|fetuin|magnesium|selenium|zinc|copper|iron|insulin resistance|homa\S*|alt|ast|ggt|"
                       r"\w+transferase|testosterone|estrogen|shbg|cortisol|vitamins?|\w*protein|creatinine|egfr|white blood cells?|antibod\w+|"
                       r"genotypes?|polymorphisms?|tcf7l2)\b"),
          ("Medical history", r"\b(menopause|menarche|parity|preterm|pregnan\w+|spinal cord injury)\b"),
          ("Demographics", r"\b(marital status|immigra\w+|rural|urban|birth order|country)\b"),
          ("Social history", r"\b(inactiv\w+|sedentary|screen time|television|tv|soda|sugar\w*|sweeteners?|foods?|meat|fish|eggs?|dairy|milk|yogurt|"
                             r"nuts?|fruits?|vegetables?|grains?|rice|tea|coffee|fib(er|re)|education|school\w*|poverty|stress|neighbou?rhood|"
                             r"green space|breast-?feeding|vap(e|ing)|e-?cigarettes?|walking|standing|night shifts?)\b"),
          ("Diagnoses", r"\b(diabetes|disease|syndrome|disorder|cancer|failure|stroke|attack|depression|anxiety|asthma|copd|gout|adhd|nafld|masld|"
                        r"pcos|infection|epilepsy|\w{3,}(itis|osis|pathy|emia|aemia|thyroidism|iasis|phrenia|megaly)|fatty liver|hiv|covid|"
                        r"helicobacter|h\. ?pylori|infertility|dysfunction|cataracts?|hearing loss|dementia|migraines?|cirrhosis|sarcopenia)\b"),
          ("Vital signs", r"\b(grip strength|stature|leg length|muscle mass|lean mass)\b"),
          ("Demographics", r"^(non-hispanic )?(black|white|hispanic|latin[aox]|(south |east |southeast )?asian|african[- ]american|native american|"
                           r"american indian|pacific islander|indigenous)( (people|adults|race|ethnicity|origin|ancestry|descent))?$"))
_TELLS = tuple((t, re.compile(p, re.I)) for t, p in _TELLS)


def guess_type(name: str) -> str:
    """The type a name most likely has ("Smoking": Social history); "" when nothing tells."""
    if _TELLS[0][1].search(name):
        return _TELLS[0][0]
    return MD.sort_out("", name) or next((t for t, rule in _TELLS if rule.search(name)), "")


class LogicError(Exception):
    """An edit that cannot be done, said in words for the person."""


# ------------------------------------------------------------------ what is typed

_SURE = "\x01"
_MAYBE = "\x02"
_TOKENS = re.compile(r"\"([^\"]*)\"|(\?\s*(?:->|=>|→|>)|~>|\?>)|(<-|←)|(->|=>|→)|(>)(?!\s*[=\d])|(<)(?!\s*[=\d])|([,;\n\t]+)|([^\"<>,;\n\t→←?~=-]+|.)")


def read_text(text: str) -> tuple[list[str], list[tuple[str, str, bool]]]:
    """What a typed line or a pasted list says: (every name in the order it came, [(from, to, sure)]).

    "Obesity, Age > Diabetes > Kidney disease" is two causes of one thing that leads to another. "Stress ?> Diabetes"
    is only suspected. "Diabetes < Obesity" reads the other way round. "BMI > 30" stays one name, and so does anything
    in quotation marks. Two columns copied from a spreadsheet are From and To."""
    names: dict[str, str] = {}
    links: dict[tuple[str, str], bool] = {}

    def name(raw: str) -> str | None:
        t = " ".join(raw.replace("\u00a0", " ").split()).strip(" ,;")
        t = re.sub(r"^[-•*·]\s+", "", t)
        if not t:
            return None
        return names.setdefault(norm(t), t)

    for line in re.split(r"\r\n|\r|\n", text or ""):
        cells = [c.strip() for c in line.split("\t")]
        if len([c for c in cells if c]) >= 2 and not re.search(r"->|→|(?<!\d)>(?!\s*[=\d])", line):
            a, b = name(cells[0]), name(next(c for c in cells[1:] if c))
            sure = not any(re.search(r"maybe|suspect|possible|\?", c, re.I) for c in cells[2:])
            if a and b and a != b:
                links[(a, b)] = links.get((a, b), False) or sure
            continue
        sides: list[list[str]] = [[]]
        signs: list[tuple[bool, bool]] = []         # (goes to the right, sure)
        word = ""

        def end():
            nonlocal word
            t = name(word)
            if t is not None and t not in sides[-1]:
                sides[-1].append(t)
            word = ""
        for m in _TOKENS.finditer(line):
            quoted, maybe, back1, sure1, sure2, back2, sep, plain = m.groups()
            if quoted is not None:
                end()
                word = quoted
                end()
            elif sep is not None:
                end()
            elif plain is not None:
                word += plain
            elif not word.strip() and not sides[-1]:
                word += m.group(0)                  # a sign with nothing before it belongs to the name
            else:
                end()
                signs.append((back1 is None and back2 is None, maybe is None))
                sides.append([])
        end()
        for (right, sure), left_names, right_names in zip(signs, sides, sides[1:]):
            for p in left_names if right else right_names:
                for c in right_names if right else left_names:
                    if p != c:
                        links[(p, c)] = links.get((p, c), False) or sure
    return list(names.values()), [(p, c, sure) for (p, c), sure in links.items()]


# ------------------------------------------------------------------ the page

_NODE = {"x": (np.float64, 0.0), "y": (np.float64, 0.0), "group": (np.int32, -1), "kind": (np.int16, -1),
         "locked": (bool, False), "known": (bool, False), "alive": (bool, False)}
_LINK = {"a": (np.int32, 0), "b": (np.int32, 0), "sure": (bool, True), "on": (bool, False)}
_SHAPE = {"alive", "a", "b", "sure", "on"}              # what decides who is connected with whom
_WORDS = {"names", "trios"}                             # and what else the page says
_FILED = {"kind", "group", "groups"}                    # and how it is sorted into frames
KEPT = 3000                                             # so many nodes at most are tidied by themselves
_LOOKS = ("Fold", "Unfold")


class Logic:
    def __init__(self, name: str = ""):
        self.name = name
        self.n = self.m = 0
        for table, cap in ((_NODE, 64), (_LINK, 64)):
            for k, (t, v) in table.items():
                setattr(self, k, np.full(cap, v, dtype=t))
        self.names: list[str] = []
        self.origin: list[tuple] = []           # the ids it stands for in the network it came from, the box itself first
        self.kinds: list[str] = []              # the types there are; kind[i] points into this list
        self.groups: list[dict] = []            # {"name", "x", "y", "w", "h", "folded", "type", "on"}
        self.trios: list[dict] = []             # {"c", "a", "b", "sure", "made": (did it bring c -> a, c -> b), "on"}
        self.locked_all = False                 # the logic is settled: nothing can be changed until it is unlocked
        self.by_type = False                    # newcomers go into the group of their type
        self.tidied = False                     # stands as `tidy` left it: nobody has moved anything since
        self.extra: dict = {}                   # what the window keeps with the page (the list it picks from, the view)
        self.came: tuple[dict, set] | None = None   # {id: name} and the arrows of the network it was made from (see core/bring.py)
        self.rev = 0                            # goes up with every change
        self.shape = 0                          # goes up when something is added, removed or joined
        self.filed = 0                          # goes up when something gets another type or frame, or a frame is folded
        self.edits = 0                          # goes up with every step that is worth saving: folding is only a way to look
        self._told = 0                          # goes up when the page says something else than before
        self._mark = (-1, "")
        self._aspect = 0.0                      # how wide `tidy` made it last time
        self._undo: list[tuple[str, list]] = []
        self._redo: list[tuple[str, list]] = []
        self._open: list | None = None
        self._depth = 0
        self._bytes = 0
        self._near = None
        self._names = None                      # {name as `norm` has it: node}, kept as nodes come, go and are renamed
        self._looped = None                     # the arrows when circles were last looked for, and the nodes in them

    # ---- size
    def __len__(self):
        return int(np.count_nonzero(self.alive[:self.n]))

    def live(self) -> np.ndarray:
        return np.flatnonzero(self.alive[:self.n])

    def links(self) -> np.ndarray:
        return np.flatnonzero(self.on[:self.m])

    def _room(self, table: dict, count: int, more: int):
        cap = len(getattr(self, next(iter(table))))
        if count + more <= cap:
            return
        cap = max(cap * 2, count + more)
        for k, (t, v) in table.items():
            old = getattr(self, k)
            new = np.full(cap, v, dtype=t)
            new[:count] = old[:count]
            setattr(self, k, new)

    # ---- every change goes through one of these two, inside a step
    def _put(self, field: str, where, value):
        """Set part of an array and note what was there."""
        arr = getattr(self, field)
        where = np.atleast_1d(np.asarray(where, dtype=np.int64))
        if not len(where):
            return
        old = arr[where].copy()
        new = np.broadcast_to(np.asarray(value, dtype=arr.dtype), old.shape).copy()
        keep = old != new
        if not keep.any():
            return
        if not keep.all():
            where, old, new = where[keep], old[keep], new[keep]
        arr[where] = new
        self._note(("put", field, where, old, new))

    def _set(self, table: str, i: int, key, value):
        """Set one entry of a list (names, origin) or one field of a group or trio."""
        holder = getattr(self, table)
        old = holder[i] if key is None else holder[i][key]
        if old == value:
            return
        if key is None:
            holder[i] = value
        else:
            holder[i][key] = value
        self._note(("set", table, i, key, old, value))

    def _note(self, entry):
        if self._open is None:
            raise RuntimeError("an edit outside a step")
        self._open.append(entry)
        self._touch(entry)

    def _touch(self, entry):
        self.rev += 1
        self._told += entry[1] in _SHAPE or entry[1] in _WORDS
        self.filed += entry[1] in _FILED
        if entry[0] == "put" and entry[1] in _SHAPE:
            self.shape += 1
            self._near = None
            if entry[1] == "alive":
                self._name_index(entry[2].tolist())
        elif entry[1] == "names":
            self._name_index([entry[2]], entry[4:])

    def step(self, label: str, merge: bool = False):
        """with logic.step("Delete"): ...   everything inside is one step for undo. Steps inside a step belong to it."""
        return _Step(self, label, merge)

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo_label(self) -> str:
        return self._undo[-1][0] if self._undo else ""

    def redo_label(self) -> str:
        return self._redo[-1][0] if self._redo else ""

    def undo(self) -> bool:
        if not self._undo:
            return False
        label, entries = self._undo.pop()
        for e in reversed(entries):
            self._apply(e, back=True)
        self._redo.append((label, entries))
        self.edits += label not in _LOOKS
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        label, entries = self._redo.pop()
        for e in entries:
            self._apply(e, back=False)
        self._undo.append((label, entries))
        self.edits += label not in _LOOKS
        return True

    def _apply(self, e, back: bool):
        if e[0] == "put":
            _w, field, where, old, new = e
            getattr(self, field)[where] = old if back else new
        else:
            _w, table, i, key, old, new = e
            value = old if back else new
            if table == "self":
                setattr(self, key, value)
            elif key is None:
                getattr(self, table)[i] = value
            else:
                getattr(self, table)[i][key] = value
        self._touch(e)

    def _flag(self, key: str, value):
        """Set a field of the page itself (locked, by type)."""
        old = getattr(self, key)
        if old != value:
            setattr(self, key, value)
            self._note(("set", "self", 0, key, old, value))

    def forget_history(self):
        self._undo, self._redo, self._bytes = [], [], 0

    # ---- who is connected with whom
    def _csr(self):
        if self._near is None:
            live = np.flatnonzero(self.on[:self.m])
            out = []
            for frm, to in ((self.a, self.b), (self.b, self.a)):
                order = live[np.argsort(frm[live], kind="stable")]
                ptr = np.concatenate(([0], np.cumsum(np.bincount(frm[live], minlength=self.n)))) if self.n else np.zeros(1, np.int64)
                out.append((ptr.astype(np.int64), to[order].astype(np.int64), order))
            self._near = out
        return self._near

    def out_links(self, i: int) -> np.ndarray:
        """The links that start at a node."""
        ptr, _to, ln = self._csr()[0]
        return ln[ptr[i]:ptr[i + 1]]

    def in_links(self, i: int) -> np.ndarray:
        ptr, _to, ln = self._csr()[1]
        return ln[ptr[i]:ptr[i + 1]]

    def leads_to(self, i: int) -> np.ndarray:
        ptr, to, _ln = self._csr()[0]
        return to[ptr[i]:ptr[i + 1]]

    def causes(self, i: int) -> np.ndarray:
        ptr, to, _ln = self._csr()[1]
        return to[ptr[i]:ptr[i + 1]]

    def links_of(self, ids) -> np.ndarray:
        """Every link that touches one of these nodes."""
        ids = np.atleast_1d(np.asarray(ids, dtype=np.int64))
        if len(ids) == 1:
            return np.unique(np.concatenate((self.out_links(int(ids[0])), self.in_links(int(ids[0])))))
        mine = np.zeros(self.n + 1, dtype=bool)
        mine[ids] = True
        live = self.links()
        return live[mine[self.a[live]] | mine[self.b[live]]]

    def link(self, a: int, b: int) -> int:
        """The link a -> b, or -1."""
        ptr, to, ln = self._csr()[0]
        at = np.flatnonzero(to[ptr[a]:ptr[a + 1]] == b)
        return int(ln[ptr[a] + at[0]]) if len(at) else -1

    def _spread(self, front: np.ndarray, side: int, sure_only: bool) -> np.ndarray:
        """The far ends of every link that leaves the nodes in `front` (0: the way the arrows point, 1: against it)."""
        ptr, to, ln = self._csr()[side]
        first, count = ptr[front], ptr[front + 1] - ptr[front]
        total = int(count.sum())
        if not total:
            return np.zeros(0, np.int64)
        at = np.repeat(first - np.concatenate(([0], np.cumsum(count)[:-1])), count) + np.arange(total)
        return to[at][self.sure[ln[at]]] if sure_only else to[at]

    def steps(self, starts, down: bool = True, sure_only: bool = False, limit: int | None = None) -> np.ndarray:
        """How many arrows away each node is from the nearest start, following the arrows (or going against them);
        -1 where no way leads."""
        far = np.full(self.n, -1, dtype=np.int32)
        front = np.unique(np.atleast_1d(np.asarray(starts, dtype=np.int64)))
        far[front] = 0
        k = 0
        while len(front) and (limit is None or k < limit):
            k += 1
            nxt = self._spread(front, 0 if down else 1, sure_only)
            nxt = np.unique(nxt[far[nxt] < 0])
            far[nxt] = k
            front = nxt
        return far

    def closes_loop(self, a: int, b: int) -> bool:
        """Would a -> b make a loop with the arrows that are there?"""
        return a == b or bool(self.steps([b], True, sure_only=True)[a] >= 0)

    def _between(self, heads: np.ndarray, tails: np.ndarray) -> np.ndarray:
        """True for every node on a way from one of the heads to one of the tails. Looked for from both ends at once: as soon as
        one side comes to an end, the other only matters inside it."""
        seen, front = np.zeros((2, self.n), bool), [np.unique(heads), np.unique(tails)]
        for side in (0, 1):
            seen[side][front[side]] = True

        def go(side, inside=None):
            new = self._spread(front[side], side, True)
            new = np.unique(new[~seen[side][new] if inside is None else ~seen[side][new] & inside[new]])
            seen[side][new] = True
            front[side] = new
        while len(front[0]) and len(front[1]):
            go(0)
            go(1)
        whole = 0 if not len(front[0]) else 1
        other, start = 1 - whole, (tails, heads)[whole]
        front[other] = np.unique(start[seen[whole][start]])
        seen[other] = False
        seen[other][front[other]] = True
        while len(front[other]):
            go(other, seen[whole])
        return seen[other]

    def loops(self) -> list[list[int]]:
        """Groups of nodes that lead back to themselves. (Suspected links do not count.) A circle has a new arrow in it, or it was
        there the last time, so only there it is looked for."""
        on = self.on[:self.m] & self.sure[:self.m]
        a, b = np.where(on, self.a[:self.m], -1).astype(np.int64), np.where(on, self.b[:self.m], -1).astype(np.int64)
        if self._looped is None:
            may = np.ones(self.n, bool)
        else:
            a0, b0, inside = self._looped
            new = on.copy()
            new[:len(a0)] &= (a[:len(a0)] != a0) | (b[:len(a0)] != b0)
            may = self._between(b[new], a[new]) if new.any() else np.zeros(self.n, bool)
            may[inside] = True
        found = self._circles(*(t[on][may[a[on]] & may[b[on]]] for t in (a, b)))
        self._looped = a, b, np.array([i for part in found for i in part], dtype=np.int64)
        return found

    def _circles(self, a: np.ndarray, b: np.ndarray) -> list[list[int]]:
        """The circles that these arrows a -> b make."""
        while len(a):                                   # peel off everything that only leads in or only leads out
            into, out = np.bincount(b, minlength=self.n) > 0, np.bincount(a, minlength=self.n) > 0
            keep = into[a] & out[b]
            if keep.all():
                break
            a, b = a[keep], b[keep]
        if not len(a):
            return []
        near: dict[int, list] = {}
        for p, c in zip(a.tolist(), b.tolist()):
            near.setdefault(p, []).append(c)
        index, low, on, stack, found, count = {}, {}, set(), [], [], 0
        for root in near:                               # Tarjan's method without recursion
            if root in index:
                continue
            work = [(root, iter(near.get(root, ())))]
            index[root] = low[root] = count
            count += 1
            stack.append(root)
            on.add(root)
            while work:
                v, it = work[-1]
                for w in it:
                    if w not in index:
                        index[w] = low[w] = count
                        count += 1
                        stack.append(w)
                        on.add(w)
                        work.append((w, iter(near.get(w, ()))))
                        break
                    if w in on:
                        low[v] = min(low[v], index[w])
                else:
                    work.pop()
                    if work:
                        low[work[-1][0]] = min(low[work[-1][0]], low[v])
                    if low[v] == index[v]:
                        part = []
                        while True:
                            w = stack.pop()
                            on.discard(w)
                            part.append(w)
                            if w == v:
                                break
                        if len(part) > 1:
                            found.append(sorted(part))
        return found

    def loop_links(self) -> np.ndarray:
        """The arrows inside loops."""
        which = np.full(self.n, -1, dtype=np.int64)
        for k, part in enumerate(self.loops()):
            which[part] = k
        live = self.links()
        live = live[self.sure[live]]
        return live[(which[self.a[live]] >= 0) & (which[self.a[live]] == which[self.b[live]])]

    def mark(self) -> str:
        """A few letters that are the same as long as the page says the same: its names, what leads to what, and the confounders,
        wherever they stand and in whatever order they came."""
        if self._mark[0] != self._told:
            ids, links = self.live(), self.links()
            ids = np.array(sorted(ids.tolist(), key=lambda i: self.names[i]), dtype=np.int64)
            rank = np.zeros(self.n + 1, np.int64)
            rank[ids] = np.arange(len(ids))
            h = hashlib.blake2b("\n".join([self.names[i] for i in ids.tolist()]).encode("utf-8"), digest_size=8)
            h.update(np.sort((rank[self.a[links]] * len(ids) + rank[self.b[links]]) * 2 + self.sure[links]).tobytes())
            h.update(repr(sorted((int(rank[t["c"]]), *sorted((int(rank[t["a"]]), int(rank[t["b"]]))), t["sure"]) for t in self.trios if t["on"]))
                     .encode("ascii"))
            self._mark = self._told, h.hexdigest()
        return self._mark[1]

    def tells(self, i: int) -> np.ndarray:
        """What learning this node would tell something about, given the nodes marked as known (d-separation): True for
        every node whose chances could move. Suspected links do not carry anything."""
        n = self.n
        known = self.known[:n] & self.alive[:n]
        informed = self.steps(np.flatnonzero(known), False, True) >= 0 if known.any() else np.zeros(n, bool)
        up, down = np.zeros(n, bool), np.zeros(n, bool)         # arrived from a child, arrived from a cause
        new_up, new_down = np.array([i], dtype=np.int64), np.zeros(0, np.int64)
        up[i] = True
        while len(new_up) or len(new_down):
            pass_on = new_up if not len(new_up) else new_up[~known[new_up] | (new_up == i)]
            through = new_down[~known[new_down]] if len(new_down) else new_down
            meets = new_down[informed[new_down]] if len(new_down) else new_down
            to_up = np.unique(np.concatenate((self._spread(pass_on, 1, True), self._spread(meets, 1, True))))
            to_down = np.unique(np.concatenate((self._spread(pass_on, 0, True), self._spread(through, 0, True))))
            new_up, new_down = to_up[~up[to_up]], to_down[~down[to_down]]
            up[new_up] = True
            down[new_down] = True
        out = (up | down) & ~known
        out[i] = False
        return out

    def common_causes(self, a: int, b: int) -> list[int]:
        """Nodes that lead to both, by one arrow each: every one of them can make the two go together."""
        both = np.intersect1d(self.causes(a), self.causes(b))
        return [int(c) for c in both if c not in (a, b) and self.sure[self.link(int(c), a)] and self.sure[self.link(int(c), b)]]

    # ---- names
    def _by_name(self) -> dict:
        if self._names is None:
            self._names = {}
            names = self.names
            for i in self.live().tolist():
                self._names.setdefault(norm(names[i]), i)
        return self._names

    def _name_index(self, ids: list, texts: tuple | None = None):
        """These nodes came or went, or one is called one of these two texts now and was called the other before."""
        have = self._names
        if have is None:
            return
        if len(ids) > 2000 or len(have) != len(self) - (0 if texts else sum(1 if self.alive[i] else -1 for i in ids)):
            self._names = None                          # many, or some share a name: made again when it is asked for
            return
        for i in ids:
            key, live = norm(self.names[i]), bool(self.alive[i])
            for old in (key,) if texts is None else map(norm, texts):
                if have.get(old) == i:
                    del have[old]
            if live:
                have[key] = min(i, have.get(key, i))

    def find(self, name: str) -> int:
        """The node of this name, or -1. (Capitals and extra spaces do not matter.)"""
        return self._by_name().get(norm(name), -1)

    def search(self, text: str, limit: int = 60) -> list[int]:
        """Nodes whose name holds every word, the closest first."""
        words = norm(text).split()
        if not words:
            return []
        begins = [re.compile(rf"\b{re.escape(w)}").search for w in words]
        hits = [(not key.startswith(words[0]), not all(at(key) for at in begins), len(key), key, i)
                for key, i in self._by_name().items() if all(w in key for w in words)]
        return [h[-1] for h in heapq.nsmallest(limit, hits)]

    def type_of(self, i: int) -> str:
        k = int(self.kind[i])
        return self.kinds[k] if k >= 0 else ""

    def _kind(self, name: str) -> int:
        """The place of a type in the list of types; a new one is added."""
        if not name:
            return -1
        for k, t in enumerate(self.kinds):
            if t.casefold() == name.casefold():
                return k
        self.kinds.append(name)
        return len(self.kinds) - 1

    # ---- locks: what is locked keeps its name, its type, what leads to it and its confounders. Moving, folding and
    # tidying change nothing about the logic, so they always work.
    def _may(self, ids, what: str = "changed"):
        if self.locked_all:
            raise LogicError("The page is locked. Unlock it to change it.")
        ids = np.atleast_1d(np.asarray(ids, dtype=np.int64))
        shut = ids[self.locked[ids]]
        if len(shut):
            names = ", ".join(self.names[int(i)] for i in shut[:3]) + (f" and {len(shut) - 3:,} more" if len(shut) > 3 else "")
            raise LogicError(f"{names} {'is' if len(shut) == 1 else 'are'} locked, so {'it' if len(shut) == 1 else 'they'} cannot be {what}.")

    def lock(self, ids=None, on: bool = True):
        """Lock the whole page, or only some nodes: their name, their type and what leads to them stay as they are."""
        with self.step(("Lock" if on else "Unlock") + ("" if ids is None else " nodes")):
            if ids is None:
                self._flag("locked_all", bool(on))
            else:
                if self.locked_all:
                    raise LogicError("The page is locked. Unlock it to change it.")
                self._put("locked", ids, bool(on))

    # ---- editing: nodes
    def add(self, names, x=0.0, y=0.0, group=-1, kinds=None, origins=None, label: str = "") -> np.ndarray:
        """New nodes, one for each name, whatever is there already (see `ensure` for names that may exist)."""
        names = [" ".join(str(t).split()) or "Node" for t in names]
        k = len(names)
        if not k:
            return np.zeros(0, np.int64)
        if self.locked_all:
            raise LogicError("The page is locked. Unlock it to change it.")
        self._room(_NODE, self.n, k)
        at = np.arange(self.n, self.n + k)
        self.n += k
        self.names += names
        self.origin += [tuple(o) for o in origins] if origins is not None else [()] * k
        self.x[at], self.y[at], self.group[at] = x, y, group
        self.kind[at] = [self._kind(t) for t in kinds] if kinds is not None else [self._kind(guess_type(t)) for t in names]
        self.locked[at] = self.known[at] = self.alive[at] = False
        self._near = None
        with self.step(label or ("Add node" if k == 1 else f"Add {k:,} nodes")):
            self._put("alive", at, True)
        return at

    def ensure(self, names, x=0.0, y=0.0) -> tuple[np.ndarray, np.ndarray]:
        """A node for each name: the one that is there, or a new one. -> (all of them, the new ones)"""
        out, fresh, new_names = [], [], {}
        for t in names:
            i = self.find(t)
            if i < 0 and norm(t) not in new_names:
                new_names[norm(t)] = t
                fresh.append(neat(t))
        made = self.add(fresh, x, y) if fresh else np.zeros(0, np.int64)
        for t in names:
            out.append(self.find(t))
        return np.array(out, dtype=np.int64), made

    def rename(self, i: int, name: str) -> bool:
        name = " ".join(name.split())
        if not name or name == self.names[i]:
            return False
        self._may([i], "renamed")
        other = self.find(name)
        if other >= 0 and other != i:
            raise LogicError(f"There is a node called {self.names[other]} already.")
        with self.step("Rename"):
            self._set("names", i, None, name)
        return True

    def set_type(self, ids, name: str):
        self._may(ids)
        with self.step("Set type"):
            self._put("kind", ids, self._kind(name))

    def suppose(self, ids, on: bool | None = None):
        """Mark nodes as known, to see what the others then still tell. No value is asked for: there are no numbers here."""
        ids = np.atleast_1d(np.asarray(ids, dtype=np.int64))
        with self.step("Suppose it is known"):
            self._put("known", ids, not bool(self.known[ids].all()) if on is None else bool(on))

    def remove(self, ids=(), links=()):
        """Delete nodes (with their links and the confounders they take part in) and links."""
        ids = np.atleast_1d(np.asarray(ids, dtype=np.int64))
        links = np.atleast_1d(np.asarray(links, dtype=np.int64))
        self._may(ids, "deleted")
        gone = np.union1d(links[self.on[links]] if len(links) else links, self.links_of(ids) if len(ids) else links[:0])
        gone = gone.astype(np.int64)
        self._may_arrows(gone, "deleted", but=ids)
        what = f"{len(ids):,} nodes" if len(ids) > 1 else "node" if len(ids) else f"{len(gone):,} arrows" if len(gone) > 1 else "arrow"
        with self.step(f"Delete {what}"):
            self._put("on", gone, False)
            self._put("alive", ids, False)
            self._mend_trios()
            self._repack(np.unique(self.group[ids][self.group[ids] >= 0]).tolist() if len(ids) else [])

    def _may_arrows(self, links, what: str, but=()):
        """An arrow belongs to the node it points at: that one must not be locked."""
        ends = np.setdiff1d(self.b[links].astype(np.int64), np.asarray(but, dtype=np.int64))
        self._may(ends, what)

    # ---- editing: links
    def connect(self, pairs, sure: bool | list = True, label: str = "") -> np.ndarray:
        """Links for [(from, to)]. One that is there already is kept; a suspected one becomes known when `sure`.
        -> the slot of each link"""
        pairs = [(int(p), int(c)) for p, c in pairs]
        flags = [bool(sure)] * len(pairs) if not isinstance(sure, (list, tuple, np.ndarray)) else [bool(s) for s in sure]
        want: dict[tuple, bool] = {}
        for (p, c), s in zip(pairs, flags):
            if p != c:
                want[(p, c)] = want.get((p, c), False) or s
        if not want:
            return np.zeros(0, np.int64)
        keys = np.array(list(want), dtype=np.int64)
        s = np.array(list(want.values()), dtype=bool)
        if not self.alive[keys].all():
            raise LogicError("One of these nodes is not there any more.")
        live = self.links()
        code = self.a[live].astype(np.int64) << 32 | self.b[live].astype(np.int64)
        mine = keys[:, 0] << 32 | keys[:, 1]
        order = np.argsort(code)
        at = np.searchsorted(code[order], mine)
        at[at == len(code)] = 0
        there = code[order][at] == mine if len(code) else np.zeros(len(mine), bool)
        out = np.full(len(mine), -1, dtype=np.int64)
        if there.any():
            out[there] = live[order][at[there]]
        new = ~there
        raise_ = there & s & ~np.where(there, self.sure[out], True) if there.any() else np.zeros(len(mine), bool)
        self._may(np.unique(keys[new | raise_, 1]), "changed")
        k = int(new.sum())
        if k:
            self._room(_LINK, self.m, k)
            slots = np.arange(self.m, self.m + k)
            self.m += k
            self.a[slots], self.b[slots] = keys[new, 0], keys[new, 1]
            self.sure[slots], self.on[slots] = s[new], False
            out[new] = slots
        with self.step(label or ("Connect" if len(mine) == 1 else f"Connect {len(mine):,}")):
            if k:
                self._put("on", slots, True)
            self._put("sure", out[raise_], True)
        return out

    def turn(self, links):
        """Let arrows point the other way."""
        links = np.atleast_1d(np.asarray(links, dtype=np.int64))
        links = links[self.on[links]]
        self._may(np.unique(np.concatenate((self.a[links], self.b[links]))), "changed")
        for ln in links.tolist():
            if self.link(int(self.b[ln]), int(self.a[ln])) >= 0:
                raise LogicError(f"There is an arrow from {self.names[self.b[ln]]} to {self.names[self.a[ln]]} already.")
        with self.step("Turn around"):
            a, b = self.a[links].copy(), self.b[links].copy()
            self._put("a", links, b)
            self._put("b", links, a)
            self._mend_trios()

    def set_sure(self, links, sure: bool):
        links = np.atleast_1d(np.asarray(links, dtype=np.int64))
        self._may_arrows(links, "changed")
        with self.step("Known" if sure else "Suspected"):
            self._put("sure", links, sure)
            self._mend_trios()

    # ---- editing: confounders
    def confound(self, c: int, a: int, b: int, sure: bool = True) -> int:
        """c leads to both a and b, so it can make the two go together. Known: c -> a and c -> b are arrows. Suspected:
        they are suspected links, except an arrow that was there already, which stays one. -> the place in `trios`"""
        if len({c, a, b}) < 3:
            raise LogicError("A confounder is a third node, apart from the two it leads to.")
        k = next((k for k, t in enumerate(self.trios) if t["on"] and t["c"] == c and {t["a"], t["b"]} == {a, b}), None)
        word = "known" if sure else "suspected"
        if k is not None:
            if self.trios[k]["sure"] != bool(sure):
                with self.step(f"Make it a {word} confounder"):
                    self._set("trios", k, "sure", bool(sure))
                    self._legs(k, sure)
            return k
        with self.step(f"Add {word} confounder"):
            made = (self.link(c, a) < 0, self.link(c, b) < 0)
            self.connect([(c, a), (c, b)], sure)
            self.trios.append({"c": int(c), "a": int(a), "b": int(b), "sure": bool(sure), "made": made, "on": False})
            self._set("trios", len(self.trios) - 1, "on", True)
        return len(self.trios) - 1

    def _legs(self, k: int, sure: bool):
        """Its two connections follow a confounder that becomes known or suspected: known needs both as arrows; back to
        suspected only turns those it brought along itself, and none that another known confounder stands on."""
        t = self.trios[k]
        ends = [(t["c"], t["a"]), (t["c"], t["b"])]
        if not sure:
            taken = {(u["c"], u[e]) for j, u in enumerate(self.trios) if u["on"] and u["sure"] and j != k for e in "ab"}
            ends = [p for p, own in zip(ends, t["made"]) if own and p not in taken]
        links = np.array([ln for ln in (self.link(*p) for p in ends) if ln >= 0 and self.sure[ln] != sure], dtype=np.int64)
        self._may_arrows(links, "changed")
        self._put("sure", links, sure)

    def drop_trio(self, k: int, links: bool = True):
        """No longer a confounder. The connections it brought along go with it, unless another confounder uses them."""
        t = self.trios[k]
        with self.step("Not a confounder"):
            self._set("trios", k, "on", False)
            taken = {(u["c"], u[e]) for u in self.trios if u["on"] for e in "ab"}
            gone = [self.link(t["c"], t[e]) for e, own in zip("ab", t["made"]) if own and (t["c"], t[e]) not in taken]
            if links and max(gone, default=-1) >= 0:
                self.remove(links=[ln for ln in gone if ln >= 0])

    def trios_on(self) -> list[int]:
        return [k for k, t in enumerate(self.trios) if t["on"]]

    def trios_of(self, a: int, b: int) -> list[int]:
        """The confounders of the link between two nodes, whichever way it points."""
        return [k for k, t in enumerate(self.trios) if t["on"] and {t["a"], t["b"]} == {a, b}]

    def _mend_trios(self):
        """A confounder is one as long as it leads to both, and a known one as long as both are arrows."""
        for k, t in enumerate(self.trios):
            if t["on"]:
                legs = [self.link(t["c"], t["a"]), self.link(t["c"], t["b"])]
                if min(legs) < 0:
                    self._set("trios", k, "on", False)
                elif t["sure"] and not all(self.sure[ln] for ln in legs):
                    self._set("trios", k, "sure", False)

    # ---- editing: groups
    def members(self, g: int) -> np.ndarray:
        return np.flatnonzero(self.alive[:self.n] & (self.group[:self.n] == g))

    def groups_on(self) -> list[int]:
        return [g for g, t in enumerate(self.groups) if t["on"]]

    def counts(self) -> np.ndarray:
        """How many nodes each group has."""
        g = self.group[:self.n][self.alive[:self.n]]
        return np.bincount(g[g >= 0], minlength=max(1, len(self.groups)))

    def _new_group(self, name: str, x: float, y: float, type_: str = "") -> int:
        self.groups.append({"name": name, "x": float(x), "y": float(y), "w": 0.0, "h": 0.0, "folded": False, "type": type_, "on": False})
        g = len(self.groups) - 1
        self._set("groups", g, "on", True)
        return g

    def make_group(self, ids, name: str = "") -> int:
        """Put nodes into a frame of their own."""
        ids = np.atleast_1d(np.asarray(ids, dtype=np.int64))
        if not len(ids):
            raise LogicError("Select the nodes for the group first.")
        taken = {norm(self.groups[g]["name"]) for g in self.groups_on()}
        if not name:
            k = 1
            while norm(f"Group {k}") in taken:
                k += 1
            name = f"Group {k}"
        with self.step("Group"):
            was = np.unique(self.group[ids])
            g = self._new_group(name, float(self.x[ids].min()) - PAD, float(self.y[ids].min()) - HEAD)
            self._put("group", ids, g)
            self._repack([g, *was[was >= 0].tolist()])
            self._make_way(g)
        return g

    def ungroup(self, g: int):
        """The frame goes, its nodes stay where they are."""
        with self.step("Ungroup"):
            self._put("group", self.members(g), -1)
            self._set("groups", g, "on", False)

    def rename_group(self, g: int, name: str):
        name = " ".join(name.split())
        if name:
            with self.step("Rename group"):
                self._set("groups", g, "name", name)

    def fold(self, groups, on: bool = True):
        """Show groups as one box each, or open them again."""
        with self.step("Fold" if on else "Unfold"):
            for g in groups:
                self._set("groups", g, "folded", bool(on))
                if not on:
                    self._make_way(g)

    def center(self) -> int:
        """What the page is about, or -1: the one node that at least half of the others are connected with, and that stands
        out: everything leads to it, or everything follows, or nothing else has half as many arrows."""
        n, live = len(self), self.links()
        if n < 3 or not len(live):
            return -1
        gives, takes = np.bincount(self.a[live], minlength=self.n), np.bincount(self.b[live], minlength=self.n)
        deg = gives + takes
        i = int(np.argmax(deg))
        most, next_ = int(deg[i]), int(np.delete(deg, i).max())
        if most < 2 or 2 * most < n - 1:
            return -1
        one_way = not (gives[i] and takes[i])           # (the middle of a chain of three is nothing special)
        return i if one_way and next_ < most or most > 2 and 2 * next_ <= most else -1

    def group_by_type(self):
        """A frame for every type that has at least two nodes, to be laid out with `tidy`. What the page is about stands by
        itself, and the frames people made themselves stay."""
        with self.step("Group by type"):
            self._flag("by_type", True)
            own = {g for g in self.groups_on() if not self.groups[g]["type"]}
            ids = self.live()
            ids = ids[~np.isin(self.group[ids], list(own))] if own else ids
            middle = self.center()
            if middle in ids:
                self._put("group", [middle], -1)
                ids = ids[ids != middle]
            have = {self.groups[g]["type"]: g for g in self.groups_on() if self.groups[g]["type"]}
            for k, name in enumerate(self.kinds):
                mine = ids[self.kind[ids] == k]
                if len(mine) > 1:
                    g = have.pop(name, None)
                    if g is None:
                        g = self._new_group(name, 0, 0, name)
                    self._put("group", mine, g)
                elif len(mine) and self.group[mine[0]] >= 0:
                    self._put("group", mine, -1)
            self._put("group", ids[self.kind[ids] < 0], -1)
            for g in have.values():
                if not len(self.members(g)):
                    self._set("groups", g, "on", False)

    def no_groups(self):
        with self.step("Take the groups away"):
            self._flag("by_type", False)
            self._put("group", self.live(), -1)
            for g in self.groups_on():
                self._set("groups", g, "on", False)

    def join_group(self, ids, g: int):
        """Move nodes into a group (-1: out of theirs). A frame that stands for a type gives them that type."""
        ids = np.atleast_1d(np.asarray(ids, dtype=np.int64))
        kind = self._kind(self.groups[g]["type"]) if g >= 0 and self.groups[g]["type"] else None
        if kind is not None:
            self._may(ids[self.kind[ids] != kind], "given another type")
        with self.step("Move into group" if g >= 0 else "Take out of the group"):
            was = np.unique(self.group[ids])
            self._put("group", ids, g)
            if kind is not None:
                self._put("kind", ids, kind)
            self._repack({g, *was.tolist()} - {-1})
            if g >= 0:
                self._make_way(g)

    @staticmethod
    def _columns(k: int) -> int:
        """In how many columns k nodes stand in their frame: one while they are few, then a little wider than high."""
        return int(np.ceil(k / max(14, np.ceil(np.sqrt(k * (BOX_W + GAP_X) / ROW / 1.5)))))

    def _repack(self, groups):
        """Put the nodes of these groups into their columns again, in the order they stand in now. A frame keeps as many
        columns as it had, until it needs more, and one that stands over the free lane grows away from it."""
        for g in groups:
            t = self.groups[g]
            if not t["on"]:
                continue
            ids = self.members(g)
            k = len(ids)
            if not k:
                self._set("groups", g, "on", False)
                continue
            foot = t["y"] + t["h"] if self._over_lane(g) else None
            cols = min(max(self._columns(k), self._wide(g)), -(-k // 3))
            col = np.round((self.x[ids] - t["x"] - PAD) / (BOX_W + GAP_X))
            self._pack(g, ids[np.lexsort((self.y[ids], col))], -(-k // cols))
            if foot is not None:
                self._shift_group(g, 0, foot - t["y"] - t["h"])

    def shift_inside(self, ids, right: int, down: int):
        """Nodes in a frame go one place on: a row up or down, or into the column beside."""
        ids = np.atleast_1d(np.asarray(ids, dtype=np.int64))
        for g in np.unique(self.group[ids]).tolist():
            t, mine = self.groups[g], self.members(g)
            rows = max(1, round((t["h"] - HEAD + GAP_Y - PAD) / ROW))
            line = mine[np.lexsort((self.y[mine], np.round(self.x[mine] / (BOX_W + GAP_X))))].tolist()
            was, go, far = list(line), set(ids.tolist()), right * rows + down
            for i in range(len(line)) if far < 0 else reversed(range(len(line))):
                if line[i] in go and 0 <= i + far < len(line) and (right or line[i + far] not in go):
                    line.insert(i + far, line.pop(i))
            if line != was:
                with self.step("Nudge", merge=True):
                    self._flag("tidied", False)
                    self._pack(g, np.array(line, dtype=np.int64), rows)

    def _wide(self, g: int) -> int:
        """How many columns a frame has now."""
        return max(0, round((self.groups[g]["w"] - 2 * PAD + GAP_X) / (BOX_W + GAP_X)))

    def _over_lane(self, g: int) -> bool:
        """Does this frame stand over what the page is about? The lines run between it and those below."""
        m, t = self.center(), self.groups[g]
        return m >= 0 and self.group[m] < 0 and t["h"] > 0 and t["y"] + t["h"] <= self.y[m] + BOX_H / 2

    def _pack(self, g: int, order: np.ndarray, rows: int = 0):
        t, k = self.groups[g], len(order)
        rows = rows or -(-k // self._columns(k))
        cols = -(-k // rows)
        r, c = np.arange(k) % rows, np.arange(k) // rows
        self._put("x", order, t["x"] + PAD + c * (BOX_W + GAP_X))
        self._put("y", order, t["y"] + HEAD + r * ROW)
        self._set("groups", g, "w", 2 * PAD + cols * BOX_W + (cols - 1) * GAP_X)
        self._set("groups", g, "h", HEAD + rows * ROW - GAP_Y + PAD)

    def frame(self, g: int) -> tuple:
        """(left, top, width, height) as it is drawn."""
        t = self.groups[g]
        return (t["x"], t["y"], FOLD_W, FOLD_H) if t["folded"] else (t["x"], t["y"], t["w"], t["h"])

    def hidden(self) -> np.ndarray:
        """True for the nodes inside a folded group."""
        shut = np.zeros(len(self.groups) + 1, dtype=bool)
        for g in self.groups_on():
            shut[g] = self.groups[g]["folded"]
        return shut[self.group[:self.n]]            # (-1 is the last place, which is False)

    def move(self, ids, dx: float, dy: float, groups=(), label: str = "Move"):
        """Shift nodes, and whole groups with everything in them."""
        ids = np.atleast_1d(np.asarray(ids, dtype=np.int64))
        for g in groups:
            ids = np.union1d(ids, self.members(g))
        with self.step(label):
            self._flag("tidied", False)
            self._put("x", ids, self.x[ids] + dx)
            self._put("y", ids, self.y[ids] + dy)
            for g in groups:
                self._set("groups", g, "x", self.groups[g]["x"] + dx)
                self._set("groups", g, "y", self.groups[g]["y"] + dy)

    def _shift_group(self, g: int, dx: float, dy: float):
        ids = self.members(g)
        self._put("x", ids, self.x[ids] + dx)
        self._put("y", ids, self.y[ids] + dy)
        self._set("groups", g, "x", self.groups[g]["x"] + dx)
        self._set("groups", g, "y", self.groups[g]["y"] + dy)

    def _make_way(self, g: int):
        """A frame that grew pushes away what it now covers, down or, over the free lane, up, and that pushes what stands
        behind it. By whole rows, so that what was in line with its neighbors stays so."""
        up = self._over_lane(g)

        def past(y, h, top, foot, gap):                     # how far something at y has to go to clear top to foot
            return -_rows_down(top - gap, y + h) if up else _rows_down(y, foot + gap)
        queue, turns = [g], 0
        while queue and turns < 400:
            turns += 1
            k = queue.pop(0)
            x, y, w, h = self.frame(k)
            for j in self.groups_on():
                if j == k:
                    continue
                x2, y2, w2, h2 = self.frame(j)
                if x < x2 + w2 and x2 < x + w and y < y2 + h2 and y2 < y + h:
                    if j == g:                          # it does not move itself: the other one goes behind it
                        self._shift_group(k, 0, past(y, h, y2, y2 + h2, STACK))
                        queue.append(k)
                        break
                    self._shift_group(j, 0, past(y2, h2, y, y + h, STACK))
                    queue.append(j)
            else:
                ids = np.flatnonzero(self.alive[:self.n] & (self.group[:self.n] < 0))
                hit = ids[(self.x[ids] < x + w) & (self.x[ids] + BOX_W > x) & (self.y[ids] < y + h) & (self.y[ids] + BOX_H > y)]
                if len(hit):                            # free nodes under a frame step aside, past its edge
                    order = hit[np.argsort(-self.y[hit] if up else self.y[hit], kind="stable")]
                    was = self.y[order].copy()
                    self._put("y", order, 1e12)
                    for i, old in zip(order.tolist(), was.tolist()):
                        self._put("y", [i], self.free_spot(float(self.x[i]), old + past(old, BOX_H, y, y + h, STACK / 2))[1])

    # ---- places
    def _covered(self, x: float) -> np.ndarray:
        """From where to where the page is taken above and below a node at x: rows of (top, bottom)."""
        ids = self.live()
        ids = ids[~self.hidden()[ids]]
        close = self.y[ids[np.abs(self.x[ids] - x) < BOX_W + 4]]
        frames = [self.frame(g) for g in self.groups_on()]
        m = self.center() if self.by_type and frames else -1
        lane = float(self.y[m]) + BOX_H / 2 if m >= 0 and self.group[m] < 0 and abs(self.x[m] - x) > BOX_W else None
        frames = [(fy, fy + fh) for fx, fy, fw, fh in frames if fx - 4 < x + BOX_W and x < fx + fw + 4]
        if lane is not None:                            # where all lines run to what the page is about
            frames.append((lane - ROW / 2 + 3, lane + ROW / 2 - 3))
        return np.concatenate((np.column_stack((close, close + BOX_H)), np.array(frames, dtype=float).reshape(-1, 2)))

    def free_spot(self, x: float, y: float, rows: int = 4000) -> tuple[float, float] | None:
        """The nearest place above or below (x, y) where a new node covers nothing; None when there is none within `rows`."""
        spans = self._covered(x)
        for k in range(2 * rows + 1):
            t = y + (k + 1) // 2 * ROW * (1 if k % 2 else -1)
            if not len(spans) or not ((spans[:, 0] < t + BOX_H + 2) & (spans[:, 1] > t - 2)).any():
                return x, t
        return None if rows < 4000 else (x, float(spans[:, 1].max()) + GAP_Y)

    def _spot_beside(self, x: float, y: float, way: int) -> tuple[float, float]:
        """A free place in the column at x, or in the next one that way (1 right, -1 left) once it is as long as a screen."""
        for c in range(200):
            here = x + c * way * (BOX_W + GAP_X)
            ids = self.live()
            line = self.y[ids[np.abs(self.x[ids] - here) < 4]]
            t = y
            if len(line):                           # in line with what stands there
                near = float(line[np.argmin(np.abs(line - y))])
                t = near + round((y - near) / ROW) * ROW
            spot = self.free_spot(here, t, 9)
            if spot is not None:
                return spot
        return self.free_spot(x, y)

    def place_near(self, new, i: int, side: str):
        """Stand new nodes beside node i: to its left when they lead to it, to its right when it leads to them. Several stand in
        the order they come in, from the top down. With "by type" on, those whose type has a frame go in there instead."""
        new = np.atleast_1d(np.asarray(new, dtype=np.int64))
        rest = []
        with self.step("Place"):
            frames = {self.groups[g]["type"]: g for g in self.groups_on() if self.groups[g]["type"]} if self.by_type else {}
            for j in new.tolist():
                g = frames.get(self.type_of(j), -1)
                if g >= 0:
                    self._put("y", [j], self.groups[g]["y"] + self.groups[g]["h"])
                    self._put("x", [j], self.groups[g]["x"] + self.groups[g]["w"])
                    self.join_group([j], g)
                else:
                    rest.append(j)
            x, y = float(self.x[i]), float(self.y[i])
            if self.group[i] >= 0:
                fx, _fy, fw, _fh = self.frame(int(self.group[i]))
                x = fx if side == "left" else fx + fw - BOX_W
            way = -1 if side == "left" else 1
            self._put("y", rest, 1e12)              # out of the way first, so that they do not block each other
            for j in rest:
                px, py = self._spot_beside(x + way * (BOX_W + LANE), y, way)
                self._put("x", [j], px)
                self._put("y", [j], py)
            if len(rest) > 1:                       # the places are taken from the middle outwards
                px, py = self.x[rest], self.y[rest]
                order = np.lexsort((py, way * px))
                self._put("x", rest, px[order])
                self._put("y", rest, py[order])

    def file(self, ids):
        """While the page is kept by type: into the frame of their type. Where there is none they stand free, beside the rest."""
        if not self.by_type:
            return
        frames = {self.groups[g]["type"]: g for g in self.groups_on() if self.groups[g]["type"]}
        with self.step("By type"):
            for i in np.atleast_1d(np.asarray(ids, dtype=np.int64)).tolist():
                g, was = frames.get(self.type_of(i), -1), int(self.group[i])
                if g == was or was >= 0 and not self.groups[was]["type"]:
                    continue                            # there already, or in a frame somebody made
                if g >= 0:
                    self._put("y", [i], self.groups[g]["y"] + self.groups[g]["h"])
                    self._put("x", [i], self.groups[g]["x"] + self.groups[g]["w"])
                    self.join_group([i], g)
                else:
                    x, y = self.frame(was)[0], float(self.y[i])
                    self.join_group([i], -1)
                    self._put("y", [i], 1e12)
                    x, y = self._spot_beside(x - BOX_W - GAP_X, y, -1)
                    self._put("x", [i], x)
                    self._put("y", [i], y)

    def place_third(self, c: int, a: int, b: int):
        """Where a new confounder of a and b stands: over the two and between them, so that the three make a triangle; where that
        is taken, to the left of both."""
        if self.by_type:
            self.file([c])
            if self.group[c] >= 0:
                return
        with self.step("Place"):
            self._put("y", [c], 1e12)
            left, right = sorted((a, b), key=lambda i: float(self.x[i]))
            x = (float(self.x[left]) + float(self.x[right])) / 2
            top = min(float(self.y[a]), float(self.y[b]))
            spot = self.free_spot(x, top - 3 * ROW, 3)
            if spot is None or spot[1] > top - ROW:
                x = self.frame(int(self.group[left]))[0] if self.group[left] >= 0 else float(self.x[left])
                spot = self._spot_beside(x - BOX_W - LANE, float(self.y[left]), -1)
            self._put("x", [c], spot[0])
            self._put("y", [c], spot[1])

    # ---- tidy
    def keep_tidy(self, aspect: float = 1.75) -> bool:
        """By type, around what the page is about, everything finds its place by itself: when something came or went, the frames
        close up again. It belongs to the step before. Not once somebody has moved things by hand."""
        if not (self.by_type and self.tidied and self._undo and len(self) <= KEPT and self.center() >= 0):
            return False
        same = self._aspect and 0.8 < aspect / self._aspect < 1.25      # in a window of quite another shape it stands anew
        with self.step(self._undo[-1][0], merge=True):
            self.group_by_type()
            self.tidy(self._aspect if same else aspect, again=True)
        return True

    def tidy(self, aspect: float = 1.75, again: bool = False):
        """Everything from left to right the way the arrows point, groups as wholes, nothing on top of anything. `again`: it was
        tidy before something came or went, so frames stay as they are unless another way to stand shows everything larger."""
        ids = self.live()
        with self.step("Tidy"):
            self._flag("tidied", True)
            self._aspect = aspect
            if not len(ids):
                return
            unit = np.full(self.n, -1, dtype=np.int64)
            groups = self.groups_on()
            counts = self.counts()
            for g in [g for g in groups if not counts[g]]:
                self._set("groups", g, "on", False)
            groups = [g for g in groups if counts[g]]
            where = np.full(len(self.groups) + 1, -1, dtype=np.int64)
            where[groups] = np.arange(len(groups))
            unit[ids] = where[self.group[ids]]
            alone = ids[unit[ids] < 0]
            unit[alone] = len(groups) + np.arange(len(alone))
            k = len(groups) + len(alone)
            now = [(self._wide(g), (t["y"], t["y"] + t["h"])) for g in groups for t in (self.groups[g],)] if again else None
            inside, names = {}, self.names
            for g in groups:                            # inside a frame: by name
                inside[g] = np.array(sorted(self.members(g).tolist(), key=lambda i: natural(names[i])), dtype=np.int64)
                self._pack(g, inside[g])
            size = np.empty((k, 2))
            size[:len(groups)] = [self.frame(g)[2:] for g in groups] if groups else np.empty((0, 2))
            size[len(groups):] = (BOX_W, BOX_H)
            # where it stands among equals: by type, then in the order it came
            turn = {t: r for r, t in enumerate(sorted({"", *self.kinds, *(self.groups[g]["type"] for g in groups)}, key=MD.place))}
            place = np.empty(k)
            place[:len(groups)] = [turn[self.groups[g]["type"]] for g in groups]
            by_kind = np.array([turn[name] for name in self.kinds] + [turn[""]], dtype=float)
            place[len(groups):] = by_kind[self.kind[alone]]
            live = self.links()
            a, b = unit[self.a[live]], unit[self.b[live]]
            sure = self.sure[live]
            if not sure.all() and len(live) < 200_000:  # a suspected arrow counts as long as it does not lead back
                step = _levels(k, a[sure & (a != b)], b[sure & (a != b)], place)
                keep = sure | (step[a] <= step[b])
                a, b = a[keep], b[keep]
            a, b = a[a != b], b[a != b]
            level = _levels(k, a, b, place)
            middle = self.center()
            if groups and middle >= 0 and self.group[middle] < 0:
                # with frames around what the page is about: what leads to it on the left, what follows on the right
                m = int(unit[middle])
                gives = np.bincount(a[b == m], minlength=k) - np.bincount(b[a == m], minlength=k)
                side = np.where(gives > 0, -1, np.where(gives < 0, 1, np.where(level < level[m], -1, 1)))
                side[m] = 0
                many = np.array([0 if self.groups[g]["folded"] else counts[g] for g in groups] + [0] * len(alone))
                if now is not None:                     # which stand over the lane between the shelves now, and which below
                    lane = float(self.y[middle]) + BOX_H / 2
                    now = [(cols, -1 if low <= lane else 1 if top >= lane else 0) for cols, (top, low) in now]
                at, rows = _around(side, size, many, place, len(groups), aspect, now)
                if again:                               # what the page is about stays where it is
                    at += np.array([float(self.x[middle]), float(self.y[middle])]) - at[m]
                for u, g in enumerate(groups):
                    if rows[u]:
                        self._pack(g, inside[g], int(rows[u]))
            else:
                at = _columns_of(level, size, a, b, aspect, len(groups), place)
                if groups and k <= 400:                 # a long chain of frames: two or three steps in one column show it larger
                    def look(at):
                        right, bottom = (at + size).max(0)
                        return max(right / aspect, bottom)
                    for two in (2, 3):
                        other = _columns_of(level // two, size, a, b, aspect, len(groups), level * (k + 100.0) + place)
                        if look(other) * 1.35 < look(at):
                            at = other
            for u, g in enumerate(groups):
                self._shift_group(g, at[u, 0] - self.groups[g]["x"], at[u, 1] - self.groups[g]["y"])
            self._put("x", alone, at[len(groups):, 0])
            self._put("y", alone, at[len(groups):, 1])

    def bounds(self, ids=None) -> tuple | None:
        """(left, top, right, bottom) of what is shown, or of some nodes."""
        shut = self.hidden()
        mine = self.live() if ids is None else np.atleast_1d(np.asarray(ids, dtype=np.int64))
        frames = [self.frame(g) for g in (self.groups_on() if ids is None else
                                          {int(g) for g in self.group[mine] if g >= 0 and self.groups[int(g)]["folded"]})]
        mine = mine[~shut[mine]]
        parts = [(fx, fy, fx + fw, fy + fh) for fx, fy, fw, fh in frames]
        if len(mine):
            parts.append((float(self.x[mine].min()), float(self.y[mine].min()),
                          float(self.x[mine].max()) + BOX_W, float(self.y[mine].max()) + BOX_H))
        if not parts:
            return None
        return min(p[0] for p in parts), min(p[1] for p in parts), max(p[2] for p in parts), max(p[3] for p in parts)

    # ---- typing and pasting
    def write(self, text: str, target: int = -1, side: str = "left", at: tuple = (0.0, 0.0)) -> dict:
        """Put what was typed or pasted on the page. With a `target`, plain names lead to it ("left") or follow from it
        ("right"). -> {"nodes": all that were named, "new": the new ones, "links": how many were added, "loop": link or -1}"""
        names, pairs = read_text(text)
        if not names:
            return {"nodes": np.zeros(0, np.int64), "new": np.zeros(0, np.int64), "links": 0, "loop": -1}
        with self.step("Type" if len(names) < 4 else f"Add {len(names):,} names"):
            before = len(self.links())
            ids, new = self.ensure(names, *at)
            where = dict(zip(names, ids.tolist()))
            links = self.connect([(where[p], where[c]) for p, c, _s in pairs], [s for *_x, s in pairs]) if pairs else np.zeros(0, np.int64)
            if target >= 0 and not pairs:
                mine = [i for i in ids.tolist() if i != target]
                links = self.connect([(i, target) if side == "left" else (target, i) for i in mine])
                self.place_near(new, target, side)
            elif len(new):
                self._stand(new, at)
        loop = -1
        if len(links) and len(links) < 2000:
            loop = next((int(ln) for ln in links if self.sure[ln] and self.steps([self.b[ln]], True, True)[self.a[ln]] >= 0), -1)
        return {"nodes": ids, "new": new, "links": len(self.links()) - before, "loop": loop}

    def _stand(self, new: np.ndarray, at: tuple):
        """Places for new nodes: a small layout of their own, on free ground; near an old node they hang on."""
        old = np.setdiff1d(self.live(), new)
        k = len(new)
        links = self.links_of(new)
        links = links[self.sure[links]]
        if k <= 40 and len(old):
            left = new.tolist()
            for _turn in range(k + 1):          # beside a neighbor that already has its place
                again = []
                for j in left:
                    after = [i for i in self.leads_to(j).tolist() if i not in left]
                    before = [i for i in self.causes(j).tolist() if i not in left]
                    if after:
                        self.place_near([j], after[0], "left")
                    elif before:
                        self.place_near([j], before[0], "right")
                    else:
                        again.append(j)
                if len(again) == len(left):
                    break
                left = again
            for j in left:
                self._put("y", [j], 1e12)
            for j in left:
                x, y = self.free_spot(*at)
                self._put("x", [j], x)
                self._put("y", [j], y)
            return
        unit = np.full(self.n, -1, dtype=np.int64)
        unit[new] = np.arange(k)
        inside = links[(unit[self.a[links]] >= 0) & (unit[self.b[links]] >= 0)]
        a, b = unit[self.a[inside]], unit[self.b[inside]]
        by_kind = np.array([MD.place(name)[0] for name in self.kinds] + [60], dtype=float)
        spot = _columns_of(_levels(k, a, b), np.tile((BOX_W, BOX_H), (k, 1)), a, b, 1.75, 0, by_kind[self.kind[new]])
        x0, y0 = at
        if len(old):
            _l, top, _r, bottom = self.bounds(old)
            x0, y0 = _l, bottom + 2 * STACK
        else:
            y0 -= (spot[:, 1].max() + BOX_H) / 2
            x0 -= (spot[:, 0].max() + BOX_W) / 2
        self._put("x", new, spot[:, 0] + x0)
        self._put("y", new, spot[:, 1] + y0)

    # ---- plain data
    def to_dict(self) -> dict:
        """Only what lives, numbered from 0."""
        ids, links = self.live(), self.links()
        groups = [g for g in self.groups_on()]
        new = np.full(self.n + 1, -1, dtype=np.int64)
        new[ids] = np.arange(len(ids))
        gnew = np.full(len(self.groups) + 1, -1, dtype=np.int64)
        gnew[groups] = np.arange(len(groups))
        used = np.unique(self.kind[ids])
        used = used[used >= 0]
        knew = np.full(len(self.kinds) + 1, -1, dtype=np.int64)
        knew[used] = np.arange(len(used))
        d = {"format": FORMAT, "name": self.name, "locked": self.locked_all, "by_type": self.by_type, "tidy": self.tidied,
             "names": [self.names[i] for i in ids.tolist()],
             "x": np.round(self.x[ids], 1).tolist(), "y": np.round(self.y[ids], 1).tolist(),
             "group": gnew[self.group[ids]].tolist(), "types": [self.kinds[k] for k in used.tolist()], "type": knew[self.kind[ids]].tolist(),
             "from": new[self.a[links]].tolist(), "to": new[self.b[links]].tolist(),
             "suspected": np.flatnonzero(~self.sure[links]).tolist(),
             "locked_nodes": new[ids[self.locked[ids]]].tolist(), "known": new[ids[self.known[ids]]].tolist(),
             "groups": [{k: self.groups[g][k] for k in ("name", "x", "y", "w", "h", "folded", "type")} for g in groups],
             "confounders": [{"node": int(new[t["c"]]), "of": [int(new[t["a"]]), int(new[t["b"]])], "known": t["sure"],
                              "made": list(t["made"])} for t in self.trios if t["on"]]}
        if self.extra:
            d["extra"] = self.extra
        if self.came is not None:
            d["came"] = {"nodes": dict(self.came[0]), "links": sorted(self.came[1])}
        if any(self.origin[i] for i in ids.tolist()):
            d["origin"] = [list(self.origin[i]) for i in ids.tolist()]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Logic":
        """Anything that does not fit is left out rather than believed: files are made by people too."""
        g = cls(str(d.get("name", "")))
        names = [" ".join(str(t).split()) or "Node" for t in _list(d.get("names"))]
        k = len(names)

        def column(key, default) -> np.ndarray:
            v = _list(d.get(key))
            return np.array([_number(t, default) for t in v], dtype=float) if len(v) == k else np.full(k, default, dtype=float)

        def places(key, count) -> np.ndarray:
            return np.array([i for i in (int(_number(t, -1)) for t in _list(d.get(key))) if 0 <= i < count], dtype=np.int64)
        g.kinds = [str(t) for t in _list(d.get("types"))]
        groups = _list(d.get("groups"))
        for t in groups:
            t = t if isinstance(t, dict) else {}
            g.groups.append({"name": str(t.get("name") or "Group"), **{e: _number(t.get(e), 0.0) for e in "xywh"}, "folded": bool(t.get("folded")),
                             "type": str(t.get("type") or ""), "on": True})
        origin = _list(d.get("origin"))
        origin = [tuple(str(i) for i in _list(o)) for o in origin] if len(origin) == k else None
        if k:
            at = g.add(names, column("x", 0.0), column("y", 0.0), origins=origin, kinds=[""] * k)
            kind = column("type", -1).astype(np.int64)
            g.kind[at] = np.where((kind >= 0) & (kind < len(g.kinds)), kind, -1)
            grp = column("group", -1).astype(np.int64)
            g.group[at] = np.where((grp >= 0) & (grp < len(g.groups)), grp, -1)
        ends = [np.array([int(_number(t, -1)) for t in _list(d.get(key))], dtype=np.int64) for key in ("from", "to")]
        if len(ends[0]) == len(ends[1]):
            a, b = ends
            sure = np.ones(len(a), bool)
            sure[places("suspected", len(a))] = False
            ok = (a >= 0) & (a < k) & (b >= 0) & (b < k) & (a != b)
            a, b, sure = a[ok], b[ok], sure[ok]
            if len(a):
                _u, first = np.unique(a << 32 | b, return_index=True)       # an arrow counts once
                first.sort()
                a, b, sure = a[first], b[first], sure[first]
                g._room(_LINK, 0, len(a))
                g.m = len(a)
                g.a[:g.m], g.b[:g.m], g.sure[:g.m], g.on[:g.m] = a, b, sure, True
        g.locked[places("locked_nodes", k)] = True
        g.known[places("known", k)] = True
        g._near = g._names = g._looped = None
        g.shape, g._told = g.shape + 1, g._told + 1
        for t in _list(d.get("confounders")):
            try:
                c, (a, b) = int(t["node"]), (int(i) for i in t["of"])
            except (KeyError, TypeError, ValueError):
                continue
            if len({c, a, b}) == 3 and min(c, a, b) >= 0 and max(c, a, b) < k and g.link(c, a) >= 0 and g.link(c, b) >= 0:
                made = _list(t.get("made"))
                made = (bool(made[0]), bool(made[1])) if len(made) == 2 else (False, False)
                g.trios.append({"c": c, "a": a, "b": b, "sure": bool(t.get("known", True)), "made": made, "on": True})
        with g.step("Open"):
            for i, t in enumerate(g.groups):
                ids = g.members(i)
                if not len(ids):
                    t["on"] = False
                elif not (min(t["w"], t["h"]) > 0 and g.x[ids].min() >= t["x"] - 1 and g.y[ids].min() >= t["y"] - 1
                          and g.x[ids].max() + BOX_W <= t["x"] + t["w"] + 1 and g.y[ids].max() + BOX_H <= t["y"] + t["h"] + 1):
                    g._repack([i])                  # its nodes stand somewhere else: back into it
            g._mend_trios()
        g.by_type, g.tidied = bool(d.get("by_type")), bool(d.get("tidy"))
        g.locked_all = bool(d.get("locked"))
        g.extra = d["extra"] if isinstance(d.get("extra"), dict) else {}
        came = d.get("came")
        if isinstance(came, dict):
            nodes = came.get("nodes")
            g.came = ({str(i): str(t) for i, t in nodes.items()} if isinstance(nodes, dict) else {},
                      {tuple(map(str, p)) for p in _list(came.get("links")) if isinstance(p, list) and len(p) == 2})
        g.forget_history()
        g.edits = 0
        return g


def _list(v) -> list:
    return v if isinstance(v, list) else []


def _number(v, default: float) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return v if abs(v) < 1e15 else default              # (which is not so for "not a number" either)


class _Step:
    def __init__(self, page: Logic, label: str, merge: bool):
        self.page, self.label, self.merge = page, label, merge

    def __enter__(self):
        p = self.page
        if p._depth == 0:
            p._open = []
        p._depth += 1
        return p

    def __exit__(self, kind, value, tb):
        p = self.page
        p._depth -= 1
        if p._depth:
            return False
        entries, p._open = p._open, None
        if kind is not None:                    # it did not work out: put everything back
            for e in reversed(entries):
                p._apply(e, back=True)
            return False
        if entries:
            p.edits += self.label not in _LOOKS
            if self.merge and p._undo and p._undo[-1][0] == self.label:
                p._undo[-1][1].extend(entries)
            else:
                p._undo.append((self.label, entries))
            p._redo.clear()
            p._bytes += sum(e[2].nbytes + e[3].nbytes * 2 for e in entries if e[0] == "put")
            while len(p._undo) > HISTORY or (p._bytes > HISTORY_BYTES and len(p._undo) > 1):
                _label, old = p._undo.pop(0)
                p._bytes -= sum(e[2].nbytes + e[3].nbytes * 2 for e in old if e[0] == "put")
        return False


# ------------------------------------------------------------------ left to right

def _levels(k: int, a: np.ndarray, b: np.ndarray, first: np.ndarray | None = None) -> np.ndarray:
    """The step of the flow each of k things belongs to: one more than the latest of what leads to it. Where they lead
    round in a circle, the one that gives more than it takes comes first (`first` decides between equals)."""
    level = np.zeros(k, dtype=np.int64)
    if not len(a):
        return level
    code, weight = np.unique(a.astype(np.int64) * k + b, return_counts=True)
    a, b = code // k, code % k
    order = np.argsort(a, kind="stable")
    a, b, weight = a[order], b[order], weight[order]
    ptr = np.concatenate(([0], np.cumsum(np.bincount(a, minlength=k))))
    waits = np.bincount(b, minlength=k).astype(np.int64)        # links from things that have no place yet
    done = np.zeros(k, bool)
    front = np.flatnonzero(waits == 0)
    gives = np.bincount(a, weight, minlength=k) - np.bincount(b, weight, minlength=k)
    left = k
    while left:
        if not len(front):                          # a circle: open it at the one that mostly gives
            rest = np.flatnonzero(~done)
            tie = first[rest] if first is not None else rest * 0
            front = rest[np.lexsort((rest, tie, -gives[rest]))[:1]]
        done[front] = True
        left -= len(front)
        first_, count = ptr[front], ptr[front + 1] - ptr[front]
        total = int(count.sum())
        if not total:
            front = np.zeros(0, np.int64)
            continue
        at = np.repeat(first_ - np.concatenate(([0], np.cumsum(count)[:-1])), count) + np.arange(total)
        to, frm = b[at], np.repeat(front, count)
        open_ = ~done[to]
        to, frm, w = to[open_], frm[open_], weight[at][open_]
        np.maximum.at(level, to, level[frm] + 1)
        np.subtract.at(waits, to, 1)
        np.add.at(gives, to, w)                     # what it took from placed things no longer holds it back
        front = np.unique(to[waits[to] <= 0]) if len(to) else np.zeros(0, np.int64)
    return level


def _columns_of(level: np.ndarray, size: np.ndarray, a: np.ndarray, b: np.ndarray, aspect: float, frames: int,
                place: np.ndarray | None = None) -> np.ndarray:
    """Left and top of every thing: one block of columns per step, things near what they are connected with, columns
    so high that the whole comes out about `aspect` times as wide as high. The first `frames` things are frames. Everything
    stands on common rows; `place` decides between equals."""
    k = len(level)
    at = np.zeros((k, 2))
    if not k:
        return at
    shut = (np.arange(k) < frames) & (size[:, 1] == FOLD_H)
    open_ = (np.arange(k) < frames) & ~shut
    # how many rows each takes, and where in them it starts
    rows = np.where(open_, np.round((size[:, 1] - HEAD - PAD + GAP_Y) / ROW) + 2, np.where(shut, 2, 1)).astype(np.int64)
    inset = np.where(open_, ROW - HEAD, np.where(shut, (2 * ROW - GAP_Y - FOLD_H) / 2, 0.0))
    steps = int(level.max()) + 1
    area = float(((size[:, 0] + GAP_X) * rows * ROW).sum())
    high = max(int(rows.max()), int(np.sqrt(area / aspect) / ROW), 14)
    by_place = np.argsort(place, kind="stable") if place is not None else np.arange(k)
    order = np.empty(k)                             # where it stands in its step, from 0 to 1
    order[by_place] = np.arange(k, dtype=float)
    by_level = by_place[np.argsort(level[by_place], kind="stable")]
    cut = np.searchsorted(level[by_level], np.arange(steps + 1))
    blocks = [by_level[cut[s]:cut[s + 1]] for s in range(steps)]
    for block in blocks:
        order[block] = (np.arange(len(block)) + 0.5) / max(1, len(block))
    deg = np.bincount(a, minlength=k) + np.bincount(b, minlength=k)
    for turn in range(4 if k < 200_000 else 1):     # nearer to what it is connected with, a few times over
        pull = np.bincount(b, order[a], minlength=k) + np.bincount(a, order[b], minlength=k)
        want = np.where(deg > 0, pull / np.maximum(deg, 1), order)
        for block in blocks if turn % 2 == 0 else reversed(blocks):
            if len(block) > 1:
                rank = np.argsort(np.round(want[block], 9), kind="stable")
                order[block[rank]] = (np.arange(len(block)) + 0.5) / len(block)
    x = 0.0
    tops = []
    packed = [bool((block < frames).any()) and len(block) <= 400 for block in blocks]
    if any(packed):                                 # frames of all sizes: the height that shows everything largest
        def look(h):
            wide, most = 0.0, 1
            for block, pack in zip(blocks, packed):
                wide += LANE
                if pack:
                    col = _first_fit(rows[by_seq[int(block[0])]], h)
                    wide += sum(float(size[by_seq[int(block[0])][col == c], 0].max()) + STACK for c in range(int(col.max()) + 1))
                    most = max(most, max(int(rows[by_seq[int(block[0])]][col == c].sum()) for c in range(int(col.max()) + 1)))
                else:
                    parts = int(np.ceil(rows[block].sum() / h))
                    wide += parts * (float(size[block, 0].max()) + GAP_X)
                    most = max(most, int(np.ceil(rows[block].sum() / parts)))
            return max(wide / aspect, most * ROW)
        by_seq = {int(block[0]): block[np.argsort(place[block] if place is not None else order[block], kind="stable")] for block in blocks}
        least = max(int(rows[:frames].max()), 10)
        high = min(range(least, least + 40), key=look)
    for block, pack in zip(blocks, packed):
        seq = block[np.argsort(order[block], kind="stable")]
        if pack:                                    # by type, each where there is room for it
            seq = by_seq[int(block[0])]
            col = _first_fit(rows[seq], high)
            parts = int(col.max()) + 1
        else:                                       # columns of about the same height, in order
            tall = np.cumsum(rows[seq])
            parts = max(1, int(np.ceil(tall[-1] / high - 1e-9)))
            col = np.minimum(((tall - rows[seq] / 2) / (tall[-1] / parts)).astype(np.int64), parts - 1)
        for c in range(parts):
            mine = seq[col == c]
            if not len(mine):
                continue
            row = np.concatenate(([0], np.cumsum(rows[mine])[:-1]))
            at[mine, 0], at[mine, 1] = x, row * ROW + inset[mine]
            if (mine < frames).any():               # a box beside frames stands in line with those inside them
                at[mine[mine >= frames], 0] += PAD
            tops.append((mine, int(row[-1] + rows[mine[-1]])))
            x += float(size[mine, 0].max()) + (STACK if mine[0] < frames else GAP_X)
        x += LANE - GAP_X
    tallest = max(h for _m, h in tops)
    col = np.empty(k, dtype=np.int64)
    for c, (mine, h) in enumerate(tops):            # every column stands in the middle of the height, on whole rows
        at[mine, 1] += (tallest - h) // 2 * ROW
        col[mine] = c
    skips = np.bincount(b[col[b] - col[a] > 1], minlength=k) > 0
    over = np.bincount(a[col[b] - col[a] > 1], minlength=k) > 0
    for c, (mine, h) in enumerate(tops):
        i = int(mine[0])
        if len(mine) == 1 and i >= frames:          # alone in its column
            if skips[i] and (c == 0 or len(tops[c - 1][0]) > 1):    # level with a free lane, where the lines from further left come
                at[i, 1] = (tallest + 1) // 2 * ROW - ROW / 2
            elif over[i]:                           # its lines pass over what stands in between
                at[i, 1] -= 2 * ROW if tallest < 3 else 0
    return at


def _around(side: np.ndarray, size: np.ndarray, many: np.ndarray, place: np.ndarray, frames: int, aspect: float, now: list | None = None):
    """With frames around the one thing the page is about (side 0): what leads to it (side -1) stands on the left, what follows
    (side 1) on the right. Each side fills two shelves with a free lane between them, where all lines run, or one column.
    `many`: how many boxes are in an open frame. `now`: for each frame how many columns it has and on which shelf it stands
    (-1 upper, 1 lower): what changes that has to be worth it. -> (left and top of everything, how many rows an open frame gets)"""
    order = np.argsort(place, kind="stable")
    parts = []                                          # per side: the frames in order, then what has none, as one block
    for s in (-1, 1):
        mine = order[side[order] == s]
        parts.append((mine[mine < frames].tolist(), mine[mine >= frames]))

    def fit(way, part, high):
        """The best way for a side to stand with at most `high` rows in a frame: (what it costs, width, [(thing, x, y, rows)])."""
        things, loose = part
        blocks, new = [], 0                             # (thing, width, height, rows); how many frames get another shape
        for u in things:
            if many[u]:
                cols = -(-int(many[u]) // high)
                rows = -(-int(many[u]) // cols)
                blocks.append((u, 2 * PAD + cols * BOX_W + (cols - 1) * GAP_X, HEAD + rows * ROW - GAP_Y + PAD, rows))
                new += now is not None and now[u][0] not in (0, cols)
            else:
                blocks.append((u, float(size[u, 0]), float(size[u, 1]), 0))
        if len(loose):
            cols = -(-len(loose) // high)
            rows = -(-len(loose) // cols)
            blocks.append((-1, cols * BOX_W + (cols - 1) * GAP_X, rows * ROW - GAP_Y, rows))
        if not blocks:
            return 0.0, 0.0, []

        def cost(wide, tall, moved=0):                  # how small everything has to be shown, and how much is new about it
            return max((wide + 2 * LANE + BOX_W) / aspect, tall) * (1.0 + 0.05 * new + 0.1 * moved)
        # one below the other
        wide, tall = max(b[1] for b in blocks), sum(b[2] for b in blocks) + STACK * (len(blocks) - 1)
        y, column = -tall / 2, []
        if len(blocks) == 1 and blocks[0][0] < 0 and len(loose) > blocks[0][3]:
            y = GAP_Y / 2 - blocks[0][3] // 2 * ROW     # several columns of boxes: the lane runs between two rows
        for u, _w, h, rows in blocks:
            column.append((u, 0.0 if u >= 0 or len(blocks) == 1 or way > 0 else PAD, y, rows))     # in line with those in frames
            y += h + STACK
        best = (cost(wide, tall), wide, column)
        # two shelves
        for cut in range(1, len(blocks)):
            shelves, wide, tall, moved = [], 0.0, ROW, 0
            for up, shelf in ((True, blocks[:cut]), (False, blocks[cut:])):
                x = 0.0
                for u, w, h, rows in shelf:
                    free = 0 if u >= 0 else (PAD if up else HEAD)           # in line with the boxes inside the frames
                    shelves.append((u, x, -ROW / 2 - free - h if up else ROW / 2 + free, rows))
                    moved += now is not None and u >= 0 and now[u][1] == (1 if up else -1)
                    x += w + STACK
                wide = max(wide, x - STACK)
                tall += max(b[2] for b in shelf)
            c = cost(wide, tall, moved)
            if c < best[0] - 1:
                best = (c, wide, shelves)
        return best

    most = max([1] + many.tolist() + [len(p[1]) for p in parts])
    heights = sorted({h for h in [*range(3, 41), *np.unique(np.geomspace(41, max(42, most), 24).astype(int)).tolist()] if h < most} | {most})
    tried = [[fit(way, part, h) for way, part in zip((-1, 1), parts)] for h in heights]
    left, right = min(tried, key=lambda t: round(max(t[0][0], t[1][0]) + 0.02 * (t[0][0] + t[1][0]), 6))
    at, rows_of = np.zeros((len(side), 2)), np.zeros(len(side), dtype=np.int64)
    x = left[1] + LANE if left[1] else 0.0
    at[side == 0] = (x, -BOX_H / 2)
    for (_cost, _wide, stands), (_things, loose), x0 in ((left, parts[0], 0.0), (right, parts[1], x + BOX_W + LANE)):
        for u, dx, y, rows in stands:
            if u >= 0:
                at[u], rows_of[u] = (x0 + dx, y), rows
            else:
                k = np.arange(len(loose))
                at[loose] = np.column_stack((x0 + dx + k // rows * (BOX_W + GAP_X), y + k % rows * ROW))
    at[:, 1] -= at[:, 1].min()
    return at, rows_of


def _first_fit(rows: np.ndarray, high: int) -> np.ndarray:
    """The column of each thing, when every one goes into the first column that still has room for it."""
    col, used = np.empty(len(rows), dtype=np.int64), []
    for k, r in enumerate(rows.tolist()):
        c = next((c for c, u in enumerate(used) if u + r <= high), -1)
        if c < 0:
            used.append(0)
            c = len(used) - 1
        used[c] += r
        col[k] = c
    return col


def _rows_down(y: float, least: float) -> float:
    """How far down from y to come to `least` or a little below it, in whole rows."""
    return float(np.ceil((least - y) / ROW - 1e-9) * ROW)
