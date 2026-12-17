"""Data model for OSBayN (Open Source Bayesian Network).

A Network holds nodes, arcs, submodels, canvas notes, evidence and scenarios.
Everything that can be seen on screen (and everything embedded in it: sources,
figures, custom fields) lives here and is saved to the .dwm file.

All structural changes go through Network methods so probability tables stay
consistent with the graph.
"""
from __future__ import annotations

import hashlib
import math
import mimetypes
import re
import uuid
from dataclasses import dataclass, field
from typing import Iterable

import numpy as np

FORMAT_VERSION = 1
ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

CHANCE, DECISION, UTILITY = "chance", "decision", "utility"
DEF_TABLE, DEF_NOISY, DEF_EFFECTS, DEF_EXPR = "table", "noisy", "effects", "expression"

STATUSES = ["", "draft", "needs review", "verified"]
RELATIONS = ["", "causes", "raises the chance of", "lowers the chance of", "is a sign of", "is measured by",
             "is associated with", "is a kind of", "is part of", "comes before", "depends on"]
SETTINGS = ["", "General population", "Whole-population statistic", "Community sample",
            "Selected or referred cases",
            "Registry", "Trial", "Other"]      # where the people (or things) in a study came from
CONFOUNDING = ["", "none", "possible"]                 # the arrow button: could something else explain this link?
MEASURES = ["", "Prevalence", "Incidence", "OR", "RR", "HR", "Sensitivity", "Specificity",
            "LR+", "LR-", "PPV", "NPV", "Risk difference", "Correlation", "Other"]


class ModelError(Exception):
    pass


