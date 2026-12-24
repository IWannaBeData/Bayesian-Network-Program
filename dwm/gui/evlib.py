"""Evidence Library: load a literature spreadsheet (one row per reported association) and use its rows
as sources, or build a draft web of reference-only arrows from it. Reported values are stored as written."""
from __future__ import annotations

import html
import json
import os
import re
from datetime import date, timedelta
from urllib.parse import unquote

from PySide6.QtCore import QAbstractTableModel, QMimeData, QModelIndex, QSortFilterProxyModel, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QFileDialog, QLabel, QLineEdit, QSplitter,
                               QTableView, QTextBrowser, QVBoxLayout)

from ..core import layout as LY
from ..core import places
from ..core.model import Attachment, ModelError, Source, file_type, unique_id
from ..io import tabular
from . import theme as T
from .document import settings, start_folder
from .infotabs import SOURCE_MIME, file_sources
from .widgets import HelpButton, button, hint, info, reading, row, run_dialog

ICD_CHAPTERS = [
    ("A00", "B99", "Infectious diseases"), ("C00", "D49", "Neoplasms"), ("D50", "D89", "Blood and immune"),
    ("E00", "E89", "Endocrine and metabolic"), ("F01", "F99", "Mental and behavioral"), ("G00", "G99", "Nervous system"),
    ("H00", "H59", "Eye"), ("H60", "H95", "Ear"), ("I00", "I99", "Circulatory"), ("J00", "J99", "Respiratory"),
    ("K00", "K95", "Digestive"), ("L00", "L99", "Skin"), ("M00", "M99", "Musculoskeletal"),
    ("N00", "N99", "Genitourinary"), ("O00", "O9A", "Pregnancy and childbirth"), ("P00", "P96", "Perinatal"),
    ("Q00", "Q99", "Congenital"), ("R00", "R99", "Symptoms and signs"), ("S00", "T88", "Injury and poisoning"),
    ("U00", "U85", "Special purposes"), ("V00", "Y99", "External causes"), ("Z00", "Z99", "Health status factors"),
]


def icd_chapter(code: str) -> str:
    c = (code or "").strip().upper().replace(".", "")[:3]
    if len(c) < 3 or not c[0].isalpha():
        return ""
    for lo, hi, name in ICD_CHAPTERS:
        if lo <= c <= hi:
            return name
    return ""


def _find(header, *needles):
    low = [h.strip().lower() for h in header]
    for needle in needles:
        for i, h in enumerate(low):
            if h == needle:
                return i
    for needle in needles:
        for i, h in enumerate(low):
            if h.startswith(needle):
                return i
    for needle in needles:
        for i, h in enumerate(low):
            if needle in h:
                return i
    return None


def _day(heading: str, text: str) -> str:
    """A day as Excel stores it, a count of days, written as a date. Only under a heading that speaks of a date."""
    if re.fullmatch(r"[34567]\d{4}(\.\d+)?", text) and re.search(r"\b(date|day|on)\b", heading, re.I):
        return (date(1899, 12, 30) + timedelta(days=int(float(text)))).isoformat()
    return text


