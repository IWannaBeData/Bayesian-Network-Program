"""Everything about one study in one window: the number, both quotes and where they are, the pictures with
their captions, the paper's PDF, and every other field that is filled in. For reading; Edit opens the form."""
from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QDialog, QGridLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from ..core import medical as MD
from ..core import ranking as RK
from ..core.model import Source
from . import theme as T
from .widgets import button, heading, hint, row, warn

PICTURE_WIDTH = 640

FACTS = [("Article type", "study_type"), ("Journal", "journal"), ("Journal impact factor", "impact_factor"), ("Impact factor, an estimate", "impact_estimate"),
         ("Number of citations", "citations"), ("Publication year", "year"), ("Corrections/retractions", "corrections"),
         ("Correction notice", "correction_note"), ("My rank", "rank"), ("Why this one", "why"), ("Compared with", "comparator"),
         ("Adjusted for", "adjustment"), ("Mediated for", "mediated"), ("Not mediated for", "not_mediated"), ("p", "p_value"), ("Population", "population"), ("N", "n"),
         ("Setting", "setting"), ("Follow-up", "followup"), ("DOI", "doi"), ("PMID", "pmid"), ("Link", "url"),
         ("Paper ID", "paper_id"), ("Row ID", "row_id")]


def _text(text: str, style: str = "") -> QLabel:
    lab = QLabel(text)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setWordWrap(True)
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if style:
        lab.setStyleSheet(style)
    return lab


def _quote(text: str) -> QLabel:
    return _text(text, f"font-style: italic; border-left: 2px solid {T.BORDER_STRONG}; padding-left: 9px;")


class Picture(QLabel):
    """A picture as wide as fits. Click to see it at full size."""

    def __init__(self, pixmap: QPixmap, open_):
        super().__init__()
        self._open = open_
        if pixmap.width() > PICTURE_WIDTH:
            pixmap = pixmap.scaledToWidth(PICTURE_WIDTH, Qt.TransformationMode.SmoothTransformation)
        self.setPixmap(pixmap)
        self.setFixedSize(pixmap.size())
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to see it at full size")
        self.setStyleSheet(f"border: 1px solid {T.BORDER};")

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self.rect().contains(ev.position().toPoint()):
            self._open()


class StudyView(QDialog):
    def __init__(self, doc, holder, src: Source, place: str = "", edit=None, parent=None, use: str = ""):
        """`use`: what its number is used for, where that is not what the network of the study says."""
        super().__init__(parent)
        from .infotabs import attachment_bytes, show_attachment, source_files
        self.setWindowTitle(src.label())
        self.edit_wanted = False
        outer = QVBoxLayout(self)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setSpacing(7)
        lay.addWidget(_text(src.citation or src.label(), "font-size: 11pt; font-weight: 600;"))
        if place:
            lay.addWidget(hint(place))
        state = RK.correction_state(src.corrections)
        if state in ("Retracted", "Expression of concern", "Corrected"):
            word = "This paper was retracted." if state == "Retracted" else "The journal published an expression of concern " \
                "about this paper." if state == "Expression of concern" else "This paper was corrected."
            lay.addWidget(warn(word + (f" {src.correction_note}" if src.correction_note else "")))
        files = source_files(holder, src) if holder is not None else []
        self.pdfs = [a for a in files if a.is_pdf]
        btns = [button(open_label(a, self.pdfs), lambda _=False, a=a: show_attachment(doc, a, self), tip=a.path or a.name)
                for a in self.pdfs]
        if src.link():
            btns.append(button("Open the paper online", lambda: QDesktopServices.openUrl(QUrl(src.link())), tip=src.link()))
        if btns:
            lay.addWidget(row(*btns, None))
        if src.short():
            lay.addWidget(heading("What it reports"))
            lay.addWidget(_text(src.short() + (f"   p = {src.p_value}" if src.p_value[:1].isdigit() or src.p_value[:1] == "."
                                               else f"   p {src.p_value}" if src.p_value else ""), "font-size: 11pt;"))
            lay.addWidget(hint(use or ("Used in the model" if src.used else "Kept for reference, not used in the model")))
        if src.quote or src.location:
            lay.addWidget(heading("Quote"))
            if src.quote:
                lay.addWidget(_quote(src.quote))
            if src.location:
                lay.addWidget(hint("Where: " + src.location))
        if src.long_quote:
            lay.addWidget(heading("Longer quote"))
            lay.addWidget(_quote(src.long_quote))
        if src.methods:
            lay.addWidget(heading("Methods section"))
            lay.addWidget(_quote(src.methods))
        others = [a for a in files if not a.is_pdf]
        if others:
            lay.addWidget(heading("Pictures and files"))
        self.pictures = 0
        for a in others:
            pm = QPixmap()
            data = attachment_bytes(doc.net, a, doc.path) if a.is_image else None

            def open_(a=a):
                show_attachment(doc, a, self)
            if data and pm.loadFromData(data):
                lay.addWidget(Picture(pm, open_))
                self.pictures += 1
                if a.caption or a.name:
                    lay.addWidget(_text(a.caption or a.name, f"color: {T.TEXT_2};"))
            else:
                lay.addWidget(row(button(f"Open {a.name}", lambda _=False, f=open_: f()), None))
                if a.caption:
                    lay.addWidget(_text(a.caption, f"color: {T.TEXT_2};"))
        about = MD.study_kind(src, doc.net, holder)
        facts = ([("Type", about)] if about else []) + [(t, getattr(src, k)) for t, k in FACTS if getattr(src, k)] + [(k, v) for k, v in src.custom.items() if v]
        if facts:
            lay.addWidget(heading("About the study"))
            box = QWidget()
            g = QGridLayout(box)
            g.setContentsMargins(0, 0, 0, 0)
            g.setHorizontalSpacing(14)
            g.setColumnStretch(1, 1)
            for i, (t, v) in enumerate(facts):
                lab = _text(str(t), f"color: {T.TEXT_2};")
                lab.setWordWrap(False)
                g.addWidget(lab, i, 0, Qt.AlignmentFlag.AlignTop)
                g.addWidget(_text(str(v)), i, 1)
            lay.addWidget(box)
        if src.notes:
            lay.addWidget(heading("Notes"))
            lay.addWidget(_text(src.notes))
        lay.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(body)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(area, 1)
        self.b_edit = button("Edit…", self._edit)
        close = button("Close", self.accept, primary=True)
        outer.addWidget(row(self.b_edit if edit is not None else None, None, close))
        scr = self.screen().availableGeometry()
        self.resize(min(PICTURE_WIDTH + 80, scr.width() - 40), min(760, scr.height() - 80))

    def _edit(self):
        self.edit_wanted = True
        self.accept()


def open_label(a, pdfs) -> str:
    return "Open PDF" if len(pdfs) == 1 else f"Open {a.name}"
