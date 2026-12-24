"""Medical mode: nodes are sorted the way a visit note is laid out (who the person is, what they report, what is found,
what the lab says, ...). A node keeps its general evidence type as well, so switching the mode never loses anything."""
from __future__ import annotations

import re
from functools import lru_cache

DEMOGRAPHICS, SIGNS, SYMPTOMS, VITALS = "Demographics", "Signs", "Symptoms", "Vital signs"
LAB, IMAGING, MEDICATIONS = "Lab work", "Imaging and other tests", "Medications"
ALLERGIES, IMMUNIZATIONS = "Allergies", "Immunizations"
HISTORY, PROCEDURES, FAMILY, SOCIAL = "Medical history", "Procedures", "Family history", "Social history"
SCORES, DIAGNOSES, COMPLICATIONS, OUTCOMES = "Risk scores", "Diagnoses", "Complications", "Outcomes"

# name: what belongs there
TYPES = {
    DEMOGRAPHICS: "Age, sex, ethnicity, schooling, where someone lives",
    SIGNS: "What is found on examination",
    SYMPTOMS: "What the person reports",
    VITALS: "Blood pressure, pulse, temperature, height, weight, BMI, waist",
    LAB: "Blood and urine tests, such as hemoglobin A1c",
    IMAGING: "Scans, X-rays, ECG and other tests",
    MEDICATIONS: "What is taken now or was taken",
    ALLERGIES: "Allergies and intolerances",
    IMMUNIZATIONS: "Vaccines",
    HISTORY: "What happened before",
    PROCEDURES: "Surgery and other procedures",
    FAMILY: "What runs in the family",
    SOCIAL: "Smoking, alcohol, food, activity, sleep, work, surroundings",
    SCORES: "Scores and questionnaires",
    DIAGNOSES: "Conditions, on the problem list or in the assessment",
    COMPLICATIONS: "What a condition leads to",
    OUTCOMES: "What happens later",
}
ORDER = {t: i for i, t in enumerate(TYPES)}

_ALIASES = {
    "demographic": DEMOGRAPHICS, "sign": SIGNS, "physical examination": SIGNS, "examination": SIGNS, "exam": SIGNS,
    "symptom": SYMPTOMS, "ros": SYMPTOMS, "review of systems": SYMPTOMS, "vitals": VITALS, "vital sign": VITALS,
    "lab": LAB, "labs": LAB, "laboratory": LAB, "laboratory test": LAB, "laboratory tests": LAB, "lab tests": LAB, "lab test": LAB,
    "imaging": IMAGING, "imaging and tests": IMAGING, "diagnostic imaging": IMAGING,
    "medication": MEDICATIONS, "medicine": MEDICATIONS, "medicines": MEDICATIONS, "current medications": MEDICATIONS, "drug": MEDICATIONS,
    "allergy": ALLERGIES, "allergies/intolerance": ALLERGIES, "immunization": IMMUNIZATIONS, "vaccine": IMMUNIZATIONS,
    "past medical history": HISTORY, "history": HISTORY, "pmh": HISTORY,
    "procedure": PROCEDURES, "surgical history": PROCEDURES, "surgery": PROCEDURES, "surgeries": PROCEDURES,
    "risk score": SCORES, "score": SCORES, "diagnosis": DIAGNOSES, "assessment": DIAGNOSES, "problem": DIAGNOSES,
    "complication": COMPLICATIONS, "outcome": OUTCOMES, **{t.lower(): t for t in TYPES},
}
# evidence types that only a medical network uses
_TELLS = {"disease", "complication", "comorbidity", "symptom", "test or biomarker", "genetic"}

