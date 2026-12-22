"""Version 1.1: typing intervals, studies on arrows, equation nodes, layout with sections, and the Guide's own facts.

The window tests run on Qt's "offscreen" platform, like tests/test_gui.py.
"""
import os
import re
import sys
import traceback

import numpy as np
import pytest

from dwm import examples
from dwm.core import analysis as A
from dwm.core import definitions as D
from dwm.core import layout as LY
from dwm.core.model import Source

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
GUI_DIR = os.path.join(os.path.dirname(HERE), "dwm", "gui")


# ---------------------------------------------------------------- the engine side

def test_regression_formula_and_back():
    spec = {"kind": "logistic", "intercept": -3.5,
            "terms": [{"parent": "late_delivery", "state": None, "coef": 2.4}, {"parent": "distance", "state": None, "coef": 0.012},
                      {"parent": "stage", "state": "late", "coef": -0.4}]}
    text = D.regression_formula(spec)
    assert text.startswith("logistic(") and "2.4*late_delivery" in text and '(stage == "late")' in text
    back = D.parse_regression(text)
    assert back["kind"] == "logistic" and back["intercept"] == pytest.approx(-3.5)
    assert [(t["parent"], t["state"], t["coef"]) for t in back["terms"]] == [
        ("late_delivery", None, 2.4), ("distance", None, 0.012), ("stage", "late", -0.4)]
    lin = D.regression_formula({"kind": "linear", "intercept": 20, "sd": 5, "terms": [{"parent": "x", "state": None, "coef": 15}]})
    assert D.parse_regression(lin)["kind"] == "linear" and D.parse_regression(lin)["sd"] == pytest.approx(5)
    assert D.parse_regression("iff(a, 0.9, 0.1)") is None          # any other formula is left alone


def test_an_equation_node_is_one_node_not_a_table():
    """Different values of X change Y through the equation: check the numbers the equation should give."""
    net = examples.late_delivery()
    c = net.nodes["complaint"]
    assert c.def_type == "expression"
    t = D.full_cpt(net, c)                       # late_delivery x distance x (yes, no)
    mid = net.nodes["distance"].state_values()

    def logistic(z):
        return 1 / (1 + np.exp(-z))
    for i, late in enumerate((1, 0)):
        for j, km in enumerate(mid):
            assert t[i, j, 0] == pytest.approx(logistic(-3.5 + 2.4 * late + 0.012 * km))
    r = A.response(net, "complaint", "distance")
    assert r["x_names"] == ["short", "medium", "long"]
    assert list(r["x_values"]) == list(mid)
    assert r["dist"][0, 0] < r["dist"][1, 0] < r["dist"][2, 0]        # longer trips, more complaints
    assert r["curve"] is not None and len(r["curve"]["x"]) == len(r["curve"]["y"]) > 10
    r2 = A.response(net, "complaint", "late_delivery")
    assert r2["dist"][0, 0] == pytest.approx(net.query("complaint", {"late_delivery": "yes"})["yes"], abs=1e-9)
    with pytest.raises(Exception):
        A.response(net, "complaint", "refund")                       # not a parent


def test_direction_of_an_arrow():
    net = examples.late_delivery()
    assert A.influence(net, "heavy_traffic", "late_delivery")[1] == 1            # raises
    assert A.influence(net, "experienced_driver", "late_delivery")[1] == -1      # lowers
    # the states of Distance count upward (short, medium, long): more distance, more complaints
    assert A.influence(net, "distance", "complaint")[1] == 1
    st, _sign = A.influence(net, "damaged_parcel", "refund")
    assert st > A.influence(net, "distance", "complaint")[0]


