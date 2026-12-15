"""Windows shell helpers: shortcuts (.lnk), where the desktop is, and what the taskbar should relaunch.

Everything here talks to Windows directly through ctypes. No helper program is started and nothing is installed,
which matters on PCs where Smart App Control or similar blocks unsigned starters and scripts.

The program is started by the signed pythonw.exe in the runtime folder:

    runtime\\pythonw.exe -E -s app\\run_dwm.pyw [file.dwm]

A shortcut made here carries exactly that command, the program's icon, and the same application id the running
window uses, so pinning the window to the taskbar brings the program back, not a bare Python.

From a command prompt, in the app folder of the program:

    ..\\runtime\\python.exe -m dwm.winshell folder desktop startmenu
"""
from __future__ import annotations

import ctypes
import os
import sys

from . import APP_NAME, OLD_APP_NAME, OLD_APP_NAMES

# The taskbar identity and the file type keep the program's first name, so pinned buttons and .dwm double-clicks
# set up under that name keep working. Neither is shown anywhere.
APP_ID = "DiagnosticWebModeler.App"
PROG_ID = "DiagnosticWebModeler.Network"
LINK_NAME = APP_NAME + ".lnk"
OLD_LINK_NAME = OLD_APP_NAME + ".lnk"
OLD_LINK_NAMES = tuple(n + ".lnk" for n in OLD_APP_NAMES)
WINDOWS = sys.platform == "win32"


# ------------------------------------------------------------------ where the program lives

def program_home() -> str:
    """The program folder (the one holding runtime\\ and app\\), or "" when running from plain source."""
    here = os.path.dirname(os.path.abspath(__file__))                    # ...\app\dwm
    home = os.path.dirname(os.path.dirname(here))
    if os.path.isfile(os.path.join(home, "runtime", "pythonw.exe")) and os.path.isfile(os.path.join(home, "app", "run_dwm.pyw")):
        return home
    return ""


def start_command(home: str | None = None) -> tuple[str, str, str, str]:
    """(program to run, its arguments, folder to start in, icon file) for starting the window."""
    home = home or program_home()
    if not home:
        raise OSError("This copy runs from source, so there is no program folder to point a shortcut at.")
    script = os.path.join(home, "app", "run_dwm.pyw")
    return os.path.join(home, "runtime", "pythonw.exe"), f'-E -s "{script}"', home, os.path.join(home, "app", "dwm.ico")


def command_line(home: str | None = None) -> str:
    exe, args, _cwd, _icon = start_command(home)
    return f'"{exe}" {args}'


# ------------------------------------------------------------------ COM plumbing

class _GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_uint32), ("d2", ctypes.c_uint16), ("d3", ctypes.c_uint16), ("d4", ctypes.c_ubyte * 8)]


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", ctypes.c_uint32)]


class _PROPVARIANT(ctypes.Structure):
    # the 24-byte layout of 64-bit Windows; only the string case (VT_LPWSTR) is used here
    _fields_ = [("vt", ctypes.c_uint16), ("r1", ctypes.c_uint16), ("r2", ctypes.c_uint16), ("r3", ctypes.c_uint16),
                ("value", ctypes.c_void_p), ("pad", ctypes.c_void_p)]


_VT_LPWSTR = 31
_S_CLSID_ShellLink = "{00021401-0000-0000-C000-000000000046}"
_S_IID_IShellLinkW = "{000214F9-0000-0000-C000-000000000046}"
_S_IID_IPersistFile = "{0000010B-0000-0000-C000-000000000046}"
_S_IID_IPropertyStore = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
_S_FMTID_AppUserModel = "{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"
_PID_RELAUNCH_COMMAND, _PID_RELAUNCH_ICON, _PID_RELAUNCH_NAME, _PID_ID = 2, 3, 4, 5


def _check(hr: int, what: str) -> None:
    if hr < 0:
        raise OSError(f"{what} failed (Windows error 0x{hr & 0xFFFFFFFF:08X})")


