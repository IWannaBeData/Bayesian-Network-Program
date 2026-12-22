"""Embedded information: sources, figures and files, notes and custom fields.

These tabs work on anything that carries information (a node, an arrow, a submodel, the network).
They never hold on to the object itself, only to a function that finds it again, because undo
replaces every object in the network."""
from __future__ import annotations

import json
import os
import time
import re
import tempfile
import zipfile

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QGuiApplication, QIcon, QImage, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QCompleter, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListView,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QRadioButton, QScrollArea, QSizePolicy,
                               QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from ..core import medical as MD
from ..core import ranking as RK
from ..core.model import EVIDENCE_TYPES, MEASURES, SETTINGS, STATUSES, Arc, Attachment, ModelError, Source, file_type, new_uid
from ..core import flow as F
from ..core import onepaper as P
from ..io.tabular import xlsx_member
from . import theme as T
from .arrownumbers import use_study
from .knowledge import impact_words, papers_text
from .rankdialog import RankDialog, summary
from .studyview import StudyView, open_label
from .widgets import (Card, ElidedLabel, FlowLayout, Fold, HelpButton, TagBar, ask_text, button, clear_layout, heading, hint,
                      info, link, natural_key, row, run_dialog, tool, warn)

SOURCE_MIME = "application/x-dwm-source"
GRADES = ["", "High", "Moderate", "Low", "Very low"]
EMBED_LIMIT = 25 * 1024 * 1024


MEASURE_NAMES = {"OR": "OR: odds ratio", "RR": "RR: relative risk (risk ratio)", "HR": "HR: hazard ratio",
                 "LR+": "LR+: positive likelihood ratio", "LR-": "LR-: negative likelihood ratio",
                 "PPV": "PPV: positive predictive value", "NPV": "NPV: negative predictive value"}


def _measure_code(combo) -> str:
    """The stored name of the measure: the short form for a listed one, the typed text otherwise."""
    text = combo.currentText().strip()
    i = combo.currentIndex()
    if i >= 0 and text == combo.itemText(i).strip():
        return str(combo.itemData(i) or "")
    for k, v in MEASURE_NAMES.items():          # typed out in full by hand
        if text == v:
            return k
    return text


class TextBox(QPlainTextEdit):
    """A multi-line field that reports its text when you leave it."""
    committed = Signal(str)

    def __init__(self, text: str = "", height: int = 70, placeholder: str = ""):
        super().__init__()
        self.setPlainText(text)
        self._last = text
        self.setFixedHeight(height)
        self.setPlaceholderText(placeholder)
        self.setTabChangesFocus(True)

    def set_text(self, text):
        if text != self.toPlainText():
            self.blockSignals(True)
            self.setPlainText(text)
            self.blockSignals(False)
        self._last = text

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        t = self.toPlainText()
        if t != self._last:
            self._last = t
            self.committed.emit(t)


def guess_from_text(text: str) -> Source:
    """Make a source out of pasted text: pick out a DOI, a PMID, a year."""
    s = Source(citation=" ".join(text.split()))
    m = re.search(r"\b(10\.\d{4,9}/[^\s\"<>]+)", text)
    if m:
        s.doi = m.group(1).rstrip(".,;)")
    m = re.search(r"PMID:?\s*(\d{5,9})", text, re.I)
    if m:
        s.pmid = m.group(1)
    m = re.search(r"\b(19|20)\d{2}\b", text)
    if m:
        s.year = m.group(0)
    if text.strip().lower().startswith(("http://", "https://")) and " " not in text.strip():
        s.url = text.strip()
        s.citation = ""
    return s


# ------------------------------------------------------------------ pictures and files (shared by Sources and Figures)

def attachment_bytes(net, att: Attachment, network_path: str | None = "") -> bytes | None:
    if att.blob and att.blob in net.blobs:
        return net.blobs[att.blob]
    full = att.find(network_path or "")
    if full and att.member:
        try:
            return xlsx_member(full, att.member)
        except (OSError, KeyError, ValueError, zipfile.BadZipFile):
            return None
    if full:
        try:
            with open(full, "rb") as f:
                return f.read()
        except OSError:
            return None
    return None


