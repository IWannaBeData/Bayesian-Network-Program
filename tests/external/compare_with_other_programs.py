"""Check the calculation against two other Bayesian network programs.

Not part of the automatic tests, because it needs two extra downloads:

    pip install pgmpy pyagrum
    python tests/external/compare_with_other_programs.py

pyAgrum is the Python face of aGrUM (a C++ library from LIP6, Paris); pgmpy is an independent Python library.
Every network is written by this program to a file (BIF and Hugin .net), read by the other program from that file,
and asked the same questions. So the comparison covers this program's export, the other program's own reading of
it, and both calculations. Parts 5 to 7 do not go through a file: there the other side is a table worked out
from the textbook formula, a plain sum over every possible case, or the exact answer for a very rare event.
Prints one line per check and ends with the largest difference found."""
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
    say("5. Independent causes, noisy-MAX, odds ratios and relative risks against tables from hand-written formulas (pyAgrum)")
    definitions_from_formulas()

    say("")
    say("6. Time steps: this program's written-out network against adding up every possible history")
    time_steps_by_brute_force()

    say("")
    say("7. Rare events by sampling: do the error bars hold?")
    rare_events_sampled()

    say("")
    say(f"Largest difference between exact answers: {worst['exact']:.1e}")
    say(f"Largest difference of a sampled answer, in its own standard errors: {worst['sampled_z']:.1f} "
        "(among several hundred numbers, up to about 4 is expected by chance)")
    say("FAILED: " + "; ".join(failures) if failures else "Every check passed.")
    return 1 if failures else 0


# ---------------------------------------------------------------- 5. definitions from hand-written formulas
def agrum_from_formulas(net, cpts):
    """A pyAgrum network whose tables come from formulas written out here, not from this program."""
    bn = gum.BayesNet()
    for nid in net.topological_order():
        bn.add(gum.LabelizedVariable(nid, nid, net.nodes[nid].state_names))
    for nid in net.nodes:
        for p in net.nodes[nid].parents:
            bn.addArc(p, nid)
    for nid in net.nodes:
        n = net.nodes[nid]
        cards = [net.nodes[p].n for p in n.parents]
        for cfg in itertools.product(*[range(c) for c in cards]):
            dist = [float(x) for x in cpts[nid](cfg)]
            inst = {p: net.nodes[p].state_names[i] for p, i in zip(n.parents, cfg)}
            if inst:
                bn.cpt(nid)[inst] = dist
            else:
                bn.cpt(nid).fillWith(dist)
    return bn


def formula_posteriors(bn, ev=None, do=None):
    if do:
        bn = gum.BayesNet(bn)
        for name, st in do.items():
            for p in list(bn.parents(name)):
                bn.eraseArc(p, bn.idFromName(name))
            bn.cpt(name).fillWith([1.0 if x == st else 0.0 for x in bn.variable(name).labels()])
    ie = gum.LazyPropagation(bn)
    ie.setEvidence(ev or {})
    ie.makeInference()
    return {n: np.array(ie.posterior(n).tolist()) for n in bn.names()}


def check_formula(title, net, bn, ev=None, agev=None, do=None):
    res = Engine(net).infer(ev or {})
    other = formula_posteriors(bn, agev, do)
    d = float("inf") if res.error else max(float(np.abs(res.marginals[k] - other[k]).max())
                                            for k in net.nodes if net.nodes[k].kind == CHANCE)
    worst["exact"] = max(worst["exact"], d)
    ok = d < 1e-9
    if not ok:
        failures.append("formula " + title)
    say(f"{'ok  ' if ok else 'FAIL'} {title}: largest difference {d:.1e}")


