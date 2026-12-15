"""Assemble the Windows program folder for OSBayN (Open Source Bayesian Network). Runs on Linux (or Windows) with any Python 3.10+.

The result is a folder that needs no installation:

    OSBayN/
        Start OSBayN.bat
        app/                            the program itself, as readable Python source
        runtime/                        an unmodified CPython for Windows plus NumPy and Qt (PySide6)

The program is started by the signed pythonw.exe in runtime/ (through the .bat, or through the shortcut the
program writes into the folder on its first start). There is no .exe of its own by default: Windows Smart App
Control refuses small unsigned .exe files outright, and SmartScreen warns about them. --exe builds one anyway
(packaging/launcher.c), for people who can sign it.

What you need first (all from the official sources):

    python.<version>.nupkg              https://api.nuget.org/v3-flatcontainer/python/<version>/python.<version>.nupkg
    wheels for win_amd64                pip download --platform win_amd64 --python-version 3.13 --only-binary=:all:
                                            --no-deps PySide6-Essentials shiboken6 numpy -d wheels
    mingw-w64                           apt install gcc-mingw-w64-x86-64   (only to check the DLLs, and for --exe)

Then:

    python packaging/build_windows.py --nupkg python.3.13.17.nupkg --wheels wheels --out dist

Use --icon-python to name a Python that has PySide6 installed (it draws the icon); the default is this interpreter.
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NAME = "OSBayN"

# Qt modules the program imports, plus a few small ones kept for later use. Test is there for the tests in app\tests,
# so that they run with the program's own Python (pytest itself comes separately).
QT_MODULES = ["Core", "Gui", "Widgets", "Svg", "SvgWidgets", "PrintSupport", "Xml", "Network", "Concurrent", "Test"]
QT_PLUGIN_DIRS = ["platforms", "styles", "imageformats", "iconengines", "generic"]
PY_LIB_DROP = ["test", "idlelib", "tkinter", "turtledemo", "turtle.py", "__phello__"]
SYSTEM_DLL_PREFIXES = ("api-ms-win-", "ext-ms-")
SYSTEM_DLLS = {
    "kernel32.dll", "user32.dll", "gdi32.dll", "advapi32.dll", "shell32.dll", "ole32.dll", "oleaut32.dll", "ws2_32.dll",
    "winmm.dll", "version.dll", "imm32.dll", "dwmapi.dll", "uxtheme.dll", "comdlg32.dll", "comctl32.dll", "shlwapi.dll",
    "netapi32.dll", "userenv.dll", "mpr.dll", "authz.dll", "ntdll.dll", "msvcrt.dll", "crypt32.dll", "bcrypt.dll",
    "dnsapi.dll", "iphlpapi.dll", "secur32.dll", "winhttp.dll", "setupapi.dll", "wtsapi32.dll", "d3d11.dll", "dxgi.dll",
    "d3d9.dll", "d3d12.dll", "dwrite.dll", "d2d1.dll", "winspool.drv", "shcore.dll", "powrprof.dll", "psapi.dll",
    "rpcrt4.dll", "cfgmgr32.dll", "ncrypt.dll", "dbghelp.dll", "wintrust.dll", "pdh.dll", "propsys.dll", "opengl32.dll",
    "uiautomationcore.dll", "wldap32.dll", "msi.dll", "cryptbase.dll", "sspicli.dll", "bcryptprimitives.dll", "kernelbase.dll",
    "ucrtbase.dll", "normaliz.dll", "dcomp.dll", "runtimeobject.dll", "combase.dll", "windowsapp.dll", "coremessaging.dll",
    "dbgeng.dll", "glu32.dll", "hid.dll", "mswsock.dll", "odbc32.dll", "oleacc.dll", "avrt.dll", "mf.dll", "mfplat.dll",
    # part of Windows 10 (1703) and later
    "mscms.dll", "icuuc.dll", "icuin.dll", "icu.dll", "d3dcompiler_47.dll",
}


def run(*cmd, **kw):
    print("  $", " ".join(str(c) for c in cmd))
    subprocess.run(cmd, check=True, **kw)


def unzip(path, dest):
    os.makedirs(dest, exist_ok=True)
    with zipfile.ZipFile(path) as z:
        z.extractall(dest)


def copy_tree(src, dst, drop=()):
    def ignore(d, names):
        return [n for n in names if n in drop or n == "__pycache__" or n.endswith((".pyc", ".pyi", ".lib"))]
    shutil.copytree(src, dst, ignore=ignore, dirs_exist_ok=True)


def imports_of(path):
    """DLL names a Windows binary needs, read with objdump (no Windows required)."""
    for tool in ("x86_64-w64-mingw32-objdump", "objdump"):
        exe = shutil.which(tool)
        if exe:
            break
    else:
        return None
    out = subprocess.run([exe, "-p", path], capture_output=True, text=True).stdout
    return sorted({ln.split("DLL Name:")[1].strip().lower() for ln in out.splitlines() if "DLL Name:" in ln})


def check_dependencies(runtime):
    """Every DLL a bundled binary asks for must be in the bundle or part of Windows."""
    have = {}
    bins = []
    for base, _dirs, files in os.walk(runtime):
        for f in files:
            if f.lower().endswith((".dll", ".pyd", ".exe")):
                have.setdefault(f.lower(), os.path.join(base, f))
                bins.append(os.path.join(base, f))
    missing = {}
    for b in bins:
        deps = imports_of(b)
        if deps is None:
            print("  (objdump not found: dependency check skipped)")
            return {}
        for d in deps:
            if d in have or d in SYSTEM_DLLS or d.startswith(SYSTEM_DLL_PREFIXES) or d.startswith("python3"):
                continue
            missing.setdefault(d, []).append(os.path.relpath(b, runtime))
    return missing


def make_icon(py, dest):
    code = r'''
import struct, sys
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QGuiApplication, QImage
app = QGuiApplication(["icon", "-platform", "offscreen"])
sys.path.insert(0, sys.argv[2])
from dwm.gui import theme
ic = theme.app_icon()
blobs = []
for s in (16, 20, 24, 32, 40, 48, 64, 256):
    pm = ic.pixmap(s, s)
    img = pm.toImage().scaled(s, s)
    if s >= 256:
        ba = QByteArray(); buf = QBuffer(ba); buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG"); buf.close()
        blobs.append((s, bytes(ba)))
        continue
    # small sizes as classic 32-bit bitmaps, which every part of Windows reads
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    rows = []
    mask = []
    pad = (-((s + 7) // 8)) % 4
    for y in range(s - 1, -1, -1):
        line = bytes(img.constScanLine(y))[: s * 4]
        rows.append(line)
        bits = bytearray((s + 7) // 8)
        for x in range(s):
            if line[x * 4 + 3] == 0:
                bits[x // 8] |= 0x80 >> (x % 8)
        mask.append(bytes(bits) + b"\0" * pad)
    hdr = struct.pack("<IiiHHIIiiII", 40, s, s * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    blobs.append((s, hdr + b"".join(rows) + b"".join(mask)))
head = struct.pack("<HHH", 0, 1, len(blobs))
off = 6 + 16 * len(blobs)
entries = b""
for s, data in blobs:
    entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(data), off)
    off += len(data)
open(sys.argv[1], "wb").write(head + entries + b"".join(d for _, d in blobs))
'''
    run(py, "-c", code, dest, ROOT, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--nupkg", required=True)
    ap.add_argument("--wheels", required=True)
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    ap.add_argument("--icon-python", default=sys.executable)
    ap.add_argument("--work", default=None, help="scratch folder (default: <out>/_work)")
    ap.add_argument("--exe", action="store_true", help="also build the unsigned starter .exe (blocked by Smart App Control)")
    a = ap.parse_args()

    out = os.path.join(os.path.abspath(a.out), NAME)
    work = os.path.abspath(a.work or os.path.join(a.out, "_work"))
    for d in (out, work):
        if os.path.isdir(d):
            shutil.rmtree(d)
    os.makedirs(out)
    os.makedirs(work)

    print("1. Python for Windows")
    unzip(a.nupkg, os.path.join(work, "py"))
    tools = os.path.join(work, "py", "tools")
    runtime = os.path.join(out, "runtime")
    copy_tree(tools, runtime, drop=("include", "libs"))
    for name in PY_LIB_DROP:
        p = os.path.join(runtime, "Lib", name)
        if os.path.isdir(p):
            shutil.rmtree(p)
        elif os.path.exists(p):
            os.remove(p)
    site = os.path.join(runtime, "Lib", "site-packages")

    print("2. NumPy")
    whl = glob.glob(os.path.join(a.wheels, "numpy-*win_amd64.whl"))[0]
    unzip(whl, os.path.join(work, "numpy"))
    for d in os.listdir(os.path.join(work, "numpy")):
        copy_tree(os.path.join(work, "numpy", d), os.path.join(site, d))
    for base, dirs, _files in os.walk(os.path.join(site, "numpy")):
        for d in list(dirs):
            if d in ("tests", "_examples"):
                shutil.rmtree(os.path.join(base, d))
                dirs.remove(d)

    print("3. Qt (PySide6) and shiboken6")
    whl = glob.glob(os.path.join(a.wheels, "shiboken6-*win_amd64.whl"))[0]
    unzip(whl, os.path.join(work, "shiboken"))
    copy_tree(os.path.join(work, "shiboken", "shiboken6"), os.path.join(site, "shiboken6"), drop=("include", "lib"))
    for d in glob.glob(os.path.join(work, "shiboken", "*.dist-info")):
        copy_tree(d, os.path.join(site, os.path.basename(d)))
    whl = glob.glob(os.path.join(a.wheels, "pyside6_essentials-*win_amd64.whl"))[0]
    unzip(whl, os.path.join(work, "pyside"))
    src = os.path.join(work, "pyside", "PySide6")
    dst = os.path.join(site, "PySide6")
    os.makedirs(dst)
    keep = ["__init__.py", "_config.py", "_git_pyside_version.py", "PySide6_Essentials.json", "pyside6.abi3.dll"]
    keep += [f"Qt6{m}.dll" for m in QT_MODULES] + [f"Qt{m}.pyd" for m in QT_MODULES]
    keep += [f for f in os.listdir(src) if f.lower().startswith(("msvcp140", "vcruntime140", "concrt140", "vccorlib140", "vcomp140", "vcamp140"))]
    for f in keep:
        shutil.copy2(os.path.join(src, f), os.path.join(dst, f))
    copy_tree(os.path.join(src, "support"), os.path.join(dst, "support"))
    for d in QT_PLUGIN_DIRS:
        copy_tree(os.path.join(src, "plugins", d), os.path.join(dst, "plugins", d))
    for d in glob.glob(os.path.join(work, "pyside", "*.dist-info")):
        copy_tree(d, os.path.join(site, os.path.basename(d)))

    print("4. Checking that no bundled file needs a DLL that was left out")
    for _round in range(4):
        missing = check_dependencies(runtime)
        plug = os.path.join("Lib", "site-packages", "PySide6", "plugins")
        # a plugin may be left out only when what it lacks is a Qt library we chose not to ship (e.g. Qt6Pdf);
        # anything else unknown stops the build, so that a needed plugin is never dropped by mistake
        droppable = {os.path.join(runtime, u) for d, users in missing.items() if d.startswith("qt6")
                     for u in users if u.startswith(plug)}
        if not droppable:
            break
        for p in sorted(droppable):
            print("   dropping plugin that needs a Qt part we do not ship:", os.path.relpath(p, runtime))
            os.remove(p)
    if missing:
        for d, users in sorted(missing.items()):
            print(f"   MISSING {d}  needed by {', '.join(users[:4])}")
        raise SystemExit("The bundle looks incomplete. If a DLL above is a Qt library, add its module to QT_MODULES; "
                         "if it is part of Windows, add it to SYSTEM_DLLS.")

    print("5. The program")
    app = os.path.join(out, "app")
    os.makedirs(app)
    copy_tree(os.path.join(ROOT, "dwm"), os.path.join(app, "dwm"))
    shutil.copy2(os.path.join(HERE, "run_dwm.pyw"), os.path.join(app, "run_dwm.pyw"))
    shutil.copy2(os.path.join(HERE, "selfcheck.py"), os.path.join(app, "selfcheck.py"))

    print("6. The starter")
    ico = os.path.join(work, "dwm.ico")
    make_icon(a.icon_python, ico)
    shutil.copy2(ico, os.path.join(app, "dwm.ico"))
    if a.exe:
        for f in ("launcher.c", "launcher.rc"):
            shutil.copy2(os.path.join(HERE, f), os.path.join(work, f))
        run("x86_64-w64-mingw32-windres", "launcher.rc", "-O", "coff", "-o", "launcher_res.o", cwd=work)
        run("x86_64-w64-mingw32-gcc", "-O2", "-s", "-static", "-municode", "-mwindows", "launcher.c", "launcher_res.o",
            "-o", os.path.join(out, NAME + ".exe"), cwd=work)
    with open(os.path.join(out, "Start OSBayN.bat"), "w", newline="\r\n") as f:
        f.write('@echo off\nrem Starts the program with the signed pythonw.exe in the runtime folder.\n'
                'rem On its first start the program puts a shortcut called "OSBayN" into this folder.\n'
                'set "HERE=%~dp0"\n'
                'start "" "%HERE%runtime\\pythonw.exe" -E -s "%HERE%app\\run_dwm.pyw" %*\n')
    with open(os.path.join(out, "Start with a console (troubleshooting).bat"), "w", newline="\r\n") as f:
        f.write('@echo off\nrem Starts the program with a console window, so any error message stays visible.\n'
                'set "HERE=%~dp0"\n'
                '"%HERE%runtime\\python.exe" -E -s "%HERE%app\\run_dwm.pyw" --no-splash %*\n'
                'echo.\necho The program has closed.\npause\n')
    for src, f in ((os.path.join(HERE, "README.txt"), "README.txt"), (os.path.join(HERE, "LICENSES.txt"), "LICENSES.txt"),
                   (os.path.join(os.path.dirname(HERE), "LICENSE"), "LICENSE.txt")):
        if os.path.exists(src):
            with open(src, encoding="utf-8") as fi, open(os.path.join(out, f), "w", encoding="utf-8", newline="\r\n") as fo:
                fo.write(fi.read())

    # the recipe itself travels with the program, so the folder can be rebuilt from what is in it
    pk = os.path.join(out, "packaging")
    os.makedirs(pk)
    for f in sorted(os.listdir(HERE)):
        if os.path.isfile(os.path.join(HERE, f)) and not f.endswith((".pyc", ".o")):
            shutil.copy2(os.path.join(HERE, f), os.path.join(pk, f))
    tests = os.path.join(ROOT, "tests")
    if os.path.isdir(tests):
        copy_tree(tests, os.path.join(app, "tests"), drop=("__pycache__", ".pytest_cache"))

    n_files = sum(len(fs) for _b, _d, fs in os.walk(out))
    size = sum(os.path.getsize(os.path.join(b, f)) for b, _d, fs in os.walk(out) for f in fs)
    print(f"Done: {out}\n      {n_files:,} files, {size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