_FAMILY = re.compile(r"\bfamily (history|member)|\b(parent|mother|father|sibling|brother|sister|relative)s? (with|had|has)\b", re.I)
_BEFORE = re.compile(r"^(history of|previous|prior|past|earlier|former|ever had)\b|\bever told\b", re.I)
_ALLERGY = re.compile(r"\ballerg(y|ies|ic)\b(?! rhinitis)", re.I)
_VACCINE = re.compile(r"\bvaccin|\bimmuni[sz]ation", re.I)
_VITAL = re.compile(r"\b(blood pressure|systolic|diastolic|body mass|bmi|heart rate|pulse rate|^pulse|respiratory rate|(body )?temperature|fever"
                    r"|oxygen saturation|spo2|body weight|weight|height|waist|hip ratio|body fat|(abdominal|central) obesity)\b", re.I)
_WEIGHT_CHANGE = re.compile(r"\bweight (loss|gain|change)|\b(lost|gained) weight\b", re.I)
_IMAGING = re.compile(r"\b(ecg|ekg|electrocardiogram|echocardiogra\w+|x-?rays?|radiograph\w*|ultrasound|sonogra\w+|ct|mri|pet|dexa|scans?|imaging"
                      r"|ankle-brachial|artery index|spirometry|biopsy|endoscopy|colonoscopy|visceral fat area|bone density|fitness|treadmill|eeg)\b", re.I)
_SCORE = re.compile(r"\b(score|scores|questionnaire|risk model|findrisc)\b", re.I)
_PROCEDURE = re.compile(r"ectomy\b|plasty\b|\b(surger(y|ies)|surgical|operation|transplant\w*|implant\w*|bypass|catheter\w*|dialysis|procedure|amputation|radiotherapy|stent\w*)\b", re.I)
_AGE = re.compile(r"^(older |younger |higher )?age\b|^(fe)?male\b|\bsex$|\bgender\b|\bethnic\w*|\brace\b", re.I)
_CONDITION = re.compile(r"\b(obesity|overweight|obese|prediabetes|hypertension)\b", re.I)
_SOCIAL = re.compile(r"\b(smok\w+|tobacco|alcohol|drink(ing|er)|diet|coffee|exercise|physical(ly)? activ\w+|activity|sleep|sitting|job|work|occupation\w*"
                     r"|noise|dust|pollution|pm2\.?5|pesticides?|arsenic|phthalates?|exposure|lonel\w+|housing|income|napping)\b", re.I)
_LAB = re.compile(r"\b(hba1c|a1c|h(a)?emoglobin|glucose|blood sugar|glucose control|cholesterol|ldl|hdl|triglycerides?|creatinine|egfr|albumin\w*|crp|c-reactive"
                  r"|ferritin|platelets?|white blood cells?|vitamin (b12|d)|tsh|bilirubin|sodium|potassium|genetic|gene)\b", re.I)


@lru_cache(maxsize=20000)
def sort_out(evidence_type: str, name: str = "") -> str:
    """The section of a note something belongs to, from its general evidence type and its name. Your own words stay as
    they are, and "" means that nothing tells."""
    e = evidence_type.strip()
    k = e.lower()
    if k in ORDER_LOWER:
        return ORDER_LOWER[k]
    if _ALLERGY.search(name):
        return ALLERGIES
    if _FAMILY.search(name):
        return FAMILY
    if _VACCINE.search(name):
        return IMMUNIZATIONS
    if k == "symptom":
        return SYMPTOMS
    if k in ("disease", "comorbidity", "complication"):
        return HISTORY if _BEFORE.search(name) else COMPLICATIONS if k == "complication" else DIAGNOSES
    if k == "treatment":
        return PROCEDURES if _PROCEDURE.search(name) else MEDICATIONS
    if k == "behavior":
        return SOCIAL
    if k in ("outcome", "prognosis"):
        return LAB if re.search(r"glucose control", name, re.I) else OUTCOMES
    if k == "genetic":
        return LAB
    if k == "demographic":
        return VITALS if _VITAL.search(name) else DEMOGRAPHICS
    if k == "test or biomarker":
        return SCORES if _SCORE.search(name) else IMAGING if _IMAGING.search(name) else VITALS if _VITAL.search(name) else LAB
    if k == "sign":
        return SYMPTOMS if _WEIGHT_CHANGE.search(name) else IMAGING if _IMAGING.search(name) else VITALS if _VITAL.search(name) else SIGNS
    if k in _ALIASES:
        return _ALIASES[k]
    if k not in ("", "risk factor", "base rate", "not sorted"):
        return e
    if not name:
        return HISTORY if k == "risk factor" else ""
    if _BEFORE.search(name) and not _SOCIAL.search(name):
        return HISTORY
    for rule, t in ((_SCORE, SCORES), (_WEIGHT_CHANGE, SYMPTOMS), (_CONDITION, DIAGNOSES), (_SOCIAL, SOCIAL), (_LAB, LAB),
                    (_AGE, DEMOGRAPHICS), (_IMAGING, IMAGING)):
        if rule.search(name):
            return t
    if k == "risk factor":
        return VITALS if _VITAL.search(name) and "birth" not in name.lower() and "pregnan" not in name.lower() else HISTORY
    return VITALS if _VITAL.search(name) else ""


