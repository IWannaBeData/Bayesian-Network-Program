"""Shared set-up: choices of appearance are kept per computer, so a test must not inherit them from another."""
import os
import tempfile

import pytest

os.environ.setdefault("DWM_SETTINGS", tempfile.mkdtemp(prefix="osbayn-test-settings-"))      # before any window: never the person's own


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
        for key in ("decimals", "look_accent", "look_canvas", "inspector_open"):
            st.remove(key)
        set_decimals(1)
        T.set_look("blue", "default")
    reset()
    yield
    reset()
