"""Random networks (tables, odds ratios, relative risks, independent causes) and the app's answers, for the Lean checker.

    python app_check/random_networks.py answers.txt [how many networks, default 400]
"""
import random
import sys

import numpy as np

from export import write

import dwm


def network(j):
    rng, nr = random.Random(1000 + j), np.random.default_rng(j)
    net, ids = dwm.Network(), []
    for i in range(rng.randint(3, 9)):
        k = rng.choice([2, 2, 2, 3, 4])
        n = net.add_node(name=f"n{i}", states=[f"s{a}" for a in range(k)])
        ids.append(n.id)
        for p in rng.sample(ids[:-1], min(i, rng.randint(0, 4))):
            net.add_arc(p, n.id)
        kind = rng.choice(["table", "odds", "risk", "noisy"]) if n.parents else "table"
        if kind == "table":
            net.set_table(n.id, nr.dirichlet(np.ones(k), size=tuple(net.nodes[p].n for p in n.parents)))
        elif kind == "noisy":
            net.set_def_type(n.id, "noisy")
            row = lambda: [float(x) for x in nr.dirichlet(np.ones(k))]
            n.noisy = {"leak": row(),
                       "strengths": {p: {s: row() for s in net.nodes[p].state_names[:-1]} for p in n.parents}}
        else:
            net.set_def_type(n.id, "effects")
            start = [round(rng.uniform(.01, .9 / k), 3) for _ in range(k - 1)]
            n.effects = {"scale": kind, "baseline": start + [round(1 - sum(start), 3)],
                         "ref": {p: rng.choice(net.nodes[p].state_names) for p in n.parents},
                         "factors": {p: {s: {"v": [round(rng.uniform(.2, 6), 3) for _ in range(k - 1)]}
                                         for s in net.nodes[p].state_names} for p in n.parents}}
        net.touch_structure()
        n.invalidate()
    questions = [({}, i) for i in ids]
    for _ in range(12):
        found = rng.sample(ids, rng.randint(1, len(ids) - 1))
        q = rng.choice([i for i in ids if i not in found])
        questions.append(({i: rng.randrange(net.nodes[i].n) for i in found}, q))
    return net, questions


if __name__ == "__main__":
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 400
    with open(sys.argv[1], "w") as out:
        asked = 0
        for j in range(count):
            net, questions = network(j)
            asked += write(net, f"random{j}", questions, out)[0]
    print(f"{count} networks, {asked} questions")