def definitions_from_formulas():
    """Independent causes, noisy-MAX, odds ratios and relative risks: the node is set up in this program, and
    pyAgrum gets a table worked out here from the textbook formula. Both must give the same answers."""
    # ---- noisy OR with 4 causes, binary
    net = Network('noisy')
    cpr = {'a':0.3,'b':0.6,'c':0.1,'e':0.45}
    for k,v in cpr.items(): net.add_node(k, states=['yes','no'], cpt=[v,1-v])
    net.add_node('y', states=['yes','no'], parents=list(cpr))
    net.set_def_type('y','noisy')
    st = {'a':0.8,'b':0.3,'c':0.95,'e':0.5}; leak=0.02
    net.nodes['y'].noisy = {'leak':[leak,1-leak], 'strengths':{k:{'yes':[s,1-s]} for k,s in st.items()}}
    net.touch_params(net.nodes['y'])
    cp = {k:(lambda cfg, v=v: [v,1-v]) for k,v in cpr.items()}
    def yfun(cfg):
        q = 1-leak
        for k,i in zip(['a','b','c','e'], cfg):
            if i==0: q *= 1-st[k]
        return [1-q,q]
    cp['y']=yfun
    bn = agrum_from_formulas(net, cp)
    check_formula('independent causes (noisy-OR), no findings', net, bn)
    check_formula('noisy-OR y=yes', net, bn, {'y':{'kind':'hard','state':'yes'}}, {'y':'yes'})
    check_formula('noisy-OR y=yes,a=no', net, bn, {'y':{'kind':'hard','state':'yes'},'a':{'kind':'hard','state':'no'}}, {'y':'yes','a':'no'})
    check_formula('noisy-OR soft y', net, bn, {'y':{'kind':'soft','likelihood':[0.7,0.2]}}, {'y':[0.7,0.2]})
    check_formula('noisy-OR do b=yes, y=no', net, bn, {'b':{'kind':'do','state':'yes'},'y':{'kind':'hard','state':'no'}}, {'b':'yes','y':'no'}, do={'b':'yes'})

    # ---- noisy-MAX, 3-state child (severe, mild, none), 3-state parent
    net2 = Network('nmax')
    net2.add_node('p', states=['hi','mid','lo'], cpt=[0.2,0.3,0.5])
    net2.add_node('q', states=['yes','no'], cpt=[0.4,0.6])
    net2.add_node('y', states=['severe','mild','none'], parents=['p','q'])
    net2.set_def_type('y','noisy')
    lk=[0.01,0.04,0.95]
    S={'p':{'hi':[0.5,0.3,0.2],'mid':[0.1,0.4,0.5]}, 'q':{'yes':[0.2,0.2,0.6]}}
    net2.nodes['y'].noisy={'leak':lk,'strengths':S}; net2.touch_params(net2.nodes['y'])
    def cum(v): v=np.array(v,float); return np.cumsum(v[::-1])[::-1]
    def ymax(cfg):
        c = cum(lk).copy()
        pst = ['hi','mid','lo'][cfg[0]]; qst=['yes','no'][cfg[1]]
        c *= cum(S['p'].get(pst,[0,0,1])); c*= cum(S['q'].get(qst,[0,0,1]))
        out = c.copy(); out[:-1]-=c[1:]; return out
    cp2={'p':lambda cfg:[0.2,0.3,0.5],'q':lambda cfg:[0.4,0.6],'y':ymax}
    bn2=agrum_from_formulas(net2,cp2)
    check_formula('noisy-MAX, no findings', net2, bn2)
    check_formula('noisy-MAX y=mild', net2, bn2, {'y':{'kind':'hard','state':'mild'}}, {'y':'mild'})

    # ---- risk factors odds ratio, binary + 3-state parents
    net3=Network('eff')
    net3.add_node('s', states=['current','former','never'], cpt=[0.2,0.25,0.55])
    net3.add_node('g', states=['yes','no'], cpt=[0.3,0.7])
    net3.add_node('y', states=['yes','no'], parents=['s','g'])
    net3.set_def_type('y','effects')
    base=0.08; ORs={'current':2.5,'former':1.4}; ORg=0.6
    net3.nodes['y'].effects={'scale':'odds','baseline':[base,1-base],'ref':{},'factors':{'s':{'current':{'v':[2.5]},'former':{'v':[1.4]}},'g':{'yes':{'v':[0.6]}}}}
    net3.touch_params(net3.nodes['y'])
    def yeff(cfg):
        o = base/(1-base)
        if cfg[0]<2: o*= [2.5,1.4][cfg[0]]
        if cfg[1]==0: o*=0.6
        return [o/(1+o), 1/(1+o)]
    cp3={'s':lambda c:[0.2,0.25,0.55],'g':lambda c:[0.3,0.7],'y':yeff}
    bn3=agrum_from_formulas(net3,cp3)
    check_formula('odds ratio, no findings', net3, bn3)
    check_formula('odds ratio y=yes', net3, bn3, {'y':{'kind':'hard','state':'yes'}}, {'y':'yes'})
    # relative risk
    net3.nodes['y'].effects['scale']='risk'; net3.touch_params(net3.nodes['y'])
    def yrr(cfg):
        p = base
        if cfg[0]<2: p*= [2.5,1.4][cfg[0]]
        if cfg[1]==0: p*=0.6
        p=min(p,1); return [p,1-p]
    cp3['y']=yrr; bn3=agrum_from_formulas(net3,cp3)
    check_formula('relative risk, no findings', net3, bn3)
    check_formula('relative risk do s=current', net3, bn3, {'s':{'kind':'do','state':'current'}}, {'s':'current'}, do={'s':'current'})
    # ref state changed to 'current'
    net3.nodes['y'].effects['scale']='odds'; net3.nodes['y'].effects['ref']={'s':'never'}
    net3.touch_params(net3.nodes['y'])
    cp3['y']=yeff; bn3=agrum_from_formulas(net3,cp3)
    check_formula('odds ratio explicit ref never', net3, bn3)

    # do on a node with descendants + evidence on descendant + parent
    net4=Network('do')
    net4.add_node('u',states=['a','b'],cpt=[0.3,0.7])
    net4.add_node('x',states=['a','b','c'],parents=['u'],cpt=[[0.6,0.3,0.1],[0.1,0.2,0.7]])
    net4.add_node('z',states=['a','b'],parents=['x','u'],cpt=[[[0.9,0.1],[0.5,0.5]],[[0.4,0.6],[0.2,0.8]],[[0.3,0.7],[0.05,0.95]]])
    cp4={'u':lambda c:[0.3,0.7],'x':lambda c:[[0.6,0.3,0.1],[0.1,0.2,0.7]][c[0]],'z':lambda c:[[[0.9,0.1],[0.5,0.5]],[[0.4,0.6],[0.2,0.8]],[[0.3,0.7],[0.05,0.95]]][c[0]][c[1]]}
    bn4=agrum_from_formulas(net4,cp4)
    check_formula('do x=b, z=a', net4, bn4, {'x':{'kind':'do','state':'b'},'z':{'kind':'hard','state':'a'}}, {'x':'b','z':'a'}, do={'x':'b'})
    check_formula('soft x', net4, bn4, {'x':{'kind':'soft','likelihood':[0.2,0.5,1.0]}}, {'x':[0.2,0.5,1.0]})
    check_formula('soft x + hard z', net4, bn4, {'x':{'kind':'soft','likelihood':[0.2,0.5,1.0]},'z':{'kind':'hard','state':'b'}}, {'x':[0.2,0.5,1.0],'z':'b'})

    # ---- equation nodes: straight line, logistic and normal with ranges
    from dwm.core import definitions as D
    from dwm.core.model import DEF_EXPR
    probs = {"x": [0.3, 0.7], "dose": [0.5, 0.3, 0.2]}
    dose_value = [1.0, 2.0, 4.0]

    def eq_net(kind, states, ranges=None):
        net = Network("eq")
        net.add_node("x", states=["yes", "no"], cpt=probs["x"])
        net.add_node("dose", states=["low", "mid", "high"], cpt=probs["dose"])
        for st, v in zip(net.nodes["dose"].states, dose_value):
            st.value = v
        net.add_node("y", states=states, parents=["x", "dose"])
        if ranges:
            for st, (lo, hi) in zip(net.nodes["y"].states, ranges):
                st.lo, st.hi = lo, hi
        spec = {"kind": kind, "intercept": {"additive": 0.05, "logistic": -3.0, "linear": 20.0}[kind], "sd": 15.0,
                "terms": [{"parent": "x", "state": None, "coef": {"additive": 0.2, "logistic": 1.1, "linear": 12.0}[kind]},
                          {"parent": "dose", "state": None, "coef": {"additive": 0.21, "logistic": 0.4, "linear": 9.0}[kind]}]}
        n = net.nodes["y"]
        n.def_type, n.expression = DEF_EXPR, D.regression_formula(spec)
        net.touch_params(n)
        return net, spec

    def score(spec, cfg):
        return spec["intercept"] + spec["terms"][0]["coef"] * (1.0 if cfg[0] == 0 else 0.0) \
            + spec["terms"][1]["coef"] * dose_value[cfg[1]]
    roots = {"x": lambda c: probs["x"], "dose": lambda c: probs["dose"]}
    net, spec = eq_net("additive", ["yes", "no"])
    f = lambda c: (lambda p: [p, 1 - p])(min(1.0, max(0.0, score(spec, c))))            # noqa: E731
    bn = agrum_from_formulas(net, {**roots, "y": f})
    check_formula("equation, straight line (held between 0 and 1), no findings", net, bn)
    check_formula("equation, straight line, y = yes", net, bn, {"y": {"kind": "hard", "state": "yes"}}, {"y": "yes"})
    net, spec = eq_net("logistic", ["yes", "no"])
    f = lambda c: (lambda p: [p, 1 - p])(1.0 / (1.0 + math.exp(-score(spec, c))))       # noqa: E731
    bn = agrum_from_formulas(net, {**roots, "y": f})
    check_formula("equation, logistic, no findings", net, bn)
    check_formula("equation, logistic, y = no", net, bn, {"y": {"kind": "hard", "state": "no"}}, {"y": "no"})
    net, spec = eq_net("linear", ["low", "mid", "high"], [(0, 30), (30, 60), (60, 120)])

    def cdf(x):
        return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))

    def normal_bins(c):                 # below the lowest range counts as the lowest state, above the highest as the highest
        m = score(spec, c)
        a, b = cdf((30 - m) / 15.0), cdf((60 - m) / 15.0)
        return [a, b - a, 1 - b]
    bn = agrum_from_formulas(net, {**roots, "y": normal_bins})
    check_formula("equation, normal with ranges, no findings", net, bn)
    check_formula("equation, normal with ranges, y = high", net, bn, {"y": {"kind": "hard", "state": "high"}}, {"y": "high"})


