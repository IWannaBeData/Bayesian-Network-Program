"""The Playground: where a network is thought through before any number is in it.

One page of logic (core/logic.py) on a surface that stays quick with tens of thousands of nodes (field.py), a slim bar over
it and a card for what is selected (playcard.py). The rest of the window steps aside while it is open. When the logic is
settled the page is locked and the real numbers are brought in (core/bring.py): from the network the page was made from, or
from a file of papers that connections were picked from (playpapers.py). A network that was opened is never changed by it."""
from __future__ import annotations

import os
from types import SimpleNamespace

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QMenu, QMessageBox, QSizePolicy, QToolBar, QToolButton, QVBoxLayout, QWidget

from ..core import bring as BR
from ..core import gaps as G
from ..core import medical as MD
from ..core import onepaper as OP
from ..core import overlap as O
from ..core import places
from ..core.find import YES
from ..core.logic import BOX_H, BOX_W, Logic, LogicError, norm, read_text
from ..core.model import Network
from . import theme as T
from .charts import pct
from .document import settings, start_folder
from .field import NAMES, Field
from .isolate import _number, outcome_state
from .playcard import CARD, Choices, Details, NameField, plural, swatch
from .playpapers import PaperList, stamp, whom
from .widgets import ask_text, button, confirm, info, no_flag, run_dialog, show_words

WIDE, SLIM, LEAST = 240, 170, 60        # the field for names: beside commands with their words, beside their signs alone, in a very narrow window
MANY = 38                               # more nodes than two columns hold: put on an empty page at once, they stand by type
FILES = "Networks and workbooks (*.dwm *.xlsx *.xlsm *.csv);;All files (*)"
ADD = "Add or find:  A, B > C"


