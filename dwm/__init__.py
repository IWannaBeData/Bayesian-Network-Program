"""OSBayN (Open Source Bayesian Network): a Bayesian network engine and editor.

    import dwm
    net = dwm.load("my network.dwm")
    net["heavy_traffic"].observe("yes")
    print(net.query("late_delivery"))
"""
from .core.model import Arc, Attachment, Case, ModelError, Network, Node, Source, State, Submodel

__all__ = ["Arc", "Attachment", "Case", "ModelError", "Network", "Node", "Source", "State", "Submodel", "load"]

__version__ = "1.10.1"
APP_NAME = "OSBayN"                          # what the program calls itself: window titles, shortcuts, menus
FULL_NAME = "Open Source Bayesian Network"   # the long name, spelled out in About and on GitHub
# Earlier names of the program. Shortcuts made under them get the new name on first start; settings made under the
# first name are carried over (the settings folder itself kept the second name, OpenSourceBayesianNetwork).
OLD_APP_NAME = "Diagnostic Web Modeler"
OLD_APP_NAMES = ("Open Source Bayesian Network", "Diagnostic Web Modeler")


def load(path):
    """Open a network file (.dwm, .json, .xdsl, .net, .bif, .xml, .dne)."""
    from .io import load as _load
    return _load(path)
