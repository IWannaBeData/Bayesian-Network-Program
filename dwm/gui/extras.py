"""Smaller tools of the main window: adding an imperfect test of a node, and the printable report."""
from __future__ import annotations

import html
import os

import numpy as np
from PySide6.QtCore import QMarginsF, QSizeF, QUrl
from PySide6.QtGui import QImage, QPageLayout, QPageSize, QTextDocument
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QLabel, QLineEdit, QTextBrowser,
                               QVBoxLayout)

from ..core import definitions as D
from ..core import measures as M
from ..core.ranking import correction_state, ranked
from ..core.model import CHANCE, DECISION, DEF_EFFECTS, DEF_EXPR, DEF_NOISY, DEF_TABLE, UTILITY, Source
from . import theme as T
from .charts import pct
from .document import settings
from .widgets import HelpButton, NumberEdit, button, fmt, hint, reading, row, run_dialog


# ------------------------------------------------------------------ a test of a node (measurement error)

def add_test_dialog(doc, nid: str, parent=None) -> str | None:
    """Ask for sensitivity and specificity and add a child node that stands for an imperfect measurement
    of `nid`. Returns the new node's id, or None when cancelled."""
    net = doc.net
    n = net.nodes[nid]
    on = n.states[0]
    dlg = QDialog(parent)
    dlg.setWindowTitle(f"Add a test of {n.name}")
    dlg.setMinimumWidth(520)
    lay = QVBoxLayout(dlg)
    lay.setSpacing(8)
    lay.addWidget(row(QLabel(f"A test, sensor, inspection or record that reports on “{n.name}” but is sometimes wrong."),
                      HelpButton("testnode"), None))
    lay.addWidget(hint("This adds a new node under it with the states positive and negative. Enter the finding on the "
                       "test node; the program then works out how likely the real thing is. "
                       f"“Present” here means {n.name} = {on.label or on.name}."))
    form = QFormLayout()
    name = QLineEdit(f"{n.name} test")
    name.selectAll()
    se = NumberEdit(True, "0.90", 90)
    sp = NumberEdit(True, "0.95", 90)
    se.set_value(0.90, 4)
    sp.set_value(0.95, 4)
    se.setToolTip("Of the cases where it is present, the share the test finds (true positives). 0.90 or 90%.")
    sp.setToolTip("Of the cases where it is absent, the share the test clears (true negatives). 0.95 or 95%.")
    form.addRow("Name of the test", name)
    form.addRow("Sensitivity", se)
    form.addRow("Specificity", sp)
    lay.addLayout(form)
    out = reading("")
    lay.addWidget(out)

    def values():
        for e in (se, sp):
            e._commit()
        a, b = se.value(), sp.value()
        if a is None or b is None or not (0 <= a <= 1) or not (0 <= b <= 1):
            return None
        return a, b

    def show(*_a):
        v = values()
        if v is None:
            out.setText("Enter both numbers as a probability (0.90) or a percentage (90%).")
            return
        a, b = v
        marg = doc.marginal(nid)
        prev = float(marg[0]) if marg is not None and not np.isnan(marg[0]) else None
        text = (f"The test will be positive in {pct(a, 1)} of the cases where it is present and in {pct(1 - b, 1)} of the "
                "cases where it is absent.")
        if prev is not None and 0 < prev < 1:
            ppv = a * prev / (a * prev + (1 - b) * (1 - prev)) if (a * prev + (1 - b) * (1 - prev)) > 0 else float("nan")
            npv = b * (1 - prev) / (b * (1 - prev) + (1 - a) * prev) if (b * (1 - prev) + (1 - a) * prev) > 0 else float("nan")
            text += (f" With {n.name} at {pct(prev, 1)} now, a positive result would put it at {pct(ppv, 1)} and a "
                     f"negative result at {pct(1 - npv, 1)}.")
        out.setText(text)

    se.committed.connect(show)
    sp.committed.connect(show)
    show()
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    bb.button(QDialogButtonBox.StandardButton.Ok).setText("Add the test")
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    lay.addWidget(bb)
    if run_dialog(dlg) != QDialog.DialogCode.Accepted:
        return None
    v = values()
    if v is None:
        doc.message.emit("The test was not added: sensitivity and specificity must be between 0 and 1.")
        return None
    return add_test_node(doc, nid, name.text().strip() or f"{n.name} test", v[0], v[1])