def _guid(text: str) -> _GUID:
    g = _GUID()
    _check(_ole32().CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g)), "Reading an identifier")
    return g


_libs: dict = {}


def _ole32():
    if "ole32" not in _libs:
        o = ctypes.WinDLL("ole32")
        o.CLSIDFromString.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(_GUID)]
        o.CLSIDFromString.restype = ctypes.c_long
        o.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        o.CoInitializeEx.restype = ctypes.c_long
        o.CoCreateInstance.argtypes = [ctypes.POINTER(_GUID), ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_GUID),
                                       ctypes.POINTER(ctypes.c_void_p)]
        o.CoCreateInstance.restype = ctypes.c_long
        _libs["ole32"] = o
    return _libs["ole32"]


def _shell32():
    if "shell32" not in _libs:
        s = ctypes.WinDLL("shell32")
        s.SHGetFolderPathW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p]
        s.SHGetFolderPathW.restype = ctypes.c_long
        s.SHGetPropertyStoreForWindow.argtypes = [ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
        s.SHGetPropertyStoreForWindow.restype = ctypes.c_long
        _libs["shell32"] = s
    return _libs["shell32"]


def _method(obj: ctypes.c_void_p, index: int, *argtypes):
    """Method number `index` of a COM object, as a Python callable that returns the HRESULT."""
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)
    fn = proto(vtable[index])
    return lambda *args: fn(obj, *args)


def _release(obj) -> None:
    if obj:
        _method(obj, 2)()


def _query(obj, iid_text: str, what: str) -> ctypes.c_void_p:
    out = ctypes.c_void_p()
    iid = _guid(iid_text)
    _check(_method(obj, 0, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))(ctypes.byref(iid), ctypes.byref(out)), what)
    return out


def _new_link() -> ctypes.c_void_p:
    o = _ole32()
    o.CoInitializeEx(None, 2)            # apartment threaded; "already initialized" answers are fine
    link = ctypes.c_void_p()
    clsid, iid = _guid(_S_CLSID_ShellLink), _guid(_S_IID_IShellLinkW)
    _check(o.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(link)), "Creating a shortcut object")
    return link


def _set_string(store, pid: int, text: str) -> None:
    key = _PROPERTYKEY(_guid(_S_FMTID_AppUserModel), pid)
    buf = ctypes.create_unicode_buffer(text)
    var = _PROPVARIANT(_VT_LPWSTR, 0, 0, 0, ctypes.cast(buf, ctypes.c_void_p).value, None)
    _check(_method(store, 6, ctypes.POINTER(_PROPERTYKEY), ctypes.POINTER(_PROPVARIANT))(ctypes.byref(key), ctypes.byref(var)),
           "Setting a shortcut property")


# ------------------------------------------------------------------ shortcuts

def make_shortcut(path: str, target: str, arguments: str = "", start_in: str = "", icon: str = "", description: str = "",
                  app_id: str = "") -> str:
    """Write a Windows shortcut file. Replaces an existing one of the same name."""
    if not WINDOWS:
        raise OSError("Shortcuts are a Windows feature.")
    link = _new_link()
    try:
        _check(_method(link, 20, ctypes.c_wchar_p)(target), "Setting the shortcut target")                    # SetPath
        _check(_method(link, 11, ctypes.c_wchar_p)(arguments), "Setting the shortcut arguments")              # SetArguments
        if start_in:
            _check(_method(link, 9, ctypes.c_wchar_p)(start_in), "Setting the start folder")                  # SetWorkingDirectory
        if icon and os.path.exists(icon):
            _check(_method(link, 17, ctypes.c_wchar_p, ctypes.c_int)(icon, 0), "Setting the icon")           # SetIconLocation
        if description:
            _check(_method(link, 7, ctypes.c_wchar_p)(description), "Setting the description")                # SetDescription
        if app_id:
            try:                                      # lets the taskbar tie the running window to this shortcut
                store = _query(link, _S_IID_IPropertyStore, "Opening the shortcut properties")
                try:
                    _set_string(store, _PID_ID, app_id)
                    _check(_method(store, 7)(), "Saving the shortcut properties")                             # Commit
                finally:
                    _release(store)
            except OSError:
                pass                                  # the shortcut still works without it
        pf = _query(link, _S_IID_IPersistFile, "Preparing to save the shortcut")
        try:
            _check(_method(pf, 6, ctypes.c_wchar_p, ctypes.c_int)(path, 1), f"Saving {os.path.basename(path)}")   # Save
        finally:
            _release(pf)
    finally:
        _release(link)
    return path