def test_arrows_hold_their_own_studies():
    net = examples.late_delivery()
    a = net.arcs[("heavy_traffic", "late_delivery")]
    assert a.relation == "raises the chance of" and len(a.sources) == 3
    assert a.auto_label() == "OR 3.2 · 3 studies"                   # the study the model uses, and how many there are
    a.label = "my own text"
    assert a.auto_label() == "my own text"
    # a node sees the studies of every arrow that touches it
    around = net.arcs_of("late_delivery")
    assert [x.child for x in around[:4]].count("late_delivery") >= 3 and around[-1].parent == "late_delivery"
    total = len(net.nodes["late_delivery"].sources) + sum(len(x.sources) for x in around)
    assert total == 7
    # the same paper filed in several places is found from any of them
    first = a.sources[0]
    places = [net.where_label(w) for w, _s in net.cited_elsewhere(first)]
    assert "Late delivery" in places and "Heavy traffic" in places
    # a reference-only arrow holds studies and changes nothing
    ref = net.arcs[("rush_hour", "late_delivery")]
    assert ref.used is False and len(ref.sources) == 2 and "rush_hour" not in net.nodes["late_delivery"].parents


def test_studies_keep_the_reported_text():
    s = Source(citation="Example entry (not a real paper)", measure="OR", value="3.20", ci_low="2.10", ci_high="4.90")
    assert (s.value, s.ci_low, s.ci_high) == ("3.20", "2.10", "4.90")     # exactly as typed, never converted
    assert s.number() == [3.2, 2.1, 4.9] or tuple(s.number()) == (3.2, 2.1, 4.9)
    t = Source(citation="  example ENTRY (not a real paper) ")
    assert s.same_paper(t)
    assert not s.same_paper(Source(citation="Another example entry (not a real paper)"))


def test_tidy_places_sections_too():
    net = examples.late_delivery()
    for n in net.nodes.values():
        n.x = n.y = 0.0
    for s in net.submodels.values():
        s.x = s.y = 0.0
    LY.auto_layout(net)
    subs = {s.name: s for s in net.submodels.values()}
    top = [n for n in net.nodes.values() if not n.submodel]
    by = {n.id: n for n in top}
    assert subs["Road conditions"].x < by["heavy_traffic"].x < by["late_delivery"].x < by["complaint"].x < by["refund"].x
    spots = [(round(n.x), round(n.y)) for n in top] + [(round(s.x), round(s.y)) for s in subs.values()]
    assert len(set(spots)) == len(spots)                              # nothing sits on top of something else
    inside = [n for n in net.nodes.values() if n.submodel == subs["Road conditions"].id]
    assert len({(round(n.x), round(n.y)) for n in inside}) == len(inside)


def test_the_guide_numbers_are_what_the_engine_gives():
    """Numbers quoted in the Guide for the Late delivery example. If the example changes, the Guide must follow."""
    from dwm.gui.guide_text import TOPICS
    text = " ".join(t[4] for t in TOPICS)
    net = examples.late_delivery()

    def pct(v):
        return f"{100 * float(v):.1f}%"
    facts = [net.query("late_delivery")["yes"],
             net.query("late_delivery", {"heavy_traffic": "yes"})["yes"],
             net.query("late_delivery", {"breakdown": "yes"})["yes"],
             net.query("heavy_traffic", {"late_delivery": "yes"})["yes"],
             net.query("late_delivery", {"complaint": "yes"})["yes"],
             net.query("complaint", {"late_delivery": "yes"})["yes"]]
    for v in facts:
        assert pct(v) in text, pct(v)
    assert pct(facts[0]) == "6.9%" and pct(facts[1]) == "12.2%" and pct(facts[3]) == "57.1%"
    # doing is not seeing: forcing a late delivery leaves the traffic where it was
    assert net.query("heavy_traffic", do={"late_delivery": "yes"})["yes"] == pytest.approx(net.query("heavy_traffic")["yes"])
    # the Excel page: an odds ratio of 4 instead of 3.2
    net.nodes["late_delivery"].effects["factors"]["heavy_traffic"]["yes"]["v"] = [4.0]
    net.touch_params(net.nodes["late_delivery"])
    assert pct(net.query("late_delivery", {"heavy_traffic": "yes"})["yes"]) == "14.7%" and "14.7%" in text


