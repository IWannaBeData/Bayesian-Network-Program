"""Quitting the program, started the way the shortcut starts it, ends the process cleanly.

Found by the sweep (tests/test_sweep.py): with nodes on the clipboard, Qt deleted the clipboard's contents after Python
had shut down, and the process crashed on its way out. Each case runs in its own process, because a crash at exit is
only visible from outside.
"""
import os
import subprocess
import sys
import textwrap

import pytest

pytest.importorskip("PySide6.QtWidgets")

SCRIPT = textwrap.dedent("""
    import os, sys, tempfile
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["APPDATA"] = tempfile.mkdtemp()
    sys.path.insert(0, {root!r})
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication(["osbayn"])
    from dwm import app as A, examples
    from dwm.gui import mainwindow as MW

    def go():
        w = MW.WINDOWS[0]
        w.doc.load(examples.late_delivery())
        for _ in range(10):
            QApplication.processEvents()
        if {copy!r}:
            next(iter(w.scene.ctx.items.values())).setSelected(True)
            w.copy()
            assert QApplication.clipboard().mimeData().hasFormat(MW.CLIP_MIME)
        for x in list(MW.WINDOWS):
            x.doc.dirty = False
        QApplication.quit()

    QTimer.singleShot(300, go)
    rc = A.main(["osbayn", "--no-welcome"])
    print("clipboard after quitting:", QApplication.clipboard().text())
    sys.exit(rc)
""")


@pytest.mark.parametrize("copy", [False, True], ids=["plain", "with nodes on the clipboard"])
def test_quitting_ends_the_process_cleanly(tmp_path, copy):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    script = tmp_path / "quit.py"
    script.write_text(SCRIPT.format(root=root, copy=copy), encoding="utf-8")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([sys.executable, "-I", str(script)], capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 0, f"exit code {r.returncode}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}"
    if copy:
        assert "Heavy traffic" in r.stdout          # the copied names stay on the clipboard for other programs
