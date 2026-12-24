"""A network as an Excel workbook, in and out.

Every node, connection, number and source sits on a plain sheet with one row per thing, so a workbook can be written by
hand (or by another program), dropped on the window and become a network, and a network can be handed to someone who
only has Excel. The sheets:

  Read me          what each sheet is for (ignored when read)
  Network          name, description and notes of the whole network
  Nodes            one row per node
  Connections      one row per arrow (From, To); may also carry studies, one row per study
  Sources          one row per study or other source, filed under a node or under an arrow (From + To)
  Probabilities    one row per number of a table
  Model numbers    the numbers of nodes defined by independent causes or by risk factors
  Files            pictures and files; the files themselves sit in a folder next to the workbook
  Program data     things with no column of their own (colors, sizes, notes on the canvas, saved scenarios)

Only Connections is needed: two columns, From and To, already make a web. Columns are found by their header, in any
order; a header the program does not know becomes a field of your own on that node or arrow."""
from __future__ import annotations

import json
import os
import re
from urllib.parse import unquote

import numpy as np

from ..core import agree as AG
from ..core import definitions as D
from ..core import flow as F
from ..core import gaps as G
from ..core import measures as M
from ..core import medical as MD
from ..core import places
from ..core import ranking as R
from ..core import rules as RU
from ..core.model import (CHANCE, DECISION, DEF_EFFECTS, DEF_EXPR, DEF_NOISY, DEF_TABLE, RELATIONS, STATUSES, UTILITY,
                          PDF_FOLDERS, Attachment, Case, ModelError, Network, Source, TextBox, file_type, slugify, unique_id)
from . import tabular as TB

EMBED_LIMIT = 25 * 1024 * 1024      # a bigger file is linked, not copied into the network
EMBED_TOTAL = 50 * 1024 * 1024     # when the pictures of a workbook add up to more, all of them are linked
FORMAT_MARK = "dwm-excel 1"

# (key, header written, width, other headers understood)
NODE_COLS = [
    ("name", "Node", 28, ("name", "node name", "variable", "title")),
    ("id", "ID", 18, ("identifier", "node id")),
    ("section", "Section", 22, ("submodel", "group", "module", "category")),
    ("kind", "Kind", 11, ("type", "node type")),
    ("states", "States", 22, ("state", "levels", "outcomes")),
    ("numbers", "State numbers", 20, ("numbers", "ranges", "state values")),
    ("scale", "States form a scale", 11, ("ordered", "scale")),
    ("defined", "Defined by", 19, ("definition",)),
    ("baseline", "Baseline chance", 14, ("baseline", "prior", "prevalence", "base rate", "starting chance", "probability")),
    ("equation", "Equation", 46, ("formula", "expression", "regression")),
    ("description", "Description", 40, ()),
    ("notes", "Notes", 40, ()),
    ("tags", "Tags", 20, ()),
    ("status", "Status", 14, ()),
    ("grade", "Evidence grade", 14, ("grade",)),
    ("code", "Code", 12, ("icd 10", "icd10", "classification code")),
    ("target", "Target", 9, ()),
    ("evidence_type", "Evidence type", 18, ("type of evidence", "node category")),
    ("diagnostic_type", "Diagnostic type", 22, ("medical type", "information type", "section of the note")),
    ("basis", "Baseline status", 14, ("number status", "numbers status")),
    ("basis_from", "Baseline from", 14, ("number from",)),
    ("basis_note", "Baseline population", 26, ()),
    ("missing", "What is missing", 40, ("missing", "gaps")),
    ("studies", "Studies", 8, ("number of studies",)),
    ("papers", "Papers", 8, ("number of papers",)),
    ("agree", "Studies agree", 13, ("agreement",)),
    ("unit", "Unit", 9, ("units",)),
    ("studied_range", "Studied range", 14, ("range studied", "range in the study")),
    ("reference", "Reference state", 16, ("assumed state",)),
    ("time", "Over time", 22, ("changes over time", "time", "time step")),
    ("x", "X", 8, ()),
    ("y", "Y", 8, ()),
    ("color", "Color", 10, ("colour",)),
]
SOURCE_FIELDS = [
    ("citation", "Citation", 46, ("reference", "paper", "study")),
    ("paper_id", "Paper ID", 12, ()),
    ("doi", "DOI", 20, ()),
    ("pmid", "PMID", 11, ()),
    ("url", "Link", 26, ("url", "web address")),
    ("journal", "Journal", 24, ("journal name",)),
    ("impact_factor", "Journal impact factor", 11, ("impact factor", "jif", "journal if")),
    ("impact_estimate", "Impact factor (estimate)", 11, ("impact factor estimate", "estimated impact factor", "jif estimate")),
    ("citations", "Number of citations", 11, ("citation count", "citations", "times cited", "cited by", "no of citations")),
    ("year", "Publication year", 11, ("year", "year of publication", "published")),
    ("study_type", "Article type", 20, ("study type", "design", "study design", "type of study", "publication type")),
    ("corrections", "Corrections/retractions", 18, ("corrections", "retractions", "correction", "retraction", "correction status",
                                                    "retraction status", "corrections or retractions", "corrections and retractions")),
    ("correction_note", "Correction notice", 24, ("retraction notice", "correction note", "notice")),
    ("rank", "My rank", 9, ("rank", "importance")),
    ("order", "Order", 7, ()),
    ("evidence_type", "Evidence type", 16, ("type of evidence",)),
    ("compare_group", "Compare group", 24, ()),
    ("why", "Why this one", 30, ()),
    ("equation", "Equation from the paper", 40, ("paper equation", "reported equation")),
    ("measure", "Measure", 13, ("measure type",)),
    ("value", "Value", 10, ("reported value",)),
    ("ci_low", "95% low", 9, ("95% ci low", "ci low", "lower", "low")),
    ("ci_high", "95% high", 9, ("95% ci high", "ci high", "upper", "high")),
    ("p_value", "p", 8, ("p value", "p-value")),
    ("adjustment", "Adjusted for", 24, ("adjustment",)),
    ("mediated", "Mediated for", 24, ("mediation", "mediators", "was mediated for")),
    ("not_mediated", "Not mediated for", 24, ("not adjusted for", "was not mediated for")),
    ("comparator", "Comparator", 18, ()),
    ("population", "Population", 26, ()),
    ("n", "N", 9, ("sample size",)),
    ("followup", "Follow-up", 12, ("follow up",)),
    ("setting", "Setting", 20, ("study setting", "source type", "where the cases came from")),
    ("location", "Where in the paper", 20, ("where in paper", "where", "location")),
    ("quote", "Quote", 50, ("verbatim excerpt", "excerpt")),
    ("long_quote", "Longer quote", 50, ("long quote", "longer excerpt", "full quote", "context quote")),
    ("methods", "Methods section", 40, ("methods", "methods text", "full methods")),
    ("src_notes", "Source notes", 30, ("extraction notes",)),
    ("src_used", "Used in the model", 10, ("numbers come from this",)),
    ("files", "Files", 26, ("pictures", "figures", "attachments")),
    ("pdf", "PDF", 34, ("paper pdf", "pdf file", "pdf path", "pdf link", "full text pdf")),
    ("row_id", "Row ID", 10, ("association id",)),
    ("uid", "Source ID", 12, ()),
]
CONN_COLS = [
    ("from", "From", 26, ("parent", "cause", "exposure", "condition a", "condition a given", "given", "from node")),
    ("to", "To", 26, ("child", "effect", "outcome", "condition b", "condition b outcome", "to node")),
    ("used", "Used in calculation", 12, ("used", "in calculation", "use in the calculation")),
    ("relation", "Relationship", 22, ("relation", "how they relate")),
    ("basis", "Number status", 14, ("baseline status",)),
    ("basis_from", "Number from", 14, ()),
    ("missing", "What is missing", 36, ("missing", "gaps")),
    ("studies", "Studies", 8, ("number of studies",)),
    ("papers", "Papers", 8, ("number of papers",)),
    ("agree", "Studies agree", 13, ("agreement",)),
    ("confounding", "Could something else explain it", 18, ("something else", "other explanation", "confounding", "confounded")),
    ("description", "Description", 40, ()),
    ("label", "Label", 16, ("arrow label",)),
    ("notes", "Notes", 36, ()),
    ("tags", "Tags", 18, ()),
    ("status", "Status", 14, ()),
    ("grade", "Evidence grade", 14, ("grade",)),
    ("color", "Line color", 10, ("line colour",)),
    ("width", "Line width", 9, ()),
    ("style", "Line style", 9, ()),
]
QUICK_COLS = [      # read on the Connections sheet, never written there
    ("q_kind", "Model: ratio kind", 0, ("ratio kind", "ratio type")),
    ("q_ratio", "Model: ratio", 0, ("ratio", "model ratio")),
    ("q_lo", "Model: ratio 95% low", 0, ("ratio 95% low", "ratio low", "model: 95% low", "model: low", "model ratio low")),
    ("q_hi", "Model: ratio 95% high", 0, ("ratio 95% high", "ratio high", "model: 95% high", "model: high", "model ratio high")),
    ("q_alone", "Model: chance alone", 0, ("chance alone", "strength alone")),
]
SOURCE_ABOUT = [
    ("node", "Node", 26, ("about node", "about")),
    ("from", "From", 24, ("parent", "condition a", "condition a given")),
    ("to", "To", 24, ("child", "condition b", "condition b outcome")),
    ("about_section", "Section", 20, ("submodel",)),
]
PROB_COLS = [
    ("node", "Node", 26, ()),
    ("when", "When", 44, ("given", "condition", "situation", "parents")),
    ("state", "State", 16, ()),
    ("p", "Probability", 12, ("chance", "p", "value")),
    ("lo", "95% low", 9, ("low", "lower")),
    ("hi", "95% high", 9, ("high", "upper")),
    ("source", "Source ID", 12, ("source",)),
]
MODEL_COLS = [
    ("node", "Node", 26, ()),
    ("what", "What", 20, ("kind", "number")),
    ("parent", "Parent", 24, ("from", "cause", "factor")),
    ("level", "Parent level", 16, ("level", "from level", "parent state")),
    ("ref", "Compared with", 16, ("reference", "reference level")),
    ("state", "State", 14, ("outcome state", "to state")),
    ("value", "Value", 11, ()),
    ("lo", "95% low", 9, ("low", "lower")),
    ("hi", "95% high", 9, ("high", "upper")),
    ("when", "Only when", 40, ("when", "only if", "if", "condition")),
    ("source", "Source ID", 12, ("source",)),
    ("note", "Note", 30, ("notes",)),
]
FILE_COLS = [
    ("file", "File", 34, ("file name", "path", "picture")),
    ("node", "Node", 24, ()),
    ("from", "From", 22, ()),
    ("to", "To", 22, ()),
    ("about_section", "Section", 20, ("submodel",)),
    ("source", "Source ID", 12, ("source",)),
    ("caption", "Caption", 44, ()),
    ("shown", "Shown as", 24, ("name", "title")),
    ("embed", "Copy into the network", 12, ("embed", "embedded", "copy")),
]
MAYBE_COLS = [
    ("a", "Node A", 28, ("a", "first", "first node", "from")),
    ("b", "Node B", 28, ("b", "second", "second node", "to")),
    ("why", "Why", 50, ("reason", "description")),
    ("found", "Status", 16, ("result", "found")),
    ("notes", "Notes", 40, ()),
]
POINT_COLS = [
    ("node", "Node", 26, ()),
    ("parent", "Parent", 26, ("from",)),
    ("x", "X", 10, ()),
    ("y", "Y", 10, ()),
    ("lo", "Low", 10, ("95% low", "lower")),
    ("hi", "High", 10, ("95% high", "upper")),
    ("bars", "Bars are", 16, ("error bars", "bars")),
    ("from", "From equation", 12, ("from the equation",)),
    ("line", "Line", 10, ()),
]
SHEET_NAMES = {
    "nodes": ("nodes", "node", "variables"),
    "connections": ("connections", "connection", "arrows", "arcs", "edges", "links", "relationships", "associations"),
    "sources": ("sources", "source", "studies", "evidence", "references", "papers", "provenance"),
    "probabilities": ("probabilities", "probability", "tables", "cpt", "cpts"),
    "model": ("model numbers", "model", "effects", "ratios"),
    "files": ("files", "figures", "attachments", "pictures"),
    "maybe": ("maybe connected", "maybe", "tentative links", "possible links"),
    "points": ("graph points", "data points"),
    "network": ("network", "about"),
    "program": ("program data",),
}
WHAT_WORDS = {"baseline": ("baseline chance", "baseline", "baseline risk"),
              "background": ("background chance", "background", "leak"),
              "or": ("odds ratio", "or"),
              "rr": ("relative risk", "rr", "hr", "risk ratio", "hazard ratio"),
              "alone": ("chance alone", "strength", "cause alone")}
RULE_WORDS = {"together": ("together", "both", "both together", "combined"),      # after "odds ratio, ": see core/rules.py
              "either": ("either or both", "either", "and/or", "any"),
              "times": ("times", "on top", "interaction", "multiplied")}