# ---------------------------------------------------------------- 6. time steps against counting every case
def time_steps_by_brute_force():
    """A small network with time steps, written out by this program and calculated, against adding up
    every possible history by hand (no other program, no junction tree: plain sums over all cases)."""
    rng = np.random.default_rng(3)

    def rnd(*shape):
        t = rng.random(shape) + 0.05
        return t / t.sum(-1, keepdims=True)
    net = Network("t")
    PF = rnd(2)
    net.add_node("F", states=["f0", "f1"], cpt=PF)
    PX0 = rnd(2, 3)
    net.add_node("X", states=["a", "b", "c"], parents=["F"], cpt=PX0)
    PZ = rnd(3, 2)
    net.add_node("Z", states=["z0", "z1"], parents=["X"], cpt=PZ)
    PY0 = rnd(3, 2)
    net.add_node("Y", states=["y0", "y1"], parents=["X"], cpt=PY0)
    xn = TS.add_later_copy(net, "X")              # X at the next step depends on X now (carry-over) and on F
    net.add_arc("F", xn)
    assert net.nodes[xn].parents == ["X", "F"]
    PXn = rnd(3, 2, 3)
    net.set_table(xn, PXn)
    yn = TS.add_later_copy(net, "Y")              # Y next depends on Y now and on X of the same (next) step
    net.add_arc(xn, yn)
    assert net.nodes[yn].parents == ["Y", xn]
    PYn = rnd(2, 3, 2)
    net.set_table(yn, PYn)
    T = 4
    TS.set_time_settings(net, steps=T, findings=[{"node": "Z", "step": 1, "state": "z1"},
                                                 {"node": "Z", "step": 3, "state": "z0"},
                                                 {"node": "Y", "step": 2, "state": "y1"}])
    u, idx = TS.unroll(net)
    res = Engine(u).infer(u.evidence)
    post = {("X", s): np.zeros(3) for s in range(T)}
    post.update({("Z", s): np.zeros(2) for s in range(T)})
    post.update({("Y", s): np.zeros(2) for s in range(T)})
    post["F"] = np.zeros(2)
    tot = 0.0
    for f in range(2):
        for xs in itertools.product(range(3), repeat=T):
            for ys in itertools.product(range(2), repeat=T):
                for zs in itertools.product(range(2), repeat=T):
                    if zs[1] != 1 or zs[3] != 0 or ys[2] != 1:
                        continue
                    p = PF[f] * PX0[f, xs[0]] * PY0[xs[0], ys[0]]
                    for s in range(1, T):
                        p *= PXn[xs[s - 1], f, xs[s]] * PYn[ys[s - 1], xs[s], ys[s]]
                    for s in range(T):
                        p *= PZ[xs[s], zs[s]]
                    tot += p
                    post["F"][f] += p
                    for s in range(T):
                        post[("X", s)][xs[s]] += p
                        post[("Y", s)][ys[s]] += p
                        post[("Z", s)][zs[s]] += p
    d = 0.0
    for k, v in post.items():
        nid = "F" if k == "F" else idx[k]
        d = max(d, float(np.abs(res.marginals[nid] - v / tot).max()))
    d = max(d, abs(res.log_pe - math.log(tot)))
    worst["exact"] = max(worst["exact"], d)
    ok = d < 1e-9
    if not ok:
        failures.append("time steps by brute force")
    say(f"{'ok  ' if ok else 'FAIL'} 4 steps, carry-over and same-step arrows, 3 findings at steps: largest difference {d:.1e} "
        f"over {sum(len(v) for v in post.values())} numbers and the chance of the findings")


