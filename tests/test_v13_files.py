"""Version 1.3: longer quotes, linked PDFs, many pictures, everything about a study in one window, layout of
webs of studies, files of a newer version."""
from __future__ import annotations

import json
import os
import zipfile

import pytest

from dwm import io as IO
from dwm.core import layout as LY
from dwm.core.model import Attachment, Network, Source
from dwm.io import excel as X
from dwm.io import tabular as TB
from tests.test_v13_gui import close, gui, pump, window                          # noqa: F401

PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000" "1f15c4890000000d49444154789c6360606060000000050001a5f645400000000049454e44ae426082")


def book(folder, sources, files=(), header=("From", "To", "Citation", "Quote", "Longer quote", "PDF", "Files", "Source ID"), name="b"):
    path = os.path.join(str(folder), name + ".xlsx")
    pairs = list(dict.fromkeys((r[0], r[1]) for r in sources))
    sheets = [{"name": "Connections", "rows": [["From", "To", "Used in calculation"]] + [[a, b, "no"] for a, b in pairs]},
              {"name": "Sources", "rows": [list(header)] + [list(r) for r in sources]}]
    if files:
        sheets.append({"name": "Files", "rows": [["File", "From", "To", "Source ID", "Caption"]] + [list(r) for r in files]})
    TB.write_xlsx(path, sheets)
    return path