DEFINED_WORDS = {DEF_TABLE: ("table", "", "probabilities"),
                 DEF_NOISY: ("independent causes", "causes", "noisy", "noisy or", "noisy max", "noisy-or"),
                 DEF_EFFECTS: ("risk factors", "ratios", "effects", "odds ratios", "relative risks", "risk factors own chances",
                               "own chances", "each its own chance"),
                 DEF_EXPR: ("equation", "formula", "expression", "regression")}
DEFINED_LABEL = {DEF_TABLE: "table", DEF_NOISY: "independent causes", DEF_EFFECTS: "risk factors", DEF_EXPR: "equation"}
OWN_CHANCES = "risk factors, own chances"         # relative risks where every cause has its own chance (never past 100%)
KIND_WORDS = {CHANCE: ("chance", "", "uncertain", "variable", "node"), DECISION: ("decision", "choice"),
              UTILITY: ("utility", "score", "payoff")}


# ------------------------------------------------------------------ small readers

CONFOUNDING_WORDS = {"": "", "none": "no: clean", "possible": "maybe"}


def _confounding(text) -> str:
    """The arrow mark from what a cell says: "no: clean" / "maybe"; anything else is "not set"."""
    w = " ".join(str(text or "").lower().replace(":", " ").split())
    if not w:
        return ""
    if w.startswith(("maybe", "possib", "yes", "perhaps", "unsure", "not sure")):
        return "possible"
    if w.startswith(("not set", "not known", "not checked", "not assessed")):
        return ""
    if re.match(r"(no|clean|none|nothing)\b", w):
        return "none"
    return ""


def _norm(text) -> str:
    """A header or a name reduced to what matters for matching: lower case, letters (of any alphabet) and digits,
    single spaces. Signs that tell two names apart (<30 and ≥30) stay."""
    t = str(text or "").lower().replace(">=", "≥").replace("<=", "≤")
    return " ".join(re.sub(r"[^\w%+<>≤≥]+|_+", " ", t).split())


def _yes(text, default=None):
    t = _norm(text)
    if t in ("yes", "y", "true", "1", "x", "used", "on"):
        return True
    if t in ("no", "n", "false", "0", "reference", "reference only", "off", "not used"):
        return False
    return default


def _items(text) -> list[str]:
    """'a; b; c' (or one per line; commas when there is no semicolon) -> ['a', 'b', 'c']."""
    t = str(text or "").strip()
    if not t:
        return []
    parts = re.split(r"[;\n]+", t) if re.search(r"[;\n]", t) else t.split(",")
    return [p.strip() for p in parts if p.strip()]


def _num(text):
    t = str(text or "").strip()
    return M.parse_number(t) if t else None


def _prob(text):
    t = str(text or "").strip()
    if not t:
        return None
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*", t)
    if m and float(m.group(2)) > 0:
        return float(m.group(1)) / float(m.group(2))
    v = M.parse_probability(t)
    return v if v is not None and 0 <= v <= 1 else None


def _n(v) -> str | float:
    """A number for a cell: short, and still the same number when read back."""
    if v is None:
        return ""
    v = float(v)
    if v != v:
        return ""
    r = float(f"{v:.15g}")
    return int(r) if r == int(r) and abs(r) < 1e15 else r


class _Table:
    """One sheet read as a header and rows, with columns found by what their header means."""

    def __init__(self, header, rows, cols):
        self.rows = rows
        self.index: dict[str, int] = {}
        self.extra: list[tuple[int, str]] = []          # columns the program has no name for
        known = {}
        for key, title, _w, aliases in cols:
            for a in (title,) + tuple(aliases):
                known.setdefault(_norm(a), key)
        for i, h in enumerate(header):
            k = known.get(_norm(h))
            if k is not None and k not in self.index:
                self.index[k] = i
            elif str(h).strip():
                self.extra.append((i, str(h).strip()))

    def has(self, key) -> bool:
        return key in self.index

    def get(self, row, key) -> str:
        i = self.index.get(key)
        return str(row[i]).strip() if i is not None and i < len(row) else ""


def _exact(text) -> str:
    return " ".join(str(text or "").lower().split())


class Report:
    """What an import did and what it could not place."""

    def __init__(self):
        self.counts: dict[str, int] = {}
        self.notes: list[str] = []
        self._seen: dict[str, int] = {}
        self.linked = ""              # said when the pictures are linked and not copied: nothing went wrong
        self.unknown = 0              # nodes nobody gave a number for
        self.plain_nodes = 0          # nodes made from names when the workbook has no Nodes sheet

    def add(self, what: str, k: int = 1):
        self.counts[what] = self.counts.get(what, 0) + k

    def note(self, text: str, group: str | None = None):
        """Record a problem. Notes of one group are counted and shown once with an example."""
        if group is None:
            self.notes.append(text)
            return
        if group not in self._seen:
            self._seen[group] = 0
            self.notes.append((group, text))
        self._seen[group] += 1

    def lines(self) -> list[str]:
        out = []
        for n in self.notes:
            if isinstance(n, tuple):
                group, text = n
                k = self._seen[group]
                out.append(text if k == 1 else f"{text} (and {k - 1} more like it)")
            else:
                out.append(n)
        return out

    # what a whole group of notes comes down to, when it holds more than one
    SHORT = {
        "file-missing": "{k:,} pictures or files not found, so they were not attached. Keep their folder beside the workbook and open it again.",
        "pdf-missing": "{k:,} PDFs not found. The studies open them once they are back in their folder.",
        "file-link": "{k:,} files not found. The network keeps links to them and no copies.",
    }

    def brief(self) -> list[str]:
        """The lines, with every long group of the same kind as one short sentence."""
        full = self.lines()
        return [self.SHORT[n[0]].format(k=self._seen[n[0]]) if isinstance(n, tuple) and n[0] in self.SHORT and self._seen[n[0]] > 1
                else line for n, line in zip(self.notes, full)]

    def summary(self) -> str:
        order = ["nodes", "connections", "sources", "numbers", "files", "PDFs"]
        parts = [f"{self.counts[k]} {k if self.counts[k] != 1 else k[:-1]}" for k in order if self.counts.get(k)]
        return ", ".join(parts) if parts else "nothing"


# ------------------------------------------------------------------ writing

README = [
    ("{title}", TB.STYLE_TITLE),
    ("Written by OSBayN (Open Source Bayesian Network). Every sheet is a plain table: one row per thing, the first row names the columns. "
     "Change it, add rows, save, then drop the workbook on the program's window (or use File > Open) and it becomes a network again.", TB.STYLE_WRAP),
    ("", None),
    ("The sheets", TB.STYLE_KEY),
    ("Network: the name, description and notes of the whole network.", TB.STYLE_WRAP),
    ("Nodes: one row per node. Only the Node column is needed. States are separated by semicolons (yes; no). "
     "Section puts the node in a submodel; write Outer / Inner for one inside another. State numbers gives each state "
     "a value or a range (0 to 10; 10 to 50), which an equation needs. Baseline chance is the chance of the first state "
     "of a node without parents. Equation holds a regression or any other formula, for example "
     "logistic(-3.5 + 2.4*late_delivery + 0.012*distance); the names in it are the IDs of the parents.", TB.STYLE_WRAP),
    ("Connections: one row per arrow, From one node To another. Used in calculation = no keeps the arrow for reference: "
     "it holds studies and changes no result. Relationship says in words how the two relate.", TB.STYLE_WRAP),
    ("Sources: where the information comes from, one row per study. Fill Node for a study about one node, "
     "From and To for a study about the link between two, or Section for one about a whole section. Several rows may "
     "name the same node or the same pair, and one study may be repeated on several rows to file it in several places. "
     "Adjusted for, Mediated for and Not mediated for say what a paper did and did not account for, separated by semicolons "
     "(write none when it adjusted for nothing); the double-counting check reads them. Methods section holds the paper's own text. "
     "Values are kept exactly as typed. Journal impact factor, Number of citations, Publication year, Article type and "
     "Corrections/retractions decide which study comes first when several disagree, in the order you choose in the "
     "program; My rank (1 = first) beats them all. Leave a cell empty when you do not know: empty is not zero.", TB.STYLE_WRAP),
    ("Probabilities: the numbers of each table, one row per number. When names the situation (Rain = yes; Rush hour = no) "
     "and is left empty for a node without parents. A parent that is not named stands for all of its states. "
     "Leave the last state of a node out and it gets what is left over to 1. 20%, 0.2 and 1/5 all work.", TB.STYLE_WRAP),
    ("Model numbers: for nodes defined by independent causes or by risk factors, their baseline and one number per parent.", TB.STYLE_WRAP),
    ("Files: pictures and files that belong to a node, an arrow, a section or one of their studies (Source ID). "
     "The files themselves are in the folder next to this workbook, named like the workbook with the word files; "
     "a full path works too.", TB.STYLE_WRAP),
    ("Program data: settings the other sheets have no column for. Leave it as it is, or delete the sheet.", TB.STYLE_WRAP),
    ("", None),
    ("Starting from nothing", TB.STYLE_KEY),
    ("A workbook with one sheet and two columns, From and To, is enough: the nodes are made from the names and every row "
     "becomes an arrow. Add Citation, Measure, Value, 95% low and 95% high to those rows and each row also becomes a study "
     "on its arrow. Columns are found by their header, in any order.", TB.STYLE_WRAP),
    ("A column the program does not know (for example Reviewer) is kept as a field of your own on that node, arrow or study.", TB.STYLE_WRAP),
    ("", None),
    ("Words the program understands", TB.STYLE_KEY),
    ("Kind: chance, decision, utility.   Defined by: table, independent causes, risk factors, equation; or risk factors, own chances (relative risks that never add up to more than 100%).", TB.STYLE_WRAP),
    ("Model numbers, What: baseline chance, background chance, odds ratio, relative risk, chance alone.", TB.STYLE_WRAP),
    ("A ratio that holds only in some situations: fill in Only when, for example  Group = a  or  Group = a | b; Season = winter. "
     "It takes the place of the arrow's own ratio there. A ratio of 1 means no effect. For one ratio that several parents share, write "
     "“odds ratio, together” (all of Only when must hold) or “odds ratio, either or both” (one is enough) and leave Parent empty. "
     "“odds ratio, times” is multiplied on top of the arrow's own ratio, as a paper's interaction term is.", TB.STYLE_WRAP),
    ("Yes or no columns: yes, no.   Lists (states, tags, files): separated by semicolons.", TB.STYLE_WRAP),
]


def _section_path(net: Network, sid: str) -> str:
    names = []
    seen = set()
    while sid and sid in net.submodels and sid not in seen:
        seen.add(sid)
        names.append(net.submodels[sid].name)
        sid = net.submodels[sid].parent
    return " / ".join(reversed(names))


def _state_numbers(n) -> str:
    out = []
    any_ = False
    for s in n.states:
        if s.lo is not None and s.hi is not None:
            out.append(f"{_n(s.lo)} to {_n(s.hi)}")
            any_ = True
        elif s.value is not None:
            out.append(str(_n(s.value)))
            any_ = True
        else:
            out.append("")
    return "; ".join(out) if any_ else ""


def _when(net: Network, parents, idx, ref=None) -> str:
    ref = ref or (lambda p: net.nodes[p].name)
    return "; ".join(f"{ref(p)} = {net.nodes[p].states[i].name}" for p, i in zip(parents, idx))


def _node_refs(net: Network):
    """How a row points at a node: by its name, or by its ID when the name would not say which
    node is meant (two nodes share it, it is empty, or it is another node's ID)."""
    count: dict[str, int] = {}
    for n in net.nodes.values():
        count[_norm(n.name)] = count.get(_norm(n.name), 0) + 1

    def ref(x) -> str:
        n = net.nodes[x] if isinstance(x, str) else x
        key = _norm(n.name)
        if not key or count[key] > 1 or (n.name.strip() in net.nodes and n.name.strip() != n.id):
            return n.id
        return n.name
    return ref


def _cell(text: str) -> str:
    """A long text for one cell: Excel holds 32,767 characters."""
    return text if len(text) <= 32000 else text[:32000].rstrip() + " […]"


def _source_row(s: Source, files: str = "", pdf: str = "") -> dict:
    return {"citation": s.citation, "paper_id": s.paper_id, "doi": s.doi, "pmid": s.pmid, "url": s.url, "year": s.year,
            "journal": s.journal, "impact_factor": s.impact_factor, "citations": s.citations, "corrections": s.corrections,
            "correction_note": s.correction_note, "rank": s.rank,
            "impact_estimate": s.impact_estimate, "evidence_type": s.evidence_type, "compare_group": s.compare_group, "why": s.why, "equation": s.equation, **{("custom", k): v for k, v in s.custom.items()},
            "study_type": s.study_type, "measure": s.measure, "value": s.value, "ci_low": s.ci_low, "ci_high": s.ci_high,
            "p_value": s.p_value, "adjustment": s.adjustment, "mediated": s.mediated, "not_mediated": s.not_mediated, "methods": _cell(s.methods), "comparator": s.comparator, "population": s.population,
            "n": s.n, "followup": s.followup, "setting": s.setting, "location": s.location, "quote": s.quote, "long_quote": s.long_quote,
            "src_notes": s.notes, "src_used": "yes" if s.used else "", "files": files, "pdf": pdf, "row_id": s.row_id, "uid": s.uid}


