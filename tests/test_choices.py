"""What somebody decided about the connections of a list, in a workbook beside it or in the list itself."""
import os

import pytest

from dwm import io as IO
from dwm.core import bring as BR
from dwm.io import choices as CH
from dwm.io import tabular as TB
from tests.test_bring import list_of, paper

END = "Late delivery"


def parcels(**where):
    """A made-up list. `where`: what a connection is listed as in the workbook."""
    rows = [(a, END, [paper(a, "OR", v)] if v else [paper(a, "mean difference", 3)]) for a, v in
            (("Rain", 1.4), ("Snow", 2.1), ("Fog", None), ("Heavy traffic", 3.2), ("Roadworks", 1.9), ("Loud neighbors", 1.0))]
    net = list_of(rows)
    for a in net.arcs.values():
        name = net.nodes[a.parent].name
        if name in where:
            a.custom[CH.UNDER] = where[name]
    return net


def workbook(path, decided: dict, heading="Your decision", above=4):
    """As one makes it for somebody to decide in: a title and some lines, then the headings, and other sheets around it."""
    rows = [["What may make a parcel late"], ["Click a name"], [], ["", "", "YOURS TO FILL IN"]][:above]
    rows += [["#", "What may make it late (click it)", "Kind", heading, "Your notes"]]
    rows += [[k + 1, name, "Direct", word, ""] for k, (name, word) in enumerate(decided.items())]
    TB.write_xlsx(str(path), [dict(name="How to read this", rows=[["Your decision is what counts."]]), dict(name="The list", rows=rows, header=False),
                              dict(name="All papers", rows=[["Paper"], ["Example 2020"]])])
    return str(path)


def names(offers):
    return sorted(o.a for o in offers)


@pytest.mark.parametrize("above", (0, 1, 4))
def test_what_is_marked_in_a_workbook_is_found(tmp_path, above):
    net = parcels()
    off = BR.offers(net)
    path = workbook(tmp_path / "Parcels.xlsx", {"Rain": "Put it in", "Snow": "Leave it out", "Heavy  Traffic": "put it in", "Roadworks": "Not sure yet", "Loud neighbors": "", "Wind": "Put it in"},
                    above=above)
    said = CH.marked(path, CH.names(net, off))
    assert said == ["Rain", "Heavy  Traffic", "Wind"]
    assert names(CH.chosen(net, off, said)) == ["Heavy traffic", "Rain"] and CH.missing(net, off, said) == ["Wind"]


@pytest.mark.parametrize("word, yes", (("Put it in", True), ("Put in", True), ("yes", True), ("x", True), ("In", True), ("TRUE", True), ("1", True), ("Put it in!", True), ("Use it", True),
                                       ("Leave it out", False), ("Not sure yet", False), ("Maybe", False), ("no", False), ("", False), ("0", False), ("Put it in later", False), ("inside", False)))
def test_the_words_that_put_something_in(word, yes):
    assert CH.says_in(word) == yes


def test_several_connections_under_one_name_come_together(tmp_path):
    """"Bad weather" in the workbook is rain, snow and fog here. Nobody has a number for fog, so it stays out as long as others have one."""
    net = parcels(Rain="Bad weather", Snow="Bad weather", Fog="Bad weather")
    off = BR.offers(net)
    path = workbook(tmp_path / "Parcels.xlsx", {"Bad weather": "Put it in", "Heavy traffic": "Leave it out"})
    said = CH.marked(path, CH.names(net, off))
    assert said == ["Bad weather"] and names(CH.chosen(net, off, said)) == ["Rain", "Snow"]
    only = parcels(Fog="Fog and mist")
    assert names(CH.chosen(only, BR.offers(only), ["fog and MIST"])) == ["Fog"]        # nothing else stands under that name

    def about(*some):
        for a in net.arcs.values():
            for s in a.sources:
                s.custom[BR.ONLY] = "deliveries abroad" if net.nodes[a.parent].name in some else ""
        return names(CH.chosen(net, BR.offers(net), said))
    assert about("Snow") == ["Rain"] and about("Snow", "Rain") == ["Rain", "Snow"]     # a number that somebody has to pick waits while others need no hand


def test_a_column_of_the_list_itself_decides_too():
    net = parcels()
    for a in net.arcs.values():
        a.custom["My decision"] = {"Snow": "Put it in", "Rain": "Leave it out"}.get(net.nodes[a.parent].name, "")
    assert names(CH.chosen(net, BR.offers(net), [])) == ["Snow"]


def test_which_workbook_it_is(tmp_path):
    net, here = parcels(), str(tmp_path / "[1] Parcels" / "list.dwm")
    os.makedirs(tmp_path / "[1] Parcels")
    assert CH.workbook(net, here) == ""                                         # none is named
    net.settings[CH.SETTING] = "Parcels - v* - 00 START.xlsx"
    assert CH.workbook(net, here) == "" and CH.workbook(net, "") == ""          # it is not there
    for v in ("v02", "v01", "v10"):
        workbook(tmp_path / "[1] Parcels" / f"Parcels - {v} - 00 START.xlsx", {})
    workbook(tmp_path / "[1] Parcels" / "~$Parcels - v11 - 00 START.xlsx", {})  # what Excel leaves beside a file that is open
    assert os.path.basename(CH.workbook(net, here)) == "Parcels - v10 - 00 START.xlsx"
    net.settings[CH.SETTING] = "*Parcels - v11*.xlsx"
    assert CH.workbook(net, here) == ""
    net.settings[CH.SETTING] = "../elsewhere/Parcels - v01 - 00 START.xlsx"     # only its name counts: it stands beside the list
    assert os.path.basename(CH.workbook(net, here)) == "Parcels - v01 - 00 START.xlsx"


def test_a_workbook_without_decisions_says_nothing(tmp_path):
    net = parcels()
    known = CH.names(net, BR.offers(net))
    assert CH.marked(workbook(tmp_path / "a.xlsx", {"Rain": "Put it in"}, heading="Remarks"), known) == []
    assert CH.marked(workbook(tmp_path / "b.xlsx", {"Something else": "Put it in"}), known) == []       # none of the names is known: another table
    assert CH.marked(workbook(tmp_path / "c.xlsx", {}), known) == []


def test_the_name_and_the_setting_come_back_from_a_file(tmp_path):
    net = parcels(Rain="Bad weather")
    net.settings[CH.SETTING] = "Parcels - v*.xlsx"
    for name in ("list.dwm", "list.xlsx"):
        IO.save(net, str(tmp_path / name), companion=False)
        back = IO.load(str(tmp_path / name))
        assert back.settings.get(CH.SETTING) == "Parcels - v*.xlsx", name
        assert "bad weather" in CH.names(back, BR.offers(back)), name
