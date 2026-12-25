"""Shared set-up: choices of appearance are kept per computer, so a test must not inherit them from another."""
import os
import sys
import tempfile

import pytest

# before any window: none of them shows on the screen, whichever file of tests is run by itself
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":         # without a screen Qt finds no letters there by itself, and draws boxes twice as wide instead
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
# before any window: never the person's own settings, and tests that run side by side do not share one file
os.environ.setdefault("DWM_SETTINGS", tempfile.mkdtemp(prefix="osbayn-test-settings-"))
if os.environ.get("PYTEST_XDIST_WORKER"):
    os.environ["DWM_SETTINGS"] = tempfile.mkdtemp(prefix="osbayn-test-")
    os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="osbayn-test-")


@pytest.fixture(autouse=True)
def _default_look():
    def reset():
        try:
            from dwm.gui import theme as T
            from dwm.gui.charts import set_decimals
            from dwm.gui.document import settings
        except Exception:       # noqa: BLE001 - a test of the core alone, no Qt
            return
        st = settings()
        for key in ("decimals", "look_accent", "look_canvas", "look_theme", "motion", "legend", "map_open", "inspector_open"):
            st.remove(key)
        set_decimals(1)
        T.set_look("", "default", T.DEFAULT_THEME)
    reset()
    yield
    reset()


def pytest_sessionfinish():
    """As the program does when it quits (see test_quit.py): copied nodes on the clipboard must not outlive Python."""
    window = sys.modules.get("dwm.gui.mainwindow")
    if window is not None and window.QGuiApplication.instance() is not None:
        window.release_clipboard()
