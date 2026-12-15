"""The Excel workbook: everything a network holds goes out and comes back, and hand-typed workbooks are understood."""
import os
import struct
import zlib

import numpy as np
import pytest

from dwm import examples
from dwm import io as IO
from dwm.core import definitions as D
from dwm.core.model import Attachment, Case, Network, Source, TextBox
from dwm.io import excel
from dwm.io import tabular as TB

from util import random_net


def flat(d, pre=""):
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            out.update(flat(v, f"{pre}/{k}"))
    elif isinstance(d, list):
        for i, v in enumerate(d):
            out.update(flat(v, f"{pre}[{i}]"))
    else:
        out[pre] = d
    return out


def close(a, b):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(a - b) <= 1e-9 * max(1, abs(a), abs(b))
    return a == b


def differences(net, back):
    """Everything that differs between two networks, apart from the ids that files get afresh when they are read."""
    a, b = flat(net.to_dict()), flat(back.to_dict())

    def skip(k):
        return ("/attachments[" in k and k.endswith("/uid")) or "/figures[" in k

    out = [(k, a.get(k, "<none>"), b.get(k, "<none>")) for k in sorted(set(a) | set(b))
           if not skip(k) and not close(a.get(k, "<none>"), b.get(k, "<none>"))]
    for (_w1, h1), (_w2, h2) in zip(net.holders(), back.holders()):
        for s1, s2 in zip(h1.sources, h2.sources):
            n1 = sorted(x.name for x in h1.attachments if x.uid in s1.figures and x.source == s1.uid)
            n2 = sorted(x.name for x in h2.attachments if x.uid in s2.figures and x.source == s2.uid)
            if n1 != n2:
                out.append(("files of a source", n1, n2))
    return out


def same_results(net, back, evidence=None):
    ra, rb = net.engine().infer(evidence or {}), back.engine().infer(evidence or {})
    return max(float(np.abs(np.asarray(ra[i]) - np.asarray(rb[i])).max())
               for i in net.nodes if net.nodes[i].kind == "chance")