ORDER_LOWER = {t.lower(): t for t in TYPES}


def clean(text: str) -> str:
    """A type as it was typed or read from a file, in the spelling used here. Other words stay."""
    text = str(text or "").strip()
    return _ALIASES.get(text.lower(), text)


def looks_medical(net) -> bool:
    return any(n.diagnostic_type or n.evidence_type.strip().lower() in _TELLS or n.evidence_type.strip().lower() in ORDER_LOWER
               for n in net.nodes.values())


def is_on(net) -> bool:
    """Whether a network is in medical mode. A file that does not say is, when it has types only a medical one has."""
    said = net.settings.get("medical")
    return looks_medical(net) if said is None else bool(said)


def kind(obj, medical: bool, name: str | None = None) -> str:
    """The type shown for a node or a study: the section of the note in medical mode, else its evidence type."""
    if obj is None:
        return ""
    if not medical:
        return obj.evidence_type.strip()
    return getattr(obj, "diagnostic_type", "") or sort_out(obj.evidence_type, getattr(obj, "name", "") if name is None else name)


def study_kind(src, net, holder=None) -> str:
    """The type shown for a study. A study of the same evidence type as the node it is about goes where that node goes."""
    t = src.evidence_type.strip()
    if not is_on(net) or not t:
        return t
    ids = [holder.id] if holder is not None and hasattr(holder, "evidence_type") and hasattr(holder, "states") else \
        [holder.parent, holder.child] if hasattr(holder, "child") else []
    for i in ids:
        n = net.nodes.get(i)
        if n is not None and n.evidence_type.strip().lower() == t.lower():
            return kind(n, True)
    return sort_out(t)


def place(t: str) -> tuple:
    """Where a type goes in a list: the order of a note, then other words by the alphabet, then no type."""
    return (0, ORDER[t], "") if t in ORDER else (1, 0, t.lower()) if t else (2, 0, "")


def counts(net, medical: bool = True) -> list[tuple[str, int]]:
    """(type, how many nodes), in order."""
    out: dict[str, int] = {}
    for n in net.nodes.values():
        t = kind(n, medical)
        out[t] = out.get(t, 0) + 1
    return sorted(out.items(), key=lambda x: place(x[0]))


# ------------------------------------------------------------------ what a paper means by the words in "Adjusted for"