def _standing_row(h, net) -> dict:
    """The columns that say where the numbers of a node or an arrow stand. The counts are for the reader only."""
    info = AG.summary(h, net)
    return {"evidence_type": h.evidence_type, "basis": h.basis, "basis_from": h.basis_from, "basis_note": h.basis_note,
            "missing": h.missing, "studies": info["studies"] or "", "papers": info["papers"] or "", "agree": info["state"] or h.agree}


def _read_standing(h, t, row):
    for k in ("evidence_type", "basis_from", "basis_note", "missing"):
        v = t.get(row, k)
        if v:
            setattr(h, k, v)
    said = t.get(row, "agree").lower()
    h.agree = said if said in (AG.AGREE, AG.DISAGREE) else ""       # the rest is worked out from the studies
    h.basis = G.basis_from(t.get(row, "basis"))


def _sheet(name, cols, dict_rows, extra_headers=(), wrap_keys=(), lists=None):
    keys = [c[0] for c in cols]
    header = [c[1] for c in cols] + list(extra_headers)
    rows = [header]
    for d in dict_rows:
        rows.append([d.get(k, "") for k in keys] + [d.get(("custom", h), "") for h in extra_headers])
    widths = [c[2] for c in cols] + [22] * len(extra_headers)
    return {"name": name, "rows": rows, "widths": widths, "wrap": [keys.index(k) for k in wrap_keys if k in keys],
            "lists": {keys.index(k): v for k, v in (lists or {}).items() if k in keys}}


def save(net: Network, path: str, title: str | None = None) -> list[str]:
    """Write the network as a workbook. Embedded pictures and files go into a folder next to it."""
    notes: list[str] = []
    stem = os.path.splitext(os.path.basename(path))[0]
    files_dir = os.path.join(os.path.dirname(os.path.abspath(path)), stem + " files")
    used_names: dict[str, int] = {}
    written: dict[tuple, str] = {}           # (name, content) -> name on disk, so one file is written once
    file_rows = []
    file_of: dict[str, str] = {}             # attachment uid -> name written in the workbook
    to_write: list[tuple[str, bytes]] = []
    nref = _node_refs(net)
    medical = MD.is_on(net)
    node_cols = NODE_COLS if medical else [c for c in NODE_COLS if c[0] != "diagnostic_type"]

    def take(holder, where: dict):
        for a in holder.attachments:
            embed = ""
            if a.blob and a.blob in net.blobs:
                base = re.sub(r'[\\/:*?"<>|]', "_", a.name) or "file"
                name = written.get((base.lower(), a.blob))
                if name is None:
                    k = used_names.get(base.lower(), 0)
                    used_names[base.lower()] = k + 1
                    name = base
                    if k:
                        root, ext = os.path.splitext(base)
                        name = f"{root} ({k + 1}){ext}"
                    written[(base.lower(), a.blob)] = name
                    to_write.append((name, net.blobs[a.blob]))
            elif a.member and not os.path.isfile(a.path):
                name, embed = a.name, "no"
            elif a.member:                      # a picture inside a workbook gets a file of its own
                base = a.member.rsplit("/", 1)[-1]
                name = written.get((a.path, a.member))
                if name is None:
                    k = used_names.get(base.lower(), 0)
                    used_names[base.lower()] = k + 1
                    root, ext = os.path.splitext(base)
                    name = f"{root} ({k + 1}){ext}" if k else base
                    written[(a.path, a.member)] = name
                    to_write.append((name, TB.xlsx_member(a.path, a.member)))
            elif a.path:
                name, embed = a.path, "no"
            else:
                continue
            file_of[a.uid] = name
            shown = a.name if a.name and a.name != os.path.basename(name.replace("\\", "/")) else ""
            file_rows.append({"file": name, **where, "source": a.source, "caption": a.caption, "shown": shown,
                              "embed": embed})

    take(net, {})
    for n in net.nodes.values():
        take(n, {"node": nref(n)})
    for a in net.arcs.values():
        take(a, {"from": nref(a.parent), "to": nref(a.child)})
    for sub in net.submodels.values():
        take(sub, {"about_section": _section_path(net, sub.id)})

    def files_for(holder, s: Source) -> tuple[str, str]:
        """What goes in the Files column and in the PDF column (a paper's PDF kept as a link)."""
        mine = [a for a in holder.attachments if (a.source == s.uid or a.uid in s.figures) and a.uid in file_of]
        return ("; ".join(file_of[a.uid] for a in mine if not (a.linked and a.is_pdf)),
                "; ".join(file_of[a.uid] for a in mine if a.linked and a.is_pdf))

    # ---- nodes
    node_custom = sorted({k for n in net.nodes.values() for k in n.custom})
    node_rows = []
    for n in net.nodes.values():
        d = {"name": n.name, "id": n.id, "section": _section_path(net, n.submodel), "kind": n.kind,
             "states": "; ".join(s.name for s in n.states), "numbers": _state_numbers(n),
             "scale": "yes" if n.ordered else "", "defined": OWN_CHANCES if D.own_chances(n) else DEFINED_LABEL.get(n.def_type, "") if n.kind == CHANCE else "",
             "equation": n.expression if n.def_type == DEF_EXPR else "", "description": n.description, "notes": n.notes,
             "tags": "; ".join(n.tags), "status": n.status, "grade": n.grade, "code": n.icd10,
             "unit": n.unit, "studied_range": n.studied_range, "reference": n.reference, **_standing_row(n, net),
             "target": "yes" if n.target else "", "x": _n(n.x), "y": _n(n.y), "color": n.color,
             "time": (f"next step of {nref(n.later_of)}" if n.later_of in net.nodes
                      else ("every step" if n.time == "each" else ""))}
        if n.kind == CHANCE and n.def_type == DEF_TABLE and not n.parents and n.table is not None and n.basis != G.NOT_KNOWN:
            d["baseline"] = _n(n.table[0]) if n.n == 2 else "; ".join(str(_n(v)) for v in n.table)
        for k, v in n.custom.items():
            d[("custom", k)] = v
        if medical:
            d["diagnostic_type"] = MD.kind(n, True)
        node_rows.append(d)

    # ---- connections
    arc_custom = sorted({k for a in net.arcs.values() if not a.maybe for k in a.custom})
    conn_rows = []
    maybe_rows = [{"a": nref(a.parent), "b": nref(a.child), "why": a.description, "found": a.found or "to check", "notes": a.notes}
                  for a in net.arcs.values() if a.maybe]
    point_rows = []
    for n in net.nodes.values():
        for pid, g in n.graph_data.items():
            if pid in net.nodes and isinstance(g, dict):
                for q in g.get("points") or []:
                    point_rows.append({"node": nref(n), "parent": nref(pid), **{k: _n(q.get(k)) for k in ("x", "y", "lo", "hi")},
                                       "bars": "standard error" if g.get("bars") == "se" else "95% interval",
                                       "from": "yes" if q.get("from") == "equation" else "", "line": g.get("line") or ""})
    for a in net.arcs.values():
        if a.maybe:
            continue
        d = {"from": nref(a.parent), "to": nref(a.child), "used": "yes" if a.used else "no",
             **_standing_row(a, net), "relation": a.relation, "confounding": CONFOUNDING_WORDS.get(a.confounding, ""),
             "description": a.description, "label": a.label, "notes": a.notes,
             "tags": "; ".join(a.tags), "status": a.status, "grade": a.grade, "color": a.color,
             "width": _n(a.width) if a.width else "", "style": a.style}
        for k, v in a.custom.items():
            d[("custom", k)] = v
        conn_rows.append(d)

    # ---- sources
    src_rows = []
    for s in net.sources:
        src_rows.append({**_source_row(s, *files_for(net, s))})
    for n in net.nodes.values():
        for s in n.sources:
            src_rows.append({"node": nref(n), **_source_row(s, *files_for(n, s))})
    for a in net.arcs.values():
        for s in a.sources:
            src_rows.append({"from": nref(a.parent), "to": nref(a.child), **_source_row(s, *files_for(a, s))})
    for sub in net.submodels.values():
        for s in sub.sources:
            src_rows.append({"about_section": _section_path(net, sub.id), **_source_row(s, *files_for(sub, s))})

    if any(len(s.methods) > 32000 for h in (net, *net.nodes.values(), *net.arcs.values(), *net.submodels.values()) for s in h.sources):
        notes.append("A cell of a workbook holds about 32,000 characters. Longer methods sections were cut in the workbook; a .dwm file keeps them whole.")
    src_custom = sorted({k[1] for d in src_rows for k in d if isinstance(k, tuple)})

    # ---- probabilities and model numbers
    prob_rows, model_rows = [], []
    skipped = []
    for n in net.nodes.values():
        if n.kind == UTILITY and n.table is not None:
            cards = net.parent_cards(n)
            for flat in range(int(np.prod(cards)) if cards else 1):
                idx = tuple(int(i) for i in np.unravel_index(flat, cards)) if cards else ()
                prob_rows.append({"node": nref(n), "when": _when(net, n.parents, idx, nref), "state": "",
                                  "p": _n(n.table[idx] if idx else float(n.table))})
            continue
        if n.kind != CHANCE:
            continue
        if n.def_type == DEF_TABLE and n.table is not None:
            cards = net.parent_cards(n)
            total = int(np.prod(cards)) if cards else 1
            if total * n.n > 200_000:
                skipped.append(n.name)
                continue
            if n.basis == G.NOT_KNOWN and G.even_rows(net, n)[0] == total:
                continue                    # nobody gave these numbers; an empty cell says so
            if not n.parents and (n.table_lo is None or not np.any(~np.isnan(n.table_lo))) and not n.param_sources:
                continue                    # already on the Nodes sheet as the baseline chance
            blank = G.blank_rows(net, n) if n.basis == G.NOT_KNOWN else None
            for flat in range(total):
                idx = tuple(int(i) for i in np.unravel_index(flat, cards)) if cards else ()
                if blank is not None and blank[flat]:
                    continue
                for j, s in enumerate(n.states):
                    lo = hi = ""
                    if n.table_lo is not None and n.table_lo.shape == n.table.shape:
                        a_, b_ = n.table_lo[idx + (j,)], n.table_hi[idx + (j,)]
                        if not (np.isnan(a_) or np.isnan(b_)):
                            lo, hi = _n(a_), _n(b_)
                    prob_rows.append({"node": nref(n), "when": _when(net, n.parents, idx, nref), "state": s.name,
                                      "p": _n(n.table[idx + (j,)]), "lo": lo, "hi": hi,
                                      "source": n.param_sources.get(f"{flat}:{j}", "")})
        elif n.def_type == DEF_NOISY and n.noisy:
            d = n.noisy
            leak = list(d.get("leak") or [0.0] * (n.n - 1) + [1.0])
            lci = d.get("leak_ci") or [None, None]
            for j, s in enumerate(n.states[:-1]):
                model_rows.append({"node": nref(n), "what": "background chance", "state": s.name if n.n > 2 else "",
                                   "value": _n(leak[j]), "lo": _n(lci[0]) if n.n == 2 else "", "hi": _n(lci[1]) if n.n == 2 else ""})
            for pid in n.parents:
                p = net.nodes[pid]
                for st in [p.states[i] for i in D.noisy_levels(net, n, pid)]:
                    vec = D.noisy_strength(net, n, pid, st.name)
                    ci = (d.get("ci", {}).get(pid) or {}).get(st.name) or [None, None]
                    for j, s in enumerate(n.states[:-1]):
                        model_rows.append({"node": nref(n), "what": "chance alone", "parent": nref(p), "level": st.name,
                                           "state": s.name if n.n > 2 else "", "value": _n(vec[j]),
                                           "lo": _n(ci[0]) if n.n == 2 else "", "hi": _n(ci[1]) if n.n == 2 else ""})
        elif n.def_type == DEF_EFFECTS and n.effects:
            d = n.effects
            word = "odds ratio" if d.get("scale", "odds") == "odds" else "relative risk"
            base = list(d.get("baseline") or D.default_effects(net, n)["baseline"])
            bci = d.get("baseline_ci") or [None, None]
            for j, s in enumerate(n.states[:-1] if n.basis != G.NOT_KNOWN else []):
                model_rows.append({"node": nref(n), "what": "baseline chance", "state": s.name if n.n > 2 else "",
                                   "value": _n(base[j]), "lo": _n(bci[0]) if n.n == 2 else "", "hi": _n(bci[1]) if n.n == 2 else ""})
            for pid in n.parents:
                p = net.nodes[pid]
                ref = D.effects_ref_index(net, n, pid)
                for si, st in enumerate(p.states):
                    if si == ref:
                        continue
                    f = (d.get("factors", {}).get(pid) or {}).get(st.name) or {}
                    v = np.atleast_1d(np.array(f.get("v", [1.0] * (n.n - 1)), dtype=float))
                    if len(v) != n.n - 1:
                        v = np.resize(v, n.n - 1)
                    lo, hi = f.get("lo"), f.get("hi")
                    for j, s in enumerate(n.states[:-1]):
                        model_rows.append({"node": nref(n), "what": word, "parent": nref(p), "level": st.name,
                                           "ref": p.states[ref].name, "state": s.name if n.n > 2 else "", "value": _n(v[j]),
                                           "lo": _n(np.atleast_1d(lo)[min(j, len(np.atleast_1d(lo)) - 1)]) if lo is not None else "",
                                           "hi": _n(np.atleast_1d(hi)[min(j, len(np.atleast_1d(hi)) - 1)]) if hi is not None else ""})
            model_rows += _rule_rows(net, n, word, nref)
    if skipped:
        notes.append("These tables are too large for a sheet and were left out of Probabilities: " + ", ".join(skipped[:12]) +
                     ("…" if len(skipped) > 12 else "") + ". Everything else about those nodes is in the workbook.")

    # ---- network sheet
    net_rows = [["Field", "Value"], ["Name", net.name], ["Description", net.description], ["Notes", net.notes],
                ["Tags", "; ".join(net.tags)], ["Status", net.status], ["Evidence grade", net.grade]]
    net_rows += [[k, v] for k, v in net.custom.items()]

    # ---- things without a column
    extra = {"nodes": {}, "arcs": [{"from": a.parent, "to": a.child, "overlap": json.loads(json.dumps(a.overlap, default=_json_default))}
                                   for a in net.arcs.values() if a.overlap and a.used],
             "submodels": [{k: v for k, v in s.to_dict().items() if k not in ("sources", "attachments")}
                           for s in net.submodels.values()],
             "textboxes": [t.to_dict() for t in net.textboxes], "cases": [c.to_dict() for c in net.cases],
             "evidence": json.loads(json.dumps(net.evidence, default=_json_default)), "tag_colors": dict(net.tag_colors),
             "settings": json.loads(json.dumps(net.settings, default=_json_default)), "scripts": dict(net.scripts)}
    for n in net.nodes.values():
        d = {k: getattr(n, k) for k in ("w", "display", "watch") if getattr(n, k)}
        st = [{k: v for k, v in s.to_dict().items() if k in ("label", "description")} for s in n.states]
        if any(st):
            d["states"] = st
        if d:
            extra["nodes"][n.id] = d
    blob = json.dumps(extra, ensure_ascii=False, separators=(",", ":"))
    prog_rows = [["Key", "Value"], ["format", FORMAT_MARK]]
    for i in range(0, len(blob), 30000):
        prog_rows.append([f"extra {i // 30000 + 1}", blob[i:i + 30000]])

    readme = [[(text.replace("{title}", title or net.name or "Network"), style)] if style is not None else [""]
              for text, style in README]
    sheets = [
        {"name": "Read me", "rows": readme, "header": False, "widths": [118]},
        {"name": "Network", "rows": net_rows, "widths": [22, 90], "wrap": [1]},
        _sheet("Nodes", node_cols, node_rows, node_custom, ("description", "notes", "equation"),
               {"diagnostic_type": list(MD.TYPES), "kind": [CHANCE, DECISION, UTILITY], "defined": [*DEFINED_LABEL.values(), OWN_CHANCES], "scale": ["yes", "no"],
                "target": ["yes", "no"], "status": [s for s in STATUSES if s], "time": ["every step"]}),
        _sheet("Connections", CONN_COLS, conn_rows, arc_custom, ("description", "notes"),
               {"used": ["yes", "no"], "relation": [r for r in RELATIONS if r], "status": [s for s in STATUSES if s],
                "confounding": [w for w in CONFOUNDING_WORDS.values() if w],
                "style": ["dash", "dot"]}),
        _sheet("Sources", SOURCE_ABOUT + SOURCE_FIELDS, src_rows, src_custom, ("citation", "quote", "long_quote", "src_notes"),
               {"src_used": ["yes", "no"], "study_type": R.settings(net)["types"], "corrections": [c for c in R.CORRECTIONS if c]}),
        _sheet("Probabilities", PROB_COLS, prob_rows),
        _sheet("Model numbers", MODEL_COLS, model_rows, (),
               (), {"what": ["baseline chance", "background chance", "odds ratio", "relative risk", "chance alone"]}),
        _sheet("Files", FILE_COLS, file_rows, (), ("caption",)),
        *([_sheet("Maybe connected", MAYBE_COLS, maybe_rows, (), ("why", "notes"), {"found": ["to check", "connected", "not connected"]})]
          if maybe_rows else []),
        *([_sheet("Graph points", POINT_COLS, point_rows, (), (), {"bars": ["95% interval", "standard error"]})] if point_rows else []),
        {"name": "Program data", "rows": prog_rows, "widths": [14, 100]},
    ]
    TB.write_xlsx(path, sheets)
    if to_write:
        os.makedirs(files_dir, exist_ok=True)
        for name, data in to_write:
            with open(os.path.join(files_dir, name), "wb") as f:
                f.write(data)
        many = len(to_write) != 1
        notes.append(f"{len(to_write)} {'pictures and files were' if many else 'file was'} written to the folder "
                     f"“{os.path.basename(files_dir)}” next to the workbook. Keep the two together.")
    return notes


