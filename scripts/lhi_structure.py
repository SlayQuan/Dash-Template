"""Leading Health Issues sub-chapters and subsections.

The statewide place dashboard maps 210 CHIRS indicators to
08-leading-health-issues. This module is the taxonomy those rows use:
each title belongs to one sub-chapter and one subsection. Public-source
titles already on the chapter map use the same tree, plus a few topics
that CHIRS does not publish (health status, mental health, oral health).

chapter_map.py reads the placement from data/indicator-chapter-map.csv.
This file is the allowed tree and the classifier that writes that column.
"""

from __future__ import annotations

import re

CHAPTER_ID = "08-leading-health-issues"

# Display order. Empty sub-chapters are omitted from a payload.
SUBCHAPTERS = (
    {
        "id": "cancer",
        "title": "Cancer",
        "subsections": (
            "Incidence",
            "Late-stage incidence",
            "Mortality",
            "Prevalence",
        ),
    },
    {
        "id": "cardiovascular-disease",
        "title": "Cardiovascular disease",
        "subsections": (
            "Overall cardiovascular disease",
            "Heart disease",
            "Stroke",
            "Heart failure and hypertension",
            "Prevalence",
        ),
    },
    {
        "id": "maternal-infant-child-health",
        "title": "Maternal, infant, and child health",
        "subsections": (
            "Fertility and pregnancy",
            "Prenatal care",
            "Maternal conditions",
            "Delivery",
            "Birth outcomes",
            "Infant feeding",
            "Mortality",
            "Child and adolescent health",
        ),
    },
    {
        "id": "respiratory-disease",
        "title": "Respiratory disease",
        "subsections": (
            "Asthma",
            "Asthma hospitalizations by age",
            "Asthma mortality",
            "Chronic lower respiratory disease",
            "Pneumonia, influenza, and COVID-19",
            "Prevalence",
        ),
    },
    {
        "id": "diabetes-metabolic-chronic",
        "title": "Diabetes and metabolic disease",
        "subsections": (
            "Diabetes mortality",
            "Diabetes hospitalizations",
            "Diabetes complications",
            "Childhood weight",
            "Adult obesity",
            "Cirrhosis",
            "Chronic kidney disease",
            "Prevalence",
        ),
    },
    {
        "id": "infectious-diseases-stis",
        "title": "Infectious diseases and STIs",
        "subsections": (
            "HIV/AIDS",
            "Chlamydia",
            "Gonorrhea",
            "Syphilis",
            "Other STI outcomes",
            "Screening",
            "Hepatitis",
            "Enteric infections",
            "Vaccine-preventable diseases",
            "Tuberculosis",
            "Antibiotic use",
            "Prevalence",
        ),
    },
    {
        "id": "occupational-health",
        "title": "Occupational health",
        "subsections": (
            "Occupational lung disease",
            "Lead",
        ),
    },
    {
        "id": "health-status",
        "title": "Health status",
        "subsections": (
            "Self-rated health",
            "Physical distress",
        ),
    },
    {
        "id": "mental-health",
        "title": "Mental health",
        "subsections": (
            "Mental distress",
            "Depression",
        ),
    },
    {
        "id": "oral-health",
        "title": "Oral health",
        "subsections": (
            "Tooth loss",
        ),
    },
    {
        "id": "other-chronic-conditions",
        "title": "Other chronic conditions",
        "subsections": (
            "Arthritis",
        ),
    },
)

SUBCHAPTER_BY_ID = {item["id"]: item for item in SUBCHAPTERS}
SUBCHAPTER_BY_TITLE = {item["title"]: item for item in SUBCHAPTERS}
SUBCHAPTER_ORDER = {item["title"]: index for index, item in enumerate(SUBCHAPTERS)}
ALLOWED = {
    (item["title"], subsection)
    for item in SUBCHAPTERS
    for subsection in item["subsections"]
}

_MORTALITY = re.compile(r"mortality|death", re.IGNORECASE)
_LATE_STAGE = re.compile(r"late stage", re.IGNORECASE)
_INCIDENCE = re.compile(r"incidence", re.IGNORECASE)
_AGE_BAND = re.compile(r"aged\s+\d", re.IGNORECASE)


