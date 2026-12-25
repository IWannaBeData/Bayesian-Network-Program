"""Data model for OSBayN (Open Source Bayesian Network).

A Network holds nodes, arcs, submodels, canvas notes, evidence and scenarios.
Everything that can be seen on screen (and everything embedded in it: sources,
figures, custom fields) lives here and is saved to the .dwm file.

All structural changes go through Network methods so probability tables stay
consistent with the graph.
"""
from __future__ import annotations

import copy
import hashlib
import keyword
import math
import mimetypes
import os
import re
import uuid
from dataclasses import dataclass, field
from typing import Iterable

import numpy as np

from . import places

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
MAYBE_FOUND = ["", "connected", "not connected"]        # what looking into a tentative link gave; "" = still to check
EVIDENCE_TYPES = ["", "Disease", "Complication", "Comorbidity", "Symptom", "Sign", "Test or biomarker", "Demographic",
                  "Risk factor", "Behavior", "Treatment", "Genetic", "Prognosis", "Outcome", "Base rate", "Not sorted"]
GENERAL_TYPES = ["", "Cause", "Risk factor", "Condition", "Sign", "Measurement", "Demographic", "Behavior", "Action",
                 "Outcome", "Base rate", "Not sorted"]       # offered when a network is not in medical mode
MEASURES = ["", "Prevalence", "Incidence", "OR", "RR", "HR", "Sensitivity", "Specificity",
            "LR+", "LR-", "PPV", "NPV", "Risk difference", "Correlation", "Other"]


class ModelError(Exception):
    pass


# Words that mean something in an equation cannot be a node's identifier (a node called "Count" gets count_).
_RESERVED = set(keyword.kwlist) | {
    "true", "false", "none", "noisy_or", "noisy_and", "m_from_n", "logistic", "logit", "odds_ratio", "relative_risk",
    "iff", "clip", "val", "state", "count", "exp", "log", "sqrt", "abs", "min", "max", "pow", "round", "all_of",
    "any_of", "pi", "normal"}