# (the name of a node, how papers write it). The first line whose left side fits the name counts, so narrow ones come first.
_SAME = [(re.compile(a, re.I), re.compile(b, re.I)) for a, b in (
    (r"\bfamily (history|member)|\bparent", r"family history|famil\w+|parental|parents|hereditary"),
    (r"gestational", r"gestational"),
    (r"\bduration\b", r"duration"),
    (r"blood pressure (medicine|medication|drug)|antihypertens", r"antihypertens\w*|blood pressure[- ](lowering|medic\w*|drugs?)"),
    (r"\bstatin|cholesterol (medicine|medication)", r"statins?|lipid[- ]lowering|antihyperlipid\w*"),
    (r"insulin (treatment|use|therapy)|\bon insulin", r"insulin (use|treatment|therapy)|use of insulin|hypoglyc\w+ treatment"),
    (r"insulin resistance|high insulin", r"insulin resistance|homa\b|homa-ir|fasting insulin"),
    (r"waist|abdominal obesity|central obesity|hip ratio", r"waist|abdominal|central (obesity|adiposity)|\bwhr\b|\bwc\b"),
    (r"body mass( index)?|\bbmi\b|obes|overweight|body weight|body fat", r"\bbmi\b|body[- ]mass|obes\w*|adipos\w*|overweight|(?<!birth )(body ?)?\bweight\b"),
    (r"type 1 diabetes", r"type ?(1|i)\b( diabetes)?|\bt1dm?\b"),
    (r"prediabetes", r"pre-?diabetes|impaired (fasting )?glucose"),
    (r"low blood sugar|hypoglyc", r"hypoglyc\w*|low blood (sugar|glucose)"),
    (r"hba1c|a1c|glucose|blood sugar|glyc[a]?emic", r"hba1c|\ba1c\b|gluc\w+|glyc\w+|h(a)?emoglobin a1c|blood sugar"),
    (r"retinopathy", r"retinopathy"),
    (r"neuropathy", r"neuropath\w+"),
    (r"nephropathy|kidney|albuminuria|egfr|dialysis", r"nephropathy|kidney|renal|e?gfr|creatinine|albuminuria|ckd"),
    (r"foot", r"foot|feet"),
    (r"\bdiabetes\b", r"diabet\w*|\bt2dm?\b|\bdm\b"),
    (r"blood pressure|hypertension|systolic|diastolic", r"blood pressure|\bhypertens\w*|\bs?bp\b|\bdbp\b|systolic|diastolic"),
    (r"triglyceride", r"triglycer\w*|triacylgly\w*|\btg\b|blood fats|lipids?|dyslipid\w*"),
    (r"\bhdl\b", r"\bhdl\b|high-density|lipids?|dyslipid\w*"),
    (r"\bldl\b", r"\bldl\b|low-density|lipids?|dyslipid\w*"),
    (r"cholesterol|blood fats|lipid", r"cholesterol|lipids?|dyslipid\w*|hyperlipid\w*"),
    (r"smok|tobacco", r"smok\w*|tobacco|cigarettes?"),
    (r"alcohol|drinking", r"alcohol|drink\w*"),
    (r"physical(ly)? (in)?activ|exercise|sitting", r"physical(ly)? (in)?activ\w*|exercise|sedentary|sitting|leisure"),
    (r"\bdiet|food|meat|fruit|vegetable", r"diet\w*|energy intake|nutrition|fruit|vegetables?"),
    (r"schooling|education|\bincome\b|social status", r"educat\w*|schooling|income|socio-?economic\w*|\bses\b|deprivation|wealth"),
    (r"ethnic|\brace\b", r"ethnic\w*|\brace\b|racial"),
    (r"\b(fe)?male\b|\bsex\b|\bgender\b", r"\bsex\b|gender"),
    (r"\bage\b", r"\bage\b|\bages\b"),
    (r"coronary|heart attack|myocardial|heart disease", r"coronary|heart disease|heart attack|myocardial|cardiovascular|\bcvd\b|\bchd\b"),
    (r"cardiovascular", r"cardiovascular|\bcvd\b|heart disease"),
    (r"heart failure", r"heart failure"),
    (r"stroke", r"stroke|cerebrovascular"),
    (r"c-reactive|inflammation", r"c-reactive|\bcrp\b|inflamm\w*|interleukin"),
    (r"depress", r"depress\w*"),
    (r"sleep apn", r"apn\w+"),
    (r"insomnia|sleep", r"sleep\w*|insomnia"),
)]
# what holds the word "diabetes" (or "insulin", ...) and means something else
_ELSE = re.compile(r"(family|parental|familial|maternal|paternal)( history)?( of| with)?\s+(type \d )?(diabet\w*|t2dm?|dm)\b|gestational diabetes|pre-?diabet\w*"
                   r"|duration of (type \d )?(diabet\w*|t2dm?|dm)\b|(diabet\w*|t2dm?|dm) duration|(anti-?diabet\w*|(diabet\w*|t2dm?) (medic\w*|treatment|drugs?|therapy))", re.I)