def png(w=8, h=8, rgb=(200, 60, 60)):
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def everything():
    """One network that uses every kind of thing the program can hold."""
    net = Network("Everything, with “quotes” & <angles>")
    net.description = "Line one\nLine two with a tab\tand an ampersand &"
    net.notes = "network notes"
    net.custom = {"Owner": "someone", "Version tag": "A-1"}
    net.tags = ["demo"]
    s1 = net.add_submodel("Outer")
    s2 = net.add_submodel("Inner", parent=s1.id)
    s2.description, s2.color = "inner section", "#aabbcc"
    s3 = net.add_submodel("Empty one", parent=s2.id)
    s3.notes = "nothing inside yet"
    ss = Source(citation="Example section entry (not a real paper)", measure="RR", value="1.1")
    s2.sources.append(ss)
    sa = Attachment(name="section.png", mime="image/png", blob=net.add_blob(png(rgb=(1, 2, 3))), caption="about the section",
                    source=ss.uid)
    ss.figures.append(sa.uid)
    s2.attachments.append(sa)
    a = net.add_node
    age = a("age", "Age", states=["under 40", "40 to 60", "over 60"], cpt=[0.3, 0.5, 0.2], x=10, y=20)
    for st, (lo, hi) in zip(age.states, [(18, 40), (40, 60), (60, 90)]):
        st.lo, st.hi = lo, hi
    age.states[0].label, age.states[1].description = "young", "middle group"
    age.ordered = True
    sm = a("smoker", "Smoker", states=["yes", "no"], cpt=[0.25, 0.75], submodel=s1.id, x=300, y=20, tags=["exposure", "habit"])
    sm.custom = {"Coding": "self report", "Wave": "2"}
    sm.color, sm.w, sm.display, sm.watch = "#ffeecc", 180, "pie", True
    st = a("stage", "Stage", states=["late", "middle", "early"], parents=["age"], x=10, y=200, submodel=s2.id,
           cpt=[.1, .3, .6, .2, .3, .5, .3, .4, .3])
    st.table_lo, st.table_hi = np.full((3, 3), np.nan), np.full((3, 3), np.nan)
    st.table_lo[0, 0], st.table_hi[0, 0] = 0.05, 0.15
    st.table_lo[2, 1], st.table_hi[2, 1] = 0.3, 0.5
    y = a("outcome", "Outcome", states=["yes", "no"], parents=["age", "smoker", "stage"], x=300, y=200)
    y.def_type = "expression"
    y.expression = 'logistic(-6.2 + 0.07*age + 0.69*smoker + 1.1*(stage == "late") - 0.4*(stage == "middle"))'
    y.target, y.icd10, y.status, y.grade, y.notes = True, "X-12", "draft", "B", "node notes\nsecond line"
    mx = a("severity", "Severity", states=["high", "medium", "none"], parents=["smoker", "stage"], x=600, y=200)
    mx.def_type = "noisy"
    mx.noisy = {"leak": [0.02, 0.08, 0.9], "strengths": {"smoker": {"yes": [0.2, 0.3, 0.5]},
                                                         "stage": {"late": [0.5, 0.3, 0.2], "middle": [0.1, 0.3, 0.6]}}, "ci": {}}
    ef = a("recovery", "Recovery", states=["full", "partial", "none"], parents=["smoker", "stage"], x=600, y=400)
    ef.def_type = "effects"
    ef.effects = {"scale": "risk", "baseline": [0.5, 0.3, 0.2], "ref": {"smoker": "yes"},
                  "factors": {"smoker": {"no": {"v": [1.3, 1.1], "lo": [1.1, 0.9], "hi": [1.5, 1.3]}},
                              "stage": {"late": {"v": [0.4, 0.8]}, "middle": {"v": [0.7, 0.9]}}}}
    a("treat", "Treat?", kind="decision", states=["treat", "wait"], x=900, y=20)
    a("value", "Value", kind="utility", parents=["treat", "outcome"], x=900, y=200)
    net.set_table("value", np.array([[-20.0, 80.0], [-100.0, 100.0]]))
    src = Source(citation="Example entry (not a real paper)", paper_id="P1", doi="10.0000/example", pmid="0",
                 url="https://example.org/x?a=1&b=2", year="2020", study_type="cohort", measure="OR", value="2.0",
                 ci_low="1.5", ci_high="2.7", p_value="<0.001", adjustment="age, sex", comparator="never", population="adults",
                 n="1,200", followup="5 y", location="Table 2", quote="“quoted text”\nwith a newline", notes="src note",
                 used=True, row_id="A17")
    sm.sources.append(src)
    b1, b2 = net.add_blob(png()), net.add_blob(b"%PDF-1.4 fake pdf bytes")
    at = Attachment(name="figure 1.png", mime="image/png", blob=b1, caption="Figure caption", source=src.uid)
    src.figures.append(at.uid)
    sm.attachments.append(at)
    sm.attachments.append(Attachment(name="paper.pdf", mime="application/pdf", blob=b2))
    sm.attachments.append(Attachment(name="linked.csv", mime="text/csv", path=r"C:\somewhere\linked.csv", caption="linked only"))
    arc = net.arcs[("smoker", "outcome")]
    arc.relation, arc.description, arc.label, arc.width = "raises the chance of", "arc description", "custom label", 3.0
    arc.color, arc.style, arc.custom, arc.tags, arc.status = "#112233", "dash", {"Mechanism": "unknown"}, ["key"], "checked"
    for i in range(3):
        arc.sources.append(Source(citation=f"Example entry {i + 1} (not a real paper)", measure="OR", value=str(1.5 + i),
                                  ci_low=str(1.1 + i), ci_high=str(2.2 + i), used=(i == 0)))
    at2 = Attachment(name="figure 1.png", mime="image/png", blob=net.add_blob(png(rgb=(10, 200, 30))), source=arc.sources[1].uid)
    arc.sources[1].figures.append(at2.uid)
    arc.attachments.append(at2)
    ref = net.add_arc("outcome", "smoker", used=False)
    ref.relation = "is associated with"
    ref.sources.append(Source(citation="Example entry (not a real paper)", paper_id="P1", measure="HR", value="1.2",
                              ci_low="1.0", ci_high="1.4"))
    net.attachments.append(Attachment(name="protocol.txt", mime="text/plain", blob=net.add_blob(b"network level file")))
    net.sources.append(Source(citation="Example network-level entry (not a real paper)"))
    net.textboxes.append(TextBox(text="A note on the canvas", x=40, y=500, w=300, h=60, color="#fff3c4"))
    net.cases.append(Case("Scenario A", {"smoker": "yes", "stage": "late"}, "notes"))
    net.observe("smoker", "yes")
    net.observe_soft("stage", [0.6, 0.3, 0.1])
    net.settings["percent"] = True
    net.scripts["hello"] = "print(net['outcome'])"
    net.tag_colors["exposure"] = "#123456"
    return net