def _json_default(o):
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    return str(o)


# ------------------------------------------------------------------ reading

def _is_evidence_header(header) -> bool:
    names = [_norm(h) for h in header]
    return any(h.startswith("condition a") for h in names) and any(h.startswith("condition b") for h in names)


def workbook_kind(path: str) -> str:
    """"network": sheets this module turns into a network. "evidence": a table of reported associations
    (Condition A, Condition B, measure, value), the layout the Evidence Library reads. "table": anything else,
    for example one row per case. "" when the file cannot be read."""
    try:
        if os.path.splitext(path)[1].lower() in (".xlsx", ".xlsm"):     # a library can be very large: its headings say what it is
            names = TB.xlsx_sheets(path)
            if not any(_norm(n) in SHEET_NAMES["nodes"] for n in names):
                for n in names:
                    if _norm(n) in SHEET_NAMES["connections"] and _is_evidence_header(TB.xlsx_first_row(path, n)):
                        return "evidence"
        sheets = _read_all(path, keep=True)
    except Exception:       # noqa: BLE001
        return ""
    found, _rest = _find_sheets(sheets)
    if "nodes" in found:
        return "network"
    if "connections" in found:
        return "evidence" if _is_evidence_header(found["connections"][0]) else "network"
    return "table"


def looks_like_network(path: str) -> bool:
    """Does this workbook hold a network (rather than a table of cases or measurements)?"""
    try:
        return bool(_find_sheets(_read_all(path))[0])
    except Exception:       # noqa: BLE001
        return False


_last_read: dict = {}       # what workbook_kind just read, so that opening the workbook does not read it a second time


def _read_all(path: str, keep: bool = False) -> dict:
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_mtime_ns, st.st_size)
    kept = _last_read.pop(key, None)
    _last_read.clear()
    out = kept if kept is not None else _read_sheets(path)
    if keep:
        _last_read[key] = out
    return out


def _read_sheets(path: str) -> dict:
    out = {}
    if os.path.splitext(path)[1].lower() in (".xlsx", ".xlsm"):
        for name in TB.xlsx_sheets(path):
            out[name] = TB.read_table(path, name)
    else:
        out[os.path.splitext(os.path.basename(path))[0]] = TB.read_table(path)
    return out


def _find_sheets(all_sheets: dict):
    """-> ({role: (header, rows)}, [names of sheets nothing was done with])."""
    found, rest = {}, []
    for name, (header, rows) in all_sheets.items():
        role = next((r for r, names in SHEET_NAMES.items() if _norm(name) in names), None)
        if role and role not in found:
            found[role] = (header, rows)
        else:
            rest.append(name)
    if "nodes" not in found and _is_evidence_header(found.get("connections", ([],))[0]):
        return found, rest                  # a library of reported associations: its other sheets are not nodes
    for name in list(rest):                 # sheets with other names: go by their columns
        header, rows = all_sheets[name]
        if _norm(name) in ("read me", "readme", "instructions", "notes"):
            rest.remove(name)
            continue
        t = _Table(header, rows, CONN_COLS)
        if "connections" not in found and t.has("from") and t.has("to"):
            found["connections"] = (header, rows)
            rest.remove(name)
            continue
        t = _Table(header, rows, NODE_COLS)
        if "nodes" not in found and t.has("name") and (t.has("states") or t.has("kind") or t.has("section") or len(all_sheets) == 1):
            found["nodes"] = (header, rows)
            rest.remove(name)
    return found, rest


