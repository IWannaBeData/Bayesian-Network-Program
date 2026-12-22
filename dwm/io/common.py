"""Helpers shared by the format readers and writers."""
from __future__ import annotations

import re

import numpy as np

from ..core import definitions as D
from ..core.model import CHANCE, ModelError, Network


def ident(text: str, taken: set | None = None, maxlen: int = 0) -> str:
    """An identifier other programs accept (letters, digits, underscore; starts with a letter)."""
    s = re.sub(r"[^A-Za-z0-9_]", "_", str(text))
    if not s or not s[0].isalpha():
        s = "s" + s if s and s[0].isdigit() else "x_" + s
    if maxlen:
        s = s[:maxlen]
    if taken is not None:
        base, i = s, 2
        while s in taken:
            suffix = f"_{i}"
            s = (base[:maxlen - len(suffix)] if maxlen else base) + suffix
            i += 1
        taken.add(s)
    return s


def state_idents(node, maxlen: int = 0) -> list[str]:
    taken: set = set()
    return [ident(s.name, taken, maxlen) for s in node.states]


def table_of(net: Network, n, notes: list, what: str = "table"):
    """Full table of a chance node for export, or None (with a note) if it is too large."""
    try:
        return D.full_cpt(net, n)
    except ModelError as e:
        notes.append(f"{n.name}: left out of the export ({e}).")
        return None


def tokenize(text: str, line_comments=("%", "//")):
    """Tokens for brace-structured formats (Hugin, Netica, BIF): words, numbers, strings, punctuation."""
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    out = []
    i, n = 0, len(text)
    punct = set("(){}[]=;|,:")
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
            continue
        hit = False
        for lc in line_comments:
            if text.startswith(lc, i):
                j = text.find("\n", i)
                i = n if j < 0 else j
                hit = True
                break
        if hit:
            continue
        if c == '"':
            j = i + 1
            buf = []
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n:
                    j += 1
                buf.append(text[j])
                j += 1
            out.append(("str", "".join(buf)))
            i = j + 1
            continue
        if c in punct:
            out.append(("p", c))
            i += 1
            continue
        j = i
        while j < n and not text[j].isspace() and text[j] not in punct and text[j] != '"':
            j += 1
        out.append(("w", text[i:j]))
        i = j
    return out


def is_number(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


def finish_import(net: Network, warnings: list[str]):
    """Common clean-up after reading a foreign file."""
    for name in net.settle_tables():
        warnings.append(f"{name}: a table cannot hold this many arrows, so it is defined by ratios now, without numbers.")
    for n in net.nodes.values():
        if n.kind == CHANCE and n.table is not None:
            s = n.table.sum(axis=-1)
            if np.any(np.abs(s - 1) > 1e-4):
                warnings.append(f"{n.name}: some columns did not add up to 1 and were rescaled.")
                from ..core.model import normalize_rows
                n.table = normalize_rows(n.table)
    if all(n.x == 0 and n.y == 0 for n in net.nodes.values()) and net.nodes:
        from ..core.layout import auto_layout
        auto_layout(net)
    net.import_warnings = warnings
    net.touch_structure()
    return net
