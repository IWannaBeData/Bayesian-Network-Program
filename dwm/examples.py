"""Worked example networks."""
from __future__ import annotations

import struct
import zlib

from .core.model import Attachment, Network, Source


def asia() -> Network:
    """The classic 'Asia' chest clinic network (Lauritzen & Spiegelhalter, 1988)."""
    net = Network("Asia (chest clinic)")
    net.description = ("The textbook example. A patient may have tuberculosis, lung cancer or bronchitis. "
                       "A visit to Asia raises the chance of tuberculosis; smoking raises lung cancer and bronchitis. "
                       "An X-ray and shortness of breath are the findings.")
    yn = ["yes", "no"]
    net.add_node("visit_to_asia", "Visit to Asia", states=yn, cpt=[0.01, 0.99], x=80, y=40)
    net.add_node("smoker", "Smoker", states=yn, cpt=[0.5, 0.5], x=520, y=40)
    net.add_node("tuberculosis", "Tuberculosis", states=yn, parents=["visit_to_asia"], cpt=[0.05, 0.95, 0.01, 0.99],
                 x=80, y=200)
    net.add_node("lung_cancer", "Lung cancer", states=yn, parents=["smoker"], cpt=[0.1, 0.9, 0.01, 0.99], x=380, y=200)
    net.add_node("bronchitis", "Bronchitis", states=yn, parents=["smoker"], cpt=[0.6, 0.4, 0.3, 0.7], x=680, y=200)
    net.add_node("tb_or_cancer", "TB or cancer", states=yn, parents=["tuberculosis", "lung_cancer"],
                 cpt=[1, 0, 1, 0, 1, 0, 0, 1], x=230, y=360)
    net.add_node("xray", "Chest X-ray", states=["abnormal", "normal"], parents=["tb_or_cancer"],
                 cpt=[0.98, 0.02, 0.05, 0.95], x=80, y=520)
    net.add_node("dyspnea", "Shortness of breath", states=yn, parents=["tb_or_cancer", "bronchitis"],
                 cpt=[0.9, 0.1, 0.7, 0.3, 0.8, 0.2, 0.1, 0.9], x=530, y=520)
    src = Source(citation="Lauritzen SL, Spiegelhalter DJ. Local computations with probabilities on graphical "
                          "structures and their application to expert systems. J R Stat Soc B. 1988;50(2):157-224.",
                 year="1988", notes="Source of the example network and its numbers.")
    net.sources.append(src)
    net.nodes["tb_or_cancer"].description = "A logic node: yes when the patient has tuberculosis or lung cancer."
    net.nodes["lung_cancer"].target = True
    return net


def _example_source(measure, value, lo="", hi="", where="Table 2", used=True) -> Source:
    return Source(citation="Example entry (not a real paper). Replace with the citation your number comes from.",
                  measure=measure, value=value, ci_low=lo, ci_high=hi, location=where, study_type="example",
                  quote="Example excerpt: this is where the sentence quoted from the paper goes.", used=used)