def image_bytes(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


def attach_bytes(net, holder, name: str, data: bytes, mime: str = "", caption: str = "", source: Source | None = None) -> Attachment:
    """Embed a file in a node, arrow, submodel or the network; with `source` it belongs to that source."""
    a = Attachment(name=name, mime=mime or file_type(name),
                   blob=net.add_blob(data), caption=caption)
    holder.attachments.append(a)
    if source is not None:
        a.source = source.uid
        if a.uid not in source.figures:
            source.figures.append(a.uid)
    return a


def attach_paths(doc, holder, paths, source: Source | None = None) -> list[Attachment]:
    """Embed files from disk (very large ones are linked instead). Returns what was added."""
    out = []
    for path in paths:
        if not os.path.isfile(path):
            continue
        name = os.path.basename(path)
        mime = file_type(name)
        if os.path.getsize(path) > EMBED_LIMIT:
            a = Attachment(name=name, mime=mime, path=path)
            holder.attachments.append(a)
            if source is not None:
                a.source = source.uid
                source.figures.append(a.uid)
            doc.message.emit(f"{name} is large, so it was linked instead of embedded.")
        else:
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except OSError as e:
                doc.message.emit(f"{name} could not be read: {e}")
                continue
            a = attach_bytes(doc.net, holder, name, data, mime, source=source)
        out.append(a)
    return out


def source_files(holder, src: Source) -> list[Attachment]:
    """The pictures and files that belong to one source."""
    return [a for a in holder.attachments if a.source == src.uid or a.uid in src.figures]


def file_sources(holder, dicts) -> int:
    """File studies given as plain data (see SOURCE_MIME), with the pictures and PDFs they bring under "files".
    A row that is there already is left alone. Returns how many were added."""
    n = 0
    for d in dicts:
        s = Source.from_dict({k: v for k, v in d.items() if k not in ("uid", "figures")})
        if s.row_id and any(x.row_id == s.row_id for x in holder.sources):
            continue
        for f in d.get("files", ()):
            a = Attachment.from_dict({k: v for k, v in f.items() if k != "uid"})
            a.source = s.uid
            s.figures.append(a.uid)
            holder.attachments.append(a)
        holder.sources.append(s)
        n += 1
    return n


def clipboard_files():
    """What the clipboard holds that can be attached: ("paths", [..]), ("image", QImage) or None."""
    md = QGuiApplication.clipboard().mimeData()
    if md is None:
        return None
    if md.hasUrls() and any(u.isLocalFile() for u in md.urls()):
        return "paths", [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
    if md.hasImage():
        img = QGuiApplication.clipboard().image()
        if not img.isNull():
            return "image", img
    return None


def dropped_files(md: QMimeData):
    if md.hasUrls() and any(u.isLocalFile() for u in md.urls()):
        return "paths", [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
    if md.hasImage():
        img = md.imageData()
        if isinstance(img, QImage) and not img.isNull():
            return "image", img
    return None


def show_attachment(doc, a: Attachment, parent=None):
    """Open a picture in the viewer, anything else in the program Windows uses for it."""
    if a.linked and not a.find(doc.path or "") and not find_file(doc, a, parent):
        return
    if (a.path or a.name).lower().endswith(PROGRAMS):
        info(parent, "This file is a program", f"{a.name} is a program or a script, and the network does not start those. "
             "Save a copy if you need it (right-click the file).")
        return
    if a.linked and not a.is_image and not a.member:                 # a long PDF need not be read here first
        QDesktopServices.openUrl(QUrl.fromLocalFile(a.find(doc.path or "")))
        return
    data = attachment_bytes(doc.net, a, doc.path)
    if data is None:
        doc.message.emit(f"{a.name} could not be read.")
        return
    if a.is_image and not a.mime.endswith("svg+xml"):
        pm = QPixmap()
        if pm.loadFromData(data):
            run_dialog(ImageViewer(pm, a.name, a.caption, parent))
            return
    if a.linked and not a.member:
        QDesktopServices.openUrl(QUrl.fromLocalFile(a.find(doc.path or "")))
        return
    d = os.path.join(tempfile.gettempdir(), "OpenSourceBayesianNetwork")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, re.sub(r'[\\/:*?"<>|]', "_", a.name) or "file")
    with open(path, "wb") as f:
        f.write(data)
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


PROGRAMS = (".exe", ".com", ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".msi", ".msp", ".scr", ".pif",
            ".lnk", ".url", ".hta", ".cpl", ".jar", ".reg", ".sh", ".py", ".pyw", ".appref-ms")


def _leaf(path: str) -> str:
    return re.split(r"[\\/]", path)[-1]


def find_file(doc, a: Attachment, parent=None) -> bool:
    """A linked file is not where it was. Ask where it is now; other missing files found in the same folder
    are put right too. Returns whether the file is there."""
    box = QMessageBox(QMessageBox.Icon.Information, "File not found", f"{_leaf(a.path)} is not where it was.", parent=parent)
    box.setInformativeText(f"The network keeps where this file is, not a copy of it:\n{a.path}")
    b = box.addButton("Find it…", QMessageBox.ButtonRole.AcceptRole)
    box.addButton(QMessageBox.StandardButton.Cancel)
    run_dialog(box)
    if box.clickedButton() is not b:
        return False
    path, _ = QFileDialog.getOpenFileName(parent, f"Find {_leaf(a.path)}", "", "PDF files (*.pdf);;All files (*)" if a.is_pdf else "All files (*)")
    if not path:
        return False
    return relink(doc, a, path) > 0


def relink(doc, a: Attachment, path: str) -> int:
    """Point a linked file at `path`, and every other missing one that lies in the same folder. Returns how many."""
    folder = os.path.dirname(path)
    net, n = doc.net, 1
    a.path = path
    for h in [net] + list(net.nodes.values()) + list(net.arcs.values()) + list(net.submodels.values()):
        for o in h.attachments:
            if o is a or not o.linked or o.find(doc.path or ""):
                continue
            there = os.path.join(folder, _leaf(o.path))
            if os.path.isfile(there):
                o.path = there
                n += 1
    doc.commit("Find linked files", "info")
    doc.message.emit(f"{n} file{'s' if n != 1 else ''} found in {folder}")
    return n


def save_attachment_copy(doc, a: Attachment, parent=None):
    data = attachment_bytes(doc.net, a, doc.path)
    if data is None:
        doc.message.emit(f"{a.name} could not be found.")
        return
    path, _ = QFileDialog.getSaveFileName(parent, "Save a copy", a.name)
    if path:
        with open(path, "wb") as f:
            f.write(data)


FILE_FILTER = "Pictures and documents (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.svg *.pdf *.docx *.xlsx *.csv *.txt);;All files (*)"


# ------------------------------------------------------------------ source dialog

class NodePickDialog(QDialog):
    """Choose another node a study is about, and which way the relationship runs."""

    def __init__(self, net, node_id: str, exclude=(), parent=None):
        super().__init__(parent)
        self.net, self.node_id = net, node_id
        me = net.nodes[node_id].name
        self.setWindowTitle("Another node")
        self.setMinimumSize(380, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(hint(f"Which other node is the study about, together with {me}? "
                           "An arrow for reference is drawn between the two; it holds the study and changes no result."))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Type to find a node")
        self.filter.setClearButtonEnabled(True)
        lay.addWidget(self.filter)
        self.list = QListWidget()
        for n in sorted(net.nodes.values(), key=lambda n: natural_key(n.name)):
            if n.id == node_id or n.id in exclude:
                continue
            it = QListWidgetItem(n.name)
            it.setData(Qt.ItemDataRole.UserRole, n.id)
            self.list.addItem(it)
        lay.addWidget(self.list, 1)
        self.to_me = QRadioButton()
        self.from_me = QRadioButton()
        self.to_me.setChecked(True)
        lay.addWidget(self.to_me)
        lay.addWidget(self.from_me)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        lay.addWidget(bb)
        self.filter.textChanged.connect(self._filter)
        self.list.currentItemChanged.connect(lambda *_: self._sync())
        self.list.itemDoubleClicked.connect(lambda _it: self.accept())
        self._sync()

    def _filter(self, text):
        t = text.strip().lower()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(bool(t) and t not in it.text().lower())

    def _sync(self):
        it = self.list.currentItem()
        other = it.text() if it else "the other node"
        me = self.net.nodes[self.node_id].name
        self.to_me.setText(f"{other}  →  {me}")
        self.from_me.setText(f"{me}  →  {other}")
        self.ok.setEnabled(it is not None)

    def result_pair(self):
        it = self.list.currentItem()
        if it is None:
            return None
        other = it.data(Qt.ItemDataRole.UserRole)
        return (other, self.node_id) if self.to_me.isChecked() else (self.node_id, other)


class SourceDialog(QDialog):
    """One study (or other piece of evidence): the paper, what it reports, and the pictures or files that go with it.

    about: on a node's page, the places the study can be filed under, as [(key, label)]; key None is the node itself and
    ("arc", parent, child) one of its arrows. files: the attachments this source already has."""

    def __init__(self, source: Source, parent=None, title="Source", net=None, files=(), about=None, about_default=None,
                 node_id: str | None = None, only=()):
        """only: the measures that fit where this study is going to be used. The form then asks for nothing else."""
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(600)
        self.setAcceptDrops(True)
        self.net = net
        self.node_id = node_id
        self.src = Source.from_dict(source.to_dict())
        self.files = list(files)             # attachments kept
        self.removed: set[str] = set()       # uids of attachments taken off
        self.new_files: list[tuple] = []     # (name, bytes, mime) to add
        outer = QVBoxLayout(self)
        outer.setSpacing(8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        form = QVBoxLayout(inner)
        form.setContentsMargins(0, 0, 6, 0)
        form.setSpacing(4)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        self.f = {}
        self.folds = {}
        s0 = self.src

        def grid():
            g = QGridLayout()
            g.setHorizontalSpacing(8)
            g.setVerticalSpacing(6)
            return g

        def field(g, key, label, r, c, span=1, placeholder=""):
            g.addWidget(QLabel(label), r, c * 2)
            e = QLineEdit(str(getattr(self.src, key) or ""))
            e.setPlaceholderText(placeholder)
            g.addWidget(e, r, c * 2 + 1, 1, span * 2 - 1)
            self.f[key] = e
            return e

        def texts(*keys):
            return lambda: " · ".join(t for t in (self.f[k].text().strip() for k in keys) if t)

        def fold(name, title, open_, summary, topic=None, extra=None):
            fo = Fold(title, open_, topic=topic, extra=extra, summary=summary)
            self.folds[name] = fo
            form.addWidget(fo)
            return fo

        # ---- 1. the paper
        fo = fold("paper", "1. The paper", True,
                  lambda: " ".join(self.citation.toPlainText().split()) or "Citation, link, DOI, PMID", "sources")
        self.citation = QPlainTextEdit(s0.citation)
        self.citation.setFixedHeight(58)
        self.citation.setPlaceholderText("Citation: authors, title, journal, year")
        self.citation.setTabChangesFocus(True)
        fo.add(self.citation)
        g = grid()
        field(g, "url", "Link", 0, 0, 2, "https://…")
        field(g, "doi", "DOI", 1, 0, placeholder="10.xxxx/…")
        field(g, "pmid", "PMID", 1, 1)
        field(g, "journal", "Journal", 2, 0)
        field(g, "year", "Publication year", 2, 1)
        field(g, "paper_id", "Paper ID", 3, 0, placeholder="your own number for it")
        fo.body.addLayout(g)

        # ---- 2. what it reports
        def reports():
            m = _measure_code(self.measure)
            v = self.f["value"].text().strip()
            lo, hi = self.f["ci_low"].text().strip(), self.f["ci_high"].text().strip()
            out = " ".join(x for x in (m, v) if x)
            if lo and hi:
                out += f" ({lo} to {hi})"
            return out or "Measure, value, interval, p"
        fo = fold("reports", "2. What it reports (exactly as written)", True, reports)
        g2 = grid()
        self.measure = QComboBox()
        self.measure.setEditable(not only)
        for m in only or [*MEASURES, "Equation"]:                      # the list spells each one out; the short name is what is stored
            self.measure.addItem(MEASURE_NAMES.get(m, m), m)
        i = self.measure.findData(s0.measure)
        if i >= 0:
            self.measure.setCurrentIndex(i)
        else:
            self.measure.setCurrentText(s0.measure)
        self.measure.setToolTip("Pick the kind of number the study reports, or type your own.")
        g2.addWidget(QLabel("Measure"), 0, 0)
        g2.addWidget(self.measure, 0, 1, 1, 7)
        for i, (key, label) in enumerate((("value", "Value"), ("ci_low", "95% low"), ("ci_high", "95% high"), ("p_value", "p"))):
            g2.addWidget(QLabel(label), 1, i * 2)
            e = QLineEdit(str(getattr(s0, key) or ""))
            e.setMinimumWidth(56)
            g2.addWidget(e, 1, i * 2 + 1)
            self.f[key] = e
        self.number_row = [g2.itemAtPosition(1, i).widget() for i in range(8)]
        self.equation = QPlainTextEdit(s0.equation)
        self.equation.setFixedHeight(64)
        self.equation.setTabChangesFocus(True)
        self.equation.setPlaceholderText("As printed, with the names of the nodes:  logistic(-7.8 + 0.05*Age)")
        self.equation_label = QLabel("Equation")
        g2.addWidget(self.equation_label, 2, 0)
        g2.addWidget(self.equation, 2, 1, 1, 7)
        self.measure.currentTextChanged.connect(lambda _t: self._what_it_gives())
        g2.addWidget(QLabel("Where in it"), 3, 0)
        e = QLineEdit(s0.location)
        e.setPlaceholderText("Table 2, row 4; Figure 3; page 7")
        g2.addWidget(e, 3, 1, 1, 7)
        self.f["location"] = e
        fo.body.addLayout(g2)

        # ---- 3. what it is about (only on a node's page)
        self.about = None
        if about:
            def about_text():
                n = len(self.about_keys())
                return f"{n} place{'s' if n != 1 else ''} ticked"
            fo = fold("about", "3. This study is about", True, about_text, "sources")
            self.about = QListWidget()
            self.about.setToolTip("Tick every place this study belongs. It is filed on the node itself, or on the arrow between two nodes.")
            for key, label in about:
                self._about_item(key, label, key == about_default)
            self.about.setFixedHeight(min(5, max(2, self.about.count())) * 24 + 6)
            fo.add(self.about)
            fo.add(row(link("Another node…", self._another_node,
                            "File the study under the link with a node this one is not connected to yet"), None))
        k = 4 if about else 3

        # ---- what decides how much it counts next to other papers
        rank_keys = ("study_type", "impact_factor", "impact_estimate", "citations", "rank")

        def weight_text():
            t = self.f["impact_factor"].text().strip()
            c = self.f["citations"].text().strip()
            r = self.f["rank"].text().strip()
            bits = [self.f["study_type"].text().strip(), f"impact factor {t}" if t else "", f"{c} citations" if c else "",
                    self.corrections.currentText().strip(), f"my rank {r}" if r else ""]
            bad = [name for name, x in (("Journal impact factor", t), ("Number of citations", c), ("My rank", r))
                   if x and RK.number(x) is None]
            if bad:
                return f"{bad[0]} must be a plain number"
            return " · ".join(x for x in bits if x) or "Article type, journal impact factor, citations, corrections/retractions"
        filled = bool(s0.corrections or any(getattr(s0, x) for x in rank_keys))
        fo = fold("weight", f"{k}. How much it counts", filled, weight_text, "ranking")
        k += 1
        gw = grid()
        e = field(gw, "study_type", "Article type", 0, 0, 2, "systematic review, meta-analysis, cohort, survey…")
        names = QCompleter(RK.settings(net)["types"], e)
        names.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        names.setFilterMode(Qt.MatchFlag.MatchContains)
        e.setCompleter(names)
        field(gw, "impact_factor", "Journal impact factor", 1, 0, placeholder="number")
        field(gw, "impact_estimate", "or your estimate", 3, 1, placeholder="used when the real one is empty")
        self.f["impact_estimate"].setToolTip("A guess at the impact factor. It is always shown as an estimate, and the real one wins.")
        field(gw, "citations", "Number of citations", 1, 1, placeholder="number")
        gw.addWidget(QLabel("Corrections/retractions"), 2, 0)
        self.corrections = QComboBox()
        self.corrections.setEditable(True)
        self.corrections.addItems(RK.CORRECTIONS)
        self.corrections.setCurrentText(s0.corrections)
        self.corrections.lineEdit().setPlaceholderText("not checked")
        self.corrections.setToolTip("Was the paper corrected or taken back after it came out? Empty means nobody checked.")
        gw.addWidget(self.corrections, 2, 1)
        field(gw, "correction_note", "Notice", 2, 1, placeholder="link or date of the notice")
        field(gw, "rank", "My rank", 3, 0, placeholder="1 = first")
        self.f["rank"].setToolTip("Your own place for this study among those on the same arrow or node. It goes before the "
                                  "automatic order. Leave it empty to let the order decide.")
        fo.body.addLayout(gw)

        # ---- how the study was done
        done_keys = ("n", "evidence_type", "population", "followup", "comparator", "adjustment", "mediated", "not_mediated")

        def done_text():
            parts = [self.setting.currentText().strip()] + [self.f[x].text().strip() for x in done_keys[:-1]]
            parts += ["not mediated for " + self.f["not_mediated"].text().strip()] if self.f["not_mediated"].text().strip() else []
            return " · ".join(x for x in parts if x) or "Setting, N, population, follow-up, adjusted for"
        filled = bool(s0.setting or s0.methods or any(getattr(s0, x) for x in done_keys))
        fo = fold("done", f"{k}. How the study was done", filled, done_text, "setting")
        g3 = grid()
        field(g3, "n", "N", 0, 0)
        e = field(g3, "evidence_type", "Evidence type", 0, 1, placeholder="what kind of thing it is about")
        kinds = QCompleter(list(MD.TYPES) if net is not None and MD.is_on(net) else [x for x in EVIDENCE_TYPES if x], e)
        kinds.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        kinds.setFilterMode(Qt.MatchFlag.MatchContains)
        e.setCompleter(kinds)
        g3.addWidget(QLabel("Setting"), 1, 0)
        self.setting = QComboBox()
        self.setting.setEditable(True)
        self.setting.addItems(SETTINGS)
        self.setting.setCurrentText(s0.setting)
        self.setting.setToolTip("Where the people (or things) in the study came from. Pick one or type your own.\n"
                                "“Whole-population statistic” is for a figure counted over everyone, such as a national register.")
        g3.addWidget(self.setting, 1, 1, 1, 3)
        field(g3, "population", "Population", 2, 0, 2, "who or what was studied")
        field(g3, "followup", "Follow-up", 3, 0)
        field(g3, "comparator", "Comparator", 3, 1)
        field(g3, "adjustment", "Adjusted for", 4, 0, 2, "what the number was adjusted for; “none” when nothing was")
        field(g3, "mediated", "Mediated for", 5, 0, 2, "steps in between that the paper took out of its number")
        field(g3, "not_mediated", "Not mediated for", 6, 0, 2, "what it did not account for")
        fo.body.addLayout(g3)

        self.methods = QPlainTextEdit(s0.methods)
        self.methods.setFixedHeight(52)
        self.methods.setPlaceholderText("The paper's methods section, as printed")
        self.methods.setTabChangesFocus(True)
        g3.addWidget(QLabel("Methods section"), 7, 0)
        g3.addWidget(self.methods, 7, 1, 1, 3)

        # ---- quote and notes
        def quote_text():
            q = " ".join((self.quote.toPlainText().strip() or self.long_quote.toPlainText()).split())
            n = " ".join(self.notes.toPlainText().split())
            return " · ".join(x for x in (f"“{q}”" if q else "", n) if x) or "A word-for-word excerpt and your own notes"
        fo = fold("quote", f"{k + 1}. Quote and notes", bool(s0.quote or s0.long_quote or s0.notes), quote_text)
        self.quote = QPlainTextEdit(s0.quote)
        self.quote.setFixedHeight(52)
        self.quote.setPlaceholderText("Word-for-word excerpt")
        self.quote.setTabChangesFocus(True)
        fo.add(self.quote)
        self.long_quote = QPlainTextEdit(s0.long_quote)
        self.long_quote.setFixedHeight(52)
        self.long_quote.setPlaceholderText("Longer quote")
        self.long_quote.setTabChangesFocus(True)
        fo.add(self.long_quote)
        self.notes = QPlainTextEdit(s0.notes)
        self.notes.setFixedHeight(42)
        self.notes.setPlaceholderText("Your notes about this source")
        self.notes.setTabChangesFocus(True)
        fo.add(self.notes)
        if s0.custom:
            fo.add(hint("Other columns from Excel: " + "; ".join(f"{a}: {b}" for a, b in s0.custom.items())))

        # ---- pictures and files
        def files_text():
            n = self.strip.count()
            return f"{n} file{'s' if n != 1 else ''}" if n else "None yet. Add, paste or drop a picture, a PDF or any file"
        fo = fold("files", f"{k + 2}. Pictures and files", bool(self.files), files_text, "figures", extra=[
            link("Add…", self._add_files, "Attach a picture, a PDF or any other file to this source"),
            link("Paste", self._paste, "Attach the picture or files on the clipboard (Ctrl+V)")])
        self.strip = QListWidget()
        self.strip.setViewMode(QListView.ViewMode.IconMode)
        self.strip.setIconSize(QSize(52, 52))
        self.strip.setGridSize(QSize(84, 78))
        self.strip.setFlow(QListView.Flow.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setMovement(QListView.Movement.Static)
        self.strip.setFixedHeight(96)
        self.strip.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.strip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.strip.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.strip.customContextMenuRequested.connect(self._strip_menu)
        self.strip.setToolTip("Drop pictures or files here. Right-click one to take it off.")
        fo.add(self.strip)
        form.addStretch(1)

        self.used = QCheckBox("The model's numbers come from this source")
        self.used.setToolTip("A mark for readers. It does not put the number into the calculation: “Use this number” on the "
                             "study does.")
        self.used.setChecked(bool(s0.used))
        self.used.setVisible(not only)
        self._what_it_gives()
        outer.addWidget(self.used)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        outer.addWidget(bb)
        self._fill_strip()
        for fo in self.folds.values():
            fo.refresh_summary()
        self.resize(660, min(760, inner.sizeHint().height() + 110))

    def _what_it_gives(self):
        """A paper gives a number or an equation: only the boxes for the one it gives are there."""
        eq = _measure_code(self.measure) == "Equation" or bool(self.src.equation)
        for w in self.number_row:
            w.setVisible(not eq)
        self.equation.setVisible(eq)
        self.equation_label.setVisible(eq)

    # ---- what it is about
    def _about_item(self, key, label, checked=False):
        it = QListWidgetItem(label)
        it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
        it.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        it.setData(Qt.ItemDataRole.UserRole, key)
        self.about.addItem(it)
        return it

    def _another_node(self):
        if self.net is None or self.node_id is None:
            return
        dlg = NodePickDialog(self.net, self.node_id, parent=self)
        if run_dialog(dlg) != QDialog.DialogCode.Accepted or dlg.result_pair() is None:
            return
        self.add_pair(*dlg.result_pair())

    def add_pair(self, p: str, c: str):
        """Tick the arrow p -> c in the list, adding a line for it when the two are not connected yet."""
        for i in range(self.about.count()):
            k = self.about.item(i).data(Qt.ItemDataRole.UserRole)
            if k and tuple(k[1:]) == (p, c):
                self.about.item(i).setCheckState(Qt.CheckState.Checked)
                return
        label = f"{self.net.nodes[p].name}  →  {self.net.nodes[c].name}"
        exists = (p, c) in self.net.arcs
        self._about_item(("arc" if exists else "new", p, c), label + ("" if exists else "   (new arrow, for reference)"), True)
        self.about.setFixedHeight(min(5, max(2, self.about.count())) * 24 + 6)
        self.about.scrollToBottom()

    def about_keys(self) -> list:
        """The places ticked. Empty when the dialog has no such list."""
        if self.about is None:
            return []
        return [self.about.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.about.count())
                if self.about.item(i).checkState() == Qt.CheckState.Checked]

    def _ok(self):
        if self.about is not None and not self.about_keys():
            self.about.item(0).setCheckState(Qt.CheckState.Checked)     # nothing ticked: it is about the node itself
        self.accept()

    # ---- pictures and files
    def _fill_strip(self):
        self.strip.clear()
        for a in self.files:
            if a.uid in self.removed:
                continue
            it = QListWidgetItem(QIcon(thumbnail(self.net, a, 52)) if self.net is not None else QIcon(), a.name)
            it.setData(Qt.ItemDataRole.UserRole, ("old", a.uid))
            it.setToolTip(a.caption or a.name)
            self.strip.addItem(it)
        for i, (name, data, mime) in enumerate(self.new_files):
            tmp = Attachment(name=name, mime=mime)
            pm = QPixmap()
            icon = QIcon(pm.scaled(52, 52, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)) \
                if mime.startswith("image/") and pm.loadFromData(data) else QIcon(thumbnail(self.net, tmp, 52))
            it = QListWidgetItem(icon, name)
            it.setData(Qt.ItemDataRole.UserRole, ("new", i))
            it.setToolTip(name)
            self.strip.addItem(it)
        fo = getattr(self, "folds", {}).get("files")
        if fo is not None:
            if self.new_files and not fo.is_open():
                fo.set_open(True)           # a file just added is shown, not hidden in a closed part
            fo.refresh_summary()

    def add_file_paths(self, paths):
        for path in paths:
            if not os.path.isfile(path):
                continue
            if os.path.getsize(path) > EMBED_LIMIT:
                continue
            with open(path, "rb") as f:
                name = os.path.basename(path)
                self.new_files.append((name, f.read(), file_type(name)))
        self._fill_strip()

    def add_image(self, img: QImage):
        k = len(self.files) - len(self.removed) + len(self.new_files) + 1
        self.new_files.append((f"picture {k}.png", image_bytes(img), "image/png"))
        self._fill_strip()

    def _take(self, got) -> bool:
        if not got:
            return False
        if got[0] == "paths":
            self.add_file_paths(got[1])
        else:
            self.add_image(got[1])
        return True

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add pictures or files", "", FILE_FILTER)
        self.add_file_paths(paths)

    def _paste(self):
        self._take(clipboard_files())

    def _strip_menu(self, pos):
        it = self.strip.itemAt(pos)
        if it is None:
            return
        m = QMenu(self)
        m.addAction("Take off this source", lambda: self._remove_item(it.data(Qt.ItemDataRole.UserRole)))
        m.exec(self.strip.mapToGlobal(pos))

    def _remove_item(self, ref):
        kind, v = ref
        if kind == "old":
            self.removed.add(v)
        elif 0 <= v < len(self.new_files):
            self.new_files.pop(v)
        self._fill_strip()

    def keyPressEvent(self, ev):
        if ev.matches(QKeySequence.StandardKey.Paste) and not isinstance(self.focusWidget(), (QLineEdit, QPlainTextEdit)):
            self._paste()
            return
        if ev.key() == Qt.Key.Key_Delete and self.strip.hasFocus() and self.strip.currentItem() is not None:
            self._remove_item(self.strip.currentItem().data(Qt.ItemDataRole.UserRole))
            return
        super().keyPressEvent(ev)

    def dragEnterEvent(self, ev):
        if dropped_files(ev.mimeData()):
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        if self._take(dropped_files(ev.mimeData())):
            ev.acceptProposedAction()

    def result_source(self) -> Source:
        s = self.src
        s.citation = " ".join(self.citation.toPlainText().split())
        for k, e in self.f.items():
            setattr(s, k, e.text().strip())
        s.measure = _measure_code(self.measure)
        s.equation = " ".join(self.equation.toPlainText().split()) if s.measure == "Equation" or s.equation else ""
        s.setting = self.setting.currentText().strip()
        s.corrections = self.corrections.currentText().strip()
        s.quote = self.quote.toPlainText().strip()
        s.long_quote = self.long_quote.toPlainText().strip()
        s.methods = self.methods.toPlainText().strip()
        s.notes = self.notes.toPlainText().strip()
        s.used = self.used.isChecked()
        return s


PAPER_FIELDS = ("citation", "methods", "doi", "pmid", "url", "year", "study_type", "setting", "journal", "impact_factor", "citations",
                "corrections", "correction_note")


def same_paper_elsewhere(net, before: dict, new: Source) -> int:
    """One paper filed on several arrows is a copy in each place, so that each can hold its own number. What
    describes the paper itself is kept the same in all of them: a change to one copy is made in the others
    where they still said what this copy said before (or said nothing). Returns how many copies changed."""
    def same(o):
        for k in ("doi", "pmid", "paper_id"):
            if before.get(k) and getattr(o, k, "") == before[k]:
                return True
        return bool(before.get("citation")) and o.citation == before["citation"]
    changed = 0
    holders = [net] + list(net.nodes.values()) + list(net.arcs.values()) + list(net.submodels.values())
    for h in holders:
        for o in getattr(h, "sources", ()):
            if o is new or not same(o):
                continue
            hit = False
            for k in PAPER_FIELDS:
                was, now = before.get(k, ""), getattr(new, k)
                if now != was and getattr(o, k) in (was, ""):
                    setattr(o, k, now)
                    hit = True
            changed += hit
    return changed


# ------------------------------------------------------------------ sources tab

class Thumb(QLabel):
    """A small picture of one file on a source card. Click to open it; right-click for more."""

    def __init__(self, tab, key, src_uid: str, att: Attachment, size: int = 52):
        super().__init__()
        self.tab, self.key, self.src_uid, self.att_uid = tab, key, src_uid, att.uid
        self._make = lambda: thumbnail(tab.doc.net, att, size, tab.doc.path)
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip((att.caption or att.name) + "\nClick to open. Right-click for more.")

    def paintEvent(self, ev):
        if self._make is not None:              # read when it first comes into view, not when the page is made
            make, self._make = self._make, None
            pm = make()
            self.setPixmap(pm)
            QPainter(self).drawPixmap(0, 0, pm)
            return
        super().paintEvent(ev)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self.rect().contains(ev.position().toPoint()):
            self.tab.open_file(self.key, self.att_uid)

    def contextMenuEvent(self, ev):
        m = QMenu(self)
        m.addAction("Open", lambda: self.tab.open_file(self.key, self.att_uid))
        m.addAction("Caption…", lambda: self.tab.caption_file(self.key, self.att_uid))
        m.addAction("Save a copy…", lambda: self.tab.save_file(self.key, self.att_uid))
        m.addSeparator()
        m.addAction("Take off this source (keep under Figures)", lambda: self.tab.detach_file(self.key, self.src_uid, self.att_uid))
        m.addAction("Remove", lambda: self.tab.remove_file(self.key, self.att_uid))
        m.exec(ev.globalPos())


class SourceCard(Card):
    def __init__(self, src: Source, tab, key=None, place: str = "", why: str = ""):
        """place, why: "1" and what put it there, when several studies are ranked."""
        super().__init__(padding=9, spacing=4)
        self.uid = src.uid
        self.key = key
        self.tab = tab
        self.setAcceptDrops(True)
        self.open = tab.card_is_open(src.uid)
        top = QHBoxLayout()
        top.setSpacing(4)
        self.arrow = QToolButton()
        self.arrow.setArrowType(Qt.ArrowType.DownArrow if self.open else Qt.ArrowType.RightArrow)
        self.arrow.setAutoRaise(True)
        self.arrow.setFixedSize(18, 18)
        self.arrow.setStyleSheet("QToolButton { border: none; background: transparent; }")
        self.arrow.setCursor(Qt.CursorShape.PointingHandCursor)
        self.arrow.setToolTip("Show or hide the details of this source")
        self.arrow.clicked.connect(lambda: tab.toggle_card(self.uid))
        top.addWidget(self.arrow)
        if place:
            pl = QLabel(place)
            pl.setStyleSheet(f"color: {T.TEXT_2}; font-weight: 600;")
            pl.setToolTip(why)
            top.addWidget(pl)
        state = RK.correction_state(src.corrections)
        title = ElidedLabel(src.label())
        title.setStyleSheet("font-weight: 600;" + (" text-decoration: line-through;" if state == "Retracted" else ""))
        top.addWidget(title, 1)
        if state in ("Retracted", "Expression of concern", "Corrected"):
            c = T.BAD if state == "Retracted" else T.WARN
            mark = QLabel("RETRACTED" if state == "Retracted" else "Concern" if state == "Expression of concern" else state)
            mark.setStyleSheet(f"background: {c}; color: {T.ON_ACCENT}; border-radius: 8px; padding: 1px 8px; font-weight: 600;")
            mark.setToolTip(src.corrections + (f"\n{src.correction_note}" if src.correction_note else ""))
            top.addWidget(mark)
        if src.used:
            pill = QLabel("in use")
            pill.setObjectName("inUse")
            pill.setStyleSheet(f"background: {T.GOOD}; color: white; border-radius: 8px; padding: 1px 8px;")
            pill.setToolTip("The network goes with this study's number." + (f"\n{src.why}" if src.why else ""))
            top.addWidget(pill)
        if src.short():
            wide = len(src.short()) > 24        # a long measure gets a line of its own, so the name stays readable
            chip = ElidedLabel(src.short(), pad=20)
            chip.ensurePolished()
            chip.setStyleSheet(f"background: {T.ACCENT_SOFT}; color: {T.ACCENT_DARK}; border-radius: 8px; padding: 1px 8px;")
            chip.setMaximumWidth(chip.fontMetrics().horizontalAdvance(src.short()) + 24)
            if not wide:
                chip.setFixedWidth(chip.maximumWidth())
                chip.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)     # (else it gets no room at all)
                top.addWidget(chip)
        if not self.open:
            top.addWidget(link("Edit", lambda: tab.edit(self.uid, self.key)))
        self.lay.addLayout(top)
        if src.short() and wide:
            line = QHBoxLayout()
            line.setContentsMargins(22, 0, 0, 0)
            line.addWidget(chip, 1)
            line.addStretch(0)
            self.lay.addLayout(line)
        holder = tab.holder(key)
        files = source_files(holder, src) if holder is not None else []
        pdfs = [a for a in files if a.is_pdf]
        files = [a for a in files if not a.is_pdf]
        if not self.open:
            seen = [a for a in files if a.is_image]
            if seen and tab.small_pictures():
                self.lay.addWidget(self._strip(seen, 44))
            elif seen:
                self.lay.addWidget(row(link(f"{len(seen)} picture{'s' if len(seen) != 1 else ''}", lambda: tab.toggle_card(self.uid)),
                                       None, margins=(22, 0, 0, 0)))
            return
        if src.citation and src.citation.strip() != src.label().strip():     # no need to say the same words twice
            c = QLabel(src.citation)
            c.setWordWrap(True)
            c.setStyleSheet(f"color: {T.TEXT_2};")
            c.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            c.setMaximumHeight(52)
            self.lay.addWidget(c)
        where = tab.where_of(key)
        can = where is not None and P.fits(tab.doc.net, where, src)
        if state == "Retracted" and src.used:
            self.lay.addWidget(warn("The model's numbers are marked as coming from this retracted paper."))
        about = [x for x in (MD.study_kind(src, tab.doc.net, tab.holder(key)), src.study_type, src.journal, src.year, impact_words(src),
                             f"{src.citations} citations" if src.citations else "") if x]
        if about:
            m = ElidedLabel(" · ".join(about))
            m.setProperty("role", "hint")
            self.lay.addWidget(m)
        meta = [x for x in ( src.setting, src.population, f"N = {src.n}" if src.n else "", src.location) if x]
        if meta:
            m = ElidedLabel(" · ".join(meta))
            m.setProperty("role", "hint")
            self.lay.addWidget(m)
        if src.quote:
            q = QLabel("“" + src.quote[:260] + ("…" if len(src.quote) > 260 else "") + "”")
            q.setWordWrap(True)
            q.setStyleSheet(f"color: {T.TEXT_2}; font-style: italic; border-left: 2px solid {T.BORDER_STRONG}; padding-left: 7px;")
            self.lay.addWidget(q)
        if src.used and src.why:
            self.lay.addWidget(hint("In use because: " + src.why))
        if files:
            self.lay.addWidget(self._strip(files, 132 if len(files) <= 4 else 84))
        everything = button("Show everything", lambda: tab.show_study(self.uid, self.key),
                            tip="The whole quote, the pictures with their captions, the PDF and every other detail, in one window")
        self.lay.addWidget(row(everything, *[button(open_label(a, pdfs), lambda _=False, u=a.uid: tab.open_file(self.key, u),
                                                    tip=a.path or a.name) for a in pdfs], None))
        elsewhere = tab.doc.net.cited_elsewhere(src)
        if elsewhere:
            places = []
            for where, _s in elsewhere:
                lab = tab.doc.net.where_label(where)
                if lab not in places:
                    places.append(lab)
            also = link(f"Same paper in {len(places)} other place{'s' if len(places) != 1 else ''}",
                        lambda: tab.show_elsewhere(self.uid, self.key), "\n".join(places[:25]))
            self.lay.addWidget(row(also, None))
        used = QCheckBox("Used in the model")
        used.setChecked(bool(src.used))
        used.setToolTip("A mark for readers: numbers in the model were taken from this source.\nIt does not change any number."
                        + (" “Use this number” does." if can else ""))
        used.toggled.connect(lambda on: tab.set_used(self.uid, on, self.key))
        waits = can and (not src.used or tab.still_waiting(key))
        if waits:
            # A tick beside a number looks as if it put the number to work. The button does put it to work.
            use = button("Use this number", lambda: tab.use_number(self.uid, self.key),
                         tip="Put this number into the calculation, and mark this study as the one used")
            self.lay.addWidget(row(use, hint("No effect in the numbers yet")
                                   if src.used else None, spacing=8))
        if can and not src.used:
            used.hide()                 # (never "show" here: it has no parent yet and would be a window for an instant)
        btns = [used, None]
        if src.link():
            btns.append(link("Online", lambda: QDesktopServices.openUrl(QUrl(src.link())), src.link()))
        btns += [link("Attach", lambda: tab.attach_dialog(self.key, self.uid),
                      "Attach a picture, a PDF or any other file to this source. You can also drop it on this card."),
                 link("Edit", lambda: tab.edit(self.uid, self.key)), link("Remove", lambda: tab.remove(self.uid, self.key))]
        self.lay.addWidget(row(*btns, spacing=6))

    def _strip(self, files, size: int) -> QWidget:
        """The pictures of the study, on the card itself. Click one to see it at full size."""
        strip = QWidget()
        fl = FlowLayout(strip, 6)
        for a in files[:12]:
            fl.addWidget(Thumb(self.tab, self.key, self.uid, a, size if a.is_image else min(size, 60)))
        if len(files) > 12:
            fl.addWidget(link(f"and {len(files) - 12} more", lambda: self.tab.show_study(self.uid, self.key)))
        return strip

    def mouseDoubleClickEvent(self, ev):
        self.tab.edit(self.uid, self.key)

    def dragEnterEvent(self, ev):
        if dropped_files(ev.mimeData()):
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dropEvent(self, ev):
        got = dropped_files(ev.mimeData())
        if got:
            self.tab.attach_to(self.key, self.uid, got)
            ev.acceptProposedAction()


class SourcesTab(QWidget):
    """Where the information comes from.

    On a node's page (node_id given) the tab shows the node's own sources and, under a heading per arrow, the studies
    held by every arrow that touches the node, so one place shows everything known about the node and its connections.
    Each study still lives where it belongs: on the node, or on the arrow between two nodes."""

    def __init__(self, doc, resolver, node_id: str | None = None, open_arc=None, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.resolver = resolver
        self.node_id = node_id
        self.open_arc = open_arc
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.card_open: dict[str, bool] = {}     # sources opened or closed by hand
        self.group_closed: set = set()           # arrow groups folded away
        self.only_type = ""                      # show the studies of one evidence type only
        self.reach: dict = {}                    # how many studies of a long list are shown, by place
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(8)
        lay.addWidget(row(button("Add source", lambda: self.add(), icon="plus",
                                 tip="Add a study or other source: the citation, what it reports, pictures and files"),
                          button("Paste citation", self.paste, tip="Make a source from the text on the clipboard"),
                          button("Picture or file", lambda: self.attach_dialog(), tip="Add a picture, a PDF or any other file to a source here.\n"
                                 "You can also drop files on this tab, or paste a screenshot with Ctrl+V."),
                          None, HelpButton("sources")))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.holder_w = QWidget()
        self.cards = QVBoxLayout(self.holder_w)
        self.cards.setContentsMargins(0, 0, 0, 0)
        self.cards.setSpacing(7)
        self.scroll.setWidget(self.holder_w)
        lay.addWidget(self.scroll, 1)
        self.build()

    def small_pictures(self) -> bool:
        """Closed cards show their pictures too. (Long lists open in parts and a picture is read when it is seen.)"""
        return True

    # ---- where things live
    def holder(self, key=None):
        """The node, arrow, submodel or network a key stands for. None is the page's own object."""
        if key is None:
            return self.resolver()
        if key[0] == "arc":
            return self.doc.net.arcs.get((key[1], key[2]))
        return None

    def groups(self) -> list:
        """[(key, holder, title)]: the page's own object first, then (on a node) each arrow that touches it."""
        h = self.resolver()
        if h is None:
            return []
        out = [(None, h, "")]
        if self.node_id is not None and self.node_id in self.doc.net.nodes:
            net = self.doc.net
            for a in net.arcs_of(self.node_id):
                title = (f"From {net.nodes[a.parent].name}" if a.child == self.node_id else f"To {net.nodes[a.child].name}")
                out.append((("arc", a.parent, a.child), a, title))
        return out

    def build(self):
        clear_layout(self.cards)
        groups = self.groups()
        if not groups:
            return
        own = groups[0][1]
        arrows = groups[1:]
        net = self.doc.net
        types = sorted({t for _k, h, _t in groups for s in h.sources if (t := MD.study_kind(s, net, h))}, key=MD.place)
        if self.only_type not in types:
            self.only_type = ""
        if len(types) > 1:
            pick = QComboBox()
            pick.addItem("Every type", "")
            for t in types:
                pick.addItem(t, t)
            pick.setCurrentIndex(max(0, pick.findData(self.only_type)))
            pick.activated.connect(lambda _i, p=pick: self._show_type(p.currentData()))
            self.cards.addWidget(row(QLabel("Show"), pick, None))
        if not own.sources and not any(a.sources for _k, a, _t in arrows):
            self.cards.addWidget(hint("No sources yet"))
        if self.total() > self.OPEN_UP_TO:
            self.cards.addWidget(row(None, link("Open all", lambda: self.set_all_open(True), "Show the details of every source"),
                                     link("Close all", lambda: self.set_all_open(False), "Show every source as one line"),
                                     spacing=10))
        if arrows and own.sources:
            self.cards.addWidget(self._group_head("About this node itself", len(own.sources), None, False))
        self._add_cards(own.sources, None)
        if arrows:
            self.cards.addWidget(self._section("With other nodes",
                                               "Studies about the link between this node and another one live on the arrow "
                                               "between the two. They are all listed here."))
            for key, a, title in arrows:
                self.cards.addWidget(self._group_head(title, len(a.sources), key, not a.used))
                if key in self.group_closed:
                    continue
                self._add_cards(a.sources, key)
        self.cards.addStretch(1)

    def _show_type(self, t: str):
        self.only_type = t or ""
        QTimer.singleShot(0, self.build)        # (the list that was just used is rebuilt too)

    def _add_cards(self, sources, key):
        """The studies of one place, in the order the person chose for studies."""
        net = self.doc.net
        h = self.holder(key)
        own_arrow = key is None and self.node_id is None        # (an arrow's page says it above its tabs)
        if len(sources) > 1 and h is not None and not own_arrow:
            text, more = papers_text(h, net)
            if text:
                lab = hint(text)
                lab.setToolTip(more)
                self.cards.addWidget(lab)
        ranked = RK.ranked(sources, net)
        if self.only_type:
            ranked = [s for s in ranked if MD.study_kind(s, net, h) == self.only_type]
        many = len(ranked) > 1 and self.where_of(key) is not None
        if many:
            self.cards.addWidget(row(hint("Order: " + summary(net)), link("Change…", self.rank_dialog,
                                          "Choose which facts decide the order, such as article type, year or impact factor"),
                                     spacing=6, stretch_last=False))
        k = self.reach.get(key, 0) or (len(ranked) if self.total() <= self.ALL_UP_TO else
                                       self.FIRST if key is None and self.node_id is None else self.FIRST_EACH)
        place = {id(s): i for i, s in enumerate(ranked)}
        inuse = [s for s in ranked if s.used] if many else []
        lower = bool(inuse) and place[id(inuse[0])] >= len(inuse)       # (the order alone would not put it on top)
        if lower:
            # the study in use stands on top wherever it ranks, and says why it is the one
            why = inuse[0].why or "You chose it; other studies rank above it."
            self.cards.addWidget(hint(f"In use, number {place[id(inuse[0])] + 1} of {len(ranked)} in the order. {why}"))
            for s in inuse[:self.USED_UP_TO]:
                self.cards.addWidget(SourceCard(s, self, key, f"{place[id(s)] + 1}.", why))
            self.cards.addWidget(hint("The others, in order:"))
        for i, s in enumerate(ranked):
            if i >= k or (lower and s.used):
                continue
            why = ""
            if many and i + 1 < len(ranked):
                why = RK.reason(s, ranked[i + 1], net)
                why = f"Before the next one by {why}." if why else "Equal to the next one in everything that counts."
            self.cards.addWidget(SourceCard(s, self, key, f"{i + 1}." if many else "", why))
        left = len(ranked) - k
        if left > 0:
            step = min(left, 100)
            self.cards.addWidget(row(hint(f"{k:,} of {len(ranked):,} shown"), link(
                f"Show {step} more" if step < left else f"Show the other {left}", lambda: self._show_more(key, k + step),
                "Long lists open in parts, so the page stays quick"), None))

    # Pages with up to ALL_UP_TO studies show them all. Longer ones start with the first few of each place.
    ALL_UP_TO, FIRST, FIRST_EACH, USED_UP_TO = 40, 30, 6, 50

    def _show_more(self, key, k: int):
        self.reach[key] = k
        QTimer.singleShot(0, self.build)

    def rank_dialog(self):
        dlg = RankDialog(self.doc.net, self)
        if run_dialog(dlg) == QDialog.DialogCode.Accepted and dlg.apply():
            self._commit("Rank studies")

    def where_of(self, key):
        """("arc", parent, child) or ("node", id) for a place whose studies carry numbers, else None."""
        if key is not None:
            return tuple(key) if key[0] == "arc" else None
        if self.node_id is not None:
            return ("node", self.node_id)
        h = self.resolver()
        return ("arc", h.parent, h.child) if isinstance(h, Arc) else None

    def still_waiting(self, key) -> bool:
        """Is the arrow of these studies without effect in the numbers?"""
        w = self.where_of(key)
        return w is not None and w[0] == "arc" and (w[1], w[2]) in self.doc.net.arcs and (
            not self.doc.net.arcs[(w[1], w[2])].used or F.matters(self.doc.net, w[2], w[1]) is False)

    def use_number(self, uid, key=None):
        _h, s = self._find(uid, key)
        if s is not None:
            use_study(self.doc, self.where_of(key), s, self)

    # ---- opening and closing
    OPEN_UP_TO = 3      # with more sources than this on the page, each starts as one line

    def card_is_open(self, uid: str) -> bool:
        if uid in self.card_open:
            return self.card_open[uid]
        return self.total() <= self.OPEN_UP_TO

    def toggle_card(self, uid: str):
        self.card_open[uid] = not self.card_is_open(uid)
        self.build()

    def toggle_group(self, key):
        if key in self.group_closed:
            self.group_closed.discard(key)
        else:
            self.group_closed.add(key)
        self.build()

    def set_all_open(self, on: bool):
        for _k, h, _t in self.groups():
            for s in h.sources:
                self.card_open[s.uid] = on
        if on:
            self.group_closed.clear()
        self.build()

    def _section(self, text, tip=""):
        lab = QLabel(text)
        lab.setProperty("role", "section")
        lab.setToolTip(tip)
        lab.setContentsMargins(0, 8, 0, 0)
        return lab

    def _group_head(self, title, n, key, reference):
        lab = ElidedLabel(title)
        lab.setStyleSheet(f"font-weight: 600; color: {T.TEXT};")
        full = title
        if key is not None:
            net = self.doc.net
            full = f"The arrow {net.nodes[key[1]].name} → {net.nodes[key[2]].name}"
        lab.setToolTip(full + ("\nReference-only arrow: it holds studies and changes no result." if reference else ""))
        count = QLabel(f"{n} stud{'y' if n == 1 else 'ies'}" if n else "none yet")
        count.setProperty("role", "hint")
        items = [lab, count]
        if key is None:
            items.append(None)
        if key is not None:
            closed = key in self.group_closed
            arrow = QToolButton()
            arrow.setArrowType(Qt.ArrowType.RightArrow if closed else Qt.ArrowType.DownArrow)
            arrow.setAutoRaise(True)
            arrow.setFixedSize(18, 18)
            arrow.setStyleSheet("QToolButton { border: none; background: transparent; }")
            arrow.setCursor(Qt.CursorShape.PointingHandCursor)
            arrow.setToolTip("Show or hide the studies of this arrow")
            arrow.clicked.connect(lambda: self.toggle_group(key))
            if n <= 0:
                arrow.hide()                # (never "show" here: it has no parent yet and would be a window for an instant)
            items.insert(0, arrow)
            if self.open_arc is not None:
                items.append(link("Open arrow", lambda: self.open_arc((key[1], key[2])), "Everything this arrow holds"))
            items.append(link("Add", lambda: self.add(key=key), "Add a study about these two nodes"))
        w = row(*items, spacing=6, margins=(0, 4, 0, 0))
        lab.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        w.layout().setStretch(w.layout().indexOf(lab), 1)
        return w

    def count(self):
        """Sources held by the page's own object."""
        h = self.resolver()
        return len(h.sources) if h is not None else 0

    def total(self):
        """Everything listed: own sources plus, on a node, those of its arrows."""
        return sum(len(h.sources) for _k, h, _t in self.groups())

    def _commit(self, label, kind="info"):
        self.doc.commit(label, kind, origin=self if kind == "info" else None)
        self.build()

    def _find(self, uid, key=None):
        h = self.holder(key)
        return h, (h.source_by_uid(uid) if h is not None else None)

    # ---- adding and editing sources
    def _about_choices(self):
        if self.node_id is None or self.node_id not in self.doc.net.nodes:
            return None
        return [(k, t if k is not None else f"{self.doc.net.nodes[self.node_id].name} itself") for k, _h, t in self.groups()]

    def add(self, source: Source | None = None, key=None):
        if self.resolver() is None:
            return
        dlg = SourceDialog(source or Source(), self, "Add source", net=self.doc.net, about=self._about_choices(),
                           about_default=key, node_id=self.node_id)
        if run_dialog(dlg) == QDialog.DialogCode.Accepted:
            self.file_source(dlg.result_source(), dlg.about_keys() or [key], dlg.new_files)

    def add_for(self, where) -> Source | None:
        """A new paper for the number of this very node or arrow: the form offers only what fits there."""
        h = self.resolver()
        if h is None:
            return None
        dlg = SourceDialog(Source(), self, "New paper", net=self.doc.net, node_id=self.node_id, only=P.measures_for(self.doc.net, where))
        if run_dialog(dlg) != QDialog.DialogCode.Accepted:
            return None
        s = dlg.result_source()
        self.file_source(s, [None], dlg.new_files)
        return self.resolver().source_by_uid(s.uid)

    def file_source(self, source: Source, keys, new_files=()):
        """Put a source in every place it is about. Each place gets its own copy, so the number can differ per arrow."""
        net = self.doc.net
        made_arrow = False
        first = True
        for key in keys:
            if key is not None and key[0] == "new" and net.link_between(key[1], key[2]) is not None:
                key = ("arc",) + net.link_between(key[1], key[2]).key       # a tentative link takes the study as it is
            if key is not None and key[0] == "new":
                try:
                    net.add_arc(key[1], key[2], used=False)
                except ModelError as e:
                    self.doc.message.emit(str(e))
                    continue
                made_arrow = True
                key = ("arc", key[1], key[2])
            h = self.holder(key)
            if h is None:
                continue
            s = source if first else Source.from_dict({**source.to_dict(), "uid": new_uid(), "figures": []})
            first = False
            h.sources.append(s)
            for name, data, mime in new_files:
                attach_bytes(net, h, name, data, mime, source=s)
        if not first:
            self._commit("Add source", "structure" if made_arrow else "info")

    def add_direct(self, source: Source):
        h = self.resolver()
        if h is None:
            return
        h.sources.append(source)
        self._commit("Add source")

    def paste(self):
        text = QGuiApplication.clipboard().text().strip()
        if not text:
            if clipboard_files():
                self.attach_dialog(got=clipboard_files())
                return
            self.doc.message.emit("The clipboard has no text. Copy a citation first.")
            return
        self.add(guess_from_text(text))

    def edit(self, uid, key=None):
        h, s = self._find(uid, key)
        if s is None:
            return
        before = s.to_dict()
        dlg = SourceDialog(s, self, "Edit source", net=self.doc.net, files=source_files(h, s))
        if run_dialog(dlg) == QDialog.DialogCode.Accepted:
            new = dlg.result_source()
            h.sources[h.sources.index(s)] = new
            also = same_paper_elsewhere(self.doc.net, before, new)
            if also:
                self.doc.message.emit(f"The same paper is filed in {also} other place{'s' if also != 1 else ''}: what "
                                      "describes the paper itself (citation, year, article type, impact factor, corrections…) was changed "
                                      "there too. Its numbers there were left alone.")
            if dlg.removed:
                for a in h.attachments:
                    if a.uid in dlg.removed:
                        a.source = ""
                new.figures = [u for u in new.figures if u not in dlg.removed]
            for name, data, mime in dlg.new_files:
                attach_bytes(self.doc.net, h, name, data, mime, source=new)
            self._commit("Edit source", "structure" if self._use_again(before, new, key) else "info")

    def _use_again(self, before: dict, new: Source, key) -> bool:
        """The number of the paper in use was corrected on the paper: the calculation follows it."""
        where, net = self.where_of(key), self.doc.net
        if where is None or not new.used or new not in P.selected(net, where) or not P.fits(net, where, new) or all(
                before.get(k, "") == getattr(new, k) for k in ("measure", "value", "ci_low", "ci_high", "equation")):
            return False
        if where[0] == "arc" and net.nodes[where[1]].n != 2:
            self.doc.message.emit("The number was changed on the paper. Select the paper again to use the new number.")
            return False
        try:
            P.pick(net, where, new)
        except ModelError as e:
            self.doc.message.emit(f"The calculation still uses the old number. {e}")
            return False
        self.doc.message.emit("The calculation now uses the corrected number.")
        return True

    def remove(self, uid, key=None):
        h, s = self._find(uid, key)
        if s is None:
            return
        where = self.where_of(key)
        if where is not None and s in P.selected(self.doc.net, where) and s.used:
            P.drop(self.doc.net, where)             # the number stays, without a paper behind it
        h.sources.remove(s)
        for a in h.attachments:          # its pictures stay under Figures, no longer tied to a source
            if a.source == s.uid:
                a.source = ""
        self._commit("Remove source")

    def set_used(self, uid, on, key=None):
        h, s = self._find(uid, key)
        if s is not None and bool(s.used) != on:
            where = self.where_of(key)
            if not on and where is not None and s in P.selected(self.doc.net, where):
                P.drop(self.doc.net, where)
                self._commit("Deselect the paper", "structure")
                return
            s.used = on
            self._commit("Mark source")

    def show_elsewhere(self, uid, key=None):
        h, s = self._find(uid, key)
        if s is None:
            return
        net = self.doc.net
        m = QMenu(self)
        seen = set()
        for where, other in net.cited_elsewhere(s):
            if where in seen:
                continue
            seen.add(where)
            text = net.where_label(where) + (f"    {other.short()}" if other.short() else "")
            act = m.addAction(text)
            act.setData(where)
        chosen = m.exec(QCursor.pos())
        if chosen is not None and chosen.data():
            self.go_to(chosen.data())

    def go_to(self, where):
        from .widgets import bus
        if where[0] == "arc" and self.open_arc is not None:
            self.open_arc((where[1], where[2]))
        else:
            bus.goto.emit(where)

    # ---- pictures and files on a source
    def all_sources(self) -> list:
        return [(key, s) for key, h, _t in self.groups() for s in h.sources]

    def attach_to(self, key, uid, got) -> bool:
        """Attach files ("paths", [...]) or a picture ("image", QImage) to one source."""
        h, s = self._find(uid, key)
        if s is None or not got:
            return False
        if got[0] == "paths":
            added = attach_paths(self.doc, h, got[1], s)
        else:
            k = len(h.attachments) + 1
            added = [attach_bytes(self.doc.net, h, f"picture {k}.png", image_bytes(got[1]), "image/png", source=s)]
        if added:
            self._commit("Add picture or file to a source")
        return bool(added)

    def attach_new(self, got, key=None) -> bool:
        """Make a new source out of dropped files: the file name becomes its title until the citation is typed."""
        h = self.holder(key)
        if h is None or not got:
            return False
        if got[0] == "paths":
            names = [os.path.splitext(os.path.basename(p))[0] for p in got[1] if os.path.isfile(p)]
            if not names:
                return False
            title = names[0] + (f" and {len(names) - 1} more" if len(names) > 1 else "")
        else:
            title = "Picture"
        s = Source(citation=title)
        h.sources.append(s)
        ok = self.attach_to(key, s.uid, got)
        if not ok:
            h.sources.remove(s)
            return False
        self.doc.message.emit("Added as a new source. Double-click it to type the citation and what it reports.")
        return True

    def attach_dialog(self, key=None, uid=None, got=None):
        """Ask for files (unless given) and for the source they belong to (unless given)."""
        if got is None:
            paths, _ = QFileDialog.getOpenFileNames(self, "Add pictures or files", "", FILE_FILTER)
            if not paths:
                return
            got = ("paths", paths)
        if uid is not None:
            self.attach_to(key, uid, got)
            return
        srcs = self.all_sources()
        if not srcs:
            self.attach_new(got)
            return
        if len(srcs) == 1:
            self.attach_to(srcs[0][0], srcs[0][1].uid, got)
            return
        m = QMenu(self)
        m.addSection("Which source does it belong to?")
        for k, s in srcs:
            text = (s.label() + ("    " + s.short() if s.short() else ""))[:70]
            m.addAction(text).setData(("to", k, s.uid))
        m.addSeparator()
        m.addAction("A new source").setData(("new",))
        chosen = m.exec(QCursor.pos())
        if chosen is None or not chosen.data():
            return
        d = chosen.data()
        if d[0] == "to":
            self.attach_to(d[1], d[2], got)
        else:
            self.attach_new(got)

    def _file(self, key, att_uid):
        h = self.holder(key)
        if h is None:
            return None, None
        for a in h.attachments:
            if a.uid == att_uid:
                return h, a
        return h, None

    def open_file(self, key, att_uid):
        _h, a = self._file(key, att_uid)
        if a is not None:
            show_attachment(self.doc, a, self)

    def show_study(self, uid, key=None):
        h, s = self._find(uid, key)
        if s is None:
            return
        w = StudyView(self.doc, h, s, self.doc.net.where_label(self.where_of(key)) if self.where_of(key) else "",
                      edit=True, parent=self)
        run_dialog(w)
        if w.edit_wanted:
            self.edit(uid, key)

    def save_file(self, key, att_uid):
        _h, a = self._file(key, att_uid)
        if a is not None:
            save_attachment_copy(self.doc, a, self)

    def caption_file(self, key, att_uid):
        _h, a = self._file(key, att_uid)
        if a is None:
            return
        t = ask_text(self, "Caption", "What does this show, and where is it from?", a.caption, placeholder="Figure 3, adjusted model")
        if t is not None:
            a.caption = t.strip()
            self._commit("Edit caption")

    def detach_file(self, key, src_uid, att_uid):
        h, a = self._file(key, att_uid)
        if a is None:
            return
        a.source = ""
        s = h.source_by_uid(src_uid)
        if s is not None and att_uid in s.figures:
            s.figures.remove(att_uid)
        self._commit("Take file off a source")

    def remove_file(self, key, att_uid):
        h, a = self._file(key, att_uid)
        if a is None:
            return
        h.attachments.remove(a)
        for s in h.sources:
            if att_uid in s.figures:
                s.figures.remove(att_uid)
        self._commit("Remove file")

    # ---- paste and drop on the tab
    def _card_at(self, pos):
        w = self.childAt(pos)
        while w is not None and not isinstance(w, SourceCard):
            w = w.parentWidget()
        return w

    def keyPressEvent(self, ev):
        if ev.matches(QKeySequence.StandardKey.Paste):
            got = clipboard_files()
            if got:
                card = self._card_at(self.mapFromGlobal(QCursor.pos()))
                if card is not None:
                    self.attach_to(card.key, card.uid, got)
                else:
                    self.attach_dialog(got=got)
            else:
                self.paste()
            return
        super().keyPressEvent(ev)

    def dragEnterEvent(self, ev):
        md = ev.mimeData()
        if md.hasFormat(SOURCE_MIME) or dropped_files(md) or md.hasText():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        md = ev.mimeData()
        if md.hasFormat(SOURCE_MIME):
            h = self.resolver()
            if h is not None and file_sources(h, json.loads(bytes(md.data(SOURCE_MIME)).decode("utf-8"))):
                self._commit("Add source")
            ev.acceptProposedAction()
            return
        got = dropped_files(md)
        if got:
            self.attach_dialog(got=got)
            ev.acceptProposedAction()
        elif md.hasText() and md.text().strip():
            self.add(guess_from_text(md.text()))
            ev.acceptProposedAction()


# ------------------------------------------------------------------ figures and files

_THUMBS: dict = {}          # small pictures made lately, so a page that is opened again is quick


def thumbnail(net, att: Attachment, size: int = 112, network_path: str | None = "") -> QPixmap:
    """A small picture of a file, or a sheet with its ending when it is no picture."""
    if not att.is_image:
        return _thumbnail(net, att, size, network_path)
    key = (att.blob or (network_path, att.path), size, T.PANEL, T.BORDER)
    pm = _THUMBS.pop(key, None)
    if pm is None:
        pm, drawn = _thumbnail(net, att, size, network_path, True)
        if not drawn:
            return pm                   # (its file may turn up later)
    _THUMBS[key] = pm                   # the one used last goes to the end
    while len(_THUMBS) > 800:
        _THUMBS.pop(next(iter(_THUMBS)))
    return pm


def _thumbnail(net, att: Attachment, size: int, network_path: str | None, tell: bool = False):
    pm = QPixmap(size, size)
    pm.fill(QColor(T.PANEL))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    drawn = False
    if att.is_image:
        data = attachment_bytes(net, att, network_path)
        img = QImage()
        if data and img.loadFromData(data):
            sc = img.scaled(size - 2, size - 2, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            x, y = (size - sc.width()) // 2, (size - sc.height()) // 2
            p.drawImage(x, y, sc)
            p.setPen(QColor(T.BORDER))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(x, y, sc.width() - 1, sc.height() - 1)
            drawn = True
    if not drawn:
        ext = (os.path.splitext(att.name)[1][1:] or "file").upper()[:5]
        p.setPen(QColor(T.BORDER_STRONG))
        p.setBrush(QColor(T.PANEL))
        p.drawRoundedRect(size * 0.26, size * 0.14, size * 0.48, size * 0.62, 5, 5)
        p.setPen(QColor(T.TEXT_2))
        p.setFont(T.font(9, True))
        p.drawText(0, 0, size, int(size * 0.9), Qt.AlignmentFlag.AlignCenter, ext)
    p.end()
    return (pm, drawn) if tell else pm


class ImageViewer(QDialog):
    def __init__(self, pixmap: QPixmap, title: str, caption: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.pm = pixmap
        self.label = QLabel()
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setStyleSheet("background: #2A2E35;")
        sa = QScrollArea()
        sa.setWidget(self.label)
        sa.setWidgetResizable(True)
        lay.addWidget(sa, 1)
        if caption:
            c = QLabel(caption)
            c.setWordWrap(True)
            c.setContentsMargins(12, 8, 12, 8)
            lay.addWidget(c)
        screen = QGuiApplication.primaryScreen().availableGeometry()
        w = min(int(screen.width() * 0.8), max(480, pixmap.width() + 40))
        h = min(int(screen.height() * 0.8), max(360, pixmap.height() + 80))
        self.resize(w, h)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        avail = self.size() - QSize(24, 70)
        if self.pm.width() > avail.width() or self.pm.height() > avail.height():
            self.label.setPixmap(self.pm.scaled(avail, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        else:
            self.label.setPixmap(self.pm)


class FiguresTab(QWidget):
    def __init__(self, doc, resolver, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.resolver = resolver
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(8)
        lay.addWidget(row(button("Add file", self.add_files, icon="plus"),
                          button("Paste", self.paste, tip="Paste an image or files from the clipboard (Ctrl+V)"),
                          None, HelpButton("figures")))
        self.list = QListWidget()
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setIconSize(QSize(112, 112))
        self.list.setGridSize(QSize(132, 156))
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setWordWrap(True)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.itemDoubleClicked.connect(lambda it: self.open(it.data(Qt.ItemDataRole.UserRole)))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.list, 1)
        self.empty = hint("Paste a screenshot, or drop a file here")
        lay.addWidget(self.empty)
        # pictures are read as they come into view: a node can hold hundreds
        self.waiting: dict = {}
        self.timer = QTimer(self)
        self.timer.setInterval(0)
        self.timer.timeout.connect(self._load_some)
        self.list.verticalScrollBar().valueChanged.connect(self._wake)
        self.list.viewport().installEventFilter(self)
        self.build()

    def eventFilter(self, obj, ev):
        if ev.type() in (ev.Type.Resize, ev.Type.Show):
            self._wake()
        return super().eventFilter(obj, ev)

    def _wake(self, *_):
        if self.waiting and not self.timer.isActive():
            self.timer.start()

    def _load_some(self):
        """Read the pictures in view, for at most a blink at a time; stop when all that is in view is there."""
        if not self.list.isVisible():
            self.timer.stop()
            return
        view = self.list.viewport().rect().adjusted(0, -160, 0, 320)
        end = time.monotonic() + 0.03
        for uid, (it, a) in list(self.waiting.items()):
            if self.list.visualItemRect(it).intersects(view):
                del self.waiting[uid]
                it.setIcon(QIcon(thumbnail(self.doc.net, a, network_path=self.doc.path)))
                if time.monotonic() > end:
                    return
        self.timer.stop()

    def build(self):
        self.waiting = {}
        self.list.clear()
        h = self.resolver()
        if h is None:
            return
        blank = QPixmap(112, 112)
        blank.fill(QColor(T.PANEL))
        blank = QIcon(blank)
        named = {s.uid: s for s in h.sources}
        used = {s.uid for s in h.sources if s.used}
        # what can be looked at comes first, and among that the pictures of the study in use
        for a in sorted(h.attachments, key=lambda a: (not a.is_image, a.source not in used)):
            whose = named[a.source].label() + "\n" if a.source in named else ""
            it = QListWidgetItem(blank, whose + (a.caption or a.name))
            self.waiting[a.uid] = (it, a)
            it.setData(Qt.ItemDataRole.UserRole, a.uid)
            tip = a.name + ("\n" + a.caption if a.caption else "")
            tip += "\nLinked file: " + a.path if a.path and not a.blob else ""
            src = named.get(a.source)
            if src is not None:
                tip += "\nBelongs to the source: " + src.label()
            it.setToolTip(tip)
            self.list.addItem(it)
        self.empty.setVisible(not h.attachments)
        self.list.setVisible(bool(h.attachments))
        self._wake()

    def count(self):
        h = self.resolver()
        return len(h.attachments) if h is not None else 0

    def _find(self, uid):
        h = self.resolver()
        if h is None:
            return None, None
        for a in h.attachments:
            if a.uid == uid:
                return h, a
        return h, None

    def _commit(self, label):
        self.doc.commit(label, "info", origin=self)
        self.build()

    # ---- adding
    def add_bytes(self, name: str, data: bytes, mime: str = "", caption: str = ""):
        h = self.resolver()
        if h is None:
            return
        attach_bytes(self.doc.net, h, name, data, mime, caption)

    def add_paths(self, paths):
        h = self.resolver()
        if h is None:
            return
        if attach_paths(self.doc, h, paths):
            self._commit("Add file")

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add figures or files", "", FILE_FILTER)
        self.add_paths(paths)

    def add_image(self, img: QImage, name: str = "figure.png"):
        self.add_bytes(name, image_bytes(img), "image/png")
        self._commit("Paste figure")

    def paste(self) -> bool:
        md = QGuiApplication.clipboard().mimeData()
        if md is None:
            return False
        if md.hasUrls() and any(u.isLocalFile() for u in md.urls()):
            self.add_paths([u.toLocalFile() for u in md.urls() if u.isLocalFile()])
            return True
        if md.hasImage():
            img = QGuiApplication.clipboard().image()
            if not img.isNull():
                h = self.resolver()
                k = len(h.attachments) + 1 if h is not None else 1
                self.add_image(img, f"figure {k}.png")
                return True
        self.doc.message.emit("The clipboard has no image or file. Copy a screenshot first.")
        return False

    # ---- acting on one
    def open(self, uid):
        h, a = self._find(uid)
        if a is not None:
            show_attachment(self.doc, a, self)

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        m = QMenu(self)
        if it is not None:
            uid = it.data(Qt.ItemDataRole.UserRole)
            m.addAction("Open", lambda: self.open(uid))
            m.addAction("Caption…", lambda: self.caption(uid))
            m.addAction("Save a copy…", lambda: self.save_as(uid))
            m.addSeparator()
            m.addAction("Remove", lambda: self.remove([i.data(Qt.ItemDataRole.UserRole) for i in self.list.selectedItems()] or [uid]))
        else:
            m.addAction("Add file…", self.add_files)
            m.addAction("Paste", self.paste)
        m.exec(self.list.mapToGlobal(pos))

    def caption(self, uid):
        h, a = self._find(uid)
        if a is None:
            return
        t = ask_text(self, "Caption", "What does this show, and where is it from?", a.caption, placeholder="Figure 3, adjusted model")
        if t is not None:
            a.caption = t.strip()
            self._commit("Edit caption")

    def save_as(self, uid):
        h, a = self._find(uid)
        if a is not None:
            save_attachment_copy(self.doc, a, self)

    def remove(self, uids):
        h = self.resolver()
        if h is None:
            return
        gone = set(uids)
        h.attachments = [a for a in h.attachments if a.uid not in gone]
        for src in h.sources:
            src.figures = [u for u in src.figures if u not in gone]
        self._commit("Remove file")

    def keyPressEvent(self, ev):
        from PySide6.QtGui import QKeySequence
        if ev.matches(QKeySequence.StandardKey.Paste):
            self.paste()
        elif ev.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.list.selectedItems():
            self.remove([i.data(Qt.ItemDataRole.UserRole) for i in self.list.selectedItems()])
        else:
            super().keyPressEvent(ev)

    def dragEnterEvent(self, ev):
        if dropped_files(ev.mimeData()):
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        got = dropped_files(ev.mimeData())
        if not got:
            return
        if got[0] == "paths":
            self.add_paths(got[1])
        else:
            self.add_image(got[1])
        ev.acceptProposedAction()


# ------------------------------------------------------------------ notes, tags, custom fields

class NotesTab(QWidget):
    def __init__(self, doc, resolver, node_fields: bool = False, describe: bool = True, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.resolver = resolver
        self._loading = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        outer.addWidget(sa)
        w = QWidget()
        sa.setWidget(w)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(6)
        self.description = TextBox(height=46, placeholder="What this means, in a sentence (shown as a tooltip)")
        self.description.committed.connect(lambda t: self._set("description", t.strip(), "Edit description"))
        if describe:            # an arrow's description sits on its Relationship tab instead
            lay.addWidget(heading("Description", "notes"))
            lay.addWidget(self.description)
        lay.addWidget(heading("Notes", None if describe else "notes"))
        self.notes = TextBox(height=96, placeholder="Definitions, caveats, things to check")
        self.notes.committed.connect(lambda t: self._set("notes", t, "Edit notes"))
        lay.addWidget(self.notes)
        lay.addWidget(heading("Tags"))
        self.tags = TagBar()
        self.tags.changed.connect(lambda tags: self._set("tags", list(tags), "Edit tags"))
        lay.addWidget(self.tags)
        form = QFormLayout()
        form.setContentsMargins(0, 6, 0, 0)
        form.setHorizontalSpacing(10)
        self.status = QComboBox()
        for s in STATUSES:
            self.status.addItem(s.capitalize() if s else "Not set", s)
        self.status.activated.connect(lambda _i: self._set("status", self.status.currentData(), "Set status"))
        form.addRow("Status", self.status)
        self.grade = QComboBox()
        self.grade.setEditable(True)
        self.grade.addItems(GRADES)
        self.grade.lineEdit().setPlaceholderText("Your rating of the evidence")
        self.grade.lineEdit().editingFinished.connect(lambda: self._set("grade", self.grade.currentText().strip(), "Set evidence grade"))
        self.grade.activated.connect(lambda _i: self._set("grade", self.grade.currentText().strip(), "Set evidence grade"))
        form.addRow("Evidence grade", self.grade)
        self.icd = None
        if node_fields:
            self.icd = QLineEdit()
            self.icd.setPlaceholderText("optional")
            self.icd.setToolTip("A code from any classification you use: a part number, a category code, an ICD-10 code.")
            self.icd.editingFinished.connect(lambda: self._set("icd10", self.icd.text().strip(), "Set code"))
            form.addRow("Code", self.icd)
        lay.addLayout(form)
        lay.addWidget(heading("Your own fields", extra=[tool("plus", "Add a field", self._add_field, size=15),
                                                        tool("minus", "Remove the selected field", self._remove_field, size=15)]))
        self.custom = QTableWidget(0, 2)
        self.custom.setHorizontalHeaderLabels(["Name", "Value"])
        self.custom.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.custom.horizontalHeader().setStretchLastSection(True)
        self.custom.verticalHeader().hide()
        self.custom.verticalHeader().setDefaultSectionSize(25)
        self.custom.itemChanged.connect(self._custom_changed)
        lay.addWidget(self.custom)
        lay.addStretch(1)
        self.build()

    def build(self):
        h = self.resolver()
        if h is None:
            return
        self._loading = True
        self.description.set_text(h.description)
        self.notes.set_text(h.notes)
        net = self.doc.net
        self.tags.set_tags(h.tags, net.tag_color, net.all_tags())
        i = self.status.findData(h.status)
        self.status.setCurrentIndex(max(0, i))
        self.grade.setCurrentText(h.grade)
        if self.icd is not None:
            self.icd.setText(getattr(h, "icd10", ""))
        self.custom.setRowCount(len(h.custom))
        for r, (k, v) in enumerate(h.custom.items()):
            self.custom.setItem(r, 0, QTableWidgetItem(k))
            self.custom.setItem(r, 1, QTableWidgetItem(str(v)))
        self.custom.setFixedHeight(self.custom.horizontalHeader().sizeHint().height() + 25 * max(2, len(h.custom)) + 6)
        self._loading = False

    def _set(self, attr, value, label):
        h = self.resolver()
        if h is None or self._loading or getattr(h, attr, None) == value:
            return
        setattr(h, attr, value)
        self.doc.commit(label, "info", origin=self)
        if attr == "tags":
            self.build()

    def _custom_changed(self, _item):
        if self._loading:
            return
        h = self.resolver()
        if h is None:
            return
        new = {}
        for r in range(self.custom.rowCount()):
            k = self.custom.item(r, 0).text().strip() if self.custom.item(r, 0) else ""
            v = self.custom.item(r, 1).text() if self.custom.item(r, 1) else ""
            if k:
                new[k] = v
        if new != h.custom:
            h.custom = new
            self.doc.commit("Edit custom field", "info", origin=self)

    def _add_field(self):
        h = self.resolver()
        if h is None:
            return
        name = ask_text(self, "Add a field", "Name of the field (for example Reviewer, Data source, Last checked):")
        if name and name.strip():
            h.custom.setdefault(name.strip(), "")
            self.doc.commit("Add custom field", "info", origin=self)
            self.build()
            self.custom.setCurrentCell(self.custom.rowCount() - 1, 1)
            self.custom.editItem(self.custom.item(self.custom.rowCount() - 1, 1))

    def _remove_field(self):
        h = self.resolver()
        r = self.custom.currentRow()
        if h is None or r < 0 or self.custom.item(r, 0) is None:
            return
        h.custom.pop(self.custom.item(r, 0).text(), None)
        self.doc.commit("Remove custom field", "info", origin=self)
        self.build()
