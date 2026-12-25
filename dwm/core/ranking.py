"""Which study comes first when several report on the same thing.

The person decides: a list of criteria, in the order they matter, kept in the network's settings. Studies are
compared by the first criterion; only a tie there is settled by the next one, and so on. A study without that
piece of information comes after those that have it. "My rank" on a study (1 = first) beats everything.

Ranking only sorts. It never changes a number in the model."""
from __future__ import annotations

from functools import lru_cache

import re

from .measures import parse_number

CRITERIA = {
    "corrections": ("Corrections/retractions", "retracted papers last"),
    "article_type": ("Article type", "in the order of your list of types"),
    "year": ("Publication year", "newest first"),
    "impact_factor": ("Journal impact factor", "highest first"),
    "citations": ("Number of citations", "most cited first"),
    "sample_size": ("Sample size", "largest first"),
}
DEFAULT_ORDER = ["corrections", "impact_factor", "year", "citations", "article_type", "sample_size"]
DEFAULT_OFF = ["sample_size"]
DEFAULT_TYPES = ["Systematic review and meta-analysis", "Meta-analysis", "Systematic review", "Randomized trial",
                 "Cohort", "Case-control", "Cross-sectional", "Survey", "Registry", "Case series", "Case report",
                 "Narrative review", "Guideline", "Expert opinion"]

CORRECTIONS = ["", "None found", "Corrected", "Expression of concern", "Retracted"]
_CORRECTION_LEVEL = {"None found": 0, "Corrected": 1, "Expression of concern": 2, "Retracted": 3}


def correction_state(text) -> str:
    """One of CORRECTIONS from what was typed ("retracted 2021" -> Retracted). "" when it says nothing clear."""
    t = " ".join(re.sub(r"[^a-z]+", " ", str(text or "").lower()).split())
    if not t:
        return ""
    if re.match(r"(no|none|not|never|clean|nothing|without)\b", t):
        return "None found" if not re.search(r"\b(checked|sure|known|assessed|searched)\b", t) else ""
    if "retract" in t or "withdrawn" in t:
        return "Retracted"
    if "concern" in t:
        return "Expression of concern"
    if re.search(r"correct|errat|corrig|amend", t):
        return "Corrected"
    return ""


def is_retracted(source) -> bool:
    return correction_state(source.corrections) == "Retracted"


def number(text):
    """A plain number from a field ("12.3", "1,204"), else None."""
    v = parse_number(text)
    return v if v is not None and v == v else None


@lru_cache(maxsize=4096)
def _words(text) -> list[str]:
    t = str(text or "").lower().replace("randomis", "randomiz").replace("metaanal", "meta anal")
    t = re.sub(r"\b(rct|randomized controlled trial|randomized clinical trial)\b", "randomized trial", t)
    return [w for w in re.sub(r"[^\w]+", " ", t).split() if w not in ("and", "with", "of", "the", "a", "study", "studies")]


def together(line) -> list[str]:
    """The article types on one line of the list: "Trial; Cohort" puts both on the same step."""
    return [t for t in (" ".join(p.split()) for p in str(line or "").split(";")) if t]


def type_place(text, types) -> int | None:
    """Where a study's article type stands in the list: the first line with a type whose words all occur in it."""
    return _type_place(str(text or ""), tuple(types))


@lru_cache(maxsize=4096)            # a big library asks this of tens of thousands of studies, with few different answers
def _type_place(text: str, types: tuple) -> int | None:
    have = _words(text)
    if not have:
        return None
    lines = [[_words(t) for t in together(line)] for line in types]
    for i, line in enumerate(lines):            # the very same words settle it
        if have in line:
            return i
    for i, line in enumerate(lines):
        for want in line:
            if want and all(w in have for w in want) and not (
                    want[0] in have and have.index(want[0]) > 0 and have[have.index(want[0]) - 1] in ("non", "not", "un")):
                return i
    return None


def settings(net) -> dict:
    """{"order": [criteria in use], "off": [criteria not in use], "types": [article types, best first, one or more on a line]}"""
    d = net.settings.get("ranking") if net is not None else None
    d = d if isinstance(d, dict) else {}
    order = [k for k in dict.fromkeys(d.get("order") or []) if k in CRITERIA] if "order" in d else \
        [k for k in DEFAULT_ORDER if k not in DEFAULT_OFF]
    off = [k for k in CRITERIA if k not in order]
    types = [str(t).strip() for t in d.get("types") or [] if str(t).strip()] if "types" in d else list(DEFAULT_TYPES)
    return {"order": order, "off": off, "types": list(dict.fromkeys(types))}


def type_names(net) -> list[str]:
    """Every article type of the list by its own name, to pick from."""
    return list(dict.fromkeys(t for line in settings(net)["types"] for t in together(line)))


def set_settings(net, order=None, types=None):
    d = settings(net)
    if order is not None:
        d["order"] = [k for k in dict.fromkeys(order) if k in CRITERIA]
    if types is not None:
        d["types"] = list(dict.fromkeys(str(t).strip() for t in types if str(t).strip()))
    net.settings["ranking"] = {"order": d["order"], "types": d["types"]}


def _place(source, key, types):
    """The study's place on one criterion, smaller = earlier; None when the study does not say."""
    if key == "corrections":
        return _CORRECTION_LEVEL.get(correction_state(source.corrections))
    if key == "article_type":
        return type_place(source.study_type, types)
    text = {"year": source.year, "impact_factor": source.impact_factor, "citations": source.citations,
            "sample_size": source.n}[key]
    if key == "impact_factor" and number(text) is None:
        text = source.impact_estimate           # better than nothing, and always shown as an estimate
    if key == "year":
        m = re.search(r"\b(1[5-9]|20|21)\d\d\b", str(text or ""))
        return -float(m.group(0)) if m else None
    v = number(text)
    return -v if v is not None else None


def _step(source, key, types):
    p = _place(source, key, types)
    if key == "corrections":                    # not checked counts as nothing found: only a real correction moves a paper down
        return float(p or 0)
    return (0, float(p)) if p is not None else (1, 0.0)


def my_rank(source):
    v = number(source.rank)
    return v if v is not None and v > 0 else None


def sort_key(source, net_or_settings):
    st = net_or_settings if isinstance(net_or_settings, dict) else settings(net_or_settings)
    mine = my_rank(source)
    return ((0, mine) if mine is not None else (1, 0.0),
            tuple(_step(source, k, st["types"]) for k in st["order"]))


def ranked(sources, net) -> list:
    """The studies, most important first. Studies that tie keep the order they were in."""
    st = settings(net)
    return sorted(sources, key=lambda s: sort_key(s, st))


def reason(first, second, net) -> str:
    """Why `first` stands before `second`, as a short phrase; "" when they tie."""
    st = settings(net)
    a, b = my_rank(first), my_rank(second)
    if a is not None or b is not None:
        if a != b:
            return f"your rank {a:g}" + (f" against {b:g}" if b is not None else " against none")
    for k in st["order"]:
        x, y = _step(first, k, st["types"]), _step(second, k, st["types"])
        if x != y:
            return f"{CRITERIA[k][0].lower()}: {_shown(first, k)} before {_shown(second, k)}"
    return ""


def _shown(s, key) -> str:
    if key == "impact_factor" and number(s.impact_factor) is None and number(s.impact_estimate) is not None:
        return f"about {s.impact_estimate} (estimate)"
    v = {"corrections": correction_state(s.corrections) or "not checked", "article_type": s.study_type, "year": s.year,
         "impact_factor": s.impact_factor, "citations": s.citations, "sample_size": s.n}[key]
    return str(v).strip() or "not given"