def slug_for(title):
    found = SUBCHAPTER_BY_TITLE.get(title)
    if found:
        return found["id"]
    text = re.sub(r"[^a-z0-9]+", "-", str(title or "").casefold()).strip("-")
    return text or "other"


def subsection_order(subchapter, subsection):
    found = SUBCHAPTER_BY_TITLE.get(subchapter)
    if not found:
        return 10**6
    try:
        return found["subsections"].index(subsection)
    except ValueError:
        return 10**6


def sort_key(subchapter, subsection, order=0, name=""):
    return (
        SUBCHAPTER_ORDER.get(subchapter, 10**6),
        subsection_order(subchapter, subsection),
        int(order or 0),
        str(name or "").casefold(),
    )


def _has(title, *needles):
    folded = title.casefold()
    return any(needle.casefold() in folded for needle in needles)


def classify(title, topic_area="", subsection=""):
    """Return (subchapter title, subsection title) for one LHI indicator.

    Raises ValueError when the title does not match the taxonomy.
    """
    name = " ".join(str(title or "").split())
    topic = str(topic_area or "").strip()
    current = str(subsection or "").strip()
    if not name:
        raise ValueError("Leading Health Issues indicator has no title")

    # Public-source and ranking titles that CHIRS does not publish.
    if name in {"Low Birth Weight"}:
        return "Maternal, infant, and child health", "Birth outcomes"
    if name in {"Teen Births"}:
        return "Maternal, infant, and child health", "Fertility and pregnancy"
    if name in {"HIV Prevalence", "Sexually Transmitted Infections"}:
        return "Infectious diseases and STIs", "Prevalence"
    if name in {"Diabetes Prevalence", "Diagnosed diabetes among adults"}:
        return "Diabetes and metabolic disease", "Prevalence"
    if name in {"Obesity among adults"}:
        return "Diabetes and metabolic disease", "Adult obesity"
    if name in {
        "Stroke among adults",
        "High blood pressure among adults",
        "Coronary heart disease among adults",
        "High cholesterol among adults who have ever been screened",
    }:
        return "Cardiovascular disease", "Prevalence"
    if name in {"Cancer (non-skin) or melanoma among adults"}:
        return "Cancer", "Prevalence"
    if name in {
        "Chronic obstructive pulmonary disease among adults",
        "Current asthma among adults",
    }:
        return "Respiratory disease", "Prevalence"
    if name in {"Depression among adults"}:
        return "Mental health", "Depression"
    if name in {
        "Frequent mental distress among adults",
        "Poor Mental Health Days",
        "Frequent Mental Distress",
    }:
        return "Mental health", "Mental distress"
    if name in {
        "Fair or poor self-rated health status among adults",
        "Poor or Fair Health",
    }:
        return "Health status", "Self-rated health"
    if name in {
        "Frequent physical distress among adults",
        "Poor Physical Health Days",
        "Frequent Physical Distress",
    }:
        return "Health status", "Physical distress"
    if name in {"All teeth lost among adults aged >=65 years"}:
        return "Oral health", "Tooth loss"
    if name in {"Arthritis among adults"}:
        return "Other chronic conditions", "Arthritis"

    if topic == "Cancer Indicators" or topic == "Oral Health Indicators" or current.startswith("Cancer"):
        if _LATE_STAGE.search(name):
            return "Cancer", "Late-stage incidence"
        if _MORTALITY.search(name):
            return "Cancer", "Mortality"
        if _INCIDENCE.search(name):
            return "Cancer", "Incidence"
        raise ValueError(f"Unclassified cancer indicator: {name}")

    if (
        topic == "Cardiovascular Disease Indicators"
        or current.startswith("Chronic Disease – Diseases of the")
        or current.startswith("Chronic Disease – Cerebrovascular")
        or current.startswith("Chronic Disease – Other Circulatory")
        or current == "Chronic Kidney Disease"
    ):
        if _has(name, "kidney"):
            return "Diabetes and metabolic disease", "Chronic kidney disease"
        if _has(name, "cerebrovascular", "stroke"):
            return "Cardiovascular disease", "Stroke"
        if _has(name, "heart failure", "hypertension", "congestive"):
            return "Cardiovascular disease", "Heart failure and hypertension"
        if _has(name, "cardiovascular disease"):
            return "Cardiovascular disease", "Overall cardiovascular disease"
        if _has(name, "heart", "coronary"):
            return "Cardiovascular disease", "Heart disease"
        raise ValueError(f"Unclassified cardiovascular indicator: {name}")

    if (
        topic in {
            "Maternal and Infant Health Indicators",
            "Family Planning/Natality Indicators",
            "Child and Adolescent Health Indicators",
        }
        or current.startswith("Maternal")
    ):
        if current == "Chronic Disease – Asthma" or _has(name, "asthma"):
            # Child asthma hospitalizations stay with respiratory disease.
            if _AGE_BAND.search(name):
                return "Respiratory disease", "Asthma hospitalizations by age"
            return "Respiratory disease", "Asthma"
        if current == "Maternal and Child Health – Child Health" or (
            topic == "Child and Adolescent Health Indicators" and not _has(name, "asthma")
        ):
            return "Maternal, infant, and child health", "Child and adolescent health"
        if _has(name, "prenatal"):
            return "Maternal, infant, and child health", "Prenatal care"
        if _has(
            name,
            "pre-pregnancy",
            "gestational",
            "hypertension during pregnancy",
            "weight gain greater",
        ):
            return "Maternal, infant, and child health", "Maternal conditions"
        if _has(name, "cesarean"):
            return "Maternal, infant, and child health", "Delivery"
        if _has(name, "breast milk", "breastfeeding"):
            return "Maternal, infant, and child health", "Infant feeding"
        if _has(name, "birthweight", "premature", "apgar"):
            return "Maternal, infant, and child health", "Birth outcomes"
        if _MORTALITY.search(name) or _has(name, "fetal death"):
            return "Maternal, infant, and child health", "Mortality"
        if _has(
            name,
            "fertility",
            "pregnancy",
            "births to",
            "first births",
            "multiple births",
            "out-of-wedlock",
            "conceived within",
            "women aged",
        ):
            return "Maternal, infant, and child health", "Fertility and pregnancy"
        raise ValueError(f"Unclassified maternal/child indicator: {name}")

    if (
        topic == "Respiratory Disease Indicators"
        or current.startswith("Chronic Disease – Asthma")
        or current.startswith("Chronic Disease – CLRD")
        or current.startswith("Pneumonia")
    ):
        if _has(name, "asthma") and _MORTALITY.search(name):
            return "Respiratory disease", "Asthma mortality"
        if _has(name, "asthma") and _AGE_BAND.search(name):
            return "Respiratory disease", "Asthma hospitalizations by age"
        if _has(name, "asthma"):
            return "Respiratory disease", "Asthma"
        if _has(name, "chronic lower respiratory"):
            return "Respiratory disease", "Chronic lower respiratory disease"
        if _has(name, "covid", "pneumonia", "influenza", "flu", "haemophilus"):
            return "Respiratory disease", "Pneumonia, influenza, and COVID-19"
        if _has(name, "antibiotic"):
            return "Infectious diseases and STIs", "Antibiotic use"
        raise ValueError(f"Unclassified respiratory indicator: {name}")

    if topic == "Cirrhosis, Diabetes, and Kidney Indicators" or current in {"Diabetes", "Cirrhosis"}:
        if _has(name, "cirrhosis"):
            return "Diabetes and metabolic disease", "Cirrhosis"
        if _has(name, "diabetes") and _MORTALITY.search(name):
            return "Diabetes and metabolic disease", "Diabetes mortality"
        if _has(name, "short-term complications", "preventable diabetes"):
            return "Diabetes and metabolic disease", "Diabetes complications"
        if _has(name, "diabetes"):
            return "Diabetes and metabolic disease", "Diabetes hospitalizations"
        raise ValueError(f"Unclassified diabetes/cirrhosis indicator: {name}")

    if topic == "Obesity and Related Indicators" or current == "Obesity":
        return "Diabetes and metabolic disease", "Childhood weight"

    if (
        topic in {"HIV/AIDS and STI Indicators", "Communicable Disease Indicators"}
        or current in {
            "Sexually Transmitted Infections",
            "Communicable Disease",
            "Hepatitis",
            "Pneumonia and Influenza",
        }
    ):
        if _has(name, "flu vaccination", "haemophilus", "pneumonia/flu"):
            return "Respiratory disease", "Pneumonia, influenza, and COVID-19"
        if _has(name, "hiv", "aids"):
            return "Infectious diseases and STIs", "HIV/AIDS"
        if _has(name, "chlamydia test"):
            return "Infectious diseases and STIs", "Screening"
        if _has(name, "chlamydia"):
            return "Infectious diseases and STIs", "Chlamydia"
        if _has(name, "gonorrhea"):
            return "Infectious diseases and STIs", "Gonorrhea"
        if _has(name, "syphilis"):
            return "Infectious diseases and STIs", "Syphilis"
        if _has(name, "pelvic inflammatory"):
            return "Infectious diseases and STIs", "Other STI outcomes"
        if _has(name, "hepatitis"):
            return "Infectious diseases and STIs", "Hepatitis"
        if _has(name, "e. coli", "salmonella", "shigella"):
            return "Infectious diseases and STIs", "Enteric infections"
        if _has(name, "meningococcal", "mumps", "pertussis"):
            return "Infectious diseases and STIs", "Vaccine-preventable diseases"
        if _has(name, "tuberculosis"):
            return "Infectious diseases and STIs", "Tuberculosis"
        raise ValueError(f"Unclassified infectious-disease indicator: {name}")

    if topic == "Occupational Health Indicators" or current.startswith("Environmental"):
        if _has(name, "lead"):
            return "Occupational health", "Lead"
        return "Occupational health", "Occupational lung disease"

    raise ValueError(f"Unclassified Leading Health Issues indicator: {name}")


