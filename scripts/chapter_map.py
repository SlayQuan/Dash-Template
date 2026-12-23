"""
chapter_map.py — put each indicator in the chapter the lookup names.

The Athena load stores a keyword chapter. See the CASE in
pipeline/sql/05_indicators_from_reference.sql. fetch_from_athena.py applies
this lookup only when the client has no chapter plan. When a plan exists,
apply_plan.py places every row and this file is not used.

Rows in the lookup with needs_review=yes were placed by a keyword match that
could not be confirmed, or by a judgment call (an alternate chapter, a generic
title, or no CHA section citation). Those rows are still used. The flag is for
data-quality review, and it is not shown on the site.
"""

import csv
import re
from collections import defaultdict
from pathlib import Path

import lhi_structure

ROOT = Path(__file__).resolve().parent.parent
MAP_PATH = ROOT / "data" / "indicator-chapter-map.csv"

_CHAPTER_SLUG = re.compile(r"^\d{2}-[a-z0-9-]+$")
_MORTALITY = re.compile(r"mortality|death", re.IGNORECASE)
_BEHAVIOR_TOPIC = re.compile(r"Tobacco and Alcohol|Obesity|Oral Health")
# Population composition belongs in demographics. The lookup still wins when a
# title is listed. Education, income, and poverty titles share some of these
# words and stay out of this fallback.
_DEMOGRAPHIC = re.compile(
    r"(?i)(?:"
    r"\btotal population\b"
    r"|\bmedian age\b"
    r"|\bbirth rate\b"
    r"|\bfertility rate\b"
    r"|\bpercentage of (?:the )?population aged\b"
    r"|\bpercentage of (?:the )?population (?:that is|who (?:is|are))\b"
    r"|\bforeign[- ]born\b"
    r"|\blanguage other than english\b"
    r"|\bdifferent residence\b"
    r"|\bwith disability\b"
    r"|\bdisability among\b"
    r")"
)
_NOT_DEMOGRAPHIC = re.compile(
    r"(?i)poverty|income|unemploy|school|college|degree|insurance|"
    r"homeless|food stamp|\bsnap\b|prenatal|birthweight|speak english"
)


def normalize_title(value):
    return " ".join(str(value or "").replace("\u00a0", " ").split())


def is_demographic_title(indicator_name):
    """True for an unmapped population, age, language, or disability title."""
    name = str(indicator_name or "")
    if not _DEMOGRAPHIC.search(name):
        return False
    if _NOT_DEMOGRAPHIC.search(name):
        return False
    return True


def keyword_chapter(indicator_name, topic_area="", current=""):
    """Fallback when the lookup has no row and there is no chapter plan.

    Without a topic area, a title that does not mention mortality or death
    keeps `current`, which is the chapter the load already stored.
    A demographic title is 05-demographics even when its topic area is the
    broad social-determinants bucket. The lookup overrides this.
    """
    name = str(indicator_name or "")
    topic = str(topic_area or "").strip()
    if _MORTALITY.search(name):
        return "06-mortality"
    if is_demographic_title(name):
        return "05-demographics"
    if topic == "Health Status and Social Determinants of Health":
        return "07-sdoh"
    if topic and _BEHAVIOR_TOPIC.search(topic):
        return "09-health-behaviors"
    if topic:
        return "08-leading-health-issues"
    stored = str(current or "").strip()
    return stored or "08-leading-health-issues"


def _blank(value):
    text = str(value or "").strip()
    return text == "" or text.lower() in {"nan", "none"}


def _needs_review(value):
    return str(value or "").strip().lower() in {"yes", "y", "true", "1"}


def _secondary_chapter(also_cite):
    """A real chapter slug in also_cite_in is a second placement.

    Values that start with 'alt:' are an alternate someone should review,
    not a second copy on the site.
    """
    text = str(also_cite or "").strip()
    if not text or text.lower().startswith("alt:"):
        return ""
    slug = text.split()[0].strip()
    if _CHAPTER_SLUG.match(slug):
        return slug
    return ""


