"""The main window: canvas in the middle, outline on the left, inspector on the right, analysis below."""
from __future__ import annotations

import json
import math
import os
import time

from PySide6.QtCore import QPoint, QPointF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QFontMetrics, QGuiApplication, QKeySequence, QPalette
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QDialog, QDialogButtonBox, QDockWidget, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QProgressBar, QSizePolicy,
                               QDoubleSpinBox, QSpinBox, QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget, QStackedWidget)

from .. import APP_NAME, FULL_NAME, __version__
from .. import io as IO
from ..core import analysis as A
from ..core import bring as BR
from ..core import flow as F
from ..core import gaps as G
from ..core import layout as LY
from ..core import linknumbers as K
from ..core import medical as MD
from ..core import places
from ..core import ranking as RK
from ..core.model import CHANCE, DECISION, UTILITY, ModelError, Network, TextBox
from ..io import choices as CH
from ..io import code as CODE
from ..io import misc as MISC
from ..io import excel as XL
from . import theme as T
from .arrownumbers import asks_when_drawn, open_arrow_numbers, usable
from .canvas import ArcItem, BoxItem, CanvasScene, CanvasView, NoteItem
from .accuracyview import AccuracyDialog
from .datatools import BatchDialog, GenerateDialog, MpeDialog, UpdateDialog
from .document import CLIP_MIME, Document, app_data_dir, files_now, recent_files, settings, start_folder
from .evlib import EvidenceLibraryWindow, Library
from .extras import ReportDialog, add_test_dialog
from ..core.merge import extract_network, merge_network
from .guide import GuidePanel
from .infotabs import SOURCE_MIME, file_sources
from .mode import ask_mode
from .links import ManyParentsDialog, TwoWayDialog, wants_guard
from .timeview import TimeDialog, add_later_copy, toggle_changes
from ..core import timesteps as TS
from .inspector import Inspector, soft_evidence_dialog
from .isolate import IsolateView
from .trace import note, watch_keys
from .outline import CommandPalette, LibraryPanel, MiniMap, OutlinePanel
from .knowledge import GapsPanel
from .panels import AskNextPanel, ConsolePanel, ImpactPanel, ScenariosPanel, SensitivityPanel, WatchPanel
from .charts import pct, set_decimals, set_small_style
from .widgets import HelpButton, natural_key, ask_text, bus, button, confirm, info, link, row, run_dialog, show_words, tool
from ..core.model import Source

WINDOWS: list = []
LEFT_WIDE, RIGHT_WIDE = 205, 330          # the side panels at the start
LEFT_LEAST, RIGHT_LEAST = 120, 260        # and as narrow as they can be dragged
MODE_TIP = "Medical mode sorts the nodes the way a visit note is laid out: demographics, signs, lab work, medications…"
ARRANGE = (
    ("left", "Line up left edges", "Move the selected boxes so their left edges are in one line"),
    ("hcenter", "Line up in a column", "Put the selected boxes one above the other, centered"),
    ("right", "Line up right edges", "Move the selected boxes so their right edges are in one line"),
    ("top", "Line up top edges", "Move the selected boxes so their top edges are in one line"),
    ("vcenter", "Line up in a row", "Put the selected boxes side by side at the same height"),
    ("bottom", "Line up bottom edges", "Move the selected boxes so their bottom edges are in one line"),
    ("hspace", "Space evenly across", "Keep the leftmost and rightmost boxes where they are and make the gaps between equal"),
    ("vspace", "Space evenly down", "Keep the top and bottom boxes where they are and make the gaps between equal"),
)
MANY_NODES = 60             # in a network larger than this a click on a node isolates it, unless that is switched off
NETWORK_EXTS = (".dwm", ".json", ".xdsl", ".net", ".bif", ".xml", ".xmlbif", ".dne", ".dnet")
TABLE_EXTS = (".xlsx", ".xlsm", ".csv", ".tsv")          # opened as a network when they hold one


def current_main():
    """The network window the user is working in (the active one, or the one a dialog belongs to)."""
    w = QApplication.activeWindow() or QApplication.activeModalWidget()
    seen = 0
    while w is not None and seen < 12:
        if w in WINDOWS:
            return w
        w = w.parentWidget().window() if w.parentWidget() is not None else None
        seen += 1
    return WINDOWS[0] if WINDOWS else None


def repaint_program(was: dict) -> None:
    """After a change of theme: the style sheet, the colors that single widgets were given when they were made,
    and every icon. `was` holds the colors before the change (theme.tokens())."""
    app, now = QApplication.instance(), T.tokens()
    T.paint_app(app)
    for w in app.allWidgets():
        css = w.styleSheet()
        if "#" in css:
            again = T.recolor(css, was, now)
            if again != css:
                w.setStyleSheet(again)
        if isinstance(w, QAbstractButton):
            ic = T.icon_again(w.icon(), was, now)
            if ic is not None:
                w.setIcon(ic)
    for win in WINDOWS:
        for a in win.findChildren(QAction):
            ic = T.icon_again(a.icon(), was, now)
            if ic is not None:
                a.setIcon(ic)
    for w in app.allWidgets():
        if isinstance(w, GuidePanel):
            w.look_changed()