def test_guide_links_point_at_real_pages():
    from dwm.gui.guide_text import TOPICS
    ids = {t[0] for t in TOPICS}
    assert len(ids) == len(TOPICS)
    asked = set()
    for name in os.listdir(GUI_DIR):
        if not name.endswith(".py") or name == "guide_text.py":
            continue
        src = open(os.path.join(GUI_DIR, name), encoding="utf-8").read()
        asked |= set(re.findall(r'HelpButton\("([a-z0-9_]+)"', src))
        asked |= set(re.findall(r'show_guide\("([a-z0-9_]+)"\)', src))
        asked |= set(re.findall(r'heading\("[^"]*",\s*"([a-z0-9_]+)"', src))
    assert asked and asked <= ids, sorted(asked - ids)
    # every page a page links to exists as well
    for t in TOPICS:
        for ref in re.findall(r'href="guide:([a-z0-9_]+)"', t[4]):
            assert ref in ids, (t[0], ref)


def test_wording_is_general():
    """The program is for any subject: the interface does not talk about patients or disease.
    (The health example and the ICD-10 option of the Evidence Library are features, and stay, and so is the list of evidence types in signs.py.)"""
    banned = re.compile(r"\b(patient|patients|clinical|clinician|disease|diseases|diagnosis|diagnoses|symptom|symptoms)\b", re.I)
    allowed_files = {"evlib.py", "signs.py"}
    hits = []
    for name in sorted(os.listdir(GUI_DIR)):
        if not name.endswith(".py") or name in allowed_files:
            continue
        for i, line in enumerate(open(os.path.join(GUI_DIR, name), encoding="utf-8"), 1):
            for m in re.finditer(r'"([^"\\]|\\.)*"', line):
                if banned.search(m.group(0)):
                    hits.append(f"{name}:{i}: {m.group(0)[:90]}")
    assert hits == []


# ---------------------------------------------------------------- typing numbers

def test_what_a_typed_cell_means():
    from dwm.gui.tables import read_cell
    good = {"0.28": (0.28, None, None), "28%": (0.28, None, None), "0,28": (0.28, None, None),
            "0.9 (0.8-0.95)": (0.9, 0.8, 0.95), "0.9 (0.8–0.95)": (0.9, 0.8, 0.95), "0.9 [0.8, 0.95]": (0.9, 0.8, 0.95),
            "0.9 (95% CI 0.8-0.95)": (0.9, 0.8, 0.95), "90% (95% CI 80% to 95%)": (0.9, 0.8, 0.95),
            "0.9 ± 0.05": (0.9, 0.85, 0.95), "90 (80-95)": (0.9, 0.8, 0.95)}
    for text, want in good.items():
        got, why = read_cell(text)
        assert got is not None, (text, why)
        for g, w_ in zip(got, want):
            assert (g is None and w_ is None) or g == pytest.approx(w_), (text, got)
    got, why = read_cell("27/30")
    assert got[0] == pytest.approx(0.9) and got[1] < 0.9 < got[2]            # a count brings its own interval
    assert read_cell("1.4")[0][0] == pytest.approx(0.014)                    # above 1 is read as a percentage
    for text in ("", "abc", "-0.2", "140", "0.8-0.95", "0.5 (0.6-0.7)", "1 2 3 4", "5/0", "7/3"):
        got, why = read_cell(text)
        assert got is None and why, text                                     # refused, with a reason to show


# ---------------------------------------------------------------- the window

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QPointF, QSettings, Qt, QTimer                        # noqa: E402
from PySide6.QtTest import QTest                                               # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QLineEdit             # noqa: E402


@pytest.fixture(scope="module")
def gui(tmp_path_factory):
    home = tmp_path_factory.mktemp("appdata")
    os.environ["APPDATA"] = str(home)
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(home))
    app = QApplication.instance() or QApplication(sys.argv[:1])
    from dwm.gui import theme
    theme.apply(app)
    errors = []
    old_hook = sys.excepthook
    sys.excepthook = lambda k, v, tb: errors.append("".join(traceback.format_exception(k, v, tb)))
    yield app, errors
    sys.excepthook = old_hook
    from dwm.gui import mainwindow as MW
    for w in list(MW.WINDOWS):
        w.doc.dirty = False
        w.close()
    app.processEvents()


