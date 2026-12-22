"""Working with data: updating the network from new cases, scoring it against cases,
batch answers for many records, and generating synthetic cases."""
from __future__ import annotations

import csv

import numpy as np

from .model import CHANCE, DEF_TABLE, UTILITY, ModelError, Network

MISSING = {"", "na", "n/a", "nan", "null", "none", "?", "*", "missing", "."}
TRUE_WORDS = {"1", "true", "t", "yes", "y", "present", "positive", "pos"}
FALSE_WORDS = {"0", "false", "f", "no", "n", "absent", "negative", "neg"}


def read_table(path: str, sheet: str | None = None):
    """Read a CSV, tab-separated or Excel (.xlsx) file -> (header, rows)."""
    from ..io.tabular import read_table as _read
    return _read(path, sheet)


def match_columns(net: Network, header: list[str]) -> dict[int, str]:
    """Column index -> node id, matching identifiers first, then display names."""
    by_name = {n.name.lower(): n.id for n in net.nodes.values()}
    by_id = {n.id.lower(): n.id for n in net.nodes.values()}
    out = {}
    for i, h in enumerate(header):
        k = h.strip().lower()
        nid = by_id.get(k) or by_name.get(k) or by_id.get(k.replace(" ", "_"))
        if nid and net.nodes[nid].kind != UTILITY:
            out[i] = nid
    return out


def encode_value(node, text) -> int:
    """State index for a cell, or -1 when missing / not understood."""
    s = str(text).strip()
    low = s.lower()
    if not low:
        return -1
    for i, st in enumerate(node.states):        # before "missing": a state may well be called "none"
        if low == st.name.lower() or (st.label and low == st.label.lower()):
            return i
    if low in MISSING:
        return -1
    try:
        v = float(s)
    except ValueError:
        v = None
    if v is not None:
        for i, st in enumerate(node.states):
            if st.lo is not None and st.hi is not None and float(st.lo) <= v < float(st.hi):
                return i
        for i, st in enumerate(node.states):
            if st.value is not None and float(st.value) == v:
                return i
    if node.n == 2 and (low in TRUE_WORDS or low in FALSE_WORDS):
        no = _no_state(node)
        return (1 - no) if low in TRUE_WORDS else no
    return -1


def _no_state(node) -> int:
    """Which of two states means "no": the one whose name says so, else the last."""
    def says(st, words):
        return any((t or "").strip().lower() in words for t in (st.name, st.label))
    for i, st in enumerate(node.states):
        if says(st, FALSE_WORDS):
            return i
    return 1 if not says(node.states[1], TRUE_WORDS) else 0


def encode(net: Network, header, rows, mapping=None) -> dict[str, np.ndarray]:
    mapping = mapping if mapping is not None else match_columns(net, header)
    data = {}
    for col, nid in mapping.items():
        node = net.nodes[nid]
        cache = {}
        arr = np.empty(len(rows), dtype=np.int64)
        for r, row in enumerate(rows):
            cell = row[col] if col < len(row) else ""
            if cell not in cache:
                cache[cell] = encode_value(node, cell)
            arr[r] = cache[cell]
        data[nid] = arr
    return data


def _case_evidence(net, data, r, skip=()):
    ev = {}
    for nid, arr in data.items():
        if nid in skip:
            continue
        i = int(arr[r])
        if i >= 0:
            ev[nid] = {"kind": "hard", "state": net.nodes[nid].states[i].name}
    return ev