class Toast(QWidget):
    """A message strip above the canvas. It never covers the network, and goes away by itself."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("toast")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 7, 6, 7)
        lay.setSpacing(8)
        self.sign = QLabel()
        lay.addWidget(self.sign, 0, Qt.AlignmentFlag.AlignVCenter)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.label, 1)
        self.fix = button("")
        self.fix.clicked.connect(self._do)
        self.fix.hide()
        self._action = None
        lay.addWidget(self.fix, 0, Qt.AlignmentFlag.AlignTop)
        close = tool("x", "Dismiss", self.hide, size=14)
        lay.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        self._tint()
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def _tint(self):
        self.sign.setPixmap(T.icon("info", T.ACCENT_DARK, 16).pixmap(16, 16))
        edge = "top" if getattr(self, "_low", False) else "bottom"
        self.setStyleSheet(f"#toast {{ background: {T.ACCENT_SOFT}; border-{edge}: 1px solid {T.mix(T.ACCENT_SOFT, T.ACCENT, 0.25).name()}; }}"
                           f"#toast QLabel {{ color: {T.TEXT}; background: transparent; }}")

    def text(self) -> str:
        return self.label.text()

    def _do(self):
        act = self._action
        self.hide()
        if act is not None:
            act()

    def show_message(self, text: str, ms: int | None = None, action: tuple | None = None):
        """action: (words on the button, what it does)"""
        if not text:
            self.hide()
            return
        self.label.setText(text)
        self._action = action[1] if action else None
        self.fix.setText(action[0] if action else "")
        self.fix.setVisible(action is not None)
        self._tint()
        self.place()
        self.show()
        self.raise_()
        self._timer.start(ms or min(30000, 5000 + 70 * len(text)))

    def lie_over(self, widget, low: bool = False):
        """The message lies over the top edge of `widget` (the lower one with `low`) instead of pushing it down: a canvas
        that moved when the message came or went made the next click land beside its target."""
        if getattr(self, "_over", None) is not None:
            self._over.removeEventFilter(self)
        self._over, self._low = widget, low
        widget.installEventFilter(self)

    def place(self):
        over = getattr(self, "_over", None)
        if over is None:
            return
        w = over.width()
        self.setFixedWidth(w)
        self.layout().activate()
        h = self.layout().heightForWidth(w) if self.layout().hasHeightForWidth() else self.sizeHint().height()
        at = over.mapTo(self.parentWidget(), QPoint(0, over.height() - h if self._low else 0))
        self.setGeometry(at.x(), at.y(), w, h)

    def eventFilter(self, obj, ev):
        if obj is getattr(self, "_over", None) and ev.type() in (ev.Type.Resize, ev.Type.Move) and self.isVisible():
            self.place()
        return False


def release_clipboard():
    """Call when the program ends. Nodes on the clipboard are held in an object made from Python; if Qt is left to
    delete it after Python has shut down, the program crashes on its way out. Put back the same text, which Qt keeps
    by itself, so other programs can still paste the node names."""
    try:
        cb = QGuiApplication.clipboard()
        md = cb.mimeData()
        if md is not None and md.hasFormat(CLIP_MIME):
            text = md.text()
            if text:
                cb.setText(text)
            else:
                cb.clear()
    except RuntimeError:
        pass


class RenameEdit(QLineEdit):
    """The name of a box, typed in place: it sits exactly where the box writes its name, in the same font, with no
    frame of its own, so it reads as part of the box. A thin accent line under the text shows it can be typed in."""

    def __init__(self, parent, text, on_done, font=None, centered=False, on_delete=None):
        super().__init__(text, parent)
        self.on_done = on_done
        self.on_delete = on_delete      # set for a box that was just made: Delete before any typing removes the box
        self._finished = False
        if font is not None:
            self.setFont(font)
        self.setFrame(False)
        self.setTextMargins(0, 0, 0, 0)
        self.setAlignment((Qt.AlignmentFlag.AlignHCenter if centered else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter)
        size = f"font-size: {font.pointSizeF():.2f}pt; font-weight: 600; " if font is not None else ""
        self.setStyleSheet(f"QLineEdit {{ {size}border: none; border-bottom: 1.5px solid {T.ACCENT}; border-radius: 0; padding: 0; "
                           f"margin: 0; background: transparent; color: {T.TEXT}; selection-background-color: {T.ACCENT}; "
                           f"selection-color: {T.ON_ACCENT}; }}")
        self.selectAll()
        self.editingFinished.connect(self._finish)

    def _finish(self, accept=True):
        if self._finished:
            return
        self._finished = True
        text = self.text()
        self.hide()
        self.deleteLater()
        self.on_done(text if accept else None)

    def keyPressEvent(self, ev):
        k = ev.key()
        if k == Qt.Key.Key_Escape:
            self._finish(False)
            ev.accept()
            return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._finish(True)          # handled here so Enter does not travel on to the canvas
            ev.accept()
            return
        if (k == Qt.Key.Key_Delete and self.on_delete is not None and not self.isModified()
                and self.selectedText() == self.text()):
            # The box was just made and nothing is typed yet: Delete means "remove this box", not "erase its name".
            on_delete = self.on_delete
            self._finish(False)
            on_delete()
            ev.accept()
            return
        super().keyPressEvent(ev)


class Breadcrumb(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.setStyleSheet(f"Breadcrumb {{ background: {T.PANEL}; border-bottom: 1px solid {T.BORDER}; }}")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(10, 3, 10, 3)
        self.lay.setSpacing(2)
        self.setFixedHeight(30)

    def refresh(self):
        from .widgets import clear_layout
        clear_layout(self.lay)
        main = self.main
        net = main.doc.net
        cur = main.scene.ctx.submodel
        b = link("Home", lambda: main.enter_submodel(""), "The top level of the network")
        b.setIcon(T.icon("home", T.ACCENT_DARK, 14))
        self.lay.addWidget(b)
        if cur:
            for sid in net.submodel_path(cur):
                sep = QLabel("›")
                sep.setStyleSheet(f"color: {T.TEXT_3};")
                self.lay.addWidget(sep)
                s = net.submodels[sid]
                bb = link(s.name, lambda _=False, sid=sid: main.enter_submodel(sid))
                if sid == cur:
                    bb.setStyleSheet(f"QPushButton {{ border: 0; color: {T.TEXT}; font-weight: 600; background: transparent; padding: 2px 4px; }}")
                self.lay.addWidget(bb)
        self.lay.addStretch(1)
        ev = net.evidence
        if ev:
            n_obs = sum(1 for e in ev.values() if e.get("kind") != "do")
            n_do = len(ev) - n_obs
            parts = []
            if n_obs:
                parts.append(f"{n_obs} finding{'s' if n_obs != 1 else ''}")
            if n_do:
                parts.append(f"{n_do} set by intervention")
            lab = QLabel(" · ".join(parts))
            lab.setStyleSheet(f"color: {T.EVIDENCE}; font-weight: 600;")
            names = []
            for nid, e in list(ev.items())[:14]:
                n = net.nodes.get(nid)
                if n is not None:
                    names.append(f"{n.name} = {e.get('state', 'uncertain')}" + (" (set)" if e.get("kind") == "do" else ""))
            lab.setToolTip("\n".join(names))
            self.lay.addWidget(lab)
            self.lay.addWidget(link("Clear", main.doc.clear_all_evidence, "Remove all evidence"))


def _pc(x: float) -> str:
    """A share as a short percentage: 0.05 -> "5%", 0.004 -> "0.4%"."""
    v = x * 100
    return f"{v:.0f}%" if v >= 10 else (f"{v:.1f}%".replace(".0%", "%") if v >= 0.1 else f"{v:.2g}%")


def group_by_type(net, ids, origin=(120.0, 90.0), sizes=None):
    medical = MD.is_on(net)
    LY.by_type(net, ids, lambda i: "" if i.startswith("@") else MD.kind(net.nodes[i], medical), MD.place, origin, sizes)


def group_when_new(net):
    """A workbook that this program never had open comes in grouped by type when it is a medical one. One that was
    saved from here, or that has sections, keeps its places."""
    if "roomy" in net.settings or "by_type" in net.settings or net.submodels or not MD.is_on(net):
        return
    if 3 <= len(net.nodes) <= 400:
        net.settings["by_type"] = net.settings["roomy"] = True
        group_by_type(net, list(net.nodes))


class MainWindow(QMainWindow):
    def __init__(self, net: Network | None = None, path: str | None = None):
        super().__init__()
        WINDOWS.append(self)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.doc = Document(net, path)
        self._commands: list = []
        self._rename_edit = None
        watch_keys(QApplication.instance())
        self._evlib = None
        self._closing = False
        self._play = None               # the Playground, made when it is first asked for
        self._aside = None              # how menus and panels stood, while the Playground has the window to itself
        self._behind = False            # the network changed meanwhile, so the canvas has to be drawn again
        self._offer_after_name = None   # (from, to) of an arrow drawn to a new node, whose name is being typed
        self._form = None
        self.resize(1480, 920)
        self.setWindowIcon(T.app_icon())
        self.setDockNestingEnabled(True)
        self.setCorner(Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.setCorner(Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.RightDockWidgetArea)

        # canvas
        self.scene = CanvasScene(self.doc)
        self.view = CanvasView(self.scene)
        self.view.hint = "Double-click to add a node"
        self.crumb = Breadcrumb(self)
        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self.crumb)
        middle = QHBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(0)
        self.fold_left = self._fold_button("list on the left", lambda: self.fold_panel("left"))
        self.fold_right = self._fold_button("panel on the right", lambda: self.fold_panel("right"))
        middle.addWidget(self.fold_left)
        self.isolate = IsolateView(self.doc)
        self.stage = QStackedWidget()           # the canvas, or one box with what it is connected to
        self.stage.addWidget(self.view)
        self.stage.addWidget(self.isolate)
        self.stage.currentChanged.connect(self._stage_changed)
        middle.addWidget(self.stage, 1)
        middle.addWidget(self.fold_right)
        cl.addLayout(middle, 1)
        self.toast = Toast(central)
        self.toast.lie_over(self.stage)
        self.setCentralWidget(central)
        self.minimap = MiniMap(self.view)
        self.minimap.toggled.connect(lambda: self.a_minimap.trigger())
        self.palette = CommandPalette(self)

        # docks
        self.outline = OutlinePanel(self.doc)
        self.library = LibraryPanel()
        left_tabs = QTabWidget()
        left_tabs.setDocumentMode(True)
        left_tabs.addTab(self.outline, "Outline")
        left_tabs.addTab(self.library, "Saved nodes")
        left_tabs.setMinimumWidth(LEFT_LEAST)
        self._left_tabs = left_tabs
        self.dock_left = self._dock("Outline", left_tabs, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.inspector = Inspector(self.doc)
        self.inspector.setMinimumWidth(RIGHT_LEAST)
        self.dock_insp = self._dock("Inspector", self.inspector, Qt.DockWidgetArea.RightDockWidgetArea)
        self.guide = GuidePanel()
        self.dock_guide = self._dock("Guide", self.guide, Qt.DockWidgetArea.RightDockWidgetArea)
        self.tabifyDockWidget(self.dock_insp, self.dock_guide)
        self.dock_insp.raise_()
        self.watch = WatchPanel(self.doc)
        self.asknext = AskNextPanel(self.doc)
        self.gaps = GapsPanel(self.doc)
        self.sens = SensitivityPanel(self.doc)
        self.impact = ImpactPanel(self.doc)
        self.scenarios = ScenariosPanel(self.doc)
        self.console = ConsolePanel(self.doc)
        self.bottom = QTabWidget()
        self.bottom.setDocumentMode(True)
        for w, title, tip in ((self.watch, "Watch", "Your targets and watched nodes"),
                              (self.gaps, "Gaps", "What is missing or a guess, the most useful to fix first"),
                              (self.asknext, "What to ask next", "Which finding would tell you most"),
                              (self.sens, "Sensitivity", "Which numbers matter most, and is something counted twice"),
                              (self.impact, "Evidence impact", "What each finding did"),
                              (self.scenarios, "Scenarios", "Save and compare sets of findings"),
                              (self.console, "Console", "Use the network from Python by node name")):
            i = self.bottom.addTab(w, title)
            self.bottom.setTabToolTip(i, tip)
            w.select_node.connect(self.go_to_node)
        self.gaps.open_arc.connect(self.go_to_arc)
        self.sens.overlap.open_arc.connect(self.go_to_arc)
        self.sens.overlap.highlight.connect(self._light_up)
        self.dock_bottom = self._dock("Analysis", self.bottom, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.resizeDocks([self.dock_left, self.dock_insp], [LEFT_WIDE, RIGHT_WIDE], Qt.Orientation.Horizontal)
        self.resizeDocks([self.dock_bottom], [310], Qt.Orientation.Vertical)
        self.dock_bottom.hide()             # opened when asked for: by its button, or by anything that shows a result there

        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self._build_status()

        # wiring
        d = self.doc
        d.changed.connect(self._doc_changed)
        d.resultsChanged.connect(self._results_changed)
        d.calcChanged.connect(self._calc_changed)
        d.hints = self._edit_hints
        set_small_style(settings().value("small_numbers", "one_in"))
        set_decimals(settings().value("decimals", 1))
        d.message.connect(self.say)
        d.found.connect(self._finding_entered)
        d.changed.connect(self._outdated)
        d.titleChanged.connect(self._title)
        d.loaded.connect(self._loaded)
        sc = self.scene
        self._between = False
        sc.selectionChanged.connect(self._selection_changed)
        sc.request_rename.connect(self.rename_inline)
        sc.renaming_moved.connect(self._place_rename)
        # Zoomed out so far that the whole web fits, the view keeps it centred: when the web grows or the window
        # changes size everything shifts on screen without any scrolling, so the name box follows it then too.
        sc.sceneRectChanged.connect(lambda _r: self._place_rename())
        self.view.resized.connect(self._place_rename)
        self.view.pressed.connect(self._pressed_on_canvas)
        self.view.node_clicked.connect(self._node_clicked)
        self.isolate.left.connect(self.show_everything)
        self.isolate.moved.connect(self._select_box)
        self.isolate.arc_opened.connect(self._open_isolated_arc)
        sc.open_submodel.connect(self.enter_submodel)
        # queued: a right-click on something not yet selected selects it first, and the inspector that fills
        # in for the new selection would otherwise close the menu the moment it opens
        queued = Qt.ConnectionType.QueuedConnection
        sc.node_menu.connect(self.node_menu, queued)
        sc.arc_menu.connect(self.arc_menu, queued)
        sc.submodel_menu.connect(self.submodel_menu, queued)
        sc.canvas_menu.connect(self.canvas_menu, queued)
        sc.bundle_menu.connect(self.bundle_menu)
        sc.add_requested.connect(self.add_at)
        sc.link_dropped.connect(self.link_dropped)
        self.view.files_dropped.connect(self.dropped)
        self.view.key_action.connect(self.key_action)
        self.view.zoom_changed.connect(lambda z: self.zoom_label.setText(f"{round(z * 100)}%"))
        # a name being typed in place belongs to one spot on screen: keep what was typed when the view moves
        self.view.zoom_changed.connect(lambda _z: self._commit_rename())
        self.view.horizontalScrollBar().valueChanged.connect(self._scrolled)
        self.view.verticalScrollBar().valueChanged.connect(self._scrolled)
        self.outline.node_chosen.connect(self.go_to_node)
        self.outline.submodel_chosen.connect(self.enter_submodel)
        self.outline.node_menu.connect(self.node_menu)
        self.library.insert_requested.connect(self.insert_payload)
        self.inspector.select_node.connect(self.go_to_node)
        self.inspector.fix_arrow.connect(self.fix_arrow)
        self.inspector.select_arc.connect(self.go_to_arc)
        self.inspector.open_submodel.connect(self.enter_submodel)
        self.inspector.command.connect(self._inspector_command)
        bus.guide.connect(self._guide_from_bus)
        bus.goto.connect(self._goto_from_bus)

        self._restore_layout()
        self._autosave = QTimer(self)
        self._autosave.setInterval(120_000)
        self._autosave.timeout.connect(self.autosave)
        self._autosave.start()
        for dock in (self.dock_left, self.dock_insp, self.dock_guide):
            dock.visibilityChanged.connect(lambda _on: self._fold_signs())
        self._fold_signs()
        self._loaded()
        self.scene.changes.results()    # the answers there are: the first finding is compared with them
        self._title()
        self._calc_changed()          # menu entries for a running calculation start in their true state
        if os.name == "nt":
            QTimer.singleShot(0, self._taskbar_identity)

    # ------------------------------------------------------------------ window layout between sessions
    LAYOUT_VERSION = 5          # 4: the Analysis panel starts closed, 5: narrower side panels

    def _restore_layout(self):
        """Put the panels back where they were last time. The first window decides; later ones copy it."""
        st = settings()
        try:
            if int(st.value("layout_version", 0) or 0) != self.LAYOUT_VERSION:
                return
            geo, state = st.value("geometry"), st.value("state")
            if geo is not None and len(WINDOWS) <= 1:
                self.restoreGeometry(geo)
            if state is not None:
                self.restoreState(state, self.LAYOUT_VERSION)
        except Exception:       # noqa: BLE001  (a damaged setting must never stop the program starting)
            pass

    def _save_layout(self):
        st = settings()
        st.setValue("layout_version", self.LAYOUT_VERSION)
        st.setValue("geometry", self.saveGeometry())
        st.setValue("state", self._aside if self._aside is not None else self.saveState(self.LAYOUT_VERSION))

    def has_saved_layout(self) -> bool:
        st = settings()
        return int(st.value("layout_version", 0) or 0) == self.LAYOUT_VERSION and st.value("geometry") is not None

    # ------------------------------------------------------------------ folding the side panels away
    def _fold_button(self, what: str, slot) -> QToolButton:
        b = QToolButton()
        b.setFixedWidth(15)
        b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(f"Fold away or bring back the {what}")
        b.setAccessibleName(f"Fold the {what}")
        b.setStyleSheet(f"QToolButton {{ border: none; border-radius: 0; padding: 0; background: {T.CANVAS}; color: {T.TEXT_2}; font-size: 15px; }}"
                        f"QToolButton:hover {{ background: {T.ROW_HOVER}; color: {T.ACCENT}; }}")
        b.clicked.connect(slot)
        return b

    def _side_open(self, side: str) -> bool:
        docks = (self.dock_left,) if side == "left" else (self.dock_insp, self.dock_guide)
        return any(d.toggleViewAction().isChecked() and not d.isFloating() for d in docks)

    def fold_panel(self, side: str):
        on = not self._side_open(side)
        for d in (self.dock_left,) if side == "left" else (self.dock_guide, self.dock_insp):
            d.setVisible(on)
        if on and side == "right":
            self.dock_insp.raise_()
        self._fold_signs()

    def _fold_signs(self):
        self.fold_left.setText("‹" if self._side_open("left") else "›")
        self.fold_right.setText("›" if self._side_open("right") else "‹")

    # ------------------------------------------------------------------ construction helpers
    def _dock(self, title, widget, area):
        dock = QDockWidget(title, self)
        dock.setObjectName(title)
        dock.setWidget(widget)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable | QDockWidget.DockWidgetFeature.DockWidgetClosable
                         | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.addDockWidget(area, dock)
        return dock

    def act(self, text, slot=None, shortcut=None, icon=None, checkable=False, tip=None, menu_path="", canvas_only=False):
        a = QAction(text, self)
        if icon:
            a.setIcon(T.icon(icon, T.TEXT_2, 18))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setToolTip(tip + (f"  ({QKeySequence(shortcut).toString()})" if shortcut else ""))
            a.setStatusTip(tip)
        elif shortcut:
            a.setToolTip(f"{text.replace('…', '')}  ({QKeySequence(shortcut).toString()})")
        a.setCheckable(checkable)
        if slot is not None and checkable:
            a.toggled.connect(slot)
        elif slot is not None:
            a.triggered.connect(lambda _checked=False: self._command(slot))
        if canvas_only:
            a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self.view.addAction(a)
        self._commands.append(((menu_path + ": " if menu_path else "") + text.replace("…", "").replace("&", ""), a))
        return a

    def _command(self, slot):
        """A name that is still being typed is kept before any command. That draws its box anew, and a command that selects
        boxes must not have the old one in its hands."""
        self._commit_rename()
        slot()

    def commands(self):
        return self._commands

    def _build_actions(self):
        A_ = self.act
        self.a_new = A_("New network", self.new_window, "Ctrl+N", "new", tip="Start a new, empty network in a new window", menu_path="File")
        self.a_open = A_("Open…", self.open_dialog, "Ctrl+O", "open", tip="Open a network, an Excel workbook, or a GeNIe, Hugin, BIF or Netica file", menu_path="File")
        self.a_save = A_("Save", self.save, "Ctrl+S", "save", tip="Save the network", menu_path="File")
        self.a_save_as = A_("Save as…", self.save_as, "Ctrl+Shift+S", menu_path="File")
        self.a_snapshot = A_("Save a dated copy", self.snapshot, tip="Save a copy with the date and time in its name, next to the file", menu_path="File")
        self.a_picture = A_("Picture of the canvas…", self.export_picture, tip="PNG, SVG or PDF", menu_path="Export")
        self.a_csv = A_("Spreadsheets (nodes, arrows, tables, sources)…", self.export_csv, menu_path="Export")
        self.a_undo = A_("Undo", self.doc.undo, "Ctrl+Z", "undo", menu_path="Edit")
        self.a_redo = A_("Redo", self.doc.redo, "Ctrl+Y", "redo", menu_path="Edit")
        self.a_cut = A_("Cut", self.cut, "Ctrl+X", menu_path="Edit", canvas_only=True)
        self.a_copy = A_("Copy", self.copy, "Ctrl+C", "copy", menu_path="Edit", canvas_only=True)
        self.a_paste = A_("Paste", self.paste, "Ctrl+V", "paste", menu_path="Edit", canvas_only=True)
        self.a_dup = A_("Duplicate", self.duplicate, "Ctrl+D", menu_path="Edit", canvas_only=True)
        self.a_delete = A_("Delete", self.delete_selection, None, "trash", menu_path="Edit")
        self.a_delete.setText("Delete\tDel")      # the canvas handles the key itself, so typing in a field is never caught
        self.a_delete.setIconText("Delete")
        self.a_select_all = A_("Select all", self.select_all, "Ctrl+A", menu_path="Edit", canvas_only=True)
        self.a_find = A_("Search nodes and commands…", self.palette.open_at, "Ctrl+K", "search", menu_path="Edit")
        self.a_rename = A_("Rename", lambda: self.key_action("rename"), None, "edit", menu_path="Edit")

        self.tools = QActionGroup(self)
        self.tool_actions = {}
        for key, text, icon, tip in (("select", "Select", "pointer", "Select and move  (V)"),
                                     ("chance", "Node", "chance", "Add a node: click on the canvas  (N)\nA chance node is something uncertain."),
                                     ("decision", "Decision", "decision", "Add a decision node: a choice you control"),
                                     ("utility", "Utility", "utility", "Add a utility node: a score for outcomes"),
                                     ("arrow", "Arrow", "arrow", "Draw arrows: drag from one node to another  (A)"),
                                     ("submodel", "Section", "submodel", "Add an empty section: a box that holds nodes (other programs call it a submodel)"),
                                     ("note", "Note", "note", "Add a text note to the canvas")):
            a = QAction(T.icon(icon, T.TEXT_2, 18), text, self)
            a.setCheckable(True)
            a.setToolTip(tip)
            a.triggered.connect(lambda _=False, k=key: self.set_tool(k))
            self.tools.addAction(a)
            self.tool_actions[key] = a
            self._commands.append((f"Tool: {text}", a))
        self.tool_actions["select"].setChecked(True)

        self.displays = QActionGroup(self)
        self.display_actions = {}
        for key, text, icon, tip in (("bars", "Bars", "bars", "Show every state with a bar"),
                                     ("pie", "Pies", "pie", "Show each node as a ring chart"),
                                     ("name", "Names only", "names", "Show only names, tinted by probability (best for large webs)")):
            a = QAction(T.icon(icon, T.TEXT_2, 18), text, self)
            a.setCheckable(True)
            a.setToolTip(tip)
            a.triggered.connect(lambda _=False, k=key: self.set_setting("display", k, relayout=True))
            self.displays.addAction(a)
            self.display_actions[key] = a
            self._commands.append((f"View: Show nodes as {text.lower()}", a))

        self.a_strength = A_("Arrow strength", lambda on: self.set_setting("show_strength", on), None, "strength", True,
                             "Thicker arrows where the influence is stronger; green raises, red lowers", "View")
        self.a_labels = A_("Arrow labels", lambda on: self.set_setting("show_labels", on), None, None, True,
                           "Show each arrow's label (by default the reported measure of its first source)", "View")
        self.a_unsourced = A_("Dash arrows without a source", lambda on: self.set_setting("dash_unsourced", on), None, None, True, menu_path="View")
        self.a_medical = A_("Medical mode", self.set_medical, None, None, True, MODE_TIP, "View")
        self.a_by_type = A_("Group by type", self.set_by_type, None, None, True,
                            "Put the nodes of one type together, each group with a frame and a name", "Network")
        self.a_maybe = A_("Maybe-connected lines", lambda on: self.set_setting("show_maybe", on), None, None, True,
                          "Show the pale bands between nodes that may be connected. They never change a number.", "View")
        self.a_link_maybe = A_("Mark as maybe connected", self.link_maybe, None, None,
                               tip="Draw a pale band between the two selected nodes: they may be connected, and nobody has checked it yet.\n"
                                   "It never changes a number.", menu_path="Edit")
        self.a_bands = A_("Error bars", self.toggle_bands, None, "sliders", True,
                          "Show how uncertain each answer is, from the 95% intervals on the numbers", "View")
        self.heats = QActionGroup(self)
        self.heat_actions = {}
        for key, text in (("", "No coloring"), ("prob", "Probability of the first state"), ("change", "Change caused by the evidence"),
                          ("target", "What it tells about the target"), ("status", "Review status"), ("tag", "First tag")):
            a = QAction(text, self)
            a.setCheckable(True)
            a.triggered.connect(lambda _=False, k=key: self.set_heat(k))
            self.heats.addAction(a)
            self.heat_actions[key] = a
            self._commands.append(("View: No node coloring" if not key else f"View: Color nodes by {text.lower()}", a))
        self.a_grid = A_("Dotted grid", self._toggle_grid, None, "grid", True, menu_path="View")
        self.a_snap = A_("Snap to grid", self._toggle_snap, None, None, True, menu_path="View")
        self.a_minimap = A_("Overview map", self._toggle_minimap, None, None, True, menu_path="View")
        self.a_fit = A_("Fit in view", lambda: self.view.fit(), "F", "fit", tip="Show the whole network", menu_path="View", canvas_only=True)
        self.a_zoom_in = A_("Zoom in", lambda: self.view.set_zoom(self.view.zoom() * 1.25), "Ctrl+=", "zoomin", menu_path="View")
        self.a_zoom_out = A_("Zoom out", lambda: self.view.set_zoom(self.view.zoom() / 1.25), "Ctrl+-", "zoomout", menu_path="View")
        self.a_zoom_100 = A_("Actual size", lambda: self.view.set_zoom(1.0), "Ctrl+0", menu_path="View")
        self.a_up = A_("Up one level", self.go_up, "Alt+Up", "up", tip="Leave this section", menu_path="View")
        self.a_isolate = A_("Isolate", self._isolate_switched, "Ctrl+I", "focus", checkable=True, menu_path="View",
                            tip="Click a node and everything else goes away: only what leads to it and what it leads to is left")
        self.a_play = A_("Playground", self.play, "Ctrl+P", "logic", menu_path="View",
                         tip="Think the network through without any numbers: only what leads to what, quick at any size.\n"
                             "Lock it when it is right, and bring in the real numbers")
        self.a_focus = A_("Focus on neighborhood", self.focus_neighborhood, None, "focus",
                          tip="Dim everything except the selected node, its parents, children and their other parents", menu_path="View")
        self.a_clear_hl = A_("Clear highlight", self.clear_highlight, None, menu_path="View")
        self.a_unverified = A_("Highlight what is not verified", self.highlight_unverified, None,
                               tip="Dim the nodes marked verified, so drafts and nodes that still need review stand out", menu_path="View")
        self.arrange_actions = {}
        for key, text, tip in ARRANGE:
            self.arrange_actions[key] = A_(text, lambda _=False, k=key: self.arrange(k), None, tip=tip, menu_path="Arrange")
        self.a_add_test = A_("Add a test of this node…", self.add_test, None,
                             tip="Add an imperfect measurement of the selected node, from its sensitivity and specificity", menu_path="Network")
        self.a_report = A_("Report…", self.report, None, "quote",
                           tip="A printable page with the numbers, sources and figures of the selected nodes, or of every node", menu_path="File")
        self.a_merge = A_("Merge another network into this one…", self.merge_file, None,
                          tip="Add the nodes of another file. Nodes with the same identifier are treated as the same node", menu_path="File")
        self.a_extract = A_("Selection as a new network", self.extract_selection, None,
                            tip="Open a copy of the selected nodes or sections in a new window, to save or export on its own", menu_path="File")

        self.a_group = A_("Group into section", self.group, "Ctrl+G", "submodel", tip="Put the selected nodes in a new section (a submodel)", menu_path="Network")
        self.a_ungroup = A_("Dissolve section", self.ungroup, "Ctrl+Shift+G", tip="Move the contents of the selected section up one level and remove the section (a submodel)", menu_path="Network")
        self.a_layout = A_("Tidy layout", self.tidy, "Ctrl+L", "layout", tip="Arrange nodes in columns, parents to the left of children", menu_path="Network")
        self.a_clear_ev = A_("Clear all evidence", self.doc.clear_all_evidence, "Ctrl+E", "clear", tip="Remove every finding and intervention", menu_path="Network")
        self.a_target = A_("Target", lambda: self.toggle_flag("target"), None, "target", tip="Mark as a node you are trying to work out  (T)", menu_path="Network")
        self.a_watch = A_("Watch", lambda: self.toggle_flag("watch"), None, "eye", tip="Keep in the Watch panel  (W)", menu_path="Network")
        self.a_settings = A_("Calculation settings…", self.calc_settings, menu_path="Network")
        self.a_save_lib = A_("Save selection to library", self.save_to_library, None, "star", menu_path="Network")

        self.a_gaps = A_("Gaps: what is missing or a guess", lambda: self.show_panel(self.gaps), None, "question", menu_path="Analyze")
        self.a_ask = A_("What to ask next", lambda: self.show_panel(self.asknext), None, "question", menu_path="Analyze")
        self.a_sens = A_("Sensitivity analysis", lambda: (self.sens.show_overlap(False), self.show_panel(self.sens)), None, "chart", menu_path="Analyze")
        self.a_overlap = A_("Check for double counting", lambda: (self.show_panel(self.sens), self.sens.show_overlap(True, run=True)), None, "path",
                            tip="Finds what may be in the network twice: once in a paper's number and once along another way", menu_path="Analyze")
        self.a_impact = A_("Evidence impact", lambda: self.show_panel(self.impact), None, "impact", menu_path="Analyze")
        self.a_scen = A_("Scenarios", lambda: self.show_panel(self.scenarios), None, "scenario", menu_path="Analyze")
        self.a_run_tests = A_("Run all tests", self._run_all_tests, tip="Check every scenario that has expected answers (test cases)",
                              menu_path="Analyze")
        self.a_path = A_("Show connection between two nodes", self.show_connection, None, "path",
                         tip="Select two nodes, then trace how information flows between them", menu_path="Analyze")
        self.a_mpe = A_("Most likely explanation…", self.mpe, menu_path="Analyze")
        self.a_console = A_("Console", lambda: self.show_panel(self.console), None, "terminal", menu_path="Analyze")
        self.a_time = A_("Time steps…", self.time_dialog,
                         tip="Nodes that change over time: how many steps, how long each is, and the answer as a curve", menu_path="Analyze")
        self.a_precise = A_("Calculate until precise…", self.precise_dialog,
                            tip="Keep sampling in the background until the answers are as precise as you ask, however long it takes", menu_path="Analyze")
        self.a_pause = A_("Pause the calculation", self.toggle_pause, tip="Pause or go on with the calculation that is running", menu_path="Analyze")
        self.a_stop = A_("Stop and keep the answers so far", self.stop_calc, tip="Stop the running calculation; the answers reached so far stay", menu_path="Analyze")
        self.a_continue = A_("Continue the long run", self.doc.continue_run, tip="Go on with a long run that was stopped or saved with the file", menu_path="Analyze")

        self.a_update = A_("Update from new data…", lambda: run_dialog(UpdateDialog(self.doc, self)), None, "data", menu_path="Data")
        self.a_test = A_("Test accuracy…", lambda: run_dialog(AccuracyDialog(self.doc, self)), None, "flask",
                         tip="Compare the network with one or more tables of real people", menu_path="Data")
        self.a_batch = A_("Score a file of cases…", lambda: run_dialog(BatchDialog(self.doc, self)), menu_path="Data")
        self.a_generate = A_("Generate cases…", lambda: run_dialog(GenerateDialog(self.doc, self)), menu_path="Data")
        self.a_evlib = A_("Evidence Library…", self.evidence_library, None, "library",
                          tip="Use rows of your literature spreadsheet as sources, or build a draft web from them", menu_path="Data")

        self.a_guide = A_("Guide", lambda: self.show_guide(""), "F1", "book", tip="Explanations of everything, with examples", menu_path="Help")
        self.a_tour = A_("Getting started in three minutes", lambda: self.show_guide("start"), menu_path="Help")
        self.a_keys = A_("Keyboard and mouse", lambda: self.show_guide("shortcuts"), menu_path="Help")
        self.a_about = A_("About", self.about, menu_path="Help")

    def _build_look_menu(self, m):
        """Choices of appearance: the accent color, the canvas and how many decimals a percentage gets.
        They are kept for this computer, not in the network file."""
        st = settings()

        def group(menu, key, default, choices, pick):
            g = QActionGroup(menu)
            now = str(st.value(key, default))
            for code, label in choices:
                a = menu.addAction(label)
                a.setCheckable(True)
                a.setChecked(str(code) == now)
                a.triggered.connect(lambda _on=False, c=code: pick(c))
                g.addAction(a)
                self._commands.append((f"Look: {menu.title()}: {label}", a))
            return g
        self._look_groups = [
            group(m.addMenu("Theme"), "look_theme", T.DEFAULT_THEME, [(k, v[0]) for k, v in T.THEMES.items()],
                  lambda c: self.set_look("look_theme", c)),
            group(m.addMenu("Accent color"), "look_accent", "", [(k, v[0]) for k, v in T.ACCENTS.items()],
                  lambda c: self.set_look("look_accent", c)),
            group(m.addMenu("Canvas"), "look_canvas", "default", [(k, v[0]) for k, v in T.CANVASES.items()],
                  lambda c: self.set_look("look_canvas", c)),
            group(m.addMenu("Motion"), "motion", "auto", [("auto", "As in Windows"), ("on", "On"), ("off", "Off")],
                  lambda c: settings().setValue("motion", c)),
            group(m.addMenu("Decimals in percentages"), "decimals", 1,
                  [(d, f"{d}   ({50 + 48.86543 if d else 99:.{d}f}%)") for d in range(0, 6)],
                  lambda c: self.set_look("decimals", c)),
        ]

    def set_look(self, key: str, value):
        st = settings()
        st.setValue(key, value)
        if key == "decimals":
            set_decimals(value)
        else:
            was = T.tokens()
            T.set_look(st.value("look_accent", ""), st.value("look_canvas", "default"), st.value("look_theme", T.DEFAULT_THEME))
            repaint_program(was)
        for w in WINDOWS:
            w.scene.setBackgroundBrush(T.qc(T.CANVAS))
            w.scene.refresh(relayout=True)
            w._results_changed()
            w.outline.rebuild()
            w.toast._tint()
            # parts that were built with the old colors or the old number of decimals are built again
            w.inspector.show_selection(*w.inspector.sel, force=True)
            for child in w.findChildren(QWidget):
                QWidget.update(child)
            w.scene.update()
            w.view.viewport().repaint()

    def _build_menus(self):
        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.setToolTipsVisible(True)
        m.addActions([self.a_new, self.a_open])
        self.recent_menu = m.addMenu("Open recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        m.addActions([self.a_save, self.a_save_as, self.a_snapshot])
        m.addSeparator()
        imp = m.addAction("Import…", self.import_dialog)
        imp.setToolTip("Excel workbook (.xlsx), GeNIe (.xdsl), Hugin (.net), BIF, XMLBIF, Netica (.dne)")
        self._commands.append(("Import from Excel or another program", imp))
        m.addAction(self.a_merge)
        exp = m.addMenu("Export")
        exp.setToolTipsVisible(True)
        self.export_menu = exp
        a = exp.addAction("Excel workbook (.xlsx)…", lambda: self.export_format(".xlsx"))
        a.setToolTip("Everything in sheets you can edit: nodes, connections, sources, numbers, files")
        self._commands.append(("Export: Excel workbook (.xlsx)", a))
        exp.addSeparator()
        for ext, label in ((".xdsl", "GeNIe / SMILE (.xdsl)"), (".net", "Hugin (.net)"), (".bif", "BIF (.bif)"), (".xml", "XMLBIF (.xml)"),
                           (".dne", "Netica (.dne)"), (".json", "Plain JSON (.json)")):
            a = exp.addAction(label + "…", lambda e=ext: self.export_format(e))
            self._commands.append((f"Export: {label}", a))
        exp.addSeparator()
        for key, label in (("py", "Python script, standalone (.py)"), ("pgmpy", "Python script for pgmpy (.py)"), ("r", "R script for bnlearn (.R)")):
            a = exp.addAction(label + "…", lambda k=key: self.export_code(k))
            self._commands.append((f"Export: {label}", a))
        exp.addSeparator()
        for ext, label in ((".uai", "UAI (.uai)"), (".graphml", "GraphML structure (.graphml)"), (".dot", "Graphviz DOT (.dot)")):
            a = exp.addAction(label + "…", lambda e=ext: self.export_format(e))
            self._commands.append((f"Export: {label}", a))
        exp.addSeparator()
        exp.addActions([self.a_csv, self.a_picture, self.a_report])
        exp.addSeparator()
        exp.addAction(self.a_extract)
        exp.addAction("Which format for which program?", lambda: self.show_guide("formats"))
        m.addSeparator()
        m.addAction("Close window", self.close, QKeySequence("Ctrl+W"))
        m.addAction("Exit", QApplication.closeAllWindows)     # every open window, each asking about unsaved changes

        m = mb.addMenu("&Edit")
        m.addActions([self.a_undo, self.a_redo])
        m.addSeparator()
        m.addActions([self.a_cut, self.a_copy, self.a_paste, self.a_dup, self.a_delete])
        m.addSeparator()
        m.addActions([self.a_select_all, self.a_rename, self.a_find])
        m.addSeparator()
        m.addAction(self.a_link_maybe)

        m = mb.addMenu("&View")
        m.addAction(self.a_medical)
        m.addSeparator()
        sm = m.addMenu("Show nodes as")
        sm.addActions(self.displays.actions())
        cm = m.addMenu("Color nodes by")
        cm.addActions(self.heats.actions())
        m.addActions([self.a_strength, self.a_labels, self.a_maybe, self.a_unsourced, self.a_bands])
        m.addSeparator()
        m.addActions([self.a_play, self.a_isolate, self.a_focus, self.a_unverified, self.a_clear_hl])
        m.addSeparator()
        m.addActions([self.a_fit, self.a_zoom_in, self.a_zoom_out, self.a_zoom_100, self.a_up])
        m.addSeparator()
        m.addActions([self.a_grid, self.a_snap, self.a_minimap])
        self._build_look_menu(m.addMenu("Look"))
        pm = m.addMenu("Panels")
        for dock in (self.dock_left, self.dock_insp, self.dock_guide, self.dock_bottom):
            pm.addAction(dock.toggleViewAction())
        pm.addSeparator()
        pm.addAction("Reset panels", self.reset_panels)

        m = mb.addMenu("&Network")
        add = m.addMenu("Add")
        for key in ("chance", "decision", "utility", "submodel", "note"):
            add.addAction(T.icon(key, T.TEXT_2, 18), self.tool_actions[key].text(), lambda k=key: self.add_at(k, self._view_center()))
        m.addSeparator()
        m.addActions([self.a_target, self.a_watch, self.a_clear_ev])
        m.addSeparator()
        m.addActions([self.a_group, self.a_ungroup, self.a_layout, self.a_by_type])
        self.arrange_menu = m.addMenu("Arrange")
        self._fill_arrange(self.arrange_menu)
        m.addSeparator()
        m.addActions([self.a_add_test, self.a_save_lib, self.a_settings])

        m = mb.addMenu("&Analyze")
        m.addActions([self.a_gaps, self.a_ask, self.a_sens, self.a_impact, self.a_scen, self.a_run_tests])
        m.addSeparator()
        m.addActions([self.a_path, self.a_mpe, self.a_time])
        m.addSeparator()
        m.addActions([self.a_bands, self.a_strength, self.a_console])
        m.addSeparator()
        m.addActions([self.a_precise, self.a_pause, self.a_stop, self.a_continue])

        m = mb.addMenu("&Data")
        m.addActions([self.a_evlib])
        m.addSeparator()
        m.addActions([self.a_update, self.a_test, self.a_batch, self.a_generate])

        m = mb.addMenu("&Help")
        m.addActions([self.a_guide, self.a_tour, self.a_keys])
        m.addSeparator()
        from ..app import can_associate
        if can_associate():
            a = m.addAction("Put a shortcut on the desktop", self.make_shortcut)
            a.setToolTip("An icon on the desktop that starts this copy of the program")
            a = m.addAction("Add to the Start menu", self.make_start_menu)
            a.setToolTip("Find the program by typing its name after pressing the Windows key")
            a = m.addAction("Open .dwm files with this program", self.associate_files)
            a.setToolTip("Double-clicking a .dwm file then opens it here")
        m.addAction("Open the problem log", self.open_log)
        m.addAction(self.a_about)
        for menu in mb.findChildren(QMenu):
            menu.setToolTipsVisible(True)

    def _build_toolbar(self):
        tb = self.main_bar = QToolBar("Main")
        tb.setObjectName("Main")
        tb.setMovable(False)
        tb.setIconSize(QSize(18, 18))
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.addToolBar(tb)
        tb.addActions([self.a_new, self.a_open, self.a_save])
        tb.addSeparator()
        tb.addActions([self.a_undo, self.a_redo])
        tb.addSeparator()
        for key in ("select", "chance", "arrow"):
            tb.addAction(self.tool_actions[key])
            if key != "select":
                b = tb.widgetForAction(self.tool_actions[key])
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        more = QToolButton()
        more.setIcon(T.icon("plus", T.CHROME_TEXT, 18))
        more.setToolTip("Add a decision, a utility, a section or a note")
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        mm = QMenu(more)
        for key in ("decision", "utility", "submodel", "note"):
            mm.addAction(self.tool_actions[key])
        mm.setToolTipsVisible(True)
        more.setMenu(mm)
        tb.addWidget(more)
        self._worded = [tb.widgetForAction(self.tool_actions[k]) for k in ("chance", "arrow")]
        tb.addSeparator()
        tb.addAction(self.a_clear_ev)
        b = tb.widgetForAction(self.a_clear_ev)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.a_clear_ev.setIconText("Clear")
        self._worded.append(b)
        tb.addSeparator()
        tb.addAction(self.a_isolate)
        b = tb.widgetForAction(self.a_isolate)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._worded.append(b)
        tb.addAction(self.a_play)
        b = tb.widgetForAction(self.a_play)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._worded.append(b)
        tb.addActions([self.a_layout, self.a_fit])
        # the bar has its own background color, so its icons do too; in menus these commands are words only
        for a_, name in ((self.a_new, "new"), (self.a_open, "open"), (self.a_save, "save"), (self.a_undo, "undo"),
                         (self.a_redo, "redo"), (self.a_clear_ev, "clear"), (self.a_layout, "layout"), (self.a_fit, "fit"), (self.a_isolate, "focus"), (self.a_play, "logic"),
                         (self.a_guide, "book"), (self.dock_bottom.toggleViewAction(), "chart"),
                         (self.tool_actions["select"], "pointer"), (self.tool_actions["chance"], "chance"),
                         (self.tool_actions["arrow"], "arrow")):
            a_.setIcon(T.icon(name, T.CHROME_TEXT, 18))
            a_.setIconVisibleInMenu(False)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)
        sb = QToolButton()
        sb.setIcon(T.icon("search", T.CHROME_TEXT, 16))
        sb.setText("Search or enter    Ctrl+K")
        sb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        sb.setStyleSheet(f"QToolButton {{ border: 1px solid {T.CHROME_HOVER}; border-radius: 6px; padding: 5px 12px; color: {T.CHROME_TEXT}; background: {T.CHROME_HOVER}; }}"
                         f"QToolButton:hover {{ border-color: {T.ACCENT}; }}")
        sb.clicked.connect(self.palette.open_at)
        sb.setMinimumWidth(190)
        sb.setToolTip("Find a node, or type a finding: its name and a state or a number, such as “heavy traffic yes” (Ctrl+K)")
        tb.addWidget(sb)
        tb.addSeparator()
        a = self.dock_bottom.toggleViewAction()
        a.setToolTip("Show or hide the analysis panels: what to ask next, sensitivity, scenarios, the console…")
        tb.addAction(a)
        b = tb.widgetForAction(a)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._worded.append(b)
        tb.addAction(self.a_guide)
        b = tb.widgetForAction(self.a_guide)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._worded.append(b)
        self._search_button = sb
        self._roomy = True

    def _fit_to_width(self):
        """A narrow window keeps every button: the words beside the icons go (they stay as tool tips), the search
        box shrinks to its icon."""
        if not hasattr(self, "_roomy"):
            return
        if self._roomy:                         # with the words and the letters there are now
            self._wide = self.main_bar.sizeHint().width()
        roomy = self.width() >= self._wide
        if roomy != self._roomy:
            self._roomy = roomy
            show_words((*self._worded, self._search_button), roomy)
            self._search_button.setMinimumWidth(190 if roomy else 0)

    def _build_status(self):
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        self.count_label = QLabel()
        self.method_label = QLabel()
        self.method_btn = HelpButton("method")
        self.pe_label = QLabel()
        self.zoom_label = QLabel("100%")
        self.mode_label = link("", lambda: self.set_medical(not MD.is_on(self.doc.net)), MODE_TIP + "\nClick to switch.")
        self.calc_bar = QProgressBar()
        self.calc_bar.setFixedWidth(150)
        self.calc_bar.setFixedHeight(14)
        self.calc_bar.setTextVisible(False)
        self.calc_label = QLabel()
        self.calc_pause = tool("pause", "Pause the calculation", self.toggle_pause, size=16)
        self.calc_stop = tool("stop", "Stop and keep the answers so far", self.stop_calc, size=16)
        for w in (self.calc_label, self.calc_bar, self.calc_pause, self.calc_stop):
            sb.addPermanentWidget(w)
            w.hide()
        for w in (self.mode_label, self.pe_label, self.count_label, self.method_label, self.method_btn, self.zoom_label):
            if isinstance(w, QLabel):
                w.setStyleSheet(f"color: {T.TEXT_2}; padding: 0 8px;")
            sb.addPermanentWidget(w)
        self.calc_label.setStyleSheet(f"color: {T.TEXT_2}; padding: 0 6px;")

    # ------------------------------------------------------------------ document events
    def _title(self):
        self.setWindowTitle(f"{self.doc.title()} – {APP_NAME}")
        self.a_undo.setEnabled(self.doc.can_undo())
        self.a_redo.setEnabled(self.doc.can_redo())
        self.a_undo.setText(f"Undo {self.doc.undo_label()}".strip())
        self.a_redo.setText(f"Redo {self.doc.redo_label()}".strip())
        self.a_undo.setToolTip(f"Undo {self.doc.undo_label()}  (Ctrl+Z)".replace("  (", " (" if not self.doc.undo_label() else "  ("))
        self.a_redo.setToolTip(f"Redo {self.doc.redo_label()}  (Ctrl+Y)")

    def _loaded(self):
        """A network was opened in this window: reset the view state and sync the toggles."""
        net = self.doc.net
        self.scene.ctx.submodel = ""
        self.isolate.trail, self.isolate.board.nid = [], None
        self.scene.changes.forget()
        self._behind = self.scene.missed = False    # everything is drawn anew below
        self.stage.setCurrentWidget(self.view)
        self.scene.ctx.highlight_nodes = self.scene.ctx.highlight_arcs = None
        self.scene.ctx.highlight_plain = False
        st = settings()
        self.scene.snap = st.value("snap", False, type=bool)
        self.view.show_grid = st.value("grid", True, type=bool)
        self.minimap.set_enabled(st.value("map_open", False, type=bool))
        net.engine().sample_count = int(net.settings.get("samples", 20000))
        self._big = len(net.nodes) > MANY_NODES     # as it was opened: isolating does not switch itself on while one builds
        self._sync_toggles()
        self.scene.rebuild()
        self.outline.rebuild()
        self.crumb.refresh()
        self.inspector.show_selection((), (), (), force=True)
        QTimer.singleShot(0, self._first_fit)
        page = self.doc.play
        if page is not None and len(page) and (not net.nodes or page.extra.get("open")):
            self.play()                 # it was saved from there, or there is nothing else in the file

    def _first_fit(self):
        self.view.fit()
        self.minimap.place()
        self._status()

    def _sync_toggles(self):
        s = self.doc.net.settings
        medical = MD.is_on(self.doc.net)
        self.mode_label.setText("Medical mode" if medical else "General mode")
        pairs = [(self.a_isolate, bool(s.get("isolate", self._big))), (self.a_medical, medical), (self.a_by_type, bool(s.get("by_type", False))), (self.a_strength, bool(s.get("show_strength", False))), (self.a_labels, bool(s.get("show_labels", True))),
                 (self.a_maybe, s.get("show_maybe", True) is not False),
                 (self.a_unsourced, bool(s.get("dash_unsourced", False))), (self.a_bands, bool(self.doc.show_bands)),
                 (self.a_grid, self.view.show_grid), (self.a_snap, self.scene.snap), (self.a_minimap, self.minimap.enabled)]
        for a, on in pairs:
            a.blockSignals(True)
            a.setChecked(on)
            a.blockSignals(False)
        self.display_actions.get(s.get("display", "bars"), self.display_actions["bars"]).setChecked(True)
        self.heat_actions.get(s.get("heat", ""), self.heat_actions[""]).setChecked(True)

    def _doc_changed(self, kind, origin):
        if origin == "canvas-move":
            return
        if self._play is not None:
            self._play.network_changed()
        if self.playing():
            self._behind = True
            return
        if self._rename_target_gone():
            self._cancel_rename()
        if kind in ("structure", "all"):
            if origin != "load":            # (`_loaded` has just drawn it)
                self.scene.rebuild()
            self.crumb.refresh()
            if kind == "all":
                self._sync_toggles()
        elif kind in ("info", "look"):
            self.scene.refresh(relayout=True)
            self.crumb.refresh()
        elif kind == "evidence":
            self.crumb.refresh()
        if self.isolated() and kind != "evidence":
            self.isolate.refresh()
        if self.scene.ctx.renaming:
            self._place_rename()        # the box may have moved or changed size (an undo, a new layout)
        self._update_actions()

    def _results_changed(self):
        if self.playing():
            self._behind = True
            self._play.numbers_changed()
            if self.doc.results is not None and self.doc.results.error:
                self.say(self.doc.results.error)
            return
        self.scene.changes.results()
        self.scene.refresh()
        self.isolate.board.update()
        self._status()
        r = self.doc.results
        if r is not None and r.error:
            self.say(r.error)

    def _edit_hints(self):
        """The nodes and arrows an edit is most likely about: what is selected and what the Inspector shows."""
        nodes, arcs, _subs, _notes = self.scene.selected()
        nodes, arcs = list(nodes), [tuple(k) for k in arcs]
        page = getattr(self.inspector, "page", None)
        nid = getattr(page, "nid", None)
        if nid:
            nodes.append(nid)
        net = self.doc.net
        asked = {i for i in nodes if i in net.nodes}
        if asked:                             # a node and its next-step copy change their states together
            nodes += [net.nodes[i].later_of for i in asked if net.nodes[i].later_of]
            if any(n.later_of for n in net.nodes.values() if n.later_of in asked):
                nodes += [n.id for n in net.nodes.values() if n.later_of in asked]
        key = getattr(page, "key", None)
        if isinstance(key, tuple) and len(key) == 2:
            arcs.append(key)
        return nodes, arcs

    # ---- background calculation
    def _calc_changed(self):
        doc = self.doc
        info_ = doc.calc_info
        busy = info_ is not None
        for w in (self.calc_label, self.calc_bar, self.calc_pause, self.calc_stop):
            w.setVisible(busy)
        self.a_pause.setEnabled(doc.job is not None)
        self.a_stop.setEnabled(doc.job is not None)
        self.a_continue.setEnabled(not busy and bool(doc.precise) and doc.saved_run is not None)
        paused = doc.job is not None and doc.job.paused
        self.a_pause.setText("Go on with the calculation" if paused else "Pause the calculation")
        self.calc_pause.setToolTip("Go on with the calculation" if paused else "Pause the calculation")
        self.calc_pause.setIcon(T.icon("play" if paused else "pause", T.TEXT_2, 16))
        if not busy:
            self._status()
            return
        count, goal = int(info_.get("count", 0)), max(1, int(info_.get("goal", 1)))
        if info_.get("phase") == "Stopping":
            self.calc_bar.setRange(0, 0)
            text = "Stopping after this batch…"
        elif info_.get("phase") in ("Waiting", "Preparing") or count == 0:
            self.calc_bar.setRange(0, 0)           # busy indicator
            text = "Preparing…"
        else:
            self.calc_bar.setRange(0, 1000)
            self.calc_bar.setValue(int(1000 * min(1.0, count / goal)))
            text = f"Calculating… {count:,} of {goal:,} samples"
            err = info_.get("error")
            if err is not None and doc.precise:
                text = f"Calculating… {count:,} samples, within ±{_pc(err)} (goal ±{_pc(doc.precise['tolerance'])})"
        if paused:
            text = "Paused. " + text.replace("Calculating… ", "")
        self.calc_label.setText(text)
        self._status()

    def toggle_pause(self):
        j = self.doc.job
        if j is not None:
            self.doc.pause_job(not j.paused)

    def stop_calc(self):
        if self.doc.job is not None:
            self.doc.stop_job()
            self.say("Stopping…")

    def time_dialog(self, node_id: str | None = None):
        if not node_id:
            nodes, *_ = self.scene.selected()
            node_id = nodes[0] if nodes else None
            n = self.doc.net.nodes.get(node_id) if node_id else None
            if n is not None and n.later_of:
                node_id = n.later_of
        run_dialog(TimeDialog(self.doc, self, node_id, open_network=self.open_network))

    def precise_dialog(self):
        doc = self.doc
        net = doc.net
        r = doc.results
        if not doc.heavy() and r is not None and r.method == "exact":
            info(self, "Calculate until precise", "This network is calculated exactly, so every answer is already "
                 "as precise as it can be. Nothing needs to run.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Calculate until precise")
        lay = QVBoxLayout(dlg)
        tg = [n.name for n in net.nodes.values() if n.target]
        about = QLabel("The network is sampled in the background until every answer"
                       + (f" for the target{'s' if len(tg) != 1 else ''} ({', '.join(tg[:4])}{'…' if len(tg) > 4 else ''})" if tg else "")
                       + " is known to within the share of itself chosen below, or the largest number of samples is reached. "
                       "You can keep working, pause or stop at any time; a stopped run can be continued later, also after "
                       "saving and reopening the file.")
        about.setWordWrap(True)
        about.setMinimumWidth(460)
        lay.addWidget(row(about, HelpButton("precise"), None))
        form = QFormLayout()
        tol = QDoubleSpinBox()
        tol.setRange(0.1, 50.0)
        tol.setDecimals(1)
        tol.setSuffix(" % of the answer")
        tol.setValue(float(net.settings.get("precise_tolerance", 0.05)) * 100)
        tol.setToolTip("5% means: an answer of 1 in 100,000 is known to lie between about 1 in 95,000 and 1 in 105,000.")
        form.addRow("Each answer known to within ±", tol)
        cap = QSpinBox()
        cap.setRange(10_000, 2_000_000_000)
        cap.setSingleStep(1_000_000)
        cap.setGroupSeparatorShown(True)
        cap.setValue(int(net.settings.get("precise_max", 10_000_000)))
        form.addRow("Stop after at most this many samples", cap)
        lay.addLayout(form)
        if not tg:
            hint = QLabel("No node is marked as a target, so every node has to reach the precision. Mark the nodes you care "
                          "about as targets (press T) to finish much sooner.")
            hint.setWordWrap(True)
            hint.setStyleSheet(f"color: {T.TEXT_2};")
            lay.addWidget(hint)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Start")
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if run_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        if (net.settings.get("precise_tolerance"), net.settings.get("precise_max")) != (tol.value() / 100, cap.value()):
            net.settings["precise_tolerance"] = tol.value() / 100
            net.settings["precise_max"] = cap.value()
            doc.commit("Precision settings", "info")
        doc.run_precise(tol.value() / 100, cap.value())

    def _status(self):
        if self.playing():
            self.play_status(self._play.count())
            return
        net = self.doc.net
        key = (id(net), net.struct_rev, len(net.arcs))
        if getattr(self, "_used_key", None) != key:
            self._used_key, self._used_count = key, sum(1 for a in net.arcs.values() if a.used)
        used = self._used_count
        self.count_label.setText(f"{len(net.nodes):,} node{'' if len(net.nodes) == 1 else 's'} · {used:,} arrow{'' if used == 1 else 's'}" + (f" · {len(net.arcs) - used:,} reference" if len(net.arcs) != used else ""))
        r = self.doc.results
        if r is None:
            self.method_label.setText("Not calculated")
            self.pe_label.setText("")
            return
        if r.error:
            self.method_label.setText("Evidence is impossible")
            self.method_label.setStyleSheet(f"color: {T.BAD}; padding: 0 8px; font-weight: 600;")
            self.pe_label.setText("")
            return
        self.method_label.setStyleSheet(f"color: {T.TEXT_2}; padding: 0 8px;")
        if r.problem:
            self.method_label.setText("Some nodes are not calculated")
            self.method_label.setStyleSheet(f"color: {T.BAD}; padding: 0 8px; font-weight: 600;")
            self.method_label.setToolTip(r.problem)
            self.pe_label.setText("")
            return
        if r.method == "exact":
            self.method_label.setText("Exact")
            self.method_label.setToolTip(f"Every answer is exact. Largest cluster: {r.treewidth + 1} nodes.")
        elif r.method == "mixed":
            self.method_label.setText("Exact for targets, ≈ elsewhere")
            self.method_label.setToolTip("The whole web is too dense for exact calculation within the memory limit. "
                                         "Targets are exact; other nodes are estimated by sampling.")
        else:
            # while a run is still going the count is in the progress text; two numbers side by side
            # (this answer's and the run's) only look like a disagreement
            self.method_label.setText("≈ Sampling (so far)" if r.partial else f"≈ Sampling ({r.samples:,})")
            self.method_label.setToolTip("Answers are estimated by simulating cases, each with its own margin of error "
                                         "(select a node to see it). Mark targets to get exact answers for them, or use "
                                         "Analyze > Calculate until precise.")
        if r.weak and not r.partial:
            self.method_label.setText("≈ Too few usable samples")
            self.method_label.setStyleSheet(f"color: {T.BAD}; padding: 0 8px; font-weight: 600;")
            self.method_label.setToolTip(r.weak)
        if r.scope == "targets":
            self.method_label.setText(self.method_label.text() + " · targets only")
        if self.doc.stale:
            self.method_label.setText("Showing earlier answers")
            self.method_label.setStyleSheet(f"color: {T.WARN}; padding: 0 8px; font-weight: 600;")
            self.method_label.setToolTip("The network changed and is being recalculated. The numbers on screen belong to "
                                         "the state before the change until the new ones arrive.")
        obs = [e for e in net.evidence.values() if e.get("kind") != "do"]
        if obs and G.evidence_waits(self.doc.net):
            self.pe_label.setText("")           # how likely the findings are together needs a number nobody gave
        elif obs:
            p = math.exp(r.log_pe) if r.log_pe > -700 else 0.0
            self.pe_label.setText(f"These findings together: {pct(p)}")
            self.pe_label.setToolTip("How likely this combination of findings is under the model, before knowing anything else.")
        else:
            self.pe_label.setText("")

    def _selection_changed(self):
        if self._closing or self._between:
            return
        nodes, arcs, subs, notes = self.scene.selected()
        if self._rename_edit is not None:
            key = self.scene.ctx.renaming or ""
            if not (len(nodes) + len(subs) == 1 and not arcs and (nodes == [key] or ["@" + s for s in subs] == [key])):
                self._commit_rename()       # the name box belongs to the selected box only
        bundle = self.scene.selected_bundle() if not (nodes or arcs or subs) else None
        if bundle:
            self.inspector.show_bundle(bundle)
        else:
            self.inspector.show_selection(nodes, arcs, subs)
        if len(nodes) == 1 and not arcs and not subs:
            self.outline.reveal(nodes[0])
        else:
            self.outline.reveal(None)       # no single node is selected: the outline marks none
        self._update_actions()

    def _update_actions(self):
        nodes, arcs, subs, notes = self.scene.selected()
        any_sel = bool(nodes or arcs or subs or notes)
        for a in (self.a_cut, self.a_copy, self.a_dup, self.a_save_lib):
            a.setEnabled(bool(nodes))
        self.a_delete.setEnabled(any_sel)
        self.a_group.setEnabled(bool(nodes or subs))
        self.a_ungroup.setEnabled(bool(subs))
        self.a_target.setEnabled(bool(nodes))
        self.a_watch.setEnabled(bool(nodes))
        self.a_focus.setEnabled(len(nodes) == 1)
        self.a_path.setEnabled(len(nodes) == 2)
        self.a_rename.setEnabled(len(nodes) + len(subs) == 1)
        self.a_clear_ev.setEnabled(bool(self.doc.net.evidence))
        self.a_up.setEnabled(bool(self.scene.ctx.submodel))
        self.a_clear_hl.setEnabled(self.scene.ctx.highlight_nodes is not None)
        for key, a in self.arrange_actions.items():
            a.setEnabled(len(nodes) + len(subs) >= (3 if key in ("hspace", "vspace") else 2))
        self.a_add_test.setEnabled(len(nodes) == 1)
        self.a_extract.setEnabled(bool(nodes or subs))
        self.a_undo.setEnabled(self.doc.can_undo())
        self.a_redo.setEnabled(self.doc.can_redo())

    def say(self, text: str, action: tuple | None = None):
        self.toast.show_message(text, action=action)

    def _outdated(self, kind: str, _origin=None):
        """A message that offers to fix something goes when the network changes: it may be fixed by now."""
        if self.toast.isVisible() and self.toast._action is not None and kind in ("structure", "params", "evidence", "all"):
            self.toast.hide()

    def _finding_entered(self, nid: str):
        """Something was observed. When it cannot reach what is next to it, say why, with a button that fixes it:
        otherwise the bars just stay as they were and it looks as if the program did nothing."""
        r = self.doc.results
        if self._closing or self.doc.net.evidence.get(nid) is None or r is None or r.error:
            return
        why = F.after_finding(self.doc.net, nid)
        if why is None:
            return
        if self.playing():
            self.say(why["text"])
            return
        key = why["arrow"]
        self.say(why["text"], (self._fix_words(key), lambda: self.fix_arrow(key)) if key is not None else None)

    def _fix_words(self, key) -> str:
        a = self.doc.net.arcs.get(tuple(key))
        if a is not None and not a.used and K.why_not(self.doc.net, *key):
            return "Use the arrow"
        return "Set its numbers…"

    def fix_arrow(self, key):
        """Give an arrow without effect its numbers: a study that waits there first, else the short form."""
        net = self.doc.net
        key = tuple(key)
        a = net.arcs.get(key)
        if a is None:
            return
        if K.why_not(net, *key):                # a ratio does not fit: open the child, where its table is
            if not a.used:
                try:
                    net.set_arc_used(*key, True)
                except ModelError as e:
                    self.say(str(e))
                    return
                self.doc.commit("Use arrow in calculation", "structure")
            self.go_to_node(key[1])
            self.inspector.show_tab("Numbers")
            self.say(f"Fill in the chances of {net.nodes[key[1]].name} on the right: one row for each state of {net.nodes[key[0]].name}.")
            return
        good = [s for s in RK.ranked(a.sources, net) if usable(s, ("arc",) + key) and K.kind_of(s.measure) in ("odds", "risk")
                and not RK.is_retracted(s) and not BR.no_fit(s)]
        marked, plain = [s for s in good if s.used], [s for s in good if not BR.only_about(s)]
        only = (marked or plain)[0] if len(marked or plain) == 1 else None
        if only is None and good:
            self.go_to_arc(key)
            self.inspector.show_tab("Sources")
            self.say("Pick a study: “Use this number”.")
            return
        self._arrow_form(key, only)

    def _arrow_form(self, key, source=None, drawn=False):
        self._form = open_arrow_numbers(self.doc, key, source, drawn, self)
        return self._form

    def _offer_numbers(self, key):
        """Right after an arrow was drawn: ask how strong it is, when two numbers are enough to say so."""
        if not self._closing and asks_when_drawn() and K.offer(self.doc.net, *key):
            self._arrow_form(key, drawn=True)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit_to_width()
        QTimer.singleShot(0, self.minimap.place)

    def showEvent(self, ev):
        super().showEvent(ev)
        QTimer.singleShot(0, self.minimap.place)

    # ------------------------------------------------------------------ navigation
    def enter_submodel(self, sid: str):
        if sid and sid not in self.doc.net.submodels:
            return
        if self.scene.ctx.submodel == sid:
            return
        self._cancel_rename()
        self.scene.ctx.submodel = sid
        self.scene.clearSelection()
        self.scene.rebuild()
        self.crumb.refresh()
        self.view.fit()
        self.minimap.place()
        self._update_actions()

    def go_up(self):
        cur = self.scene.ctx.submodel
        if cur:
            self.enter_submodel(self.doc.net.submodels[cur].parent)
            it = self.scene.ctx.items.get("@" + cur)
            if it is not None:
                it.setSelected(True)

    def go_to_node(self, nid: str):
        net = self.doc.net
        n = net.nodes.get(nid)
        if n is None:
            return
        if self.isolated():
            self.isolate_node(nid)
            self.dock_insp.raise_()
            return
        if self.scene.ctx.submodel != n.submodel:
            self.enter_submodel(n.submodel)
        it = self.scene.node_item(nid)
        if it is None:
            return
        self.scene.clearSelection()
        it.setSelected(True)
        if self.view.zoom() < 0.55:
            self.view.set_zoom(0.9)
        vis = self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        if not vis.adjusted(60, 40, -60, -40).contains(it.pos()):
            self.view.centerOn(it)
        self.dock_insp.raise_()

    def go_to_arc(self, key):
        net = self.doc.net
        key = tuple(key)
        a = net.arcs.get(key)
        if a is None:
            return
        self.show_everything()
        child = net.nodes[a.child]
        parent = net.nodes[a.parent]
        target = child.submodel if child.submodel == parent.submodel else ""
        if child.submodel != parent.submodel:
            target = child.submodel
        if self.scene.ctx.submodel != target:
            self.enter_submodel(target)
        self.scene.clearSelection()
        for it in self.scene.items():
            if isinstance(it, ArcItem) and not it.aggregated and it.arc.key == key:
                it.setSelected(True)
                self.view.centerOn(it)
                break
        else:
            # the arrow crosses a section boundary, so it is not drawn on its own: show its child and open its page
            self.go_to_node(a.child)
            self.inspector.show_arc(key)
        self.dock_insp.raise_()

    def enter_finding(self, nid: str, state=None, value=None):
        """Go to a node and say what is the case there (the search box). Neither state nor value: take it back."""
        if nid not in self.doc.net.nodes:
            return
        self.go_to_node(nid)
        if value is not None:
            self.doc.set_value(nid, value)
        else:
            self.doc.set_evidence(nid, None if state is None else "hard", state)

    def _view_center(self) -> QPointF:
        return self.view.mapToScene(self.view.viewport().rect().center())

    def show_panel(self, panel):
        self.dock_bottom.show()
        self.dock_bottom.raise_()
        self.bottom.setCurrentWidget(panel)

    def show_guide(self, topic: str = ""):
        self.dock_guide.show()
        self.dock_guide.raise_()
        if topic:
            self.guide.show_topic(topic)
        elif not self.guide.current:
            self.guide.show_index()

    def _goto_from_bus(self, where):
        """Show a node, an arrow, a submodel or the network page: asked for by a link somewhere in this window."""
        if current_main() is not self or not where:
            return
        net = self.doc.net
        if where[0] == "node" and where[1] in net.nodes:
            self.go_to_node(where[1])
        elif where[0] == "arc" and (where[1], where[2]) in net.arcs:
            self.inspector.show_arc((where[1], where[2]))
        elif where[0] == "sub" and where[1] in net.submodels:
            self.enter_submodel(net.submodels[where[1]].parent)
            self.scene.clearSelection()
            it = self.scene.ctx.items.get("@" + where[1])
            if it is not None:
                it.setSelected(True)
        else:
            self.scene.clearSelection()
            self.inspector.show_selection((), (), (), force=True)

    def _guide_from_bus(self, topic):
        if current_main() is not self:
            return
        modal = QApplication.activeModalWidget()
        if modal is not None:
            # the main window is blocked while a dialog is open, so the page opens beside the dialog instead
            dlg = QDialog(modal)
            dlg.setWindowTitle("Guide")
            dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            lay = QVBoxLayout(dlg)
            lay.setContentsMargins(0, 0, 0, 0)
            g = GuidePanel()
            lay.addWidget(g)
            g.show_topic(topic)
            dlg.resize(460, 620)
            dlg.show()
            return
        self.show_guide(topic)

    def reset_panels(self):
        for dock, area in ((self.dock_left, Qt.DockWidgetArea.LeftDockWidgetArea), (self.dock_insp, Qt.DockWidgetArea.RightDockWidgetArea),
                           (self.dock_guide, Qt.DockWidgetArea.RightDockWidgetArea), (self.dock_bottom, Qt.DockWidgetArea.BottomDockWidgetArea)):
            dock.setFloating(False)
            self.addDockWidget(area, dock)
            dock.setVisible(dock is not self.dock_bottom)
        self.tabifyDockWidget(self.dock_insp, self.dock_guide)
        self.dock_insp.raise_()
        self.resizeDocks([self.dock_left, self.dock_insp], [LEFT_WIDE, RIGHT_WIDE], Qt.Orientation.Horizontal)
        self.resizeDocks([self.dock_bottom], [310], Qt.Orientation.Vertical)

    # ------------------------------------------------------------------ tools and settings
    def set_tool(self, key: str):
        self.scene.tool = key
        self.tool_actions[key].setChecked(True)
        self.view.setDragMode(CanvasView.DragMode.RubberBandDrag if key == "select" else CanvasView.DragMode.NoDrag)
        self.view.viewport().setCursor(Qt.CursorShape.ArrowCursor if key == "select" else Qt.CursorShape.CrossCursor)
        tips = {"chance": "Click on the canvas to place a node. Esc to stop.", "decision": "Click to place a decision node.",
                "utility": "Click to place a utility node.", "arrow": "Drag from one node to another to draw an arrow. Esc to stop.",
                "submodel": "Click to place an empty section.", "note": "Click to place a note."}
        if key in tips:
            self.statusBar().showMessage(tips[key], 6000)
        elif self.statusBar().currentMessage() in tips.values():
            self.statusBar().clearMessage()
        self.scene.update()

    def set_setting(self, key, value, relayout: bool = False):
        net = self.doc.net
        if net.settings.get(key) == value:
            return
        net.settings[key] = value
        self.doc.commit("Change view", "look", origin="view-setting")
        self.scene.refresh(relayout=True)

    def set_medical(self, on: bool):
        """Sort the nodes the way a visit note is laid out, or by their general types. The numbers stay as they are."""
        net = self.doc.net
        settings().setValue("medical", "1" if on else "0")
        if MD.is_on(net) != bool(on):
            net.settings["medical"] = bool(on)
            if net.settings.get("by_type"):
                self._place_by_type()
            self.doc.commit("Medical mode" if on else "General mode", "all" if net.settings.get("by_type") else "info")
            self.say("Medical mode: the nodes are sorted the way a visit note is laid out." if on else
                     "General mode: the nodes are sorted by their general types.")
        self._sync_toggles()

    def set_by_type(self, on: bool):
        net = self.doc.net
        if bool(net.settings.get("by_type")) == bool(on):
            return
        if on and len(net.nodes) > LY.GROUP_LIMIT:
            self.say(f"Grouping by type works for networks of up to {LY.GROUP_LIMIT:,} nodes.")
            self._sync_toggles()
            return
        net.settings["by_type"] = bool(on)
        self.tidy()

    def _place_by_type(self, ids=None, origin=(120.0, 90.0)):
        net, view = self.doc.net, self.scene.ctx.submodel
        if ids is None:
            ids = [n.id for n in net.nodes.values() if n.submodel == view] + ["@" + s.id for s in net.submodels.values() if s.parent == view]
        sizes = {}
        for i in ids:
            it = self.scene.node_item(i)
            if it is not None:
                sizes[i] = (it.size().width(), it.size().height())
        group_by_type(net, ids, origin, sizes)

    def toggle_bands(self, on):
        self.doc.set_show_bands(on)
        if on:
            if not any(n.has_uncertainty() for n in self.doc.net.nodes.values()):
                self.say("No number in this network has a 95% interval yet, so there is nothing to show. "
                         "Type one in a table cell as 0.10 (0.07-0.14), or see “Error in the numbers” in the guide.")
            else:
                runs = (self.doc.bands or {}).get("_runs", 0)
                self.say(f"Error bars are on: each answer shows the range it falls in when every uncertain number is redrawn from its interval ({runs} redraws).")
        self.scene.refresh()

    def _toggle_grid(self, on):
        self.view.show_grid = on
        settings().setValue("grid", on)
        self.view.viewport().update()

    def _toggle_snap(self, on):
        self.scene.snap = on
        settings().setValue("snap", on)

    def _toggle_minimap(self, on):
        self.minimap.asked = bool(on)
        self.minimap.set_enabled(on)
        settings().setValue("map_open", on)
        self.minimap.place()

    def calc_settings(self):
        net = self.doc.net
        dlg = QDialog(self)
        dlg.setWindowTitle("Calculation settings")
        lay = QVBoxLayout(dlg)
        lay.addWidget(row(QLabel("How the network is calculated"), HelpButton("method"), None))
        form = QFormLayout()
        form.setVerticalSpacing(9)
        mem = QSpinBox()
        mem.setRange(5, 95)
        mem.setSuffix(" % of this computer’s memory")
        mem.setValue(int(round(float(net.settings.get("memory_fraction", 0.5)) * 100)))
        mem.setToolTip("Exact calculation is used as long as it fits in this much memory. Beyond that the app samples.")
        form.addRow("Exact calculation may use", mem)
        samples = QSpinBox()
        samples.setRange(1000, 5_000_000)
        samples.setSingleStep(10000)
        samples.setGroupSeparatorShown(True)
        samples.setValue(int(net.settings.get("samples", 20000)))
        form.addRow("Samples when sampling", samples)
        limit = QDoubleSpinBox()
        limit.setRange(0.5, 1024.0)
        limit.setDecimals(1)
        limit.setSuffix(" GB")
        limit.setValue(float(net.settings.get("memory_limit_gb", 15.0)))
        limit.setToolTip("The calculation never uses more memory than this, and never more than most of what is free "
                         "when it starts. A smaller limit means smaller batches: the same answer, a little slower.")
        form.addRow("Memory limit for the calculation", limit)
        scope = QComboBox()
        scope.addItem("Every node", "all")
        scope.addItem("Only the targets and what they depend on (faster)", "targets")
        scope.setCurrentIndex(max(0, scope.findData(net.settings.get("scope", "all"))))
        scope.setToolTip("With targets marked, only the part of the network that can change their answers is calculated. "
                         "Nodes outside that part show no numbers.")
        form.addRow("Calculate", scope)
        small = QComboBox()
        small.addItem("1 in 250,000", "one_in")
        small.addItem("0.0004%", "percent")
        small.addItem("4.00e-06", "scientific")
        small.setCurrentIndex(max(0, small.findData(settings().value("small_numbers", "one_in"))))
        form.addRow("Write chances under 0.1% as", small)
        runs = QSpinBox()
        runs.setRange(20, 5000)
        runs.setValue(int(net.settings.get("band_runs", 150)))
        runs.setToolTip("How many times the uncertain numbers are redrawn to produce the error bars")
        form.addRow("Redraws for error bars", runs)
        measure = QComboBox()
        measure.addItem("Euclidean distance (default)", "euclidean")
        measure.addItem("Hellinger distance", "hellinger")
        measure.setCurrentIndex(max(0, measure.findData(net.settings.get("influence_measure", "euclidean"))))
        form.addRow("Arrow strength measured by", measure)
        agg = QComboBox()
        agg.addItem("Average over the other parents", "average")
        agg.addItem("Largest over the other parents", "maximum")
        agg.setCurrentIndex(max(0, agg.findData(net.settings.get("influence_agg", "average"))))
        form.addRow("Arrow strength taken as", agg)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if run_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        net.settings.update({"memory_fraction": mem.value() / 100, "samples": samples.value(), "band_runs": runs.value(),
                             "influence_measure": measure.currentData(), "influence_agg": agg.currentData(),
                             "memory_limit_gb": limit.value(), "scope": scope.currentData()})
        settings().setValue("small_numbers", small.currentData())
        set_small_style(small.currentData())
        net.engine().sample_count = samples.value()
        net.touch_structure()
        self.doc.commit("Change calculation settings", "structure")

    # ------------------------------------------------------------------ editing on the canvas
    def add_at(self, tool: str, pos: QPointF):
        view = self.scene.ctx.submodel
        net = self.doc.net
        keep = bool(QGuiApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
        if tool in ("chance", "decision", "utility"):
            n = self.doc.add_node({"chance": CHANCE, "decision": DECISION, "utility": UTILITY}[tool], pos.x(), pos.y(), view)
            it = self.scene.node_item(n.id)
            if it is not None:
                self.scene.clearSelection()
                it.setSelected(True)
            if not keep:
                self.set_tool("select")
            QTimer.singleShot(0, lambda: self.rename_inline(n.id, fresh=True))
        elif tool == "submodel":
            s = net.add_submodel("Section", view, x=pos.x(), y=pos.y())
            self.doc.commit("Add section")
            it = self.scene.ctx.items.get("@" + s.id)
            if it is not None:
                self.scene.clearSelection()
                it.setSelected(True)
            self.set_tool("select")
            QTimer.singleShot(0, lambda: self.rename_inline("@" + s.id, fresh=True))
        elif tool == "note":
            net.textboxes.append(TextBox(text="Note: double-click to edit", x=pos.x(), y=pos.y(), submodel=view))
            self.doc.commit("Add note")
            self.set_tool("select")

    def link_dropped(self, src: str, target, pos):
        net = self.doc.net
        if target is None:
            if self.scene.tool == "arrow":
                return
            n = self.doc.add_node(CHANCE, pos.x(), pos.y(), self.scene.ctx.submodel)
            self.doc.add_arc(src, n.id)
            it = self.scene.node_item(n.id)
            if it is not None:
                self.scene.clearSelection()
                it.setSelected(True)
            self._offer_after_name = (src, n.id)        # first its name, then the arrow's numbers
            QTimer.singleShot(0, lambda: self.rename_inline(n.id, fresh=True))
            return
        if (src, target) in net.arcs:
            self.say("Already connected.")
            return
        child = net.nodes[target]
        if net.would_cycle(src, target):
            dlg = TwoWayDialog(net, src, target, self)
            if run_dialog(dlg) == QDialog.DialogCode.Accepted:
                new = dlg.apply(self.doc)
                if new:
                    it = self.scene.node_item(new)
                    if it is not None:
                        self.scene.clearSelection()
                        it.setSelected(True)
                    if dlg.choice() == "time":
                        self.say(f"Added “{net.nodes[new].name}”. Its table says how the value carries over from one step "
                                 "to the next; Analyze → Time steps shows the curve.")
            return
        size = child.n
        for p in child.parents:
            size *= net.nodes[p].n
        size *= net.nodes[src].n
        if self.doc.add_arc(src, target) is None:
            return
        if wants_guard(net, target):
            dlg = ManyParentsDialog(net, target, self)
            if run_dialog(dlg) == QDialog.DialogCode.Accepted:
                dlg.apply(self.doc)
            return
        if child.def_type == "table" and child.kind == CHANCE and size > 512:
            self.say(f"{child.name} now has a table of {size // child.n:,} rows. With this many parents, “Independent causes” or "
                     "“Risk factors” in the Inspector needs only one number per parent.")
            return
        self._offer_numbers((src, target))

    def rename_inline(self, key: str, fresh: bool = False):
        self.show_everything()              # a name is typed on the canvas
        self._cancel_rename()
        it = self.scene.ctx.items.get(key)
        if it is None:
            return
        net = self.doc.net
        is_sub = key.startswith("@")
        obj = net.submodels.get(key[1:]) if is_sub else net.nodes.get(key)
        if obj is None:
            return
        # The editor takes the place of the name inside the box: same rectangle, same font, scaled with the zoom.
        zoom = max(self.view.zoom(), 0.05)
        f = T.font(9, True)
        size = 9.0 * zoom
        if size < 7.5:                      # zoomed far out: keep the text readable while typing
            size = 7.5
        f.setPointSizeF(size)
        centered = (not is_sub) and obj.kind == UTILITY
        ed = RenameEdit(self.view.viewport(), obj.name, lambda text, key=key: self._rename_done(key, text), f, centered,
                        on_delete=(lambda key=key: self._delete_fresh(key)) if fresh else None)
        self.scene.ctx.renaming = key
        self._place_rename(ed)
        it.update()
        ed.show()
        ed.setFocus()
        self._rename_edit = ed

    def _place_rename(self, ed=None):
        """Put the name box over the name of the box being renamed. Called again whenever that box moves, so the
        name never stays behind where the box used to be."""
        ed = ed or self._rename_edit
        it = self.scene.ctx.items.get(self.scene.ctx.renaming)
        if ed is None or it is None:
            return
        try:
            r = self.view.mapFromScene(it.mapToScene(it.name_rect())).boundingRect()
            line_h = QFontMetrics(ed.font()).height() + 4
            h = max(line_h, min(r.height(), line_h + 6))
            w = max(r.width(), 90)
            ed.setGeometry(int(r.left()), int(r.center().y() - h / 2), int(w), int(h))
        except RuntimeError:                # the editor was already closed
            self._rename_edit = None

    def _delete_fresh(self, key: str):
        """Delete pressed in the name box of a box that was just made: remove it (one undo step brings it back)."""
        net = self.doc.net
        if key.startswith("@"):
            if key[1:] in net.submodels:
                self.doc.delete([], [], [key[1:]], [])
        elif key in net.nodes:
            self.doc.delete([key], [], [], [])

    def _rename_target_gone(self) -> bool:
        key = self.scene.ctx.renaming
        if not key:
            return False
        net = self.doc.net
        return (key[1:] not in net.submodels) if key.startswith("@") else (key not in net.nodes)

    def _run_all_tests(self):
        self.show_panel(self.scenarios)
        self.scenarios.run_tests()

    def _pressed_on_canvas(self, key: str):
        """A press anywhere but on the box being renamed closes its name box (what was typed is kept)."""
        if self._rename_edit is not None and key != self.scene.ctx.renaming:
            self._commit_rename()

    def _scrolled(self, _value):
        if self.view.resizing:              # only the drawing area changed its size: the name box moves with its box
            self._place_rename()
        else:
            self._commit_rename()

    def _commit_rename(self):
        ed = getattr(self, "_rename_edit", None)
        if ed is not None:
            try:
                ed._finish(True)
            except RuntimeError:
                self._rename_edit = None

    def _cancel_rename(self):
        ed = self._rename_edit
        self._rename_edit = None
        if ed is not None:
            try:
                ed._finish(False)
            except RuntimeError:
                pass

    def _rename_done(self, key, text):
        self._rename_edit = None
        self.scene.ctx.renaming = ""
        it = self.scene.ctx.items.get(key)
        if it is not None:
            it.update()
        self.view.setFocus()
        after, self._offer_after_name = self._offer_after_name, None
        if text is None or not text.strip():
            if after is not None and after[1] == key:
                QTimer.singleShot(0, lambda: self._offer_numbers(after))
            return
        net = self.doc.net
        if key.startswith("@"):
            s = net.submodels.get(key[1:])
            if s is not None and s.name != text.strip():
                s.name = text.strip()
                self.doc.commit("Rename section", "look")
        else:
            n = net.nodes.get(key)
            if n is not None and n.name != text.strip():
                key = self.doc.rename_node(key, text)       # its identifier follows the name
            if after is not None:
                QTimer.singleShot(0, lambda: self._offer_numbers((after[0], key)))

    def key_action(self, name: str):
        nodes, arcs, subs, notes = self.scene.selected()
        if name == "delete":
            self.delete_selection()
        elif name == "rename":
            if len(nodes) == 1:
                self.rename_inline(nodes[0])
            elif len(subs) == 1:
                self.rename_inline("@" + subs[0])
        elif name == "escape":
            if self._rename_edit is not None:
                self._cancel_rename()
            elif self.scene.ctx.highlight_nodes is not None:
                self.clear_highlight()
            elif self.scene.tool != "select":
                self.set_tool("select")
            else:
                self.scene.clearSelection()
        elif name == "enter":
            if len(subs) == 1 and not nodes:
                self.enter_submodel(subs[0])
            elif len(nodes) == 1:
                self.dock_insp.raise_()
        elif name.startswith("tool:"):
            self.set_tool(name[5:])
        elif name in ("target", "watch"):
            self.toggle_flag(name)

    def toggle_flag(self, attr: str):
        nodes, *_ = self.scene.selected()
        net = self.doc.net
        if not nodes:
            self.say("Select a node first.")
            return
        on = not all(getattr(net.nodes[i], attr) for i in nodes)
        for i in nodes:
            setattr(net.nodes[i], attr, on)
        self.doc.commit("Set target" if attr == "target" else "Watch", "look")
        if attr == "target" and net.settings.get("scope", "all") != "all":
            self.doc.recompute()        # the targets decide what is calculated
        if on:
            self.show_panel(self.watch)

    def delete_selection(self):
        nodes, arcs, subs, notes = self.scene.selected()
        if not (nodes or arcs or subs or notes):
            return
        net = self.doc.net
        if subs:
            inside = sum(len(net.nodes_in(s, deep=True)) for s in subs)
            if inside and not confirm(self, "Delete section", f"This also deletes the {inside} node{'s' if inside != 1 else ''} inside. "
                                      "You can undo it with Ctrl+Z.", "Delete"):
                return
        self.doc.delete(nodes, arcs, subs, notes)

    def select_all(self):
        self.scene.select_all_of([it for it in self.scene.items() if isinstance(it, (BoxItem, NoteItem))])

    def copy(self):
        nodes, *_ = self.scene.selected()
        if not nodes:
            return
        from PySide6.QtCore import QMimeData
        payload = self.doc.payload(nodes)
        md = QMimeData()
        md.setData(CLIP_MIME, json.dumps(payload).encode("utf-8"))
        md.setText("\n".join(self.doc.net.nodes[i].name for i in nodes))
        QGuiApplication.clipboard().setMimeData(md)
        self.statusBar().showMessage(f"Copied {len(nodes)} node{'s' if len(nodes) != 1 else ''}.", 4000)

    def cut(self):
        nodes, *_ = self.scene.selected()
        if nodes:
            self.copy()
            self.doc.delete(nodes)

    def paste(self):
        md = QGuiApplication.clipboard().mimeData()
        if md is None:
            return
        if md.hasFormat(CLIP_MIME):
            payload = json.loads(bytes(md.data(CLIP_MIME)).decode("utf-8"))
            self.insert_payload(payload, offset=True)
            return
        nodes, arcs, subs, _ = self.scene.selected()
        if (md.hasImage() or md.hasUrls()) and len(nodes) + len(arcs) + len(subs) == 1:
            tab = self.inspector.figures_tab()
            if tab is not None and tab.paste():
                self.inspector.show_tab("Figures")
                self.say("Pasted into the Figures of the selected item.")
            return
        if md.hasImage() or md.hasUrls():
            self.say("Select a node or arrow first, then paste the image.")
        elif md.hasText() and len(nodes) + len(arcs) == 1 and len(md.text().strip()) > 20:
            tab = self.inspector.sources_tab()
            if tab is not None:
                self.inspector.show_tab("Sources")
                tab.paste()

    def insert_payload(self, payload: dict, pos: QPointF | None = None, offset: bool = False):
        if offset:
            ids = self.doc.paste(payload, None, None, self.scene.ctx.submodel)
        else:
            p = pos or self._view_center()
            ids = self.doc.paste(payload, p.x(), p.y(), self.scene.ctx.submodel)
        self.scene.select_all_of([it for it in map(self.scene.node_item, ids) if it is not None])

    def duplicate(self):
        nodes, *_ = self.scene.selected()
        if nodes:
            self.insert_payload(self.doc.payload(nodes), offset=True)

    def save_to_library(self):
        nodes, *_ = self.scene.selected()
        if not nodes:
            self.say("Select the nodes to save first.")
            return
        net = self.doc.net
        default = net.nodes[nodes[0]].name if len(nodes) == 1 else f"{net.nodes[nodes[0]].name} and {len(nodes) - 1} more"
        name = ask_text(self, "Save to library", "Name for this saved node (it keeps its numbers, sources, figures and notes):", default)
        if name and name.strip():
            self.library.add(name.strip(), self.doc.payload(nodes, include_external_parents=False))
            self.say(f"Saved “{name.strip()}” to your library. Find it under Saved nodes, next to the Outline.")

    def group(self):
        nodes, arcs, subs, notes = self.scene.selected()
        if not nodes and not subs:
            self.say("Select the nodes to group first.")
            return
        s = self.doc.group_into_submodel(nodes, subs, self.scene.ctx.submodel)
        # lay the members out relative to each other inside the new section
        net = self.doc.net
        members = [net.nodes[i] for i in nodes if i in net.nodes]
        if members:
            mx, my = min(n.x for n in members), min(n.y for n in members)
            for n in members:
                n.x, n.y = n.x - mx + 120, n.y - my + 90
        self.doc.commit("Group into section", "structure", merge=True)
        it = self.scene.ctx.items.get("@" + s.id)
        if it is not None:
            self.scene.clearSelection()
            it.setSelected(True)
            QTimer.singleShot(0, lambda: self.rename_inline("@" + s.id))

    def ungroup(self):
        nodes, arcs, subs, notes = self.scene.selected()
        net = self.doc.net
        if not subs:
            return
        for sid in subs:
            s = net.submodels.get(sid)
            if s is None:
                continue
            inside = [n for n in net.nodes.values() if n.submodel == sid]
            if inside:
                cx = sum(n.x for n in inside) / len(inside)
                cy = sum(n.y for n in inside) / len(inside)
                for n in inside:
                    n.x, n.y = s.x + (n.x - cx), s.y + (n.y - cy)
            net.remove_submodel(sid, delete_contents=False)
        self.doc.commit("Dissolve section")

    def tidy(self):
        nodes, _arcs, subs, *_ = self.scene.selected()
        net = self.doc.net
        view = self.scene.ctx.submodel
        chosen = len(nodes) + len(subs) > 1
        if chosen:
            ids = list(nodes) + ["@" + s for s in subs]
        else:                       # everything on this level: its nodes and the sections shown as boxes
            ids = [n.id for n in net.nodes.values() if n.submodel == view] + \
                  ["@" + s.id for s in net.submodels.values() if s.parent == view]
        if not ids:
            if net.settings.get("by_type") is not None:
                self.doc.commit("Group by type", "look")
            return
        if net.settings.get("by_type") and not chosen and len(ids) <= LY.GROUP_LIMIT:
            self._place_by_type(ids)
            self.doc.commit("Group by type", "structure")
            self.view.fit()
            return

        def box(i):
            return net.submodels[i[1:]] if i.startswith("@") else net.nodes[i]
        sizes = {}
        for i in ids:
            it = self.scene.node_item(i) if not i.startswith("@") else None
            if it is not None:
                sizes[i] = (it.size().width(), it.size().height())
        ends = {i: i for i in ids}
        has_used = any(a.used and net.top_container(a.parent, view) in ends and net.top_container(a.child, view) in ends
                       and net.top_container(a.parent, view) != net.top_container(a.child, view) for a in net.arcs.values())
        if has_used:
            ox = min(box(i).x for i in ids) if chosen else 120.0
            oy = min(box(i).y for i in ids) if chosen else 90.0
            LY.auto_layout(net, ids, origin=(ox, oy), sizes=sizes)
        else:
            edges = [(net.top_container(a.parent, view), net.top_container(a.child, view)) for a in net.arcs.values()]
            for i, (x, y) in LY.spring_layout(list(ids), [e for e in edges if e[0] and e[1]]).items():
                box(i).x, box(i).y = x, y
        self.doc.commit("Tidy layout", "structure")
        if not chosen:
            self.view.fit()

    def after_bulk_change(self):
        self.enter_submodel("")
        self.scene.rebuild()
        self.view.fit()

    def _inspector_command(self, name):
        {"group": self.group, "layout": self.tidy, "path": self.show_connection}.get(name, lambda: None)()

    # ------------------------------------------------------------------ highlights
    # ------------------------------------------------------------------ arranging boxes
    def _fill_arrange(self, menu):
        menu.setToolTipsVisible(True)
        for i, (key, _text, _tip) in enumerate(ARRANGE):
            if i in (3, 6):
                menu.addSeparator()
            menu.addAction(self.arrange_actions[key])

    def arrange(self, how: str):
        """Line up or space out the selected boxes. Positions are the centers of the boxes."""
        nodes, _arcs, subs, _notes = self.scene.selected()
        net = self.doc.net
        boxes = []
        for key, obj in [(i, net.nodes.get(i)) for i in nodes] + [("@" + s, net.submodels.get(s)) for s in subs]:
            it = self.scene.ctx.items.get(key)
            if obj is not None and it is not None:
                boxes.append((obj, it.size().width(), it.size().height()))
        need = 3 if how in ("hspace", "vspace") else 2
        if len(boxes) < need:
            self.say(f"Select at least {'three' if need == 3 else 'two'} boxes first: drag a rectangle around them, "
                     "or hold Shift and click each one.")
            return
        if how == "left":
            x = min(o.x - w / 2 for o, w, _h in boxes)
            for o, w, _h in boxes:
                o.x = x + w / 2
        elif how == "right":
            x = max(o.x + w / 2 for o, w, _h in boxes)
            for o, w, _h in boxes:
                o.x = x - w / 2
        elif how == "hcenter":
            x = sum(o.x for o, _w, _h in boxes) / len(boxes)
            for o, _w, _h in boxes:
                o.x = x
        elif how == "top":
            y = min(o.y - h / 2 for o, _w, h in boxes)
            for o, _w, h in boxes:
                o.y = y + h / 2
        elif how == "bottom":
            y = max(o.y + h / 2 for o, _w, h in boxes)
            for o, _w, h in boxes:
                o.y = y - h / 2
        elif how == "vcenter":
            y = sum(o.y for o, _w, _h in boxes) / len(boxes)
            for o, _w, _h in boxes:
                o.y = y
        elif how == "hspace":
            boxes.sort(key=lambda b: b[0].x)
            first, last = boxes[0], boxes[-1]
            span = (last[0].x + last[1] / 2) - (first[0].x - first[1] / 2)
            gap = (span - sum(w for _o, w, _h in boxes)) / (len(boxes) - 1)
            x = first[0].x - first[1] / 2
            for o, w, _h in boxes:
                o.x = x + w / 2
                x += w + gap
        elif how == "vspace":
            boxes.sort(key=lambda b: b[0].y)
            first, last = boxes[0], boxes[-1]
            span = (last[0].y + last[2] / 2) - (first[0].y - first[2] / 2)
            gap = (span - sum(h for _o, _w, h in boxes)) / (len(boxes) - 1)
            y = first[0].y - first[2] / 2
            for o, _w, h in boxes:
                o.y = y + h / 2
                y += h + gap
        self.doc.commit("Arrange", "structure")

    # ------------------------------------------------------------------ small tools
    def set_heat(self, key: str):
        self.set_setting("heat", key)
        net = self.doc.net
        if key == "target" and not any(n.target and n.kind == CHANCE for n in net.nodes.values()):
            self.say("No node is marked as the target yet. Right-click the node you want to work out and choose Target; "
                     "every other node is then shaded by how much knowing it would tell you about the target.")
        elif key == "tag" and not any(n.tags for n in net.nodes.values()):
            self.say("No tags yet. Add them on a node's Notes tab.")

    def highlight_unverified(self):
        net = self.doc.net
        keep = {n.id for n in net.nodes.values() if n.status != "verified"}
        if not net.nodes:
            return
        if not keep:
            self.say("Every node is marked verified.")
            return
        if len(keep) == len(net.nodes):
            self.say("No node is marked verified yet, so there is nothing to dim. Set the status on a node's Notes tab.")
            return
        self.scene.ctx.highlight_nodes = keep
        self.scene.ctx.highlight_arcs = {k for k in net.arcs if k[0] in keep and k[1] in keep}
        self.scene.ctx.highlight_plain = True
        self.scene.refresh()
        self._update_actions()
        review = sum(1 for i in keep if net.nodes[i].status == "needs review")
        self.say(f"{len(keep):,} of {len(net.nodes):,} nodes are not marked verified"
                 + (f" ({review:,} marked “needs review”)" if review else "")
                 + ". The verified ones are dimmed. Press Esc to return.")

    def add_test(self):
        nodes, *_ = self.scene.selected()
        net = self.doc.net
        if len(nodes) != 1 or net.nodes[nodes[0]].kind != CHANCE:
            self.say("Select the node the test measures first.")
            return
        new = add_test_dialog(self.doc, nodes[0], self)
        if new:
            self.go_to_node(new)
            self.say(f"Added “{net.nodes[new].name}”. Click positive or negative on it to enter a result; "
                     f"{net.nodes[nodes[0]].name} then shows how likely it really is.")

    def report(self):
        nodes, _arcs, subs, _notes = self.scene.selected()
        net = self.doc.net
        ids = list(nodes)
        for s in subs:
            ids += [n.id for n in net.nodes_in(s, deep=True)]
        if not ids:
            ids = list(net.nodes)
        ids = list(dict.fromkeys(ids))
        if not ids:
            self.say("There are no nodes to report on yet.")
            return
        limit = 400
        if len(ids) > limit:
            self.say(f"The report covers the first {limit} of {len(ids):,} nodes. Select nodes or a section first for a "
                     "report of just those, or use File › Export › Spreadsheets for everything.")
            ids = ids[:limit]
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            dlg = ReportDialog(self.doc, ids, self)
        finally:
            QGuiApplication.restoreOverrideCursor()
        run_dialog(dlg)

    def extract_selection(self):
        nodes, _arcs, subs, _notes = self.scene.selected()
        net = self.doc.net
        ids = list(nodes)
        for s in subs:
            ids += [n.id for n in net.nodes_in(s, deep=True)]
        ids = list(dict.fromkeys(ids))
        if not ids:
            self.say("Select the nodes or the section to take out first.")
            return
        name = net.submodels[subs[0]].name if len(subs) == 1 and not nodes else f"Part of {net.name}"
        part = extract_network(net, ids, name)
        dropped = sorted({net.nodes[p].name for i in ids for p in net.nodes[i].parents if p not in set(ids)})
        w = MainWindow(part)
        w.doc.dirty = True
        w._title()
        self._show_beside(w)
        text = f"A copy of {len(ids):,} node{'s' if len(ids) != 1 else ''}, as a network of its own. Save or export it from this window."
        if dropped:
            text += (" Parents that were not selected are no longer in the tables (the numbers were averaged over them): "
                     + ", ".join(dropped[:6]) + ("…" if len(dropped) > 6 else "") + ".")
        w.say(text)

    def merge_file(self):
        st = settings()
        filt = ("Networks and workbooks (*.dwm *.xlsx *.xlsm *.csv *.tsv *.xdsl *.net *.bif *.xml *.xmlbif *.dne *.json);;All files (*)")
        path, _ = QFileDialog.getOpenFileName(self, "Merge another network into this one", start_folder("last_dir"), filt)
        if not path:
            return
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            other = self.load_any(path)
            if isinstance(other, Library):
                raise ModelError("It is a library of reported associations. Use Data > Evidence Library to choose the rows you want.")
            if other is None:
                raise ModelError("It is a table, but there is no network in it: no Nodes sheet and no From and To columns.")
            if other.nodes and all(n.x == 0 and n.y == 0 for n in other.nodes.values()):
                LY.auto_layout(other)
            trial = merge_network(self.doc.net.copy(), other)      # a rehearsal on a copy, to say what would happen
        except Exception as e:      # noqa: BLE001
            QGuiApplication.restoreOverrideCursor()
            info(self, "Could not merge the file", f"{os.path.basename(path)} could not be merged.", str(e))
            return
        QGuiApplication.restoreOverrideCursor()
        st.setValue("last_dir", os.path.dirname(path))
        net = self.doc.net
        if not trial["added"] and not trial["reference"] and not trial["sources"] and not trial["submodels"]:
            self.say(f"{os.path.basename(path)} has nothing that this network does not already have.")
            return

        def plural(k, word):
            return f"{k:,} {word}{'s' if k != 1 else ''}"
        lines = []
        if trial["added"]:
            lines.append(f"{plural(len(trial['added']), 'new node')} will be added, with their tables"
                         + (f" ({plural(trial['submodels'], 'new section')})" if trial["submodels"] else "") + ".")
        if trial["matched"]:
            names = ", ".join(net.nodes[i].name for i in trial["matched"][:5]) + ("…" if len(trial["matched"]) > 5 else "")
            lines.append(f"{plural(len(trial['matched']), 'node')} already here by the same identifier ({names}): "
                         "kept exactly as they are here.")
        if trial["sources"]:
            lines.append(f"{plural(trial['sources'], 'source')} that those nodes and arrows do not have yet will be added to them.")
        if trial["reference"]:
            lines.append(f"{plural(len(trial['reference']), 'arrow')} into nodes that already have their own numbers here "
                         "will be added as reference-only (dashed): they keep their sources but do not change any table.")
        if trial["reset"]:
            lines.append(f"{plural(len(trial['reset']), 'new table')} will start even, because a parent has different states here.")
        if not confirm(self, "Merge", f"Merging {os.path.basename(path)} into this network:\n\n• " + "\n• ".join(lines)
                       + "\n\nIt is one step: Ctrl+Z undoes all of it.", "Merge"):
            return
        rep = merge_network(net, other)
        self.doc.commit("Merge network")
        if rep["added"]:
            # show the place where the newcomers landed
            where = net.nodes[rep["added"][0]].submodel
            if any(net.nodes[i].submodel == "" for i in rep["added"]):
                where = ""
            if self.scene.ctx.submodel != where:
                self.enter_submodel(where)
        self.scene.select_all_of([it for it in map(self.scene.node_item, rep["added"]) if it is not None])
        self.view.fit()
        self.say(f"Merged {os.path.basename(path)}: {plural(len(rep['added']), 'node')} added (selected now)"
                 + (f", {plural(len(rep['matched']), 'node')} matched by identifier" if rep["matched"] else "") + ".")

    def _light_up(self, nodes, arcs):
        self.scene.ctx.highlight_plain = False
        self.scene.ctx.highlight_nodes, self.scene.ctx.highlight_arcs = nodes, arcs
        self.scene.refresh()
        self._update_actions()

    def clear_highlight(self):
        self.scene.ctx.highlight_nodes = self.scene.ctx.highlight_arcs = None
        self.scene.ctx.highlight_plain = False
        self.scene.refresh()
        self._update_actions()

    # ---- the Playground: the network as pure logic
    @property
    def playground(self):
        if self._play is None:
            from .playground import PlayView
            self._play = PlayView(self)
            self.stage.addWidget(self._play)
        return self._play

    def playing(self) -> bool:
        return self._play is not None and self.stage.currentWidget() is self._play

    def play(self):
        self._commit_rename()
        self.playground.enter()

    def play_status(self, text: str):
        if self.playing():
            self.count_label.setText(text)

    def _stage_changed(self, _index=0):
        """The Playground has a slim bar of its own, so the menus and panels of the window step aside while it is open."""
        on = self.playing()
        if on == (self._aside is not None):
            return
        docks = (self.dock_left, self.dock_insp, self.dock_guide, self.dock_bottom)
        self.toast.hide()
        if on:
            self._aside = self.saveState(self.LAYOUT_VERSION)
            for d in docks:
                d.hide()
            self.toast.lie_over(self._play.field, low=True)
        self.menuBar().setVisible(not on)
        self.main_bar.setVisible(not on)
        for w in (self.crumb, self.fold_left, self.fold_right, self.mode_label, self.pe_label, self.method_label, self.method_btn, self.zoom_label):
            w.setVisible(not on)
        self.scene.sleep(on)
        self.inspector.sleep(on)
        self.doc.rest_bands(on)
        if not on:
            state, self._aside = self._aside, None
            self.restoreState(state, self.LAYOUT_VERSION)
            self.toast.lie_over(self.stage)
            if self._behind:
                self._behind = False
                self._doc_changed("all", None)
                self._results_changed()
                self.view.fit()
            elif self.scene.missed:
                self.scene.refresh(relayout=True)
        self._status()

    # ---- one box and what it is connected to
    def isolated(self) -> bool:
        return self.stage.currentWidget() is self.isolate

    def isolate_node(self, nid: str):
        if nid not in self.doc.net.nodes:
            return
        self._commit_rename()
        self.stage.setCurrentWidget(self.isolate)
        self.isolate.show_node(nid)
        self.isolate.setFocus()
        self._update_actions()

    def _node_clicked(self, nid: str):
        if self.a_isolate.isChecked():
            self.isolate_node(nid)
            self.isolate.board.rest()       # the second click of a double click is not meant for what has just appeared there

    def show_everything(self):
        if not self.isolated():
            return
        nid = self.isolate.nid
        self.stage.setCurrentWidget(self.view)
        self.view.setFocus()
        if nid in self.doc.net.nodes:
            self._select_box(nid)
        self._update_actions()

    def _isolate_switched(self, on: bool):
        self.doc.net.settings["isolate"] = bool(on)
        nodes = self.scene.selected()[0]
        if not on:
            self.show_everything()
        elif len(nodes) == 1:
            self.isolate_node(nodes[0])
        else:
            self.say("Click a node to see only what it is connected to.")

    def _select_box(self, nid: str):
        """The box in the middle is the selected one, so that the Inspector and the outline follow."""
        n = self.doc.net.nodes.get(nid)
        if n is None:
            return
        if self.scene.ctx.submodel != n.submodel:
            self.enter_submodel(n.submodel)
        it = self.scene.node_item(nid)
        if it is not None and self.scene.selected()[0] != [nid]:
            self._between = True                # "nothing is selected" is not worth showing on the way from one box to the next
            try:
                self.scene.clearSelection()
            finally:
                self._between = False
            it.setSelected(True)

    def _open_isolated_arc(self, key):
        self.dock_insp.show()
        self.dock_insp.raise_()
        self.inspector.show_arc(tuple(key))

    def focus_neighborhood(self):
        nodes, *_ = self.scene.selected()
        if len(nodes) != 1:
            self.say("Select one node first.")
            return
        net = self.doc.net
        keep = set(net.markov_blanket(nodes[0])) | {nodes[0]}
        self.scene.ctx.highlight_plain = False
        self.scene.ctx.highlight_nodes = keep
        self.scene.ctx.highlight_arcs = {k for k in net.arcs if k[0] in keep and k[1] in keep and (nodes[0] in k or k[1] in net.children(nodes[0]))}
        self.scene.refresh()
        self._update_actions()
        self.say(f"Showing {net.nodes[nodes[0]].name} with its parents, children and the other parents of its children "
                 f"({len(keep) - 1} nodes). Once these are known, nothing else in the web says more about it. Press Esc to return.")

    def show_connection(self):
        nodes, *_ = self.scene.selected()
        if len(nodes) != 2:
            self.say("Select two nodes first (Ctrl+click).")
            return
        net = self.doc.net
        a, b = nodes
        observed = {k for k, e in net.evidence.items() if k not in (a, b)}
        cut = {k for k, e in net.evidence.items() if e.get("kind") == "do"}
        path = A.active_path(net, a, b, observed, cut)       # arrows into a node set by intervention are cut
        na, nb = net.nodes[a].name, net.nodes[b].name
        if not path:
            self.scene.ctx.highlight_plain = False
            self.scene.ctx.highlight_nodes = {a, b}
            self.scene.ctx.highlight_arcs = set()
            self.scene.refresh()
            self._update_actions()
            if observed:
                self.say(f"{na} and {nb} are independent given the current evidence: no route between them is open, so learning one "
                         "tells you nothing about the other. Press Esc to return.")
            else:
                self.say(f"{na} and {nb} are independent: with no evidence entered, no route between them is open. "
                         "Evidence on a common effect can open one. Press Esc to return.")
            return
        self.scene.ctx.highlight_plain = False
        self.scene.ctx.highlight_nodes = set(path)
        arcs = set()
        steps = []
        for u, v in zip(path, path[1:]):
            if (u, v) in net.arcs:
                arcs.add((u, v))
                steps.append("→")
            elif (v, u) in net.arcs:
                arcs.add((v, u))
                steps.append("←")
            else:
                steps.append("–")
        self.scene.ctx.highlight_arcs = arcs
        self.scene.refresh()
        self._update_actions()
        text = net.nodes[path[0]].name
        for s, nid in zip(steps, path[1:]):
            text += f" {s} {net.nodes[nid].name}"
        outside = [i for i in path if net.nodes[i].submodel != self.scene.ctx.submodel]
        self.say(f"Information flows between {na} and {nb} along: {text}." +
                 (" Part of the route is in another section." if outside else "") + " Press Esc to return.")

    def mpe(self):
        dlg = MpeDialog(self.doc, self)
        run_dialog(dlg)
        if dlg.selected:
            self.go_to_node(dlg.selected)

    # ------------------------------------------------------------------ context menus
    def node_menu(self, nid: str, pos):
        note("node menu asked", nid)
        net = self.doc.net
        n = net.nodes.get(nid)
        if n is None:
            return
        nodes, *_ = self.scene.selected()
        m = QMenu(self)
        m.setToolTipsVisible(True)
        ev = net.evidence.get(nid)
        if n.kind != UTILITY:
            om = m.addMenu(T.icon("eye", T.EVIDENCE, 16), "Observe")
            for s in n.states[:40]:
                a = om.addAction(s.label or s.name, lambda s=s: self.doc.set_evidence(nid, "hard", s.name))
                a.setCheckable(True)
                a.setChecked(bool(ev and ev.get("kind") == "hard" and ev.get("state") == s.name))
            if n.kind == CHANCE:
                dm = m.addMenu(T.icon("sliders", T.INTERVENE, 16), "Set by intervention")
                dm.setToolTip("Force the value yourself: its parents are not affected")
                for s in n.states[:40]:
                    a = dm.addAction(s.label or s.name, lambda s=s: self.doc.set_evidence(nid, "do", s.name))
                    a.setCheckable(True)
                    a.setChecked(bool(ev and ev.get("kind") == "do" and ev.get("state") == s.name))
                m.addAction("Uncertain evidence…", lambda: soft_evidence_dialog(self.doc, nid, self))
            a = m.addAction("Clear evidence", lambda: self.doc.set_evidence(nid, None))
            a.setEnabled(bool(ev))
            m.addSeparator()
            a = m.addAction(T.icon("target", T.TEXT_2, 16), "Target", lambda: self.toggle_flag("target"))
            a.setCheckable(True)
            a.setChecked(n.target)
            a = m.addAction(T.icon("eye", T.TEXT_2, 16), "Watch", lambda: self.toggle_flag("watch"))
            a.setCheckable(True)
            a.setChecked(n.watch)
            m.addSeparator()
        m.addAction(T.icon("edit", T.TEXT_2, 16), "Rename", lambda: self.rename_inline(nid))
        m.addAction(T.icon("quote", T.TEXT_2, 16), "Papers…", lambda: (self.dock_insp.raise_(), self.inspector.show_tab("Sources")))
        m.addAction(T.icon("image", T.TEXT_2, 16), "Figures…", lambda: (self.dock_insp.raise_(), self.inspector.show_tab("Figures")))
        m.addAction(self.a_report)
        if n.kind == CHANCE and len(nodes) <= 1:
            m.addAction(self.a_add_test)
            tm = m.addMenu("Over time")
            tm.setToolTipsVisible(True)
            if n.later_of:
                a = tm.addAction(f"This is the next-step copy of {net.nodes[n.later_of].name}" if n.later_of in net.nodes else "Next-step copy")
                a.setEnabled(False)
            else:
                has_copy = nid in TS.twins(net)
                a = tm.addAction("Has a value at every step", lambda: toggle_changes(self.doc, nid, not (n.time == "each" or has_copy)))
                a.setCheckable(True)
                a.setChecked(n.time == "each" or has_copy)
                a.setToolTip("Off: one value for the whole run. On: a value at each time step.")
                a = tm.addAction("Add its next-step copy", lambda: add_later_copy(self.doc, nid))
                a.setEnabled(not has_copy)
                a.setToolTip("A node for this one a step later; its table says how the value carries over")
            tm.addAction("Time steps…", lambda: self.time_dialog(n.later_of or nid))
        m.addSeparator()
        m.addAction(self.a_focus)
        if len(nodes) == 2:
            m.addAction(self.a_path)
            m.addAction(self.a_link_maybe)
        if n.kind == CHANCE:
            m.addAction(T.icon("question", T.TEXT_2, 16), "What to ask next about this", lambda: (self.asknext.picker.set_node(nid), self.show_panel(self.asknext)))
            m.addAction(T.icon("chart", T.TEXT_2, 16), "Sensitivity of this", lambda: (self.sens.show_overlap(False), self.sens.picker.set_node(nid), self.show_panel(self.sens), self.sens.run()))
        m.addSeparator()
        m.addAction(self.a_group)
        if len(nodes) > 1:
            self._fill_arrange(m.addMenu("Arrange"))
        if net.submodels or self.scene.ctx.submodel:
            mv = m.addMenu("Move to")
            if self.scene.ctx.submodel:
                mv.addAction("Top level", lambda: self.doc.move_to_submodel(self.scene.selected()[0], ""))
            for s in sorted(net.submodels.values(), key=lambda s: natural_key(s.name))[:60]:
                if s.id != self.scene.ctx.submodel:
                    mv.addAction(s.name, lambda sid=s.id: self.doc.move_to_submodel(self.scene.selected()[0], sid))
        m.addAction(self.a_save_lib)
        m.addSeparator()
        m.addActions([self.a_copy, self.a_dup, self.a_delete])
        note("node menu opens", nid)
        got = m.exec(pos)
        note("node menu closed", got.text() if got is not None else "nothing chosen")

    def arc_menu(self, key, pos):
        net = self.doc.net
        key = tuple(key)
        a = net.arcs.get(key)
        if a is None:
            return
        if a.maybe:
            self.maybe_menu(tuple(key), pos)
            return
        m = QMenu(self)
        m.setToolTipsVisible(True)
        act = m.addAction("Use in the calculation", lambda: self._toggle_arc(key))
        act.setCheckable(True)
        act.setChecked(a.used)
        act.setToolTip("Off: kept for reference only, with its sources and notes")
        if a.used:
            m.addAction(T.icon("reverse", T.TEXT_2, 16), "Reverse arrow (answers stay the same)", lambda: self._reverse_arc(key))
        m.addSeparator()
        m.addAction(T.icon("quote", T.TEXT_2, 16), "Papers…", lambda: (self.dock_insp.raise_(), self.inspector.show_tab("Sources")))
        m.addAction(T.icon("image", T.TEXT_2, 16), "Figures…", lambda: (self.dock_insp.raise_(), self.inspector.show_tab("Figures")))
        m.addSeparator()
        m.addAction(T.icon("trash", T.TEXT_2, 16), "Delete arrow", lambda: self.doc.delete(arcs=[key]))
        m.exec(pos)

    def link_maybe(self):
        """A tentative link between the two selected nodes."""
        nodes, *_ = self.scene.selected()
        if len(nodes) != 2:
            self.say("Select two nodes first: click one, then Ctrl+click the other.")
            return
        try:
            a = self.doc.net.add_maybe(*nodes)
        except ModelError as e:
            self.say(str(e))
            return
        self.doc.commit("Mark as maybe connected")
        if self.doc.net.settings.get("show_maybe", True) is False:
            self.set_setting("show_maybe", True)
        self.go_to_arc(a.key)

    def maybe_menu(self, key, pos):
        """Right-click on a pale band: make it an arrow, or take it away."""
        net = self.doc.net
        x, y = net.nodes[key[0]], net.nodes[key[1]]
        m = QMenu(self)
        head = m.addAction(f"{x.name} – {y.name}: maybe connected")
        head.setEnabled(False)
        m.addSeparator()
        for p, c in ((x, y), (y, x)):
            m.addAction(T.icon("arrow", T.TEXT_2, 16), f"Make it an arrow: {p.name} → {c.name}", lambda p=p, c=c: self.maybe_to_arrow(key, p.id, c.id))
        m.addAction(T.icon("quote", T.TEXT_2, 16), "Papers…", lambda: (self.go_to_arc(key), self.dock_insp.raise_(), self.inspector.show_tab("Papers")))
        m.addAction(self.a_maybe)
        m.addSeparator()
        m.addAction(T.icon("trash", T.TEXT_2, 16), "Delete", lambda: self.doc.delete(arcs=[key]))
        m.exec(pos)

    def maybe_to_arrow(self, key, parent: str, child: str):
        if key in self.doc.net.arcs and self.doc.add_arc(parent, child) is not None:
            self.go_to_arc((parent, child))
            if K.offer(self.doc.net, parent, child):
                self.fix_arrow((parent, child))

    def bundle_menu(self, keys, pos):
        """Right-click on a line between sections: pick one of the arrows inside it."""
        net = self.doc.net
        keys = [tuple(k) for k in keys if tuple(k) in net.arcs]
        if not keys:
            return
        m = QMenu(self)
        head = m.addAction(f"{len(keys)} arrow{'s' if len(keys) != 1 else ''} on this line")
        head.setEnabled(False)
        m.addSeparator()
        for k in keys[:30]:
            a = net.arcs[k]
            text = f"{net.nodes[a.parent].name}  →  {net.nodes[a.child].name}"
            if not a.used:
                text += "   (reference only)"
            m.addAction(T.icon("arrow", T.TEXT_2, 15), text, lambda k=k: (self.inspector.show_arc(k, back=keys), self.dock_insp.raise_()))
        if len(keys) > 30:
            more = m.addAction(f"… and {len(keys) - 30} more: click the line to list them all")
            more.setEnabled(False)
        m.exec(pos)

    def _toggle_arc(self, key):
        net = self.doc.net
        a = net.arcs.get(key)
        if a is None:
            return
        try:
            net.set_arc_used(key[0], key[1], not a.used)
        except ModelError as e:
            self.say(str(e))
            return
        self.doc.commit("Use arrow in calculation" if a.used else "Make arrow reference-only")

    def _reverse_arc(self, key):
        try:
            A.reverse_arc(self.doc.net, key[0], key[1])
        except ModelError as e:
            self.say(str(e))
            return
        self.doc.commit("Reverse arrow")

    def submodel_menu(self, sid, pos):
        m = QMenu(self)
        m.addAction("Open", lambda: self.enter_submodel(sid))
        m.addAction("Rename", lambda: self.rename_inline("@" + sid))
        m.addSeparator()
        m.addAction(self.a_group)
        m.addAction(self.a_ungroup)
        m.addAction(self.a_delete)
        m.exec(pos)

    def canvas_menu(self, scene_pos, pos):
        m = QMenu(self)
        m.addAction(T.icon("chance", T.TEXT_2, 16), "Add node here", lambda: self.add_at("chance", scene_pos))
        more = m.addMenu("Add other")
        for key in ("decision", "utility", "submodel", "note"):
            more.addAction(self.tool_actions[key].icon(), self.tool_actions[key].text(), lambda k=key: self.add_at(k, scene_pos))
        m.addSeparator()
        a = m.addAction(T.icon("paste", T.TEXT_2, 16), "Paste", self.paste)
        md = QGuiApplication.clipboard().mimeData()
        a.setEnabled(bool(md and md.hasFormat(CLIP_MIME)))
        m.addSeparator()
        m.addActions([self.a_layout, self.a_fit, self.a_select_all])
        if self.scene.ctx.submodel:
            m.addAction(self.a_up)
        m.exec(pos)

    def dropped(self, items, target, pos):
        net = self.doc.net
        if items and not isinstance(items[0], str):
            md = items[0]
            if md.hasFormat(CLIP_MIME):
                self.insert_payload(json.loads(bytes(md.data(CLIP_MIME)).decode("utf-8")), pos)
                return
            if md.hasFormat(SOURCE_MIME):
                if target is None:
                    self.say("Drop rows on a node or an arrow.")
                    return
                holder = net.nodes.get(target[1]) if target[0] == "node" else net.arcs.get(tuple(target[1]))
                if holder is None:
                    return
                added = file_sources(holder, json.loads(bytes(md.data(SOURCE_MIME)).decode("utf-8")))
                self.doc.commit("Attach sources", "info")
                self.say(f"Attached {added} source{'s' if added != 1 else ''}.")
            return
        paths = [p for p in items if isinstance(p, str)]
        if not paths:
            return
        nets = [p for p in paths if p.lower().endswith(NETWORK_EXTS + TABLE_EXTS)]
        if nets and target is None:
            for p in nets:
                self.open_path(p)
            return
        if target is None:
            self.say("Drop files on a node or an arrow. Networks and workbooks open on empty canvas.")
            return
        if target[0] == "node":
            self.go_to_node(target[1])
        else:
            self.go_to_arc(target[1])
        tab = self.inspector.figures_tab()
        if tab is not None:
            tab.add_paths(paths)
            self.inspector.show_tab("Figures")

    # ------------------------------------------------------------------ files
    def _show_beside(self, w):
        """A new window opens the way this one is: full screen if this one is, else the same size, a little offset."""
        if self.isMaximized() or self.isFullScreen():
            w.showMaximized()
            return
        w.resize(self.size())
        w.move(self.pos() + QPoint(32, 32))
        w.show()

    def new_window(self):
        w = MainWindow()
        self._show_beside(w)
        return w

    def _reuse(self) -> bool:
        """True when this window holds nothing worth keeping, so a file can open in it."""
        page = self.doc.play
        return not self.doc.dirty and self.doc.path is None and not self.doc.net.nodes and (page is None or not len(page))

    def open_network(self, net: Network, path: str | None = None):
        LY.make_room(net)
        if self._reuse():
            self.doc.load(net, path)
            return self
        w = MainWindow(net, path)
        self._show_beside(w)
        return w

    def import_dialog(self):
        self.open_dialog("Import a network", ask=True)

    def open_dialog(self, title: str = "Open a network", ask: bool = False):
        filt = ("Networks and workbooks (*.dwm *.xlsx *.xlsm *.csv *.xdsl *.net *.bif *.xml *.xmlbif *.dne *.json);;"
                f"{APP_NAME} files (*.dwm);;Excel workbook or CSV table (*.xlsx *.xlsm *.csv *.tsv);;"
                "GeNIe (*.xdsl);;Hugin (*.net);;BIF (*.bif);;XMLBIF (*.xml *.xmlbif);;Netica (*.dne);;All files (*)")
        path, _ = QFileDialog.getOpenFileName(self, title, start_folder("last_dir"), filt)
        return self.open_path(path, ask) if path else None

    def load_any(self, path: str):
        """A network from any file the program reads. None when the file is a table with no network in it."""
        if not path.lower().endswith(TABLE_EXTS):
            return IO.load(path)
        kind = XL.workbook_kind(path)
        if kind == "evidence":
            return self._net_from_evidence(path)
        if kind == "table":
            return None
        if kind == "":
            raise ModelError("The file could not be read as a workbook or a table.")
        return IO.load(path)

    def open_path(self, path: str, ask: bool = False):
        """Open a network file, or turn a workbook into a network. With `ask`, a workbook is first shown with the
        switch for medical mode."""
        for w in WINDOWS:
            if w.doc.path and os.path.abspath(w.doc.path) == os.path.abspath(path):
                w.raise_()
                w.activateWindow()
                return w
        name = os.path.basename(path)
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            net = self.load_any(path)
        except Exception as e:      # noqa: BLE001
            QGuiApplication.restoreOverrideCursor()
            info(self, "Could not open the file", f"{name} could not be opened.", str(e))
            return None
        QGuiApplication.restoreOverrideCursor()
        st = settings()
        st.setValue("last_dir", os.path.dirname(path))
        if net is None:
            info(self, "No network in this table", f"{name} is a table, but there is no network in it.",
                 "A workbook becomes a network when it has a sheet named Nodes (one row per node), or a sheet with the "
                 "two columns From and To (one row per arrow). File > Export > Excel workbook writes the network you have open as one, to see how it is laid out.\n\n"
                 "If its rows are cases, one row per person or event, use it from the Data menu instead: "
                 "Update from new data, Test accuracy, or Score a file of cases.")
            return None
        if not isinstance(net, Network):            # a library too big for one web: choose from it first
            self.evidence_library(net)
            return self
        native = path.lower().endswith(".dwm")
        if ask and path.lower().endswith(TABLE_EXTS):
            medical = ask_mode(net, f"Import {name}", "Import", self)
            if medical is None:
                return None
            net.settings["medical"] = medical
            st.setValue("medical", "1" if medical else "0")
        if not native:
            net.came_from = path
            group_when_new(net)
        pick = CH.is_list(net)                      # an empty page opens, with the list beside it
        w = self.open_network(net, path if native else None) if not pick else self if self._reuse() else self.new_window()
        if pick:
            w.playground.pick_from(net, path)
        if native or pick:
            w._add_recent(path)
            newer = getattr(net, "newer", "")
            if newer:
                info(w, "Saved by a newer version", f"{name} was saved by {newer if newer.startswith('a ') else 'version ' + newer} "
                     f"of the program, and this is version {__version__}.",
                     "Parts that this version does not know are not shown, and saving over the file here would lose them. "
                     "Update the program, or save under another name.")
            return w
        w.doc.dirty = True
        w._title()
        if LY.spread(net):
            w.scene.rebuild()
            w.view.fit()
        keep = "Save it to keep it as a network file (.dwm)."
        report = getattr(net, "import_report", None)
        if report is None:
            note = getattr(net, "import_note", "")
            w.say(f"Imported {name}. {note + ' ' if note else ''}{keep}")
        elif report.lines():
            info(w, "Workbook opened", f"{name} became a network: {report.summary()}.",
                 "\n\n".join(report.brief() + ([report.linked] if report.linked else [])) + f"\n\n{keep}",
                 "" if report.brief() == report.lines() else "\n\n".join(report.lines()))
        else:
            w.say(f"Opened {name}: {report.summary()}. {report.linked + ' ' if report.linked else ''}{keep}")
        return w

    def _net_from_evidence(self, path: str):
        """A table of reported associations (Condition A, Condition B, measure, value) as a web: a node per condition
        and an arrow for reference per pair, each row filed as a study on its arrow. A table that names more
        conditions than fit in one web comes back as the Library itself."""
        from .evlib import WEB_LIMIT, Library, build_draft
        lib = Library()
        lib.load(path)
        if len(lib.conditions(lib.rows)) > WEB_LIMIT:
            return lib
        net = Network(os.path.splitext(os.path.basename(path))[0])
        counts = build_draft(net, lib, lib.rows)
        report = XL.Report()
        report.add("nodes", counts["nodes"])
        report.add("connections", counts["arcs"])
        report.add("sources", counts["sources"])
        report.note("This is a table of reported associations (Condition A, Condition B), so every arrow was added for "
                    "reference only: it holds its studies and changes no result. Turn on “Used in the calculation” on the "
                    "arrows you want in the model.")
        net.import_report = report
        return net

    def _add_recent(self, path):
        st = settings()
        rec = [p for p in recent_files() if p != path and (os.path.isfile(p) or places.find(p, path) != path)]
        rec.insert(0, path)
        st.setValue("recent", rec[:12])

    def _fill_recent(self):
        self.recent_menu.clear()
        rec = files_now(self.doc.path)
        if not rec:
            a = self.recent_menu.addAction("No recent files")
            a.setEnabled(False)
        for p in rec:
            self.recent_menu.addAction(os.path.basename(p), lambda p=p: self.open_path(p)).setToolTip(p)
        self.recent_menu.setToolTipsVisible(True)

    def save(self) -> bool:
        if not self.doc.path:
            return self.save_as()
        return self._write(self.doc.path)

    def save_as(self) -> bool:
        st = settings()
        base = self.doc.path or os.path.join(start_folder("last_dir"), (self.doc.net.name or "Untitled") + ".dwm")
        path, _ = QFileDialog.getSaveFileName(self, "Save the network", base, f"{APP_NAME} file (*.dwm)")
        if not path:
            return False
        if not path.lower().endswith(".dwm"):
            path += ".dwm"
        return self._write(path)

    def _whole(self) -> Network:
        """The network with its page, as it goes into a file. The one that is in front now will be so when it is opened."""
        if self.doc.play is not None:
            self.doc.play.extra["open"] = self.playing()
        return self.doc.whole()

    def _write(self, path) -> bool:
        try:
            self.doc.prepare_save()
            IO.save(self._whole(), path)
        except Exception as e:      # noqa: BLE001
            info(self, "Could not save", f"The file could not be saved to {path}.", str(e))
            return False
        finally:
            self.doc.net.kept = None
        self.doc.path = path
        self.doc.mark_saved()
        settings().setValue("last_dir", os.path.dirname(path))
        self._add_recent(path)
        self._clear_autosave()
        self.statusBar().showMessage(f"Saved {os.path.basename(path)}", 4000)
        return True

    def snapshot(self):
        if not self.doc.path:
            self.say("Save the network first.")
            return
        base, ext = os.path.splitext(self.doc.path)
        path = f"{base} {time.strftime('%Y-%m-%d %H%M')}{ext}"
        try:
            IO.save(self._whole(), path)
        except Exception as e:      # noqa: BLE001
            info(self, "Could not save", "The dated copy could not be saved.", str(e))
            return
        self.say(f"Saved a dated copy: {os.path.basename(path)}")

    def _export_path(self, title, ext, filt):
        st = settings()
        folder = start_folder("export_dir")
        name = (os.path.splitext(os.path.basename(self.doc.path))[0] if self.doc.path else self.doc.net.name or "network")
        path, _ = QFileDialog.getSaveFileName(self, title, os.path.join(folder, name + ext), filt)
        if path:
            st.setValue("export_dir", os.path.dirname(path))
            if not os.path.splitext(path)[1]:
                path += ext
        return path

    def _export_done(self, path, notes):
        text = f"Exported to {os.path.basename(path)}."
        detail = "\n\n".join(notes) if notes else ""
        if detail:
            info(self, "Exported", text, detail)
        else:
            self.say(text)

    def export_format(self, ext: str):
        label = IO.FORMATS.get(ext, (ext,))[0]
        net = self.doc.net
        medical = was = net.settings.get("medical")
        if ext == ".xlsx":
            medical = ask_mode(net, "Export as an Excel workbook", "Export…", self)
            if medical is None:
                return
        path = self._export_path(f"Export: {label}", ext, f"{label} (*{ext})")
        if not path:
            return
        try:
            net.settings["medical"] = medical           # (the workbook remembers it)
            notes = IO.save(net, path)
        except Exception as e:      # noqa: BLE001
            info(self, "Could not export", "The export did not work.", str(e))
            return
        finally:
            net.settings["medical"] = was
        self._export_done(path, notes)

    def export_code(self, kind: str):
        ext = ".R" if kind == "r" else ".py"
        title = {"py": "Standalone Python script", "pgmpy": "Python script for pgmpy", "r": "R script for bnlearn"}[kind]
        path = self._export_path(f"Export: {title}", ext, f"{title} (*{ext})")
        if not path:
            return
        try:
            out_net, time_notes = IO.written_out(self.doc.net)
            notes = time_notes + list({"py": CODE.save_python, "pgmpy": CODE.save_pgmpy, "r": CODE.save_r}[kind](out_net, path) or [])
        except Exception as e:      # noqa: BLE001
            info(self, "Could not export", "The export did not work.", str(e))
            return
        if kind == "py":
            notes = list(notes or []) + ["Run it with:  python \"" + os.path.basename(path) + "\"   or import it and call query(\"node_id\", {\"other\": \"yes\"})."]
        self._export_done(path, notes)

    def export_csv(self):
        st = settings()
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder for the spreadsheets", start_folder("export_dir"))
        if not folder:
            return
        try:
            files = MISC.export_csv_folder(self.doc.net, folder)
        except Exception as e:      # noqa: BLE001
            info(self, "Could not export", "The export did not work.", str(e))
            return
        info(self, "Exported", f"Wrote {len(files)} spreadsheet files to {folder}.", "\n".join(os.path.basename(f) for f in files))

    def export_picture(self):
        path = self._export_path("Export a picture of the canvas", ".png", "PNG image (*.png);;SVG drawing (*.svg);;PDF (*.pdf)")
        if not path:
            return
        try:
            self.view.export_image(path)
        except Exception as e:      # noqa: BLE001
            info(self, "Could not export", "The picture could not be written.", str(e))
            return
        self.say(f"Saved a picture of this view to {os.path.basename(path)}.")

    # ---- autosave
    def _autosave_path(self):
        d = os.path.join(app_data_dir(), "autosave")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, f"p{os.getpid()}-{id(self):x}.dwm")

    def autosave(self):
        if not self.doc.unsaved:
            return
        try:
            IO.save(self._whole(), self._autosave_path())
            with open(self._autosave_path() + ".txt", "w", encoding="utf-8") as f:
                f.write(self.doc.path or "")
        except Exception:       # noqa: BLE001
            pass

    def _clear_autosave(self):
        for p in (self._autosave_path(), self._autosave_path() + ".txt"):
            try:
                os.remove(p)
            except OSError:
                pass

    def closeEvent(self, ev):
        if self.doc.unsaved:
            box = QMessageBox(self)
            box.setWindowTitle("Unsaved changes")
            box.setText(f"Save the changes to “{self.doc.title().rstrip(' •')}” before closing?")
            save = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Don’t save", QMessageBox.ButtonRole.DestructiveRole)
            cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
            run_dialog(box)
            if box.clickedButton() is cancel:
                ev.ignore()
                return
            if box.clickedButton() is save and not self.save():
                ev.ignore()
                return
        self._closing = True
        self.doc.shutdown()
        self._save_layout()
        self._clear_autosave()
        self._autosave.stop()
        for sig, slot in ((bus.guide, self._guide_from_bus),
                          (self.scene.selectionChanged, self._selection_changed)):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        if self._evlib is not None:
            self._evlib.close()
        if self in WINDOWS:
            WINDOWS.remove(self)
        ev.accept()

    # ------------------------------------------------------------------ other windows
    def evidence_library(self, lib=None):
        if self._evlib is None:
            self._evlib = EvidenceLibraryWindow(self, self, lib if isinstance(lib, Library) else None)
        elif isinstance(lib, Library):
            self._evlib.use(lib)
        self._evlib.show()
        self._evlib.raise_()

    def associate_files(self):
        from ..app import associate_dwm
        try:
            associate_dwm()
        except Exception as e:      # noqa: BLE001
            info(self, "Could not set this up", "Windows did not accept the change.", str(e))
            return
        self.say(f"Done. Double-clicking a .dwm file now opens it in {APP_NAME}.")

    def make_shortcut(self):
        from ..app import desktop_shortcut
        try:
            desktop_shortcut()
        except Exception as e:      # noqa: BLE001
            info(self, "Could not make the shortcut", "Windows did not create the shortcut.",
                 f"{e}\n\nYou can make one by hand: in the program folder, right-click the “{APP_NAME}” "
                 "shortcut and choose Copy, then right-click the desktop and choose Paste.")
            return
        self.say(f"A shortcut called “{APP_NAME}” is now on your desktop.")

    def make_start_menu(self):
        from ..app import start_menu_shortcut
        try:
            start_menu_shortcut()
        except Exception as e:      # noqa: BLE001
            info(self, "Could not add it", "Windows did not create the Start menu entry.", str(e))
            return
        self.say("Added. Press the Windows key and type “OSBayN” to find the program.")

    def _taskbar_identity(self):
        """Tell the Windows taskbar how to start the program again, so "Pin to taskbar" works on this window."""
        try:
            if self._closing:
                return
            from .. import winshell
            winshell.set_relaunch(int(self.winId()))
        except Exception:       # noqa: BLE001
            pass

    def open_log(self):
        path = os.path.join(app_data_dir(), "log.txt")
        if not os.path.exists(path) or os.path.getsize(path) == 0:
            self.say("No problems recorded.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def about(self):
        info(self, f"About {APP_NAME}",
             f"{APP_NAME} {__version__}",
             f"{APP_NAME} stands for {FULL_NAME}. "
             "A Bayesian network editor for any subject: nodes, arrows, and the evidence behind every number.\n\n"
             "Runs entirely on this computer. Files are ordinary zip archives with readable JSON inside, and can be exported "
             "to Excel, GeNIe, Hugin, BIF, Netica, Python and R.\n\nOpen source under the MIT License: "
             "github.com/IWannaBeData/Bayesian-Network-Program\n\nBuilt with Python, Qt (PySide6) and NumPy.")
