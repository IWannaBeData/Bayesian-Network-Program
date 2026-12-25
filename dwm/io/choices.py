"""What somebody decided about the connections of a list: "Put it in" in a column of the list itself, or in a workbook that stands
beside it. The setting "choices" of the list names that workbook; with a * in the name ("Parcels - v*.xlsx") it is the last one by name."""
from __future__ import annotations

import glob
import os
import re

from ..core import bring as BR
from ..core.logic import norm
from ..core.model import Network
from . import tabular as TB

SETTING = "choices"
UNDER = "Listed as"             # a column of a connection: the name it has in that workbook when it is another one, also for several of them
HEADING = "decision"            # what the heading of the column ends in: "Your decision", "Decision"
PUT_IN = re.compile(r"((put )?(it )?in|yes|use( it)?|include|x|1|true|✓)\W?")
TOP = 40                        # so many lines may stand above the headings


def is_list(net: Network) -> bool:
    """A file made to pick connections from: nothing in it is calculated, and it says where one decides."""
    return bool(net.settings.get(SETTING)) and BR.only_papers(net)


def workbook(net: Network, path: str) -> str:
    """The workbook in which one decides what of this list goes in. "" when the list names none, or when it is not beside it."""
    name = os.path.basename(str(net.settings.get(SETTING) or "").replace("\\", "/"))
    if not name or not path:
        return ""
    found = sorted(glob.glob(os.path.join(glob.escape(os.path.dirname(os.path.abspath(path))), name)))
    return next((f for f in reversed(found) if not os.path.basename(f).startswith("~$")), "")       # (what Excel puts beside an open one)


def says_in(text) -> bool:
    return bool(PUT_IN.fullmatch(norm(text)))


def marked(path: str, known) -> list[str]:
    """The names with "Put it in" beside them in a workbook. `known`: names of the list, by which the column with the names is found."""
    known = {norm(k) for k in known}
    for sheet in TB.xlsx_sheets(path):
        rows = TB.read_xlsx(path, sheet)
        for top, heads in enumerate(rows[:TOP]):
            at = next((k for k, t in enumerate(heads) if norm(t).endswith(HEADING)), None)
            if at is None:
                continue
            below = rows[top + 1:]
            named = {k: sum(norm(r[k]) in known for r in below) for k in range(len(heads)) if k != at}
            col = max(named, key=named.get, default=None)
            if col is not None and named[col]:
                return [r[col].strip() for r in below if says_in(r[at]) and r[col].strip()]
    return []


def listed_as(net: Network, o) -> str:
    """The name of a connection in that workbook."""
    return str(net.arcs[o.where].custom.get(UNDER) or o.a).strip()


def names(net: Network, offers: list) -> dict[str, list]:
    """{what a connection is listed as: the connections}"""
    out = {}
    for o in offers:
        out.setdefault(norm(listed_as(net, o)), []).append(o)
    return out


def chosen(net: Network, offers: list, wanted: list[str]) -> list:
    """The connections somebody wants on the page. Where several stand under one name, those of them whose number comes in by
    itself; when there are none, those with a number to pick; and else all."""
    listed, here = names(net, offers), set()
    for name in {norm(w) for w in wanted}:
        some = listed.get(name, [])
        ready = [o for o in some if BR.first(net.arcs[o.where].sources) is not None]
        here.update(id(o) for o in ready or [o for o in some if o.numbers] or some)
    return [o for o in offers if id(o) in here or any(norm(k).endswith(HEADING) and says_in(v) for k, v in net.arcs[o.where].custom.items())]


def missing(net: Network, offers: list, wanted: list[str]) -> list[str]:
    """What somebody wants in and the list does not have."""
    listed = names(net, offers)
    return [w for w in dict.fromkeys(wanted) if norm(w) not in listed]
