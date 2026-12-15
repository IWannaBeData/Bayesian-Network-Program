"""Friendly, name-based access to a network: net["node_id"].observe("yes"), net.query("x")."""
from __future__ import annotations

import numpy as np

from .model import ModelError, Network, Node


def normalize_evidence(net: Network, evidence=None, do=None) -> dict | None:
    """Accept evidence written the short way: {"heavy_traffic": "yes"}, {"complaint": [0.8, 0.2]} (soft),
    and do={"late_delivery": "yes"} for interventions. The full form used inside the app is passed through."""
    if evidence is None and do is None:
        return None
    out = {}
    for key, v in (evidence or {}).items():
        n = net.node(key)
        if isinstance(v, dict) and "kind" in v:
            out[n.id] = v
        elif isinstance(v, dict):
            vec = [0.0] * n.n
            for k, x in v.items():
                vec[n.state_index(k)] = float(x)
            out[n.id] = {"kind": "soft", "likelihood": vec}
        elif isinstance(v, (list, tuple, np.ndarray)):
            out[n.id] = {"kind": "soft", "likelihood": [float(x) for x in v]}
        else:
            out[n.id] = {"kind": "hard", "state": n.states[n.state_index(v)].name}
    for key, v in (do or {}).items():
        n = net.node(key)
        out[n.id] = {"kind": "do", "state": n.states[n.state_index(v)].name}
    return out


def query(net: Network, id=None, evidence=None, do=None):
    """Probabilities of one node (or all nodes) given evidence. With no evidence argument the
    evidence currently set on the network is used."""
    res = net.engine().infer(normalize_evidence(net, evidence, do))
    if res.error:
        raise ModelError(res.error)
    if id is None:
        return {k: res.dist(net, k) for k in res.marginals}
    return res.dist(net, net.node(id).id)


class NodeHandle:
    """What net["id"] returns: the node, plus actions on it."""

    def __init__(self, net: Network, node: Node):
        object.__setattr__(self, "_net", net)
        object.__setattr__(self, "_node", node)

    def __getattr__(self, name):
        return getattr(self._node, name)

    def __setattr__(self, name, value):
        if name == "cpt":
            self._net.set_table(self._node.id, value)
            return
        setattr(self._node, name, value)
        self._net.touch_params(self._node)

    def __repr__(self):
        return f"<Node {self._node.id} ({', '.join(self._node.state_names)})>"

    @property
    def node(self) -> Node:
        return self._node

    def observe(self, state):
        self._net.observe(self._node.id, state)
        return self

    def observe_soft(self, likelihood):
        self._net.observe_soft(self._node.id, likelihood)
        return self

    def intervene(self, state):
        self._net.intervene(self._node.id, state)
        return self

    def clear(self):
        self._net.clear_evidence(self._node.id)
        return self

    @property
    def posterior(self) -> dict:
        return query(self._net, self._node.id)

    @property
    def children(self) -> list[str]:
        return list(self._net.children(self._node.id))

    @property
    def cpt(self) -> np.ndarray:
        from . import definitions as D
        return D.full_cpt(self._net, self._node)

    @cpt.setter
    def cpt(self, values):
        self._net.set_table(self._node.id, values)

    def p(self, state) -> float:
        return self.posterior[self._node.states[self._node.state_index(state)].name]
