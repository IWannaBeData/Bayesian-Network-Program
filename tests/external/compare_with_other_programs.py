"""Check the calculation against two other Bayesian network programs.

Not part of the automatic tests, because it needs two extra downloads:

    pip install pgmpy pyagrum
    python tests/external/compare_with_other_programs.py

pyAgrum is the Python face of aGrUM (a C++ library from LIP6, Paris); pgmpy is an independent Python library.
Every network is written by this program to a file (BIF and Hugin .net), read by the other program from that file,
and asked the same questions. So the comparison covers this program's export, the other program's own reading of
it, and both calculations. Prints one line per check and ends with the largest difference found."""
from __future__ import annotations

import itertools
import math
import os
import sys
import tempfile
import warnings

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
warnings.filterwarnings("ignore")

import pyagrum as gum                                        # noqa: E402
from pgmpy.inference import VariableElimination              # noqa: E402
from pgmpy.readwrite import BIFReader                        # noqa: E402

from dwm import examples                                     # noqa: E402
from dwm import io as IO                                     # noqa: E402
from dwm.core import timesteps as TS                         # noqa: E402
from dwm.core.engine import Engine, Result                   # noqa: E402
from dwm.core.model import CHANCE, Network                   # noqa: E402

TMP = tempfile.mkdtemp(prefix="osbayn_compare_")
worst = {"exact": 0.0, "sampled_z": 0.0}
lines = []
failures = []


def say(text):
    lines.append(text)
    print(text, flush=True)


def chance_only(net: Network) -> Network:
    """The network without decision and utility nodes (BIF has no place for them)."""
    net = net.copy()
    for n in list(net.nodes.values()):
        if n.kind != CHANCE:
            net.remove_node(n.id)
    return net


def random_net(seed, n=22, maxpar=3, states=(2, 3, 4)):
    rng = np.random.default_rng(seed)
    net = Network(f"random {seed}")
    ids = []
    for i in range(n):
        k = int(rng.choice(states))
        net.add_node(f"n{i}", states=[f"s{j}" for j in range(k)])
        ps = list(rng.choice(ids, size=min(len(ids), int(rng.integers(0, maxpar + 1))), replace=False)) if ids else []
        for p in ps:
            net.add_arc(str(p), f"n{i}")
        t = rng.random(net.nodes[f"n{i}"].table.shape) ** 3 + 1e-3
        net.set_table(f"n{i}", t, normalize=True)
        ids.append(f"n{i}")
    return net, rng


def agrum_posteriors(bn, hard=None, soft=None, do=None):
    """Every posterior from pyAgrum. An intervention is done the textbook way: cut the arrows into the node."""
    if do:
        bn = gum.BayesNet(bn)
        for name, state in do.items():
            for p in list(bn.parents(name)):
                bn.eraseArc(p, bn.idFromName(name))
            lab = bn.variable(name).labels()
            bn.cpt(name).fillWith([1.0 if x == state else 0.0 for x in lab])
    ie = gum.LazyPropagation(bn)
    ev = dict(hard or {})
    for name, lik in (soft or {}).items():
        ev[name] = [float(x) for x in lik]
    ie.setEvidence(ev)
    ie.makeInference()
    out = {}
    for name in bn.names():
        out[name] = (list(bn.variable(name).labels()), np.array(ie.posterior(name).tolist(), dtype=float))
    return out


def pgmpy_posteriors(model, names, hard=None):
    ve = VariableElimination(model)
    out = {}
    for name in names:
        if hard and name in hard:
            continue
        q = ve.query([name], evidence=dict(hard or {}), show_progress=False)
        out[name] = (list(q.state_names[name]), np.array(q.values, dtype=float))
    return out


def evidence_for(net, hard=None, soft=None, do=None):
    ev = {}
    for k, v in (hard or {}).items():
        ev[k] = {"kind": "hard", "state": v}
    for k, v in (soft or {}).items():
        ev[k] = {"kind": "soft", "likelihood": [float(x) for x in v]}
    for k, v in (do or {}).items():
        ev[k] = {"kind": "do", "state": v}
    return ev