class Library:
    """The loaded spreadsheet. `rows` are dicts with fixed keys, values exactly as in the sheet."""
    KEYS = [("row_id", ("row id", "association id", "id")), ("paper_id", ("paper id",)), ("link", ("link", "url")),
            ("a", ("condition a",)), ("a_icd", ("a icd",)), ("b", ("condition b",)), ("b_icd", ("b icd",)),
            ("relationship", ("relationship",)), ("measure", ("measure type", "measure")), ("value", ("value",)),
            ("ci_low", ("95% ci low", "ci low")), ("ci_high", ("95% ci high", "ci high")), ("p", ("p-value", "p value")),
            ("events", ("events",)), ("total", ("total",)), ("comparator", ("comparator",)), ("adjustment", ("adjustment",)),
            ("population", ("population",)), ("n", ("n",)), ("followup", ("follow-up", "follow up")),
            ("where", ("where in paper", "where")), ("excerpt", ("verbatim excerpt", "excerpt", "quote")),
            ("fit", ("fit verdict",)), ("reviewer_status", ("reviewer status",)), ("notes", ("extraction notes",))]
    PAPER_KEYS = [("paper_id", ("paper id",)), ("pmid", ("pmid",)), ("doi", ("doi",)), ("link", ("link", "url")),
                  ("citation", ("citation",)), ("year", ("publication year", "year")),
                  ("study_type", ("article type", "study type")), ("tier", ("evidence tier",)), ("journal", ("journal",)),
                  ("impact_factor", ("journal impact factor", "impact factor", "jif")),
                  ("citations", ("number of citations", "citations", "times cited")),
                  ("corrections", ("corrections/retractions", "corrections", "retraction status")),
                  ("correction_note", ("correction notice",))]

    # columns of the library that say more about a study; a column not listed here is kept under its own name
    MORE_KEYS = [("quote", ("quote from paper",)), ("quote_where", ("quote location",)), ("long_quote", ("longer quote",)),
                 ("journal", ("journal",)), ("impact_factor", ("journal impact factor", "impact factor")),
                 ("citations", ("number of citations", "citations (crossref)", "citations")),
                 ("corrections", ("corrections/retractions",)), ("correction_note", ("correction notice",)),
                 ("figure_note", ("figure / table source",)), ("pdf", ("pdf (link)", "pdf link", "pdf"))]

    def __init__(self):
        self.path = ""
        self.rows: list[dict] = []
        self.papers: dict[str, dict] = {}
        self.note = ""

    def load(self, path: str):
        self.path = path
        self.rows, self.papers = [], {}
        links, pictures, offset = {}, {}, None
        assoc, papers = None, None
        if path.lower().endswith((".xlsx", ".xlsm")):
            names = tabular.xlsx_sheets(path)
            a_name = next((n for n in names if "assoc" in n.lower()), None)
            p_name = next((n for n in names if n.lower().startswith("paper")), None)
            if a_name is None:
                for n in names:                       # any sheet that has the two condition columns
                    h, _ = tabular.read_table(path, n)
                    if _find(h, "condition a") is not None and _find(h, "condition b") is not None:
                        a_name = n
                        break
            if a_name is None:
                raise ModelError("No sheet with “Condition A” and “Condition B” columns was found in this workbook.")
            grid = tabular.read_rows(path, a_name)
            offset = next((i for i, r in enumerate(grid) if any(x.strip() for x in r)), 0)
            assoc = (grid[offset] if grid else []), grid[offset + 1:]
            links, pictures = tabular.xlsx_links(path, a_name), tabular.xlsx_pictures(path, a_name)
            if p_name:
                papers = tabular.read_table(path, p_name)
        else:
            assoc = tabular.read_table(path)
            side = os.path.join(os.path.dirname(path), "Papers.csv")
            for cand in (side, re.sub(r"(?i)associations", "Papers", path)):
                if cand != path and os.path.exists(cand):
                    papers = tabular.read_table(cand)
                    break
        header, body = assoc
        cols = {k: _find(header, *needles) for k, needles in self.KEYS}
        if cols["n"] is not None and header[cols["n"]].strip().lower() != "n":
            cols["n"] = next((i for i, h in enumerate(header) if h.strip().lower() == "n"), None)
        if cols["a"] is None or cols["b"] is None:
            raise ModelError("This sheet needs columns named “Condition A …” and “Condition B …”.")
        low = [h.strip().lower() for h in header]
        more = {}
        for k, needles in self.MORE_KEYS:           # exact names first, then names that begin like that
            i = next((i for needle in needles for i, h in enumerate(low) if h == needle),
                     next((i for needle in needles for i, h in enumerate(low) if h.startswith(needle)), None))
            more[k] = i if i not in cols.values() else None
        if more["journal"] == more["impact_factor"]:
            more["journal"] = None
        known = {i for i in (*cols.values(), *more.values()) if i is not None}
        own = [(i, h.strip()) for i, h in enumerate(header) if h.strip() and i not in known]
        folders = {}                    # where a PDF named in the sheet was found, one folder serves them all
        for at, r in enumerate(body):
            d = {k: (r[i].strip() if i is not None and i < len(r) else "") for k, i in cols.items()}
            if not (d["a"] or d["b"]):
                continue
            m = {k: (r[i].strip() if i is not None and i < len(r) else "") for k, i in more.items()}
            m["own"] = {h: _day(h, r[i].strip()) for i, h in own if i < len(r) and r[i].strip() not in ("", "-")}
            m["own"].pop("PDF (embedded)", None)        # where on the sheet a copy lies: of no use outside it
            if m["pdf"] and not m["pdf"].lower().endswith(".pdf"):
                m["own"]["PDF"] = m["pdf"]              # "No PDF: abstract only"
            if offset is not None:
                line = offset + 1 + at
                m["pictures"] = pictures.get(line, [])
                m["pdf"] = self._pdf(links.get((line, more["pdf"]), "") or m["pdf"], folders)
            else:
                m["pdf"] = self._pdf(m["pdf"], folders)
            d["more"] = m
            self.rows.append(d)
        if papers:
            ph, pb = papers
            pc = {k: _find(ph, *needles) for k, needles in self.PAPER_KEYS}
            if pc["journal"] == pc["impact_factor"]:
                pc["journal"] = None            # only a column for the journal's impact factor, none for its name
            if pc["paper_id"] is None and ph:       # the first column has no heading: is it the paper's ID all the same?
                ids = {d["paper_id"] for d in self.rows if d["paper_id"]}
                if sum(1 for r in pb if r and r[0].strip() in ids) > len(pb) / 3:
                    pc["paper_id"] = 0
            if pc["paper_id"] is not None:
                for r in pb:
                    d = {k: (r[i].strip() if i is not None and i < len(r) else "") for k, i in pc.items()}
                    if d["paper_id"]:
                        self.papers[d["paper_id"]] = d
        self.note = f"{len(self.rows):,} reported associations" + (f", {len(self.papers):,} papers" if self.papers else
                                                                    " (no Papers sheet found, so citations are not filled in)")

    def _pdf(self, text: str, folders: dict) -> str:
        """Where the PDF a cell names or links to is. "" when the cell names none."""
        name = unquote(text).strip() if "%" in text else text.strip()
        if not name.lower().endswith(".pdf") or re.match(r"^(https?|ftp):", name, re.I):
            return ""
        name = re.sub(r"^file:/{2,3}(?=[A-Za-z]:)", "", name, flags=re.I)
        if os.path.isabs(name):
            return name
        head, leaf = os.path.split(name.replace("\\", "/"))
        here = os.path.dirname(os.path.abspath(self.path))
        if head not in folders:
            stem = os.path.splitext(os.path.basename(self.path))[0]
            tries = [os.path.normpath(os.path.join(b, head, x)) for b in (here, os.path.dirname(here))
                     for x in ("", "PDFs", "Evidence Library PDFs", stem + " files")]
            folders[head] = tries
        return next((p for t in folders[head] for p in (os.path.join(t, leaf),) if os.path.isfile(p)),
                    os.path.join(folders[head][0], leaf))

    @staticmethod
    def conditions(rows) -> set[str]:
        return {d[k].strip().lower() for d in rows for k in ("a", "b") if d[k].strip()}

    def files(self, d: dict) -> list[Attachment]:
        """The pictures lying on the row and the paper's PDF, all as links: nothing is copied."""
        m, out = d["more"], []
        for k in m.get("pictures", ()):
            leaf = k.rsplit("/", 1)[-1]
            out.append(Attachment(name=f"Figure {d['paper_id']}".strip() + os.path.splitext(leaf)[1], mime=file_type(leaf),
                                  path=self.path, member=k, caption=m["figure_note"]))
        if m["pdf"]:
            out.append(Attachment(name=os.path.basename(m["pdf"]), mime="application/pdf", path=m["pdf"]))
        return out

    def give(self, d: dict) -> dict:
        """A row as plain data for file_sources: the study and its files."""
        return {**self.source(d).to_dict(), "files": [a.to_dict() for a in self.files(d)]}

    def source(self, d: dict) -> Source:
        p, m = self.papers.get(d["paper_id"], {}), d["more"]
        own = dict(m["own"])

        def fact(key, label):
            """A number as a plain number; what else the cell says is kept under the column's name."""
            t = m[key] or p.get(key, "")
            got = re.match(r"^\s*(\d[\d,]*(?:\.\d+)?)", t)
            if not got:
                if t and not re.match(r"(?i)pending|not (found|available)|n/?a$|none$", t.strip()):
                    own[label] = t
                return ""                       # "Pending" says only that there is no number yet
            if got.group(0).strip() != t.strip():
                own[label] = t
            return got.group(1)
        impact, cited = fact("impact_factor", "Journal impact factor, as noted"), fact("citations", "Citations, as noted")
        quote = m["quote"] or d["excerpt"]
        if m["quote"] and d["excerpt"] and d["excerpt"] != m["quote"]:
            own = {"Excerpt": d["excerpt"], **own}
        if m["figure_note"] and not m.get("pictures"):      # else it is the caption
            own["Figure or table"] = m["figure_note"]
        where = d["where"]
        if m["quote_where"] and m["quote_where"] != where:
            where = f"{where}; quote: {m['quote_where']}" if where else m["quote_where"]
        notes = []
        if d["relationship"]:
            notes.append(d["relationship"])
        if d["events"] or d["total"]:
            notes.append(f"Events {d['events']} of {d['total']}")
        if d["fit"]:
            notes.append(f"Fit verdict: {d['fit']}")
        if d["reviewer_status"]:
            notes.append(f"Reviewer status: {d['reviewer_status']}")
        if d["notes"]:
            notes.append(d["notes"])
        return Source(citation=p.get("citation", ""), paper_id=d["paper_id"], doi=p.get("doi", ""), pmid=p.get("pmid", ""),
                      url=d["link"] or p.get("link", ""), year=p.get("year", ""), study_type=p.get("study_type", ""),
                      measure=d["measure"], value=d["value"], ci_low=d["ci_low"], ci_high=d["ci_high"], p_value=d["p"],
                      adjustment=d["adjustment"], comparator=d["comparator"], population=d["population"], n=d["n"],
                      followup=d["followup"], location=where, quote=quote, long_quote=m["long_quote"], notes=". ".join(notes),
                      row_id=d["row_id"], impact_factor=impact, citations=cited, custom=own,
                      **{k: m[k] or p.get(k, "") for k in ("journal", "corrections", "correction_note")})