def book(path, sheets):
    TB.write_xlsx(str(path), [{"name": n, "rows": rows} for n, rows in sheets])
    return str(path)


@pytest.mark.parametrize("key", [e[0] for e in examples.EXAMPLES])
def test_every_example_survives_the_workbook(key, tmp_path):
    net = {e[0]: e[3] for e in examples.EXAMPLES}[key]()
    path = str(tmp_path / f"{key}.xlsx")
    excel.save(net, path)
    back = excel.load(path)
    assert differences(net, back) == []
    assert same_results(net, back) < 1e-12
    assert back.import_report.lines() == []          # nothing to warn about in a workbook the program wrote itself


def test_everything_survives_the_workbook(tmp_path):
    net = everything()
    path = str(tmp_path / "all.xlsx")
    notes = excel.save(net, path)
    assert any("all files" in n for n in notes)                      # the folder with the pictures is announced
    assert os.path.isdir(str(tmp_path / "all files"))
    back = excel.load(path)
    assert differences(net, back) == []
    assert set(net.used_blobs()) == set(back.used_blobs())
    assert all(net.blobs[k] == back.blobs[k] for k in net.used_blobs())
    assert same_results(net, back, net.evidence) < 1e-12
    # through the format registry too, as File > Open and Export do it
    p2 = str(tmp_path / "again.xlsx")
    IO.save(back, p2)
    assert differences(net, IO.load(p2)) == []


def test_file_types_do_not_come_from_the_computer(tmp_path, monkeypatch):
    """Found on Windows: with Excel installed, the system says a .csv is "application/vnd.ms-excel", so a CSV attached
    to a node came back from the workbook with another type. Types now come from the program's own table."""
    import mimetypes
    from dwm.core.model import file_type
    from dwm.gui.infotabs import attach_bytes
    monkeypatch.setattr(mimetypes, "guess_type", lambda *a, **k: ("application/vnd.ms-excel", None))
    assert file_type("data.csv") == "text/csv"
    assert file_type("figure.PNG") == "image/png"
    assert file_type("notes.docx").endswith("wordprocessingml.document")
    assert file_type("no extension") == "application/octet-stream"
    net = everything()
    node = next(iter(net.nodes.values()))
    assert attach_bytes(net, node, "added.csv", b"a,b\n1,2\n").mime == "text/csv"
    path = str(tmp_path / "types.xlsx")
    excel.save(net, path)
    assert differences(net, excel.load(path)) == []


def test_random_networks_survive_the_workbook(tmp_path):
    rng = np.random.default_rng(3)
    for i in range(6):
        net = random_net(rng, n_nodes=int(rng.integers(4, 12)), noisy_prob=0.3, effects_prob=0.3)
        path = str(tmp_path / f"r{i}.xlsx")
        excel.save(net, path)
        back = excel.load(path)
        assert differences(net, back) == []
        assert same_results(net, back) < 1e-12


