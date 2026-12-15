import itertools
import numpy as np
from dwm.core.model import Network, CHANCE
from dwm.core import definitions as D


def random_net(rng, n_nodes=8, max_parents=3, max_states=3, noisy_prob=0.0, effects_prob=0.0):
    net = Network("random")
    ids = []
    for i in range(n_nodes):
        k = int(rng.integers(2, max_states + 1))
        nid = f"v{i}"
        net.add_node(nid, states=[f"s{j}" for j in range(k)])
        if ids:
            npar = int(rng.integers(0, min(max_parents, len(ids)) + 1))
            for p in rng.choice(ids, size=npar, replace=False):
                net.add_arc(str(p), nid)
        n = net.nodes[nid]
        r = rng.random()
        if n.parents and r < noisy_prob:
            n.def_type = "noisy"
            d = {"leak": rng.dirichlet(np.ones(k) * 0.5 + np.eye(k)[-1] * 3).tolist(), "strengths": {}}
            for p in n.parents:
                pn = net.nodes[p]
                d["strengths"][p] = {s.name: rng.dirichlet(np.ones(k)).tolist() for s in pn.states[:-1]}
            n.noisy = d
        elif n.parents and r < noisy_prob + effects_prob:
            n.def_type = "effects"
            d = {"scale": "odds" if rng.random() < 0.5 else "risk", "baseline": rng.dirichlet(np.ones(k) + np.eye(k)[-1] * 4).tolist(),
                 "ref": {}, "factors": {}}
            for p in n.parents:
                pn = net.nodes[p]
                d["factors"][p] = {s.name: {"v": np.exp(rng.normal(0, 0.7, k - 1)).tolist()} for s in pn.states[:-1]}
            n.effects = d
        else:
            shape = net.parent_cards(n) + (k,)
            t = rng.dirichlet(np.ones(k) * 0.7, size=shape[:-1]).reshape(shape)
            net.set_table(nid, t)
        ids.append(nid)
    net.touch_structure()
    return net


def brute_joint(net, do=None):
    """Full joint over all chance nodes as array with axes in net.nodes order."""
    ids = [i for i, n in net.nodes.items() if n.kind == CHANCE]
    cards = [net.nodes[i].n for i in ids]
    pos = {i: k for k, i in enumerate(ids)}
    joint = np.ones(cards)
    for i in ids:
        n = net.nodes[i]
        cpt = D.full_cpt(net, n)
        if do and i in do:
            cpt = np.zeros_like(cpt)
            cpt[..., do[i]] = 1.0
        axes = [pos[p] for p in n.parents] + [pos[i]]
        shape = [1] * len(ids)
        # transpose cpt so its axes are sorted by position
        order = np.argsort(axes)
        c2 = np.transpose(cpt, order)
        for a in axes:
            shape[a] = cards[a]
        joint = joint * c2.reshape(shape)
    return ids, joint
