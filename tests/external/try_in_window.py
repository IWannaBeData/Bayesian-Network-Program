"""Use the program in its real window, the way a person does, with workbooks of a folder, and keep pictures of it.

    python tests/external/try_in_window.py FOLDER_WITH_WORKBOOKS FOLDER_FOR_PICTURES

Runs with its own settings, writes only into the second folder, and closes its own window at the end."""
import glob
import os
import sys
import time
import traceback

out = os.path.abspath(sys.argv[2])
os.makedirs(out, exist_ok=True)
os.environ["DWM_SETTINGS"] = os.path.join(out, "settings")
sys.path.insert(0, os.environ.get("DWM_APP") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from PySide6.QtCore import QPointF, Qt, QTimer          # noqa: E402
from PySide6.QtTest import QTest                        # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog     # noqa: E402

app = QApplication([])
from dwm.core.model import CHANCE                       # noqa: E402
from dwm.gui import mainwindow as MW                    # noqa: E402
from dwm.gui import theme as T                          # noqa: E402

T.apply(app)
problems, step = [], 0


def crash(*a):
    problems.append("ERROR " + "".join(traceback.format_exception(*a)))


sys.excepthook = crash


def settle(ms=60):
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        QTest.qWait(5)


def picture(name):
    global step
    step += 1
    settle(150)
    w.grab().save(os.path.join(out, f"{step:02d} {name}.png"))


def close_messages():
    d = app.activeModalWidget()
    if isinstance(d, QDialog):
        print("  message:", d.windowTitle(), "|", (d.text() + " " + d.informativeText())[:300] if hasattr(d, "informativeText") else "")
        d.accept()


def spot(nid, row):
    """Where a state of a node is on the canvas."""
    item = w.scene.ctx.items[nid]
    b = item.box()
    k = len(w.doc.net.nodes[nid].states)
    h = (b.height() - item.header_h - 8) / k
    return w.view.mapFromScene(item.mapToScene(QPointF(b.center().x(), b.top() + item.header_h + 4 + h * (row + 0.5))))


timer = QTimer()
timer.timeout.connect(close_messages)
timer.start(200)
w = MW.MainWindow()
w.resize(1500, 900)
w.show()
settle(400)
books = sorted(glob.glob(os.path.join(sys.argv[1], "[0-9]*.xlsx")))

def one(i, path):
    global w
    t = time.time()
    w = w.open_path(path) or w
    w.doc.wait_for_results(60)
    settle()
    net, name = w.doc.net, os.path.basename(path)[:2]
    took = time.time() - t
    if i < 1 or i % 6 == 0:
        picture(f"{name} opened")
    known = [n for n in net.nodes.values() if n.kind == CHANCE and w.doc.standing(n.id) != "unknown"]
    # a double-click on a state sets it, and a second one takes it back
    n = next((x for x in known if x.id in w.scene.ctx.items), None)
    if n is not None:
        w.view.centerOn(w.scene.ctx.items[n.id])
        settle()
        for want in (True, False):
            at = (Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot(n.id, 0))
            QTest.mouseDClick(w.view.viewport(), *at)
            QTest.mouseRelease(w.view.viewport(), *at)      # (the double-click above leaves the button down)
            w.doc.wait_for_results(30)
            settle(90)
            if want and i % 6 == 0:
                picture(f"{name} set by double-click, moving")
            settle(900)
            if (n.id in w.doc.net.evidence) != want:
                problems.append(f"{name}: double-click on {n.name} left it {'not set' if want else 'set'}")
            if want and i % 6 == 0:
                picture(f"{name} set by double-click")
    # the values an equation asks for
    calc = next((x for x in net.nodes.values() if x.parents and x.def_type == "expression"), None)
    if calc is not None:
        for p in calc.parents:
            q = net.nodes[p]
            if q.measured():
                lo, hi = q.studied()
                w.doc.set_value(p, round((lo + hi) / 2, 1))
            else:
                w.doc.set_evidence(p, "hard", q.states[0].name)
        w.doc.wait_for_results(30)
        w.go_to_node(calc.id)
        settle()
        m = w.doc.marginal(calc.id)
        print("  answer", name, None if m is None else round(float(m[0]), 6))
        if m is None or m[0] != m[0]:
            problems.append(f"{name}: no answer for {calc.name} with every value entered")
        picture(f"{name} calculator")
        w.doc.clear_all_evidence()
    arcs = sorted(net.arcs, key=lambda k: -len(net.arcs[k].sources))
    if arcs and net.arcs[arcs[0]].sources:
        t = time.time()
        w.go_to_arc(arcs[0])
        w.inspector.show_tab("Sources")
        settle(1)
        slow = time.time() - t
        if i % 6 == 0:
            picture(f"{name} studies")
            w.inspector.show_tab("Figures")
            settle(700)
            picture(f"{name} figures")
        print(f"{name}: {len(net.nodes)} nodes, opened in {took:.2f} s, busiest arrow ({len(net.arcs[arcs[0]].sources)} studies) in {slow:.2f} s")
    if i == 0:
        w.show_panel(w.gaps)
        picture("gaps")
        for key in ("night", "orchid", "classic", "lagoon"):
            w.set_look("look_theme", key)
            picture(f"theme {key}")
        from dwm.io import native
        native.save(net, os.path.join(out, "saved.dwm"))
        again = native.load(os.path.join(out, "saved.dwm"))
        if [n.to_dict() for n in again.nodes.values()] != [n.to_dict() for n in net.nodes.values()]:
            problems.append("a saved network came back different")
    sys.stdout.flush()

for i, path in enumerate(books):
    try:
        one(i, path)
    except Exception:       # noqa: BLE001
        crash(*sys.exc_info())
print("problems:", len(problems))
for p in problems:
    print(" -", p)
sys.stdout.flush()
os._exit(1 if problems else 0)
