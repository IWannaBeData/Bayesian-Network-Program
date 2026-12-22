"""The guide panel: a searchable index of short explainer pages, opened by every "?" button."""
from __future__ import annotations

import html
import re

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QTextBrowser, QVBoxLayout, QWidget

from . import theme as T
from .guide_text import BY_ID, GROUPS, TOPICS
from .widgets import bus, tool

def _css() -> str:
    return f"""
body {{ color: {T.TEXT}; font-size: 9.5pt; }}
h2 {{ font-size: 13pt; font-weight: 600; margin-bottom: 2px; }}
h3 {{ font-size: 9pt; font-weight: 600; color: {T.TEXT_3}; margin-top: 16px; margin-bottom: 2px; }}
p {{ margin-top: 7px; margin-bottom: 7px; line-height: 135%; }}
li {{ margin-bottom: 4px; }}
a {{ color: {T.ACCENT_DARK}; text-decoration: none; }}
code {{ font-family: 'Cascadia Mono', Consolas, 'DejaVu Sans Mono', monospace; font-size: 9pt; color: {T.CODE}; }}
.sum {{ color: {T.TEXT_2}; }}
.crumb {{ color: {T.TEXT_3}; font-size: 8.5pt; }}
"""


def _strip(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", text))


class GuidePanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        bar = QWidget()
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(8, 8, 8, 8)
        hb.setSpacing(6)
        self.back_btn = tool("home", "All guide pages", self.show_index)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search the guide")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self.show_index())
        hb.addWidget(self.back_btn)
        hb.addWidget(self.search, 1)
        lay.addWidget(bar)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.setFrameShape(QTextBrowser.Shape.NoFrame)
        self.view.document().setDefaultStyleSheet(_css())
        self.view.document().setDocumentMargin(14)
        self.view.anchorClicked.connect(self._clicked)
        self.view.setStyleSheet(f"QTextBrowser {{ background: {T.PANEL}; border: 0; border-top: 1px solid {T.BORDER}; border-radius: 0; }}")
        lay.addWidget(self.view, 1)
        self.current = ""
        self.show_index()

    def look_changed(self):
        """Write the open page again in the colors in use now, at the same place."""
        at = self.view.verticalScrollBar().value()
        self.view.document().setDefaultStyleSheet(_css())
        self.show_topic(self.current) if self.current else self.show_index()
        self.view.verticalScrollBar().setValue(at)

    # ---- pages
    def show_index(self):
        q = self.search.text().strip().lower()
        self.current = ""
        parts = []
        if not q:
            parts.append("<h2>Guide</h2><p class='sum'>Short explanations of everything in the app, each with an example. "
                         "Every “?” button opens the matching page.</p>")
        hits = 0
        for g in GROUPS:
            rows = []
            for tid, group, title, summ, body, _demo, _lab in TOPICS:
                if group != g:
                    continue
                if q and not all(w in (title + " " + summ + " " + _strip(body)).lower() for w in q.split()):
                    continue
                rows.append(f"<p style='margin-top:5px; margin-bottom:5px'><a href='topic:{tid}'><b>{html.escape(title)}</b></a>"
                            f"<br><span class='sum'>{html.escape(summ)}</span></p>")
            if rows:
                hits += len(rows)
                parts.append(f"<h3>{html.escape(g.upper())}</h3>" + "".join(rows))
        if q and not hits:
            parts.append(f"<p class='sum'>Nothing in the guide matches “{html.escape(q)}”.</p>")
        self.view.setHtml("<body>" + "".join(parts) + "</body>")

    def show_topic(self, tid: str):
        t = BY_ID.get(tid)
        if t is None:
            self.show_index()
            return
        tid, group, title, summ, body, demo, demo_label = t
        self.current = tid
        idx = [x[0] for x in TOPICS].index(tid)
        nxt = TOPICS[idx + 1] if idx + 1 < len(TOPICS) else None
        parts = [f"<p class='crumb'><a href='index:'>Guide</a> &nbsp;›&nbsp; {html.escape(group)}</p>",
                 f"<h2>{html.escape(title)}</h2>", f"<p class='sum'>{html.escape(summ)}</p>", body]
        if demo:
            parts.append(f"<p><a href='demo:{demo}'><b>▶ {html.escape(demo_label or 'Show me')}</b></a>"
                         "<span class='sum'> &nbsp;opens an example in a new window, your work is not touched</span></p>")
        if nxt:
            parts.append(f"<p class='crumb' style='margin-top:18px'>Next: <a href='topic:{nxt[0]}'>{html.escape(nxt[2])}</a></p>")
        page = "".join(parts)
        for written, token in (("#EEF3FD", T.ACCENT_SOFT), ("#F1F3F6", T.TRACK), ("#FBF0DE", T.EVIDENCE_SOFT)):
            page = page.replace(f'bgcolor="{written}"', f'bgcolor="{token}"')
        self.view.setHtml("<body>" + page + "</body>")
        self.view.verticalScrollBar().setValue(0)

    def _clicked(self, url: QUrl):
        s = url.toString()
        if s.startswith("topic:"):
            self.show_topic(s[6:])
        elif s.startswith("index:"):
            self.search.clear()
            self.show_index()
        elif s.startswith("demo:"):
            bus.demo.emit(s[5:])