def load(path: str) -> Network:
    """Read a workbook into a network. What was read and what could not be placed is left in net.import_report."""
    rep = Report()
    found, rest = _find_sheets(_read_all(path))
    if not found.get("nodes") and not found.get("connections"):
        raise ModelError("This workbook has no sheet the program can turn into a network. It looks for a sheet named "
                         "Nodes (with a Node column) or Connections (with From and To columns). "
                         "File > Excel example workbook shows the layout.")
    net = Network(os.path.splitext(os.path.basename(path))[0])
    net._loading = True
    later_pending: dict[str, str] = {}      # node id -> name of the node it is the next-step copy of
    by_name: dict[str, str] = {}
    exact_name: dict[str, str] = {}

    def find_node(text, create=True):
        t = str(text or "").strip()
        if not t:
            return None
        if t in net.nodes:
            return net.nodes[t]
        nid = exact_name.get(_exact(t)) or (by_name.get(_norm(t)) if _norm(t) else None)
        if nid:
            return net.nodes[nid]
        if not create:
            return None
        n = net.add_node(unique_id(slugify(t) or "node", net.nodes), t)
        by_name[_norm(t)] = exact_name[_exact(t)] = n.id
        rep.add("nodes")
        if "nodes" in found:
            rep.note(f"“{t}” was not on the Nodes sheet, so a yes/no node was made for it.", "auto-node")
        else:
            rep.plain_nodes += 1
        return n

    # ---- the network itself
    if "network" in found:
        header, rows = found["network"]
        for r in [header] + rows:
            if len(r) < 2:
                continue
            k, v = _norm(r[0]), str(r[1]).strip()
            if k in ("field", "") or (k == "name" and not v):
                continue
            if k == "name":
                net.name = v
            elif k == "description":
                net.description = v
            elif k == "notes":
                net.notes = v
            elif k == "tags":
                net.tags = _items(v)
            elif k == "status":
                net.status = v
            elif k == "evidence grade":
                net.grade = v
            elif v:
                net.custom[str(r[0]).strip()] = v

    # ---- nodes
    sections: dict[tuple, str] = {}

    def section_id(path_text: str) -> str:
        parts = tuple(p.strip() for p in re.split(r"\s*/\s*|\s*>\s*", path_text) if p.strip())
        parent = ""
        for i in range(len(parts)):
            key = tuple(_norm(p) for p in parts[:i + 1])
            if key not in sections:
                sections[key] = net.add_submodel(parts[i], parent).id
            parent = sections[key]
        return parent

    defined: dict[str, str] = {}
    own: set[str] = set()               # relative risks where every cause has its own chance
    baseline: dict[str, str] = {}
    if "nodes" in found:
        t = _Table(*found["nodes"], NODE_COLS)
        if not t.has("name"):
            raise ModelError("The Nodes sheet needs a column named Node with the name of each node.")
        for row in t.rows:
            name = t.get(row, "name")
            if not name:
                continue
            own_id = t.get(row, "id")
            known = _exact(name) in exact_name or (bool(_norm(name)) and _norm(name) in by_name)
            twin = known and bool(own_id) and own_id not in net.nodes \
                and bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", own_id))
            if known and not twin:    # same name and no ID of its own: the same node again
                rep.note(f"The node “{name}” is listed twice on the Nodes sheet; the first row was used.", "dup-node")
                continue
            want = t.get(row, "id")
            nid = want if want and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", want) and want not in net.nodes else \
                unique_id(slugify(want or name) or "node", net.nodes)
            kind = next((k for k, words in KIND_WORDS.items() if _norm(t.get(row, "kind")) in words), CHANCE)
            states = _items(t.get(row, "states")) or (["yes", "no"] if kind != UTILITY else ["value"])
            if kind == UTILITY:
                states = ["value"]
            if len(set(states)) != len(states):
                rep.note(f"“{name}” names a state twice; the repeats were numbered.", "dup-state")
                seen: dict[str, int] = {}
                fixed = []
                for s in states:
                    seen[s] = seen.get(s, 0) + 1
                    fixed.append(s if seen[s] == 1 else f"{s} {seen[s]}")
                states = fixed
            n = net.add_node(nid, name, kind, states, submodel=section_id(t.get(row, "section")) if t.get(row, "section") else "")
            exact_name.setdefault(_exact(name), n.id)
            by_name.setdefault(_norm(name), n.id)   # a second node of the same name is pointed at by its ID
            rep.add("nodes")
            nums = [x.strip() for x in re.split(r"[;\n]", t.get(row, "numbers"))] if t.get(row, "numbers") else []
            for s, text in zip(n.states, nums):
                m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(?:to|\.\.|–|-|,)\s*(-?\d+(?:\.\d+)?)", text.replace("−", "-"))
                if m:
                    s.lo, s.hi = float(m.group(1)), float(m.group(2))
                elif _num(text) is not None:
                    s.value = _num(text)
            n.ordered = bool(_yes(t.get(row, "scale"), False))
            n.description, n.notes = t.get(row, "description"), t.get(row, "notes")
            n.tags = _items(t.get(row, "tags"))
            n.status, n.grade, n.icd10 = t.get(row, "status").lower() if t.get(row, "status").lower() in STATUSES else t.get(row, "status"), \
                t.get(row, "grade"), t.get(row, "code")
            n.target = bool(_yes(t.get(row, "target"), False))
            when = _norm(t.get(row, "time"))
            if when.startswith("next step of"):
                later_pending[n.id] = t.get(row, "time").strip()[len("next step of"):].strip()
            elif when in ("every step", "each step", "each", "changes", "yes"):
                n.time = "each"
            n.color = t.get(row, "color")
            x, y = _num(t.get(row, "x")), _num(t.get(row, "y"))
            if x is not None and y is not None:
                n.x, n.y = float(x), float(y)
            if t.get(row, "equation"):
                n.expression = t.get(row, "equation")
            d = _norm(t.get(row, "defined"))
            defined[n.id] = next((k for k, words in DEFINED_WORDS.items() if d in words), DEF_TABLE) if d else ""
            if "own chance" in d:
                own.add(n.id)
            _read_standing(n, t, row)
            n.diagnostic_type = MD.clean(t.get(row, "diagnostic_type"))
            n.unit, n.studied_range = t.get(row, "unit"), t.get(row, "studied_range")
            if t.get(row, "reference"):
                i = _state_of(n, t.get(row, "reference"))
                if i is None:
                    rep.note(f"{n.name} has no state “{t.get(row, 'reference')}”, so its Reference state was left out.", "reference")
                else:
                    n.reference = n.states[i].name
            if t.get(row, "baseline"):
                baseline[n.id] = t.get(row, "baseline")
            for i, title in t.extra:
                if i < len(row) and str(row[i]).strip():
                    n.custom[title] = str(row[i]).strip()

    # ---- connections (and the studies written on their rows)
    quick: list[tuple] = []
    if "connections" in found:
        t = _Table(*found["connections"], CONN_COLS + QUICK_COLS + SOURCE_FIELDS)
        if not (t.has("from") and t.has("to")):
            if _is_evidence_header(found["connections"][0]):
                raise ModelError("This is a library of reported associations (Condition A, Condition B), not a network. "
                                 "Open it with File > Open, or with Data > Evidence Library.")
            raise ModelError("The Connections sheet needs two columns, From and To, with the names of the two nodes of each arrow.")
        evidence_table = "nodes" not in found and not t.has("used") and _is_evidence_header(found["connections"][0])
        if evidence_table:
            rep.note("This is a table of reported associations (Condition A, Condition B), so every arrow was added for "
                     "reference only: it holds its studies and changes no result. Turn on “Used in the calculation” on the "
                     "arrows you want in the model.")
        for row in t.rows:
            a_name, b_name = t.get(row, "from"), t.get(row, "to")
            if not a_name or not b_name:
                if a_name or b_name:
                    rep.note(f"A row names only one node (“{a_name or b_name}”); an arrow needs both From and To, so it was skipped.", "half-arc")
                continue
            p, c = find_node(a_name), find_node(b_name)
            if p.id == c.id:
                rep.note(f"A row connects “{a_name}” to itself and was skipped.", "self-arc")
                continue
            used = _yes(t.get(row, "used"), not evidence_table)
            arc = net.arcs.get((p.id, c.id))
            first = arc is None
            if first:
                arc = _add_arc(net, p, c, used, rep, asked=_yes(t.get(row, "used")) is True, defined=defined.get(c.id, ""))
                if arc is None:
                    continue
                rep.add("connections")
            if first or not arc.relation:
                arc.relation = arc.relation or t.get(row, "relation")
            if first or not arc.confounding:
                arc.confounding = arc.confounding or _confounding(t.get(row, "confounding"))
            if first:
                arc.description, arc.label, arc.notes = t.get(row, "description"), t.get(row, "label"), t.get(row, "notes")
                arc.tags = _items(t.get(row, "tags"))
                arc.status, arc.grade = t.get(row, "status"), t.get(row, "grade")
                _read_standing(arc, t, row)
                arc.color, arc.style = t.get(row, "color"), t.get(row, "style")
                arc.width = float(_num(t.get(row, "width")) or 0.0)
                for i, title in t.extra:
                    if i < len(row) and str(row[i]).strip():
                        arc.custom[title] = str(row[i]).strip()
            else:
                says = _yes(t.get(row, "used"))
                if says is not None and says != arc.used:
                    rep.note(f"The rows of {p.name} → {c.name} disagree on “Used in calculation”; the first row was followed "
                             f"({'yes' if arc.used else 'no'}).", "used-differs")
            s = _source_from(t, row)
            if s is not None:
                if not first:                   # what this row says beyond the first one belongs to its study
                    s.custom = {title: str(row[i]).strip() for i, title in t.extra if i < len(row) and str(row[i]).strip()
                                and str(row[i]).strip() != arc.custom.get(title)}
                arc.sources.append(s)
                rep.add("sources")
            if t.get(row, "q_ratio") or t.get(row, "q_alone"):
                quick.append((c.id, p.id, t.get(row, "q_kind"), t.get(row, "q_ratio"), t.get(row, "q_lo"), t.get(row, "q_hi"), t.get(row, "q_alone")))

    # ---- tentative links: no direction, never in the calculation
    if "maybe" in found:
        t = _Table(*found["maybe"], MAYBE_COLS)
        if not (t.has("a") and t.has("b")):
            rep.note("The sheet Maybe connected needs two columns, Node A and Node B, so it was skipped.", "maybe-columns")
        else:
            for row in t.rows:
                a_name, b_name = t.get(row, "a"), t.get(row, "b")
                if not a_name and not b_name:
                    continue
                p, c = find_node(a_name, False) if a_name else None, find_node(b_name, False) if b_name else None
                if p is None or c is None or p is c:
                    rep.note(f"Maybe connected: “{a_name}” and “{b_name}” are not two nodes of this workbook, so the row was skipped.", "maybe-node")
                    continue
                if (p.id, c.id) in net.arcs or (c.id, p.id) in net.arcs:
                    rep.note(f"Maybe connected: {p.name} and {c.name} are already connected, so the row was skipped.", "maybe-arrow")
                    continue
                try:
                    arc = net.add_maybe(p.id, c.id, t.get(row, "why"))
                except ModelError as e:
                    rep.note(f"Maybe connected: {e}", "maybe-refused")
                    continue
                said = _norm(t.get(row, "found"))
                arc.found = "connected" if said in ("connected", "yes") else "not connected" if said in ("not connected", "no") else ""
                arc.notes = t.get(row, "notes")
                rep.add("tentative links")

    if "points" in found:
        t = _Table(*found["points"], POINT_COLS)
        got: dict[str, dict] = {}
        for row in t.rows:
            n, p = find_node(t.get(row, "node"), False), find_node(t.get(row, "parent"), False)
            if n is None or p is None:
                if any(str(x).strip() for x in row):
                    rep.note("Graph points: a row names a node that is not in the workbook and was skipped.", "points-node")
                continue
            q = {k: _num(t.get(row, k)) for k in ("x", "y", "lo", "hi")}
            if _yes(t.get(row, "from")):
                q["from"] = "equation"
            g = got.setdefault(n.id, {}).setdefault(p.id, {"points": [], "bars": "se" if _norm(t.get(row, "bars")).startswith(
                ("se", "standard")) else "95", "line": t.get(row, "line") or "straight"})
            g["points"].append(q)
            rep.add("graph points")
        for nid, g in got.items():
            net.nodes[nid].graph_data = g

    # ---- how each node is defined
    model_rows, rule_rows = [], []
    if "model" in found:
        mt = _Table(*found["model"], MODEL_COLS)
        for row in mt.rows:
            n = find_node(mt.get(row, "node"), create=False)
            if n is None:
                if mt.get(row, "node"):
                    rep.note(f"Model numbers names “{mt.get(row, 'node')}”, which is not a node.", "model-node")
                continue
            what = next((k for k, words in WHAT_WORDS.items() if _norm(mt.get(row, "what")) in words), None)
            said, _comma, mode = mt.get(row, "what").rpartition(",")
            mode = next((k for k, words in RULE_WORDS.items() if _norm(mode) in words), "") if what is None else ""
            if mode:
                what = next((k for k in ("or", "rr") if _norm(said) in WHAT_WORDS[k]), None)
            if mode or what in ("or", "rr") and mt.get(row, "when"):
                if what is not None:
                    rule_rows.append((n.id, what, mode, {k: mt.get(row, k) for k in ("parent", "level", "state", "value", "lo", "hi", "when", "source", "note")}))
                    continue
            if what is None:
                rep.note(f"Model numbers: “{mt.get(row, 'what')}” is not one of baseline chance, background chance, "
                         "odds ratio, relative risk, chance alone, or one of the two ratios with “, together”, “, either or both” or "
                         "“, times” after it.", "model-what")
                continue
            model_rows.append((n.id, what, mt.get(row, "parent"), mt.get(row, "level"), mt.get(row, "ref"), mt.get(row, "state"),
                               mt.get(row, "value"), mt.get(row, "lo"), mt.get(row, "hi")))
    for cid, pid, kind, ratio, lo, hi, alone in quick:
        p = net.nodes[pid]
        absent = D.absent_state(p)              # the ratio is about the parent being present, whichever state comes first
        level = p.states[0 if absent else 1].name
        c = net.nodes[cid]                      # and about the outcome being there, also when its “no” is listed first
        there = c.states[1].name if c.n == 2 and D.absent_state(c) == 0 else ""
        if ratio:
            w = "rr" if _norm(kind) in WHAT_WORDS["rr"] else "or"
            model_rows.append((cid, w, p.id, level, p.states[absent].name, there, ratio, lo, hi))
        if alone:
            model_rows.append((cid, "alone", p.id, level, "", there, alone, "", ""))
    has_rows = set()
    if "probabilities" in found:
        pt = _Table(*found["probabilities"], PROB_COLS)
        has_rows = {n.id for n in (find_node(pt.get(r, "node"), create=False) for r in pt.rows) if n is not None}
    kinds_seen: dict[str, set] = {}
    for nid, what, *_rest in model_rows + rule_rows:
        kinds_seen.setdefault(nid, set()).add(what)
    for n in net.nodes.values():
        if n.kind != CHANCE:
            continue
        want = defined.get(n.id, "")
        if not want:
            seen = kinds_seen.get(n.id, set())
            if n.expression:
                want = DEF_EXPR
            elif seen & {"or", "rr"} or ("baseline" in seen and n.parents and "alone" not in seen):
                want = DEF_EFFECTS
            elif seen & {"alone", "background"}:
                want = DEF_NOISY
            elif n.parents and n.id in baseline and n.id not in has_rows:
                want = DEF_EFFECTS              # it has a starting chance and arrows, but no ratios yet
            else:
                want = DEF_TABLE
        if want == DEF_EXPR and not n.expression:
            rep.note(f"“{n.name}” is marked as defined by an equation but has none; it keeps a table.", "no-equation")
            want = DEF_TABLE
        if want == DEF_NOISY:
            n.noisy = D.default_noisy(net, n)
            n.def_type = DEF_NOISY
        elif want == DEF_EFFECTS:
            n.effects = D.default_effects(net, n, "risk" if "rr" in kinds_seen.get(n.id, set()) else "odds")
            if n.id in own and n.effects["scale"] == "risk" and n.n == 2:
                n.effects["combine"] = "own"
            n.def_type = DEF_EFFECTS
        elif want == DEF_EXPR:
            n.def_type = DEF_EXPR
        if want != DEF_TABLE:
            n.table = n.table_lo = n.table_hi = None
        n.invalidate()
    for name in net.settle_tables():
        rep.note(f"{name} has more arrows than a table can hold, so it is defined by ratios. No numbers are given for them yet.", "too-many-arrows")
    for nid, seen in kinds_seen.items():
        if {"or", "rr"} <= seen and net.nodes[nid].def_type == DEF_EFFECTS:
            rep.note(f"{net.nodes[nid].name} has both odds ratios and relative risks. One node works with one kind, so all of "
                     f"them count as {'relative risks' if net.nodes[nid].effects['scale'] == 'risk' else 'odds ratios'}. "
                     "Convert the others, or check them in the Inspector.", "mixed-ratios")
    for nid, what, parent, level, ref, state, value, lo, hi in model_rows:
        _apply_model_number(net, net.nodes[nid], what, parent, level, ref, state, value, lo, hi, find_node, rep)
    for nid, _what, mode, given in rule_rows:
        _apply_rule(net, net.nodes[nid], mode, given, find_node, rep)
    _tidy_intervals(net)
    for nid, text in baseline.items():
        _apply_baseline(net, net.nodes[nid], text, rep)
    for nid in dict.fromkeys(r[0] for r in rule_rows):
        _check_rules(net, net.nodes[nid], rep)

    # ---- tables
    if "probabilities" in found:
        _read_probabilities(net, _Table(*found["probabilities"], PROB_COLS), find_node, rep)

    _tell_unknown(net, "nodes" in found, set(baseline), has_rows, model_rows, rep)

    # ---- sources
    by_uid: dict[str, tuple] = {}
    for h in [net] + list(net.nodes.values()) + list(net.arcs.values()) + list(net.submodels.values()):
        for s in h.sources:
            by_uid[s.uid] = (h, s)
    pending_files: list[tuple] = []          # (holder, source or None, file text, caption)
    if "sources" in found:
        t = _Table(*found["sources"], SOURCE_ABOUT + SOURCE_FIELDS)
        for row in t.rows:
            s = _source_from(t, row, need_content=False)
            own = {title: str(row[i]).strip() for i, title in t.extra if i < len(row) and str(row[i]).strip()}
            if s is None:
                if not own:
                    continue
                s = Source()
            s.custom = own
            a_name, b_name, n_name = t.get(row, "from"), t.get(row, "to"), t.get(row, "node")
            holder = None
            if a_name and b_name:
                p, c = find_node(a_name), find_node(b_name)
                if p.id != c.id:
                    holder = net.link_between(p.id, c.id)
                    if holder is None:
                        holder = _add_arc(net, p, c, False, rep)
                        if holder is not None:
                            rep.add("connections")
                            rep.note(f"A study names {p.name} and {c.name}, which had no arrow; an arrow for reference was added.", "src-arc")
            elif n_name or a_name or b_name:
                holder = find_node(n_name or a_name or b_name)
            elif t.get(row, "about_section"):
                holder = net.submodels[section_id(t.get(row, "about_section"))]
            else:
                holder = net
            if holder is None:
                continue
            if s.uid in by_uid:
                s.uid = Source().uid
            holder.sources.append(s)
            by_uid[s.uid] = (holder, s)
            rep.add("sources")
            pending_files += _named_files(t, row, holder, s, rep)
    if "connections" in found:
        t = _Table(*found["connections"], CONN_COLS + QUICK_COLS + SOURCE_FIELDS)
        if t.has("files") or t.has("pdf"):
            for row in t.rows:
                p, c = find_node(t.get(row, "from"), False), find_node(t.get(row, "to"), False)
                arc = net.arcs.get((p.id, c.id)) if p is not None and c is not None else None
                if arc is None or not (t.get(row, "files") or t.get(row, "pdf")):
                    continue
                src = next((s for s in arc.sources if s.uid == t.get(row, "uid")), arc.sources[-1] if arc.sources else None)
                pending_files += _named_files(t, row, arc, src, rep)

    # ---- files
    if "files" in found:
        t = _Table(*found["files"], FILE_COLS)
        for row in t.rows:
            f = t.get(row, "file")
            if not f:
                continue
            a_name, b_name, n_name = t.get(row, "from"), t.get(row, "to"), t.get(row, "node")
            holder = net
            if a_name and b_name:
                p, c = find_node(a_name, False), find_node(b_name, False)
                holder = net.link_between(p.id, c.id) if p is not None and c is not None else None
            elif n_name:
                holder = find_node(n_name, False)
            elif t.get(row, "about_section"):
                holder = net.submodels[section_id(t.get(row, "about_section"))]
            if holder is None:
                rep.note(f"The file “{f}” names a node or arrow that is not in the workbook.", "file-holder")
                continue
            src = by_uid.get(t.get(row, "source"), (None, None))[1] if t.get(row, "source") else None
            if src is not None and src not in holder.sources:
                src = None
            pending_files.append((holder, src, f, t.get(row, "caption"), t.get(row, "shown"), t.get(row, "embed")))
    _attach_files(net, path, pending_files, rep)

    # ---- things without a column
    for nid, name in later_pending.items():
        x = find_node(name, False)
        if x is not None and x.id != nid and nid in net.nodes:
            net.nodes[nid].later_of = x.id
        else:
            rep.note(f"“{net.nodes[nid].name}” is marked as the next step of “{name}”, which is not in the workbook.", "later-of")
    if "program" in found:
        _apply_program_data(net, found["program"], rep)

    for n in net.nodes.values():
        if n.kind == CHANCE:
            try:
                msgs = D.validate(net, n)
                if msgs and n.def_type == DEF_EXPR:         # written with the parents' names instead of their IDs?
                    was, n.expression = n.expression, D.names_to_ids(net, n, n.expression)
                    n.invalidate()
                    if n.expression != was:
                        again = D.validate(net, n)
                        if again:
                            n.expression = was
                            n.invalidate()
                        else:
                            msgs = again
            except Exception as e:      # noqa: BLE001
                msgs = [str(e)]
            works = not msgs
            if msgs and n.def_type == DEF_EXPR:
                try:
                    D.cond_dist(net, n, D.all_configs(net.parent_cards(n), 4096))
                    works = True                # it can be calculated; the message is only a warning
                except Exception:       # noqa: BLE001
                    pass
            if not works and n.def_type == DEF_EXPR:
                # the network must calculate after an import: keep the text, use an even table for now
                n.notes = (n.notes + "\n" if n.notes else "") + f"Equation from the workbook (not in use): {n.expression}"
                n.expression = ""
                n.def_type = DEF_TABLE
                n.basis = G.NOT_KNOWN
                n.missing = "; ".join(x for x in (n.missing, "Its equation could not be used, see the notes") if x)
                n.table = n.table_lo = n.table_hi = None
                net.settle_tables()
                n.invalidate()
                rep.note(f"{n.name}: its equation could not be used ({msgs[0]}). Its numbers are not known for now and "
                         "the equation text is in its notes.", "bad-equation")
            elif msgs:
                rep.note(f"{n.name}: {msgs[0]}", "validate")
    waiting = F.waiting_studies(net)
    if waiting:
        p, c = (net.nodes[i].name for i in waiting[0])
        rep.note(f"{len(waiting)} arrow{'s have' if len(waiting) != 1 else ' has'} a study marked “Used in the model”, but no "
                 f"number in the calculation yet (for example {p} → {c}). Open the arrow and press “Use this number”.")
    for h in (*net.nodes.values(), *net.arcs.values()):     # keep only what the studies themselves do not already say
        said, h.agree = h.agree, ""
        if said and AG.summary(h, net)["state"] != said:
            h.agree = said
    if rep.plain_nodes:
        rep.note(f"There is no Nodes sheet, so {'each of the ' + str(rep.plain_nodes) + ' names' if rep.plain_nodes > 1 else 'the one name'} "
                 "on the connections became a yes/no node whose numbers are not known yet.")
    if rest:
        rep.note("These sheets were not used: " + ", ".join(rest) + ".")
    net.import_report = rep
    return net