_TYPE1, _TYPE2 = re.compile(r"\btype ?(1|i)\b|\bt1dm?\b", re.I), re.compile(r"\btype ?(2|ii)\b|\bt2dm?\b", re.I)


# what holds a node's word and means another thing: (the name of the node, what does not count in the text)
_OTHER = [(re.compile(a, re.I), re.compile(b, re.I)) for a, b in (
    (r"\bage\b", r"\bage at (the )?(first|menarche|menopause|diagnosis|onset)\b( \w+)?|\b(gestational|maternal|paternal|parental|mothers?'?s?|fathers?'?s?|bone|biological) age\b"),
    (r"smok|tobacco", r"\b(passive|second[- ]?hand|maternal|paternal|parental|environmental)( tobacco)? smok\w*|\bsmoking (in|during) pregnancy"),
    (r"alcohol|drinking", r"\bnon-?alcohol\w*|\b(soft|sweetened|sugary|energy) drinks?\b|\bdrinking water\b"),
    (r"\bsex\b|\bgender\b", r"\bsex[- ]hormones?\b|\bsex[- ]specific\b"),
    (r"insomnia|sleep(?! apn)", r"\bsleep[- ]apn\w+|\bsleep[- ]disordered breathing"),
    (r"\bfamil|\bparent", r"\b(family|household|parental|parents?'?) (income|educat\w*|size|structure|status|socio\w*|occupation|support|smoking)"),
)]
# words that do not make a name narrower: "Chronic kidney disease" is what papers call kidney disease, "Kidney cancer" is not
_WIDE = set("""a about abnormal adult adults an and any at being blood by chronic cholesterol condition control current currently daily day diabetes diabetic
    diagnosed disease diseases disorder doctor duration ever fasting for former function group groups healthy heavy high higher history hours in intake is lack
    large least length less level levels little long low lower mild moderate more no not of older on or over overall per percentage peripheral poor problem
    problems protein quality regular severe share short small status than the time to told too total type under unhealthy unknown use usual very with years
    younger""".split())


@lru_cache(4096)
def words_for(name: str):
    """The pattern for how papers write what this node is about. None when nothing is known about it, or when its name says
    something narrower: "Age at first period" is not age. What stands in brackets only explains a name."""
    bare = re.sub(r"\([^()]*\)", lambda m: " " * len(m[0]), name)
    line = next((x for t in (bare, name) for x in _SAME if x[0].search(t)), None)
    if line is None:
        return None
    found = [m.span() for p in line for m in p.finditer(bare)]
    for w in re.finditer(r"\w+", bare):
        if len(w[0]) > 1 and not w[0].isdigit() and w[0].lower() not in _WIDE and not any(a < w.end() and w.start() < b for a, b in found):
            return None
    return line[1]


def without_lookalikes(name: str, text: str) -> str:
    """The text without phrases that hold a node's word and mean another thing: "diabetes duration" is not diabetes."""
    if words_for(name) is not None:
        for node, other in _OTHER:
            if node.search(name):
                text = other.sub(" ", text)
    if not re.search(r"\bdiabetes\b", name, re.I) or re.search(r"famil|parent|gestation|duration|type 1", name, re.I):
        return text
    if _TYPE1.search(text) and not _TYPE2.search(text):
        return ""
    return _ELSE.sub(" ", text)


@lru_cache(4096)
def known_word(text: str) -> bool:
    """Does the text name anything that studies usually adjust for?"""
    return any(words.search(text) for _node, words in _SAME)