def test_two_columns_are_a_network(tmp_path):
    net = excel.load(book(tmp_path / "m.xlsx", [("Sheet1", [["From", "To"], ["Rain", "Wet road"], ["Wet road", "Accident"],
                                                              ["Speeding", "Accident"]])]))
    assert sorted(n.name for n in net.nodes.values()) == ["Accident", "Rain", "Speeding", "Wet road"]
    assert set(net.arcs) == {("rain", "wet_road"), ("wet_road", "accident"), ("speeding", "accident")}
    assert all(a.used for a in net.arcs.values())
    assert all(n.state_names == ["yes", "no"] for n in net.nodes.values())
    net.engine().infer({})                                           # it calculates straight away
    assert excel.workbook_kind(str(tmp_path / "m.xlsx")) == "network"


def test_studies_on_rows_and_problems_are_reported(tmp_path):
    rows = [["Parent", "Child", "Citation", "Measure", "Value", "95% low", "95% high", "Reviewer", "Year"],
            ["Rain", "Wet road", "Example entry A (not a real paper)", "OR", "6.0", "4.1", "8.8", "me", 2019],
            ["Rain", "Wet road", "Example entry B (not a real paper)", "RR", "2.4", "1.9", "3.0", "", 2021],
            ["Wet road", "Accident", "Example entry C (not a real paper)", "HR", "1.8", "1.2", "2.7", "you", 2020],
            ["Accident", "Rain", "Example entry D (not a real paper)", "OR", "1.1", "", "", "", ""],
            ["Accident", "Accident", "self loop", "", "", "", "", "", ""],
            ["", "Wet road", "half a row", "", "", "", "", "", ""]]
    net = excel.load(book(tmp_path / "flat.xlsx", [("Associations", rows)]))
    a = net.arcs[("rain", "wet_road")]
    assert [(s.measure, s.value, s.ci_low, s.ci_high) for s in a.sources] == [("OR", "6.0", "4.1", "8.8"), ("RR", "2.4", "1.9", "3.0")]
    assert a.auto_label().endswith("2 studies")
    assert net.arcs[("accident", "rain")].used is False              # it would close a loop: kept for reference
    assert ("accident", "accident") not in net.arcs
    notes = " ".join(net.import_report.lines()).lower()
    assert "loop" in notes and "itself" in notes
    net.engine().infer({})


def test_typed_workbook_with_model_columns(tmp_path):
    nodes = [["Node", "States", "Defined by", "Baseline chance", "Section", "Equation", "Owner"],
             ["Rain", "yes; no", "", "", "Weather", "", "ops"],
             ["Rush hour", "yes; no", "", "", "", "", ""],
             ["Traffic", "heavy; light", "table", "", "Roads / City", "", ""],
             ["Late", "yes; no", "risk factors", "5%", "", "", ""],
             ["Complaint", "yes; no", "independent causes", "0.01", "", "", ""]]
    conns = [["From", "To", "Relationship", "Model: ratio kind", "Model: ratio", "Model: 95% low", "Model: 95% high",
              "Model: chance alone", "Used in calculation"],
             ["Rain", "Traffic", "raises the chance of", "", "", "", "", "", ""],
             ["Rush hour", "Traffic", "", "", "", "", "", "", "yes"],
             ["Traffic", "Late", "", "OR", "3.2", "2.1", "4.9", "", ""],
             ["Rain", "Late", "", "odds ratio", "1.5", "", "", "", ""],
             ["Late", "Complaint", "causes", "", "", "", "", "30%", ""],
             ["Complaint", "Late", "is associated with", "", "", "", "", "", "no"]]
    probs = [["Node", "When", "State", "Probability", "95% low", "95% high"],
             ["Rain", "", "yes", "20%", "", ""],
             ["Rush hour", "", "yes", 0.3, "", ""],
             ["Traffic", "Rain = yes; Rush hour = yes", "heavy", 0.9, 0.8, 0.95],
             ["Traffic", "Rain=yes, Rush hour=no", "heavy", 0.5, "", ""],
             ["Traffic", "rush hour = yes", "heavy", 0.6, "", ""],
             ["Traffic", "Rain = no; Rush hour = no", "heavy", "1/10", "", ""],
             ["Nobody", "", "yes", 0.6, "", ""]]
    net = excel.load(book(tmp_path / "three.xlsx", [("Nodes", nodes), ("Connections", conns), ("Probabilities", probs)]))
    n = net.nodes
    assert n["rain"].custom == {"Owner": "ops"}
    assert {s.name: s.parent for s in net.submodels.values()}["City"] != ""          # "Roads / City" nests
    t = D.full_cpt(net, n["traffic"])
    np.testing.assert_allclose(t[:, :, 0], [[0.9, 0.5], [0.6, 0.1]])                   # the row naming both parents wins
    assert n["traffic"].table_lo[0, 0, 0] == pytest.approx(0.8)
    assert n["late"].def_type == "effects" and n["late"].effects["baseline"][0] == pytest.approx(0.05)
    assert n["late"].effects["factors"]["traffic"]["heavy"] == {"v": [3.2], "lo": [2.1], "hi": [4.9]}
    assert n["complaint"].def_type == "noisy" and n["complaint"].noisy["strengths"]["late"]["yes"][0] == pytest.approx(0.3)
    assert net.arcs[("complaint", "late")].used is False
    assert any("Nobody" in line for line in net.import_report.lines())
    r = net.engine().infer({})
    assert r["rain"][0] == pytest.approx(0.2) and r["traffic"][0] == pytest.approx(0.324)