def sample_web() -> Network:
    """A small made-up health network showing submodels, the four ways to define a node, intervals,
    embedded sources, tags and a reference-only arrow. Every number is illustrative."""
    net = Network("Sample health network (made-up numbers)")
    net.description = ("A made-up web for trying things out. Every number is illustrative and none comes from the "
                       "literature. It shows sections, independent causes, risk factors with intervals, embedded "
                       "sources and a reference-only arrow.")
    yn = ["yes", "no"]
    life = net.add_submodel("Lifestyle", x=200, y=90)
    mind = net.add_submodel("Mental health and sleep", x=720, y=90)
    comp = net.add_submodel("Complications", x=200, y=450)
    net.tag_colors.update({"risk factor": "#59A14F", "diagnosis": "#4C78A8", "finding": "#B8962E", "complication": "#B6586B"})
    a = net.add_node
    a("inactivity", "Physical inactivity", states=yn, cpt=[0.3, 0.7], x=120, y=80, submodel=life.id, tags=["risk factor"])
    a("smoking", "Smoking", states=yn, cpt=[0.2, 0.8], x=360, y=80, submodel=life.id, tags=["risk factor"])
    a("obesity", "Obesity", states=yn, parents=["inactivity"], cpt=[0.45, 0.55, 0.25, 0.75], x=120, y=250,
      submodel=life.id, tags=["risk factor"])
    a("depression", "Depression", states=yn, cpt=[0.1, 0.9], x=120, y=80, submodel=mind.id, tags=["diagnosis"])
    sa = a("sleep_apnea", "Sleep apnea", states=yn, parents=["obesity"], x=360, y=80, submodel=mind.id, tags=["diagnosis"])
    sa.def_type = "effects"
    sa.effects = {"scale": "odds", "baseline": [0.04, 0.96], "ref": {}, "factors": {"obesity": {"yes": {"v": [4.0], "lo": [3.0], "hi": [5.3]}}}}
    dm = a("type2_diabetes", "Type 2 diabetes", states=yn, parents=["obesity", "depression", "inactivity"], x=420, y=270,
           tags=["diagnosis"])
    dm.def_type = "effects"
    dm.effects = {"scale": "odds", "baseline": [0.06, 0.94], "baseline_ci": [0.05, 0.07], "ref": {},
                  "factors": {"obesity": {"yes": {"v": [3.5], "lo": [2.8], "hi": [4.4]}},
                              "depression": {"yes": {"v": [1.4], "lo": [1.1], "hi": [1.7]}},
                              "inactivity": {"yes": {"v": [1.3], "lo": [1.1], "hi": [1.6]}}}}
    dm.target = True
    dm.icd10 = "E11"
    dm.description = "Diagnosed type 2 diabetes. Defined with risk factors: a baseline risk and one odds ratio per factor."
    dm.status = "needs review"
    dm.sources.append(_example_source("OR", "3.5", "2.8", "4.4"))
    dm.sources.append(_example_source("OR", "1.4", "1.1", "1.7", "Table 3"))
    ht = a("hypertension", "Hypertension", states=yn, parents=["obesity", "sleep_apnea"], x=660, y=270, tags=["diagnosis"])
    ht.def_type = "noisy"
    ht.noisy = {"leak": [0.15, 0.85], "strengths": {"obesity": {"yes": [0.30, 0.70]}, "sleep_apnea": {"yes": [0.35, 0.65]}},
                "ci": {"sleep_apnea": {"yes": [0.25, 0.45]}}}
    ht.description = "Defined with independent causes (noisy-OR): each cause alone, plus a background rate."
    ckd = a("ckd", "Chronic kidney disease", states=yn, parents=["type2_diabetes", "hypertension"], x=120, y=80,
            submodel=comp.id, tags=["complication"])
    ckd.def_type = "noisy"
    ckd.noisy = {"leak": [0.03, 0.97], "strengths": {"type2_diabetes": {"yes": [0.20, 0.80]}, "hypertension": {"yes": [0.12, 0.88]}}}
    chd = a("chd", "Coronary heart disease", states=yn, parents=["type2_diabetes", "hypertension", "smoking"], x=380, y=80,
            submodel=comp.id, tags=["complication"])
    chd.def_type = "effects"
    chd.effects = {"scale": "odds", "baseline": [0.04, 0.96], "ref": {},
                   "factors": {"type2_diabetes": {"yes": {"v": [2.0], "lo": [1.6], "hi": [2.5]}},
                               "hypertension": {"yes": {"v": [1.8]}}, "smoking": {"yes": {"v": [2.2]}}}}
    chd.target = True
    a("retinopathy", "Retinopathy", states=yn, parents=["type2_diabetes"], cpt=[0.25, 0.75, 0.01, 0.99], x=640, y=80,
      submodel=comp.id, tags=["complication"])
    hb = a("hba1c", "HbA1c test", states=["6.5 or more", "below 6.5"], parents=["type2_diabetes"],
           cpt=[0.85, 0.15, 0.05, 0.95], x=420, y=450, tags=["finding"])
    hb.description = "A test node: sensitivity 85%, specificity 95% (made up)."
    hb.sources.append(_example_source("Sensitivity", "0.85", "0.80", "0.89", "Table 1"))
    hb.sources.append(_example_source("Specificity", "0.95", "0.93", "0.97", "Table 1"))
    fat = a("fatigue", "Fatigue", states=yn, parents=["type2_diabetes", "depression", "sleep_apnea"], x=920, y=450,
            tags=["finding"])
    fat.def_type = "expression"
    fat.expression = "noisy_or(0.3*type2_diabetes, 0.5*depression, 0.4*sleep_apnea, leak=0.1)"
    fat.description = "Defined with a formula."
    arc = net.arcs[("depression", "type2_diabetes")]
    arc.sources.append(_example_source("OR", "1.4", "1.1", "1.7", "Table 3"))
    arc.notes = "Example of information embedded in an arrow."
    back = net.add_arc("type2_diabetes", "depression", used=False)
    back.sources.append(_example_source("HR", "1.2", "1.0", "1.4", "Figure 2", used=False))
    back.notes = "Reference only: the reverse direction is also reported, kept here without affecting the calculation."
    net.arcs[("obesity", "type2_diabetes")].sources.append(_example_source("OR", "3.5", "2.8", "4.4"))
    return net