def read_shortcut(path: str) -> dict:
    """What a shortcut file points at: {"target", "arguments", "start_in"}."""
    if not WINDOWS:
        raise OSError("Shortcuts are a Windows feature.")
    link = _new_link()
    try:
        pf = _query(link, _S_IID_IPersistFile, "Preparing to read the shortcut")
        try:
            _check(_method(pf, 5, ctypes.c_wchar_p, ctypes.c_uint32)(path, 0), f"Reading {os.path.basename(path)}")  # Load
        finally:
            _release(pf)
        buf = ctypes.create_unicode_buffer(1024)
        out = {}
        _check(_method(link, 3, ctypes.c_wchar_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32)(buf, 1024, None, 4),
               "Reading the shortcut target")                                                               # GetPath, raw
        out["target"] = buf.value
        _check(_method(link, 10, ctypes.c_wchar_p, ctypes.c_int)(buf, 1024), "Reading the shortcut arguments")
        out["arguments"] = buf.value
        _check(_method(link, 8, ctypes.c_wchar_p, ctypes.c_int)(buf, 1024), "Reading the start folder")
        out["start_in"] = buf.value
        return out
    finally:
        _release(link)


def _special_folder(csidl: int) -> str:
    buf = ctypes.create_unicode_buffer(600)
    _check(_shell32().SHGetFolderPathW(None, csidl, None, 0, buf), "Finding a Windows folder")
    return buf.value


def desktop_folder() -> str:
    return _special_folder(0x0010)          # the user's desktop, also when OneDrive has moved it


def start_menu_folder() -> str:
    return _special_folder(0x0002)          # Start menu > Programs, for this user


def program_shortcut(folder: str, home: str | None = None) -> str:
    """Put a shortcut named after the program in `folder`, pointing at this copy of the program."""
    exe, args, cwd, icon = start_command(home)
    return make_shortcut(os.path.join(folder, LINK_NAME), exe, args, cwd, icon, APP_NAME, APP_ID)


def folder_shortcut(home: str | None = None, force: bool = False) -> str:
    """Keep a ready-made shortcut inside the program folder. It is rewritten when the folder has been moved or
    copied, so it always starts the copy it sits in. Returns its path, or "" when nothing had to be done."""
    home = home or program_home()
    if not (WINDOWS and home):
        return ""
    path = os.path.join(home, LINK_NAME)
    exe, args, _cwd, _icon = start_command(home)
    if not force and os.path.exists(path):
        try:
            now = read_shortcut(path)
            if os.path.normcase(now["target"]) == os.path.normcase(exe) and now["arguments"] == args:
                return ""
        except OSError:
            pass
    return program_shortcut(home, home)