def _tell_unknown(net, listed: bool, baseline: set, has_rows: set, model_rows: list, rep: Report):
    """A number the workbook does not give is not known. It never becomes an even chance without a word."""
    base = baseline | {r[0] for r in model_rows if r[1] == "baseline"}
    own = has_rows | {r[0] for r in model_rows}
    for n in net.nodes.values():
        if n.kind != CHANCE or n.later_of:
            continue
        if n.def_type == DEF_EXPR:
            given = bool(n.expression)
        elif n.def_type == DEF_EFFECTS:
            given = n.id in base
        elif n.def_type == DEF_NOISY:
            given = n.id in own
        else:
            left, rows = G.even_rows(net, n)
            given = n.id in base and not n.parents or n.id in has_rows and not (left and _unnamed_rows(n))
        if not given:
            n.basis = G.NOT_KNOWN
        elif n.basis == G.NOT_KNOWN:
            n.basis = G.REPORTED if n.basis_from else ""
            rep.note(f"{n.name} is marked “not known” but has a number, so the number was used.", "known-after-all")
    k = sum(1 for n in net.nodes.values() if n.basis == G.NOT_KNOWN)
    if k and listed:
        rep.unknown = k


def _unnamed_rows(n) -> bool:
    return bool(getattr(n, "_open_rows", False))


MAX_CELLS = 1 << 22          # the largest table a workbook may ask for in so many words
SOFT_CELLS = 1 << 12         # and the largest one made without being asked (no "Used in calculation" column)


def _add_arc(net: Network, p, c, used: bool, rep: Report, asked: bool = False, defined: str = ""):
    """`defined`: how the workbook says c is defined. Only a table has to have room for every combination."""
    no_table = c.kind == CHANCE and (defined not in ("", DEF_TABLE) or asked and not defined)
    if used and c.kind != DECISION and not no_table:
        cells = c.n * p.n
        for pid in c.parents:
            cells *= net.nodes[pid].n
        if cells > (MAX_CELLS if asked else SOFT_CELLS):
            try:
                arc = net.add_arc(p.id, c.id, used=False)
            except ModelError as e:
                rep.note(f"{p.name} → {c.name} could not be added: {e}", "arc-fail")
                return None
            rep.note(f"{c.name} already has {len(c.parents)} arrows that count in the calculation; one more would make its "
                     f"table too large, so {p.name} → {c.name} was added for reference only.", "arc-many")
            return arc
    try:
        return net.add_arc(p.id, c.id, used=bool(used))
    except ModelError as e:
        if used:
            try:
                arc = net.add_arc(p.id, c.id, used=False)
                rep.note(f"{p.name} → {c.name} would close a loop, so it was added for reference only (it holds its studies "
                         "and changes no result).", "loop")
                return arc
            except ModelError:
                pass
        rep.note(f"{p.name} → {c.name} could not be added: {e}", "arc-fail")
        return None


def _source_from(t: _Table, row, need_content: bool = True) -> Source | None:
    s = Source()
    any_ = False
    for key, _title, _w, _al in SOURCE_FIELDS:
        v = t.get(row, key)
        if not v:
            continue
        if key == "src_notes":
            s.notes = v
        elif key == "src_used":
            s.used = bool(_yes(v, False))
            continue
        elif key in ("files", "pdf", "order"):      # the order is worked out here, by the person's own rules
            continue
        elif key == "uid":
            s.uid = v
            continue
        else:
            setattr(s, key, v)
        if key != "row_id":
            any_ = True
    if not any_ and (need_content or not (t.get(row, "files") or t.get(row, "pdf"))):
        return None
    s.corrections = R.correction_state(s.corrections) or s.corrections
    return s


def _state_of(node, text, default=None):
    t = _norm(text)
    if not str(text or "").strip():
        return default
    for i, s in enumerate(node.states):
        if _exact(s.name) == _exact(text) or (s.label and _exact(s.label) == _exact(text)):
            return i
    same = [i for i, s in enumerate(node.states) if _norm(s.name) == t or (s.label and _norm(s.label) == t)]
    return same[0] if len(same) == 1 else None


def _apply_model_number(net, n, what, parent, level, ref, state, value, lo, hi, find_node, rep):
    k = n.n
    j = _state_of(n, state, 0)
    if j is None:
        rep.note(f"{n.name} has no state “{state}”, so its number {value} was skipped.", "model-own-state")
        return
    if j == k - 1 and k > 1:                    # the last state holds what the others leave over
        if k == 2 and what in ("baseline", "background", "alone") and _prob(value) is not None:
            j, value = 0, repr(1.0 - _prob(value))
            lo, hi = (repr(1.0 - _prob(hi)) if _prob(hi) is not None else "", repr(1.0 - _prob(lo)) if _prob(lo) is not None else "")
        elif k == 2 and what == "or" and (_num(value) or 0) > 0:
            j, value = 0, repr(1.0 / _num(value))
            lo, hi = (repr(1.0 / _num(hi)) if (_num(hi) or 0) > 0 else "", repr(1.0 / _num(lo)) if (_num(lo) or 0) > 0 else "")
        else:
            rep.note(f"{n.name}: a number for “{n.states[j].name}”, its last state, is not used: that state gets what the "
                     f"others leave over. Put “{n.states[j].name}” first in the States column to use it.", "model-last-state")
            return
    if what in ("baseline", "background"):
        v = _prob(value)
        if v is None:
            rep.note(f"{n.name}: the {what} chance “{value}” is not a probability.", "model-value")
            return
        if n.def_type == DEF_EFFECTS:
            base = list(n.effects.get("baseline") or D.default_effects(net, n)["baseline"])
            base[j] = v
            if sum(base[:-1]) > 1 + 1e-9:
                rep.note(f"{n.name}: its starting chances add up to more than 100%.", "model-over")
            base[-1] = max(0.0, round(1.0 - sum(base[:-1]), 15))
            n.effects["baseline"] = base
            a, b = _prob(lo), _prob(hi)
            if k == 2 and a is not None and b is not None and a < b:
                n.effects["baseline_ci"] = [a, b]
        elif n.def_type == DEF_NOISY:
            leak = list(n.noisy.get("leak") or [0.0] * (k - 1) + [1.0])
            leak[j] = v
            leak[-1] = max(0.0, round(1.0 - sum(leak[:-1]), 15))
            n.noisy["leak"] = leak
            a, b = _prob(lo), _prob(hi)
            if k == 2 and a is not None and b is not None and a < b:
                n.noisy["leak_ci"] = [a, b]
        n.invalidate()
        return
    p = find_node(parent, create=False)
    if p is None or p.id not in n.parents:
        rep.note(f"{n.name}: “{parent}” is not one of its parents, so its number was skipped.", "model-parent")
        return
    li = _state_of(p, level, 0)
    if li is None:
        rep.note(f"{n.name}: {p.name} has no state “{level}”.", "model-level")
        return
    if what == "alone" and n.def_type == DEF_NOISY:
        v = _prob(value)
        if v is None:
            rep.note(f"{n.name}: “{value}” is not a probability.", "model-value")
            return
        vec = list(D.noisy_strength(net, n, p.id, p.states[li].name))
        vec[j] = v
        vec[-1] = max(0.0, round(1.0 - sum(vec[:-1]), 15))
        n.noisy.setdefault("strengths", {}).setdefault(p.id, {})[p.states[li].name] = vec
        a, b = _prob(lo), _prob(hi)
        if k == 2 and a is not None and b is not None and a < b:
            n.noisy.setdefault("ci", {}).setdefault(p.id, {})[p.states[li].name] = [a, b]
    elif what in ("or", "rr") and n.def_type == DEF_EFFECTS:
        v = _num(value)
        if v is None or v <= 0:
            rep.note(f"{n.name}: the ratio “{value}” for {p.name} is not a number above zero.", "model-value")
            return
        ri = _state_of(p, ref)
        if ri is not None and (ri != p.n - 1 or p.id in n.effects.get("ref", {})):
            n.effects.setdefault("ref", {})[p.id] = p.states[ri].name
        f = n.effects.setdefault("factors", {}).setdefault(p.id, {}).setdefault(p.states[li].name, {"v": [1.0] * (k - 1)})
        vs = list(np.resize(np.atleast_1d(np.array(f.get("v", [1.0] * (k - 1)), dtype=float)), k - 1))
        vs[j] = float(v)
        f["v"] = vs
        a, b = _num(lo), _num(hi)
        if a is not None and b is not None and 0 < a < b:
            los = list(np.resize(np.atleast_1d(np.array(f.get("lo", [np.nan] * (k - 1)), dtype=float)), k - 1))
            his = list(np.resize(np.atleast_1d(np.array(f.get("hi", [np.nan] * (k - 1)), dtype=float)), k - 1))
            los[j], his[j] = float(a), float(b)
            f["lo"], f["hi"] = los, his           # incomplete sets are dropped by _tidy_intervals
    else:
        rep.note(f"{n.name}: a “{what}” number does not fit how the node is defined ({DEFINED_LABEL.get(n.def_type, n.def_type)}).", "model-fit")
    n.invalidate()