def add_test_node(doc, nid: str, name: str, sensitivity: float, specificity: float) -> str:
    """Add the child node. The first state of `nid` counts as having the condition; every other state as not."""
    net = doc.net
    n = net.nodes[nid]
    t = net.add_node(None, name, CHANCE, ("positive", "negative"))
    t.submodel = n.submodel
    # the first free spot in the row under the node: straight below, then alternately right and left
    others = [(m.x, m.y) for m in net.nodes.values() if m.submodel == n.submodel and m.id != t.id]
    others += [(s.x, s.y) for s in net.submodels.values() if s.parent == n.submodel]
    y = n.y + 170.0
    for k in range(60):
        x = n.x + ((k + 1) // 2) * 215.0 * (1 if k % 2 else -1)
        if all(abs(x - ox) >= 200.0 or abs(y - oy) >= 120.0 for ox, oy in others):
            break
    t.x, t.y = x, y
    net.add_arc(nid, t.id)
    pair = M.test_table(sensitivity, specificity)
    net.set_table(t.id, [pair[0]] + [pair[1]] * (n.n - 1))
    t.description = (f"An imperfect measurement of {n.name}. Sensitivity {fmt(sensitivity, 4)}, "
                     f"specificity {fmt(specificity, 4)}.")
    t.sources.append(Source(citation="", measure="Sensitivity", value=fmt(sensitivity, 4), used=True,
                            notes="Entered when the test node was added. Replace with the paper it comes from."))
    t.sources.append(Source(citation="", measure="Specificity", value=fmt(specificity, 4), used=True,
                            notes="Entered when the test node was added. Replace with the paper it comes from."))
    doc.commit("Add a test")
    return t.id


# ------------------------------------------------------------------ printable report

KIND_NAMES = {CHANCE: "Chance node", DECISION: "Decision", UTILITY: "Utility (value)"}
DEF_NAMES = {DEF_TABLE: "Probability table", DEF_NOISY: "Independent causes (noisy-OR)",
             DEF_EFFECTS: "Risk factors (baseline with odds ratios or relative risks)", DEF_EXPR: "Formula"}
MAX_TABLE_ROWS = 48
CSS = """
body { font-family: 'Segoe UI', 'Inter', 'Noto Sans', Arial, sans-serif; font-size: 10pt; color: #1F2733; }
h1 { font-size: 17pt; font-weight: 600; margin-bottom: 2px; }
h2 { font-size: 13pt; font-weight: 600; margin-top: 18px; margin-bottom: 2px; color: #14284B; }
h3 { font-size: 10pt; font-weight: 600; margin-top: 10px; margin-bottom: 3px; color: #46505F; }
p { margin-top: 3px; margin-bottom: 3px; }
.meta { color: #5E6979; font-size: 9pt; }
.quote { color: #36404E; font-style: italic; }
td, th { padding: 3px 7px; font-size: 9pt; }
th { background-color: #EEF1F5; font-weight: 600; text-align: left; }
"""


def _e(text) -> str:
    return html.escape(str(text or "")).replace("\n", "<br>")


def _source_html(s: Source) -> str:
    head = _e(s.citation or s.label())
    bits = []
    if s.short():
        bits.append(_e(s.short()))
    for label, v in (("p", s.p_value), ("", s.adjustment), ("mediated for", s.mediated), ("not mediated for", s.not_mediated), ("compared with", s.comparator), ("population:", s.population),
                     ("N", s.n), ("follow-up:", s.followup), ("article type:", s.study_type), ("found in", s.location), ("journal:", s.journal),
                     ("published", s.year), ("journal impact factor", s.impact_factor), ("citations:", s.citations)):
        if v:
            bits.append((f"{label} " if label else "") + _e(v))
    ids = []
    if s.paper_id:
        ids.append("Paper ID " + _e(s.paper_id))
    if s.doi:
        ids.append("doi:" + _e(s.doi))
    if s.pmid:
        ids.append("PMID " + _e(s.pmid))
    if s.url and not s.doi:
        ids.append(_e(s.url))
    state = correction_state(s.corrections)
    out = f"<p><b>{head}</b>"
    if state not in ("", "None found"):
        out = (f"<p><b style='color: #C0392B'>{'RETRACTED' if state == 'Retracted' else state}</b>"
               f"{' (' + _e(s.correction_note) + ')' if s.correction_note else ''}<br><b>{head}</b>")
    if bits:
        out += "<br>" + " &nbsp;·&nbsp; ".join(bits)
    if ids:
        out += f"<br><span class='meta'>{' &nbsp;·&nbsp; '.join(ids)}</span>"
    out += f"<br><span class='meta'>{'Numbers in the model were worked out from this source.' if s.used else 'Kept for reference; the math does not use it.'}</span>"
    if s.quote:
        out += f"<br><span class='quote'>“{_e(s.quote)}”</span>"
    if s.long_quote:
        out += f"<br><span class='meta'>Longer quote:</span> <span class='quote'>“{_e(s.long_quote)}”</span>"
    if s.notes:
        out += f"<br>{_e(s.notes)}"
    if s.custom:
        out += "<br>" + " &nbsp;·&nbsp; ".join(f"{_e(k)}: {_e(v)}" for k, v in s.custom.items() if v)
    return out + "</p>"


def _table_html(net, n) -> str:
    """The numbers the calculation uses for this node, one row per combination of its parents."""
    parents = [net.nodes[p] for p in n.parents if p in net.nodes]
    cards = tuple(p.n for p in parents)
    rows = int(np.prod(cards)) if cards else 1
    if n.kind == DECISION:
        return ""
    try:
        full = np.asarray(D.full_cpt(net, n), dtype=float)
    except Exception:       # noqa: BLE001
        return "<p class='meta'>The table could not be worked out (see “Things to check” in the program).</p>"
    lo = n.table_lo if n.def_type == DEF_TABLE and n.table_lo is not None else None
    hi = n.table_hi if lo is not None else None
    states = [s.label or s.name for s in n.states] if n.kind == CHANCE else ["Value"]
    out = ["<table border='1' cellspacing='0' cellpadding='3' style='border-color:#C9CFD8;border-collapse:collapse'><tr>"]
    out += [f"<th>{_e(p.name)}</th>" for p in parents]
    out += [f"<th>{_e(s)}</th>" for s in states] + ["</tr>"]
    for k in range(min(rows, MAX_TABLE_ROWS)):
        cfg = tuple(int(x) for x in np.unravel_index(k, cards)) if cards else ()
        out.append("<tr>")
        out += [f"<td>{_e(p.states[i].label or p.states[i].name)}</td>" for p, i in zip(parents, cfg)]
        if n.kind == CHANCE:
            for j in range(n.n):
                v = float(full[cfg + (j,)])
                cell = pct(v, 2)
                if lo is not None:
                    a, b = lo[cfg + (j,)], hi[cfg + (j,)]
                    if not (np.isnan(a) or np.isnan(b)):
                        cell += f" <span class='meta'>({pct(float(a), 2)} to {pct(float(b), 2)})</span>"
                out.append(f"<td align='right'>{cell}</td>")
        else:
            out.append(f"<td align='right'>{fmt(float(full[cfg]), 6)}</td>")
        out.append("</tr>")
    out.append("</table>")
    if rows > MAX_TABLE_ROWS:
        out.append(f"<p class='meta'>The first {MAX_TABLE_ROWS} of {rows:,} rows are shown. "
                   "File › Export › Spreadsheets writes the whole table.</p>")
    return "".join(out)


def report_document(doc, ids, title: str | None = None) -> QTextDocument:
    """A QTextDocument with one section per node in `ids`: what it is, its numbers now, where the numbers
    come from, and its figures."""
    net = doc.net
    from .infotabs import attachment_bytes
    td = QTextDocument()
    td.setDefaultStyleSheet(CSS)
    ids = [i for i in ids if i in net.nodes]
    out = [f"<h1>{_e(title or net.name or 'Network')}</h1>"]
    ev = [f"{_e(net.nodes[k].name)} = {_e(v.get('state', 'uncertain evidence'))}"
          + (" (set by intervention)" if v.get("kind") == "do" else "")
          for k, v in net.evidence.items() if k in net.nodes]
    out.append(f"<p class='meta'>{len(ids)} node{'s' if len(ids) != 1 else ''} of {len(net.nodes):,}. "
               + ("Probabilities are shown with these findings entered: " + "; ".join(ev) + "."
                  if ev else "No findings are entered, so probabilities are the starting values.") + "</p>")
    for nid in ids:
        n = net.nodes[nid]
        out.append(f"<h2>{_e(n.name)}</h2>")
        meta = [KIND_NAMES.get(n.kind, n.kind), "identifier " + _e(n.id)]
        if n.submodel and n.submodel in net.submodels:
            meta.append("in " + " › ".join(_e(net.submodels[s].name) for s in net.submodel_path(n.submodel)))
        if getattr(n, "icd10", ""):
            meta.append("Code " + _e(n.icd10))
        if n.status:
            meta.append("status: " + _e(n.status))
        if n.grade:
            meta.append("evidence: " + _e(n.grade))
        if n.tags:
            meta.append("tags: " + ", ".join(_e(t) for t in n.tags))
        out.append(f"<p class='meta'>{' &nbsp;·&nbsp; '.join(meta)}</p>")
        if n.description:
            out.append(f"<p>{_e(n.description)}</p>")
        # numbers now
        marg = doc.marginal(nid)
        if n.kind == CHANCE and marg is not None and not np.isnan(marg[0]):
            base = doc.baseline(nid)
            out.append("<h3>Probability now</h3><table border='1' cellspacing='0' cellpadding='3' "
                       "style='border-color:#C9CFD8;border-collapse:collapse'><tr><th>State</th><th>Probability</th>"
                       + ("<th>Before the findings</th>" if base is not None else "") + "</tr>")
            for j, s in enumerate(n.states):
                out.append(f"<tr><td>{_e(s.label or s.name)}</td><td align='right'>{pct(float(marg[j]), 2)}</td>"
                           + (f"<td align='right'>{pct(float(base[j]), 2)}</td>" if base is not None else "") + "</tr>")
            out.append("</table>")
        elif n.kind == CHANCE and doc.standing(nid) == "unknown":
            out.append("<p><b>Not known yet:</b> a number it needs is missing.</p>")
        # definition
        if n.kind != DECISION:
            parents = [net.nodes[p].name for p in n.parents if p in net.nodes]
            how = DEF_NAMES.get(n.def_type, n.def_type) if n.kind == CHANCE else "Value table"
            out.append(f"<h3>Definition: {_e(how)}</h3>")
            out.append("<p class='meta'>" + ("Depends on: " + ", ".join(_e(p) for p in parents) + "."
                                             if parents else "No parents: these are its starting probabilities.") + "</p>")
            if n.def_type == DEF_EXPR and n.expression:
                out.append(f"<p><code>{_e(n.expression)}</code></p>")
            out.append(_table_html(net, n))
        else:
            out.append("<h3>Options</h3><p>" + ", ".join(_e(s.label or s.name) for s in n.states) + "</p>")
        # sources
        if n.sources:
            out.append("<h3>Sources</h3>" + "".join(_source_html(s) for s in ranked(n.sources, net)))
        arcs = [net.arcs[k] for k in net.arcs if k[1] == nid and net.arcs[k].sources]
        for a in arcs:
            kind = "" if a.used else " (reference only)"
            out.append(f"<h3>Sources on the arrow from {_e(net.nodes[a.parent].name)}{kind}</h3>"
                       + "".join(_source_html(s) for s in ranked(a.sources, net)))
        if not n.sources and not arcs:
            out.append("<p class='meta'>No source is recorded for this node or the arrows into it.</p>")
        if n.notes:
            out.append(f"<h3>Notes</h3><p>{_e(n.notes)}</p>")
        if n.custom:
            out.append("<h3>Other fields</h3><p>" + "<br>".join(f"<b>{_e(k)}:</b> {_e(v)}" for k, v in n.custom.items()) + "</p>")
        # figures and files
        shown = []
        for holder in [n] + arcs:
            for att in holder.attachments:
                data = attachment_bytes(net, att, doc.path) if att.is_image else None
                img = QImage.fromData(data) if data else QImage()
                if not img.isNull():
                    key = att.blob or att.uid
                    url = QUrl("blob:" + key)
                    td.addResource(QTextDocument.ResourceType.ImageResource, url, img)
                    w = min(520, img.width())
                    cap = f"<br><span class='meta'>{_e(att.caption or att.name)}</span>" if (att.caption or att.name) else ""
                    shown.append(f"<p><img src='blob:{key}' width='{w}'>{cap}</p>")
                else:
                    where = att.path or "stored in the network file"
                    shown.append(f"<p class='meta'>File: {_e(att.name)} ({_e(where)})"
                                 + (f" – {_e(att.caption)}" if att.caption else "") + "</p>")
        if shown:
            out.append("<h3>Figures and files</h3>" + "".join(shown))
    td.setHtml("<body>" + "".join(out) + "</body>")
    return td


class ReportDialog(QDialog):
    """Shows the report and saves it as a PDF, prints it, or copies it."""

    def __init__(self, doc, ids, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.ids = list(ids)
        net = doc.net
        self.title = net.nodes[self.ids[0]].name if len(self.ids) == 1 else (net.name or "Network")
        self.setWindowTitle("Report")
        self.resize(820, 780)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        what = "this node" if len(self.ids) == 1 else f"these {len(self.ids)} nodes"
        lay.addWidget(row(QLabel(f"Everything recorded about {what}, laid out for printing."), HelpButton("report"), None))
        self.view = QTextBrowser()
        self.view.setOpenExternalLinks(False)
        self.view.setFrameShape(QTextBrowser.Shape.NoFrame)
        self.view.setStyleSheet(f"QTextBrowser {{ background: #FFFFFF; border: 1px solid {T.BORDER}; padding: 14px; }}")
        self.td = report_document(doc, self.ids, self.title if len(self.ids) > 1 else None)
        self.view.setDocument(self.td)
        lay.addWidget(self.view, 1)
        lay.addWidget(row(button("Save as PDF…", self.save_pdf, primary=True), button("Print…", self.print_),
                          button("Copy the text", self.copy), None, button("Close", self.accept)))

    def _printer_doc(self):
        d = self.td.clone(self)
        return d

    def save_pdf(self):
        st = settings()
        start = os.path.join(st.value("export_dir", "") or os.path.expanduser("~"),
                             "".join(c if c.isalnum() or c in " -_" else "_" for c in self.title).strip() + " report.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Save the report", start, "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        write_pdf(self._printer_doc(), path)
        st.setValue("export_dir", os.path.dirname(path))
        self.doc.message.emit(f"Report saved to {path}")

    def print_(self):
        printer, dlg = self._printer_and_dialog()
        if run_dialog(dlg) == QDialog.DialogCode.Accepted:
            self._printer_doc().print_(printer)

    def _printer_and_dialog(self):
        """The computer's printer and its print dialog (the tests put a PDF file and a plain dialog in their place)."""
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        return printer, QPrintDialog(printer, self)

    def copy(self):
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(self.td.toPlainText())
        self.doc.message.emit("The report text is on the clipboard.")


def write_pdf(td: QTextDocument, path: str) -> None:
    from PySide6.QtGui import QPdfWriter
    w = QPdfWriter(path)
    w.setResolution(96)
    w.setPageSize(QPageSize(QPageSize.PageSizeId.Letter))
    w.setPageMargins(QMarginsF(16, 16, 16, 16), QPageLayout.Unit.Millimeter)
    w.setTitle(td.metaInformation(QTextDocument.MetaInformation.DocumentTitle) or "Report")
    td.setPageSize(QSizeF(w.width(), w.height()))
    td.print_(w)