def compare(title, net, hard=None, soft=None, do=None, use_pgmpy=True, fmt=".bif"):
    from dwm.io.common import state_idents
    path = os.path.join(TMP, f"net_{abs(hash((title, fmt))) % 10 ** 8}{fmt}")
    IO.save(net, path, companion=False)
    res = Engine(net).infer(evidence_for(net, hard, soft, do))
    assert not res.error, res.error
    assert res.method == "exact", "this check is for exact answers"
    labels = {nid: state_idents(net.nodes[nid]) for nid in net.nodes}
    tr = lambda d: {k: labels[k][net.nodes[k].state_names.index(v)] for k, v in (d or {}).items()}      # noqa: E731
    bn = gum.loadBN(path)
    other = agrum_posteriors(bn, tr(hard), soft, tr(do))
    d_agrum = 0.0
    for nid in net.nodes:
        labs, vals = other[nid]
        pos = {lab: i for i, lab in enumerate(labs)}
        # by state name where the format kept the names; otherwise in the order written
        got = np.array([vals[pos[w]] for w in labels[nid]]) if all(w in pos for w in labels[nid]) else np.array(vals)
        d_agrum = max(d_agrum, float(np.abs(got - res.marginals[nid]).max()))
    d_pgmpy = None
    if use_pgmpy and not soft and not do and fmt == ".bif":
        model = BIFReader(path).get_model()
        pg = pgmpy_posteriors(model, list(net.nodes), tr(hard))
        d_pgmpy = 0.0
        for nid, (labs, vals) in pg.items():
            pos = {lab: i for i, lab in enumerate(labs)}
            got = np.array([vals[pos[w]] for w in labels[nid]])
            d_pgmpy = max(d_pgmpy, float(np.abs(got - res.marginals[nid]).max()))
    d = max(d_agrum, d_pgmpy or 0.0)
    worst["exact"] = max(worst["exact"], d)
    ok = d < 1e-6               # BIF files hold about six decimals for some tables; see the note in the summary
    if not ok:
        failures.append(title)
    what = []
    if hard:
        what.append(f"{len(hard)} observed")
    if soft:
        what.append(f"{len(soft)} uncertain")
    if do:
        what.append(f"{len(do)} set by intervention")
    say(f"{'ok  ' if ok else 'FAIL'} {title:<34} {fmt:<5} {', '.join(what) or 'no findings':<36} "
        f"pyAgrum {d_agrum:.1e}" + (f"   pgmpy {d_pgmpy:.1e}" if d_pgmpy is not None else ""))


def pick_findings(net, rng, k):
    ids = [n.id for n in net.nodes.values()]
    chosen = list(rng.choice(ids, size=min(k, len(ids)), replace=False))
    return {str(i): net.nodes[str(i)].states[int(rng.integers(0, net.nodes[str(i)].n))].name for i in chosen}


def possible(net, hard=None, soft=None, do=None):
    r = Engine(net).infer(evidence_for(net, hard, soft, do))
    return not r.error