def put(folder, name, data=b"%PDF-1.4 made up"):
    p = os.path.join(str(folder), name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


def only_arrow(net):
    (a,) = net.arcs.values()
    return a


@pytest.mark.parametrize("where", ["b files/P1.pdf", "P1.pdf", "PDFs/P1.pdf"])
def test_the_pdf_column_links_and_copies_nothing(tmp_path, where):
    full = put(tmp_path, where)
    # the same PDF named again under Files and on the Files sheet still comes in once, as a link
    p = book(tmp_path, [("A", "B", "Made up", "short", "long", "P1.pdf", "P1.pdf", "s1")], [("P1.pdf", "A", "B", "s1", "The paper")])
    net = X.load(p)
    a = only_arrow(net)
    (att,) = a.attachments
    (s,) = a.sources
    assert (s.quote, s.long_quote) == ("short", "long")
    if where != "PDFs/P1.pdf":
        assert att.caption == "The paper"
    assert att.linked and att.is_pdf and os.path.samefile(att.path, full) and not net.blobs
    assert att.source == s.uid and s.figures == [att.uid]


def test_a_pdf_that_is_not_there_keeps_its_name_and_is_told_once(tmp_path):
    p = book(tmp_path, [("A", "B", "x", "", "", "P9.pdf", "", ""), ("A", "B", "y", "", "", "P9.pdf", "", "")])
    net = X.load(p)
    a = only_arrow(net)
    assert [x.name for x in a.attachments] == ["P9.pdf", "P9.pdf"] and all(x.linked and not x.find() for x in a.attachments)
    assert sum("P9.pdf" in t for t in net.import_report.lines()) == 1 and "more like it" not in " ".join(net.import_report.lines())
    put(tmp_path, "P9.pdf")
    assert all(x.find() for x in a.attachments)


@pytest.mark.parametrize("cell, name", [
    ("Smith, Jones 2020; a study.pdf", "Smith, Jones 2020; a study.pdf"), ("P1", "P1.pdf"), ('"P1.pdf"', "P1.pdf"),
    ("sub/P1.pdf", "sub/P1.pdf"), ("sub\\P1.pdf", "sub/P1.pdf")])
def test_names_of_pdfs_as_people_type_them(tmp_path, cell, name):
    full = put(tmp_path, name)
    (att,) = only_arrow(X.load(book(tmp_path, [("A", "B", "x", "", "", cell, "", "")]))).attachments
    assert os.path.samefile(att.path, full)


def test_a_full_path_and_a_file_address(tmp_path):
    full = put(tmp_path, "far away/My paper.pdf")
    for cell in (full, "file://" + full.replace(" ", "%20")):
        (att,) = only_arrow(X.load(book(tmp_path, [("A", "B", "x", "", "", cell, "", "")]))).attachments
        assert os.path.samefile(att.path, full)


def test_a_web_address_in_the_pdf_column_is_kept(tmp_path):
    a = only_arrow(X.load(book(tmp_path, [("A", "B", "x", "", "", "https://example.org/p.pdf", "", "")])))
    assert a.sources[0].url == "https://example.org/p.pdf" and not a.attachments


def test_several_files_in_a_cell_and_equal_names_in_two_folders(tmp_path):
    put(tmp_path, "one/fig.png", PNG)
    put(tmp_path, "two/fig.png", PNG + b"2")
    a = only_arrow(X.load(book(tmp_path, [("A", "B", "x", "", "", "", "one/fig.png; two/fig.png", "")])))
    assert len(a.attachments) == 2 and len({x.blob for x in a.attachments}) == 2
    assert X._file_names("a.png, b.png") == ["a.png", "b.png"] and X._file_names("a, b.png") == ["a, b.png"]
    assert X._file_names("a.png; b.pdf\nc.png") == ["a.png", "b.pdf", "c.png"]


def test_many_large_pictures_are_linked(tmp_path, monkeypatch):
    put(tmp_path, "one.png", PNG)
    put(tmp_path, "two.png", PNG)
    p = book(tmp_path, [("A", "B", "x", "", "", "", "one.png; two.png", "")])
    assert not any(x.linked for x in only_arrow(X.load(p)).attachments)
    monkeypatch.setattr(X, "EMBED_TOTAL", 100)
    net = X.load(p)
    assert all(x.linked and x.find() for x in only_arrow(net).attachments) and not net.blobs
    assert any("links to them" in t for t in net.import_report.lines())


def test_quotes_and_pdfs_survive_every_round_trip(tmp_path):
    full = put(tmp_path, "papers/P1.pdf")
    net = Network("t")
    x, y = net.add_node("A"), net.add_node("B")
    a = net.add_arc(x.id, y.id)
    s = Source(citation="Made up", quote="q", long_quote="a longer\npassage", custom={"Reviewer": "me"})
    att = Attachment(name="P1.pdf", mime="application/pdf", path=full, source=s.uid, caption="The paper")
    s.figures.append(att.uid)
    a.sources.append(s)
    a.attachments.append(att)
    for ext in (".dwm", ".xlsx"):
        p = str(tmp_path / ("out" + ext))
        IO.save(net, p)
        b = only_arrow(IO.load(p))
        (t,), (u,) = b.sources, b.attachments
        assert (t.quote, t.long_quote, t.custom) == ("q", "a longer\npassage", {"Reviewer": "me"})
        assert u.linked and u.path == full and u.caption == "The paper" and u.source == t.uid


def test_a_linked_file_is_found_beside_a_moved_network(tmp_path):
    put(tmp_path, "here/PDFs/P1.pdf")
    net_path = str(tmp_path / "here" / "n.dwm")
    for old in (r"C:\Users\someone\PDFs\P1.pdf", "/gone/P1.pdf"):
        assert Attachment(name="P1.pdf", path=old).find(net_path).endswith("P1.pdf")
        assert Attachment(name="P1.pdf", path=old).find() == ""
    assert Attachment(name="P2.pdf", path="/gone/P2.pdf").find(net_path) == ""


def test_a_file_of_a_newer_version_is_recognised(tmp_path):
    p = str(tmp_path / "n.dwm")
    net = Network("t")
    net.add_node("A")
    IO.save(net, p)
    assert IO.load(p).newer == ""
    with zipfile.ZipFile(p) as z:
        d = json.loads(z.read("model.json"))
    d["saved_by"] = "99.1.0"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("model.json", json.dumps(d))
    assert IO.load(p).newer == "99.1.0"


def test_a_workbook_is_read_once_and_again_when_it_changed(tmp_path, monkeypatch):
    p = book(tmp_path, [("A", "B", "x", "", "", "", "", "")])
    reads = []
    real = X._read_sheets
    monkeypatch.setattr(X, "_read_sheets", lambda path: reads.append(path) or real(path))
    assert X.workbook_kind(p) == "network" and len(X.load(p).nodes) == 2 and len(reads) == 1
    assert X.workbook_kind(p) == "network"
    book(tmp_path, [("A", "B", "x", "", "", "", "", ""), ("C", "D", "and more", "", "", "", "", "")])
    assert len(X.load(p).nodes) == 4 and not X._last_read


# ------------------------------------------------------------------ layout

def web(pairs, used=()):
    net = Network("w")
    ids = {}
    for p in dict.fromkeys(x for pair in list(pairs) + list(used) for x in pair):
        ids[p] = net.add_node(name=p).id
    for a, b in used:
        net.add_arc(ids[a], ids[b])
    for a, b in pairs:
        net.add_arc(ids[a], ids[b], used=False)
    return net, ids


def apart(net):
    pts = [(n.x, n.y) for n in net.nodes.values()]
    return all(abs(a[0] - b[0]) > 150 or abs(a[1] - b[1]) > 100 for i, a in enumerate(pts) for b in pts[:i])


def test_a_web_of_studies_is_laid_out_in_groups():
    pairs = [(f"cause {g}.{k}", f"effect {g}") for g in range(12) for k in range(3)] + [("loop a", "loop b"), ("loop b", "loop a")]
    net, ids = web(pairs)
    LY.auto_layout(net)
    assert apart(net)
    for g in range(12):
        assert all(net.nodes[ids[f"cause {g}.{k}"]].y < net.nodes[ids[f"effect {g}"]].y for k in range(3))
    xs, ys = [n.x for n in net.nodes.values()], [n.y for n in net.nodes.values()]
    assert max(xs) - min(xs) < 4 * (max(ys) - min(ys))


def test_reference_arrows_never_turn_a_used_arrow_upside_down():
    net, ids = web([("c", "a"), ("d", "b")], used=[("a", "b"), ("b", "c"), ("c", "d")])
    LY.auto_layout(net)
    assert [net.nodes[ids[k]].y for k in "abcd"] == sorted(net.nodes[ids[k]].y for k in "abcd") and apart(net)


# ------------------------------------------------------------------ in the window

def with_study(app, tmp_path):
    from dwm.gui import mainwindow as MW
    w = window(app)
    put(tmp_path, "b files/fig.png", PNG)
    put(tmp_path, "b files/P1.pdf")
    p = book(tmp_path, [("A", "B", "Made up paper", "short words", "the longer passage", "P1.pdf", "fig.png", "s1")],
             [("fig.png", "A", "B", "s1", "Figure 1 (made up)")])
    told, MW.info = MW.info, lambda *x, **k: None       # the summary of the import waits for an answer
    try:
        w = w.open_path(p)
    finally:
        MW.info = told
    a = only_arrow(w.doc.net)
    w.go_to_arc(a.key)
    w.inspector.show_tab("Sources")
    pump(app, 30, 50)
    return w, a


def test_everything_about_a_study_in_one_window(gui, tmp_path, monkeypatch):             # noqa: F811
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QLabel, QPushButton
    from dwm.gui.studyview import StudyView
    app, errors = gui
    w, a = with_study(app, tmp_path)
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened.append(u.toLocalFile()) or True)
    v = StudyView(w.doc, a, a.sources[0], "A → B", edit=True, parent=w)
    v.show()
    pump(app, 10)
    said = "\n".join(x.text() for x in v.findChildren(QLabel))
    for t in ("Made up paper", "short words", "the longer passage", "Figure 1 (made up)", "A → B"):
        assert t in said
    assert v.pictures == 1
    next(b for b in v.findChildren(QPushButton) if b.text() == "Open PDF").click()
    assert len(opened) == 1 and opened[0].endswith("P1.pdf")
    v.close()
    texts = [b.text() for b in w.inspector.findChildren(QPushButton) if b.isVisible()]
    assert "Show everything" in texts and "Open PDF" in texts
    close(w, errors)


