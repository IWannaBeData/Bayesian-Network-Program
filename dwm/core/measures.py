"""Turning reported measures (OR, RR, sensitivity, specificity, LR ...) into probabilities.

The reported measure is never changed: these helpers only produce the numbers a table needs,
and the interface marks those numbers as derived from the source."""
from __future__ import annotations

import math
import re


def parse_number(text) -> float | None:
    """'0.28', '28%', '1,234', ' 1.37 ' -> float; anything else -> None."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    s = str(text).strip()
    if re.fullmatch(r"[^\d]*(0|\d+),(\d{1,2}|\d{4,})\D*|[^\d]*0,\d+\D*", s) and "." not in s:
        s = s.replace(",", ".")                 # 1,37 as written in much of Europe, not 137
    s = s.replace(",", "")
    if not s:
        return None
    pct = s.endswith("%")
    m = re.match(r"^[<>=~\s]*(-?\d+(?:\.\d+)?(?:[eE]-?\d+)?)", s.rstrip("%"))
    if not m:
        return None
    v = float(m.group(1))
    return v / 100 if pct else v


def parse_probability(text) -> float | None:
    v = parse_number(text)
    if v is None:
        return None
    if isinstance(text, str) and "%" in text:
        return v
    return v / 100 if 1 < v <= 100 else v


def odds(p: float) -> float:
    p = min(1 - 1e-12, max(1e-12, p))
    return p / (1 - p)


def from_odds(o: float) -> float:
    return o / (1 + o)


def apply_or(baseline: float, odds_ratio: float) -> float:
    """Risk in the exposed group from the unexposed risk and an odds ratio."""
    return from_odds(odds(baseline) * odds_ratio)


def apply_rr(baseline: float, rr: float) -> float:
    return min(1.0, max(0.0, baseline * rr))


def baseline_from_overall(overall: float, exposure_prev: float, ratio: float, kind: str = "OR") -> float:
    """Risk in the unexposed, given the overall risk in the population, how common the exposure is,
    and the OR or RR. Solves overall = pe * p1 + (1 - pe) * p0."""
    pe = exposure_prev
    if kind.upper() in ("RR", "HR"):
        return overall / (1 + pe * (ratio - 1))
    lo, hi = 0.0, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2
        val = pe * apply_or(mid, ratio) + (1 - pe) * mid
        if val < overall:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def test_table(sensitivity: float, specificity: float):
    """Table for a test node whose parent is the condition (yes, no): rows positive / negative."""
    return [[sensitivity, 1 - sensitivity], [1 - specificity, specificity]]


def sens_spec_from_lr(lr_pos: float, lr_neg: float):
    spec = (lr_pos - 1) / (lr_pos - lr_neg)
    sens = lr_pos * (1 - spec)
    return sens, spec


def wilson_interval(events: float, total: float, z: float = 1.96):
    if total <= 0:
        return None
    p = events / total
    den = 1 + z * z / total
    center = (p + z * z / (2 * total)) / den
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / den
    return max(0.0, center - half), min(1.0, center + half)


def posterior_from_lr(prior: float, lr: float) -> float:
    return from_odds(odds(prior) * lr)