def slugify(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", text.strip()).strip("_").lower()
    if not s:
        s = "node"
    if s[0].isdigit():
        s = "n_" + s
    return s[:60]


def unique_id(base: str, taken) -> str:
    base = slugify(base)
    if base not in taken:
        return base
    i = 2
    while f"{base}_{i}" in taken:
        i += 1
    return f"{base}_{i}"


def new_uid() -> str:
    return uuid.uuid4().hex[:10]


def _clean(v):
    """Make a value JSON-safe (NaN -> None, numpy -> python)."""
    if isinstance(v, np.ndarray):
        return _clean(v.tolist())
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(v, np.integer):
        return int(v)
    return v


def _arr(v, shape=None):
    if v is None:
        return None
    a = np.array(v, dtype=float)  # None -> nan
    if shape is not None:
        a = a.reshape(shape)
    return a


# ---------------------------------------------------------------- embedded info

@dataclass
class Source:
    """One piece of published evidence attached to a node or an arc."""
    uid: str = field(default_factory=new_uid)
    citation: str = ""
    paper_id: str = ""
    doi: str = ""
    pmid: str = ""
    url: str = ""
    year: str = ""
    study_type: str = ""
    measure: str = ""
    value: str = ""
    ci_low: str = ""
    ci_high: str = ""
    p_value: str = ""
    adjustment: str = ""
    comparator: str = ""
    population: str = ""
    n: str = ""
    followup: str = ""
    setting: str = ""       # where the study's cases came from (see SETTINGS); free text is kept as typed
    location: str = ""      # where in the paper (table / figure / page)
    quote: str = ""         # verbatim excerpt
    notes: str = ""
    used: bool = False      # True when numbers in the model were derived from it
    row_id: str = ""        # row id in the Evidence Library, if imported
    figures: list = field(default_factory=list)   # attachment uids

    FIELDS = ["uid", "citation", "paper_id", "doi", "pmid", "url", "year", "study_type", "measure",
              "value", "ci_low", "ci_high", "p_value", "adjustment", "comparator", "population", "n",
              "followup", "setting", "location", "quote", "notes", "used", "row_id", "figures"]

    def to_dict(self):
        d = {}
        for k in self.FIELDS:
            v = getattr(self, k)
            if v not in ("", [], False, None) or k == "uid":
                d[k] = v
        return d

    @classmethod
    def from_dict(cls, d):
        s = cls()
        for k in cls.FIELDS:
            if k in d:
                setattr(s, k, d[k])
        return s

    def short(self) -> str:
        """e.g. 'RR 1.37 (1.14-1.63)'."""
        if not self.measure and not self.value:
            return ""
        t = f"{self.measure} {self.value}".strip()
        if self.ci_low or self.ci_high:
            t += f" ({self.ci_low}–{self.ci_high})"
        return t

    def label(self) -> str:
        c = self.citation.strip()
        if c:
            first = re.split(r"[.,]", c)[0][:40]
            return f"{first} {self.year}".strip() if self.year and self.year not in first else first
        return self.paper_id or self.doi or "Source"

    def link(self) -> str:
        if self.url:
            return self.url
        if self.doi:
            return "https://doi.org/" + self.doi
        if self.pmid:
            return f"https://pubmed.ncbi.nlm.nih.gov/{self.pmid}/"
        return ""

    def paper_keys(self) -> set:
        """What identifies the paper (not the single number taken from it): its ID, DOI, PMID or citation."""
        keys = set()
        for kind, v in (("id", self.paper_id), ("doi", self.doi), ("pmid", self.pmid), ("cite", self.citation)):
            v = " ".join(str(v or "").lower().split())
            if v:
                keys.add((kind, v))
        return keys

    def same_paper(self, other: "Source") -> bool:
        return bool(self.paper_keys() & other.paper_keys())

    def number(self):
        """(value, low, high) as numbers where the reported text is a plain number, else None in that place."""
        from .measures import parse_number
        out = []
        for t in (self.value, self.ci_low, self.ci_high):
            t = str(t or "").strip()
            out.append(parse_number(t.rstrip("%")) if t else None)
        return tuple(out)


# File types come from Python's own fixed table, never from the computer's settings. On Windows those settings can
# answer differently (with Excel installed, .csv reads as "application/vnd.ms-excel"), so the same file would get one
# type on one computer and another after a save and reopen on the next.
_FILE_TYPES = mimetypes.MimeTypes()
for _ext, _type in ((".docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
                    (".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                    (".pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
                    (".dwm", "application/zip"), (".xdsl", "application/xml"), (".net", "text/plain"),
                    (".bif", "text/plain"), (".dne", "text/plain")):
    _FILE_TYPES.add_type(_type, _ext)
del _ext, _type


def file_type(name: str) -> str:
    """The type of a file (a MIME type such as "text/csv"), judged from its name."""
    return _FILE_TYPES.guess_type(name)[0] or "application/octet-stream"


@dataclass
class Attachment:
    """An embedded file (figure, PDF, anything) or a link to a file on disk."""
    uid: str = field(default_factory=new_uid)
    name: str = ""
    mime: str = ""
    blob: str = ""        # key into Network.blobs (sha1) when embedded
    path: str = ""        # path on disk when linked, not embedded
    caption: str = ""
    source: str = ""      # Source.uid it belongs to, optional

    def to_dict(self):
        return {k: v for k, v in self.__dict__.items() if v not in ("", None) or k == "uid"}

    @classmethod
    def from_dict(cls, d):
        a = cls()
        for k, v in d.items():
            if hasattr(a, k):
                setattr(a, k, v)
        return a

    @property
    def is_image(self):
        return self.mime.startswith("image/")


class Info:
    """Embedded information shared by nodes, arcs, submodels and the network."""

    def _init_info(self):
        self.description = ""
        self.notes = ""
        self.sources: list[Source] = []
        self.attachments: list[Attachment] = []
        self.tags: list[str] = []
        self.status = ""
        self.grade = ""
        self.custom: dict[str, str] = {}

    def __getstate__(self):
        """What makes up this object, without the caches (used to tell whether it changed)."""
        d = self.__dict__.copy()
        for k in ("_cpt_cache", "_chain_cache", "_children", "_engine", "_t"):
            d.pop(k, None)
        return d

    def __setattr__(self, key, value):
        """Setting any field marks the object as touched (`_t`), so that the undo history of a very
        large network can look at the touched objects first instead of at every object."""
        object.__setattr__(self, key, value)
        if key[0] != "_":
            self.__dict__["_t"] = True

    def _info_to_dict(self, d):
        if self.description:
            d["description"] = self.description
        if self.notes:
            d["notes"] = self.notes
        if self.sources:
            d["sources"] = [s.to_dict() for s in self.sources]
        if self.attachments:
            d["attachments"] = [a.to_dict() for a in self.attachments]
        if self.tags:
            d["tags"] = list(self.tags)
        if self.status:
            d["status"] = self.status
        if self.grade:
            d["grade"] = self.grade
        if self.custom:
            d["custom"] = dict(self.custom)
        return d

    def _info_from_dict(self, d):
        self.description = d.get("description", "")
        self.notes = d.get("notes", "")
        self.sources = [Source.from_dict(s) for s in d.get("sources", [])]
        self.attachments = [Attachment.from_dict(a) for a in d.get("attachments", [])]
        self.tags = list(d.get("tags", []))
        self.status = d.get("status", "")
        self.grade = d.get("grade", "")
        self.custom = dict(d.get("custom", {}))

    def source_by_uid(self, uid):
        for s in self.sources:
            if s.uid == uid:
                return s
        return None

    def info_text(self) -> str:
        """All embedded text, for search."""
        parts = [self.description, self.notes, " ".join(self.tags), self.status, self.grade]
        parts += [f"{k} {v}" for k, v in self.custom.items()]
        for s in self.sources:
            parts += [s.citation, s.paper_id, s.doi, s.pmid, s.quote, s.notes, s.population, s.measure,
                      s.value, s.location]
        for a in self.attachments:
            parts += [a.name, a.caption]
        return " ".join(p for p in parts if p)


# ---------------------------------------------------------------- nodes

@dataclass
class State:
    name: str
    label: str = ""
    value: float | None = None     # numeric value of the state (for numeric / ranked nodes)
    lo: float | None = None        # range for binned numeric nodes
    hi: float | None = None
    description: str = ""

    def to_dict(self):
        d = {"name": self.name}
        for k in ("label", "value", "lo", "hi", "description"):
            v = getattr(self, k)
            if v not in ("", None):
                d[k] = v
        return d

    @classmethod
    def from_dict(cls, d):
        if isinstance(d, str):
            return cls(d)
        return cls(d["name"], d.get("label", ""), d.get("value"), d.get("lo"), d.get("hi"),
                   d.get("description", ""))


class Node(Info):
    def __init__(self, id: str, name: str = "", kind: str = CHANCE, states: Iterable = ("yes", "no")):
        self._init_info()
        self.id = id
        self.name = name or id
        self.kind = kind
        self.states: list[State] = [s if isinstance(s, State) else State(str(s)) for s in states]
        if kind == UTILITY:
            self.states = []
        self.parents: list[str] = []
        self.def_type = DEF_TABLE
        self.table: np.ndarray | None = None
        self.table_lo: np.ndarray | None = None
        self.table_hi: np.ndarray | None = None
        self.noisy: dict | None = None
        self.effects: dict | None = None
        self.expression: str = ""
        self.param_sources: dict[str, str] = {}   # parameter key -> Source.uid
        self.ordered = False        # states form a scale (ranked node)
        self.icd10 = ""
        self.target = False
        self.submodel = ""          # id of containing submodel ("" = top level)
        self.time = ""              # "" one value for the whole run; "each" a value at every time step
        self.later_of = ""          # id of the node this one is the next-step copy of ("" = an ordinary node)
        # look
        self.x = 0.0
        self.y = 0.0
        self.w = 0.0                # 0 = automatic
        self.color = ""             # "" = automatic (tag color / default)
        self.display = ""           # "" (follow network), "name", "bars", "pie"
        self.watch = False
        self._cpt_cache = None

    # -- states
    @property
    def n(self) -> int:
        return len(self.states)

    @property
    def state_names(self) -> list[str]:
        return [s.name for s in self.states]

    def state_index(self, name) -> int:
        if isinstance(name, (int, np.integer)):
            if 0 <= int(name) < self.n:
                return int(name)
            raise ModelError(f"{self.id}: no state number {name}")
        for i, s in enumerate(self.states):
            if s.name == name:
                return i
        low = str(name).lower()
        for i, s in enumerate(self.states):
            if s.name.lower() == low or (s.label and s.label.lower() == low):
                return i
        raise ModelError(f"{self.id}: no state named {name!r}")

    def state_values(self) -> np.ndarray | None:
        """Numeric value per state, if the node is numeric/ranked."""
        vals = []
        for i, s in enumerate(self.states):
            if s.value is not None:
                vals.append(float(s.value))
            elif s.lo is not None and s.hi is not None:
                vals.append((float(s.lo) + float(s.hi)) / 2)
            elif self.ordered:
                vals.append(float(self.n - 1 - i) / max(1, self.n - 1))   # first = highest
            else:
                return None
        return np.array(vals)

    def invalidate(self):
        self._cpt_cache = None

    def has_uncertainty(self) -> bool:
        if self.def_type == DEF_TABLE:
            return self.table_lo is not None and bool(np.any(~np.isnan(self.table_lo)))
        if self.def_type == DEF_NOISY and self.noisy:
            return bool(self.noisy.get("ci")) or bool(self.noisy.get("leak_ci"))
        if self.def_type == DEF_EFFECTS and self.effects:
            if self.effects.get("baseline_ci"):
                return True
            for p in self.effects.get("factors", {}).values():
                for f in p.values():
                    if f.get("lo") is not None:
                        return True
        return False

    def to_dict(self):
        d = {"id": self.id, "name": self.name, "kind": self.kind,
             "states": [s.to_dict() for s in self.states], "parents": list(self.parents),
             "def": self.def_type, "x": round(self.x, 1), "y": round(self.y, 1)}
        if self.table is not None:
            d["table"] = _clean(self.table)
        if self.table_lo is not None and np.any(~np.isnan(self.table_lo)):
            d["table_lo"] = _clean(self.table_lo)
            d["table_hi"] = _clean(self.table_hi)
        if self.noisy:
            d["noisy"] = _clean(self.noisy)
        if self.effects:
            d["effects"] = _clean(self.effects)
        if self.expression:
            d["expression"] = self.expression
        if self.param_sources:
            d["param_sources"] = dict(self.param_sources)
        for k in ("ordered", "icd10", "target", "submodel", "time", "later_of", "w", "color", "display", "watch"):
            v = getattr(self, k)
            if v:
                d[k] = v
        return self._info_to_dict(d)

    @classmethod
    def from_dict(cls, d):
        n = cls(d["id"], d.get("name", ""), d.get("kind", CHANCE), [State.from_dict(s) for s in d.get("states", [])])
        n.parents = list(d.get("parents", []))
        n.def_type = d.get("def", DEF_TABLE)
        n.table = _arr(d.get("table"))
        n.table_lo = _arr(d.get("table_lo"))
        n.table_hi = _arr(d.get("table_hi"))
        n.noisy = d.get("noisy")
        n.effects = d.get("effects")
        n.expression = d.get("expression", "")
        n.param_sources = dict(d.get("param_sources", {}))
        for k in ("ordered", "icd10", "target", "submodel", "time", "later_of", "w", "color", "display", "watch"):
            if k in d:
                setattr(n, k, d[k])
        n.x = float(d.get("x", 0))
        n.y = float(d.get("y", 0))
        n._info_from_dict(d)
        return n


class Arc(Info):
    """A link from parent to child. `used=False` records a relationship for reference only:
    it is drawn, holds sources, but takes no part in the calculation (so it may point 'backwards')."""

    def __init__(self, parent: str, child: str, used: bool = True):
        self._init_info()
        self.parent = parent
        self.child = child
        self.used = used
        self.width = 0.0     # 0 = automatic
        self.color = ""
        self.style = ""      # "", "dash", "dot"
        self.label = ""      # "" = automatic (from first used source)
        self.relation = ""   # how the parent relates to the child, in words ("causes", "is a sign of", ...)
        self.confounding = ""   # could something else explain this link? "" not set, "none" clean, "possible" maybe

    @property
    def key(self):
        return (self.parent, self.child)

    def auto_label(self) -> str:
        """The text drawn on the arrow: your own label, else the reported measure of the study the model uses
        (or of the first study), with a count when the arrow holds more than one."""
        if self.label:
            return self.label
        with_number = [s for s in self.sources if s.short()]
        if not with_number:
            return ""
        first = next((s for s in with_number if s.used), with_number[0])
        text = first.short().split(" (")[0]
        if len(self.sources) > 1:
            text += f" · {len(self.sources)} studies"
        return text

    def to_dict(self):
        d = {"parent": self.parent, "child": self.child}
        if not self.used:
            d["used"] = False
        for k in ("width", "color", "style", "label", "relation", "confounding"):
            if getattr(self, k):
                d[k] = getattr(self, k)
        return self._info_to_dict(d)

    def info_text(self) -> str:
        return (self.relation + " " + super().info_text()).strip()

    @classmethod
    def from_dict(cls, d):
        a = cls(d["parent"], d["child"], d.get("used", True))
        for k in ("width", "color", "style", "label", "relation", "confounding"):
            if k in d:
                setattr(a, k, d[k])
        if a.confounding not in CONFOUNDING:
            a.confounding = ""
        a._info_from_dict(d)
        return a


class Submodel(Info):
    def __init__(self, id: str, name: str = "", parent: str = ""):
        self._init_info()
        self.id = id
        self.name = name or id
        self.parent = parent
        self.x = 0.0
        self.y = 0.0
        self.color = ""

    def to_dict(self):
        d = {"id": self.id, "name": self.name, "parent": self.parent, "x": round(self.x, 1), "y": round(self.y, 1)}
        if self.color:
            d["color"] = self.color
        return self._info_to_dict(d)

    @classmethod
    def from_dict(cls, d):
        s = cls(d["id"], d.get("name", ""), d.get("parent", ""))
        s.x, s.y, s.color = float(d.get("x", 0)), float(d.get("y", 0)), d.get("color", "")
        s._info_from_dict(d)
        return s


@dataclass
class TextBox:
    uid: str = field(default_factory=new_uid)
    text: str = ""
    x: float = 0.0
    y: float = 0.0
    w: float = 220.0
    h: float = 80.0
    submodel: str = ""
    color: str = ""

    def to_dict(self):
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, d):
        t = cls()
        for k, v in d.items():
            if hasattr(t, k):
                setattr(t, k, v)
        return t


@dataclass
class Case:
    """A named scenario: a saved set of evidence."""
    name: str = "Scenario"
    evidence: dict = field(default_factory=dict)
    notes: str = ""
    color: str = ""
    uid: str = field(default_factory=new_uid)
    # the answers this scenario should give: [{"node": id, "state": name, "value": chance 0-1, "tol": allowed difference}]
    expect: list = field(default_factory=list)
    # findings this scenario lost because their node was deleted ("Heavy traffic = yes"): with expected answers
    # the scenario then asks another question than the one the answers were written for
    lost: list = field(default_factory=list)

    def to_dict(self):
        d = {"uid": self.uid, "name": self.name, "evidence": _clean(self.evidence), "notes": self.notes,
             "color": self.color}
        if self.expect:
            d["expect"] = _clean(self.expect)
        if self.lost:
            d["lost"] = [str(x) for x in self.lost]
        return d

    @classmethod
    def from_dict(cls, d):
        return cls(d.get("name", "Scenario"), dict(d.get("evidence", {})), d.get("notes", ""), d.get("color", ""),
                   d.get("uid") or new_uid(), [dict(e) for e in d.get("expect", []) if isinstance(e, dict)],
                   [str(x) for x in d.get("lost", [])])


# ---------------------------------------------------------------- network

DEFAULT_TAG_COLORS = ["#4C78A8", "#59A14F", "#E0803A", "#B6586B", "#7B66B5", "#3E9A99", "#B8962E", "#7A8794"]


class Network(Info):
    def __init__(self, name: str = "Untitled"):
        self._init_info()
        self.name = name
        self.nodes: dict[str, Node] = {}
        self.arcs: dict[tuple, Arc] = {}
        self.submodels: dict[str, Submodel] = {}
        self.textboxes: list[TextBox] = []
        self.cases: list[Case] = []
        self.evidence: dict[str, dict] = {}
        self.blobs: dict[str, bytes] = {}
        self.tag_colors: dict[str, str] = {}
        self.settings: dict = {}
        self.scripts: dict[str, str] = {}
        # revision counters used by the engine cache and the interface
        self.struct_rev = 0
        self.param_rev = 0
        self.evid_rev = 0
        self._children = None
        self._engine = None
        self.kept = None        # answers (and an unfinished long run) to save with the file; never part of to_dict

    # ---- revision helpers
    def touch_structure(self, keep_children: bool = False):
        """Record that nodes or arrows changed. `keep_children` is for the two operations that update the
        children map themselves (adding a node, adding an arrow), so that building a network of thousands
        of nodes does not rebuild the map once per arrow."""
        self.struct_rev += 1
        self.param_rev += 1
        if not keep_children:
            self._children = None

    def touch_params(self, node: Node | None = None):
        self.param_rev += 1
        if node is not None:
            node.invalidate()

    def touch_evidence(self):
        self.evid_rev += 1

    # ---- access
    def __getitem__(self, key):
        from .api import NodeHandle
        return NodeHandle(self, self.node(key))

    def __contains__(self, key):
        return key in self.nodes

    def __len__(self):
        return len(self.nodes)

    def node(self, key) -> Node:
        if isinstance(key, Node):
            return key
        n = self.nodes.get(key)
        if n is not None:
            return n
        low = str(key).lower()
        for n in self.nodes.values():
            if n.name.lower() == low:
                return n
        raise ModelError(f"No node called {key!r}")

    def children_map(self) -> dict[str, list[str]]:
        if self._children is None:
            ch = {k: [] for k in self.nodes}
            for n in self.nodes.values():
                for p in n.parents:
                    ch[p].append(n.id)
            self._children = ch
        return self._children

    def arcs_of(self, id: str) -> list:
        """Every arrow that touches the node: the ones coming in first, then the ones going out."""
        return [a for a in self.arcs.values() if a.child == id] + [a for a in self.arcs.values() if a.parent == id]

    def holders(self) -> list:
        """Everything that can carry sources: (where, holder) with where = ("net",), ("node", id), ("arc", parent, child)
        or ("sub", id)."""
        out = [(("net",), self)]
        out += [(("node", n.id), n) for n in self.nodes.values()]
        out += [(("arc", a.parent, a.child), a) for a in self.arcs.values()]
        out += [(("sub", s.id), s) for s in self.submodels.values()]
        return out

    def where_label(self, where) -> str:
        if where[0] == "node" and where[1] in self.nodes:
            return self.nodes[where[1]].name
        if where[0] == "arc" and where[1] in self.nodes and where[2] in self.nodes:
            return f"{self.nodes[where[1]].name} → {self.nodes[where[2]].name}"
        if where[0] == "sub" and where[1] in self.submodels:
            return self.submodels[where[1]].name
        return "The whole network"

    def cited_elsewhere(self, source: Source) -> list:
        """Other places that cite the same paper as `source`: [(where, source there)]."""
        if not source.paper_keys():
            return []
        out = []
        for where, h in self.holders():
            for s in h.sources:
                if s is not source and s.uid != source.uid and s.same_paper(source):
                    out.append((where, s))
        return out

    def children(self, id) -> list[str]:
        return self.children_map()[id]

    def ancestors(self, ids) -> set[str]:
        if isinstance(ids, str):
            ids = [ids]
        seen, stack = set(), list(ids)
        while stack:
            for p in self.nodes[stack.pop()].parents:
                if p not in seen:
                    seen.add(p)
                    stack.append(p)
        return seen

    def descendants(self, ids) -> set[str]:
        if isinstance(ids, str):
            ids = [ids]
        ch = self.children_map()
        seen, stack = set(), list(ids)
        while stack:
            for c in ch[stack.pop()]:
                if c not in seen:
                    seen.add(c)
                    stack.append(c)
        return seen

    def markov_blanket(self, id) -> set[str]:
        ch = self.children(id)
        mb = set(self.nodes[id].parents) | set(ch)
        for c in ch:
            mb |= set(self.nodes[c].parents)
        mb.discard(id)
        return mb

    def topological_order(self) -> list[str]:
        indeg = {k: len(n.parents) for k, n in self.nodes.items()}
        ch = self.children_map()
        ready = [k for k in self.nodes if indeg[k] == 0]
        out = []
        while ready:
            k = ready.pop()
            out.append(k)
            for c in ch[k]:
                indeg[c] -= 1
                if indeg[c] == 0:
                    ready.append(c)
        if len(out) != len(self.nodes):
            raise ModelError("The network has a cycle")
        return out

    def would_cycle(self, parent, child) -> bool:
        return parent == child or parent in self.descendants(child)

    def parent_cards(self, node: Node) -> tuple:
        return tuple(self.nodes[p].n for p in node.parents)

    # ---- nodes
    def add_node(self, id: str | None = None, name: str = "", kind: str = CHANCE, states=("yes", "no"),
                 parents=(), cpt=None, x: float = 0.0, y: float = 0.0, submodel: str = "", **info) -> Node:
        if id is None:
            id = unique_id(name or "node", self.nodes)
        if not ID_RE.match(id):
            raise ModelError(f"{id!r} is not a valid identifier (letters, digits and _ only; cannot start with a digit)")
        if id in self.nodes:
            raise ModelError(f"A node with identifier {id!r} already exists")
        n = Node(id, name or id.replace("_", " ").capitalize() if not name else name, kind, states)
        n.x, n.y, n.submodel = x, y, submodel
        for k, v in info.items():
            setattr(n, k, v)
        self.nodes[id] = n
        self._reset_table(n)
        if self._children is not None:
            self._children[id] = []
        self.touch_structure(keep_children=True)
        for p in parents:
            self.add_arc(p, id)
        if cpt is not None:
            self.set_table(id, cpt)
        return n

    def remove_node(self, id: str):
        if id not in self.nodes:
            raise KeyError(id)
        gone_name = self.nodes[id].name or id
        for c in list(self.children(id)):
            self.remove_arc(id, c)
        for k in [k for k in self.arcs if id in k]:
            del self.arcs[k]
        del self.nodes[id]
        self.evidence.pop(id, None)
        for c in self.cases:
            e = c.evidence.pop(id, None)
            if c.expect:
                if e is not None:
                    c.lost.append(f"{gone_name} = {e.get('state', 'an uncertain finding')}")
                c.expect = [e for e in c.expect if e.get("node") != id]
        for m in self.nodes.values():
            if m.later_of == id:
                m.later_of = ""             # its next-step copy becomes an ordinary node
        t = self.settings.get("time")
        if isinstance(t, dict) and t.get("findings"):
            t["findings"] = [f for f in t["findings"] if f.get("node") != id]
        self.touch_structure()

    def rename_node(self, old: str, new: str):
        if old == new:
            return
        if not ID_RE.match(new):
            raise ModelError(f"{new!r} is not a valid identifier")
        if new in self.nodes:
            raise ModelError(f"A node with identifier {new!r} already exists")
        n = self.nodes[old]
        self.nodes = {(new if k == old else k): v for k, v in self.nodes.items()}
        n.id = new
        pat = re.compile(rf"\b{re.escape(old)}\b")
        for m in self.nodes.values():
            if old in m.parents:
                m.parents = [new if p == old else p for p in m.parents]
                for d in (m.noisy, m.effects):
                    if d:
                        for key in ("strengths", "ci", "factors", "ref"):
                            if key in d and old in d[key]:
                                d[key][new] = d[key].pop(old)
                if m.expression:
                    m.expression = pat.sub(new, m.expression)
                m.param_sources = {pat.sub(new, k): v for k, v in m.param_sources.items()}
                m.invalidate()
        self.arcs = {((new if a.parent == old else a.parent), (new if a.child == old else a.child)): a
                     for a in self.arcs.values()}
        for a in self.arcs.values():
            if a.parent == old:
                a.parent = new
            if a.child == old:
                a.child = new
        if old in self.evidence:
            self.evidence[new] = self.evidence.pop(old)
        for c in self.cases:
            if old in c.evidence:
                c.evidence[new] = c.evidence.pop(old)
            for e in c.expect:
                if e.get("node") == old:
                    e["node"] = new
        for m in self.nodes.values():
            if m.later_of == old:
                m.later_of = new
        t = self.settings.get("time")
        if isinstance(t, dict):
            for f in t.get("findings", []):
                if f.get("node") == old:
                    f["node"] = new
        self.touch_structure()

    # ---- arcs
    def add_arc(self, parent: str, child: str, used: bool = True) -> Arc:
        if parent not in self.nodes or child not in self.nodes:
            raise ModelError("Both ends of an arc must be existing nodes")
        if (parent, child) in self.arcs:
            return self.arcs[(parent, child)]
        if parent == child:
            raise ModelError("A node cannot point to itself")
        p, c = self.nodes[parent], self.nodes[child]
        if p.kind == UTILITY:
            raise ModelError("A utility node cannot have children")
        if used:
            if self.would_cycle(parent, child):
                raise ModelError("That arrow would create a loop. Add it as a reference-only arrow instead.")
        a = Arc(parent, child, used)
        self.arcs[(parent, child)] = a
        if used:
            self._attach_parent(c, p)
            if self._children is not None and child not in self._children[parent]:
                self._children[parent].append(child)
        self.touch_structure(keep_children=True)
        return a

    def remove_arc(self, parent: str, child: str):
        a = self.arcs.pop((parent, child), None)
        if a is not None and a.used and child in self.nodes:
            self._detach_parent(self.nodes[child], parent)
        self.touch_structure()

    def set_arc_used(self, parent: str, child: str, used: bool):
        a = self.arcs[(parent, child)]
        if a.used == used:
            return
        c = self.nodes[child]
        if used:
            if self.would_cycle(parent, child):
                raise ModelError("Using this arrow in the calculation would create a loop")
            a.used = True
            self._attach_parent(c, self.nodes[parent])
        else:
            a.used = False
            self._detach_parent(c, parent)
        self.touch_structure()

    def _attach_parent(self, c: Node, p: Node):
        if p.id in c.parents:
            return
        c.parents.append(p.id)
        if c.kind == DECISION:
            return
        if c.table is not None:
            axis = len(c.parents) - 1
            c.table = np.repeat(np.expand_dims(c.table, axis), p.n, axis=axis)
            for nm in ("table_lo", "table_hi"):
                t = getattr(c, nm)
                if t is not None:
                    setattr(c, nm, np.repeat(np.expand_dims(t, axis), p.n, axis=axis))
        else:
            self._reset_table(c)
        if c.noisy:
            c.noisy.setdefault("strengths", {})[p.id] = {}
        if c.effects:
            c.effects.setdefault("factors", {})[p.id] = {}
        c.invalidate()

    def _detach_parent(self, c: Node, pid: str):
        if pid not in c.parents:
            return
        axis = c.parents.index(pid)
        c.parents.remove(pid)
        if c.kind != DECISION and c.table is not None:
            c.table = c.table.mean(axis=axis)
            for nm in ("table_lo", "table_hi"):
                t = getattr(c, nm)
                if t is not None:
                    with np.errstate(all="ignore"):
                        import warnings
                        with warnings.catch_warnings():
                            warnings.simplefilter("ignore")
                            setattr(c, nm, np.nanmean(t, axis=axis))
            if c.kind == CHANCE:
                c.table = normalize_rows(c.table)
        for d in (c.noisy, c.effects):
            if d:
                for key in ("strengths", "ci", "factors", "ref"):
                    if key in d:
                        d[key].pop(pid, None)
        c.param_sources = {k: v for k, v in c.param_sources.items() if pid not in re.split(r"[:,]", k)}
        c.invalidate()

    def reorder_parents(self, child: str, order: list[str]):
        c = self.nodes[child]
        if sorted(order) != sorted(c.parents):
            raise ModelError("New order must contain the same parents")
        perm = [c.parents.index(p) for p in order]
        if c.kind != DECISION and c.table is not None:
            extra = [len(perm)] if c.kind == CHANCE else []
            for nm in ("table", "table_lo", "table_hi"):
                t = getattr(c, nm)
                if t is not None:
                    setattr(c, nm, np.transpose(t, perm + extra))
        c.parents = list(order)
        c.param_sources = {}
        c.invalidate()
        self.touch_structure()

    # ---- tables and states
    def _reset_table(self, n: Node):
        cards = self.parent_cards(n)
        if n.kind == CHANCE:
            n.table = np.full(cards + (n.n,), 1.0 / max(1, n.n))
        elif n.kind == UTILITY:
            n.table = np.zeros(cards)
        else:
            n.table = None
        n.table_lo = n.table_hi = None
        n.invalidate()

    def set_table(self, id: str, values, normalize: bool = False):
        n = self.nodes[id]
        cards = self.parent_cards(n)
        shape = cards + ((n.n,) if n.kind == CHANCE else ())
        a = np.array(values, dtype=float)
        if a.size != int(np.prod(shape)):
            raise ModelError(f"{id}: table needs {int(np.prod(shape))} numbers "
                             f"({' x '.join(map(str, shape))}), got {a.size}")
        a = a.reshape(shape)
        if n.kind == CHANCE:
            if np.any(a < 0):
                raise ModelError(f"{id}: probabilities cannot be negative")
            if normalize:
                a = normalize_rows(a)
        n.table = a
        n.def_type = DEF_TABLE
        self.touch_params(n)

    def _same_on_twin(self, id: str, do):
        """A node and its next-step copy are one quantity at two moments, so they keep the same
        states: a change to the states of one is made on the other as well."""
        if getattr(self, "_twinning", False):
            return
        n = self.nodes[id]
        others = [n.later_of] if n.later_of in self.nodes else []
        others += [m.id for m in self.nodes.values() if m.later_of == id]
        if not others:
            return
        self._twinning = True
        try:
            for o in others:
                if o != id:
                    do(o)
        finally:
            self.__dict__.pop("_twinning", None)

    def set_states(self, id: str, names: list[str]):
        """Replace the state list (table reset to uniform if the count changes)."""
        n = self.nodes[id]
        names = [str(s) for s in names]
        if len(set(names)) != len(names) or not all(names):
            raise ModelError("State names must be unique and not empty")
        self._same_on_twin(id, lambda o: self.set_states(o, names))
        same = len(names) == n.n
        old = n.states
        n.states = [State(nm) if i >= len(old) else State(nm, old[i].label, old[i].value, old[i].lo, old[i].hi,
                                                           old[i].description) for i, nm in enumerate(names)]
        if not same:
            self._states_changed(n)
        self.touch_structure()

    def add_state(self, id: str, name: str | None = None, index: int | None = None):
        n = self.nodes[id]
        name = name or unique_id("state", set(n.state_names))
        if name in n.state_names:
            raise ModelError(f"{id} already has a state named {name!r}")
        index = n.n if index is None else index
        self._same_on_twin(id, lambda o: self.add_state(o, name, index))
        n.states.insert(index, State(name))
        if n.kind == CHANCE and n.table is not None:
            n.table = np.insert(n.table, index, 0.0, axis=-1)
            for nm in ("table_lo", "table_hi"):
                t = getattr(n, nm)
                if t is not None:
                    setattr(n, nm, np.insert(t, index, np.nan, axis=-1))
        self._resize_in_children(n, index, add=True)
        self.evidence.pop(id, None)
        self.touch_structure()

    def remove_state(self, id: str, index: int):
        n = self.nodes[id]
        if n.n <= 2 and n.kind != DECISION or n.n <= 1:
            raise ModelError("A node needs at least two states")
        self._same_on_twin(id, lambda o: self.remove_state(o, index))
        n.states.pop(index)
        if n.kind == CHANCE and n.table is not None:
            n.table = normalize_rows(np.delete(n.table, index, axis=-1))
            for nm in ("table_lo", "table_hi"):
                t = getattr(n, nm)
                if t is not None:
                    setattr(n, nm, np.delete(t, index, axis=-1))
        self._resize_in_children(n, index, add=False)
        self.evidence.pop(id, None)
        self.touch_structure()

    def rename_state(self, id: str, index: int, new: str):
        n = self.nodes[id]
        new = str(new).strip()
        if not new:
            raise ModelError("A state needs a name")
        if new in n.state_names and n.state_names.index(new) != index:
            raise ModelError(f"{id} already has a state named {new!r}")
        old = n.states[index].name
        self._same_on_twin(id, lambda o: self.rename_state(o, index, new))
        n.states[index].name = new
        for cid in self.children(id):
            c = self.nodes[cid]
            for d in (c.noisy, c.effects):
                if d:
                    for key in ("strengths", "ci", "factors"):
                        if key in d and id in d[key] and old in d[key][id]:
                            d[key][id][new] = d[key][id].pop(old)
                    if d.get("ref", {}).get(id) == old:
                        d["ref"][id] = new
            c.invalidate()
        ev = self.evidence.get(id)
        if ev and ev.get("state") == old:
            ev["state"] = new
        for cs in self.cases:
            ev = cs.evidence.get(id)
            if ev and ev.get("state") == old:
                ev["state"] = new
            for e in cs.expect:
                if e.get("node") == id and e.get("state") == old:
                    e["state"] = new
        t = self.settings.get("time")
        if isinstance(t, dict):
            for f in t.get("findings", []):
                if f.get("node") == id and f.get("state") == old:
                    f["state"] = new
        self.touch_params(n)

    def move_state(self, id: str, index: int, new_index: int):
        n = self.nodes[id]
        order = list(range(n.n))
        order.insert(new_index, order.pop(index))
        self._same_on_twin(id, lambda o: self.move_state(o, index, new_index))
        n.states = [n.states[i] for i in order]
        if n.kind == CHANCE and n.table is not None:
            for nm in ("table", "table_lo", "table_hi"):
                t = getattr(n, nm)
                if t is not None:
                    setattr(n, nm, np.take(t, order, axis=-1))
        for cid in self.children(id):
            c = self.nodes[cid]
            if c.kind != DECISION and c.table is not None:
                ax = c.parents.index(id)
                for nm in ("table", "table_lo", "table_hi"):
                    t = getattr(c, nm)
                    if t is not None:
                        setattr(c, nm, np.take(t, order, axis=ax))
            c.invalidate()
        self.touch_structure()

    def _states_changed(self, n: Node):
        self._reset_table(n)
        for cid in self.children(n.id):
            c = self.nodes[cid]
            if c.kind != DECISION:
                self._reset_table(c)
        self.evidence.pop(n.id, None)

    def _resize_in_children(self, n: Node, index: int, add: bool):
        for cid in self.children(n.id):
            c = self.nodes[cid]
            if c.kind == DECISION or c.table is None:
                continue
            ax = c.parents.index(n.id)
            for nm in ("table", "table_lo", "table_hi"):
                t = getattr(c, nm)
                if t is None:
                    continue
                if add:
                    src = np.take(t, [min(index, t.shape[ax] - 1)], axis=ax)
                    t = np.insert(t, [index], src, axis=ax)
                else:
                    t = np.delete(t, index, axis=ax)
                setattr(c, nm, t)
            c.invalidate()

    # ---- definition type
    def set_def_type(self, id: str, def_type: str):
        """Switch how a node's probabilities are defined, converting sensibly."""
        from . import definitions as D
        n = self.nodes[id]
        if n.kind != CHANCE or def_type == n.def_type:
            return
        try:
            current = D.full_cpt(self, n).copy()
        except ModelError:
            current = None            # the old definition was broken or too large: start fresh
        if def_type == DEF_TABLE:
            if current is None:
                self._reset_table(n)
            else:
                n.table = current
            n.table_lo = n.table_hi = None
        elif def_type == DEF_NOISY:
            n.noisy = D.noisy_from_table(self, n) if current is not None else D.default_noisy(self, n)
        elif def_type == DEF_EFFECTS:
            n.effects = D.effects_from_table(self, n) if current is not None else D.default_effects(self, n)
        elif def_type == DEF_EXPR:
            if not n.expression:
                n.expression = D.default_expression(self, n)
        n.def_type = def_type
        n.invalidate()
        self.touch_structure()

    # ---- evidence
    def observe(self, id: str, state):
        n = self.node(id)
        self.evidence[n.id] = {"kind": "hard", "state": n.states[n.state_index(state)].name}
        self.touch_evidence()

    def observe_soft(self, id: str, likelihood):
        n = self.node(id)
        if isinstance(likelihood, dict):
            vec = [0.0] * n.n
            for k, v in likelihood.items():
                vec[n.state_index(k)] = float(v)
        else:
            vec = [float(v) for v in likelihood]
        if len(vec) != n.n or min(vec) < 0 or sum(vec) <= 0:
            raise ModelError(f"{n.id}: soft evidence needs {n.n} non-negative numbers, not all zero")
        self.evidence[n.id] = {"kind": "soft", "likelihood": vec}
        self.touch_evidence()

    def intervene(self, id: str, state):
        n = self.node(id)
        self.evidence[n.id] = {"kind": "do", "state": n.states[n.state_index(state)].name}
        self.touch_evidence()

    def clear_evidence(self, id: str | None = None):
        if id is None:
            self.evidence.clear()
        else:
            self.evidence.pop(self.node(id).id, None)
        self.touch_evidence()

    # ---- submodels
    def add_submodel(self, name: str = "Section", parent: str = "", id: str | None = None, x=0.0, y=0.0) -> Submodel:
        id = id or unique_id(name, set(self.submodels) | {""})
        if id in self.submodels:
            raise ModelError(f"A section with identifier {id!r} already exists")
        s = Submodel(id, name, parent)
        s.x, s.y = x, y
        self.submodels[id] = s
        self.touch_structure()
        return s

    def remove_submodel(self, id: str, delete_contents: bool = False):
        s = self.submodels[id]
        if delete_contents:
            for sid in self.submodel_descendants(id):
                self.remove_submodel(sid, True) if sid in self.submodels else None
            for n in [n for n in self.nodes.values() if n.submodel == id]:
                self.remove_node(n.id)
            self.textboxes = [t for t in self.textboxes if t.submodel != id]
        else:
            for n in self.nodes.values():
                if n.submodel == id:
                    n.submodel = s.parent
            for m in self.submodels.values():
                if m.parent == id:
                    m.parent = s.parent
            for t in self.textboxes:
                if t.submodel == id:
                    t.submodel = s.parent
        self.submodels.pop(id, None)
        self.touch_structure()

    def submodel_descendants(self, id: str) -> list[str]:
        out, stack = [], [id]
        while stack:
            cur = stack.pop()
            for m in self.submodels.values():
                if m.parent == cur:
                    out.append(m.id)
                    stack.append(m.id)
        return out

    def submodel_path(self, id: str) -> list[str]:
        path = []
        seen = set()
        while id and id in self.submodels and id not in seen:
            seen.add(id)
            path.append(id)
            id = self.submodels[id].parent
        return list(reversed(path))

    def nodes_in(self, sub: str, deep: bool = False) -> list[Node]:
        if not deep:
            return [n for n in self.nodes.values() if n.submodel == sub]
        subs = set(self.submodel_descendants(sub)) | {sub}
        return [n for n in self.nodes.values() if n.submodel in subs]

    def top_container(self, node_id: str, view: str) -> str | None:
        """What represents `node_id` when looking at submodel `view`:
        the node itself ('' prefix-free id) or the id of a child submodel. None if outside."""
        sub = self.nodes[node_id].submodel
        if sub == view:
            return node_id
        path = self.submodel_path(sub)
        if view == "":
            return "@" + path[0] if path else node_id
        if view in path:
            i = path.index(view)
            if i + 1 < len(path):
                return "@" + path[i + 1]
        return None

    # ---- attachments
    def add_blob(self, data: bytes) -> str:
        key = hashlib.sha1(data).hexdigest()
        self.blobs[key] = data
        return key

    def used_blobs(self) -> set[str]:
        keys = set()
        holders = [self] + list(self.nodes.values()) + list(self.arcs.values()) + list(self.submodels.values())
        for h in holders:
            for a in h.attachments:
                if a.blob:
                    keys.add(a.blob)
        return keys

    def tag_color(self, tag: str) -> str:
        if tag not in self.tag_colors:
            self.tag_colors[tag] = DEFAULT_TAG_COLORS[len(self.tag_colors) % len(DEFAULT_TAG_COLORS)]
        return self.tag_colors[tag]

    def all_tags(self) -> list[str]:
        tags = dict.fromkeys(self.tag_colors)
        for n in self.nodes.values():
            for t in n.tags:
                tags[t] = None
        return list(tags)

    # ---- serialization
    def to_dict(self, parts: bool = True) -> dict:
        """The whole network as plain data. With `parts=False` the nodes and arrows are left out
        (the undo history keeps those in blocks of their own)."""
        d = {"format": "dwm", "version": FORMAT_VERSION, "name": self.name,
             "nodes": [n.to_dict() for n in self.nodes.values()] if parts else [],
             "arcs": [a.to_dict() for a in self.arcs.values()] if parts else [],
             "submodels": [s.to_dict() for s in self.submodels.values()],
             "textboxes": [t.to_dict() for t in self.textboxes],
             "cases": [c.to_dict() for c in self.cases],
             "evidence": _clean(self.evidence),
             "tag_colors": dict(self.tag_colors),
             "settings": _clean(self.settings),
             "scripts": dict(self.scripts)}
        return self._info_to_dict(d)

    @classmethod
    def from_dict(cls, d: dict) -> "Network":
        net = cls(d.get("name", "Untitled"))
        net._info_from_dict(d)
        for nd in d.get("nodes", []):
            n = Node.from_dict(nd)
            net.nodes[n.id] = n
        for n in net.nodes.values():
            if n.later_of and (n.later_of not in net.nodes or n.later_of == n.id):
                n.later_of = ""
            n.parents = [p for p in n.parents if p in net.nodes]
            cards = net.parent_cards(n)
            shape = cards + ((n.n,) if n.kind == CHANCE else ())
            if n.kind == DECISION:
                n.table = None
            elif n.table is None or n.table.size != int(np.prod(shape)):
                net._reset_table(n)
            else:
                n.table = n.table.reshape(shape)
                for nm in ("table_lo", "table_hi"):
                    t = getattr(n, nm)
                    if t is not None:
                        setattr(n, nm, t.reshape(shape) if t.size == n.table.size else None)
        for ad in d.get("arcs", []):
            if ad["parent"] in net.nodes and ad["child"] in net.nodes:
                a = Arc.from_dict(ad)
                net.arcs[a.key] = a
        for n in net.nodes.values():          # make sure every used parent has an arc object
            for p in n.parents:
                if (p, n.id) not in net.arcs:
                    net.arcs[(p, n.id)] = Arc(p, n.id, True)
                else:
                    net.arcs[(p, n.id)].used = True
        for a in net.arcs.values():
            if a.used and a.parent not in net.nodes[a.child].parents:
                a.used = False
        for sd in d.get("submodels", []):
            s = Submodel.from_dict(sd)
            net.submodels[s.id] = s
        for n in net.nodes.values():
            if n.submodel and n.submodel not in net.submodels:
                n.submodel = ""
        net.textboxes = [TextBox.from_dict(t) for t in d.get("textboxes", [])]
        net.cases = [Case.from_dict(c) for c in d.get("cases", [])]
        net.evidence = {k: v for k, v in d.get("evidence", {}).items() if k in net.nodes}
        net.tag_colors = dict(d.get("tag_colors", {}))
        net.settings = dict(d.get("settings", {}))
        net.scripts = dict(d.get("scripts", {}))
        net.touch_structure()
        return net

    def copy(self) -> "Network":
        c = Network.from_dict(self.to_dict())
        c.blobs = self.blobs
        return c

    # ---- convenience (delegates to the engine / analysis; see api.py)
    def engine(self):
        from .engine import Engine
        if self._engine is None:
            self._engine = Engine(self)
        return self._engine

    def query(self, id=None, evidence=None, do=None):
        from .api import query
        return query(self, id, evidence, do)

    def what_to_ask_next(self, target, state=None, top=None):
        from .analysis import value_of_information
        rows = value_of_information(self, self.node(target).id, state)
        return rows[:top] if top else rows

    def save(self, path):
        from ..io import native
        native.save(self, path)


def normalize_rows(a: np.ndarray) -> np.ndarray:
    """Make the last axis sum to 1 (uniform where a row is all zero)."""
    a = np.array(a, dtype=float)
    s = a.sum(axis=-1, keepdims=True)
    with np.errstate(all="ignore"):
        out = np.where(s > 0, a / s, 1.0 / a.shape[-1])
    return out