def update_from_data(net: Network, data: dict[str, np.ndarray], nodes=None, prior_weight: float = 20.0,
                     use_incomplete: bool = True, max_iter: int = 15, locked=(), progress=None) -> dict:
    """Blend new cases into the tables. Nothing is applied: returns a proposal
    {node: {"old", "new", "counts", "n"}} to review and pass to `apply_update`.

    Each column of a table is treated as prior knowledge worth `prior_weight` cases.
    Rows with missing values are used through expectation-maximization when `use_incomplete`."""
    n_rows = len(next(iter(data.values()))) if data else 0
    ids = [i for i in (nodes or net.nodes) if net.nodes[i].kind == CHANCE and net.nodes[i].def_type == DEF_TABLE
           and i in data and i not in locked]
    skipped = [i for i in (nodes or net.nodes) if net.nodes[i].kind == CHANCE and i in data and i not in ids]
    prop = {}
    complete, incomplete_rows = {}, {}
    for nid in ids:
        n = net.nodes[nid]
        fam = n.parents + [nid]
        if any(p not in data for p in n.parents):
            mask = np.zeros(n_rows, dtype=bool)
        else:
            mask = np.ones(n_rows, dtype=bool)
            for f in fam:
                mask &= data[f] >= 0
        counts = np.zeros(n.table.shape)
        if mask.any():
            idx = tuple(data[f][mask] for f in fam)
            np.add.at(counts, idx, 1.0)
        complete[nid] = counts
        incomplete_rows[nid] = np.where(~mask & (data[nid] >= 0) if not all(p in data for p in n.parents)
                                        else ~mask)[0]
    originals = {nid: net.nodes[nid].table.copy() for nid in ids}

    def blend(nid, counts):
        old = originals[nid]
        return (prior_weight * old + counts) / (prior_weight + counts.sum(axis=-1, keepdims=True))

    need_em = use_incomplete and any(len(incomplete_rows[nid]) for nid in ids)
    if not need_em:
        for nid in ids:
            prop[nid] = {"old": originals[nid], "new": blend(nid, complete[nid]), "counts": complete[nid],
                         "n": float(complete[nid].sum())}
    else:
        work = net.copy()
        row_sets = {nid: {int(x) for x in rows} for nid, rows in incomplete_rows.items()}
        rows_needed = sorted({int(r) for nid in ids for r in incomplete_rows[nid]})
        expected = {nid: complete[nid].copy() for nid in ids}
        for it in range(max_iter):
            expected = {nid: complete[nid].copy() for nid in ids}
            eng = work.engine()
            for k, r in enumerate(rows_needed):
                ev = _case_evidence(work, data, r)
                res = eng.infer(ev)
                if res.error or res._comp is None:
                    continue
                for nid in ids:
                    if r in row_sets[nid]:
                        fam = res.family(nid)
                        if fam is not None:
                            expected[nid] += fam
                if progress and k % 50 == 0 and progress(it * len(rows_needed) + k, max_iter * len(rows_needed)) is False:
                    break
            delta = 0.0
            for nid in ids:
                new = blend(nid, expected[nid])
                delta = max(delta, float(np.abs(new - work.nodes[nid].table).max()))
                work.nodes[nid].table = new
            work.touch_params()
            if delta < 1e-4:
                break
        for nid in ids:
            prop[nid] = {"old": originals[nid], "new": work.nodes[nid].table.copy(), "counts": expected[nid],
                         "n": float(expected[nid].sum())}
    prop["_skipped"] = skipped
    prop["_rows"] = n_rows
    return prop


def family_fit(net: Network, data: dict[str, np.ndarray], proposal: dict, nodes=None):
    """How well the tables predict the recorded values, before and after a proposed update.

    Returns (before, after, count): the typical probability (geometric mean) that the tables gave to each
    recorded value, given its recorded parents, and how many values that covers. Only rows where the node
    and all of its parents are recorded count. None when there is nothing to compare."""
    before = after = 0.0
    m = 0
    for nid, p in proposal.items():
        if nid.startswith("_") or (nodes is not None and nid not in nodes):
            continue
        n = net.nodes[nid]
        fam = n.parents + [nid]
        if any(f not in data for f in fam):
            continue
        mask = np.ones(len(data[nid]), dtype=bool)
        for f in fam:
            mask &= data[f] >= 0
        if not mask.any():
            continue
        idx = tuple(data[f][mask] for f in fam)
        before += float(np.log(np.clip(np.asarray(p["old"], dtype=float)[idx], 1e-12, 1.0)).sum())
        after += float(np.log(np.clip(np.asarray(p["new"], dtype=float)[idx], 1e-12, 1.0)).sum())
        m += int(mask.sum())
    if not m:
        return None
    return float(np.exp(before / m)), float(np.exp(after / m)), m


def apply_update(net: Network, proposal: dict, nodes=None):
    for nid, p in proposal.items():
        if nid.startswith("_") or (nodes is not None and nid not in nodes):
            continue
        net.nodes[nid].table = np.array(p["new"], dtype=float)
        if net.nodes[nid].basis == "not known":
            net.nodes[nid].basis = "worked out"
        net.touch_params(net.nodes[nid])