class PlayView(QWidget):
    settled = Signal()                  # everything beside the page shows what is on it now

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.setObjectName("playground")
        self.field = Field(Logic())
        self.stage = self.field         # what the card and the messages lie over
        self.choices = Choices(self)
        self._ideas = {}
        self._called = None             # {name: boxes of the network}, once it is asked for
        self._own = None                # the window with the page made from this file of papers
        self._later = QTimer(self)      # after any number of edits and selections, everything beside the page is filled once
        self._later.setSingleShot(True)
        self._later.setInterval(0)
        self._later.timeout.connect(self.settle)
        self._build_actions()
        self.bar = self._build_bar()
        self.papers = PaperList(self)
        self.card = Details(self)
        self.field.beside = CARD + 24
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.bar)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self.papers)
        body.addWidget(self.field, 1)
        lay.addLayout(body, 1)
        self.card.raise_()
        f = self.field
        f.picked.connect(self._soon)
        f.edited.connect(self._edited)
        f.said.connect(self.say)
        f.gone.connect(lambda text: self.say(text, ("Undo", f.undo)))
        f.asked.connect(self.menu_at)
        f.installEventFilter(self)
        self._doc = None

    @property
    def page(self) -> Logic:
        return self.field.page

    @property
    def doc(self):
        return self.main.doc

    @property
    def numbers(self) -> bool:
        """Do the real numbers show? Only on a locked page that says what it said when they came in, with the papers that were
        picked then: they are the numbers of that page and of no other."""
        p, x = self.page, self.page.extra
        return p.locked_all and bool(self.doc.net.nodes) and x.get("numbers") == p.mark() and x.get("picks", []) == x.get("applied", [])

    # ------------------------------------------------------------ commands and the bar
    def _act(self, text, slot, keys="", icon="", tip="", checkable=False) -> QAction:
        a = QAction(text, self)
        if icon:
            a.setIcon(T.icon(icon, T.CHROME_TEXT, 18))
            a.setIconVisibleInMenu(False)
        keys = [keys] if isinstance(keys, str) else keys
        if keys and keys[0]:
            a.setShortcuts([QKeySequence(k) for k in keys])
        a.setToolTip((tip or text) + (f"  ({QKeySequence(keys[0]).toString()})" if keys and keys[0] else ""))
        a.setCheckable(checkable)
        a.triggered.connect(no_flag(slot))
        self.addAction(a)
        return a

    def _build_actions(self):
        A_, f, main = self._act, self.field, self.main
        self.a_back = A_("Network", self.leave, "Ctrl+P", "left", "Back to the network with its numbers")
        self.a_undo = A_("Undo", f.undo, "Ctrl+Z", "undo")
        self.a_redo = A_("Redo", f.redo, ("Ctrl+Y", "Ctrl+Shift+Z"), "redo")
        self.a_known = A_("Known confounder", lambda: f.start_trio(True), "", "trio",
                          "A third thing that leads to both ends of an arrow, so it can make them go together.\n"
                          "Click this, then the arrow, then the third thing.")
        self.a_maybe = A_("Suspected confounder", lambda: f.start_trio(False), "", "trio_maybe",
                          "The same, but nobody has shown it yet: a dashed triangle.\nIt is kept, and never counts in a calculation.")
        self.a_tidy = A_("Tidy", self.tidy, "Ctrl+L", "layout", "Everything from left to right, the way the arrows point")
        self.a_fit = A_("Show everything", self.fit, "", "fit", "The whole page  (F)")
        self.a_type = A_("By type", self.by_type, "", "grid", "Put the nodes of each type in a frame of their own", True)
        self.a_papers = A_("Papers", self.show_list, "", "quote", "Pick connections from a file of papers", True)
        self.a_lock = A_("Lock", self.lock, "", "lock", "The logic is settled: nothing changes until you unlock it")
        self.a_find = A_("Find or add", self.start_typing, ("Ctrl+F", "Ctrl+K"))
        self.a_all = A_("Select all", self.select_all, "Ctrl+A")
        self.a_group = A_("Group", self.group, "Ctrl+G")
        self.a_ungroup = A_("Ungroup", self.ungroup, "Ctrl+Shift+G")
        self.a_isolate = A_("Isolate", self.isolate, "Ctrl+I")
        self.a_paste = A_("Paste names", self.paste, "Ctrl+V")
        self.a_copy = A_("Copy names", self.copy, "Ctrl+C")
        self.a_list = A_("Type a list of names…", self.type_list)
        self.a_new = A_("New empty page", self.new_page, "Ctrl+N")
        self.a_open = A_("Open…", self.open_other, "Ctrl+O")
        self.a_save = A_("Save", main.save, "Ctrl+S")
        self.a_save_as = A_("Save as…", main.save_as, "Ctrl+Shift+S")
        self.a_again = A_("Start again from the network", self.start_again)
        self.a_picture = A_("Save a picture…", self.picture)
        self.a_guide = A_("Guide", lambda: main.show_guide("playground"), "F1")
        self.a_close = A_("Close window", main.close, "Ctrl+W")

    def _build_bar(self) -> QToolBar:
        tb = QToolBar(self)
        tb.setObjectName("playBar")
        tb.setMovable(False)
        tb.setIconSize(QSize(18, 18))
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        tb.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self._worded = []

        def put(a, words=True):
            tb.addAction(a)
            if words:
                self._worded.append(tb.widgetForAction(a))
        put(self.a_back)
        tb.addSeparator()
        put(self.a_undo, False)
        put(self.a_redo, False)
        self.name = NameField(self, ADD, self._typed, self._go_to,
                              "A name adds a node. Commas add several, and > draws arrows:  Heavy traffic, Storm > Late delivery\n"
                              "A name that is on the page already takes you to it.  (Ctrl+F)")
        self.name.setMinimumWidth(LEAST)
        self.name.wish = 460
        self.name.setMaximumWidth(460)
        self.name.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        gap = QWidget()
        gap.setFixedWidth(6)
        tb.addWidget(gap)
        tb.addWidget(self.name)
        tb.addSeparator()
        put(self.a_known)
        put(self.a_maybe)
        tb.addSeparator()
        put(self.a_tidy)
        put(self.a_type)
        put(self.a_fit, False)
        tb.addSeparator()
        put(self.a_papers)
        rest = QWidget()
        rest.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(rest)
        put(self.a_lock)
        self.b_bring = button("Bring in the real numbers", self.bring, primary=True,
                              tip="Make the network from this page, with the number of a paper on every arrow that has one")
        self._bring_shown = tb.addWidget(self.b_bring)
        self.b_more = QToolButton()
        self.b_more.setIcon(T.icon("more", T.CHROME_TEXT, 18))
        self.b_more.setToolTip("More")
        self.b_more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu = QMenu(self.b_more)
        self.menu.aboutToShow.connect(self._fill_menu)
        self.b_more.setMenu(self.menu)
        tb.addWidget(self.b_more)
        self._roomy = self._needs = None
        return tb

    def _fill_menu(self):
        m, page = self.menu, self.page
        m.clear()
        m.addActions([self.a_new, self.a_open, self.a_save, self.a_save_as])
        m.addSeparator()
        if not page.locked_all:
            m.addAction(self.a_list)
        if page.groups_on():
            m.addAction("Fold every group", lambda: self.fold_all(True))
            m.addAction("Open every group", lambda: self.fold_all(False))
        m.addActions([self.a_all, self.a_picture])
        if self.doc.net.nodes and page.came is not None:
            m.addSeparator()
            m.addAction(self.a_again)
        m.addSeparator()
        m.addAction(self.a_guide)

    def _bar_needs(self) -> tuple[int, int]:
        """How wide the bar is beside the field for names: with the words of its commands, and with their signs alone. Counted
        as it is on a locked page, where it is fullest, so locking changes nothing else on it."""
        tb, name, lock = self.bar, self.name, self.bar.widgetForAction(self.a_lock)
        tb.ensurePolished()
        more = 0 if self._bring_shown.isVisible() else self.b_bring.sizeHint().width() + tb.layout().spacing()
        letters = lock.fontMetrics().horizontalAdvance
        needs = []
        for words in (True, False):
            show_words(self._worded, words)
            field = max(min(max(name.sizeHint().width(), name.minimumSizeHint().width()), name.maximumWidth()), name.minimumWidth())
            needs.append(tb.sizeHint().width() - field + more + (letters("Unlock") - letters(lock.text()) if words else 0))
        self._roomy = False
        return tuple(needs)

    def _fit_bar(self):
        """What does not fit on a tool bar goes out of sight behind its end, and there stand Lock and the real numbers. So the
        commands show their words only where there is room for all of it, and after that the field for names gives way."""
        if self._needs is None:
            self._needs = self._bar_needs()
        words, signs = (self.width() - need for need in self._needs)
        if self._roomy != (words >= WIDE):
            self._roomy = words >= WIDE
            show_words(self._worded, self._roomy)
        self.name.setMinimumWidth(WIDE if self._roomy else max(LEAST, min(SLIM, signs)))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit_bar()

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if ev.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            QTimer.singleShot(0, self._measure_again)

    def _measure_again(self):
        self._needs = None
        self._fit_bar()

    def eventFilter(self, obj, ev):
        if obj is self.field and ev.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            QTimer.singleShot(0, self.card.fit)
        return False

    # ------------------------------------------------------------ coming and going
    def enter(self):
        """Show the page that belongs to the network of this window; without one, make it. A file that is only a list of
        papers gets an empty page in a window of its own, with the list beside it."""
        doc, net = self.doc, self.doc.net
        if doc.play is None and BR.only_papers(net):
            self._page_beside(net)
            return
        came = 0
        if doc.play is None or not len(doc.play) and net.nodes and not doc.play.extra.get("papers"):
            doc.play = BR.to_page(net) if net.nodes else Logic(net.name)
            doc.play_kept()
        elif not BR.only_papers(net):
            had = doc.play.extra.get("numbers") == doc.play.mark()
            came = BR.follow(doc.play, net)
            if came and had:                    # what came is in the network already, so its numbers are still those of the page
                doc.play.extra["numbers"] = doc.play.mark()
        self.use(doc.play)
        self.main.stage.setCurrentWidget(self)
        if came:
            self.say(f"{plural(came, 'change')} made in the network {'is' if came == 1 else 'are'} on the page now.")
        (self.field if len(self.page) else self.name).setFocus()

    def use(self, page: Logic):
        """Put a page on the surface, with everything that belongs to it."""
        if page is not self.field.page:
            self.field.set_page(page)
            self.field.look_at()
        self._ideas = {}
        path, lst = page.extra.get("papers", ""), self.papers
        if path:
            if lst.net is self.doc.net or lst.path != path:         # else it is at hand, and is only read again when it was changed
                lst.use(None)
            if page.extra.get("list"):
                self._load_list()
        else:                                                       # the papers of the network itself, then
            own = self.doc.net.nodes and any(a.sources for a in self.doc.net.arcs.values())
            lst.use(self.doc.net if own else None, self.doc.path or "" if own else "")
        lst.setVisible(bool(page.extra.get("list")))
        self.show_numbers()
        self.field.refresh()
        self.settle()

    def _page_beside(self, net: Network):
        own = self._own
        if own is not None and own in _windows():
            own.raise_()
            own.activateWindow()
            return
        w = self._own = self.new_page()
        w.playground.pick_from(net, self.doc.path or getattr(net, "came_from", ""))

    def pick_from(self, net: Network, path: str):
        """The page of this window, with a list of papers beside it."""
        if not self.main.playing():
            self.main.play()
        self.page.extra.update(papers=path, list=True)
        self.papers.use(net, path)
        self._ideas = {}
        if path:
            settings().setValue("play_papers", path)
        self.papers.show()
        self.settle()

    def leave(self):
        """Back to the network; the node or the arrow that was selected here is the selected one there."""
        ids, links = self.field.selected(), self.field.sel_links
        nid = self.nid(int(ids[0])) if len(ids) == 1 else None
        arc = self.arc(links[0]) if len(links) == 1 else None
        self.field.finish_editor()
        self.main.stage.setCurrentWidget(self.main.view)
        self.main.view.setFocus()
        if nid is not None:
            self.main.go_to_node(nid)
        elif arc is not None:
            self.main.go_to_arc(arc.key)
        if len(self.page) and not self.doc.net.nodes:
            self.main.say("There is no network yet: what you built is in the Playground. Lock it there and bring in the real numbers.",
                          ("Back to the Playground", self.main.play))

    # ------------------------------------------------------------ keeping everything beside the page right
    def _soon(self):
        self._later.start()

    def _edited(self):
        self.doc.play_changed()
        self._soon()

    def settle(self):
        """Fill what stands beside the page: the card, the list of papers, the bar and the count."""
        self._later.stop()
        page, f = self.page, self.field
        if (f.values is not None) != self.numbers:
            self.show_numbers()
        if self.papers.isVisible():
            self.papers.changed()
            if len(f.sel_links) == 1:
                self.papers.follow(f.sel_links[0])
        self.card.show_what()
        shut = page.locked_all
        for a, on in ((self.a_undo, page.can_undo()), (self.a_redo, page.can_redo()), (self.a_known, not shut), (self.a_maybe, not shut),
                      (self.a_tidy, len(page) > 1), (self.a_paste, not shut), (self.a_lock, len(page) > 0 or shut)):
            a.setEnabled(on)
        self.a_undo.setToolTip(f"Undo {page.undo_label()}".strip() + "  (Ctrl+Z)")
        self.a_redo.setToolTip(f"Redo {page.redo_label()}".strip() + "  (Ctrl+Y)")
        self.a_type.setChecked(page.by_type)
        self.a_papers.setChecked(self.papers.isVisible())
        self.a_lock.setText("Unlock" if shut else "Lock")
        self.a_lock.setIconText(self.a_lock.text())
        self.a_lock.setToolTip("Go on changing the logic. The numbers are out of sight meanwhile." if shut and self.numbers else
                               "Go on changing the logic" if shut else "The logic is settled: nothing changes until you unlock it")
        self._bring_shown.setVisible(shut and not self.numbers)
        self.name.setPlaceholderText("Find" if shut else ADD)
        self.main.play_status(self.count())
        self.settled.emit()

    def count(self) -> str:
        page = self.page
        links = page.links()
        maybe = int(np.count_nonzero(~page.sure[links]))
        return " · ".join((["Arrows show for the node you point at or click"] if self.field.too_many_lines() else [])
                          + [plural(len(page), "node"), plural(len(links) - maybe, "arrow")] + ([f"{maybe:,} suspected"] if maybe else []))

    def say(self, text: str, action: tuple | None = None):
        self.main.say(text, action)

    def fit(self):
        self.field.look_at()

    # ------------------------------------------------------------ adding and finding
    def middle(self) -> tuple[float, float]:
        """A place for something new: the middle of what is in sight and not under the card."""
        f = self.field
        wide = f.width() - (CARD + 24 if self.card.isVisible() else 0)
        x, y = f.ox + wide / 2 / f.z, f.oy + f.height() / 2 / f.z
        return x - BOX_W / 2, y - BOX_H / 2

    def _typed(self, text: str) -> bool:
        """What was typed in the bar goes on the page."""
        if "\n" in text or "\t" in text:
            return self.put_list(text)
        f, page = self.field, self.page
        empty = not len(page)
        got = f.do(page.write, text, -1, "left", self.middle())
        if got is None or not len(got["nodes"]):
            return False
        ids = got["nodes"]
        f.select(ids if len(ids) == 1 else ())      # of several, all stay in full color
        if empty:
            f.look_at()
        else:
            f.show_nodes(ids[:2000])
            if f.z < NAMES and len(got["new"]) == 1:
                f.select(got["new"])                # far from what it belongs to: while it is selected both say their names
        if got["loop"] >= 0:
            f.tell_loop([got["loop"]])
        return True

    def _go_to(self, i: int) -> bool:
        self.field.select([i])
        self.field.show_nodes([i])
        self.field.setFocus()
        return True

    def start_typing(self):
        self.name.setFocus()
        self.name.selectAll()

    def paste(self):
        """Names from the clipboard: one in each line, or two columns of a spreadsheet, From and To."""
        self.put_list(QGuiApplication.clipboard().text())

    def put_list(self, text: str) -> bool:
        if not text.strip():
            return False
        if self.page.locked_all:
            self.say("The page is locked. Unlock it to change it.")
            return False
        f, page = self.field, self.page
        got = f.do(page.write, text, -1, "left", self.middle())
        if got is None or not len(got["nodes"]):
            return False
        f.select(got["new"])
        if len(got["new"]) > 40 or len(got["new"]) == len(page):
            f.look_at()
        else:
            f.show_nodes(got["nodes"][:2000])
        there = len(got["nodes"]) - len(got["new"])
        self.say(f"Added {plural(len(got['new']), 'node')} and {plural(got['links'], 'arrow')}."
                 + (f" {plural(there, 'name')} {'was' if there == 1 else 'were'} there already." if there else ""), ("Undo", f.undo))
        if got["loop"] >= 0:
            f.tell_loop([got["loop"]])
        return True

    def copy(self):
        """The selected names as text; of selected arrows, From and To in two columns."""
        f, page = self.field, self.page
        lines = [page.names[i] for i in f.selected().tolist()] + [f"{page.names[page.a[ln]]}\t{page.names[page.b[ln]]}" for ln in f.sel_links]
        if f.sel_group >= 0:
            lines = [page.names[i] for i in page.members(f.sel_group).tolist()]
        if lines:
            QGuiApplication.clipboard().setText("\n".join(lines))

    def type_list(self):
        text = ask_text(self, "Add a list", "One name in each line. “Storm > Late delivery” draws an arrow, and so do two columns copied from a "
                        "spreadsheet: From and To. With ?> the arrow is only suspected.", multiline=True,
                        placeholder="Heavy traffic\nStorm > Late delivery\nMonday ?> Late delivery")
        if text:
            self.put_list(text)

    def write_beside(self, text: str, side: str) -> bool:
        """Names typed in the card: they lead to what is selected, or follow from it."""
        f, page = self.field, self.page
        ids = f.selected()
        if not len(ids):
            return False
        names, pairs = read_text(text)
        names = [t for t in names if page.find(t) not in ids]
        if not names:
            return True

        def make():
            with page.step("Type"):
                at, new = page.ensure(names)
                where = {norm(t): int(i) for t, i in zip(names, at)}
                known = lambda t: where.get(norm(t), page.find(t))              # noqa: E731
                links = [(known(p), known(c)) for p, c, _s in pairs]
                sure = [s for *_x, s in pairs]
                mine = at if not pairs else [i for i in at.tolist() if not any(i == (p if side == "left" else c) for p, c in links)]
                for i in mine:
                    links += [(int(i), j) if side == "left" else (j, int(i)) for j in ids.tolist()]
                    sure += [True] * len(ids)
                made = page.connect(links, sure)
                page.place_near(new, int(ids[0]), side)
            return at, made
        got = f.do(make)
        if got is None:
            return False
        f.show_nodes(np.concatenate((got[0], ids[:50])))
        f.tell_loop(got[1])
        return True

    def join(self, i: int, side: str) -> bool:
        """A node of the page is one more cause, or one more effect, of what is selected."""
        f, page = self.field, self.page
        ids = [j for j in f.selected().tolist() if j != i]
        if not ids:
            return False
        links = f.do(page.connect, [(i, j) if side == "left" else (j, i) for j in ids])
        if links is None:
            return False
        f.show_nodes([i] + ids[:50])
        f.tell_loop(links)
        return True

    # ------------------------------------------------------------ what the card and the menus ask for
    def point_at(self, key):
        """The pointer is on a row of a list: show on the page what it is about."""
        f = self.field
        f.hot = tuple(key) if key and key[0] in ("node", "link") else None
        f.update()

    def lock_nodes(self):
        f, page = self.field, self.page
        ids = f.selected()
        if len(ids):
            f.do(page.lock, ids, not bool(page.locked[ids].all()))

    def isolate(self):
        """Only the selected node and what it is connected with; the same again: everything."""
        f = self.field
        ids = f.selected()
        if f.focus is not None and (len(ids) != 1 or int(ids[0]) == f.focus.center):
            f.set_focus(None)
        elif len(ids) == 1:
            f.set_focus(int(ids[0]))
        else:
            self.say("Select one node first.")
        self._soon()

    def delete(self):
        self.field.delete_selected()

    def group(self):
        f, page = self.field, self.page
        ids = f.selected()
        if len(ids) < 2:
            self.say("Select the nodes for the group first: drag a box around them with Shift held down.")
            return
        f.set_focus(None)                   # frames are part of the whole page
        g = f.do(page.make_group, ids)
        if g is not None:
            f.select(group=g)
            f.rename_group(g)

    def ungroup(self):
        f, page = self.field, self.page
        g = f.sel_group
        if g < 0 and len(f.selected()):
            g = int(page.group[f.selected()[0]])
        if g >= 0:
            ids = page.members(g)
            f.do(page.ungroup, g)
            f.select(ids)

    def fold(self, g: int | None = None):
        g = self.field.sel_group if g is None else g
        if g >= 0:
            self.field.do(self.page.fold, [g], not self.page.groups[g]["folded"])

    def fold_all(self, on: bool):
        self.field.do(self.page.fold, self.page.groups_on(), on)
        self.field.do(self.page.tidy, self.field.aspect())
        self.fit()

    def select_members(self):
        g = self.field.sel_group
        if g >= 0:
            if self.page.groups[g]["folded"]:
                self.fold(g)
            self.field.select(self.page.members(g))

    def select_all(self):
        ids = self.page.live()
        self.field.select(ids[~self.page.hidden()[ids]] if self.field.focus is None else np.flatnonzero(self.field.focus.shown))

    def set_sure(self, sure: bool):
        f = self.field
        if f.sel_links and f.do(self.page.set_sure, f.sel_links, sure) is not None and sure:
            f.tell_loop(f.sel_links)

    def turn(self):
        f = self.field
        if f.sel_links and f.do(self.page.turn, f.sel_links) is not None:
            f.tell_loop(f.sel_links)

    def set_type(self, ids, name: str):
        page = self.page

        def make():
            with page.step("Set type"):
                page.set_type(ids, name)
                page.file(ids)
        self.field.do(make)

    def add_third(self, what, ln: int, sure: bool) -> bool:
        """A confounder for an arrow: a node, or names."""
        page = self.page
        if isinstance(what, str):
            what = read_text(what)[0]
        return self.field.confound(what, int(page.a[ln]), int(page.b[ln]), sure)

    def show_link(self, ln: int):
        self.field.show_nodes([int(self.page.a[ln]), int(self.page.b[ln])])

    def go_link(self, ln: int):
        self.field.select(links=[ln])
        self.show_link(ln)

    def drop_link(self, ln: int):
        self.field.do(self.page.remove, (), [ln])

    def tidy(self):
        self.field.do(self.page.tidy, self.field.aspect())
        self.fit()

    def by_type(self):
        page = self.page

        def make():
            with page.step("Take the groups away" if page.by_type else "Group by type"):
                if page.by_type:
                    page.no_groups()
                else:
                    page.group_by_type()
                page.tidy(self.field.aspect())
        self.field.do(make)
        self.fit()

    def lock(self):
        page = self.page
        on = not page.locked_all
        self.field.stop_trio()
        self.field.do(page.lock, None, on)
        if on and len(self.field.loop_links()):
            self.say("Locked. The arrows in red lead round in a circle, and one of them has to go before the real numbers can come in.")

    # ------------------------------------------------------------ menus
    def menu_at(self, at: QPoint):
        f, page = self.field, self.page
        m = QMenu(self)
        m.setToolTipsVisible(True)
        ids, links, g, open_ = f.selected(), f.sel_links, f.sel_group, not page.locked_all
        if g >= 0:
            m.addAction("Rename", lambda: f.rename_group(g))
            m.addAction("Open it" if page.groups[g]["folded"] else "Fold it into one box", self.fold)
            m.addAction("Select its nodes", self.select_members)
            m.addAction("Ungroup", self.ungroup)
        elif links:
            one = links[0] if len(links) == 1 else -1
            if one >= 0:
                ends = [int(page.a[one]), int(page.b[one])]
                if open_:
                    m.addAction(T.icon("trio", T.INTERVENE, 16), "Add a known confounder", lambda: f.start_trio(True, ends))
                    m.addAction(T.icon("trio_maybe", T.INTERVENE, 16), "Add a suspected confounder", lambda: f.start_trio(False, ends))
                    m.addSeparator()
                if self.papers.net is not None and self.papers.offer_of(one):
                    m.addAction("Show its papers", lambda: self.show_papers(one))
            if open_:
                sure = page.sure[np.array(links, dtype=np.int64)]
                if not sure.all():
                    m.addAction("Known", lambda: self.set_sure(True))
                if sure.any():
                    m.addAction("Only suspected", lambda: self.set_sure(False))
                m.addAction("Turn around", self.turn)
                m.addSeparator()
                m.addAction("Delete", self.delete)
        elif len(ids):
            one = int(ids[0]) if len(ids) == 1 else -1
            if one >= 0:
                m.addAction("Everything again" if f.focus is not None and f.focus.center == one else "Isolate", self.isolate)
                if open_:
                    m.addAction("Rename", lambda: f.rename(one))
            if len(ids) == 2 and open_:
                ends = ids.tolist()
                m.addAction(T.icon("trio", T.INTERVENE, 16), "Add a known confounder of the two", lambda: f.start_trio(True, ends))
                m.addAction(T.icon("trio_maybe", T.INTERVENE, 16), "Add a suspected confounder of the two", lambda: f.start_trio(False, ends))
                m.addSeparator()
            if open_:
                kinds = m.addMenu("Type")
                for t in [*MD.TYPES, *sorted(t for t in page.kinds if t and t not in MD.TYPES), ""]:
                    kinds.addAction(_dot(t), t or "No type", lambda t=t: self.set_type(ids, t))
                if len(ids) > 1:
                    m.addAction("Group", self.group)
                m.addAction("Unlock" if bool(page.locked[ids].all()) else "Lock", self.lock_nodes)
            if not self.numbers:
                a = m.addAction("No longer known" if bool(page.known[ids].all()) else "Suppose it is known" if one >= 0 else "Suppose they are known",
                                lambda: self.suppose(ids))
                a.setToolTip("Marks every node that this would then tell something about")
            if open_:
                m.addSeparator()
                m.addAction("Delete", self.delete)
        else:
            x, y = f.world(f._pos)
            if open_:
                m.addAction("Add a node here", lambda: f.new_node(x - 20, y - BOX_H / 2))
                a = m.addAction("Paste names", self.paste)
                a.setEnabled(bool(QGuiApplication.clipboard().text().strip()))
                m.addSeparator()
            m.addActions([self.a_tidy, self.a_type, self.a_fit, self.a_all])
            if bool(page.known[:page.n].any()):
                m.addAction("Suppose nothing is known", lambda: self.suppose(page.live(), False))
        if m.actions():
            m.popup(at)
        m.aboutToHide.connect(m.deleteLater)
        self._open_menu = m

    def suppose(self, ids, on: bool | None = None):
        """Mark nodes as known: what the others then still tell shows on the page."""
        f, page = self.field, self.page
        f.do(page.suppose, ids, on)
        told = f.told()
        if told is not None:
            k = int(np.count_nonzero(told & page.alive[:page.n]))
            self.say(f"Knowing this would tell something about {plural(k, 'other node')}: those with a blue mark on the right." if k else
                     "Knowing this would tell nothing about the others.")

    # ------------------------------------------------------------ the list of papers
    def show_list(self):
        """Show or hide the list of connections that a file has papers on."""
        on = not self.papers.isVisible()
        self.page.extra["list"] = on
        if on and self.papers.net is None:
            if not self.page.extra.get("papers"):
                last = places.find(str(settings().value("play_papers", "") or ""), self.doc.path, wide=True)
                if last:
                    self.page.extra["papers"] = last
            self._load_list()
        self.papers.setVisible(on)
        if on:
            self.papers.fill()
        self.settle()

    def _load_list(self) -> bool:
        """Have the list of papers at hand. A file that was changed since it was read is read again."""
        path, lst = self.page.extra.get("papers", ""), self.papers
        if lst.net is not None:
            now = stamp(path)
            if path and lst.net is not self.doc.net and now and lst.stamp and now != lst.stamp:
                net, _why = self._read(path)
                if net is None:
                    self.say(f"{os.path.basename(path)} was changed but cannot be read now. The list is as it was.")
                else:
                    lst.use(net, path)
                    self._ideas = {}
            return True
        if not path:
            return False
        there = places.find(path, self.doc.path, wide=True)
        if not there:
            self.say(f"{places.parts(path)[-1]} is not where it was. Open the file with the papers again.")
            return False
        self.page.extra["papers"] = there
        return self.load_papers(there, keep=True)

    def ask_file(self, title: str) -> str:
        return QFileDialog.getOpenFileName(self, title, start_folder("last_dir"), FILES)[0]

    def _read(self, path: str) -> tuple:
        """(the network in a file, or None; why not)"""
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            net = self.main.load_any(path)
        except Exception as e:      # noqa: BLE001
            return None, str(e)
        finally:
            QGuiApplication.restoreOverrideCursor()
        if isinstance(net, Network) and not net.arcs:
            return None, "It has no connections in it."
        return (net, "") if isinstance(net, Network) else (None, "")

    def load_papers(self, path: str, keep: bool = False) -> bool:
        """Show the connections of a file beside the page."""
        net, text = self._read(path)
        if net is None:
            info(self, "No connections in this file", f"{os.path.basename(path)} cannot be used as a list of connections.",
                 text or "It needs a sheet named Connections with the columns From and To, or it is a network saved by this program.")
            return False
        self.papers.use(net, path)
        self._ideas = {}
        settings().setValue("play_papers", path)
        if not keep:
            settings().setValue("last_dir", os.path.dirname(path))
            self.page.extra.update(papers=path, list=True)
            self.papers.show()
            self.doc.play_changed(True)
        self._soon()
        return True

    def add_offers(self, offers: list):
        """Put connections of the list on the page, in one step. What the list calls unclear comes as suspected. Very many at
        once are put in order by type, on a page where nobody has given anything its place by hand."""
        f, page = self.field, self.page
        if page.locked_all:
            self.say("The page is locked. Unlock it to change it.")
            return
        x, y = self.middle()
        empty = not len(page)
        free = len(page) < 2 or page.tidied and not page.by_type and not page.groups_on()
        first = page.n

        def make():
            with page.step(f"Add {plural(len(offers), 'connection')}"):
                kinds = {}
                for o in offers:
                    kinds.setdefault(norm(o.b), (o.b, o.into))
                    kinds.setdefault(norm(o.a), (o.a, o.type))
                for key in dict.fromkeys(norm(o.b) for o in offers):    # what they lead to first, near the middle
                    if page.find(key) < 0:
                        i = page.add([kinds[key][0]], *page.free_spot(x, y), kinds=[kinds[key][1]])
                        page.file(i)
                for key in dict.fromkeys(norm(o.b) for o in offers):
                    new = [k for k in dict.fromkeys(norm(o.a) for o in offers if norm(o.b) == key) if page.find(k) < 0]
                    if new:
                        ids = page.add([kinds[k][0] for k in new], kinds=[kinds[k][1] for k in new])
                        page.place_near(ids, page.find(key), "left")
                made = page.connect([(page.find(o.a), page.find(o.b)) for o in offers], [o.kind.lower() != "unclear" for o in offers])
                if free and np.count_nonzero(page.kind[first:page.n] >= 0) > MANY and not page.by_type:
                    page.group_by_type()
                    page.tidy(f.aspect())
                elif free:
                    page._flag("tidied", True)
                return made
        links = f.do(make)
        if links is None:
            return
        if len(links) == 1:
            f.select(links=links.tolist())
        if empty or free and page.by_type:
            self.fit()
        else:
            f.show_nodes(np.unique(np.concatenate((page.a[links], page.b[links]))))
        f.tell_loop(links)

    def drop_offers(self, offers: list):
        """Take connections off the page again, and the nodes that hung on nothing else."""
        page = self.page
        links = [ln for ln in (self.papers.link_of(o) for o in offers) if ln >= 0]

        def make():
            with page.step(f"Take off {plural(len(links), 'connection')}"):
                ends = np.unique(np.concatenate((page.a[links], page.b[links]))).astype(np.int64)
                page.remove(links=links)
                alone = [int(i) for i in ends if not len(page.links_of(int(i))) and not page.locked[i]]
                if alone:
                    page.remove(alone)
        if links:
            self.field.do(make)

    def show_papers(self, ln: int):
        """The papers of an arrow, side by side; with the real numbers in, the one its number comes from."""
        o = self.papers.offer_of(ln) if self.papers.net is not None else None
        if o is not None:
            if not self.papers.isVisible():
                self.show_list()
            self.papers.choose(o)
            return
        arc = self.arc(ln)
        if arc is not None and arc.sources:
            used = OP.selected(self.doc.net, ("arc", arc.parent, arc.child))
            self.open_paper((used or arc.sources)[0], self.doc.net, arc, self.doc.net.where_label(("arc", arc.parent, arc.child)))

    def open_paper(self, source, net, arc, place: str, use: str = ""):
        """Everything about one paper: the quote, the figures, how the study was done, its PDF."""
        from .studyview import StudyView
        doc = self.doc if net is self.doc.net else SimpleNamespace(net=net, path=self.papers.path, message=SimpleNamespace(emit=self.say),
                                                                   commit=lambda *_a, **_k: None)
        run_dialog(StudyView(doc, arc, source, place, None, self, use))

    def picks(self) -> dict:
        """The papers the person picked: {(from, to): which}"""
        return {(norm(a), norm(b)): key for a, b, key in self.page.extra.get("picks", [])}

    def applied(self) -> dict:
        """Those of them that the numbers came in with."""
        return {(norm(a), norm(b)): key for a, b, key in self.page.extra.get("applied", [])}

    def pick(self, o, key: str):
        """This paper gives the number of the connection. While the real numbers show, they follow at once."""
        extra, shown = self.page.extra, self.numbers
        extra["picks"] = [p for p in extra.get("picks", []) if (norm(p[0]), norm(p[1])) != (norm(o.a), norm(o.b))] + [[o.a, o.b, key]]
        self.doc.play_changed(True)
        if shown and self.doc.net.settings.get(BR.MADE):
            self.bring(stay=True)
        self._soon()

    def ideas(self, a: int, b: int) -> list:
        """What could confound two nodes: what leads to both already, and what papers on this connection adjusted for."""
        page = self.page
        have = {page.trios[k]["c"] for k in page.trios_of(a, b)} | {a, b}
        out = {norm(page.names[c]): (page.names[c], "leads to both") for c in page.common_causes(a, b) if c not in have}
        o = next((o for o in (self.papers.by_pair.get((norm(page.names[x]), norm(page.names[y]))) for x, y in ((a, b), (b, a))) if o), None)
        if o is not None:
            if id(o) not in self._ideas:
                self._ideas[id(o)] = self._adjusted(o)
            for name, k in self._ideas[id(o)]:
                i = page.find(name)
                if norm(name) not in out and i not in have:
                    out[norm(name)] = (name, f"adjusted for in {plural(k, 'paper')}")
        return list(out.values())[:5]

    def _adjusted(self, o) -> list:
        """The nodes of the file that papers on a connection adjusted for, those named most often first. Of several that papers
        write about in the same words ("BMI", "body fat") only the one they mean."""
        net = self.papers.net
        arc = net.arcs.get(o.where)
        texts = [t for t in map(O.held_still, arc.sources) if t] if arc is not None else []
        best = {}
        for nid in dict.fromkeys(BR.owners(net).values()) if texts else ():
            n = net.nodes[nid]
            found = [t for t in texts if O.mentions(t, n)]
            if found:
                words = MD.words_for(n.name)
                named = sum(O.called(n.name, words.search(MD.without_lookalikes(n.name, t))[0]) for t in found) if words else 0
                if named > best.get(words or n.name, (-1,))[0]:
                    best[words or n.name] = named, len(found), n.name
        return sorted(((name, k) for _named, k, name in best.values() if norm(name) not in (norm(o.a), norm(o.b))),
                      key=lambda x: (-x[1], x[0].casefold()))

    # ------------------------------------------------------------ the real numbers
    def boxes(self, i: int) -> tuple:
        """The boxes of the network that a node of the page stands for: those with its name, before those it stood for so far.
        It may have been deleted and typed again since, or have changed names with another one."""
        page, nodes = self.page, self.doc.net.nodes
        name, mine = norm(page.names[i]), page.origin[i]
        if mine and mine[0] in nodes and norm(nodes[mine[0]].name) == name:
            return mine
        if self._called is None:
            self._called = BR.called(self.doc.net)
        return self._called.get(name, mine)

    def nid(self, i: int) -> str | None:
        nodes = self.doc.net.nodes
        return next((o for o in self.boxes(i) if o in nodes), None)

    def arc(self, ln: int):
        """The arrow of the network that an arrow of the page stands for; the one with a number when several serve it."""
        page, arcs = self.page, self.doc.net.arcs
        a, b = self.boxes(int(page.a[ln])), self.boxes(int(page.b[ln]))
        found = [arcs[k] for k in ((p, c) for p in a for c in b) if k in arcs] or [arcs[k] for k in ((c, p) for p in a for c in b) if k in arcs]
        return max(found, key=lambda x: (x.used, x.basis != G.NOT_KNOWN, x.child == (b[0] if b else ""))) if found else None

    def show_numbers(self):
        on = self.numbers
        self.field.show_values(self._value if on else None, self._mark if on else None)

    def network_changed(self):
        self._called = None

    def numbers_changed(self):
        """The network was calculated again."""
        if self.numbers:
            self.show_numbers()
            self._soon()

    def _value(self, i: int) -> tuple[str, str]:
        """What stands in a box: the chance of the outcome, what was set, or "!" where a number is missing."""
        doc, nid = self.doc, self.nid(i)
        if nid is None:
            return "", ""
        n, ev = doc.net.nodes[nid], doc.net.evidence.get(nid)
        if ev and ev.get("kind") in ("hard", "do"):
            s = next((s for s in n.states if s.name == ev.get("state")), None)
            text = (s.label or s.name) if s is not None else str(ev.get("state", ""))
            return text if len(text) <= 11 else text[:10] + "…", "set"
        if doc.standing(nid) == G.UNKNOWN:
            return "!", "missing"
        m = doc.marginal(nid)
        if m is None or len(m) != n.n or m[0] != m[0] or n.n != 2:
            return "", ""
        k = outcome_state(doc.net, n)
        word, text = n.states[k].label or n.states[k].name, pct(float(m[k]), short=True)
        return text if word.lower() in YES or len(word) > 8 else f"{word} {text}", ""          # "male 48.3%"

    def _said(self, arc) -> tuple[str, str]:
        """(the number of an arrow, word for word as its paper gives it; what the calculation uses when that differs)"""
        net, where = self.doc.net, ("arc", arc.parent, arc.child)
        used = [s for s in OP.selected(net, where) if s.used and s.short()]
        if len(used) == 1:
            return used[0].short(), OP.differs(net, where)
        n = _number(net, arc.key, "")
        return ("" if n.missing and arc.basis == G.NOT_KNOWN else n.text), ""

    def _mark(self, ln: int) -> str:
        """The number of an arrow in a few letters, "!" where there is none."""
        arc = self.arc(ln)
        if arc is None or not arc.used:
            return "" if arc is None or arc.maybe else "–"
        text = self._said(arc)[0].split(" (")[0]
        return text if 0 < len(text) <= 18 else "" if text else "!"

    def link_note(self, ln: int) -> str:
        """What stands at the right of an arrow in a list."""
        if self.numbers and self.page.sure[ln]:
            return self._mark(ln)
        return "" if self.page.sure[ln] else "suspected"

    def states(self, i: int) -> list:
        """[(name, chance, is it set)] of a node while the real numbers show"""
        nid = self.nid(i) if self.numbers else None
        if nid is None:
            return []
        doc = self.doc
        n, ev, m = doc.net.nodes[nid], doc.net.evidence.get(nid) or {}, doc.marginal(nid)
        unknown = doc.standing(nid) == G.UNKNOWN
        return [(s.label or s.name, "" if unknown or m is None or len(m) != n.n or m[k] != m[k] else pct(float(m[k]), short=True), ev.get("state") == s.name)
                for k, s in enumerate(n.states)]

    def set_state(self, i: int, k: int):
        """Suppose this is what somebody has: everything else follows."""
        nid = self.nid(i)
        if nid is not None:
            self.doc.toggle_evidence(nid, k)

    def clear_set(self):
        self.doc.clear_all_evidence()

    def chance_line(self, i: int) -> tuple[str, bool]:
        """(why a node shows no chance, or what the chance it shows leaves out; can it be given one)"""
        nid = self.nid(i) if self.numbers else None
        stand = self.doc.standing(nid) if nid is not None else ""
        if stand not in (G.UNKNOWN, G.ASSUMES):
            return "", False
        net = self.doc.net
        n = net.nodes[nid]
        if stand == G.UNKNOWN and n.basis == G.NOT_KNOWN:
            return ("There is no number for how common it is yet." if n.n == 2 else "It has no numbers yet."), True
        rests = G.rests_on(net, nid)
        arrows = [G.arrow_name(net, k) for k in rests[G.OPEN]]
        if stand == G.ASSUMES:
            absent = [G.assumed_words(net, j) for j in rests[G.ASSUMES]]
            return "\n".join(([f"Assumes {G.some(absent, 2)}: nobody said how common {'that is' if len(absent) == 1 else 'they are'}."] if absent else [])
                             + ([f"Leaves out {G.some(arrows, 2)}: no number yet."] if arrows else [])), False
        waits = []
        for j in rests[G.UNKNOWN]:
            if net.nodes[j].basis == G.NOT_KNOWN:
                waits.append(f"how common {net.nodes[j].name} is")
            else:
                waits += [G.arrow_name(net, (p, j)) for p in net.nodes[j].parents if net.arcs[(p, j)].basis == G.NOT_KNOWN]
        waits += [t for t in arrows if t not in waits]
        return f"It waits for a number: {G.some(waits)}." if waits else "It waits for a number that is missing.", False

    def paper_line(self, ln: int) -> tuple[str, str, bool]:
        """(what an arrow has behind it, what a click on that does, does it have to be given a number)"""
        o = self.papers.offer_of(ln) if self.papers.net is not None else None
        if self.numbers:
            arc = self.arc(ln)
            if arc is None or not arc.used:
                return ("It does not count: nobody has shown it yet." if arc is not None else ""), "", False
            text, differs = self._said(arc)
            used = [t for s in OP.selected(self.doc.net, ("arc", arc.parent, arc.child))[:1] if s.used
                    for t in (s.label(), BR.compared(s), whom(s)) if t]
            why = "" if text else self.why_none(ln)
            return ("\n".join([text or "No number yet" + (f": {why}" if why else "")] + used + ([f"Counts as {differs} here"] if differs else [])),
                    ("Turned into one that makes the same change when no other cause is there, to fit the others.\n" if differs else "")
                    + ("Click to see its papers" if o or arc.sources else ""), not text)
        return (plural(o.papers, "paper"), "Click to see them side by side", False) if o is not None else ("", "", False)

    def bring(self, stay: bool = False):
        """The logic of the page becomes a network with the real numbers. The network it was made from stays as it is.
        `stay`: what is selected stays so."""
        doc, page = self.doc, self.page
        if not len(page):
            self.say("There is nothing on the page yet.")
            return
        bad = self.field.loop_links()
        if len(bad):
            self.field.select(links=bad.tolist())
            self.field.show_nodes(np.unique(np.concatenate((page.a[bad], page.b[bad]))))
            self.say("These arrows lead round in a circle, which a network cannot calculate. Take one of them out, or turn it around.")
            return
        self._load_list()
        other = self.papers.net if self.papers.net is not doc.net else None
        base = doc.net if doc.net.nodes else None
        if base is None and other is None and not self._ask_where():
            return
        other = self.papers.net if self.papers.net is not doc.net else None
        picks, was = self.picks(), self.applied()
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            net, rep = BR.fill(page, base, other, picks, {k: v for k, v in picks.items() if was.get(k) != v})
        except LogicError as e:
            self.say(str(e))
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
        if not page.locked_all:
            page.lock()
        here = base is None or bool(base.settings.get(BR.MADE))
        net.settings[BR.MADE] = True
        mine = page if here else Logic.from_dict(page.to_dict())
        ids = rep.ids if here else {j: rep.ids[i] for j, i in enumerate(page.live().tolist())}
        BR.linked(mine, net, ids)
        mine.extra.update(numbers=mine.mark(), applied=list(page.extra.get("picks", [])), report=_told(rep))
        if here:
            net.name = doc.net.name or net.name
            doc.net = net
            doc.commit("Bring in the real numbers", "all")
            doc.play_changed(True)
            self.show_numbers()
            if not stay:
                self.card.listed = False
                self.field.select()
            self.settle()
            return
        w = self._window(net, mine)
        w.doc.dirty = True
        w.doc.titleChanged.emit()
        w.say("This is a copy with your logic and the real numbers. The network you started from is unchanged, in its own window.")

    def _ask_where(self) -> bool:
        """The numbers have to come from somewhere."""
        box = QMessageBox(self)
        box.setWindowTitle("Where are the real numbers?")
        box.setText("Open the file with the papers on these connections: a workbook or a network.")
        box.setInformativeText("Without one the network is made as well, with every arrow marked as not known.")
        open_ = box.addButton("Open a file…", QMessageBox.ButtonRole.AcceptRole)
        bare = box.addButton("Go on without", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        run_dialog(box)
        if box.clickedButton() is bare:
            return True
        if box.clickedButton() is not open_:
            return False
        path = self.ask_file("Open the file with the real numbers")
        return bool(path) and self.load_papers(path)

    def _reasons(self) -> dict:
        """{(from, to): why bringing in found no number for it}"""
        return {(norm(a), norm(b)): why for a, b, why in (self.page.extra.get("report") or {}).get("none", [])}

    def why_none(self, ln: int) -> str:
        page = self.page
        return self._reasons().get((norm(page.names[int(page.a[ln])]), norm(page.names[int(page.b[ln])])), "")

    def report_lines(self):
        """What bringing in the numbers came to, for the card while nothing is selected. A number that was typed in the
        network since counts too."""
        page, net, told = self.page, self.doc.net, self.page.extra.get("report") or {}
        why, rows, sure = self._reasons(), [], 0
        for ln in page.links().tolist():
            if page.sure[ln]:
                sure += 1
                arc = self.arc(ln)
                if arc is None or arc.basis == G.NOT_KNOWN:
                    i, j = int(page.a[ln]), int(page.b[ln])
                    a, b = page.names[i], page.names[j]
                    rows.append((f"{a} → {b}", page.type_of(i), "", ("link", ln), True, False, why.get((norm(a), norm(b)), "no number yet")))
        nodes = sum(1 for i in page.live().tolist() if (nid := self.nid(i)) is not None and net.nodes[nid].basis == G.NOT_KNOWN)
        absent = " It counts as absent until you set it." if nodes == 1 else " They count as absent until you set them."
        more = ([f"{plural(nodes, 'node')} {'has' if nodes == 1 else 'have'} no number of {'its' if nodes == 1 else 'their'} own yet."
                 + (absent if G.assumed(net, {}) else "")] if nodes else []) \
            + list(told.get("said", []))
        return ("The real numbers are in", BR.how_many(sure - len(rows), sure), rows, "\n".join(more[:5]), bool(net.evidence),
                bool(rows or nodes) and bool(page.extra.get("papers")))

    # ------------------------------------------------------------ files and windows
    def _window(self, net: Network, page: Logic):
        """Another window like this one, with a page on it."""
        from .mainwindow import MainWindow
        net.page = page
        w = MainWindow(net)
        w.play()
        self.main._show_beside(w)
        return w

    def new_page(self):
        """An empty page in a window of its own."""
        return self._window(Network("Untitled"), Logic("Untitled"))

    def open_other(self):
        """Open a file as a page: its logic, or the page that was saved in it."""
        w = self.main.open_dialog()
        if w is not None:
            w.play()

    def start_again(self):
        if confirm(self, "Start again from the network?", "What you changed on this page goes, and it shows the logic of the network again.", "Start again"):
            self.doc.play = BR.to_page(self.doc.net)
            self.use(self.doc.play)
            self.doc.play_changed(True)

    def picture(self):
        """What one sees, as a file; the whole page when nothing of it is left out at this size."""
        path = self.main._export_path("Save a picture of the page", ".png", "PNG image (*.png)")
        if not path:
            return
        if self.field.image().save(path):
            self.say(f"Saved a picture to {os.path.basename(path)}.")
        else:
            info(self, "Could not save", "The picture could not be written there.")


def _told(rep) -> dict:
    """The report in a form that a file can keep."""
    return {"none": [list(x) for x in rep.none[:5000]], "said": [f"{name}: {why}." for name, why in rep.changed] + rep.said}


def _windows() -> list:
    from .mainwindow import WINDOWS
    return WINDOWS


def _dot(kind: str):
    from PySide6.QtGui import QIcon
    return QIcon(swatch(kind)) if kind else QIcon()