# ---------------------------------------------------------------- 7. sampled rare events: do the error bars hold?
def rare_events_sampled():
    """The sampler on chances of one in a million and less, 40 runs each, against the exact answer.
    A standard error that can be trusted puts about 1 run in 370 further than 3 of them away."""
    from dwm.core.sampling import SamplingRun
    rare = Network("rare")
    rare.add_node("rf", states=["yes", "no"], cpt=[0.01, 0.99])
    rare.add_node("d", states=["yes", "no"], parents=["rf"], cpt=[[1e-5, 1 - 1e-5], [1e-7, 1 - 1e-7]])
    rare.add_node("s", states=["yes", "no"], parents=["d"], cpt=[[0.9, 0.1], [0.001, 0.999]])
    rare.add_node("t", states=["yes", "no"], parents=["d"], cpt=[[0.8, 0.2], [0.01, 0.99]])
    rare.add_node("k", states=["yes", "no"], parents=["t"], cpt=[[0.7, 0.3], [0.2, 0.8]])
    cases = [("nothing", {}, None),
             ("s = yes, k = yes", {"s": {"state": "yes"}, "k": {"state": "yes"}}, None),
             ("k uncertain", {"k": {"kind": "soft", "likelihood": [0.9, 0.1]}}, None),
             ("k = yes, d a target", {"k": {"state": "yes"}}, {"d"})]
    for title, ev, targets in cases:
        exact = Engine(rare).infer(ev).marginals["d"][0]
        zs, rel = [], []
        for r in range(40):
            run = SamplingRun(rare, ev, rng=np.random.default_rng(500 + r), targets=targets)
            run.run(20000)
            p, se = run.marginal("d")
            zs.append(abs(p[0] - exact) / max(se[0], 1e-300))
            rel.append(abs(p[0] - exact) / exact)
        far = int(sum(z > 3 for z in zs))
        worst["sampled_z"] = max(worst["sampled_z"], float(np.median(zs)))
        ok = far <= 2 and float(np.median(zs)) < 1.5
        if not ok:
            failures.append("rare sampled " + title)
        say(f"{'ok  ' if ok else 'FAIL'} P(d = yes | {title}) = {exact:.3e}: 40 runs of 20,000 samples, {far} further than "
            f"3 standard errors off, typical error {100 * float(np.median(rel)):.1f}% of the answer")


if __name__ == "__main__":
    sys.exit(main())
