"""The look: themes, the marks that say what an edit changed, and the movement that goes with them."""
import math
import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QSettings                        # noqa: E402
from PySide6.QtGui import QColor                            # noqa: E402
from PySide6.QtTest import QTest                            # noqa: E402
from PySide6.QtWidgets import QApplication                  # noqa: E402

from dwm import examples                                    # noqa: E402


@pytest.fixture(scope="module")
def gui(tmp_path_factory):
    home = tmp_path_factory.mktemp("appdata")
    os.environ["APPDATA"] = str(home)
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(home))
    app = QApplication.instance() or QApplication(sys.argv[:1])
    from dwm.gui import theme
    theme.apply(app)
    yield app


@pytest.fixture
def win(gui):
    from dwm.gui.mainwindow import MainWindow
    w = MainWindow()
    w.resize(1400, 900)
    w.show()
    w.dock_bottom.hide()        # another test may have left it open, and that is remembered
    w.open_network(examples.asia())
    QTest.qWait(80)
    errors = []
    old = sys.excepthook
    sys.excepthook = lambda k, v, tb: errors.append(repr(v))
    yield w
    sys.excepthook = old
    w.doc.dirty = False
    w.close()
    assert not errors, errors[0]


def light(c: str) -> float:
    q = QColor(c)
    f = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in (q.redF(), q.greenF(), q.blueF())]
    return 0.2126 * f[0] + 0.7152 * f[1] + 0.0722 * f[2]