def load_lookup(path=MAP_PATH):
    """Title -> placement. Duplicate titles in the file must share a chapter."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Missing indicator chapter lookup at {path}")
    exact = {}
    folded = {}
    with path.open(newline="", encoding="utf-8") as handle:
        for index, row in enumerate(csv.DictReader(handle)):
            title = normalize_title(row.get("indicator_title"))
            if not title:
                continue
            chapter = str(row.get("chapter") or "").strip()
            if not chapter:
                raise ValueError(f"{path}: '{title}' has no chapter")
            placement = {
                "chapter": chapter,
                "subchapter": str(row.get("subchapter") or "").strip(),
                "subsection": str(row.get("subsection") or "").strip(),
                "also_cite_in": str(row.get("also_cite_in") or "").strip(),
                "secondary": _secondary_chapter(row.get("also_cite_in")),
                "needs_review": _needs_review(row.get("needs_review")),
                "review_reason": str(row.get("review_reason") or "").strip(),
                "order": index,
            }
            key = title.casefold()
            previous = folded.get(key)
            if previous and previous["chapter"] != chapter:
                raise ValueError(f"{path}: '{title}' maps to more than one chapter")
            if previous:
                continue
            exact[title] = placement
            folded[key] = placement
    if not exact:
        raise ValueError(f"{path} has no indicator rows")
    return exact, folded


def _lookup(exact, folded, title):
    found = exact.get(title)
    if found:
        return found
    return folded.get(title.casefold())


def _clean_copy(row):
    out = {}
    for key, value in row.items():
        if isinstance(value, str) and value.strip().lower() in {"nan", "none"}:
            out[key] = ""
        else:
            out[key] = value
    return out


def assign_rows(rows, path=MAP_PATH):
    """Return rows with chapters from the lookup, keyword chapter otherwise.

    An also_cite_in chapter slug copies the indicator into that chapter as
    well (leading-cause deaths stay with their disease and are also listed
    under mortality). Copies follow the chapter's own rows.
    Table and figure numbers are reassigned from 1 inside each chapter and
    geography so two indicators in one place cannot share a number after
    they move. Another geography may reuse the same number.
    """
    exact, folded = load_lookup(path)
    prepared = []
    for row in rows:
        item = _clean_copy(row)
        title = normalize_title(item.get("indicator_name") or item.get("indicator_title"))
        item["indicator_name"] = title or item.get("indicator_name")
        found = _lookup(exact, folded, title) if title else None
        if found:
            item["chapter"] = found["chapter"]
            item["subchapter"] = found["subchapter"]
            item["subsection"] = found["subsection"]
            item["_order"] = found["order"]
            item["_cite_rank"] = 0
            prepared.append(item)
            if found["secondary"] and found["secondary"] != found["chapter"]:
                copy = dict(item)
                copy["chapter"] = found["secondary"]
                copy["subchapter"] = ""
                note = found["also_cite_in"]
                if "leading-cause" in note.lower():
                    copy["subsection"] = "Leading causes of death"
                copy["_order"] = found["order"]
                copy["_cite_rank"] = 1
                prepared.append(copy)
        else:
            item["chapter"] = keyword_chapter(
                title,
                item.get("topic_area") or "",
                item.get("chapter") or "",
            )
            if _blank(item.get("subsection")):
                item["subsection"] = ""
            item["subchapter"] = ""
            if item["chapter"] == lhi_structure.CHAPTER_ID and title:
                try:
                    subchapter, subsection = lhi_structure.classify(
                        title,
                        item.get("topic_area") or "",
                        item.get("subsection") or "",
                    )
                    item["subchapter"] = subchapter
                    item["subsection"] = subsection
                except ValueError:
                    item["subchapter"] = "Other"
                    if _blank(item.get("subsection")):
                        item["subsection"] = "Other"
            item["_order"] = 10**9
            item["_cite_rank"] = 0
            prepared.append(item)

    prepared.sort(key=lambda item: (
        str(item.get("chapter") or ""),
        str(item.get("geography") or "").casefold(),
        int(item.get("_cite_rank") or 0),
        int(item.get("_order") or 0),
        str(item.get("indicator_name") or "").casefold(),
        0 if str(item.get("type") or "").strip().lower() == "figure" else 1,
    ))

    counters = defaultdict(int)
    output = []
    for item in prepared:
        kind = str(item.get("type") or "").strip().lower()
        item["type"] = kind
        geography = str(item.get("geography") or "").strip().casefold()
        counters[(item["chapter"], kind, geography)] += 1
        item["number"] = counters[(item["chapter"], kind, geography)]
        item.pop("_order", None)
        item.pop("_cite_rank", None)
        output.append(item)
    return output
