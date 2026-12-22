"""Evidence Library: load a literature spreadsheet (one row per reported association) and use its rows
as sources, or build a draft web of reference-only arrows from it. Reported values are stored as written."""
from __future__ import annotations

import html
import json
import os
import re

from PySide6.QtCore import QAbstractTableModel, QMimeData, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QFileDialog, QLabel, QLineEdit, QSplitter,
                               QTableView, QTextBrowser, QVBoxLayout)

from ..core import layout as LY
from ..core.model import Attachment, ModelError, Source, unique_id
from ..io import tabular
from . import theme as T
from .document import settings
from .infotabs import SOURCE_MIME
from .widgets import HelpButton, button, hint, reading, row, run_dialog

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

    def __init__(self):
        self.path = ""
        self.rows: list[dict] = []
        self.papers: dict[str, dict] = {}
        self.note = ""

    def load(self, path: str):
        self.path = path
        self.rows, self.papers = [], {}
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
            assoc = tabular.read_table(path, a_name)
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
        for r in body:
            d = {k: (r[i].strip() if i is not None and i < len(r) else "") for k, i in cols.items()}
            if d["a"] or d["b"]:
                self.rows.append(d)
        if papers:
            ph, pb = papers
            pc = {k: _find(ph, *needles) for k, needles in self.PAPER_KEYS}
            if pc["journal"] == pc["impact_factor"]:
                pc["journal"] = None            # only a column for the journal's impact factor, none for its name
            if pc["paper_id"] is not None:
                for r in pb:
                    d = {k: (r[i].strip() if i is not None and i < len(r) else "") for k, i in pc.items()}
                    if d["paper_id"]:
                        self.papers[d["paper_id"]] = d
        self.note = f"{len(self.rows):,} reported associations" + (f", {len(self.papers):,} papers" if self.papers else
                                                                    " (no Papers sheet found, so citations are not filled in)")

    def source(self, d: dict) -> Source:
        p = self.papers.get(d["paper_id"], {})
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
                      followup=d["followup"], location=d["where"], quote=d["excerpt"], notes=". ".join(notes),
                      row_id=d["row_id"], **{k: p.get(k, "") for k in ("journal", "impact_factor", "citations", "corrections",
                                                                       "correction_note")})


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
        n.status = "draft"
        by_name[key] = n.id
        new_nodes.append(n.id)
        return n.id

    for d in rows:
        if not d["a"] and not d["b"]:
            continue
        src = lib.source(d)
        if not d["a"] or not d["b"] or d["a"].strip().lower() == d["b"].strip().lower():
            nid = node_for(d["b"] or d["a"], d["b_icd"] or d["a_icd"])
            holder = net.nodes[nid]
        else:
            a, b = node_for(d["a"], d["a_icd"]), node_for(d["b"], d["b_icd"])
            if (a, b) not in net.arcs:
                net.add_arc(a, b, used=False)
                new_arcs.append((a, b))
            holder = net.arcs[(a, b)]
        if src.row_id and any(s.row_id == src.row_id for s in holder.sources):
            continue
        holder.sources.append(src)
        added += 1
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
            if pid in files and not any(a.source == s.uid and a.path for a in h.attachments):
                h.attachments.append(Attachment(name=os.path.basename(files[pid]), mime="application/pdf",
                                                path=files[pid], source=s.uid, caption=f"PDF of {s.paper_id}"))
                n += 1
    return n


# ------------------------------------------------------------------ window

COLUMNS = [("Row", "row_id", 70), ("Condition A (given)", "a", 190), ("Condition B (outcome)", "b", 190), ("Measure", "measure", 84),
           ("Value", "value", 70), ("95% low", "ci_low", 78), ("95% high", "ci_high", 82), ("Paper", "paper_id", 70),
           ("Fit", "fit", 80), ("Population", "population", 220)]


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
            return " ".join(d.values()).lower()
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
        md.setData(SOURCE_MIME, json.dumps([self.lib.source(self.lib.rows[r]).to_dict() for r in rows]).encode("utf-8"))
        return md


class _Filter(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.words = []

    def set_text(self, text):
        self.words = text.lower().split()
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        if not self.words:
            return True
        blob = self.sourceModel().data(self.sourceModel().index(row, 0), Qt.ItemDataRole.UserRole)
        return all(w in blob for w in self.words)

    def mimeData(self, indexes):
        return self.sourceModel().mimeData([self.mapToSource(i) for i in indexes])


class EvidenceLibraryWindow(QDialog):
    """Stays open next to the main window so rows can be dragged onto nodes and arrows."""

    def __init__(self, main, parent=None):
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
        self.filter.setPlaceholderText("Filter: a condition, a measure, a paper ID, any words")
        self.filter.setClearButtonEnabled(True)
        self.count = QLabel()
        self.count.setProperty("role", "hint")
        lay.addWidget(row(self.filter, self.count))
        self.model = _Model(self.lib)
        self.proxy = _Filter()
        self.proxy.setSourceModel(self.model)
        self.filter.textChanged.connect(lambda t: (self.proxy.set_text(t), self._count()))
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
                          button("Build a draft web from the rows shown…", self.build),
                          button("Link PDF folder…", self.pdfs, tip="Link each source to its PDF by Paper ID"),
                          None, button("Close", self.close)))
        st = settings()
        last = st.value("evlib_path", "")
        if last and os.path.exists(last):
            self.load(last)

    def open(self):
        st = settings()
        path, _ = QFileDialog.getOpenFileName(self, "Open the literature spreadsheet", st.value("evlib_dir", ""),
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
        settings().setValue("evlib_path", path)
        self.path.setText(path)
        self.model.reset()
        self.status.setText(self.lib.note + ".")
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
        for d in rows:
            s = self.lib.source(d)
            if not (s.row_id and any(x.row_id == s.row_id for x in h.sources)):
                h.sources.append(s)
        self.doc.commit("Attach sources", "info")
        self.status.setText(f"Attached {len(rows)} row{'s' if len(rows) != 1 else ''} as sources.")

    def build(self):
        rows = self.shown_rows()
        if not rows:
            self.status.setText("Open a spreadsheet first.")
            return
        conds = {d["a"].lower() for d in rows if d["a"]} | {d["b"].lower() for d in rows if d["b"]}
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

    def pdfs(self):
        st = settings()
        folder = QFileDialog.getExistingDirectory(self, "Folder with the PDFs (named “<Paper ID> - title.pdf”)", st.value("pdf_dir", ""))
        if not folder:
            return
        st.setValue("pdf_dir", folder)
        n = link_pdfs(self.doc.net, folder)
        if n:
            self.doc.commit("Link PDFs", "info")
        self.status.setText(f"Linked {n:,} PDF{'s' if n != 1 else ''} to sources by Paper ID." if n else
                            "No new PDFs matched. Files must start with the Paper ID, and sources must have a Paper ID.")