def test_moved_pdfs_are_found_again_together(gui, tmp_path):             # noqa: F811
    from dwm.gui.infotabs import relink
    app, errors = gui
    w, a = with_study(app, tmp_path)
    pdf = next(x for x in a.attachments if x.is_pdf)
    other = Attachment(name="P2.pdf", mime="application/pdf", path="/gone/P2.pdf")
    a.attachments.append(other)
    os.remove(pdf.path)
    new, two = put(tmp_path, "moved/P1.pdf"), put(tmp_path, "moved/P2.pdf")
    assert not pdf.find() and relink(w.doc, pdf, new) == 2
    assert os.path.samefile(pdf.path, new) and os.path.samefile(other.path, two)
    close(w, errors)


def test_programs_are_never_started(gui, tmp_path, monkeypatch):             # noqa: F811
    from PySide6.QtGui import QDesktopServices
    from dwm.gui import infotabs as I
    app, errors = gui
    w, a = with_study(app, tmp_path)
    opened, told = [], []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened.append(u) or True)
    monkeypatch.setattr(I, "info", lambda *x, **k: told.append(x[1]))
    I.show_attachment(w.doc, Attachment(name="figure", path=put(tmp_path, "run.bat", b"x")), w)
    I.show_attachment(w.doc, Attachment(name="run.exe", blob=w.doc.net.add_blob(b"x")), w)
    assert not opened and len(told) == 2
    close(w, errors)


