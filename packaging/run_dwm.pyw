"""Starts Open Source Bayesian Network.

The "Open Source Bayesian Network" shortcut and "Start Open Source Bayesian Network.bat" both run this file with the Python
in the runtime folder. You can also start it by hand, from the program folder:

    runtime\\pythonw.exe -E -s app\\run_dwm.pyw
    runtime\\pythonw.exe -E -s app\\run_dwm.pyw "my web.dwm"

(-E and -s keep any other Python installed on the PC from interfering.)
"""
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)          # the dwm package sits next to this file


def _data_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    d = os.path.join(base, "OpenSourceBayesianNetwork")
    os.makedirs(d, exist_ok=True)
    return d


def _report(text: str) -> None:
    """A failure before any window exists would otherwise be invisible (pythonw has no console)."""
    path = ""
    try:
        path = os.path.join(_data_dir(), "startup-error.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        path = ""
    if sys.platform == "win32":
        try:
            import ctypes
            msg = "Open Source Bayesian Network could not start.\n\n" + text.strip()[-1400:]
            if path:
                msg += "\n\nThe full message was saved to:\n" + path
            ctypes.windll.user32.MessageBoxW(None, msg, "Open Source Bayesian Network", 0x10)
        except Exception:       # noqa: BLE001
            pass
    elif sys.__stderr__:
        sys.__stderr__.write(text)


# pythonw.exe has no console: give code that prints somewhere harmless to write
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    try:
        sys.stderr = open(os.path.join(_data_dir(), "log.txt"), "a", encoding="utf-8", buffering=1)
    except OSError:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

def _splash():
    """A small "starting" card, on screen before the heavy parts load.

    The first start after the folder is copied to a PC can take ten seconds or more while Windows checks the
    program's files. Without this, nothing would be visible during that time."""
    try:
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p("DiagnosticWebModeler.App"))   # kept from the first name, so taskbar pins keep working
        from PySide6.QtCore import QRect, QRectF, Qt
        from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
        from PySide6.QtWidgets import QApplication, QSplashScreen
        app = QApplication.instance() or QApplication(sys.argv)
        screen = app.primaryScreen()
        scale = screen.devicePixelRatio() if screen else 1.0
        w, h = 430, 132
        pm = QPixmap(int(w * scale), int(h * scale))
        pm.setDevicePixelRatio(scale)
        pm.fill(QColor("#FFFFFF"))
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setPen(QPen(QColor("#C9D0DC"), 1))
        p.drawRect(QRectF(0.5, 0.5, w - 1, h - 1))
        icon = QIcon(os.path.join(HERE, "dwm.ico")).pixmap(56, 56)
        if icon.isNull():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#2B66D9"))
            p.drawRoundedRect(QRectF(30, 38, 56, 56), 12, 12)
        else:
            p.drawPixmap(QRect(30, 38, 56, 56), icon)
        f = QFont(app.font())
        f.setPointSizeF(15)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor("#1B2330"))
        p.drawText(QRect(106, 34, w - 120, 36), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "Open Source Bayesian Network")
        f = QFont(app.font())
        f.setPointSizeF(10)
        p.setFont(f)
        p.setPen(QColor("#5B6676"))
        p.drawText(QRect(106, 70, w - 120, 26), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "Starting…")
        p.end()
        splash = QSplashScreen(pm)
        splash.show()
        app.processEvents()
        return splash
    except Exception:       # noqa: BLE001      the card is a courtesy; never let it stop the program
        return None


try:
    _card = None if "--no-splash" in sys.argv else _splash()
    from dwm.app import main
    code = main(splash=_card)
except SystemExit:
    raise
except BaseException:       # noqa: BLE001
    _report(traceback.format_exc())
    code = 1
sys.exit(code)
