"""Starting the application: one process, any number of network windows."""
from __future__ import annotations

import os
import sys
import time
import traceback


def _log_path() -> str:
    from .gui.document import app_data_dir
    return os.path.join(app_data_dir(), "log.txt")


def _install_error_reporting():
    """A mistake in one command should not close the program. Show it, log it, carry on."""
    from PySide6.QtWidgets import QApplication, QMessageBox

    state = {"showing": False, "last": 0.0}

    def hook(kind, value, tb):
        text = "".join(traceback.format_exception(kind, value, tb))
        try:
            with open(_log_path(), "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + text + "\n")
        except OSError:
            pass
        sys.__stderr__ and sys.__stderr__.write(text)
        if QApplication.instance() is None or state["showing"] or time.time() - state["last"] < 1.0:
            return
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        state["showing"] = True
        try:
            box = QMessageBox(QApplication.activeWindow())
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Something went wrong")
            box.setText("That command ran into a problem and was stopped. Your network is unchanged; you can carry on working.")
            box.setInformativeText(f"{kind.__name__}: {value}\n\nThe details were written to:\n{_log_path()}")
            box.setDetailedText(text)
            box.exec()
        finally:
            state["showing"] = False
            state["last"] = time.time()

    sys.excepthook = hook


def _pid_alive(pid: int) -> bool:
    """Is another copy of the program with this process id still running?"""
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        try:
            import ctypes
            k = ctypes.windll.kernel32
            k.OpenProcess.restype = ctypes.c_void_p      # a handle is pointer-sized
            h = k.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            h = ctypes.c_void_p(h)
            code = ctypes.c_ulong()
            ok = k.GetExitCodeProcess(h, ctypes.byref(code))
            k.CloseHandle(h)
            return bool(ok) and code.value == 259        # STILL_ACTIVE
        except Exception:       # noqa: BLE001
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _autosave_pid(name: str) -> int:
    try:
        return int(name[1:name.index("-")]) if name.startswith("p") else -1
    except ValueError:
        return -1


def _recover_autosaves(first):
    """Offer the work from a session that did not close normally."""
    from .gui.document import app_data_dir
    from PySide6.QtWidgets import QMessageBox
    from . import io as IO
    d = os.path.join(app_data_dir(), "autosave")
    if not os.path.isdir(d):
        return first, False
    # files written by a copy of the program that is still running are its business, not ours
    found = sorted(p for p in os.listdir(d) if p.endswith(".dwm") and not _pid_alive(_autosave_pid(p)))
    if not found:
        return first, False
    n = len(found)
    what = "a network" if n == 1 else f"{n} networks"
    box = QMessageBox(first)
    box.setWindowTitle("Recover unsaved work?")
    box.setText(f"The program did not close normally last time and left {what} with unsaved changes.")
    box.setInformativeText("Recover opens the unsaved version so you can look at it and save it where you like. "
                           "Discard throws the unsaved changes away.")
    yes = box.addButton("Recover", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
    box.setDefaultButton(yes)
    box.exec()
    keep = box.clickedButton() is yes
    opened = False
    for name in found:
        p = os.path.join(d, name)
        note = p + ".txt"
        if keep:
            try:
                net = IO.load(p)
                original = ""
                if os.path.exists(note):
                    with open(note, encoding="utf-8") as f:
                        original = f.read().strip()
                w = first.open_network(net)
                w.doc.path = None
                w.doc.dirty = True
                w._title()
                if original:
                    w.say(f"Recovered the unsaved version of {os.path.basename(original)}. Use Save As to keep it.")
                else:
                    w.say("Recovered an unsaved network. Use Save As to keep it.")
                opened = True
            except Exception:       # noqa: BLE001
                traceback.print_exc()
        for q in (p, note):
            try:
                os.remove(q)
            except OSError:
                pass
    return first, opened


def can_associate() -> bool:
    """True for the packaged Windows program (a folder with its own Python), where shortcuts make sense."""
    from . import winshell
    return winshell.WINDOWS and bool(winshell.program_home())


def associate_dwm() -> str:
    """Make double-clicking a .dwm file open it in this program (for the current Windows user only)."""
    from . import winshell
    return winshell.associate_dwm()


def desktop_shortcut() -> str:
    """Put a shortcut to this copy of the program on the desktop."""
    from . import winshell
    return winshell.desktop_shortcut()


def start_menu_shortcut() -> str:
    """Add this copy of the program to the Start menu of the current Windows user."""
    from . import winshell
    return winshell.start_menu_shortcut()


def _keep_folder_shortcut() -> None:
    """The program folder carries a ready-made shortcut with the program's icon. Refresh it when the folder
    has been moved or copied, so it always starts the copy it sits in."""
    try:
        from . import winshell
        winshell.rename_old_shortcuts()
        winshell.folder_shortcut()
    except Exception:       # noqa: BLE001
        traceback.print_exc()


def main(argv=None, splash=None) -> int:
    """Start the window. `splash` is the "starting" card the start script may already be showing."""
    argv = list(sys.argv if argv is None else argv)
    from . import winshell
    winshell.set_app_id()
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from . import APP_NAME, __version__
    from .gui import theme
    from .gui.mainwindow import WINDOWS, MainWindow

    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("OpenSourceBayesianNetwork")
    from .gui.document import settings as _settings
    st = _settings()
    if not st.contains("look_theme"):       # themes are new: start from the theme's own accent and canvas
        for key in ("look_accent", "look_canvas"):
            st.remove(key)
        st.setValue("look_theme", theme.DEFAULT_THEME)
    theme.set_look(st.value("look_accent", ""), st.value("look_canvas", "default"), st.value("look_theme"))
    theme.apply(app)
    app.setWindowIcon(theme.app_icon())
    _install_error_reporting()

    files = [a for a in argv[1:] if not a.startswith("-") and os.path.exists(a)]
    first = MainWindow()
    if first not in WINDOWS:
        WINDOWS.append(first)
    if first.has_saved_layout():
        first.show()
    else:
        first.showMaximized()       # first run: use the whole screen
    if splash is not None:
        try:
            splash.finish(first)
        except Exception:       # noqa: BLE001
            pass

    def start():
        opened = False
        for p in files:
            if first.open_path(p):
                opened = True
        _w, recovered = _recover_autosaves(first)
        if not opened and not recovered and "--no-welcome" not in argv:
            first.show_welcome()

    QTimer.singleShot(0, start)
    if can_associate():
        QTimer.singleShot(2500, _keep_folder_shortcut)
    from .gui.mainwindow import release_clipboard
    app.aboutToQuit.connect(release_clipboard)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