def test_the_form_keeps_the_longer_quote(gui, tmp_path):             # noqa: F811
    from dwm.gui.infotabs import SourceDialog
    app, errors = gui
    w, a = with_study(app, tmp_path)
    d = SourceDialog(a.sources[0], w)
    assert d.long_quote.toPlainText() == "the longer passage"
    d.long_quote.setPlainText("another passage")
    assert d.result_source().long_quote == "another passage"
    d.deleteLater()
    close(w, errors)


# ------------------------------------------------------------------ a library of reported associations

HEAD = ["Row ID", "Paper ID", "Link", "Condition A (given / exposure)", "A ICD-10-CM", "Condition B (outcome / target)", "B ICD-10-CM",
        "Measure type", "Value", "Where in paper", "Verbatim excerpt", "Extracted on", "Quote from paper (results or discussion)",
        "Quote location", "Figure / table source", "Journal", "Journal impact factor (JIF)", "Citations (Crossref)", "PDF (link)",
        "Study location"]


def library(folder, rows):
    """A workbook like a real library: an extra sheet with codes and titles, a Papers sheet without its first heading."""
    path = os.path.join(str(folder), "library.xlsx")
    TB.write_xlsx(path, [
        {"name": "README", "rows": [["Made-up example"]]},
        {"name": "ICD categories", "rows": [["Category", "Title", "Billable codes", "Condition ID"], ["A00", "Something", "2", "C1"]]},
        {"name": "Papers", "rows": [["", "Citation", "DOI", "Year"], ["P1", "Example A (made up). 2020.", "10.0000/x", "2020"],
                                    ["P2", "Example B (made up). 2021.", "", "2021"]]},
        {"name": "Associations", "rows": [HEAD] + rows}])
    return path


def with_pictures(path, at: dict, links: dict):
    """Lay pictures and links on the last sheet of a workbook, the way Excel stores them. Rows as numbered in Excel."""
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    sheet = max(n for n in parts if n.startswith("xl/worksheets/sheet"))
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
    xml = parts[sheet].decode("utf-8")
    hyper = "".join(f'<hyperlink xmlns:r="{rel}" ref="{ref}" r:id="h{i}"/>' for i, ref in enumerate(links))
    parts[sheet] = xml.replace("</sheetData>", f"</sheetData><hyperlinks>{hyper}</hyperlinks>").encode("utf-8")
    parts[sheet.replace("worksheets/", "worksheets/_rels/") + ".rels"] = (
        f'<Relationships xmlns="{pkg}"><Relationship Id="d" Type="{rel}/drawing" Target="../drawings/drawing1.xml"/>'
        + "".join(f'<Relationship Id="h{i}" Type="{rel}/hyperlink" Target="{to}" TargetMode="External"/>' for i, to in enumerate(links.values()))
        + "</Relationships>").encode()
    names = sorted(set(at.values()))
    parts["xl/drawings/drawing1.xml"] = (
        '<w:wsDr xmlns:w="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
        f'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="{rel}">'
        + "".join(f'<w:oneCellAnchor><w:from><w:col>3</w:col><w:row>{r - 1}</w:row></w:from><w:pic><w:blipFill>'
                  f'<a:blip r:embed="i{names.index(n)}"/></w:blipFill></w:pic></w:oneCellAnchor>' for r, n in at.items())
        + "</w:wsDr>").encode()
    parts["xl/drawings/_rels/drawing1.xml.rels"] = (f'<Relationships xmlns="{pkg}">' + "".join(
        f'<Relationship Id="i{i}" Type="{rel}/image" Target="../media/{n}"/>' for i, n in enumerate(names)) + "</Relationships>").encode()
    for n in names:
        parts["xl/media/" + n] = PNG
    with zipfile.ZipFile(path, "w") as z:
        for n, b in parts.items():
            z.writestr(n, b)


def row_of(i, a, b, **more):
    d = {"Row ID": f"A{i}", "Paper ID": "P1", HEAD[3]: a, HEAD[5]: b, "Measure type": "OR", "Value": "2.40", **more}
    return [d.get(h, "") for h in HEAD]


FULL = {"Verbatim excerpt": "short", "Where in paper": "Table 2", "Extracted on": "46360", HEAD[12]: "The whole sentence.",
        "Quote location": "p. 5", "Figure / table source": "Figure 1", "Journal": "Example Journal",
        HEAD[16]: "5.7 (2025 JIF)", "Citations (Crossref)": "1,204", "PDF (link)": "P1.pdf", "Study location": "Nowhere"}


def test_a_library_is_known_whatever_its_other_sheets_are(tmp_path):
    path = library(tmp_path, [row_of(1, "Rain", "Wet road")])
    assert X.workbook_kind(path) == "evidence"
    with pytest.raises(Exception, match="library of reported associations"):
        X.load(path)