def rename_old_shortcuts(home: str | None = None, folders=None) -> list:
    """Shortcuts made under the program’s earlier names, in the program folder, on the desktop and in the Start menu,
    get the new name when they start this copy. Nothing is deleted: each is renamed and rewritten. Returns the
    new paths."""
    home = home or program_home()
    if not (WINDOWS and home):
        return []
    if folders is None:
        folders = [home]
        for f in (desktop_folder, start_menu_folder):
            try:
                folders.append(f())
            except Exception:       # noqa: BLE001
                pass
    exe, args, _cwd, _icon = start_command(home)
    done = []
    for folder in folders:
        new = os.path.join(folder, LINK_NAME)
        for old_name in OLD_LINK_NAMES:
            old = os.path.join(folder, old_name)
            if not os.path.exists(old) or os.path.exists(new):
                continue
            try:
                now = read_shortcut(old)
                if os.path.normcase(now["target"]) != os.path.normcase(exe) or now["arguments"] != args:
                    continue        # it starts some other copy: leave it alone
                os.replace(old, new)
                program_shortcut(folder, home)
                done.append(new)
            except Exception:       # noqa: BLE001
                continue
    return done


def desktop_shortcut() -> str:
    return program_shortcut(desktop_folder())


def start_menu_shortcut() -> str:
    return program_shortcut(start_menu_folder())


# ------------------------------------------------------------------ taskbar

def set_app_id() -> None:
    """Give this process its own taskbar identity, so its windows are not grouped under "Python"."""
    if WINDOWS:
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(APP_ID))
        except Exception:       # noqa: BLE001
            pass


def set_relaunch(hwnd: int, home: str | None = None) -> bool:
    """Tell the taskbar how to start the program again from this window (used by "Pin to taskbar").
    Without it a pinned button would start pythonw.exe with nothing to run."""
    home = home or program_home()
    if not (WINDOWS and home and hwnd):
        return False
    try:
        exe, _args, _cwd, icon = start_command(home)
        store = ctypes.c_void_p()
        iid = _guid(_S_IID_IPropertyStore)
        _check(_shell32().SHGetPropertyStoreForWindow(ctypes.c_void_p(int(hwnd)), ctypes.byref(iid), ctypes.byref(store)),
               "Opening the window properties")
        try:
            _set_string(store, _PID_ID, APP_ID)
            _set_string(store, _PID_RELAUNCH_COMMAND, command_line(home))
            _set_string(store, _PID_RELAUNCH_NAME, APP_NAME)
            if os.path.exists(icon):
                _set_string(store, _PID_RELAUNCH_ICON, icon + ",0")
            _check(_method(store, 7)(), "Saving the window properties")
        finally:
            _release(store)
        return True
    except Exception:           # noqa: BLE001
        return False


# ------------------------------------------------------------------ .dwm files

def associate_dwm(home: str | None = None) -> str:
    """Make double-clicking a .dwm file open it in this program (for the current Windows user only).
    Nothing outside HKEY_CURRENT_USER\\Software\\Classes is written. Returns the command that was registered."""
    import winreg
    home = home or program_home()
    exe, args, _cwd, icon = start_command(home)
    command = f'"{exe}" {args} "%1"'
    prog = PROG_ID
    base = r"Software\Classes"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + r"\.dwm") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, prog)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + "\\" + prog) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, APP_NAME + " file")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + "\\" + prog + r"\DefaultIcon") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, f'"{icon}"')
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + "\\" + prog + r"\shell\open\command") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, command)
    try:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)      # tell Explorer that file types changed
    except Exception:       # noqa: BLE001
        pass
    return command


# ------------------------------------------------------------------ command line

def main(argv=None) -> int:
    words = [a.lower() for a in (sys.argv[1:] if argv is None else argv)]
    if not WINDOWS:
        print("Shortcuts are a Windows feature.")
        return 1
    if not program_home():
        print("This copy runs from source, so there is no program folder to point a shortcut at.")
        return 1
    if not words:
        print(__doc__)
        return 0
    makers = {"folder": lambda: folder_shortcut(force=True), "desktop": desktop_shortcut, "startmenu": start_menu_shortcut}
    code = 0
    for w in words:
        if w not in makers:
            print(f"{w}: not one of folder, desktop, startmenu")
            code = 1
            continue
        try:
            path = makers[w]()
            print(f"{w}: {path}")
            print(f"    points at: {read_shortcut(path)}")
        except OSError as e:
            print(f"{w}: FAILED: {e}")
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