def _rule_rows(net, n, word: str, nref) -> list[dict]:
    """The numbers of a node that change with the situation, as rows of Model numbers."""
    out = []
    for r in D.rules_of(n):
        if D.rule_ratio(n, r) is None or any(p not in net.nodes for p in [*(r.get("when") or {}), *(r.get("of") or [])]):
            continue
        kind = RU.kind_of(r)
        several = kind in (RU.TOGETHER, RU.EITHER)
        of, when = r["of"], dict(r["when"])
        level = "" if several else " | ".join(when.pop(of[0], []))
        d = {"node": nref(n), "what": word + {RU.TOGETHER: ", together", RU.EITHER: ", either or both", RU.TIMES: ", times"}.get(kind, ""),
             "parent": "; ".join(nref(net.nodes[p]) for p in of) if not several or set(of) != set(when) else "", "level": level,
             "when": "; ".join(f"{nref(net.nodes[p])} = {' | '.join(states)}" for p, states in when.items()),
             "source": r.get("source", ""), "note": r.get("note", "")}
        for j, v in enumerate(D.rule_ratio(n, r)):
            lo, hi = (None if r.get(k) is None else float(np.resize(np.array(r[k], dtype=float), n.n - 1)[j]) for k in ("lo", "hi"))
            out.append({**d, "state": n.states[j].name if n.n > 2 else "", "value": _n(v), "lo": _n(lo) if lo is not None else "",
                        "hi": _n(hi) if hi is not None else ""})
    return out


def _apply_rule(net, n, mode: str, given: dict, find_node, rep):
    """One row of Model numbers that holds only in some situations."""
    def skip(why):
        rep.note(f"{n.name}: the number {given['value']} that holds only when “{given['when']}” was skipped: {why}.", "model-rule")
    if n.def_type != DEF_EFFECTS:
        return skip(f"it does not fit how the node is defined ({DEFINED_LABEL.get(n.def_type, n.def_type)})")
    v, lo, hi = (_num(given[k]) for k in ("value", "lo", "hi"))
    j = _state_of(n, given["state"], 0)
    if v is None or v <= 0:
        return skip("it is not a ratio above zero")
    if j == n.n - 1 and n.n == 2 and n.effects.get("scale", "odds") == "odds":      # about “no”: the same change, turned around
        j, v, lo, hi = 0, 1 / v, 1 / hi if hi else None, 1 / lo if lo else None
    if j is None or j == n.n - 1:
        return skip("it is not about a state that has numbers of its own")
    when = {}
    for part in _when_rule_parts(n, given["when"], find_node):
        pair = _when_states(n, part, find_node)
        if pair is None:
            return skip(f"“{part}” does not name a parent of {n.name} in the calculation and one of its states")
        p, states = pair
        when[p] = [s for s in net.nodes[p].state_names if s in states or s in when.get(p, [])]
    names = [find_node(x, create=False) for x in ([given["parent"]] if find_node(given["parent"], create=False) else _items(given["parent"]))]
    if any(p is None or p.id not in n.parents for p in names):
        return skip(f"“{given['parent']}” is not one of its parents")
    of = list(dict.fromkeys(p.id for p in names)) or list(when)
    if mode in ("", "times"):
        if len(names) != 1:
            return skip("Parent must name one node")
        if of[0] not in when:
            p = names[0]
            at = [_state_of(p, x) for x in given["level"].split("|")] if given["level"].strip() else [
                0 if D.effects_ref_index(net, n, p.id) else 1]
            if None in at:
                return skip(f"{p.name} has no state “{given['level']}”")
            when = {p.id: [p.states[i].name for i in sorted(set(at))], **when}
    r = {"when": when, "of": of}
    if mode == "either":
        r["any"] = True
    if mode == "times":
        r["times"] = True
    r.update({k: given[k] for k in ("source", "note") if given[k]})
    rules = n.effects.setdefault("rules", [])
    k = n.n - 1
    same = next((x for x in rules if {a: b for a, b in x.items() if a not in ("v", "lo", "hi")} == r and np.isnan(x["v"][j])), None)
    if same is None:
        same = {**r, "v": [float("nan")] * k}         # a state without a row of its own gets a 1 in _check_rules
        rules.append(same)
    same["v"][j] = float(v)
    if lo is not None and hi is not None and 0 < lo < hi:
        for key, x in (("lo", lo), ("hi", hi)):
            same.setdefault(key, [float("nan")] * k)[j] = float(x)
    n.invalidate()


def _when_rule_parts(n, text: str, find_node) -> list[str]:
    parts = [p.strip() for p in re.split(r"\s*(?:;|\n)\s*", text or "") if p.strip()]
    if all(_when_states(n, p, find_node) for p in parts):
        return parts
    return _when_parts(n, text, find_node)


def _when_states(n, part: str, find_node):
    """"Group = a | b" -> (the parent's id, its states), None when it does not name them."""
    for sign in (r"=", r":", r"\bis\b"):
        for m in reversed(list(re.finditer(sign, part, re.I))):
            p = find_node(part[:m.start()].strip(), create=False) if part[:m.start()].strip() else None
            if p is None or p.id not in n.parents:
                continue
            whole = _state_of(p, part[m.end():].strip())
            at = [whole] if whole is not None else [_state_of(p, x) for x in re.split(r"\||\bor\b", part[m.end():])]
            if None not in at:
                return p.id, [p.states[i].name for i in at]
    return None


def _check_rules(net, n, rep):
    """What cannot be used is said and left out; the rest stays."""
    if not n.effects or not n.effects.get("rules"):
        return
    keep = []
    for r in n.effects["rules"]:
        r["v"] = [1.0 if x != x else x for x in r["v"]]
        why = D.rule_problem(net, n, r)
        if why:
            rep.note(f"{n.name}: a number that holds only in some situations was skipped: {why}.", "model-rule")
        else:
            keep.append(r)
    n.effects["rules"] = keep
    if not keep:
        n.effects.pop("rules")
    n.invalidate()
    for t in D.rule_clashes(net, n):
        rep.note(t, "model-rule-clash")


def _tidy_intervals(net):
    """A ratio's interval is kept only when every outcome state got one."""
    for n in net.nodes.values():
        if n.def_type != DEF_EFFECTS or not n.effects:
            continue
        for sts in [*(n.effects.get("factors") or {}).values(), dict(enumerate(n.effects.get("rules") or []))]:
            for f in sts.values():
                if isinstance(f, dict) and f.get("lo") is not None:
                    if np.isnan(np.array(f["lo"], dtype=float)).any() or np.isnan(np.array(f["hi"], dtype=float)).any():
                        f.pop("lo", None)
                        f.pop("hi", None)


def _apply_baseline(net, n, text, rep):
    if n.kind != CHANCE:
        return
    vals = [_prob(x) for x in _items(text)] if re.search(r"[;\n]", text) else [_prob(text)]
    if any(v is None for v in vals):
        rep.note(f"{n.name}: the baseline chance “{text}” is not a probability.", "baseline")
        return
    if n.def_type == DEF_EFFECTS:
        base = vals + [max(0.0, round(1.0 - sum(vals), 15))] if len(vals) == n.n - 1 else vals
        if len(base) == n.n:
            n.effects["baseline"] = base
    elif n.def_type == DEF_NOISY:
        leak = vals + [max(0.0, round(1.0 - sum(vals), 15))] if len(vals) == n.n - 1 else vals
        if len(leak) == n.n:
            n.noisy["leak"] = leak
    elif n.def_type == DEF_TABLE and n.parents:
        rep.note(f"{n.name} has arrows into it and a table of its own, so its baseline chance {text} was not used.", "baseline-table")
    elif n.def_type == DEF_TABLE:
        row = vals + [max(0.0, round(1.0 - sum(vals), 15))] if len(vals) == n.n - 1 else vals
        if len(row) == n.n and sum(row) > 0:
            n.table = np.array(row, dtype=float)
        else:
            rep.note(f"{n.name}: the baseline chance needs {n.n - 1} or {n.n} numbers.", "baseline")
    n.invalidate()


_WHEN_PART = re.compile(r"(.+?)\s*(?:=|:|\bis\b)\s*(.+)")


def _when_pair(n, part: str, find_node):
    """"Rain = yes" -> (what is before the sign, what is after it). A name may hold the sign itself
    ("BMI >=30 = yes", "Is a smoker: no"), so the split that names a parent and one of its states is taken."""
    for sign in (r"=", r":", r"\bis\b"):
        for m in reversed(list(re.finditer(sign, part, re.I))):
            a, b = part[:m.start()].strip(), part[m.end():].strip()
            if not a or not b:
                continue
            pn = find_node(a, create=False)
            if pn is not None and pn.id in n.parents and _state_of(pn, b) is not None:
                return a, b
    m = _WHEN_PART.fullmatch(part)
    return (m.group(1).strip(), m.group(2).strip()) if m else None


def _when_parts(n, text: str, find_node) -> list[str]:
    """Split "Rain = yes; Rush hour = no" into its parts. Semicolons and new lines always separate; "and",
    "&" and commas do too when every part then names a parent and one of its states (names may hold commas)."""
    first = None
    for seps in (r";|\n", r";|\n|&|\band\b", r";|\n|&|\band\b|,"):
        parts = [p.strip() for p in re.split(rf"\s*(?:{seps})\s*", text or "") if p.strip()]
        if first is None:
            first = parts
        good = True
        for part in parts:
            m = _when_pair(n, part, find_node)
            pn = find_node(m[0], create=False) if m else None
            if pn is None or pn.id not in n.parents or _state_of(pn, m[1]) is None:
                good = False
                break
        if good:
            return parts
    return first or []