def test_what_a_table_is(tmp_path):
    cases = tmp_path / "cases.csv"
    cases.write_text("age,smoker,outcome\n50,yes,no\n61,no,yes\n")
    assert excel.workbook_kind(str(cases)) == "table"
    ev = book(tmp_path / "library.xlsx", [("Associations", [
        ["Association ID", "Paper ID", "Condition A (given)", "Condition B (outcome)", "Measure type", "Value"],
        ["A1", "P1", "Thing one", "Thing two", "OR", "2.1"]])])
    assert excel.workbook_kind(ev) == "evidence"
    edges = tmp_path / "edges.csv"
    edges.write_text("From,To,Citation,Measure,Value\nRain,Wet road,Example entry (not a real paper),OR,6\n")
    assert excel.workbook_kind(str(edges)) == "network"
    net = excel.load(str(edges))
    assert len(net.arcs[("rain", "wet_road")].sources) == 1


def test_a_hub_does_not_blow_up(tmp_path):
    rows = [["From", "To"]] + [[f"Cause {i}", "Hub"] for i in range(40)]
    net = excel.load(book(tmp_path / "hub.xlsx", [("Sheet1", rows)]))
    hub = net.nodes["hub"]
    assert len(net.arcs) == 40
    assert 2 ** len(hub.parents) * 2 <= excel.MAX_CELLS
    assert sum(1 for a in net.arcs.values() if not a.used) > 0        # the rest are kept as reference-only arrows
    assert any("reference" in line for line in net.import_report.lines())
    net.engine().infer({})


def test_bad_equation_does_not_stop_the_network(tmp_path):
    nodes = [["Node", "States", "Defined by", "Equation"], ["A", "yes; no", "", ""], ["B", "yes; no", "equation", "logistic(2 +* a"]]
    net = excel.load(book(tmp_path / "bad.xlsx", [("Nodes", nodes), ("Connections", [["From", "To"], ["A", "B"]])]))
    assert net.nodes["b"].def_type == "table"
    assert "logistic(2 +* a" in net.nodes["b"].notes
    assert any("equation" in line.lower() for line in net.import_report.lines())
    net.engine().infer({})


def test_example_workbook_reads_back_as_the_example(tmp_path):
    net = examples.late_delivery()
    path = str(tmp_path / "Example network workbook.xlsx")
    excel.save(net, path)
    sheets = set(TB.xlsx_sheets(path))
    back = excel.load(path)
    assert back.query("late_delivery", {"heavy_traffic": "yes"})["yes"] == pytest.approx(
        net.query("late_delivery", {"heavy_traffic": "yes"})["yes"])
    assert len(back.arcs[("heavy_traffic", "late_delivery")].sources) == 3
    assert len(back.arcs[("heavy_traffic", "late_delivery")].attachments) == 1
    assert {"Read me", "Nodes", "Connections", "Sources", "Model numbers", "Files"} <= sheets
