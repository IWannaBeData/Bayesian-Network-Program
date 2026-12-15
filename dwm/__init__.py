"""Open Source Bayesian Network: a Bayesian network engine and editor.

    import dwm
    net = dwm.load("my network.dwm")
    net["heavy_traffic"].observe("yes")
    print(net.query("late_delivery"))
"""
from .core.model import (Arc, Attachment, Case, ModelError, Network, Node, Source, State, Submodel)  # noqa: F401

__version__ = "1.1.0"
APP_NAME = "Open Source Bayesian Network"
# Earlier name of the program. Settings, shortcuts and files made under it are carried over on first start.
OLD_APP_NAME = "Diagnostic Web Modeler"


def load(path):
    """Open a network file (.dwm, .json, .xdsl, .net, .bif, .xml, .dne)."""
    from .io import load as _load
    return _load(path)