def _read_probabilities(net, t: _Table, find_node, rep: Report):
    touched: dict[str, np.ndarray] = {}
    todo = []
    for row in t.rows:
        n = find_node(t.get(row, "node"), create=False)
        if n is None:
            if t.get(row, "node"):
                rep.note(f"Probabilities names “{t.get(row, 'node')}”, which is not a node.", "prob-node")
            continue
        if n.kind == DECISION or (n.kind == CHANCE and n.def_type != DEF_TABLE):
            rep.note(f"{n.name} is not defined by a table, so its rows on Probabilities were skipped.", "prob-def")
            continue
        parents = [net.nodes[p] for p in n.parents]
        choice: list = [None] * len(parents)
        ok = True
        said = False
        for part in _when_parts(n, t.get(row, "when"), find_node):
            m = _when_pair(n, part, find_node)
            if not m:
                ok = False
                break
            said = True
            pn = find_node(m[0], create=False)
            if pn is None or pn.id not in n.parents:
                rep.note(f"{n.name}: “{m[0]}” in the When column is not one of its parents.", "prob-parent")
                ok = False
                break
            si = _state_of(pn, m[1])
            if si is None:
                rep.note(f"{n.name}: {pn.name} has no state “{m[1]}”.", "prob-state")
                ok = False
                break
            choice[n.parents.index(pn.id)] = si
        if not ok:
            if not said:
                rep.note(f"{n.name}: the When text “{t.get(row, 'when')}” was not understood. Write it as Parent = state; Other = state.", "prob-when")
            continue
        todo.append((sum(c is not None for c in choice), len(todo), n, parents, choice, row))
    # a row that names every parent wins over one that leaves a parent open, wherever it stands on the sheet
    for _named, _i, n, parents, choice, row in sorted(todo, key=lambda x: x[:2]):
        idx = tuple(slice(None) if c is None else c for c in choice)
        if n.kind == UTILITY:
            v = _num(t.get(row, "p"))
            if v is None:
                continue
            if idx:
                n.table[idx] = v
            else:
                n.table = np.array(float(v))
            rep.add("numbers")
            continue
        j = _state_of(n, t.get(row, "state"))
        if j is None:
            rep.note(f"{n.name} has no state “{t.get(row, 'state')}”.", "prob-own-state")
            continue
        v = _prob(t.get(row, "p"))
        if v is None:
            if t.get(row, "p"):
                rep.note(f"{n.name}: “{t.get(row, 'p')}” is not a probability.", "prob-value")
            continue
        if n.id not in touched:
            touched[n.id] = np.zeros(n.table.shape, dtype=bool)
        n.table[idx + (j,)] = v
        touched[n.id][idx + (j,)] = True
        rep.add("numbers")
        lo, hi = _prob(t.get(row, "lo")), _prob(t.get(row, "hi"))
        has = lo is not None and hi is not None and lo <= v <= hi and lo < hi
        if (lo is not None or hi is not None) and not has:
            rep.note(f"{n.name}: the interval {t.get(row, 'lo')} to {t.get(row, 'hi')} does not hold the value "
                     f"{t.get(row, 'p')}, so the interval was left out.", "prob-interval")
        if has and (n.table_lo is None or n.table_lo.shape != n.table.shape):
            n.table_lo = np.full(n.table.shape, np.nan)
            n.table_hi = np.full(n.table.shape, np.nan)
        if n.table_lo is not None and n.table_lo.shape == n.table.shape:
            n.table_lo[idx + (j,)] = lo if has else np.nan
            n.table_hi[idx + (j,)] = hi if has else np.nan
        src = t.get(row, "source")
        if src and all(c is not None for c in choice):
            flat = int(np.ravel_multi_index(tuple(choice), tuple(p.n for p in parents))) if parents else 0
            n.param_sources[f"{flat}:{j}"] = src
    for nid, mask in touched.items():
        n = net.nodes[nid]
        # a row with one state left out gets the remainder there; a row never mentioned keeps its even split
        given = mask.sum(axis=-1)
        n._open_rows = bool(np.any(given == 0))
        full = given > 0
        part = np.where(mask, n.table, 0.0).sum(axis=-1)
        one_missing = (given == n.n - 1) & (part <= 1 + 1e-9)
        if np.any(one_missing):
            fill = np.clip(1.0 - part, 0.0, 1.0)
            n.table = np.where(~mask & one_missing[..., None], fill[..., None], n.table)
        some = (given > 0) & (given < n.n - 1)
        if np.any(some):
            rest = np.clip(1.0 - part, 0.0, 1.0) / np.maximum(1, n.n - given)
            n.table = np.where(~mask & some[..., None], rest[..., None], n.table)
        if n._open_rows and n.parents:          # a row that is reported as even is not an empty one
            even = full & np.all(np.abs(n.table - 1.0 / n.n) < G.STAND_IN, axis=-1)
            n.given_even = [{p: net.nodes[p].states[i].name for p, i in zip(n.parents, idx)} for idx in np.argwhere(even)]
        n.invalidate()
        net.touch_params(n)


def _file_names(text) -> list[str]:
    """The files a cell names. A comma or a semicolon can be part of a file's name, so a cell is only split
    there when every piece ends like a file name does."""
    out = []
    for line in str(text or "").splitlines():
        line = line.strip()
        for sep in (";", ","):
            parts = [p.strip() for p in line.split(sep) if p.strip()]
            if len(parts) > 1 and all(re.search(r"\.[A-Za-z0-9]{1,5}\"?$", p) for p in parts):
                out += parts
                break
        else:
            line = line.strip(";").strip()
            if line:
                out.append(line)
    return out


def _named_files(t: _Table, row, holder, src, rep: Report) -> list[tuple]:
    """What the Files and PDF cells of one study name, as rows for _attach_files."""
    out = [(holder, src, f, "", "", "") for f in _file_names(t.get(row, "files"))]
    for f in _file_names(t.get(row, "pdf")):
        if re.match(r"^https?://", f, re.I):
            if src is not None and not src.url:
                src.url = f
            elif src is not None and src.url != f:
                src.custom.setdefault("PDF", f)
            continue
        out.append((holder, src, f, "", "", "pdf"))
    return out


def _local_name(text: str) -> str:
    """A file name as typed, without quotation marks; file:///C:/x%20y.pdf becomes C:/x y.pdf."""
    name = text.strip().strip('"').strip()
    if name.lower().startswith("file:"):
        name = unquote(re.sub(r"^file:/{0,3}", "", name, flags=re.I))
        if not re.match(r"^[A-Za-z]:", name):
            name = "/" + name
    return name


def _attach_files(net, workbook_path, pending, rep: Report):
    """Bring in the pictures and files the workbook names. A plain file name is looked for in the folder
    "<workbook name> files", then beside the workbook; a full path is used as it is. The paper's own PDF
    (the PDF column) is never copied: the network keeps where it is. Pictures are copied, unless together
    they would make the network file very large."""
    folder = os.path.dirname(os.path.abspath(workbook_path))
    stem = os.path.splitext(os.path.basename(workbook_path))[0]
    where: dict[tuple, str | None] = {}
    lost = set()            # each missing PDF is told once, however many studies name it

    def look(name: str, pdf: bool) -> str | None:
        """The file on disk, or None."""
        if (name, pdf) not in where:
            whole = os.path.isabs(name) or re.match(r"^[A-Za-z]:[\\/]|^\\\\", name)
            if whole:
                tries = [name]
            else:
                rel = name if os.sep == "\\" else name.replace("\\", "/")
                tries = [os.path.normpath(os.path.join(folder, d, rel)) for d in (stem + " files", "", "files", *(PDF_FOLDERS if pdf else ()))]
            if pdf and not name.lower().endswith(".pdf"):
                tries += [t + ".pdf" for t in tries]
            there = next((t for t in tries if os.path.isfile(t)), "") or whole and places.find(tries[-1], workbook_path, wide=True)
            where[(name, pdf)] = there or None
        return where[(name, pdf)]

    rows = []
    for holder, src, text, caption, shown, embed in pending:
        name = _local_name(text)
        if name:
            pdf = embed == "pdf"
            rows.append((holder, src, name, look(name, pdf), caption, shown, embed))
    papers = {f for *_x, f, _c, _s, e in rows if f and e == "pdf"}      # also when the Files column names them again
    rows = [(*r[:6], "pdf") if r[3] in papers and _yes(r[6]) is not True else r for r in rows]
    small = {f: os.path.getsize(f) for *_x, f, _c, _s, e in rows if f and e != "pdf" and _yes(e) is None}
    total = sum(v for v in small.values() if v <= EMBED_LIMIT)
    too_much = total > EMBED_TOTAL
    if too_much:
        rep.linked = (f"Its pictures and files add up to {total / 1024 ** 2:,.0f} MB, so the network links to them and holds no "
                      "copies: leave them where they are.")
    done: dict[tuple, Attachment | None] = {}
    blobs: dict[str, str] = {}
    for holder, src, name, full, caption, shown, embed in rows:
        leaf = re.split(r"[\\/]", name)[-1]
        pdf = embed == "pdf"
        key = (id(holder), src.uid if src is not None else "", os.path.normcase(full) if full else leaf.lower())
        if key in done:                       # named on a Sources row and again on the Files sheet
            a = done[key]
            if a is not None:
                a.caption = a.caption or caption
                if shown:
                    a.name = shown
            continue
        absolute = os.path.isabs(name) or bool(re.match(r"^[A-Za-z]:[\\/]|^\\\\", name))
        mime = "application/pdf" if pdf else file_type(leaf)
        link = pdf or _yes(embed) is False
        if full is None and not absolute and not link:
            rep.note(f"The file “{name}” was not found next to the workbook, so it was not attached.", "file-missing")
            done[key] = None
            continue
        if full is None:
            a = Attachment(name=shown or leaf, mime=mime, path=name if absolute else os.path.join(folder, name), caption=caption)
            if pdf and name not in lost:
                lost.add(name)
                rep.note(f"The PDF “{name}” was not found. Its name is kept, and the study opens it once it is there.", "pdf-missing")
            elif not pdf:
                rep.note(f"The file “{name}” was not found, so the network keeps a link to it and no copy.", "file-link")
        elif link or (too_much and _yes(embed) is None):
            a = Attachment(name=shown or os.path.basename(full), mime=mime, path=full, caption=caption)
        elif os.path.getsize(full) > EMBED_LIMIT:
            a = Attachment(name=shown or leaf, mime=mime, path=full, caption=caption)
            rep.note(f"The file “{leaf}” is large, so the network keeps a link to it and no copy.", "file-large")
        else:
            if full not in blobs:
                try:
                    with open(full, "rb") as f:
                        blobs[full] = net.add_blob(f.read())
                except OSError as e:
                    rep.note(f"The file “{name}” could not be read ({e.strerror or e}), so it was not attached.", "file-unreadable")
                    done[key] = None
                    continue
            a = Attachment(name=shown or leaf, mime=mime, blob=blobs[full], caption=caption)
        if src is not None:
            a.source = src.uid
            src.figures.append(a.uid)
        holder.attachments.append(a)
        done[key] = a
        rep.add("PDFs" if a.linked and a.is_pdf else "files")


def _apply_program_data(net, sheet, rep: Report):
    header, rows = sheet
    chunks = []
    for r in [header] + rows:
        if len(r) >= 2 and _norm(r[0]).startswith("extra"):
            chunks.append((int(re.sub(r"\D", "", str(r[0])) or 0), str(r[1])))
    if not chunks:
        return
    try:
        extra = json.loads("".join(text for _i, text in sorted(chunks)))
    except ValueError:
        rep.note("The Program data sheet was changed and could not be read; colors, sizes and saved scenarios were left out.")
        return
    for nid, d in (extra.get("nodes") or {}).items():
        n = net.nodes.get(nid)
        if n is None:
            continue
        for k in ("w", "display", "watch"):
            if k in d:
                setattr(n, k, d[k])
        for s, sd in zip(n.states, d.get("states") or []):
            s.label, s.description = sd.get("label", ""), sd.get("description", "")
    for d in extra.get("arcs") or []:
        a = net.arcs.get((d.get("from"), d.get("to"))) if isinstance(d, dict) else None
        if a is not None and a.used and isinstance(d.get("overlap"), dict):
            a.overlap = d["overlap"]
    by_name = {}
    for s in net.submodels.values():
        by_name[(s.parent, _norm(s.name))] = s
    old = {d.get("id"): d for d in extra.get("submodels") or []}

    def new_parent(old_id, depth=0):
        """The section of this workbook that stands for a section of the saved network; a section with
        no nodes in it is made again here."""
        d = old.get(old_id)
        if d is None or depth > 50:
            return None
        up_id = ""
        if d.get("parent"):
            up = new_parent(d["parent"], depth + 1)
            if up is None:
                return None
            up_id = up.id
        key = (up_id, _norm(d.get("name", "")))
        if key not in by_name:
            by_name[key] = net.add_submodel(d.get("name") or "Section", up_id)
        return by_name[key]
    for oid, d in old.items():
        s = new_parent(oid)
        if s is None:
            continue
        s.x, s.y, s.color = float(d.get("x", 0)), float(d.get("y", 0)), d.get("color", "")
        keep = s.id, s.name, s.parent, s.sources, s.attachments
        s._info_from_dict(d)
        s.id, s.name, s.parent, s.sources, s.attachments = keep
    for t in extra.get("textboxes") or []:
        tb = TextBox.from_dict(t)
        if tb.submodel and tb.submodel in old:
            s = new_parent(tb.submodel)
            tb.submodel = s.id if s is not None else ""
        net.textboxes.append(tb)
    for c in extra.get("cases") or []:
        try:
            net.cases.append(Case.from_dict(c))
        except Exception:       # noqa: BLE001
            pass
    for nid, ev in (extra.get("evidence") or {}).items():
        n = net.nodes.get(nid)
        if n is None or not isinstance(ev, dict):
            continue
        if ev.get("kind", "hard") == "soft" and len(ev.get("likelihood") or []) != n.n:
            continue
        if ev.get("kind", "hard") != "soft" and ev.get("state") not in [s.name for s in n.states]:
            continue
        net.evidence[nid] = ev
    net.tag_colors.update(extra.get("tag_colors") or {})
    net.settings.update(extra.get("settings") or {})
    net.scripts.update(extra.get("scripts") or {})
    net.touch_structure()