def _bar_chart_png(values, colors, width=360, height=220) -> bytes:
    """A small bar chart as PNG bytes, drawn without any drawing library (used as an example picture)."""
    white, ink = (255, 255, 255), (70, 78, 90)
    px = [[white] * width for _ in range(height)]

    def rect(x0, y0, x1, y1, color):
        for y in range(max(0, y0), min(height, y1)):
            row = px[y]
            for x in range(max(0, x0), min(width, x1)):
                row[x] = color
    left, base, top = 40, height - 30, 20
    rect(left, top, left + 2, base, ink)                    # axes
    rect(left, base, width - 20, base + 2, ink)
    for g in range(1, 5):                                   # light grid lines
        y = base - int((base - top) * g / 4)
        rect(left + 2, y, width - 20, y + 1, (226, 230, 235))
    slot = (width - 20 - left) // max(1, len(values))
    for i, v in enumerate(values):
        h = int((base - top) * max(0.0, min(1.0, v)))
        x = left + i * slot + slot // 4
        rect(x, base - h, x + slot // 2, base, colors[i % len(colors)])
    raw = b"".join(b"\x00" + bytes(c for p_ in row for c in p_) for row in px)

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _made_up(title, measure="", value="", lo="", hi="", where="", used=False, study_type="example",
             **more) -> Source:
    return Source(citation=f"Example entry (not a real study): {title}", measure=measure, value=value, ci_low=lo, ci_high=hi,
                  location=where, study_type=study_type, used=used, **more)


def late_delivery() -> Network:
    """A small made-up network about parcels arriving late. It uses every way of holding information: sections,
    a table with an interval, risk factors, independent causes, an equation, several studies on one arrow,
    one study filed in two places, a picture on a study, an arrow kept for reference, and fields of your own."""
    net = Network("Late delivery (made-up numbers)")
    net.description = ("A made-up example about parcels that arrive late. Every number and every study in it is invented "
                       "to show where things go; none is real. Click a node or an arrow and look at its tabs on the right.")
    net.custom = {"Owner": "Example team"}
    yn = ["yes", "no"]
    road = net.add_submodel("Road conditions", x=300, y=80)
    crew = net.add_submodel("Driver and vehicle", x=680, y=240)
    road.description = "What the day is like on the road."
    crew.description = "Who drives, and in what."
    net.tag_colors.update({"cause": "#59A14F", "outcome": "#4C78A8", "measurement": "#B8962E"})
    a = net.add_node
    weather = a("bad_weather", "Bad weather", states=yn, cpt=[0.2, 0.8], x=120, y=80, submodel=road.id, tags=["cause"])
    a("rush_hour", "Rush hour", states=yn, cpt=[0.3, 0.7], x=380, y=80, submodel=road.id, tags=["cause"])
    traffic = a("heavy_traffic", "Heavy traffic", states=yn, parents=["bad_weather", "rush_hour"],
                cpt=[0.9, 0.1, 0.5, 0.5, 0.6, 0.4, 0.1, 0.9], x=300, y=240, tags=["cause"])
    traffic.description = "A table: one column for each combination of weather and rush hour."
    traffic.table_lo = traffic.table * float("nan")
    traffic.table_hi = traffic.table * float("nan")
    traffic.table_lo[0, 0, 0], traffic.table_hi[0, 0, 0] = 0.8, 0.95
    a("experienced_driver", "Experienced driver", states=yn, cpt=[0.6, 0.4], x=120, y=80, submodel=crew.id, tags=["cause"])
    a("breakdown", "Vehicle breakdown", states=yn, cpt=[0.02, 0.98], x=380, y=80, submodel=crew.id, tags=["cause"])
    dist = a("distance", "Distance", states=["short", "medium", "long"], cpt=[0.5, 0.35, 0.15], x=80, y=400,
             tags=["measurement"])
    for st, (lo, hi) in zip(dist.states, [(0, 10), (10, 50), (50, 200)]):
        st.lo, st.hi = lo, hi
    dist.ordered = True
    dist.description = "Kilometres, in three ranges. An equation that uses Distance works with the middle of each range."
    late = a("late_delivery", "Late delivery", states=yn, parents=["heavy_traffic", "breakdown", "experienced_driver"],
             x=490, y=400, tags=["outcome"])
    late.def_type = "effects"
    late.effects = {"scale": "odds", "baseline": [0.05, 0.95], "baseline_ci": [0.04, 0.06], "ref": {},
                    "factors": {"heavy_traffic": {"yes": {"v": [3.2], "lo": [2.1], "hi": [4.9]}},
                                "breakdown": {"yes": {"v": [12.0]}},
                                "experienced_driver": {"yes": {"v": [0.6], "lo": [0.4], "hi": [0.9]}}}}
    late.target = True
    late.status = "needs review"
    late.description = ("Risk factors: a baseline chance of 5% and one odds ratio per factor, typed as reported. "
                        "No table to fill in.")
    late.custom = {"Owner": "Dispatch", "Reviewed": "not yet"}
    a("damaged_parcel", "Damaged parcel", states=yn, cpt=[0.03, 0.97], x=700, y=560, tags=["cause"])
    comp = a("complaint", "Customer complaint", states=yn, parents=["late_delivery", "distance"], x=280, y=560,
             tags=["outcome"])
    comp.def_type = "expression"
    comp.expression = "logistic(-3.5 + 2.4*late_delivery + 0.012*distance)"
    comp.description = ("An equation (a logistic regression) in place of a table: lateness adds 2.4 to the log-odds of a "
                        "complaint, each kilometre adds 0.012.")
    refund = a("refund", "Refund requested", states=yn, parents=["complaint", "damaged_parcel"], x=490, y=720, tags=["outcome"])
    refund.def_type = "noisy"
    refund.noisy = {"leak": [0.01, 0.99], "strengths": {"complaint": {"yes": [0.4, 0.6]}, "damaged_parcel": {"yes": [0.7, 0.3]}},
                    "ci": {"damaged_parcel": {"yes": [0.6, 0.8]}}}
    refund.description = "Independent causes: each cause alone, plus a small background chance."

    # where the numbers come from (all invented)
    depot = dict(paper_id="EX-1", year="2024", population="Parcels from one depot", n="12,400")
    arc = net.arcs[("heavy_traffic", "late_delivery")]
    arc.relation = "raises the chance of"
    arc.description = "Slow roads leave less slack in the delivery window."
    arc.custom = {"Mechanism": "longer driving time"}
    used = _made_up("depot records 2024", "OR", "3.2", "2.1", "4.9", "Table 2", used=True, adjustment="distance, driver",
                    quote="Example excerpt: the sentence copied from the study goes here.", study_type="Cohort",
                    journal="Example journal A", impact_factor="5.2", citations="140", corrections="None found", **depot)
    arc.sources.append(used)
    arc.sources.append(_made_up("courier survey", "OR", "2.6", "1.8", "3.7", "Table 4", paper_id="EX-2", year="2022",
                                population="Self-reported by couriers", n="830", study_type="Survey",
                                journal="Example journal B", impact_factor="2.1", citations="35", corrections="Corrected",
                                correction_note="Example notice, 2023"))
    arc.sources.append(_made_up("city pilot", "RR", "1.9", "1.4", "2.6", "Figure 3", paper_id="EX-3", year="2023",
                                population="One city, six weeks", n="2,150", study_type="Randomized trial",
                                journal="Example journal C", impact_factor="8.4", citations="61", corrections="Retracted",
                                correction_note="Example notice, 2024"))
    chart = Attachment(name="late by traffic (made-up figure).png", mime="image/png",
                       blob=net.add_blob(_bar_chart_png([0.14, 0.05], [(76, 120, 168), (160, 170, 182)])),
                       caption="Made-up figure: share of parcels late with heavy traffic (left) and without (right).",
                       source=used.uid)
    used.figures.append(chart.uid)
    arc.attachments.append(chart)
    late.sources.append(_made_up("depot records 2024", "Proportion", "0.05", "0.04", "0.06", "Table 1", used=True, **depot))
    traffic.sources.append(_made_up("depot records 2024", "Proportion", "0.90", "0.80", "0.95", "Table 1", used=True,
                                    comparator="bad weather and rush hour", **depot))
    net.arcs[("experienced_driver", "late_delivery")].relation = "lowers the chance of"
    net.arcs[("experienced_driver", "late_delivery")].sources.append(
        _made_up("driver training review", "OR", "0.6", "0.4", "0.9", "Table 2", used=True, paper_id="EX-4", year="2021"))
    net.arcs[("bad_weather", "heavy_traffic")].relation = "raises the chance of"
    net.arcs[("late_delivery", "complaint")].relation = "causes"
    ref = net.add_arc("rush_hour", "late_delivery", used=False)
    ref.relation = "is associated with"
    ref.notes = ("Kept for reference: in this model rush hour acts through heavy traffic, so this arrow holds its two "
                 "studies and changes no result.")
    ref.sources.append(_made_up("courier survey", "OR", "1.7", "1.2", "2.4", "Table 4", paper_id="EX-2", year="2022"))
    ref.sources.append(_made_up("city pilot", "RR", "1.3", "1.0", "1.7", "Figure 3", paper_id="EX-3", year="2023"))
    weather.notes = "Example of a note on a node."
    return net


def screening_test() -> Network:
    """A condition and a test for it, defined by sensitivity and specificity."""
    net = Network("A test and a condition (made-up numbers)")
    net.description = ("The smallest useful network. A condition with 2% prevalence and a test with 90% sensitivity "
                       "and 95% specificity. Click “positive” to see how likely the condition is after a positive test.")
    d = net.add_node("condition", "Condition", states=["present", "absent"], cpt=[0.02, 0.98], x=300, y=120)
    t = net.add_node("test", "Test result", states=["positive", "negative"], parents=["condition"],
                     cpt=[0.90, 0.10, 0.05, 0.95], x=300, y=320)
    d.target = True
    d.description = "Prevalence 2%: how common the condition is before testing."
    t.description = "Sensitivity 90% (positive when present), specificity 95% (negative when absent)."
    t.sources.append(_example_source("Sensitivity", "0.90", "", "", "Table 1"))
    t.sources.append(_example_source("Specificity", "0.95", "", "", "Table 1"))
    return net


def noisy_example() -> Network:
    net = Network("Independent causes, noisy-OR (made-up numbers)")
    net.description = "An alarm can be set off by smoke or by steam, each on its own. Three numbers describe it."
    net.add_node("smoke", "Smoke", cpt=[0.1, 0.9], x=160, y=100)
    net.add_node("steam", "Steam", cpt=[0.08, 0.92], x=460, y=100)
    c = net.add_node("alarm", "Alarm", parents=["smoke", "steam"], x=310, y=300)
    c.def_type = "noisy"
    c.noisy = {"leak": [0.05, 0.95], "strengths": {"smoke": {"yes": [0.6, 0.4]}, "steam": {"yes": [0.4, 0.6]}}}
    c.target = True
    c.description = "Smoke alone sets the alarm off 60% of the time, steam alone 40%, and 5% of the time it goes off for other reasons."
    return net


def effects_example() -> Network:
    net = Network("Risk factors, odds ratios (made-up numbers)")
    net.description = "A baseline risk and one reported odds ratio per risk factor. Made-up numbers."
    net.add_node("worn_part", "Worn part", cpt=[0.1, 0.9], x=160, y=100)
    net.add_node("overheating", "Overheating", cpt=[0.3, 0.7], x=460, y=100)
    d = net.add_node("failure", "Machine failure", parents=["worn_part", "overheating"], x=310, y=300)
    d.def_type = "effects"
    d.effects = {"scale": "odds", "baseline": [0.08, 0.92], "ref": {},
                 "factors": {"worn_part": {"yes": {"v": [1.37], "lo": [1.14], "hi": [1.63]}},
                             "overheating": {"yes": {"v": [2.1], "lo": [1.7], "hi": [2.6]}}}}
    d.target = True
    d.description = "Baseline 8%. Worn part OR 1.37, overheating OR 2.1. The ratios are stored as typed."
    return net


def decision_example() -> Network:
    net = Network("Repair or wait (made-up numbers)")
    net.description = ("A decision with a utility. Repairing costs 10 and removes the harm of the fault; "
                       "a fault left alone costs 100. Enter the inspection result and watch the best option change.")
    net.add_node("fault", "Fault", states=["present", "absent"], cpt=[0.3, 0.7], x=160, y=100)
    net.add_node("inspection", "Inspection result", states=["positive", "negative"], parents=["fault"],
                 cpt=[0.9, 0.1, 0.1, 0.9], x=160, y=300)
    net.add_node("repair", "Repair", kind="decision", states=["repair", "wait"], x=470, y=100)
    u = net.add_node("outcome", "Outcome score", kind="utility", parents=["fault", "repair"], x=470, y=300)
    net.set_table("outcome", [-10, -100, -10, 0])
    u.description = "Score of each combination: repairing always costs 10; waiting costs 100 if the fault is present."
    net.nodes["fault"].target = True
    return net


EXAMPLES = [
    ("delivery", "Late delivery", "A general example with everything in it: sections, an equation, studies and a picture on "
                                  "arrows. Made-up numbers.", late_delivery),
    ("test", "A test and a condition", "Sensitivity, specificity and how common the condition is, in two nodes.", screening_test),
    ("noisy", "Independent causes", "Noisy-OR: one number per cause.", noisy_example),
    ("effects", "Risk factors", "A baseline risk and odds ratios.", effects_example),
    ("decision", "Repair or wait", "A decision node and a utility node.", decision_example),
    ("asia", "Asia (textbook)", "The classic textbook network from medicine: smoking, lung cancer, X-ray.", asia),
    ("sample", "Sample health network", "A health example: sections, risk factors with intervals, embedded sources. "
                                        "Made-up numbers.", sample_web),
]


def by_key(key: str) -> Network:
    for k, _t, _d, fn in EXAMPLES:
        if k == key:
            return fn()
    raise KeyError(key)