def pump(app, n=20, ms=0):
    for _ in range(n):
        app.processEvents()
    if ms:
        QTest.qWait(ms)
        app.processEvents()


def small_window(app):
    from dwm.gui.mainwindow import MainWindow
    w = MainWindow()
    w.resize(1400, 900)
    w.show()
    pump(app, 30, 80)
    net = w.doc.net
    a, b, c = net.add_node(name="Rain"), net.add_node(name="Wet road"), net.add_node(name="Sprinkler")
    a.x, a.y, b.x, b.y, c.x, c.y = 200, 150, 360, 380, 520, 150
    net.add_arc(a.id, b.id)
    net.add_arc(c.id, b.id)
    w.doc.commit("setup", "structure")
    pump(app, 20, 50)
    return w, a, b, c


def type_cell(app, tv, r, c, text):
    idx = tv.m.index(r, c)
    tv.setCurrentIndex(idx)
    tv.edit(idx)
    pump(app, 5)
    ed = tv.findChild(QLineEdit)
    assert ed is not None
    ed.setText(text)
    QTest.keyClick(ed, Qt.Key.Key_Return)
    pump(app, 10, 20)


def test_typing_an_interval_into_a_table(gui):
    """The fault reported in version 1.0: a refused entry raised inside the program. Nothing may raise, whatever is typed."""
    app, errors = gui
    w, a, b, c = small_window(app)
    said = []
    w.doc.message.connect(said.append)
    w.go_to_node(b.id)
    pump(app, 20, 50)
    tv = w.inspector.page.defn.table
    col = len(tv.m.parents)
    type_cell(app, tv, 0, col, "0.9 (0.8-0.95)")
    n = w.doc.net.nodes[b.id]
    assert n.table[0, 0, 0] == pytest.approx(0.9) and n.table[0, 0, 1] == pytest.approx(0.1)
    assert n.table_lo[0, 0, 0] == pytest.approx(0.8) and n.table_hi[0, 0, 0] == pytest.approx(0.95)
    type_cell(app, tv, 1, col, "27/30")
    n = w.doc.net.nodes[b.id]
    assert n.table[0, 1, 0] == pytest.approx(0.9) and n.table_lo[0, 1, 0] < 0.9 < n.table_hi[0, 1, 0]
    for text in ("abc", "0.5 (0.6-0.7)", "0.8-0.95", "170", ""):
        said.clear()
        type_cell(app, tv, 2, col, text)
        assert w.doc.net.nodes[b.id].table[1, 0, 0] == pytest.approx(0.5), text       # the cell keeps its number
        assert said, text                                                             # and the user is told why
    assert not errors, errors[0] if errors else ""
    w.a_undo.trigger()                                                # entries typed in quick succession are one undo step
    pump(app)
    n = w.doc.net.nodes[b.id]
    assert n.table[0, 0, 0] == pytest.approx(0.5) and (n.table_lo is None or np.isnan(n.table_lo).all())
    w.doc.dirty = False
    w.close()


def test_interval_fields_of_risk_factors(gui):
    app, errors = gui
    from dwm.gui.definition import IntervalFields
    w, a, b, c = small_window(app)
    said = []
    w.doc.message.connect(said.append)
    w.go_to_node(b.id)
    pump(app, 20, 50)
    w.inspector.page.defn._set_type("effects")
    pump(app, 20, 50)

    def fields():
        return w.inspector.page.defn.sub.findChildren(IntervalFields)

    def enter(f, text):
        f.setText(text)
        QTest.keyClick(f, Qt.Key.Key_Return)
        pump(app, 8, 10)
    f = fields()[0]                                                   # the baseline risk
    enter(f.lo, "0.05")
    assert not w.doc.net.nodes[b.id].effects.get("baseline_ci")       # one end alone is not an interval yet
    enter(fields()[0].hi, "0.2")
    eff = w.doc.net.nodes[b.id].effects
    base = eff["baseline"][0]
    assert eff.get("baseline_ci") and eff["baseline_ci"][0] <= base <= eff["baseline_ci"][1] or said
    # the wrong way round is refused with a reason, and nothing breaks
    said.clear()
    f = fields()[1]
    enter(f.lo, "9")
    enter(fields()[1].hi, "2")
    assert said
    assert not errors, errors[0] if errors else ""
    # tabbing through a number without changing it does not round it
    from dwm.gui.widgets import NumberEdit
    e = NumberEdit(True)
    e.set_value(0.123456789)
    e.editingFinished.emit()
    pump(app, 5)
    assert e.value() == pytest.approx(0.123456789)
    w.doc.dirty = False
    w.close()