def slugify(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", text.strip()).strip("_").lower()
    if not s:
        s = "node"
    if s[0].isdigit():
        s = "n_" + s
    if s in _RESERVED:
        s += "_"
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
    mediated: str = ""      # the steps in between that the paper's own number leaves out
    not_mediated: str = ""  # what it did not account for
    methods: str = ""       # the paper's methods section, word for word
    comparator: str = ""
    population: str = ""
    n: str = ""
    followup: str = ""
    setting: str = ""       # where the study's cases came from (see SETTINGS); free text is kept as typed
    location: str = ""      # where in the paper (table / figure / page)
    quote: str = ""         # verbatim excerpt
    long_quote: str = ""    # a longer verbatim passage around it
    notes: str = ""
    used: bool = False      # True when numbers in the model were derived from it
    row_id: str = ""        # row id in the Evidence Library, if imported
    figures: list = field(default_factory=list)   # attachment uids
    # for ranking studies that disagree (see ranking.py); kept as typed
    journal: str = ""
    impact_factor: str = ""
    citations: str = ""     # how often the paper was cited
    corrections: str = ""   # one of ranking.CORRECTIONS; "" = nobody checked
    correction_note: str = ""   # link to or words of the notice
    rank: str = ""          # the person's own rank (1 = most important)
    impact_estimate: str = ""   # somebody's guess of the impact factor; never shown as the real one
    evidence_type: str = ""     # what it is evidence of (see EVIDENCE_TYPES); free text is kept
    compare_group: str = ""     # studies with the same text measure the same thing and can be compared
    why: str = ""           # why this study is the one in use
    equation: str = ""      # the equation the paper gives, when that is what it gives instead of one number
    custom: dict = field(default_factory=dict)    # fields of your own

    FIELDS = ["uid", "citation", "paper_id", "doi", "pmid", "url", "year", "study_type", "measure",
              "value", "ci_low", "ci_high", "p_value", "adjustment", "mediated", "not_mediated", "methods", "comparator", "population", "n",
              "followup", "setting", "location", "quote", "long_quote", "notes", "used", "row_id", "figures", "journal",
              "impact_factor", "citations", "corrections", "correction_note", "rank", "impact_estimate",
              "evidence_type", "compare_group", "why", "equation", "custom"]

    def to_dict(self):
        d = {}
        for k in self.FIELDS:
            v = getattr(self, k)
            if v not in ("", [], {}, False, None) or k == "uid":
                d[k] = copy.deepcopy(v) if isinstance(v, (list, dict)) else v
        return d

    @classmethod
    def from_dict(cls, d):
        s = cls()
        for k in cls.FIELDS:
            if k in d:
                setattr(s, k, copy.deepcopy(d[k]) if isinstance(d[k], (list, dict)) else d[k])
        return s

    def called(self) -> str:
        """The measure by its own abbreviation where the text gives one: OR for "Odds ratio (OR)"."""
        m = self.measure.strip()
        both = re.fullmatch(r"([^()]+?) *\(([^()]+)\)", m)
        for brief, words in ((both[2], both[1]), (both[1], both[2])) if both else ():
            t = re.fullmatch(r"([a-z]?)([A-Z]{2,5})[+\-−]?", brief.strip())
            if t:
                letters = iter(w[0].upper() for w in re.split(r"[\s-]+", words) if w)
                if all(c in letters for c in t[2]):         # its letters are the first ones of the words, in this order
                    return brief.strip()
        return m

    def brief(self) -> str:
        """The number alone, e.g. 'RR 1.37'."""
        if self.measure.strip() == "%" and self.value:
            return f"{self.value.strip().rstrip('%')}%"
        return f"{self.called()} {self.value}".strip()

    def short(self) -> str:
        """e.g. 'RR 1.37 (1.14–1.63)'."""
        t = self.brief()
        return f"{t} ({self.ci_low}–{self.ci_high})" if (self.measure or self.value) and (self.ci_low or self.ci_high) else t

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


PDF_FOLDERS = ("PDFs", "PDF", "Papers")      # looked in beside a workbook or a network


@dataclass
class Attachment:
    """An embedded file (figure, PDF, anything) or a link to a file on disk."""
    uid: str = field(default_factory=new_uid)
    name: str = ""
    mime: str = ""
    blob: str = ""        # key into Network.blobs (sha1) when embedded
    path: str = ""        # path on disk when linked, not embedded
    member: str = ""      # the linked file is a picture inside the workbook at `path`: its name there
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

    @property
    def is_pdf(self):
        return self.mime == "application/pdf" or (self.path or self.name).lower().endswith(".pdf")

    @property
    def linked(self):
        """The network holds where the file is, not the file itself."""
        return bool(self.path) and not self.blob

    def find(self, network_path: str = "") -> str:
        """Where a linked file is now, or "". When it is not where it was (the folder was moved, or this is another
        computer) it is looked for beside the network file, in the usual folders there, and next to the folders above."""
        if not self.path:
            return ""
        if os.path.isabs(self.path) and os.path.isfile(self.path):
            return self.path
        if not network_path:
            return ""
        base = os.path.dirname(os.path.abspath(network_path))
        stem = os.path.splitext(os.path.basename(network_path))[0]
        parts = places.parts(self.path)
        if not parts:
            return ""
        tries = [os.path.join(base, *parts[-k:]) for k in range(min(4, len(parts)), 0, -1)]
        tries += [os.path.join(base, d, parts[-1]) for d in (stem + " files", "files", *PDF_FOLDERS)]
        return next((p for p in tries if os.path.isfile(p)), "") or places.find(self.path, network_path)


class Info:
    """Embedded information shared by nodes, arcs, submodels and the network."""

    _MORE = ("evidence_type", "diagnostic_type", "missing", "agree", "basis", "basis_from", "basis_note")

    def _init_info(self):
        self.description = ""
        self.notes = ""
        self.sources: list[Source] = []
        self.attachments: list[Attachment] = []
        self.tags: list[str] = []
        self.status = ""
        self.grade = ""
        self.evidence_type = ""     # what kind of thing it is (see EVIDENCE_TYPES); free text is kept
        self.diagnostic_type = ""   # where it belongs in a visit note, for medical mode (see medical.py)
        self.missing = ""           # what is still to be found out, in plain words, separated by semicolons
        self.agree = ""             # what a person or a workbook says about its studies: agree, disagree, ...
        self.basis = ""             # where its numbers stand: "", reported, worked out, guess, not known (see gaps.py)
        self.basis_from = ""        # Source.uid of the study the number comes from
        self.basis_note = ""        # who it was measured in
        self.custom: dict[str, str] = {}

    def __getstate__(self):
        """What makes up this object, without the caches (used to tell whether it changed)."""
        d = self.__dict__.copy()
        for k in ("_exact", "_cpt_cache", "_chain_cache", "_children", "_engine", "_t"):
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
        for k in self._MORE:
            if getattr(self, k):
                d[k] = getattr(self, k)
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
        for k in self._MORE:
            setattr(self, k, d.get(k, ""))
        self.custom = dict(d.get("custom", {}))

    def source_by_uid(self, uid):
        for s in self.sources:
            if s.uid == uid:
                return s
        return None

    def info_text(self) -> str:
        """All embedded text, for search."""
        parts = [self.description, self.notes, " ".join(self.tags), self.status, self.grade, self.evidence_type, self.diagnostic_type, self.missing]
        parts += [f"{k} {v}" for k, v in self.custom.items()]
        for s in self.sources:
            parts += [s.citation, s.paper_id, s.doi, s.pmid, s.quote, s.long_quote, s.notes, s.journal, s.population, s.measure,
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
        self.unit = ""              # of its numbers, for example "g/dL"
        self.reference = ""         # the state that counts as the case while nobody knows and nobody has set it
        self.given_even: list = []  # in a table that is only partly known: the rows that are truly even, as parent states
        self.stays: list = []       # in a network made from a page: [how common it is in everybody, its number without any cause that gave that]
        self.studied_range = ""     # the numbers the study covered, for example "7.2 to 16.8"
        self.graph_data: dict = {}  # data points drawn beside this node's curve, by parent (see fitdata.py); never in the math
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

    def state_for(self, value: float) -> int | None:
        """The state a number falls in: the range that holds it (the end ranges take what lies beyond them),
        else the nearest state value. None when the states have no numbers of their own."""
        ranges = [(float(s.lo), float(s.hi), i) for i, s in enumerate(self.states) if s.lo is not None and s.hi is not None]
        if len(ranges) == self.n and self.n:
            for lo, hi, i in ranges:
                if lo <= value < hi:
                    return i
            return min(ranges, key=lambda r: (min(abs(value - r[0]), abs(value - r[1])), -r[0]))[2]
        if not any(s.value is not None or s.lo is not None for s in self.states):
            return None
        vals = self.state_values()
        return int(np.argmin(np.abs(vals - value))) if vals is not None else None

    def measured(self) -> bool:
        """Whether a number can be typed for this node (9.5 g/dL). False when its states have no numbers, and when the
        numbers only stand in for words in an equation (yes = 1, no = 0): those are picked by name."""
        if self.state_for(0.0) is None:
            return False
        if self.unit or any(s.lo is not None or s.hi is not None for s in self.states):
            return True
        codes = sorted(s.value for s in self.states if s.value is not None)
        plain = codes in ([float(i) for i in range(len(codes))], [float(i + 1) for i in range(len(codes))])
        return not plain or any(re.fullmatch(r"\s*[-+\u2212]?\d+(\.\d+)?\s*", s.label or s.name) for s in self.states)

    def studied(self) -> tuple[float, float] | None:
        """The range of numbers the study behind this node covered (from what was typed), else what its states span."""
        found = re.findall(r"(?<![\d.])-?\d+(?:\.\d+)?", str(self.studied_range or "").replace("\u2212", "-").replace("–", " to "))
        if len(found) >= 2:
            a, b = float(found[0]), float(found[1])
            return min(a, b), max(a, b)
        ends = [float(x) for s in self.states for x in (s.lo, s.hi) if x is not None]
        return (min(ends), max(ends)) if ends else None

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
            return any(isinstance(r, dict) and r.get("lo") is not None for r in self.effects.get("rules") or [])
        return False

    def to_dict(self):
        d = {"id": self.id, "name": self.name, "kind": self.kind,
             "states": [s.to_dict() for s in self.states], "parents": list(self.parents),
             "def": self.def_type, "x": round(self.x, 1), "y": round(self.y, 1)}
        typed = self.kind != CHANCE or self.def_type == DEF_TABLE       # (with another definition a table would only be left over)
        if self.table is not None and typed:
            d["table"] = _clean(self.table)
        if typed and self.table_lo is not None and np.any(~np.isnan(self.table_lo)):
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
        for k in ("ordered", "icd10", "unit", "studied_range", "given_even", "stays", "graph_data", "reference", "target", "submodel", "time", "later_of", "w", "color", "display", "watch"):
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
        n.noisy = copy.deepcopy(d.get("noisy"))
        n.effects = copy.deepcopy(d.get("effects"))
        if n.effects and "rules" in n.effects:
            from .rules import tidy
            tidy(n.effects)
        n.expression = d.get("expression", "")
        n.param_sources = dict(d.get("param_sources", {}))
        for k in ("ordered", "icd10", "unit", "studied_range", "given_even", "stays", "graph_data", "reference", "target", "submodel", "time", "later_of", "w", "color", "display", "watch"):
            if k in d:
                setattr(n, k, copy.deepcopy(d[k]) if k == "graph_data" else d[k])
        n.x = float(d.get("x", 0))
        n.y = float(d.get("y", 0))
        n._info_from_dict(d)
        return n


class Arc(Info):
    """A link from parent to child. `used=False` records a relationship for reference only:
    it is drawn, holds sources, but takes no part in the calculation (so it may point 'backwards').
    `maybe=True` is less than that: a tentative link between two nodes that somebody thinks overlap, with no direction.
    It is never used in the calculation; using the arrow (Network.set_arc_used) makes it an ordinary one."""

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
        self.maybe = False      # a tentative link: "these two may be connected"
        self.overlap: dict = {}     # the paper's own ratios, when a double count was taken out of the arrow (see overlap.py)
        self.found = ""         # what looking into a tentative link gave (see MAYBE_FOUND); "" = still to check

    @property
    def key(self):
        return (self.parent, self.child)

    def auto_label(self, net=None) -> str:
        """The text drawn on the arrow: your own label, else the reported measure of the study the model uses
        (or of the study ranked first, when the network is given), with a count when the arrow holds more than one."""
        if self.label:
            return self.label
        with_number = [s for s in self.sources if s.short()]
        if not with_number:
            return ""
        first = next((s for s in with_number if s.used), None)
        if first is None:
            if net is not None and len(with_number) > 1:
                from .ranking import ranked
                with_number = ranked(with_number, net)
            first = with_number[0]
        text = first.brief()
        used = self.overlap.get("used") if first.used and "share" not in self.overlap else None
        if used and len(used) == 1 and net is not None and self.parent in net.nodes:     # what is left after a double count was taken out
            from .overlap import in_force, left_for
            if in_force(net, self.parent, self.child):
                text += f" → {left_for(net, self.parent, self.child):.3g}"
        if len(self.sources) > 1:
            text += f" · {len(self.sources)} studies"
        return text

    def to_dict(self):
        d = {"parent": self.parent, "child": self.child}
        if not self.used:
            d["used"] = False
        for k in ("width", "color", "style", "label", "relation", "confounding", "maybe", "found", "overlap"):
            if getattr(self, k):
                d[k] = copy.deepcopy(getattr(self, k))
        return self._info_to_dict(d)

    def info_text(self) -> str:
        return (self.relation + " " + super().info_text()).strip()

    @classmethod
    def from_dict(cls, d):
        a = cls(d["parent"], d["child"], d.get("used", True))
        for k in ("width", "color", "style", "label", "relation", "confounding", "maybe", "found", "overlap"):
            if k in d:
                setattr(a, k, copy.deepcopy(d[k]))
        a.overlap = a.overlap if isinstance(a.overlap, dict) else {}
        a.maybe = bool(a.maybe) and not a.used
        if a.found not in MAYBE_FOUND:
            a.found = ""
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
        self.notices: list[str] = []    # what an edit changed beyond what was asked, for the window to say; never saved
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
        if new in _RESERVED:
            raise ModelError(f"{new!r} has a meaning of its own in equations, so it cannot be an identifier")
        if new in self.nodes:
            raise ModelError(f"A node with identifier {new!r} already exists")
        n = self.nodes[old]
        self.nodes = {(new if k == old else k): v for k, v in self.nodes.items()}
        n.id = new
        from . import rules
        from .definitions import rename_names
        for m in self.nodes.values():
            if old in m.graph_data:             # (also while the arrow is gone: the points return with it)
                m.graph_data = {(new if k == old else k): v for k, v in m.graph_data.items()}
            if old in m.parents:
                m.parents = [new if p == old else p for p in m.parents]
                for said in m.given_even:
                    if old in said:
                        said[new] = said.pop(old)
                for d in (m.noisy, m.effects):
                    if d:
                        for key in ("strengths", "ci", "factors", "ref"):
                            if key in d and old in d[key]:
                                d[key][new] = d[key].pop(old)
                rules.rename_node(m.effects, {old: new})
                if m.expression:
                    m.expression = rename_names(m.expression, {old: new})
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
        a = self.link_between(parent, child)
        if a is not None and a.maybe:           # an arrow is more than a tentative link: it takes its place
            if used and self.would_cycle(parent, child):
                raise ModelError("That arrow would create a loop. Add it as a reference-only arrow instead.")
            del self.arcs[a.key]
            a.parent, a.child, a.maybe, a.found = parent, child, False, ""
            self.arcs[a.key] = a
            if used:
                self.set_arc_used(parent, child, True)
            self.touch_structure()
            return a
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
            self._room_for(c, p)
        a = Arc(parent, child, used)
        self.arcs[(parent, child)] = a
        if used:
            self._attach_parent(c, p)
            if self._children is not None and child not in self._children[parent]:
                self._children[parent].append(child)
        self.touch_structure(keep_children=True)
        return a

    def link_between(self, a: str, b: str) -> "Arc | None":
        """The arrow a -> b, or the tentative link between the two, whichever way round it was drawn."""
        arc, back = self.arcs.get((a, b)), self.arcs.get((b, a))
        return arc if arc is not None else back if back is not None and back.maybe else None

    def add_maybe(self, a: str, b: str, why: str = "") -> Arc:
        """A tentative link: the two may be connected. It has no direction and never takes part in the calculation."""
        for key in ((a, b), (b, a)):
            if key in self.arcs:
                raise ModelError(f"{self.nodes[a].name} and {self.nodes[b].name} are already connected"
                                 + (" by a tentative link." if self.arcs[key].maybe else " by an arrow."))
        arc = self.add_arc(a, b, used=False)
        arc.maybe, arc.description = True, why
        return arc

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
            self._room_for(c, self.nodes[parent])
            a.used, a.maybe, a.found = True, False, ""
            self._attach_parent(c, self.nodes[parent])
        else:
            a.used, a.overlap = False, {}
            self._detach_parent(c, parent)
        self.touch_structure()

    def _room_for(self, c: Node, p: Node):
        """Before an arrow p -> c is made: a table that would be too large is refused while nothing has changed yet."""
        if c.kind != DECISION and (c.kind != CHANCE or c.def_type == DEF_TABLE) and p.id not in c.parents and not self._loading:
            self._check_table_size(c, math.prod(self.parent_cards(c)) * p.n * (c.n if c.kind == CHANCE else 1))

    def _attach_parent(self, c: Node, p: Node):
        if p.id in c.parents:
            return
        c.parents.append(p.id)
        if c.kind == DECISION:
            return
        if c.kind == CHANCE and c.def_type != DEF_TABLE:
            c.table = c.table_lo = c.table_hi = None        # left over from an earlier definition
        elif self._loading and c.kind == CHANCE and self._too_large(math.prod(self.parent_cards(c)) * c.n):
            c.table = c.table_lo = c.table_hi = None
        if c.table is not None:
            axis = len(c.parents) - 1
            self._move_cell_sources(c, lambda a: np.repeat(np.expand_dims(a, axis), p.n, axis=axis))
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
            from .definitions import absent_state
            c.effects.setdefault("factors", {})[p.id] = {}
            if absent_state(p) != p.n - 1:
                c.effects.setdefault("ref", {})[p.id] = p.states[absent_state(p)].name
        c.invalidate()

    def _detach_parent(self, c: Node, pid: str):
        if pid not in c.parents:
            return
        self._drop_from_equation(c, pid)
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
        from . import rules
        rules.drop_node(c.effects, pid)
        c.param_sources = {}                # they pointed at cells that are averaged together now
        c.invalidate()

    def _drop_from_equation(self, c: Node, pid: str):
        """Before a parent goes away: an equation that names it would stop working. A regression loses that
        parent's terms; any other equation becomes the table it stood for, averaged like every table is."""
        if c.kind != CHANCE or c.def_type != DEF_EXPR:
            return
        from . import definitions as D
        gone = self.nodes[pid].name if pid in self.nodes else pid
        try:
            if pid not in D.compile_expression(c.expression)[1]:
                return
            shorter = D.without_parent(c.expression, pid)
            if shorter is not None:
                c.expression = shorter
                self.notices.append(f"{gone} was taken out of the equation of {c.name}.")
                return
            table = np.array(D.full_cpt(self, c))
        except (ModelError, KeyError):
            return                          # it did not work before either
        c.table, c.table_lo, c.table_hi, c.def_type = table, None, None, DEF_TABLE
        self.notices.append(f"The equation of {c.name} used {gone}. {c.name} now has a plain table with the numbers "
                            "the equation gave, averaged over what was removed.")

    def _move_cell_sources(self, c: Node, change):
        """The sources of single table cells are kept as "row:state". `change` rearranges a grid with the shape
        of the table the way the table itself is rearranged."""
        if not c.param_sources or c.table is None:
            return
        shape = c.table.shape
        grid = np.full(shape, None, dtype=object)
        flat = grid.reshape(-1, shape[-1])
        for k, v in c.param_sources.items():
            try:
                r, j = (int(x) for x in k.split(":"))
                flat[r, j] = v
            except (ValueError, IndexError):
                continue
        out = change(grid)
        out = out.reshape(-1, out.shape[-1])
        c.param_sources = {f"{r}:{j}": out[r, j] for r, j in zip(*np.nonzero(out != None))}      # noqa: E711

    def reorder_parents(self, child: str, order: list[str]):
        c = self.nodes[child]
        if sorted(order) != sorted(c.parents):
            raise ModelError("New order must contain the same parents")
        perm = [c.parents.index(p) for p in order]
        if c.kind != DECISION and c.table is not None:
            extra = [len(perm)] if c.kind == CHANCE else []
            if c.kind == CHANCE and c.table.ndim == len(perm) + 1:
                self._move_cell_sources(c, lambda a: np.transpose(a, perm + extra))
            for nm in ("table", "table_lo", "table_hi"):
                t = getattr(c, nm)
                if t is not None:
                    setattr(c, nm, np.transpose(t, perm + extra))
        c.parents = list(order)
        c.invalidate()
        self.touch_structure()

    # ---- tables and states
    def _reset_table(self, n: Node):
        cards = self.parent_cards(n)
        if n.kind == CHANCE:
            # only a typed table needs every combination: with 40 causes there are more than any computer can hold
            n.table = None
            if n.def_type == DEF_TABLE and not (self._loading and self._too_large(math.prod(cards) * n.n)):
                self._check_table_size(n, math.prod(cards) * n.n)
                n.table = np.full(cards + (n.n,), 1.0 / max(1, n.n))
        elif n.kind == UTILITY:
            n.table = np.zeros(cards)
        else:
            n.table = None
        n.table_lo = n.table_hi = None
        n.invalidate()

    _loading = False        # while a file is read, how a node is defined is only known after its arrows

    @staticmethod
    def _too_large(size: int) -> bool:
        from .definitions import MAX_FULL_CPT
        return size > MAX_FULL_CPT

    def settle_tables(self) -> list[str]:
        """After a file was read: a node with so many arrows that a table cannot hold them, and no other definition,
        works with ratios (none given yet). -> the names of those nodes"""
        from . import definitions as D
        self._loading = False
        out = []
        for n in self.nodes.values():
            if n.kind == CHANCE and n.def_type == DEF_TABLE and n.table is None:
                if self._too_large(math.prod(self.parent_cards(n)) * n.n):
                    n.def_type, n.effects, n.basis = DEF_EFFECTS, D.default_effects(self, n), "not known"
                    out.append(n.name)
                    n.invalidate()
                else:
                    self._reset_table(n)
        return out

    def _check_table_size(self, n: Node, size: int):
        if self._too_large(size):
            raise ModelError(f"{n.name} is defined by a table, and with this many arrows into it the table would need {size:,} "
                             "numbers. Choose ratios or a chance for each cause as its definition first.")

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
        if n.basis == "not known":
            n.basis = ""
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
        """Replace the state list. With the same number of states each one is renamed in place; otherwise the
        numbers of the node and of its children start again."""
        n = self.nodes[id]
        names = [str(s).strip() for s in names]
        if len(set(names)) != len(names) or not all(names):
            raise ModelError("State names must be unique and not empty")
        if len(names) == n.n:
            changed = [i for i, nm in enumerate(names) if nm != n.states[i].name]
            for i in changed:                   # by way of names nobody uses, so that two states can swap names
                self.rename_state(id, i, f"\u241f{i}\u241f")
            for i in changed:
                self.rename_state(id, i, names[i])
            return
        self._same_on_twin(id, lambda o: self.set_states(o, names))
        old = n.states
        n.states = [State(nm) if i >= len(old) else State(nm, old[i].label, old[i].value, old[i].lo, old[i].hi,
                                                           old[i].description) for i, nm in enumerate(names)]
        self._states_changed(n)
        self.touch_structure()

    # Changing the states of a node touches everything that is written in terms of them: its own numbers, its
    # children's numbers, findings, scenarios and the sources of single cells. `_edit_states` makes the change
    # and then compares every definition concerned with what it was before; if an edit would silently change what
    # the numbers mean, it is undone and refused with the reason.

    _DEF_NAMES = {DEF_NOISY: "Independent causes", DEF_EFFECTS: "Risk factors", DEF_EXPR: "Equation"}
    _KEPT = ("states", "table", "table_lo", "table_hi", "noisy", "effects", "expression", "param_sources", "def_type")

    def _edit_states(self, id: str, where: list, what: str, work):
        """`where[i]` = the new place of state i, None when it goes away. `what`: "move", "add", "remove", "rename"."""
        if getattr(self, "_editing", False):
            return work()
        same = {id} | {m.id for m in self.nodes.values() if m.later_of == id}
        if self.nodes[id].later_of in self.nodes:
            same.add(self.nodes[id].later_of)
            same |= {m.id for m in self.nodes.values() if m.later_of == self.nodes[id].later_of}
        touched = list(dict.fromkeys(list(same) + [c for i in same for c in self.children(i)]))
        careful = [i for i in touched if self.nodes[i].kind == CHANCE and self.nodes[i].def_type != DEF_TABLE]
        if not careful:
            return work()
        saved = {i: {k: copy.deepcopy(getattr(self.nodes[i], k)) for k in self._KEPT} for i in touched}
        rest = copy.deepcopy((self.evidence, self.cases, self.settings))
        before = {i: self._sample_rows(self.nodes[i]) for i in careful}
        told = len(self.notices)

        def back(reason):
            for i, d in saved.items():
                for k, v in d.items():
                    setattr(self.nodes[i], k, v)
                self.nodes[i].invalidate()
            self.evidence, self.cases, self.settings = rest
            del self.notices[told:]
            self.touch_structure()
            raise ModelError(reason)
        self._editing = True
        try:
            out = work()
        except ModelError as e:
            back(str(e))
        finally:
            self.__dict__.pop("_editing", None)
        self.touch_structure()
        for i in careful:
            if before[i] is None:
                continue                        # it did not work before either
            n = self.nodes[i]
            fault, moved = self._compare_rows(n, before[i], where, same, own=i in same, removed=what == "remove")
            how = self._DEF_NAMES.get(n.def_type, n.def_type)
            fix = f"Set {n.name} to Table first, then change the states."
            if fault:
                if what == "add" and i in same and n.def_type == DEF_EXPR and \
                        ("normal(" in n.expression.replace(" ", "") or n.states[0].lo is not None or n.states[0].value is not None):
                    continue                    # the new state gets its number or range next
                back(f"{n.name} is filled in with {how}, which would stop working: {fault} {fix}")
            elif moved and what == "move":
                back(f"The numbers of {n.name} ({how}) depend on the order of the states of "
                     f"{'itself' if i in same else self.nodes[id].name}, so this move would change what they mean. {fix}")
            elif moved and what == "add":
                if i in same:
                    back(f"The numbers of {n.name} ({how}) would mean something else with one more state. {fix}")
                self.notices.append(f"The equation of {n.name} uses {self.nodes[id].name} as a number, and with one more state "
                                    "those numbers changed. Give its states numbers of their own, or check the equation.")
            elif moved and what == "remove":
                self.notices.append(f"The numbers of {n.name} changed, because its equation uses {self.nodes[id].name} "
                                    "as a number and that has one state less. Check the equation.")
        return out

    def _sample_rows(self, n: Node):
        """(parent configurations, distribution of the node in each): all of them, or 2,000 when there are many."""
        from . import definitions as D
        cards = self.parent_cards(n)
        if math.prod(cards) <= 2000:
            cfg = D.all_configs(cards)
        else:
            rng = np.random.default_rng(1)
            cfg = np.stack([rng.integers(0, c, 2000) for c in cards], axis=1)
        try:
            return cfg, np.array(D.cond_dist(self, n, cfg))
        except Exception:       # noqa: BLE001 - a definition that does not work (yet)
            return None

    def _compare_rows(self, n: Node, before, where, same, own: bool, removed: bool):
        """-> (why the definition stopped working or "", whether its numbers changed)"""
        from . import definitions as D
        cfg, P = before
        new, keep = cfg.copy(), np.ones(len(cfg), dtype=bool)
        to = np.array([-1 if w is None else w for w in where])
        for j, p in enumerate(n.parents):
            if p in same:
                new[:, j] = to[cfg[:, j]]
                keep &= new[:, j] >= 0
        try:
            Q = np.array(D.cond_dist(self, n, new[keep]))
        except Exception as e:       # noqa: BLE001
            return f"{str(e).rstrip('.')}.", False
        if own and removed:
            return "", False                    # what was on the removed state is shared by the others
        if own:
            Q = Q[:, to]
        return "", bool(Q.size and np.abs(Q - P[keep]).max() > 1e-7)

    def _pin_reference(self, id: str):
        """A risk factor's "compared with" state is the last one until another is chosen. Before the states
        change, that choice is written down by name so that it stays the same state."""
        for cid in self.children(id):
            c = self.nodes[cid]
            if c.effects is not None:
                from .definitions import effects_ref_index
                c.effects.setdefault("ref", {})[id] = self.nodes[id].states[effects_ref_index(self, c, id)].name

    def _move_findings(self, id: str, where: list, size: int):
        """Findings and scenarios after the states of a node moved, came or went."""
        n = self.nodes[id]
        gone = {n.states[i].name for i, w in enumerate(where) if w is None}

        def change(e):
            if e.get("kind", "hard") != "soft":
                return None if e.get("state") in gone else e
            old = e.get("likelihood") or []
            if len(old) != len(where):
                return None
            vec = [0.0] * size
            for i, w in enumerate(where):
                if w is not None:
                    vec[w] = old[i]
            return {**e, "likelihood": vec} if sum(vec) > 0 else None
        if id in self.evidence:
            e = change(self.evidence[id])
            if e is None:
                del self.evidence[id]
            else:
                self.evidence[id] = e
        for c in self.cases:
            if id in c.evidence:
                e = change(c.evidence[id])
                if e is None:
                    c.lost.append(f"{n.name} = {c.evidence[id].get('state', 'an uncertain finding')}")
                    del c.evidence[id]
                else:
                    c.evidence[id] = e

    def add_state(self, id: str, name: str | None = None, index: int | None = None) -> int:
        """Add a state with no probability yet. -> its place. Risk factors and Independent causes measure
        everything against the last state, so there a new state goes in before it."""
        n = self.nodes[id]
        name = str(name).strip() if name else unique_id("state", set(n.state_names))
        if name in n.state_names:
            raise ModelError(f"{id} already has a state named {name!r}")
        index = n.n if index is None else max(0, min(n.n, index))
        same = [m for m in self.nodes.values() if m is n or m.later_of == id or m.id == n.later_of]
        if any(m.kind == CHANCE and m.def_type in (DEF_EFFECTS, DEF_NOISY) for m in same):
            index = min(index, n.n - 1)
        where = [i if i < index else i + 1 for i in range(n.n)]
        return self._edit_states(id, where, "add", lambda: self._add_state(id, name, index, where))

    def _add_state(self, id, name, index, where):
        n = self.nodes[id]
        self._same_on_twin(id, lambda o: self.add_state(o, name, index))
        self._pin_reference(id)
        self._move_findings(id, where, n.n + 1)
        if n.kind == CHANCE and n.table is not None:
            self._move_cell_sources(n, lambda a: np.insert(a, index, None, axis=-1))
            n.table = np.insert(n.table, index, 0.0, axis=-1)
            for nm in ("table_lo", "table_hi"):
                t = getattr(n, nm)
                if t is not None:
                    setattr(n, nm, np.insert(t, index, np.nan, axis=-1))
        k = n.n
        if n.effects:
            d = n.effects
            if d.get("baseline"):
                d["baseline"] = list(d["baseline"])
                d["baseline"].insert(min(index, k - 1), 0.0)
            d.pop("baseline_ci", None)
            for f in self._factors(n):
                for key, blank in (("v", 1.0), ("lo", None), ("hi", None)):
                    if f.get(key) is not None:
                        f[key] = self._per_state(f[key], k - 1)
                        f[key].insert(min(index, k - 1), blank)
        if n.noisy:
            for vec in self._strengths(n):
                vec.insert(index, 0.0)
            n.noisy.pop("leak_ci", None)
            n.noisy.pop("ci", None)
        n.states.insert(index, State(name))
        self._resize_in_children(n, index, add=True)
        self.touch_structure()
        return index

    @staticmethod
    def _per_state(v, k):
        """A ratio written once for all states, or one per state -> one per state."""
        v = list(v) if isinstance(v, (list, tuple)) else [v]
        return v * k if len(v) == 1 else v

    @staticmethod
    def _factors(n: Node):
        """Every ratio of a Risk factors definition, as the dictionary that holds it."""
        out = []
        for by_state in (n.effects.get("factors") or {}).values():
            for st, f in list((by_state or {}).items()):
                if f is None:
                    continue
                if not isinstance(f, dict):
                    f = by_state[st] = {"v": f}
                out.append(f)
        return out + [r for r in n.effects.get("rules") or [] if isinstance(r, dict) and r.get("v") is not None]

    @staticmethod
    def _strengths(n: Node):
        """Every list of chances of an Independent causes definition."""
        d = n.noisy
        out = []
        if d.get("leak"):
            d["leak"] = list(d["leak"])
            out.append(d["leak"])
        for by_state in (d.get("strengths") or {}).values():
            for st, v in list((by_state or {}).items()):
                if v is not None:
                    by_state[st] = list(v)
                    out.append(by_state[st])
        return out

    def remove_state(self, id: str, index: int):
        n = self.nodes[id]
        if n.n <= 2 and n.kind != DECISION or n.n <= 1:
            raise ModelError("A node needs at least two states")
        index = range(n.n)[index]
        where = [None if i == index else (i if i < index else i - 1) for i in range(n.n)]
        return self._edit_states(id, where, "remove", lambda: self._remove_state(id, index, where))

    def _remove_state(self, id, index, where):
        n = self.nodes[id]
        self._same_on_twin(id, lambda o: self.remove_state(o, index))
        self._pin_reference(id)
        gone = n.states[index].name
        for cid in self.children(id):
            self._drop_factor(self.nodes[cid], id, gone)
        self._move_findings(id, where, n.n - 1)
        if n.kind == CHANCE and n.table is not None:
            self._move_cell_sources(n, lambda a: np.delete(a, index, axis=-1))
            n.table = normalize_rows(np.delete(n.table, index, axis=-1))
            for nm in ("table_lo", "table_hi"):
                t = getattr(n, nm)
                if t is not None:
                    setattr(n, nm, np.delete(t, index, axis=-1))
        k = n.n
        if n.effects:
            if index == k - 1:                  # the state everything is measured against
                self._new_reference(n, [i for i in range(k - 1)][:-1] + [k - 1, k - 2])
            at = min(index, k - 2)
            d = n.effects
            if d.get("baseline"):
                d["baseline"] = list(d["baseline"])
                d["baseline"].pop(at)
                if not sum(d["baseline"]) > 0:
                    d["baseline"] = [0.0] * (k - 2) + [1.0]
            d.pop("baseline_ci", None)
            for f in self._factors(n):
                for key in ("v", "lo", "hi"):
                    if f.get(key) is not None:
                        f[key] = self._per_state(f[key], k - 1)
                        f[key].pop(at)
        if n.noisy:
            for vec in self._strengths(n):
                vec.pop(index)
                if not sum(vec) > 0:            # all of it was on the state that went: no effect is left
                    vec[-1] = 1.0
            n.noisy.pop("leak_ci", None)
            n.noisy.pop("ci", None)
        n.states.pop(index)
        self._resize_in_children(n, index, add=False)
        self.touch_structure()

    def _drop_factor(self, c: Node, pid: str, state: str):
        """A parent's state goes away. When it was the one the ratios compare with, the last remaining state
        takes its place: its ratio moves into the starting chance and the other ratios are divided by it."""
        p = self.nodes[pid]
        for d in (c.noisy, c.effects):
            for key in ("strengths", "ci"):
                if d and pid in (d.get(key) or {}):
                    d[key][pid].pop(state, None)
        if not c.effects:
            return
        from . import rules
        rules.drop_state(c.effects, pid, state)
        d = c.effects
        fs = d.setdefault("factors", {}).setdefault(pid, {})
        if d.get("ref", {}).get(pid) != state:
            fs.pop(state, None)
            return
        fs.pop(state, None)
        new = [s.name for s in p.states if s.name != state][-1]
        d["ref"][pid] = new
        f = fs.pop(new, None)
        if f is None or c.n < 2:
            return
        k = c.n - 1
        r = self._per_state(f.get("v") if isinstance(f, dict) else f, k)
        r = [1.0 if x is None else float(x) for x in r]
        if min(r) <= 0:
            raise ModelError(f"{c.name} compares {p.name} with {state!r}, and the ratio of {new!r} is 0, so {new!r} cannot "
                             "take its place. Change that ratio first.")
        base = [float(x) for x in (d.get("baseline") or [0.1 / k] * k + [0.9])]
        base = [b * x for b, x in zip(base, r)] + [base[-1]]
        if d.get("scale", "odds") == "risk":
            total = sum(base[:-1])
            from .definitions import leftover
            base[-1] = leftover(total)
        whole = sum(base)
        d["baseline"] = [b / whole for b in base]
        d.pop("baseline_ci", None)
        for st, g in list(fs.items()):
            if g is None:
                continue
            g = g if isinstance(g, dict) else {"v": g}
            fs[st] = {"v": [float(a) / b for a, b in zip(self._per_state(g["v"], k), r)]}
        for g in d.get("rules") or []:
            if pid in (g.get("of") or []) and not g.get("times"):       # it was a ratio against the state that went
                g["v"] = [float(a) / b for a, b in zip(self._per_state(g["v"], k), r)]
                g.pop("lo", None)
                g.pop("hi", None)
        self.notices.append(f"{c.name} compared {p.name} with {state!r}. It now compares with {new!r}, and its ratios "
                            "were recalculated to match.")

    def _new_reference(self, n: Node, order: list):
        """The states of a Risk factors node get a new order (old places, in the new order). When another state
        comes last, everything is measured against that one: exact for odds ratios, not possible for relative risks."""
        d = n.effects
        k = n.n
        if d.get("baseline"):
            d["baseline"] = [d["baseline"][o] for o in order]
        last = order[-1]
        ci = d.pop("baseline_ci", None)
        if ci and k == 2 and ci[0] is not None and ci[1] is not None:
            d["baseline_ci"] = [1 - ci[1], 1 - ci[0]] if last == 0 else ci
        for f in self._factors(n):
            v = [1.0 if x is None else float(x) for x in self._per_state(f["v"], k - 1)] + [1.0]
            lo = self._per_state(f["lo"], k - 1) + [None] if f.get("lo") is not None else None
            hi = self._per_state(f["hi"], k - 1) + [None] if f.get("hi") is not None else None
            if last != k - 1 and any(abs(x - 1) > 1e-12 for x in v):
                if d.get("scale", "odds") == "risk":
                    raise ModelError(f"The relative risks of {n.name} are about {n.states[0].name!r} compared with "
                                     f"{n.states[-1].name!r}, so {n.states[-1].name!r} has to stay last. "
                                     f"Set {n.name} to Table first, then change the states.")
                if v[last] <= 0:
                    raise ModelError(f"{n.name} has an odds ratio of 0, which cannot be turned around. Set {n.name} to "
                                     "Table first, then change the states.")
            f["v"] = [v[o] / v[last] for o in order[:-1]]
            if lo is None or hi is None:
                continue
            if last == k - 1:
                f["lo"], f["hi"] = [lo[o] for o in order[:-1]], [hi[o] for o in order[:-1]]
            elif k == 2 and lo[0] and hi[0]:
                f["lo"], f["hi"] = [1 / hi[0]], [1 / lo[0]]
            else:
                f.pop("lo"), f.pop("hi")

    def rename_state(self, id: str, index: int, new: str):
        n = self.nodes[id]
        new = str(new).strip()
        if not new:
            raise ModelError("A state needs a name")
        if new in n.state_names and n.state_names.index(new) != index:
            raise ModelError(f"{id} already has a state named {new!r}")
        return self._edit_states(id, list(range(n.n)), "rename", lambda: self._rename_state(id, index, new))

    def _rename_state(self, id, index, new):
        from . import rules
        from .definitions import rename_state_in
        n = self.nodes[id]
        old = n.states[index].name
        self._same_on_twin(id, lambda o: self.rename_state(o, index, new))
        if n.expression:
            n.expression = rename_state_in(n.expression, None, old, new)
        n.states[index].name = new
        if n.reference == old:
            n.reference = new
        for cid in self.children(id):
            c = self.nodes[cid]
            for d in (c.noisy, c.effects):
                if d:
                    for key in ("strengths", "ci", "factors"):
                        if key in d and id in d[key] and old in d[key][id]:
                            d[key][id][new] = d[key][id].pop(old)
                    if d.get("ref", {}).get(id) == old:
                        d["ref"][id] = new
            rules.rename_states(c.effects, id, {old: new})
            held = self.arcs[(id, cid)].overlap if (id, cid) in self.arcs else {}
            for key in ("paper", "used"):
                if old in (held.get(key) or {}):
                    held[key][new] = held[key].pop(old)
            for said in c.given_even:
                if said.get(id) == old:
                    said[id] = new
            if c.expression:
                c.expression = rename_state_in(c.expression, id, old, new)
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
        where = [order.index(i) for i in range(n.n)]
        return self._edit_states(id, where, "move", lambda: self._move_state(id, order, where, index, new_index))

    def _move_state(self, id, order, where, index, new_index):
        n = self.nodes[id]
        self._same_on_twin(id, lambda o: self.move_state(o, index, new_index))
        self._pin_reference(id)
        self._move_findings(id, where, n.n)
        if n.effects:
            self._new_reference(n, order)
        if n.noisy:
            for vec in self._strengths(n):
                if len(vec) == n.n:
                    vec[:] = [vec[o] for o in order]
        if n.kind == CHANCE and n.table is not None:
            self._move_cell_sources(n, lambda a: np.take(a, order, axis=-1))
            for nm in ("table", "table_lo", "table_hi"):
                t = getattr(n, nm)
                if t is not None:
                    setattr(n, nm, np.take(t, order, axis=-1))
        n.states = [n.states[i] for i in order]
        for cid in self.children(id):
            c = self.nodes[cid]
            if c.kind != DECISION and c.table is not None:
                ax = c.parents.index(id)
                if c.kind == CHANCE:
                    self._move_cell_sources(c, lambda a: np.take(a, order, axis=ax))
                for nm in ("table", "table_lo", "table_hi"):
                    t = getattr(c, nm)
                    if t is not None:
                        setattr(c, nm, np.take(t, order, axis=ax))
            c.invalidate()
        self.touch_structure()

    def _states_changed(self, n: Node):
        from . import rules
        from . import definitions as D
        self._reset_table(n)
        n.param_sources = {}
        n.noisy = D.default_noisy(self, n) if n.def_type == DEF_NOISY else None
        n.effects = D.default_effects(self, n) if n.def_type == DEF_EFFECTS else None
        for cid in self.children(n.id):
            c = self.nodes[cid]
            if c.kind != DECISION:
                self._reset_table(c)
            c.param_sources = {}
            for d in (c.noisy, c.effects):
                for key in ("strengths", "factors", "ci", "ref"):
                    if d and key in d:
                        d[key].pop(n.id, None)
            rules.drop_node(c.effects, n.id)
        for c in self.cases:
            e = c.evidence.get(n.id)
            if e is not None and not self._finding_fits(n, e):
                c.lost.append(f"{n.name} = {e.get('state', 'an uncertain finding')}")
                del c.evidence[n.id]
        self.evidence.pop(n.id, None)

    def _resize_in_children(self, n: Node, index: int, add: bool):
        for cid in self.children(n.id):
            c = self.nodes[cid]
            if c.kind == DECISION or c.table is None:
                continue
            ax = c.parents.index(n.id)

            def change(t):
                if not add:
                    return np.delete(t, index, axis=ax)
                src = np.take(t, [min(index, t.shape[ax] - 1)], axis=ax)
                return np.insert(t, [index], src, axis=ax)
            if c.kind == CHANCE:
                self._move_cell_sources(c, change)
            for nm in ("table", "table_lo", "table_hi"):
                t = getattr(c, nm)
                if t is not None:
                    setattr(c, nm, change(t))
            c.invalidate()

    def fit_parent_states(self, c: Node, pid: str, written_for: list[str]) -> bool:
        """`c` came from elsewhere, where its parent `pid` had the states `written_for`. When the parent here has
        the same states in another order, the numbers are put in that order. -> False when the states differ."""
        here = self.nodes[pid].state_names
        if here == list(written_for):
            return True
        low = [s.lower() for s in written_for]
        if sorted(low) != sorted(s.lower() for s in here) or len(set(low)) != len(low):
            return False
        if c.kind == DECISION:
            return True
        order = [low.index(s.lower()) for s in here]
        if c.def_type == DEF_EXPR and order != list(range(len(order))):
            return False                    # an equation may count the first state as 1
        ax = c.parents.index(pid)
        if c.table is not None:
            if c.kind == CHANCE:
                self._move_cell_sources(c, lambda a: np.take(a, order, axis=ax))
            for nm in ("table", "table_lo", "table_hi"):
                t = getattr(c, nm)
                if t is not None:
                    setattr(c, nm, np.take(t, order, axis=ax))
        names = {written_for[o]: s for o, s in zip(order, here)}
        for d in (c.noisy, c.effects):
            for key in ("strengths", "factors", "ci"):
                if d and pid in (d.get(key) or {}):
                    d[key][pid] = {names.get(k, k): v for k, v in d[key][pid].items()}
        if c.effects:
            ref = c.effects.setdefault("ref", {})
            ref[pid] = names.get(ref.get(pid) or written_for[-1], here[-1])
            from . import rules
            rules.rename_states(c.effects, pid, names)
        c.invalidate()
        return True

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
                was, n.def_type = n.def_type, DEF_TABLE
                try:
                    self._reset_table(n)
                except ModelError:
                    n.def_type = was
                    raise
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
        if def_type != DEF_TABLE:
            n.table = n.table_lo = n.table_hi = None
        n.invalidate()
        self.touch_structure()

    # ---- evidence
    def observe(self, id: str, state):
        n = self.node(id)
        self.evidence[n.id] = {"kind": "hard", "state": n.states[n.state_index(state)].name}
        self.touch_evidence()

    def observe_value(self, id: str, value: float, kind: str = "hard") -> str:
        """Enter an exact number for a node whose states stand for numbers. The state it falls in is what the node
        shows; equations below it work with the number itself. -> that state's name"""
        n = self.node(id)
        value = float(value)
        if not math.isfinite(value):
            raise ModelError("That is not a number.")
        i = n.state_for(value)
        if i is None:
            raise ModelError(f"The states of {n.name} have no numbers. Give them numbers or ranges under States first.")
        self.evidence[n.id] = {"kind": kind, "state": n.states[i].name, "value": value}
        self.touch_evidence()
        return n.states[i].name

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
        """The color of a tag. Asking changes nothing (the canvas asks while it draws); a new tag gets the next
        free color, and color_tags writes that down when the change is recorded."""
        return self.tag_colors.get(tag) or DEFAULT_TAG_COLORS[len(self.tag_colors) % len(DEFAULT_TAG_COLORS)]

    def color_tags(self):
        """Give every tag in use that has no color yet one of its own."""
        for h in (*self.nodes.values(), *self.arcs.values(), *self.submodels.values(), self):
            for t in h.tags:
                if t not in self.tag_colors:
                    self.tag_colors[t] = self.tag_color(t)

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
            if n.kind == DECISION or (n.kind == CHANCE and n.def_type != DEF_TABLE):
                n.table = n.table_lo = n.table_hi = None
            elif n.table is None or n.table.size != math.prod(shape):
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
                    a = net.arcs[(p, n.id)]
                    a.used, a.maybe = True, False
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
        net.evidence = {k: dict(v) for k, v in d.get("evidence", {}).items() if k in net.nodes}
        net.tag_colors = dict(d.get("tag_colors", {}))
        net.settings = dict(d.get("settings", {}))
        net.scripts = dict(d.get("scripts", {}))
        net._mend()
        net.touch_structure()
        return net

    def _mend(self):
        """Faults that version 1.2 and earlier could leave in a file when states were added, are put right and said."""
        for n in self.nodes.values():
            if n.kind != CHANCE:
                continue
            if n.effects and n.effects.get("baseline") and len(n.effects["baseline"]) != n.n:
                n.effects["baseline"] = [0.1 / max(1, n.n - 1)] * (n.n - 1) + [0.9]
                n.effects.pop("baseline_ci", None)
                if n.def_type == DEF_EFFECTS:
                    self.notices.append(f"{n.name}: its starting chance did not fit its states, so 10% was used in the "
                                        "calculation. That number is now shown. Please type the right one.")
            if n.noisy:
                bad = []
                if n.noisy.get("leak") and len(n.noisy["leak"]) != n.n:
                    n.noisy["leak"] = [0.0] * (n.n - 1) + [1.0]
                    n.noisy.pop("leak_ci", None)
                    bad.append("the chance without any cause")
                for pid, by_state in (n.noisy.get("strengths") or {}).items():
                    for st in [s for s, v in by_state.items() if v is not None and len(v) != n.n]:
                        by_state.pop(st)
                        bad.append(self.nodes[pid].name if pid in self.nodes else pid)
                if bad and n.def_type == DEF_NOISY:
                    self.notices.append(f"{n.name}: some numbers did not fit its states and counted as no effect "
                                        f"({', '.join(dict.fromkeys(bad))}). Please type them again.")
        for ev in [self.evidence] + [c.evidence for c in self.cases]:
            for nid in [k for k, e in ev.items() if k in self.nodes and not self._finding_fits(self.nodes[k], e)]:
                ev.pop(nid)
                if ev is self.evidence:
                    self.notices.append(f"The finding on {self.nodes[nid].name} did not fit its states and was left out.")

    @staticmethod
    def _finding_fits(n: Node, e: dict) -> bool:
        if e.get("kind", "hard") == "soft":
            return len(e.get("likelihood") or []) == n.n
        try:
            n.state_index(e.get("state"))
        except ModelError:
            return False
        return True

    def copy(self) -> "Network":
        c = Network.from_dict(self.to_dict())
        c.notices = []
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