def placement_for(title, topic_area="", subsection="", chapter=""):
    """Placement for a map row. Non-LHI chapters keep an empty subchapter."""
    if str(chapter or "").strip() != CHAPTER_ID:
        return "", str(subsection or "").strip()
    subchapter, new_subsection = classify(title, topic_area, subsection)
    if (subchapter, new_subsection) not in ALLOWED:
        raise ValueError(f"{title}: {subchapter} / {new_subsection} is not in the taxonomy")
    return subchapter, new_subsection


def tree_from_placements(rows):
    """Ordered sub-chapter tree with indicator counts, from placed rows.

    Each row needs subchapter and subsection. Duplicate titles in one
    chapter are counted once.
    """
    seen = set()
    counts = {}
    for row in rows:
        title = " ".join(str(row.get("indicator_name") or row.get("indicator_title") or row.get("name") or "").split())
        key = title.casefold()
        if not title or key in seen:
            continue
        seen.add(key)
        subchapter = str(row.get("subchapter") or "").strip()
        subsection = str(row.get("subsection") or "").strip()
        counts.setdefault(subchapter, {})
        counts[subchapter][subsection] = counts[subchapter].get(subsection, 0) + 1

    tree = []
    known = {item["title"] for item in SUBCHAPTERS}
    for item in SUBCHAPTERS:
        subsections = counts.get(item["title"])
        if not subsections:
            continue
        children = []
        for subsection in item["subsections"]:
            count = subsections.get(subsection, 0)
            if count:
                children.append({"title": subsection, "indicators": count})
        extras = sorted(name for name in subsections if name not in item["subsections"])
        for subsection in extras:
            children.append({"title": subsection, "indicators": subsections[subsection]})
        tree.append({
            "id": item["id"],
            "title": item["title"],
            "indicators": sum(child["indicators"] for child in children),
            "subsections": children,
        })
    leftovers = [name for name in counts if name not in known]
    for name in leftovers:
        subsections = counts[name]
        children = [
            {"title": subsection or "Other", "indicators": count}
            for subsection, count in subsections.items()
        ]
        tree.append({
            "id": slug_for(name or "other"),
            "title": name or "Other",
            "indicators": sum(child["indicators"] for child in children),
            "subsections": children,
        })
    return tree
