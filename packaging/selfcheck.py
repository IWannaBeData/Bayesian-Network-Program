"""Checks that this copy of OSBayN (Open Source Bayesian Network) works on this computer, and prints what it finds.

From the program folder:

    runtime\\python.exe app\\selfcheck.py
    runtime\\python.exe app\\selfcheck.py --shot C:\\somewhere\\window.png      (also saves a picture of the window)
    runtime\\python.exe app\\selfcheck.py --no-window                          (skips the part that opens a window)

Nothing is changed by it: the window it opens shows an example network and closes again after a moment, and the
trial shortcut it writes goes to the temporary folder and is removed again.
"""
import os
import sys
import tempfile
import time
import traceback

FAILED = []


def check(name):
    def wrap(fn):
        t = time.perf_counter()
        try:
            note = fn()
            print(f"ok      {name}" + (f"  ({note})" if note else "") + f"  [{time.perf_counter() - t:.2f} s]")
        except Exception:       # noqa: BLE001
            FAILED.append(name)
            print(f"FAILED  {name}")
            print("        " + traceback.format_exc().strip().replace("\n", "\n        "))
        sys.stdout.flush()
        return fn
    return wrap


def main(argv):
    shot = None
    if "--shot" in argv:
        shot = argv[argv.index("--shot") + 1]
    window = "--no-window" not in argv
    here = os.path.dirname(os.path.abspath(__file__))
    home = os.path.dirname(here)
    print("OSBayN (Open Source Bayesian Network) self-check")
    print("  program folder:", home)
    print("  Python:", sys.version.split()[0], "at", sys.executable)
    print("  system:", sys.platform, getattr(sys, "getwindowsversion", lambda: "")())

    @check("Python comes from the program folder")
    def _():
        outside = [p for p in sys.path if p and os.path.isabs(p)
                   and not os.path.normcase(os.path.abspath(p)).startswith(os.path.normcase(home))]
        if outside:
            return "note: also on the module path: " + "; ".join(outside)
        return ""

    @check("NumPy")
    def _():
        import numpy as np
        a = np.arange(16.0).reshape(4, 4) + np.eye(4)
        assert abs(float(np.linalg.det(a @ np.linalg.inv(a))) - 1.0) < 1e-9
        return "version " + np.__version__

    @check("Qt (PySide6)")
    def _():
        import PySide6
        from PySide6 import QtCore, QtGui, QtSvg, QtWidgets, QtPrintSupport       # noqa: F401
        return f"PySide6 {PySide6.__version__}, Qt {QtCore.qVersion()}"

    @check("The engine gives the textbook answers")
    def _():
        import dwm
        from dwm import examples
        net = examples.asia()
        want = {"tuberculosis": 0.0104, "lung_cancer": 0.055, "bronchitis": 0.45, "tb_or_cancer": 0.064828,
                "xray": 0.11029004, "dyspnea": 0.4359706}
        res = net.engine().infer({})
        for k, v in want.items():
            assert abs(float(res[k][0]) - v) < 1e-9, (k, float(res[k][0]), v)
        back = net.query("smoker", {"dyspnea": "yes"})["yes"]
        assert abs(back - 0.6339968796061018) < 1e-9, back
        do = net.query("smoker", do={"bronchitis": "yes"})["yes"]
        assert abs(do - 0.5) < 1e-12, do
        return f"dwm {dwm.__version__}, {res.method}"

    @check("A node with forty causes is calculated exactly")
    def _():
        import math
        from dwm.core.model import Network
        net, k, ratio = Network("self-check"), 40, 1.2
        causes = [net.add_node(f"c{i}", cpt=[0.5, 0.5]).id for i in range(k)]
        y = net.add_node("y", parents=causes[:1])
        net.set_def_type("y", "effects")
        for c in causes[1:]:
            net.add_arc(c, "y")
        y.effects = {"scale": "odds", "baseline": [0.01, 0.99], "ref": {}, "factors": {c: {"yes": {"v": [ratio]}} for c in causes}}
        net.touch_params(y)
        res = net.engine().infer({})
        odds = [ratio ** i / 99 for i in range(k + 1)]          # so many of them are there: a coin tossed forty times
        want = sum(math.comb(k, i) / 2 ** k * o / (1 + o) for i, o in enumerate(odds))
        assert res.method == "exact" and abs(float(res["y"][0]) - want) < 1e-12, (res.method, float(res["y"][0]), want)
        return f"{want:.6%}"

    @check("Saving and reopening: own format, Excel workbook, GeNIe and Hugin")
    def _():
        import numpy as np
        from dwm import examples, io as IO
        net = examples.sample_web()
        ref = net.engine().infer({}).marginals
        with tempfile.TemporaryDirectory() as d:
            for ext in (".dwm", ".xlsx", ".xdsl", ".net"):
                p = os.path.join(d, "self check web" + ext)
                IO.save(net, p)
                got = IO.load(p).engine().infer({}).marginals
                worst = max(float(np.abs(np.array(got[k]) - np.array(ref[k])).max()) for k in ref)
                assert worst < 1e-9, (ext, worst)
        return f"{len(net.nodes)} nodes"

    @check("Parts that talk to Windows directly")
    def _():
        from dwm import app as A
        from dwm.core.engine import system_memory_bytes
        gb = system_memory_bytes() / 1024 ** 3
        assert gb > 0.5, gb
        assert A._pid_alive(os.getpid()) and A._pid_alive(os.getppid()), "did not recognize a running process"
        assert not A._pid_alive(0x3FFFFFFC), "took a process id that cannot exist for a running program"
        return f"{gb:.0f} GB of memory seen"

    if sys.platform == "win32":
        @check("A shortcut to this copy can be written and read back")
        def _():
            from dwm import winshell
            exe, args, cwd, icon = winshell.start_command(home)
            d = tempfile.mkdtemp(prefix="dwm-check-")
            path = winshell.make_shortcut(os.path.join(d, "check.lnk"), exe, args, cwd, icon, "self-check", winshell.APP_ID)
            got = winshell.read_shortcut(path)
            size = os.path.getsize(path)
            os.remove(path)
            os.rmdir(d)
            assert os.path.normcase(got["target"]) == os.path.normcase(exe), got
            assert got["arguments"] == args, got
            desk = winshell.desktop_folder()
            assert os.path.isdir(desk), desk
            have = os.path.exists(os.path.join(home, winshell.LINK_NAME))
            return f"{size} bytes, desktop is {desk}, shortcut in the program folder: {'yes' if have else 'not yet'}"

    if window:
        @check("The window opens and draws")
        def _():
            from PySide6.QtCore import QTimer
            from PySide6.QtGui import QFontInfo
            from PySide6.QtWidgets import QApplication
            from dwm import examples
            from dwm.gui import theme
            app = QApplication.instance() or QApplication(sys.argv[:1])
            theme.apply(app)
            from dwm.gui.mainwindow import MainWindow
            errors = []
            old = sys.excepthook
            sys.excepthook = lambda k, v, tb: errors.append("".join(traceback.format_exception(k, v, tb)))
            w = MainWindow(examples.sample_web())
            w.resize(1480, 920)
            w.show()

            def pump(seconds):
                end = time.perf_counter() + seconds
                while time.perf_counter() < end:
                    app.processEvents()
                    time.sleep(0.01)

            pump(1.5)
            first = next(iter(w.doc.net.nodes))
            node = w.doc.net.nodes[first]
            state = node.states[0]
            w.doc.set_evidence(first, "hard", getattr(state, "name", state))
            pump(0.8)
            img = w.grab().toImage()
            colors = {img.pixel(x, y) for x in range(0, img.width(), 7) for y in range(0, img.height(), 7)}
            pin = ""
            if sys.platform == "win32":
                from dwm import winshell
                pin = ", taskbar relaunch set" if winshell.set_relaunch(int(w.winId()), home) else ", taskbar relaunch NOT set"
            if shot:
                os.makedirs(os.path.dirname(os.path.abspath(shot)), exist_ok=True)
                img.save(shot)
            scr = app.primaryScreen()
            info = (f"screen {scr.size().width()}x{scr.size().height()} at scale {scr.devicePixelRatio():g}, "
                    f"platform {app.platformName()}, "
                    f"font {QFontInfo(app.font()).family()} {QFontInfo(app.font()).pointSizeF():g} pt, "
                    f"window {w.width()}x{w.height()}, picture {img.width()}x{img.height()} with {len(colors)} colors")
            w.doc.dirty = False
            w.close()
            pump(0.3)
            QTimer.singleShot(0, app.quit)
            app.exec()
            sys.excepthook = old
            assert not errors, errors[0]
            assert w.doc.results is not None and not w.doc.results.error, "no results after a finding"
            assert len(colors) > 40, "the window picture is nearly blank"
            return info + pin + (f", saved to {shot}" if shot else "")

        @check("The Playground opens and draws")
        def _():
            from PySide6.QtWidgets import QApplication
            from dwm.core.logic import BOX_H
            from dwm.gui.mainwindow import MainWindow
            app, errors, old = QApplication.instance(), [], sys.excepthook
            sys.excepthook = lambda k, v, tb: errors.append("".join(traceback.format_exception(k, v, tb)))
            w = MainWindow()
            w.resize(1480, 920)
            w.show()
            w.a_play.trigger()
            v = w.playground
            v.field.do(v.page.write, "Rain, Roadworks, Rush hour > Late delivery > Complaint")
            v.tidy()
            end = time.perf_counter() + 1.0
            while time.perf_counter() < end:
                app.processEvents()
                time.sleep(0.01)
            f, s = v.field, v.field.scene()
            img = f.grab().toImage()
            r = img.devicePixelRatio()
            seen = {}
            for i in v.page.live().tolist():                    # the frame of every box is where it should be, on an empty page
                at = f.screen(float(s.x[i]), float(s.y[i]) + BOX_H / 2)
                x, y = round(at.x() * r), round(at.y() * r)
                seen[v.page.names[i]] = any(img.pixel(x + d, y) != img.pixel(3, 3) for d in range(-2, 3))
            if shot:
                name, ext = os.path.splitext(shot)
                w.grab().save(f"{name}-playground{ext}")
            w.doc.dirty = False
            w.doc.play_kept()
            w.close()
            app.processEvents()
            sys.excepthook = old
            assert not errors, errors[0]
            assert len(seen) == 5 and all(seen.values()), f"boxes that are not there: {[k for k, there in seen.items() if not there]}"
            return f"{len(seen)} boxes, {len(v.page.links())} arrows"

    print()
    if FAILED:
        print(f"SELF-CHECK FAILED: {len(FAILED)} problem(s): " + "; ".join(FAILED))
        return 1
    print("SELF-CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
