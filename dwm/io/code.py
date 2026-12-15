"""Export the network as code: a standalone Python script, a pgmpy script, or an R (bnlearn) script."""
from __future__ import annotations

import datetime
import json

import numpy as np

from ..core.model import CHANCE, Network
from .common import state_idents, table_of

_ENGINE = r'''

def _factors(evidence, soft):
    """One factor per node: (list of variables, array)."""
    fs = []
    for name in ORDER:
        node = NODES[name]
        arr = np.array(node["cpt"], dtype=float).reshape([len(NODES[p]["states"]) for p in node["parents"]]
                                                         + [len(node["states"])])
        fs.append((node["parents"] + [name], arr))
    for name, state in (evidence or {}).items():
        like = np.zeros(len(NODES[name]["states"]))
        like[NODES[name]["states"].index(state)] = 1.0
        fs.append(([name], like))
    for name, like in (soft or {}).items():
        states = NODES[name]["states"]
        vec = np.array([like.get(s, 0.0) for s in states]) if isinstance(like, dict) else np.array(like, dtype=float)
        fs.append(([name], vec))
    return fs


def _multiply(f, g):
    fv, fa = f
    gv, ga = g
    allv = fv + [v for v in gv if v not in fv]
    letters = {v: i for i, v in enumerate(allv)}
    return allv, np.einsum(fa, [letters[v] for v in fv], ga, [letters[v] for v in gv], [letters[v] for v in allv])


def _sum_out(f, var):
    fv, fa = f
    k = fv.index(var)
    return fv[:k] + fv[k + 1:], fa.sum(axis=k)


def _relevant(targets, observed):
    keep, stack = set(), list(targets) + list(observed)
    while stack:
        v = stack.pop()
        if v not in keep:
            keep.add(v)
            stack.extend(NODES[v]["parents"])
    return keep


def query(target=None, evidence=None, soft=None):
    """Posterior probabilities.

    query("x")                      -> {state: probability} for node x
    query("x", {"a": "yes"})        -> the same, given a = yes
    query(None, {...})              -> a dict for every node
    soft={"t": {"pos": 0.8, "neg": 0.2}} adds uncertain (likelihood) evidence.
    """
    if target is None:
        return {name: query(name, evidence, soft) for name in ORDER}
    observed = set(evidence or {}) | set(soft or {})
    keep = _relevant([target], observed)
    fs = [f for f in _factors(evidence, soft) if f[0][-1] in keep and all(v in keep for v in f[0])]
    hidden = [v for v in keep if v != target]
    while hidden:
        # eliminate the variable that creates the smallest table next
        def cost(v):
            scope = set()
            for fv, _ in fs:
                if v in fv:
                    scope |= set(fv)
            return np.prod([len(NODES[s]["states"]) for s in scope]) if scope else 1
        v = min(hidden, key=cost)
        hidden.remove(v)
        mine = [f for f in fs if v in f[0]]
        if not mine:
            continue
        fs = [f for f in fs if v not in f[0]]
        prod = mine[0]
        for f in mine[1:]:
            prod = _multiply(prod, f)
        fs.append(_sum_out(prod, v))
    out = None
    for f in fs:
        out = f if out is None else _multiply(out, f)
    vec = out[1] / out[1].sum()
    return dict(zip(NODES[target]["states"], (float(x) for x in vec)))


if __name__ == "__main__":
    for name, dist in query().items():
        print(f"{NODES[name]['name']:<40s}", "  ".join(f"{s}={p:.4f}" for s, p in dist.items()))
'''


def _chance_tables(net: Network, notes: list):
    ids = [i for i in net.topological_order() if net.nodes[i].kind == CHANCE]
    if len(ids) != len(net.nodes):
        notes.append("Decision and utility nodes were left out of the code export.")
    out = {}
    for i in ids:
        n = net.nodes[i]
        if any(net.nodes[p].kind != CHANCE for p in n.parents):
            notes.append(f"{n.name}: depends on a decision node; left out.")
            continue
        t = table_of(net, n, notes)
        if t is not None:
            out[i] = t
    return out


def python_source(net: Network, notes: list | None = None) -> str:
    notes = notes if notes is not None else []
    tabs = _chance_tables(net, notes)
    nodes = {}
    for i, t in tabs.items():
        n = net.nodes[i]
        d = {"name": n.name, "states": n.state_names, "parents": [p for p in n.parents if p in tabs],
             "cpt": np.round(t, 12).tolist()}
        if n.description:
            d["description"] = n.description
        if n.sources:
            d["sources"] = [s.to_dict() for s in n.sources]
        if n.custom:
            d["custom"] = n.custom
        if n.icd10:
            d["icd10"] = n.icd10
        nodes[i] = d
    arcs = [a.to_dict() for a in net.arcs.values() if a.sources or a.description or not a.used]
    head = (f'"""{net.name}\n\nBayesian network exported from OSBayN (Open Source Bayesian Network) on '
            f'{datetime.date.today().isoformat()}.\nStandalone: needs only NumPy.\n\n'
            '    from this_file import query\n    query("node_id", {"other_node": "state"})\n\n'
            'NODES holds every node: its states, parents, probability table (one axis per parent, in order,\n'
            'then the node\'s own states) and the sources embedded in it.\n"""\n'
            "import numpy as np\n\n")
    body = "NODES = " + _pyrepr(nodes) + "\n\nORDER = " + json.dumps(list(tabs)) + "   # parents before children\n"
    if arcs:
        body += "\n# arrows that carry sources, notes or are reference-only\nARCS = " + _pyrepr(arcs) + "\n"
    return head + body + _ENGINE