def build_draft(net, lib: Library, rows: list[dict], by_chapter: bool = True) -> dict:
    """Create a node per condition and a reference-only arrow per association, carrying the rows as sources.
    Existing nodes with the same name are reused. Returns counts."""
    by_name = {n.name.strip().lower(): n.id for n in net.nodes.values()}
    new_nodes, new_arcs, added = [], [], 0
    subs = {s.name: s.id for s in net.submodels.values()}

    def node_for(name, icd):
        key = name.strip().lower()
        if key in by_name:
            return by_name[key]
        sub = ""
        if by_chapter:
            ch = icd_chapter(icd)
            if ch:
                if ch not in subs:
                    subs[ch] = net.add_submodel(ch).id
                sub = subs[ch]
        n = net.add_node(unique_id(name, net.nodes), name.strip(), submodel=sub)
        n.icd10 = icd
        n.basis = "not known"           # its studies are there, its number is not chosen yet
        n.status = "draft"
        by_name[key] = n.id
        new_nodes.append(n.id)
        return n.id

    for d in rows:
        if not d["a"] and not d["b"]:
            continue
        if not d["a"] or not d["b"] or d["a"].strip().lower() == d["b"].strip().lower():
            nid = node_for(d["b"] or d["a"], d["b_icd"] or d["a_icd"])
            holder = net.nodes[nid]
        else:
            a, b = node_for(d["a"], d["a_icd"]), node_for(d["b"], d["b_icd"])
            if (a, b) not in net.arcs:
                net.add_arc(a, b, used=False)
                new_arcs.append((a, b))
            holder = net.arcs[(a, b)]
        added += file_sources(holder, [lib.give(d)])
    # positions: inside each section a spring layout of the new nodes; sections on a grid
    edges = [(a.parent, a.child) for a in net.arcs.values()]
    groups: dict[str, list[str]] = {}
    for nid in new_nodes:
        groups.setdefault(net.nodes[nid].submodel, []).append(nid)
    for sub, ids in groups.items():
        existing = [n for n in net.nodes.values() if n.submodel == sub and n.id not in ids]
        oy = (max((n.y for n in existing), default=0.0) + 160.0) if existing else 100.0
        pos = LY.spring_layout(ids, edges, origin=(120.0, oy))
        for nid, (x, y) in pos.items():
            net.nodes[nid].x, net.nodes[nid].y = x, y
    fresh = [s for s in net.submodels.values() if s.x == 0 and s.y == 0 and not s.parent]
    if fresh:
        top_nodes = [n for n in net.nodes.values() if not n.submodel]
        oy = (max((n.y for n in top_nodes), default=0.0) + 170.0) if top_nodes else 110.0
        cols = max(1, int(len(fresh) ** 0.5 + 0.999))
        for i, s in enumerate(sorted(fresh, key=lambda s: s.name)):
            s.x, s.y = 150.0 + (i % cols) * 260.0, oy + (i // cols) * 130.0
    net.touch_structure()
    return {"nodes": len(new_nodes), "arcs": len(new_arcs), "sources": added}


def link_pdfs(net, folder: str) -> int:
    """Link each source to its PDF in `folder` by Paper ID (files named "<Paper ID> - title.pdf")."""
    files = {}
    try:
        for name in os.listdir(folder):
            if name.lower().endswith(".pdf"):
                m = re.match(r"^([A-Za-z]*\d+)", name)
                if m:
                    files.setdefault(m.group(1).upper(), os.path.join(folder, name))
    except OSError:
        return 0
    n = 0
    holders = [net] + list(net.nodes.values()) + list(net.arcs.values()) + list(net.submodels.values())
    for h in holders:
        for s in h.sources:
            pid = (s.paper_id or "").strip().upper()
            if pid in files and not any(a.source == s.uid and a.is_pdf for a in h.attachments):
                h.attachments.append(Attachment(name=os.path.basename(files[pid]), mime="application/pdf",
                                                path=files[pid], source=s.uid, caption=f"PDF of {s.paper_id}"))
                n += 1
    return n


# ------------------------------------------------------------------ window

COLUMNS = [("Row", "row_id", 70), ("Condition A (given)", "a", 190), ("Condition B (outcome)", "b", 190), ("Measure", "measure", 84),
           ("Value", "value", 70), ("95% low", "ci_low", 78), ("95% high", "ci_high", 82), ("Paper", "paper_id", 70),
           ("Fit", "fit", 80), ("Population", "population", 220)]


EVERYTHING = Qt.ItemDataRole.UserRole + 1
BUILD_LIMIT = 1500
WEB_LIMIT = 400         # more conditions than this are no web anyone can read: the person chooses rows first


class _Model(QAbstractTableModel):
    def __init__(self, lib: Library):
        super().__init__()
        self.lib = lib

    def reset(self):
        self.beginResetModel()
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.lib.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section][0]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        d = self.lib.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return d[COLUMNS[index.column()][1]]
        if role == Qt.ItemDataRole.UserRole:
            return " ".join(d[k] for k in ("row_id", "a", "a_icd", "b", "b_icd", "measure", "paper_id")).lower()
        if role == EVERYTHING:
            return " ".join([v for k, v in d.items() if k != "more"] + [d["more"]["quote"], d["more"]["long_quote"], d["more"]["journal"],
                            *d["more"]["own"].values(), self.lib.papers.get(d["paper_id"], {}).get("citation", "")]).lower()
        if role == Qt.ItemDataRole.ToolTipRole:
            return d["excerpt"][:600] or None
        return None

    def flags(self, index):
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled

    def mimeTypes(self):
        return [SOURCE_MIME]

    def mimeData(self, indexes):
        rows = sorted({i.row() for i in indexes})
        md = QMimeData()
        md.setData(SOURCE_MIME, json.dumps([self.lib.give(self.lib.rows[r]) for r in rows]).encode("utf-8"))
        return md