def main():
    say(f"pyAgrum {gum.__version__}, pgmpy {__import__('pgmpy').__version__}, files in {TMP}")
    say("")
    say("1. Exact answers, every node, against both programs")
    rng = np.random.default_rng(7)
    nets = [(title, chance_only(make())) for _key, title, _text, make in examples.EXAMPLES]
    for seed in range(6):
        nets.append((f"random network {seed}", random_net(seed)[0]))
    for title, net in nets:
        for fmt in (".bif", ".net"):
            compare(title, net, fmt=fmt)
        for trial in range(3):
            for _try in range(20):
                hard = pick_findings(net, rng, 1 + trial)
                if possible(net, hard):
                    break
            compare(title, net, hard=hard)
        # uncertain evidence and an intervention (pyAgrum only: pgmpy has no likelihood evidence in this form)
        ids = [n.id for n in net.nodes.values()]
        a, b = str(rng.choice(ids)), str(rng.choice(ids))
        lik = rng.random(net.nodes[a].n) + 0.05
        compare(title, net, soft={a: lik})
        st = net.nodes[b].states[int(rng.integers(0, net.nodes[b].n))].name
        others = {k: v for k, v in pick_findings(net, rng, 2).items() if k != b}
        if possible(net, others, do={b: st}):
            compare(title, net, hard=others, do={b: st})
        else:
            compare(title, net, do={b: st})

    say("")
    say("2. Time steps: the written-out network against pyAgrum")
    net = Network("wear")
    net.add_node("risk", states=("high", "low"), cpt=[0.3, 0.7])
    net.add_node("ill", states=("yes", "no"), parents=["risk"], cpt=[[0.2, 0.8], [0.05, 0.95]])
    net.add_node("test", states=("pos", "neg"), parents=["ill"], cpt=[[0.9, 0.1], [0.1, 0.9]])
    new = TS.add_later_copy(net, "ill")
    net.add_arc("risk", new)
    net.set_table(new, [[[0.8, 0.2], [0.6, 0.4]], [[0.3, 0.7], [0.1, 0.9]]])
    TS.set_time_settings(net, steps=12, findings=[{"node": "test", "step": 5, "state": "pos"},
                                                  {"node": "test", "step": 9, "state": "neg"}])
    u, _index = TS.unroll(net)
    compare("time steps, 12 steps", u, hard={k: v["state"] for k, v in u.evidence.items()})

    say("")
    say("3. Rare events: exact answers of this program against pyAgrum (relative difference)")
    rare = Network("rare")
    rare.add_node("rf", states=["yes", "no"], cpt=[0.01, 0.99])
    rare.add_node("d", states=["yes", "no"], parents=["rf"], cpt=[[1e-5, 1 - 1e-5], [1e-7, 1 - 1e-7]])
    rare.add_node("s", states=["yes", "no"], parents=["d"], cpt=[[0.9, 0.1], [0.001, 0.999]])
    rare.add_node("t", states=["yes", "no"], parents=["d"], cpt=[[0.8, 0.2], [0.01, 0.99]])
    bn = gum.BayesNet("rare")                       # built directly, so no file rounding gets in the way
    for nid, n in rare.nodes.items():
        bn.add(gum.LabelizedVariable(nid, nid, n.state_names))
    for (p, c) in rare.arcs:
        bn.addArc(p, c)
    for nid, n in rare.nodes.items():
        if n.parents:
            for i, ps in enumerate(rare.nodes[n.parents[0]].state_names):
                bn.cpt(nid)[{n.parents[0]: ps}] = [float(x) for x in n.table[i]]
        else:
            bn.cpt(nid).fillWith([float(x) for x in n.table])
    for hard in ({}, {"s": "yes"}, {"s": "yes", "t": "yes"}, {"rf": "yes"}, {"t": "yes", "rf": "yes"}):
        res = Engine(rare).infer(evidence_for(rare, hard))
        other = agrum_posteriors(bn, hard)
        p, q = float(res.marginals["d"][0]), float(other["d"][1][0])
        rel = abs(p - q) / q
        worst["exact"] = max(worst["exact"], abs(p - q))
        ok = rel < 1e-9
        if not ok:
            failures.append("rare " + str(hard))
        say(f"{'ok  ' if ok else 'FAIL'} P(d = yes | {hard or 'nothing'}): this program {p:.12e}, pyAgrum {q:.12e}, relative difference {rel:.1e}")

    say("")
    say("4. Sampled answers of this program against pyAgrum's exact ones (difference in standard errors)")
    for seed in range(4):
        net, rng2 = random_net(100 + seed, n=40, maxpar=4, states=(2, 3))
        path = os.path.join(TMP, f"dense{seed}.bif")
        IO.save(net, path, companion=False)
        bn = gum.loadBN(path)
        for kind in ("no findings", "3 observed", "uncertain + intervention"):
            hard = soft = do = None
            if kind == "3 observed":
                for _try in range(30):
                    hard = pick_findings(net, rng2, 3)
                    if possible(net, hard):
                        break
            elif kind != "no findings":
                ids = list(net.nodes)
                a, b = ids[5], ids[20]
                soft = {a: rng2.random(net.nodes[a].n) + 0.1}
                do = {b: net.nodes[b].states[0].name}
            res = Result()                          # the sampler itself, whatever the size of the network
            Engine(net).sampling_run(evidence_for(net, hard, soft, do)).run(40000).fill(res)
            other = agrum_posteriors(bn, hard, soft, do)
            zs, big = [], 0.0
            for nid in net.nodes:
                if hard and nid in hard or do and nid in do:
                    continue
                exact = other[nid][1]
                se = np.maximum(res.se[nid], 1e-9)
                diff = np.abs(res.marginals[nid] - exact)
                big = max(big, float(diff.max()))
                # a difference smaller than file rounding says nothing about the sampler
                zs.extend(float(x) for x in (diff / se)[diff > 2e-6])
            z = max(zs) if zs else 0.0
            worst["sampled_z"] = max(worst["sampled_z"], z)
            n_vals = sum(net.nodes[i].n for i in net.nodes)
            ok = z < 5.0
            if not ok:
                failures.append(f"sampling {seed} {kind}")
            say(f"{'ok  ' if ok else 'FAIL'} dense network {seed}, {kind:<26} {n_vals} numbers, largest difference {big:.4f} "
                f"= {z:.1f} standard errors")

    say("")
    say(f"Largest difference between exact answers: {worst['exact']:.1e}")
    say(f"Largest difference of a sampled answer, in its own standard errors: {worst['sampled_z']:.1f} "
        "(among several hundred numbers, up to about 4 is expected by chance)")
    say("FAILED: " + "; ".join(failures) if failures else "Every check passed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
