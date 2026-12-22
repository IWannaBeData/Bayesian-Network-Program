"""Read what is typed in the search box: "hemoglobin 9.5", "diabetes yes", "age 63, smoker no"."""
from __future__ import annotations

import re

from .model import CHANCE, DECISION, Network

YES = {"yes", "y", "true", "present", "positive", "pos", "+", "has", "on"}
NO = {"no", "n", "false", "absent", "negative", "neg", "-", "none", "without", "off"}
_NUMBER = re.compile(r"^([-+]?\d+(?:\.\d+)?)([^\d\s].*)?$")


def _words(text) -> list[str]:
    return str(text or "").lower().replace("=", " ").replace("_", " ").split()


def nodes_named(net: Network, text: str, limit: int = 40) -> list:
    """The nodes whose name, identifier or code holds every word, the best match first."""
    q = _words(text)
    if not q:
        return []
    whole = " ".join(q)
    hits = []
    for n in net.nodes.values():
        name = n.name.lower()
        head = f"{name} {n.id.lower()} {n.id.lower().replace('_', ' ')} {n.icd10.lower()}"
        if all(w in head for w in q):
            hits.append(((name != whole and n.id.lower() != whole.replace(" ", "_"), not name.startswith(whole),
                          not name.startswith(q[0]), len(n.name), name), n))
    hits.sort(key=lambda h: h[0])
    return [n for _k, n in hits[:limit]]


def state_named(n, text: str) -> int | None:
    """The state a word stands for: its name, its label, the start of only one of them, or a plain yes or no."""
    t = " ".join(_words(text))
    if not t:
        return None
    names = [[" ".join(_words(s.name)), " ".join(_words(s.label))] for s in n.states]
    for i, both in enumerate(names):
        if t in both:
            return i
    for group in (YES, NO):
        if t in group:
            hit = [i for i, both in enumerate(names) if any(x in group for x in both)]
            return hit[0] if len(hit) == 1 else None
    if len(t) < 3:
        return None
    hit = [i for i, both in enumerate(names) if any(x.startswith(t) for x in both)]
    return hit[0] if len(hit) == 1 else None


def _numeric(n) -> bool:
    return n.state_for(0.0) is not None


def read_one(net: Network, text: str, limit: int = 6) -> list[dict]:
    """What one phrase can mean, the best reading first: [{"node", "state": index or None, "value": number or None}]"""
    q = _words(text)
    out, seen = [], set()

    def add(n, state, value):
        if n.kind in (CHANCE, DECISION) and (n.id, state, value) not in seen and len(out) < limit:
            seen.add((n.id, state, value))
            out.append({"node": n, "state": state, "value": value})
    for cut in range(len(q) - 1, 0, -1):            # the shortest end that makes sense is the answer, the rest the name
        name, end = " ".join(q[:cut]), q[cut:]
        if len(end) > 4:
            break
        for n in nodes_named(net, name, 8):
            i = state_named(n, " ".join(end))
            if i is not None:
                add(n, i, None)
                continue
            m = _NUMBER.match(end[0].replace(",", ""))
            unit = " ".join([m.group(2) or ""] + end[1:]).strip() if m else ""
            if m and _numeric(n) and (not unit or " ".join(_words(n.unit)).startswith(unit)):
                add(n, None, float(m.group(1)))
    return out


def read(net: Network, text: str) -> list[list[dict]]:
    """Every phrase between commas or semicolons, each with its readings (empty when it says nothing to set)."""
    parts = [p for p in re.split(r"[;\n]|,(?!\d)", str(text or "")) if p.strip()]
    return [read_one(net, p) for p in parts]


def words_for(hit: dict) -> str:
    """"Hemoglobin = 9.5 g/dL" """
    n = hit["node"]
    if hit["value"] is not None:
        return f"{n.name} = {hit['value']:g}" + (f" {n.unit}" if n.unit else "")
    s = n.states[hit["state"]]
    return f"{n.name} = {s.label or s.name}"