def _pyrepr(obj) -> str:
    txt = json.dumps(obj, ensure_ascii=False, indent=1)
    return txt.replace(": true", ": True").replace(": false", ": False").replace(": null", ": None")


def save_python(net: Network, path: str) -> list[str]:
    notes: list[str] = []
    with open(path, "w", encoding="utf-8") as f:
        f.write(python_source(net, notes))
    return notes


def pgmpy_source(net: Network, notes: list | None = None) -> str:
    notes = notes if notes is not None else []
    tabs = _chance_tables(net, notes)
    lines = [f'"""{net.name}: pgmpy version, exported from OSBayN (Open Source Bayesian Network) on '
             f'{datetime.date.today().isoformat()}.\n\nNeeds: pip install pgmpy\n"""',
             "try:", "    from pgmpy.models import DiscreteBayesianNetwork as BayesNet",
             "except ImportError:            # older pgmpy", "    from pgmpy.models import BayesianNetwork as BayesNet",
             "from pgmpy.factors.discrete import TabularCPD", "from pgmpy.inference import VariableElimination", "",
             "model = BayesNet()", f"model.add_nodes_from({json.dumps(list(tabs))})"]
    edges = [(p, i) for i in tabs for p in net.nodes[i].parents if p in tabs]
    lines.append("model.add_edges_from([" + ", ".join(f'("{p}", "{c}")' for p, c in edges) + "])")
    lines.append("")
    for i, t in tabs.items():
        n = net.nodes[i]
        pars = [p for p in n.parents if p in tabs]
        vals = np.round(t.reshape(-1, n.n).T, 12).tolist()
        names = {i: n.state_names}
        names.update({p: net.nodes[p].state_names for p in pars})
        args = [f'"{i}"', str(n.n), json.dumps(vals)]
        if pars:
            args += [f"evidence={json.dumps(pars)}", f"evidence_card={[net.nodes[p].n for p in pars]}"]
        args.append(f"state_names={json.dumps(names, ensure_ascii=False)}")
        lines.append(f"model.add_cpds(TabularCPD({', '.join(args)}))")
    lines += ["", "assert model.check_model()", "infer = VariableElimination(model)", "",
              'if __name__ == "__main__":', "    for node in model.nodes():",
              "        print(infer.query([node], show_progress=False))", ""]
    return "\n".join(lines)


def save_pgmpy(net: Network, path: str) -> list[str]:
    notes: list[str] = []
    with open(path, "w", encoding="utf-8") as f:
        f.write(pgmpy_source(net, notes))
    return notes


def r_source(net: Network, notes: list | None = None) -> str:
    notes = notes if notes is not None else []
    tabs = _chance_tables(net, notes)
    sid = {i: state_idents(net.nodes[i]) for i in tabs}
    model = "".join(f"[{i}" + ("|" + ":".join(p for p in net.nodes[i].parents if p in tabs)
                               if any(p in tabs for p in net.nodes[i].parents) else "") + "]" for i in tabs)
    lines = [f"# {net.name}: bnlearn version, exported from OSBayN (Open Source Bayesian Network) on "
             f"{datetime.date.today().isoformat()}", "# Needs: install.packages(\"bnlearn\")  (gRain for exact queries)",
             "library(bnlearn)", "", f'dag <- model2network("{model}")', ""]

    def rvec(xs):
        return "c(" + ", ".join(f'"{x}"' for x in xs) + ")"
    for i, t in tabs.items():
        n = net.nodes[i]
        pars = [p for p in n.parents if p in tabs]
        a = np.moveaxis(t, -1, 0)                  # child first, then parents
        vals = ", ".join(repr(round(float(x), 12)) for x in a.ravel(order="F"))
        dims = [n.n] + [net.nodes[p].n for p in pars]
        dn = ", ".join(f"{v} = {rvec(sid[v])}" for v in [i] + pars)
        lines.append(f"cpt_{i} <- array(c({vals}), dim = c({', '.join(map(str, dims))}), dimnames = list({dn}))")
    lines += ["", "fit <- custom.fit(dag, dist = list(" + ", ".join(f"{i} = cpt_{i}" for i in tabs) + "))", "",
              "# Exact queries with gRain:",
              "# library(gRain)", "# jt <- compile(as.grain(fit))",
              "# querygrain(setEvidence(jt, nodes = \"some_node\", states = \"yes\"), nodes = \"other_node\")", ""]
    return "\n".join(lines)


def save_r(net: Network, path: str) -> list[str]:
    notes: list[str] = []
    with open(path, "w", encoding="utf-8") as f:
        f.write(r_source(net, notes))
    return notes