def test_everything_on_a_row_of_a_library_comes_along(tmp_path):
    from dwm.gui.evlib import Library, build_draft
    from dwm.gui.infotabs import attachment_bytes
    path = library(tmp_path, [row_of(1, "Rain", "Wet road", **FULL),
                              row_of(2, "Rain", "Late bus", **{HEAD[16]: "Pending (lookup)", "PDF (link)": "No PDF: abstract only",
                                                               "Verbatim excerpt": "only this", "Paper ID": "P2", "Study location": "-"})])
    with_pictures(path, {2: "fig_P1.png"}, {"S2": "Evidence%20Library%20PDFs/P1.pdf"})
    os.makedirs(tmp_path / "Evidence Library PDFs")
    (tmp_path / "Evidence Library PDFs" / "P1.pdf").write_bytes(b"%PDF-1.4")
    lib = Library()
    lib.load(path)
    net = Network("n")
    assert build_draft(net, lib, lib.rows) == {"nodes": 3, "arcs": 2, "sources": 2}
    arcs = {net.nodes[a.child].name: a for a in net.arcs.values()}
    one, two = arcs["Wet road"], arcs["Late bus"]
    s = one.sources[0]
    assert (s.quote, s.location, s.journal, s.impact_factor, s.citations) == (
        "The whole sentence.", "Table 2; quote: p. 5", "Example Journal", "5.7", "1,204")
    assert s.value == "2.40" and s.citation.startswith("Example A") and s.year == "2020"
    assert s.custom == {"Excerpt": "short", "Extracted on": "2026-12-04", "Study location": "Nowhere",
                        "Journal impact factor, as noted": "5.7 (2025 JIF)"}
    pic, pdf = one.attachments
    assert pic.source == pdf.source == s.uid and s.figures == [pic.uid, pdf.uid]
    assert pic.is_image and pic.caption == "Figure 1" and not pic.blob and attachment_bytes(net, pic) == PNG
    assert pdf.is_pdf and os.path.isfile(pdf.path)
    t = two.sources[0]
    assert t.impact_factor == "" and t.quote == "only this" and not two.attachments
    assert t.custom == {"PDF": "No PDF: abstract only"}
    for name in ("again.dwm", "again.xlsx"):            # the picture is still there after saving, also as a workbook
        to = str(tmp_path / name)
        IO.save(net, to)
        back = IO.load(to)
        arc = next(a for a in back.arcs.values() if a.sources[0].row_id == "A1")
        img = next(a for a in arc.attachments if a.is_image)
        assert attachment_bytes(back, img, to) == PNG
        assert arc.sources[0].custom == s.custom


def test_a_small_library_is_a_web_and_a_large_one_a_table_to_choose_from(gui, tmp_path, monkeypatch):
    from dwm.gui import evlib as E
    from dwm.gui import mainwindow as MW
    monkeypatch.setattr(MW, "info", lambda *a, **k: None)
    app, errors = gui
    w = window(app)
    small = library(tmp_path, [row_of(1, "Rain", "Wet road", **FULL)])
    w.open_path(small)
    pump(app, 20, 50)
    assert w._evlib is None and len(w.doc.net.nodes) == 2 and len(w.doc.net.arcs) == 1
    os.makedirs(tmp_path / "large")
    large = library(tmp_path / "large", [row_of(i, f"Cause {i}", f"Effect {i}") for i in range(1, 900)])
    before = w.doc.net.to_dict()
    w.open_path(large)
    pump(app, 20, 50)
    e = w._evlib
    assert e.isVisible() and w.doc.net.to_dict() == before and "too much for one web" in e.status.text()
    said = []
    monkeypatch.setattr(E, "info", lambda *a, **k: said.append(a[1]))
    e.build()
    assert said == ["Too many conditions for one web"] and w.doc.net.to_dict() == before
    e.filter.setText("cause 89")
    pump(app, 20, 300)
    assert len(e.shown_rows()) == 19            # 89, 189 to 889 and 890 to 899
    n = len(w.doc.net.nodes)
    key = next(iter(w.doc.net.arcs))
    w.go_to_arc(key)
    e.view.selectRow(0)
    e.attach()
    e.attach()                                  # the same row twice is filed once
    assert len(w.doc.net.arcs[key].sources) == 2 and len(w.doc.net.nodes) == n
    w.doc.undo()
    assert len(w.doc.net.arcs[key].sources) == 1
    e.close()
    close(w, errors)
