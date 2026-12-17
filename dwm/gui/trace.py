"""A switch for finding out what the system really sends: when a file named `_trace_on` holding the word
"on" lies beside the `dwm` folder, mouse and menu events of the canvas are written to `_trace.log` there. Off otherwise."""
from __future__ import annotations

import os
import time

_HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
def _switched_on() -> bool:
    try:
        with open(os.path.join(_HERE, "_trace_on"), encoding="utf-8") as f:
            return f.read().strip().lower() == "on"
    except OSError:
        return False


ON = _switched_on()
_T0 = time.perf_counter()


def note(*parts) -> None:
    if not ON:
        return
    try:
        with open(os.path.join(_HERE, "_trace.log"), "a", encoding="utf-8") as f:
            f.write(f"{time.perf_counter() - _T0:9.3f} " + " ".join(str(p) for p in parts) + "\n")
    except OSError:
        pass


def watch_keys(app) -> None:
    """With the switch on, also note every key and every menu that closes, and who received it."""
    if not ON or getattr(app, "_trace_filter", None) is not None:
        return
    from PySide6.QtCore import QEvent, QObject

    class _Watch(QObject):
        def eventFilter(self, obj, ev):
            t = ev.type()
            if t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                note(t.name, ev.key(), "repeat" if ev.isAutoRepeat() else "", type(obj).__name__)
            elif t in (QEvent.Type.Hide, QEvent.Type.WindowDeactivate, QEvent.Type.WindowActivate, QEvent.Type.Show,
                       QEvent.Type.WinIdChange, QEvent.Type.Close, QEvent.Type.ApplicationStateChange,
                       QEvent.Type.FocusIn, QEvent.Type.FocusOut):
                top = getattr(obj, "isWindow", lambda: False)()
                if top or t in (QEvent.Type.ApplicationStateChange,) or type(obj).__name__ in ("QWindow", "QWidgetWindow"):
                    note(t.name, type(obj).__name__)
            return False

    app._trace_filter = _Watch(app)
    app.installEventFilter(app._trace_filter)