class _Filter(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.words = []
        self.everywhere = False

    def set_text(self, text, everywhere=False):
        self.words, self.everywhere = text.lower().split(), everywhere
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        if not self.words:
            return True
        blob = self.sourceModel().data(self.sourceModel().index(row, 0),
                                       EVERYTHING if self.everywhere else Qt.ItemDataRole.UserRole)
        return all(w in blob for w in self.words)

    def mimeData(self, indexes):
        return self.sourceModel().mimeData([self.mapToSource(i) for i in indexes])


class EvidenceLibraryWindow(QDialog):
    """Stays open next to the main window so rows can be dragged onto nodes and arrows."""

    def __init__(self, main, parent=None, lib: Library | None = None):
        super().__init__(parent)
        self.main = main
        self.doc = main.doc
        self.lib = Library()
        self.setWindowTitle("Evidence Library")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.resize(1180, 680)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        self.path = QLineEdit()
        self.path.setReadOnly(True)
        self.path.setPlaceholderText("Your literature spreadsheet saved as .xlsx (File → Download in Google Sheets) or .csv")
        lay.addWidget(row(self.path, button("Open spreadsheet…", self.open, primary=True), HelpButton("evlib")))
        self.status = QLabel("One row per reported association: Condition A, Condition B, measure, value, interval, paper.")
        self.status.setProperty("role", "hint")
        lay.addWidget(self.status)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Type a condition, for example the one your web is about")
        self.filter.setClearButtonEnabled(True)
        self.count = QLabel()
        self.count.setProperty("role", "hint")
        self.everywhere = QCheckBox("Search quotes and notes too")
        lay.addWidget(row(self.filter, self.everywhere, self.count))
        self.model = _Model(self.lib)
        self.proxy = _Filter()
        self.proxy.setSourceModel(self.model)
        self._wait = QTimer(self)
        self._wait.setSingleShot(True)
        self._wait.setInterval(180)             # not a search per letter in a library of thousands of rows
        self._wait.timeout.connect(self._search)
        self.filter.textChanged.connect(lambda _t: self._wait.start())
        self.everywhere.toggled.connect(lambda _on: self._search())
        split = QSplitter(Qt.Orientation.Vertical)
        self.view = QTableView()
        self.view.setModel(self.proxy)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setDragEnabled(True)
        self.view.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.view.setSortingEnabled(True)
        self.view.setAlternatingRowColors(True)
        self.view.setShowGrid(False)
        self.view.verticalHeader().hide()
        self.view.verticalHeader().setDefaultSectionSize(25)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.view.horizontalHeader().setHighlightSections(False)
        for i, (_, _, w) in enumerate(COLUMNS):
            self.view.setColumnWidth(i, w)
        self.view.selectionModel().selectionChanged.connect(lambda *_: self._detail())
        split.addWidget(self.view)
        self.detail = QTextBrowser()
        self.detail.setOpenExternalLinks(True)
        split.addWidget(self.detail)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        lay.addWidget(split, 1)
        lay.addWidget(hint("Drag rows onto a node or an arrow on the canvas to attach them as sources. Reported values are stored "
                           "exactly as written in the sheet."))
        lay.addWidget(row(button("Attach to the selected node or arrow", self.attach),
                          button("Build a web from the rows shown…", self.build),
                          button("Link PDF folder…", self.pdfs, tip="Link each source to its PDF by Paper ID"),
                          None, button("Close", self.close)))
        st = settings()
        last = places.find(str(st.value("evlib_path", "") or ""), wide=True)
        if lib is not None:
            self.use(lib)
        elif last:
            self.load(last)

    def open(self):
        st = settings()
        path, _ = QFileDialog.getOpenFileName(self, "Open the literature spreadsheet", start_folder("evlib_dir"),
                                              "Spreadsheets (*.xlsx *.csv *.tsv);;All files (*)")
        if path:
            st.setValue("evlib_dir", os.path.dirname(path))
            self.load(path)

    def load(self, path):
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.lib.load(path)
        except Exception as e:      # noqa: BLE001
            self.status.setText(f"Could not read this file: {e}")
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.use(self.lib)

    def use(self, lib: Library):
        """Show a library that has been read."""
        self.lib = self.model.lib = lib
        settings().setValue("evlib_path", lib.path)
        self.path.setText(lib.path)
        self.model.reset()
        much = len(lib.conditions(lib.rows)) > WEB_LIMIT
        self.status.setText(lib.note + ". " + ("That is too much for one web. Type a condition below, then build a web from the rows "
                                               "that are left, or drag single rows onto a node or an arrow." if much else ""))
        self._search()
        self.filter.setFocus()

    def _search(self):
        self._wait.stop()
        self.proxy.set_text(self.filter.text(), self.everywhere.isChecked())
        self._count()

    def _count(self):
        self.count.setText(f"{self.proxy.rowCount():,} of {len(self.lib.rows):,} shown")

    def selected_rows(self):
        idx = sorted({self.proxy.mapToSource(i).row() for i in self.view.selectionModel().selectedRows()})
        return [self.lib.rows[i] for i in idx]

    def shown_rows(self):
        return [self.lib.rows[self.proxy.mapToSource(self.proxy.index(r, 0)).row()] for r in range(self.proxy.rowCount())]

    def _detail(self):
        rows = self.selected_rows()
        if not rows:
            self.detail.clear()
            return
        d = rows[0]
        p = self.lib.papers.get(d["paper_id"], {})
        e = html.escape
        ci = f" (95% interval {e(d['ci_low'])} to {e(d['ci_high'])})" if d["ci_low"] or d["ci_high"] else ""
        parts = [f"<b>{e(d['a'])}</b> → <b>{e(d['b'])}</b>",
                 f"{e(d['measure'])} <b>{e(d['value'])}</b>{ci}" + (f", p {e(d['p'])}" if d["p"] else ""),
                 e(d["relationship"])]
        meta = [x for x in (d["population"], f"N {d['n']}" if d["n"] else "", d["followup"], f"vs {d['comparator']}" if d["comparator"] else "",
                            f"adjusted: {d['adjustment']}" if d["adjustment"] else "", d["where"]) if x]
        if meta:
            parts.append("<span style='color:%s'>%s</span>" % (T.TEXT_2, e(" · ".join(meta))))
        if d["excerpt"]:
            parts.append("<i>“%s”</i>" % e(d["excerpt"]))
        if p.get("citation"):
            parts.append(e(p["citation"]))
        link_ = d["link"] or p.get("link", "")
        if link_:
            parts.append(f"<a href='{e(link_)}'>{e(link_)}</a>")
        if len(rows) > 1:
            parts.append(f"<span style='color:{T.TEXT_3}'>{len(rows)} rows selected</span>")
        self.detail.setHtml("<br>".join(x for x in parts if x))

    def attach(self):
        rows = self.selected_rows()
        if not rows:
            self.status.setText("Select one or more rows first.")
            return
        nodes, arcs, subs, _ = self.main.scene.selected()
        net = self.doc.net
        holders = [net.nodes[i] for i in nodes] + [net.arcs[k] for k in arcs] + [net.submodels[s] for s in subs]
        if len(holders) != 1:
            self.status.setText("Select exactly one node or arrow in the main window, then click Attach again.")
            return
        h = holders[0]
        added = file_sources(h, [self.lib.give(d) for d in rows])
        if not added:
            self.status.setText("Already there: nothing was attached.")
            return
        self.doc.commit("Attach sources", "info")
        self.status.setText(f"Attached {added} row{'s' if added != 1 else ''} as sources.")

    def build(self):
        self._search()                          # what was just typed counts
        rows = self.shown_rows()
        if not rows:
            self.status.setText("Open a spreadsheet first.")
            return
        conds = self.lib.conditions(rows)
        if len(conds) > BUILD_LIMIT:
            info(self, "Too many conditions for one web", f"The {len(rows):,} rows shown mention {len(conds):,} conditions.",
                 "Type a condition, or several words, in the box above the table until fewer rows are shown, then build again.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Build a draft web")
        lay = QVBoxLayout(dlg)
        lay.addWidget(reading(f"The {len(rows):,} rows shown mention {len(conds):,} conditions. A node is created for each condition "
                              "not already in the network, and a reference-only arrow for each A → B pair, carrying its rows as sources."))
        chapters = QCheckBox("Sort new nodes into sections by ICD-10 chapter")
        chapters.setChecked(len(conds) > 25)
        lay.addWidget(chapters)
        lay.addWidget(hint("Reference-only arrows change no result. Later, decide for each node how it should be defined and switch on "
                           "the arrows you want the calculation to use. This step can be undone with Ctrl+Z."))
        lay.addWidget(row(None, button("Cancel", dlg.reject), button("Build", dlg.accept, primary=True)))
        if run_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            res = build_draft(self.doc.net, self.lib, rows, chapters.isChecked())
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.doc.commit("Build draft web from the Evidence Library", "structure")
        self.status.setText(f"Added {res['nodes']:,} nodes, {res['arcs']:,} reference-only arrows and {res['sources']:,} sources.")
        self.main.after_bulk_change()
        self.hide()
        self.main.say(f"Added {res['nodes']:,} nodes, {res['arcs']:,} arrows for reference and {res['sources']:,} studies. "
                      "Click an arrow to see its studies. Data > Evidence Library brings the table back.")

    def pdfs(self):
        st = settings()
        folder = QFileDialog.getExistingDirectory(self, "Folder with the PDFs (named “<Paper ID> - title.pdf”)", start_folder("pdf_dir"))
        if not folder:
            return
        st.setValue("pdf_dir", folder)
        n = link_pdfs(self.doc.net, folder)
        if n:
            self.doc.commit("Link PDFs", "info")
        self.status.setText(f"Linked {n:,} PDF{'s' if n != 1 else ''} to sources by Paper ID." if n else
                            "No new PDFs matched. Files must start with the Paper ID, and sources must have a Paper ID.")