def contrast(a: str, b: str) -> float:
    x, y = sorted((light(a), light(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def test_every_theme_is_complete_and_readable(gui):
    from dwm.gui import theme as T
    names = set(T.THEMES["classic"][1])
    for key, (label, c) in ((k, v[:2]) for k, v in T.THEMES.items()):
        T.set_look("", "default", key)
        c = T.tokens()
        assert set(c) == names, key
        for ink, paper, least in (("TEXT", "PANEL", 7), ("TEXT", "BG", 7), ("TEXT_2", "PANEL", 4.5), ("TEXT_2", "BG", 4.5),
                                  ("ACCENT", "PANEL", 4), ("ON_ACCENT", "ACCENT", 4), ("CHROME_TEXT", "CHROME", 4.5),
                                  ("UP", "UP_SOFT", 3.9), ("DOWN", "DOWN_SOFT", 3.9), ("EVIDENCE", "PANEL", 3)):
            assert contrast(c[ink], c[paper]) >= least, (key, ink, paper, round(contrast(c[ink], c[paper]), 2))


def test_a_theme_can_be_changed_while_the_program_runs(win):
    from dwm.gui import theme as T
    win.show_guide("arrows")
    for key in ("night", "orchid", "classic", "lagoon", "plain"):
        win.set_look("look_theme", key)
        QTest.qWait(20)
        assert T.THEME == key
        img = win.view.viewport().grab().toImage()
        spots = [QColor(img.pixel(x, img.height() - 4)).name().lower() for x in range(2, 40)]       # (some fall on the grid's dots)
        assert max(set(spots), key=spots.count) == T.CANVAS.lower()
        assert T.TEXT.lower() in win.guide.view.document().defaultStyleSheet().lower()


def test_marks_say_which_nodes_changed_and_by_how_much(win):
    before = {i: v.copy() for i, v in win.doc.results.marginals.items()}
    win.doc.set_evidence("xray", "hard", win.doc.net.nodes["xray"].states[0].name)
    marks = win.scene.changes.by_node
    now = win.doc.results.marginals
    assert set(marks) == {i for i in before if abs(now[i] - before[i]).max() >= 0.0005}
    c = marks["lung_cancer"]
    assert c.up and c.delta == pytest.approx(now["lung_cancer"][0] - before["lung_cancer"][0]) and c.text() == "▲ 43"
    assert marks["xray"].origin and marks["xray"].hops == 0 and marks["tb_or_cancer"].hops == 1 and c.hops == 2
    win.doc.set_evidence("xray", None)
    assert marks is not win.scene.changes.by_node and not win.scene.changes.by_node["lung_cancer"].up      # and back again


def test_the_first_finding_in_a_new_window_is_marked_too(gui):
    """What the network said before is known as soon as the window is there, and not only once the error bars are."""
    from dwm.gui.mainwindow import MainWindow
    for bands in (True, False):
        net = examples.asia()
        net.settings["show_bands"] = bands
        w = MainWindow(net)
        try:
            w.show()
            assert not w.scene.changes.by_node
            w.doc.set_evidence("xray", "hard", net.nodes["xray"].states[0].name)
            assert w.scene.changes.by_node["lung_cancer"].text() == "▲ 43", bands
        finally:
            w.doc.dirty = False
            w.close()


def test_nothing_changed_means_no_marks(win):
    win.doc.set_evidence("xray", "hard", win.doc.net.nodes["xray"].states[0].name)
    n = win.doc.net.nodes["smoker"]
    n.x += 40
    win.doc.commit("Move", "layout")
    marks = dict(win.scene.changes.by_node)
    assert marks                                            # still what the last finding did
    win.open_network(examples.asia())
    QTest.qWait(50)
    from dwm.gui import mainwindow as MW
    assert not MW.WINDOWS[-1].scene.changes.by_node


def test_movement_ends_at_the_exact_answer_and_never_holds_the_numbers_back(win):
    from dwm.gui.document import settings
    settings().setValue("motion", "on")
    ch, t = win.scene.changes, [0.0]
    ch.now = lambda: t[0]
    old = float(win.doc.results.marginals["lung_cancer"][0])
    win.doc.set_evidence("xray", "hard", win.doc.net.nodes["xray"].states[0].name)
    new = float(win.doc.results.marginals["lung_cancer"][0])
    assert ch.running() and ch.shown("lung_cancer", 0, new) == pytest.approx(old)
    seen = []
    while t[0] < ch.end:
        seen.append(ch.shown("lung_cancer", 0, new))
        t[0] += 16
    assert seen == sorted(seen) and ch.end < 2500
    ch._tick()
    assert not ch.running() and ch.shown("lung_cancer", 0, new) == new and ch.glow("lung_cancer") == 0


def test_reduced_motion_keeps_the_marks_and_drops_the_movement(win, monkeypatch):
    from dwm.gui import motion
    from dwm.gui.document import settings
    monkeypatch.setattr(motion, "windows_animations", lambda: False)
    win.doc.set_evidence("xray", "hard", win.doc.net.nodes["xray"].states[0].name)
    assert win.scene.changes.by_node and not win.scene.changes.running()
    settings().setValue("motion", "on")
    win.doc.set_evidence("xray", None)
    assert win.scene.changes.running()


def test_sampling_noise_is_not_a_change():
    from dwm.gui.motion import compare
    import numpy as np
    net = examples.by_key("asia")
    a, b = {"smoker": np.array([0.500, 0.500])}, {"smoker": np.array([0.506, 0.494])}
    se = {"smoker": np.array([0.003, 0.003])}
    assert "smoker" in compare(net, a, b) and not compare(net, a, b, se, se)
    rare = compare(net, {"smoker": np.array([1e-6, 1 - 1e-6])}, {"smoker": np.array([1e-5, 1 - 1e-5])})
    assert rare["smoker"].text() == "▲ ×10"


def test_a_picture_for_a_page_is_light_and_has_no_marks(win, tmp_path):
    from PySide6.QtGui import QImage
    from dwm.gui import theme as T
    win.set_look("look_theme", "night")
    win.view.export_image(str(tmp_path / "a.png"))
    was = T.tokens()
    win.doc.set_evidence("xray", "hard", win.doc.net.nodes["xray"].states[0].name)
    win.view.export_image(str(tmp_path / "b.png"))
    assert T.tokens() == was and QColor(QImage(str(tmp_path / "b.png")).pixel(2, 2)).lightness() > 240


def test_effect_bars_and_strength_words(gui):
    from dwm.gui.charts import EffectBars, StrengthMeter
    b = EffectBars()
    b.set_rows([("A: yes", math.nan), ("A: no", 0.1)], "waiting")
    b.resize(300, b.height())
    assert b.grab().width() > 0
    b.set_rows([], "")
    b.grab()
    assert [StrengthMeter(v, 1).word for v in (0.01, 0.05, 0.2, 0.5, 0.9)] == ["very weak", "weak", "moderate", "strong", "very strong"]


def _signs(win, monkeypatch, standing: dict):
    from dwm.gui.document import Document
    monkeypatch.setattr(Document, "standing", lambda self, nid: standing.get(nid, "known"), raising=False)


def test_a_node_that_is_not_known_shows_no_number(win, monkeypatch):
    from PySide6.QtGui import QPainter
    from dwm.gui import canvas as CV
    _signs(win, monkeypatch, {"smoker": "unknown", "bronchitis": "guess"})
    win.doc.net.nodes["smoker"].basis = "not known"
    win.doc.net.nodes["bronchitis"].basis = "guess"
    win.scene.refresh(relayout=True)
    written = []
    real = CV.pct
    monkeypatch.setattr(CV, "pct", lambda *a, **k: (written.append(a[0]), real(*a, **k))[1])
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QStyleOptionGraphicsItem

    def draw(nid):
        written.clear()
        img = QImage(400, 300, QImage.Format.Format_ARGB32)
        img.fill(0)
        p = QPainter(img)
        p.translate(200, 150)
        win.scene.ctx.items[nid].paint(p, QStyleOptionGraphicsItem())
        p.end()
        return len(written)
    assert draw("smoker") == 0 and draw("bronchitis") == 2 and draw("lung_cancer") == 2
    for display in ("name", "pie", "bars"):
        win.doc.net.nodes["smoker"].display = display
        win.scene.refresh(relayout=True)
        assert draw("smoker") == 0


def test_arrows_that_are_not_known_or_guessed(win):
    from PySide6.QtCore import Qt
    from dwm.gui import theme as T
    from dwm.gui.canvas import ArcItem
    arc = win.doc.net.arcs[("smoker", "lung_cancer")]
    item = next(i for i in win.scene.items() if isinstance(i, ArcItem) and i.arc is arc)
    arc.basis = "not known"
    assert item.label() == "!" and item.style()[1].name().lower() == T.ARROW.lower() and item.style()[2] == Qt.PenStyle.DashLine
    arc.basis = "guess"
    assert item.label().startswith("≈") and item.style()[2] == Qt.PenStyle.DashLine
    arc.basis = "reported"
    assert item.style()[2] == Qt.PenStyle.SolidLine


def test_selecting_a_node_shows_what_it_relies_on(win):
    win.go_to_node("tb_or_cancer")
    up, down = win.scene.ctx.trace
    assert up == {("tuberculosis", "tb_or_cancer"), ("lung_cancer", "tb_or_cancer"), ("visit_to_asia", "tuberculosis"),
                  ("smoker", "lung_cancer")}
    assert down == {("tb_or_cancer", "xray"), ("tb_or_cancer", "dyspnea")}
    win.view.legend.refresh()
    assert [k for k, _t in win.view.legend.rows] == ["up", "down"]
    win.scene.clearSelection()
    assert win.scene.ctx.trace is None


def test_every_evidence_type_has_its_own_sign_and_the_key_lists_those_in_use(win):
    from dwm.gui import signs as S, theme as T
    net = win.doc.net
    object.__setattr__(net.nodes["smoker"], "evidence_type", "behavior")
    object.__setattr__(net.nodes["xray"], "evidence_type", "something new")
    assert S.type_of(net.nodes["smoker"]) == "Behavior" and S.type_of(net.nodes["xray"]) == "Not sorted"
    assert S.type_of(net.nodes["dyspnea"]) == ""
    win.scene.refresh(relayout=True)
    win.view.legend.refresh()
    assert ("type", "Behavior") in win.view.legend.rows and ("type", "Not sorted") in win.view.legend.rows
    from dwm.core import medical as MD
    from dwm.core.model import EVIDENCE_TYPES, GENERAL_TYPES
    for names in (MD.TYPES, [t for t in EVIDENCE_TYPES if t in S.TYPES], [t for t in GENERAL_TYPES if t in S.TYPES]):
        assert len({S.TYPES[t][1] for t in names}) == len(names) >= 10
    for theme in T.THEMES:
        T.set_look("", "default", theme)
        for name in S.TYPES:
            assert not S.type_icon(name).isNull()
            c = S.type_color(name)
            assert contrast(c, T.mix(c, T.PANEL, 0.82).name()) >= 2.7, (theme, name)
        assert contrast(T.MISSING, T.PANEL) >= 4.4, theme
    tall = win.view.legend.height()
    win.view.legend.mousePressEvent(None)
    assert win.view.legend.height() < tall
    win.view.legend.mousePressEvent(None)


def test_a_missing_number_is_one_small_sign_on_an_ordinary_box(win, monkeypatch):
    """An ordinary box, without 50/50, and a tiny red exclamation mark in its corner."""
    from dwm.gui import theme as T
    from dwm.gui.canvas import BoxItem
    drawn = []
    monkeypatch.setattr(BoxItem, "paint_corner", lambda self, p, sign, color: drawn.append((self.key(), sign, color)))
    n = win.doc.net.nodes["lung_cancer"]
    n.basis = "not known"
    win.doc.net.nodes["smoker"].basis = "guess"
    _signs(win, monkeypatch, {"lung_cancer": "unknown", "tb_or_cancer": "unknown", "smoker": "guess"})
    drawn.clear()
    win.view.grab()
    assert set(drawn) == {("lung_cancer", "!", T.MISSING), ("tb_or_cancer", "!", T.TEXT_3), ("smoker", "\u2248", T.TEXT_3)}
    win.doc.set_evidence("lung_cancer", "hard", "yes")
    drawn.clear()
    win.view.grab()
    assert "lung_cancer" not in {d[0] for d in drawn}


def test_an_answer_that_assumes_a_cause_is_absent_has_a_star_and_says_which(win):
    from dwm.gui import signs as S
    net = win.doc.net
    net.nodes["smoker"].table[:] = 0.5
    net.nodes["smoker"].basis = "not known"
    win.doc.commit("x", "structure")
    assert S.standing(win.doc, "lung_cancer") == "assumes" and S.standing(win.doc, "smoker") == "unknown"
    win.view.grab()
    win.view.legend.refresh()
    assert "assumes" in [k for k, _t in win.view.legend.rows]


def test_studies_that_disagree_are_counted_and_marked(win):
    from dwm.core.model import Source
    arc = win.doc.net.arcs[("smoker", "lung_cancer")]
    arc.sources[:] = [Source(citation="Example A", measure="Odds ratio, pooled over all", value="2", ci_low="1.5", ci_high="2.5"),
                      Source(citation="Example B", measure="Odds ratio, pooled over all", value="6", ci_low="5", ci_high="7")]
    win.doc.commit("x", "info")
    ctx = win.scene.ctx
    assert ctx.disagree(arc) and ctx.count_text(arc) == "2 ≠"
    arc.sources[1].value, arc.sources[1].ci_low, arc.sources[1].ci_high = "2.1", "1.8", "2.6"
    win.doc.commit("x", "info")
    assert not ctx.disagree(arc) and ctx.count_text(arc) == "2"


def test_labels_do_not_cover_boxes_or_each_other(win):
    from dwm.gui.canvas import ArcItem
    for a in win.doc.net.arcs.values():
        a.label = "a longer label"
    win.scene.rebuild()
    arcs = [i for i in win.scene.items() if isinstance(i, ArcItem) and not i._crowded]
    boxes = [i.sceneBoundingRect().adjusted(9, 9, -9, -9) for i in win.scene.ctx.items.values()]
    assert arcs
    for k, a in enumerate(arcs):
        assert not any(a._label_rect.intersects(b) for b in boxes)
        assert not any(a._label_rect.intersects(b._label_rect) for b in arcs[k + 1:])


def test_the_whole_network_fits_above_the_key(win):
    object.__setattr__(win.doc.net.nodes["smoker"], "evidence_type", "Behavior")
    win.scene.refresh(relayout=True)
    win.view.fit()
    QTest.qWait(200)
    win.view.fit()
    top = win.view.viewport().height()
    assert win.view.legend.geometry().top() >= win.view.viewport().geometry().bottom()
    assert win.view.legend.isVisibleTo(win.view)
    for it in win.scene.ctx.items.values():
        assert win.view.mapFromScene(it.sceneBoundingRect()).boundingRect().bottom() <= top


def test_on_a_low_canvas_the_key_and_the_map_make_room_until_asked_for(win):
    object.__setattr__(win.doc.net.nodes["smoker"], "evidence_type", "Behavior")
    key = win.view.legend
    win.view.set_zoom(2.0)                  # part of the network is out of sight: a case for the map
    QTest.qWait(200)
    key.refresh()
    win.minimap.set_enabled(True)
    assert key.open and not win.minimap.isHidden()
    win.resize(1500, 900)
    win.dock_bottom.show()
    win.resizeDocks([win.dock_bottom], [420], __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.Orientation.Vertical)
    QTest.qWait(150)
    assert win.view.viewport().height() < 500
    key.refresh()
    assert not key.open and key.height() == 24 and win.minimap.isHidden()
    key.mousePressEvent(None)
    win._toggle_minimap(True)
    assert key.open and not win.minimap.isHidden()
    win.dock_bottom.hide()
    QTest.qWait(150)
    key.refresh()
    assert key.open


def test_the_map_opens_from_its_button_where_it_hides_least(win):
    view, m = win.view, win.minimap
    view.set_zoom(2.0)
    QTest.qWait(150)
    assert m.isHidden() and not m.button.isHidden()                 # closed until asked for
    assert m.button.geometry().top() >= view.viewport().geometry().bottom()
    m.button.click()
    QTest.qWait(100)
    assert not m.isHidden() and m.button.isChecked() and win.a_minimap.isChecked()

    def hides():
        g = view.viewport().geometry().topLeft()
        return sum(view.mapFromScene(i.sceneBoundingRect()).boundingRect().translated(g).intersects(m.geometry())
                   for i in win.scene.ctx.items.values())
    best = hides()
    for corner in ((0, 0), (0, 1), (1, 0), (1, 1)):
        m._corner = corner
        m._settle()
        assert hides() == best
    m.button.click()
    assert m.isHidden() and not win.a_minimap.isChecked()
    view.fit()
    QTest.qWait(150)
    assert m.button.isHidden()                                      # nothing is out of sight


def test_selecting_does_not_change_the_size_of_the_drawing_area(win):
    object.__setattr__(win.doc.net.nodes["smoker"], "evidence_type", "Behavior")
    win.view.legend.refresh()
    before = win.view.viewport().size()
    win.go_to_node("smoker")
    QTest.qWait(250)
    assert win.view.legend.isVisibleTo(win.view) and win.view.viewport().size() == before


def _through(win):
    """Arrows that run through the shown label of another arrow (worked out by Qt, not by the program)."""
    from PySide6.QtCore import QLineF, QPointF
    from dwm.gui.canvas import ArcItem
    arcs = [i for i in win.scene.items() if isinstance(i, ArcItem)]
    found = []
    for a in arcs:
        r = a._label_rect
        if a._crowded or r.isNull():
            continue
        sides = [QLineF(r.topLeft(), r.topRight()), QLineF(r.topRight(), r.bottomRight()),
                 QLineF(r.bottomRight(), r.bottomLeft()), QLineF(r.bottomLeft(), r.topLeft())]
        for b in arcs:
            lines = [QLineF(QPointF(*u), QPointF(*v)) for u, v in zip(b.pts, b.pts[1:])]
            if b is not a and any(r.contains(ln.p1()) or any(ln.intersects(x)[0] == QLineF.IntersectionType.BoundedIntersection
                                                             for x in sides) for ln in lines):
                found.append((a.label(), b.arc.key))
    return [a for a in arcs if not a._crowded and a.label()], found


def test_no_arrow_runs_through_the_label_of_another(win):
    from dwm.core.model import Network
    net = Network("Fan")
    hub = net.add_node("hub", x=0, y=0)
    for k in range(12):
        n = net.add_node(f"leaf_{k}", x=260 + 220 * (k % 2), y=-440 + 75 * k)
        net.add_arc(hub.id, n.id).label = f"OR {k}.54"
    win.doc.net = net
    win.scene.rebuild()
    shown, found = _through(win)
    assert len(shown) >= 4 and not found        # how many find room depends on the font
    win.scene.node_item(hub.id).setPos(-60, 200)            # a moved box: the labels settle again a moment later
    QTest.qWait(300)
    shown, found = _through(win)
    assert len(shown) >= 4 and not found        # how many find room depends on the font


def test_an_arrow_that_is_picked_shows_its_label_over_the_others(win):
    from dwm.gui.canvas import ArcItem
    a = next(i for i in win.scene.items() if isinstance(i, ArcItem))
    a.setSelected(True)
    assert a.zValue() == 6
    a.setSelected(False)
    assert a.zValue() == 5


def test_a_field_shows_small_numbers_with_three_figures(gui):
    from dwm.gui.widgets import NumberEdit
    e = NumberEdit(True, width=64)
    for v, text in ((0.0053689, "0.00537"), (0.000123456, "0.000123"), (0.0123456, "0.0123"), (0.5, "0.5"), (0, "0"), (None, "")):
        e.set_value(v)
        assert e.text() == text and e.value() == v
        assert e.fontMetrics().horizontalAdvance(text) + 8 < e.width()


@pytest.mark.parametrize("same", [True, False])
@pytest.mark.parametrize("press", [True, False])
def test_a_right_click_keeps_the_name_being_typed_and_opens_the_menu(win, monkeypatch, same, press):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QContextMenuEvent
    from PySide6.QtWidgets import QApplication
    menus = []
    win.scene.node_menu.disconnect()
    win.scene.node_menu.connect(lambda nid, _p: menus.append(nid))
    first, other = list(win.scene.ctx.items)[:2]
    win.go_to_node(other)
    win.rename_inline(first)
    win._rename_edit.setText("A new name")
    it = win.scene.ctx.items[first if same else other]
    at = win.view.mapFromScene(it.sceneBoundingRect().center())
    vp = win.view.viewport()
    if press:
        QTest.mousePress(vp, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, at)
    QApplication.sendEvent(vp, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, at, vp.mapToGlobal(at)))
    QTest.mouseRelease(vp, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, at)
    QTest.qWait(400)
    names = {n.name: n.id for n in win.doc.net.nodes.values()}
    assert "A new name" in names and win._rename_edit is None
    assert menus == [names["A new name"] if same else other]


def test_the_name_box_stays_open_when_the_key_needs_another_line(win):
    first = next(iter(win.scene.ctx.items))
    view = win.view
    view.centerOn(win.scene.ctx.items[first])
    win.rename_inline(first)
    win._rename_edit.setText("Half typ")
    bar = view.verticalScrollBar()
    for height in (90, 34, 120, 40):
        view.set_strip(height)
        QTest.qWait(10)
        assert win._rename_edit is not None and win._rename_edit.text() == "Half typ"
        it = win.scene.ctx.items[first]
        want = view.mapFromScene(it.mapToScene(it.name_rect())).boundingRect()
        assert abs(win._rename_edit.geometry().center().y() - want.center().y()) <= 2
    win.resize(1200, 700)
    QTest.qWait(30)
    assert win._rename_edit is not None
    bar.setValue(bar.value() + 25 if bar.value() < bar.maximum() else bar.value() - 25)     # scrolling still closes it
    assert win._rename_edit is None


def test_the_plain_look_replaces_an_earlier_one_once(tmp_path):
    """Everyone starts with the new look; a theme picked afterwards stays."""
    from PySide6.QtCore import QSettings
    from dwm.gui import theme as T
    st = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    st.setValue("look_theme", "lagoon")
    st.setValue("look_canvas", "paper")
    T.first_look(st)
    assert st.value("look_theme") == "plain" == T.DEFAULT_THEME and not st.contains("look_canvas")
    st.setValue("look_theme", "night")
    T.first_look(st)
    assert st.value("look_theme") == "night"


def test_error_bars_ride_on_the_moving_bars(win, monkeypatch):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QStyleOptionGraphicsItem
    import numpy as np
    doc = win.doc
    v = float(doc.marginal("lung_cancer")[0])
    monkeypatch.setattr(type(doc), "band", lambda self, nid: {"lo": np.array([v - 0.02, 1 - v - 0.02]), "hi": np.array([v + 0.2, 1 - v + 0.02])})
    item = win.scene.ctx.items["lung_cancer"]
    lines = []

    class Painter(QPainter):
        def drawLine(self, a, b):
            if isinstance(a, QPointF) and a.y() == b.y():
                lines.append((a.x(), b.x()))
            super().drawLine(a, b)

    def draw(shown):
        monkeypatch.setattr(type(win.scene.changes), "shown", lambda self, nid, i, x: shown if i == 0 else x)
        lines.clear()
        img = QImage(400, 300, QImage.Format.Format_ARGB32)
        img.fill(0)
        p = Painter(img)
        p.translate(200, 150)
        item.paint(p, QStyleOptionGraphicsItem())
        p.end()
        return lines[0]
    still, moving = draw(v), draw(v + 0.3)
    assert still[1] > still[0] and moving[0] > still[0] and abs((moving[0] - still[0]) - (moving[1] - still[1])) < 0.01


def test_arrows_follow_a_dragged_box_and_settle_beside_the_others(win):
    from dwm.gui.canvas import ArcItem
    item = win.scene.node_item("tb_or_cancer")
    for x, y in ((900, 40), (-300, 500), (400, 250)):
        item.setPos(x, y)
        for a in item.arcs:
            r = a.src.place()
            assert a.pts[0][0] in (r[0], r[2])                       # at once
        QTest.qWait(200)
        for a in (i for i in win.scene.items() if isinstance(i, ArcItem)):
            for (px, py), box in ((a.pts[0], a.src.place()), (a.pts[-1], a.dst.place())):
                assert px in (box[0], box[2]) and box[1] < py < box[3]
            assert a.boundingRect().contains(a.p1) and a.boundingRect().contains(a.p2)
    assert win.scene._label_timer.isActive() is False


def test_a_maybe_link_is_a_band_and_never_an_arrow(win):
    from dwm.gui import signs as S
    from dwm.gui.canvas import ArcItem, MaybeItem
    net = win.doc.net
    before = {i.arc.key: i.pts for i in win.scene.items() if isinstance(i, ArcItem)}
    arc = net.add_maybe("visit_to_asia", "bronchitis", "seen together")
    arc.basis = "not known"
    win.doc.commit("Maybe", "structure")
    win.scene.rebuild()
    win.view.legend.refresh()
    [band] = win.scene.maybes
    assert isinstance(band, MaybeItem) and band.label() == "" and band.zValue() < 2
    assert {i.arc.key: i.pts for i in win.scene.items() if isinstance(i, ArcItem) and i is not band} == before
    assert S.trace(net, "bronchitis")[0] == {("smoker", "bronchitis")}
    kinds = [k for k, _t in win.view.legend.rows]
    assert "maybe" in kinds and "unknown" not in kinds
    band.setSelected(True)
    assert win.scene.selected()[1] == [arc.key] and band.zValue() < 2
    win.view.grab()
    old = band.pts
    win.scene.node_item("bronchitis").setPos(900, 900)
    assert band.pts != old
    net.settings["show_maybe"] = False
    win.scene.refresh()
    win.view.legend.refresh()
    assert not band.isVisible() and "maybe" not in [k for k, _t in win.view.legend.rows]


def test_a_maybe_link_bends_around_a_box_in_between(win):
    import numpy as np
    from dwm.core.model import Network
    from dwm.gui import route as RT
    net = Network("Column")
    for k in range(3):
        net.add_node(f"n{k}", x=0, y=110 * k)
    net.add_maybe("n0", "n2")
    net.add_maybe("n0", "n1")
    win.doc.net = net
    win.scene.rebuild()
    for band in win.scene.maybes:
        others = np.array([i.place() for k, i in win.scene.ctx.items.items() if k not in band.arc.key])
        assert not RT.hits(others, np.array([(*a, *b) for a, b in zip(band.pts, band.pts[1:])])).any()
        (a, b), (r, q) = (band.pts[0], band.pts[-1]), (band.src.place(), band.dst.place())
        for (x, y), box in ((a, r), (b, q)):                    # it reaches both boxes
            assert box[0] - 1 <= x <= box[2] + 1 and box[1] - 1 <= y <= box[3] + 1


def test_many_maybe_links_stay_in_the_background_and_in_the_picture(win):
    from dwm.core.model import Network
    net = Network("Column")
    for k in range(6):
        net.add_node(f"n{k}", x=0, y=110 * k)
    for a in range(6):
        for b in range(a):
            net.add_maybe(f"n{a}", f"n{b}")
    win.doc.net = net
    win.scene.rebuild()
    bands = win.scene.maybes
    assert len(bands) == 15 and all(b.quiet() for b in bands)
    win.scene.node_item("n2").setSelected(True)
    assert {b.arc.key for b in bands if not b.quiet()} == {b.arc.key for b in bands if "n2" in b.arc.key}
    win.scene.clearSelection()
    win.scene.node_item("n4").hoverEnterEvent(None)
    assert sum(not b.quiet() for b in bands) == 5
    win.scene.node_item("n4").hoverLeaveEvent(None)
    assert all(b.quiet() for b in bands)
    win.view.fit()
    seen = win.view.mapToScene(win.view.viewport().rect()).boundingRect()
    assert all(seen.contains(b._path.boundingRect().adjusted(0, 0, 1, 1)) for b in bands)
    win.view.grab()
    for b in list(bands)[8:]:
        del net.arcs[b.arc.key]
    win.scene.rebuild()
    assert len(win.scene.maybes) == 8 and not any(b.quiet() for b in win.scene.maybes)


def test_a_selected_node_fades_what_is_far_from_it(win, tmp_path):
    from PySide6.QtGui import QImage
    from dwm.gui import signs as S
    from dwm.gui.canvas import ArcItem
    ctx = win.scene.ctx
    assert ctx.steps is None and ctx.away("smoker") == 0 and S.strength(ctx.away("smoker")) == 1
    before = tmp_path / "a.png"
    win.view.export_image(str(before))
    win.go_to_node("visit_to_asia")
    assert {k: ctx.away(k) for k in win.doc.net.nodes} == {
        "visit_to_asia": 0, "tuberculosis": 1, "tb_or_cancer": 2, "lung_cancer": 3, "xray": 3, "dyspnea": 3, "smoker": 4, "bronchitis": 4}
    shown = [S.strength(k) for k in (0, 1, 2, 3, 4, 9, None)]
    assert shown[0] == shown[1] == 1 and all(a > b for a, b in zip(shown[1:4], shown[2:5])) and shown[4] == shown[5] > shown[6] > 0.1
    arrows = {i.arc.key: i for i in win.scene.items() if type(i) is ArcItem}
    assert arrows[("visit_to_asia", "tuberculosis")].steps_away() == 1 and arrows[("tuberculosis", "tb_or_cancer")].steps_away() == 2
    assert arrows[("visit_to_asia", "tuberculosis")].zValue() > arrows[("tuberculosis", "tb_or_cancer")].zValue()
    win.grab()
    # a picture of the network is the same, whatever is selected
    after = tmp_path / "b.png"
    win.view.export_image(str(after))
    assert QImage(str(before)) == QImage(str(after)) and ctx.steps is not None
    # another highlight has the say while it is on
    ctx.highlight_nodes = {"smoker"}
    assert ctx.away("smoker") == 0
    ctx.highlight_nodes = None
    win.doc.net.add_node("alone", "Alone")
    win.doc.commit("Add", "structure")
    assert ctx.away("alone") is None
    win.grab()
    win.scene.clearSelection()
    assert ctx.steps is None


def test_a_closed_section_is_as_near_as_the_nearest_node_in_it(win):
    net = win.doc.net
    sid = net.add_submodel("Lungs").id
    for i in ("lung_cancer", "bronchitis"):
        net.nodes[i].submodel = sid
    win.doc.commit("Group", "structure")
    win.go_to_node("smoker")
    assert win.scene.ctx.away("@" + sid) == 1 and win.scene.ctx.away("tb_or_cancer") == 2
    win.grab()