def score_cases(net: Network, data: dict[str, np.ndarray], target: str, state=None, progress=None) -> dict:
    """Hide the target in every case, predict it from the rest, and compare with the truth."""
    t = net.nodes[target]
    if target not in data:
        raise ModelError(f"The data has no column for {t.name}")
    truth = data[target]
    rows = np.where(truth >= 0)[0]
    si = t.state_index(state) if state is not None else 0
    eng = net.engine()
    probs = np.zeros((len(rows), t.n))
    for k, r in enumerate(rows):
        res = eng.infer(_case_evidence(net, data, int(r), skip=(target,)))
        probs[k] = res[target] if not res.error else np.full(t.n, 1.0 / t.n)
        if progress and k % 50 == 0 and progress(k, len(rows)) is False:
            break
    told = ~np.isnan(probs).any(axis=1)
    if len(rows) and not told.any():
        raise ModelError(f"{t.name} is not known for any of these cases: the network still lacks numbers it needs.")
    rows, probs = rows[told], probs[told]
    y = truth[rows]
    pred = probs.argmax(axis=1)
    conf = np.zeros((t.n, t.n), dtype=int)
    np.add.at(conf, (y, pred), 1)
    p_true = np.clip(probs[np.arange(len(y)), y], 1e-12, 1)
    onehot = np.eye(t.n)[y]
    out = {"n": int(len(rows)), "accuracy": float((pred == y).mean()) if len(y) else float("nan"),
           "log_loss": float(-np.log(p_true).mean()) if len(y) else float("nan"),
           "brier": float(((probs - onehot) ** 2).sum(axis=1).mean()) if len(y) else float("nan"),
           "confusion": conf, "states": t.state_names, "probs": probs, "truth": y, "state": t.states[si].name}
    ps = probs[:, si]
    is_pos = (y == si)
    bins = []
    edges = np.linspace(0, 1, 11)
    for a, b in zip(edges[:-1], edges[1:]):
        m = (ps >= a) & (ps < b if b < 1 else ps <= b)
        if m.any():
            bins.append({"lo": float(a), "hi": float(b), "n": int(m.sum()), "predicted": float(ps[m].mean()),
                         "observed": float(is_pos[m].mean())})
    out["calibration"] = bins
    npos, nneg = int(is_pos.sum()), int((~is_pos).sum())
    if npos and nneg:
        order = np.argsort(ps)
        ranks = np.empty(len(ps))
        ranks[order] = np.arange(1, len(ps) + 1)
        # average ranks for ties
        _, inv, cnt = np.unique(ps, return_inverse=True, return_counts=True)
        sums = np.bincount(inv, weights=ranks)
        ranks = (sums / cnt)[inv]
        out["auc"] = float((ranks[is_pos].sum() - npos * (npos + 1) / 2) / (npos * nneg))
    else:
        out["auc"] = float("nan")
    return out


def batch_infer(net: Network, data: dict[str, np.ndarray], targets: list[str], progress=None):
    """Posterior of each target for every case -> (header, rows)."""
    n_rows = len(next(iter(data.values()))) if data else 0
    header = []
    for t in targets:
        header += [f"P({t}={s})" for s in net.nodes[t].state_names]
    eng = net.engine()
    out = []
    for r in range(n_rows):
        res = eng.infer(_case_evidence(net, data, r, skip=targets))
        row = []
        for t in targets:
            row += [float(x) for x in res[t]]
        out.append(row)
        if progress and r % 50 == 0 and progress(r, n_rows) is False:
            break
    return header, out


def generate_cases(net: Network, m: int, seed: int | None = None, missing: float = 0.0):
    """Synthetic cases sampled from the network -> (header, rows of state names)."""
    rng = np.random.default_rng(seed)
    S = net.engine().sample_cases(m, rng)
    ids = [i for i in net.nodes if i in S]
    cols = []
    for i in ids:
        names = np.array(net.nodes[i].state_names, dtype=object)
        col = names[S[i]]
        if missing > 0:
            col = np.where(rng.random(m) < missing, "", col)
        cols.append(col)
    rows = [list(r) for r in zip(*cols)] if cols else []
    return ids, rows


def write_table(path: str, header, rows):
    # utf-8 with a byte-order mark, so that Excel shows accented letters correctly
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