def test_new_node_is_named_inside_the_node(gui):
    app, errors = gui
    from dwm.gui.mainwindow import MainWindow
    w = MainWindow()
    w.resize(1200, 800)
    w.show()
    pump(app, 30, 80)
    v = w.view
    spot = v.mapFromScene(QPointF(300, 250))
    QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
    pump(app, 5)
    QTest.mouseDClick(v.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
    pump(app, 10, 80)
    assert len(w.doc.net.nodes) == 1
    nid = next(iter(w.doc.net.nodes))
    e = w._rename_edit
    assert e is not None                                              # the name is being typed straight away
    item = w.scene.ctx.items[nid]
    box = v.mapFromScene(item.mapToScene(item.boundingRect())).boundingRect()
    g = e.geometry()
    assert box.adjusted(-2, -2, 2, 2).contains(g), (box, g)           # the field sits inside the node, not beside it
    e.setText("Blood pressure")
    QTest.keyClick(e, Qt.Key.Key_Return)
    pump(app, 10, 50)
    n = next(iter(w.doc.net.nodes.values()))
    assert n.name == "Blood pressure" and n.id == "blood_pressure" and w._rename_edit is None
    assert not errors, errors[0] if errors else ""
    w.doc.dirty = False
    w.close()


def test_sources_tab_files_and_studies_for_several_nodes(gui, tmp_path):
    app, errors = gui
    from PySide6.QtGui import QColor, QImage
    from dwm.gui.infotabs import SourceDialog, source_files
    from dwm.gui.mainwindow import MainWindow
    w = MainWindow(examples.late_delivery())
    w.show()
    pump(app, 30, 100)
    net = w.doc.net
    w.go_to_node("late_delivery")
    pump(app, 20, 50)
    w.inspector.show_tab("Sources")
    tab = w.inspector.sources_tab()
    groups = tab.groups()
    assert groups[0][0] is None and len(groups) == 1 + len(net.arcs_of("late_delivery"))
    assert [t for _k, _h, t in groups[1:]][0].startswith("From ") and groups[-1][2].startswith("To ")
    assert tab.total() == 7
    # a picture and a file onto a study, from the Sources tab
    img = QImage(64, 40, QImage.Format.Format_RGB32)
    img.fill(QColor("#3366aa"))
    pic, pdf = str(tmp_path / "fig a.png"), str(tmp_path / "paper.pdf")
    img.save(pic)
    open(pdf, "wb").write(b"%PDF-1.4 test")
    key, src = tab.all_sources()[0]
    tab.attach_to(key, src.uid, ("paths", [pic, pdf]))
    holder = tab.holder(key)
    assert sorted(a.name for a in source_files(holder, holder.source_by_uid(src.uid))) == ["fig a.png", "paper.pdf"]
    tab.attach_to(key, src.uid, ("image", img))                       # a pasted picture
    assert len(source_files(holder, holder.source_by_uid(src.uid))) == 3
    before = len(net.nodes["late_delivery"].sources)
    tab.attach_new(("paths", [pic]))                                  # a file dropped on the tab starts a new entry
    assert len(w.doc.net.nodes["late_delivery"].sources) == before + 1

    # one study about the node itself and about two links, one of them to a node it is not connected with yet
    def drive():
        dlg = app.activeModalWidget()
        assert isinstance(dlg, SourceDialog)
        dlg.citation.setPlainText("Example entry (not a real study): several places")
        dlg.f["paper_id"].setText("EX-9")
        dlg.measure.setCurrentText("OR")
        dlg.f["value"].setText("1.8")
        for i in range(dlg.about.count()):
            dlg.about.item(i).setCheckState(Qt.CheckState.Checked if i in (0, 1) else Qt.CheckState.Unchecked)
        dlg.add_pair("damaged_parcel", "late_delivery")
        dlg._ok()
    QTimer.singleShot(300, drive)
    tab.add()
    pump(app, 20, 80)
    net = w.doc.net
    new = net.arcs[("damaged_parcel", "late_delivery")]
    assert new.used is False and [s.paper_id for s in new.sources] == ["EX-9"]     # added for reference: no table changed
    copies = [s for _k, s in w.inspector.sources_tab().all_sources() if s.paper_id == "EX-9"]
    assert len(copies) == 3
    assert len(net.cited_elsewhere(copies[0])) == 2
    # it all travels with the file
    path = str(tmp_path / "t.dwm")
    net.save(path)
    from dwm import io as IO
    back = IO.load(path)
    assert len(back.arcs[("damaged_parcel", "late_delivery")].sources) == 1
    assert sum(1 for a in back.nodes["late_delivery"].attachments if a.source) >= 4
    assert not errors, errors[0] if errors else ""
    w.doc.dirty = False
    w.close()


def test_arrow_page_and_what_it_says(gui):
    app, errors = gui
    from dwm.gui.mainwindow import MainWindow
    from dwm.gui.relation import ForestPlot, direction_text
    w = MainWindow(examples.late_delivery())
    w.show()
    pump(app, 30, 100)
    net = w.doc.net
    w.go_to_arc(("heavy_traffic", "late_delivery"))
    pump(app, 30, 100)
    titles = [w.inspector.page.tabs.tabText(i) for i in range(w.inspector.page.tabs.count())]
    assert titles[0] == "Effect" and any(t.startswith("Papers") and t.endswith("3") for t in titles)
    w.inspector.page.relation.studies_fold.button.click()
    assert w.inspector.findChildren(ForestPlot)
    n = net.nodes
    assert direction_text(n["heavy_traffic"], n["late_delivery"], 1) == "Heavy traffic = yes makes Late delivery = yes more likely."
    assert direction_text(n["experienced_driver"], n["late_delivery"], -1) == \
        "Experienced driver = yes makes Late delivery = yes less likely."
    assert direction_text(n["distance"], n["complaint"], 1) == "Distance = long makes Customer complaint = yes more likely."
    assert "depends" in direction_text(n["distance"], n["complaint"], 0)
    # how a parent changes an equation node, in words
    w.go_to_node("complaint")
    pump(app, 30, 150)
    panel = w.inspector.page.response
    assert panel.pick.count() == 2
    assert "33.3%" in panel.text.text() and "4.8%" in panel.text.text()
    panel.pick.setCurrentIndex(1)
    panel.refresh()
    pump(app, 10, 50)
    assert "Distance" in panel.text.text()
    assert not errors, errors[0] if errors else ""
    w.doc.dirty = False
    w.close()


def test_workbooks_open_drop_and_merge(gui, tmp_path, monkeypatch):
    app, errors = gui
    from PySide6.QtWidgets import QMessageBox
    from dwm import io as IO
    from dwm.gui.mainwindow import MainWindow
    from dwm.io import tabular as TB
    seen = []

    def closer():
        b = app.activeModalWidget()
        if b is not None:
            seen.append(b.windowTitle() + " | " + (b.text() if isinstance(b, QMessageBox) else ""))
            b.close()
    w = MainWindow(examples.late_delivery())
    w.show()
    pump(app, 30, 100)
    book = str(tmp_path / "delivery.xlsx")
    IO.save(w.doc.net, book)
    w2 = w.open_path(book)                                             # nothing to report: no dialog, a new unsaved window
    pump(app, 30, 100)
    assert w2 is not w and w2.doc.dirty and not w2.doc.path
    for i in w.doc.net.nodes:
        if w.doc.net.nodes[i].kind == "chance":
            np.testing.assert_allclose(w.doc.marginal(i), w2.doc.marginal(i), atol=1e-12)
    # dropped on an empty window
    flat = str(tmp_path / "edges.xlsx")
    TB.write_xlsx(flat, [{"name": "Sheet1", "rows": [["From", "To", "Citation", "Measure", "Value"],
                                                     ["Rain", "Wet road", "Example entry A (not a real study)", "OR", "6.0"],
                                                     ["Wet road", "Accident", "", "", ""]]}])
    w3 = MainWindow()
    w3.show()
    pump(app, 20, 50)
    QTimer.singleShot(400, closer)
    w3.dropped([flat], None, QPointF(0, 0))
    pump(app, 30, 200)
    assert len(w3.doc.net.nodes) == 3 and len(w3.doc.net.arcs[("rain", "wet_road")].sources) == 1
    assert len({(round(n.x), round(n.y)) for n in w3.doc.net.nodes.values()}) == 3          # laid out, not in a pile
    # a table of cases is not a network, and says so
    cases = tmp_path / "cases.csv"
    cases.write_text("age,smoker,outcome\n50,yes,no\n61,no,yes\n")
    seen.clear()
    QTimer.singleShot(400, closer)
    assert w3.open_path(str(cases)) is None
    pump(app, 10, 50)
    assert seen and "No network" in seen[0]
    # merging a workbook into the open network adds studies and nodes and moves no number
    more = str(tmp_path / "more.xlsx")
    TB.write_xlsx(more, [{"name": "Sheet1", "rows": [["From", "To", "Citation", "Measure", "Value"],
                                                     ["Heavy traffic", "Late delivery", "Example entry Z (not a real study)", "OR", "2.9"],
                                                     ["Road works", "Heavy traffic", "Example entry Y (not a real study)", "RR", "1.7"]]}])
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (more, "")))

    def agree():
        b = app.activeModalWidget()
        if b is not None:
            yes = [x for x in b.buttons() if "Merge" in x.text()]
            (yes[0].click() if yes else b.accept())
    before = w.doc.net.query("late_delivery", {"heavy_traffic": "yes"})["yes"]
    QTimer.singleShot(500, agree)
    w.merge_file()
    pump(app, 30, 200)
    net = w.doc.net
    assert "road_works" in net.nodes and net.arcs[("road_works", "heavy_traffic")].used is False
    assert [s.value for s in net.arcs[("heavy_traffic", "late_delivery")].sources][-1] == "2.9"
    assert net.query("late_delivery", {"heavy_traffic": "yes"})["yes"] == pytest.approx(before)
    # the example workbook command writes a workbook and its folder
    ex = str(tmp_path / "Example network workbook.xlsx")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (ex, "")))
    QTimer.singleShot(400, closer)
    w.excel_example()
    pump(app, 10, 50)
    assert os.path.exists(ex) and os.path.isdir(str(tmp_path / "Example network workbook files"))
    assert not errors, errors[0] if errors else ""
    for x in (w, w2, w3):
        x.doc.dirty = False
        x.close()


def test_every_help_button_opens_a_page(gui):
    app, errors = gui
    from dwm.gui.guide_text import TOPICS
    from dwm.gui.mainwindow import MainWindow
    from dwm.gui.widgets import HelpButton
    ids = {t[0] for t in TOPICS}
    w = MainWindow(examples.late_delivery())
    w.show()
    pump(app, 30, 100)
    topics = set()
    for nid in ("late_delivery", "complaint", "refund", "heavy_traffic", "distance"):
        w.go_to_node(nid)
        pump(app, 20, 50)
        topics |= {b.topic for b in w.findChildren(HelpButton)}
    w.go_to_arc(("heavy_traffic", "late_delivery"))
    pump(app, 20, 50)
    topics |= {b.topic for b in w.findChildren(HelpButton)}
    assert len(topics) > 10 and topics <= ids, sorted(topics - ids)
    assert not errors, errors[0] if errors else ""
    w.doc.dirty = False
    w.close()
