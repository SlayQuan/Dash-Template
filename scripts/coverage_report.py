#!/usr/bin/env python3
"""
coverage_report.py — what the statewide CHIRS file contains, and what the site uses.

    python scripts/coverage_report.py
    python scripts/coverage_report.py --from-csv data/source/chirs.csv

The publish workflow runs this after fetch_from_athena.py. It asks Athena for
aggregate counts from cha_raw.chirs_curated_data_2026 (two grouped queries, not
the raw rows) and writes assets/coverage.json. The Data coverage page renders
that file. A denied or failed query prints a warning, writes a page that says
so, and exits 0 so the county pages still publish.

Per-county readiness uses the Pick a place list: every county and region,
with reversed combined names such as Essex/Hamilton counted once. State totals,
the excluding-New York City comparison, and other geography types are not
listed. Chapter placement comes from data/indicator-chapter-map.csv. A title
that file does not list is unmapped. The keyword rule is only a hint beside
that title.
"""

import argparse
import html
import json
import math
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_map  # noqa: E402
import geographies  # noqa: E402
import lhi_structure  # noqa: E402
import pipeline_config  # noqa: E402
import place_payloads  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PAYLOAD_PATH = ROOT / "assets" / "coverage.json"
PUBLISHED_PATH = ROOT / "data" / "athena" / "indicators_public.csv"
RAW_TABLE = "cha_raw.chirs_curated_data_2026"

RECENT_YEAR = 2019
THIN_FRACTION = 0.75
COLLAPSE_AT = 20
NOTE_LIMIT = 25
NOTE_TEXT_LIMIT = 240

CHAPTERS = (
    ("05-demographics", "Demographics"),
    ("06-mortality", "Mortality"),
    ("07-sdoh", "Social determinants of health"),
    ("08-leading-health-issues", "Leading health issues"),
    ("09-health-behaviors", "Health behaviors"),
)
CHAPTER_TITLES = dict(CHAPTERS)

SUPPRESSED_RATE_TOKENS = {"s", "suppressed", "*"}
BLANK_TOKENS = {"", "nan", "none", "null"}
YEAR_BUCKETS = (
    ("1 year", 1, 1),
    ("2–5 years", 2, 5),
    ("6–10 years", 6, 10),
    ("11 or more years", 11, None),
)

_SECRET = re.compile(
    r"(?i)\b(secret|password|token|sessiontoken|aws_secret_access_key)\b\s*[:=]\s*\S+"
)
_ACCESS_KEY = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
_PERMISSION = re.compile(
    r"AccessDenied|Not authorized|not authorized|UnauthorizedException|\b403\b"
)
_SLASH = re.compile(r"\s*/\s*")
_AND = re.compile(r"\s+and\s+", re.IGNORECASE)
_COUNTY_SUFFIX = re.compile(r"\s+count(?:y|ies)\s*$", re.IGNORECASE)
_LOOSE = re.compile(r"[^a-z0-9]+")

# Aggregate only. Keep the CASE expressions aligned with classify_rate_percent_num,
# classify_rate_percent, classify_note, and parse_year_end below.
COVERAGE_SQL = f"""
WITH cleaned AS (
  SELECT
    nullif(trim(indicator_title), '') AS indicator_title,
    nullif(trim(topic_area), '') AS topic_area,
    nullif(trim(geographic_area), '') AS geographic_area,
    nullif(trim(geography_row_type), '') AS geography_row_type,
    CASE
      WHEN nullif(trim(data_year_title), '') IS NULL
        OR lower(trim(data_year_title)) IN ('nan', 'none', 'null')
      THEN CAST(NULL AS varchar)
      ELSE trim(data_year_title)
    END AS year_label,
    COALESCE(
      TRY_CAST(TRY_CAST(
        CASE
          WHEN nullif(trim(data_year_num), '') IS NULL
            OR lower(trim(data_year_num)) IN ('nan', 'none', 'null')
          THEN NULL
          ELSE trim(data_year_num)
        END
      AS double) AS integer),
      TRY_CAST(regexp_extract(
        coalesce(
          CASE
            WHEN nullif(trim(data_year_title), '') IS NULL
              OR lower(trim(data_year_title)) IN ('nan', 'none', 'null')
            THEN ''
            ELSE trim(data_year_title)
          END,
          ''
        ),
        '([0-9]{{4}})$'
      ) AS integer)
    ) AS year_end,
    CASE
      WHEN nullif(trim(rate_percent_num), '') IS NULL
        OR lower(trim(rate_percent_num)) IN ('nan', 'none', 'null')
      THEN 1 ELSE 0
    END AS blank_num,
    CASE
      WHEN nullif(trim(rate_percent_num), '') IS NULL
        OR lower(trim(rate_percent_num)) IN ('nan', 'none', 'null')
      THEN 0
      WHEN TRY_CAST(regexp_replace(trim(rate_percent_num), '[$,]', '') AS double) IS NOT NULL
      THEN 1 ELSE 0
    END AS numeric_num,
    CASE
      WHEN nullif(trim(rate_percent), '') IS NULL
        OR lower(trim(rate_percent)) IN ('nan', 'none', 'null')
      THEN 1 ELSE 0
    END AS blank_rate,
    CASE
      WHEN lower(trim(coalesce(rate_percent, ''))) IN ('s', 'suppressed', '*')
      THEN 1 ELSE 0
    END AS suppressed_rate,
    CASE
      WHEN nullif(trim(rate_percent), '') IS NULL
        OR lower(trim(rate_percent)) IN ('nan', 'none', 'null', 's', 'suppressed', '*')
      THEN 0
      WHEN TRY_CAST(
        regexp_replace(regexp_replace(trim(rate_percent), '[$,]', ''), '[*]$', '')
        AS double
      ) IS NOT NULL
      THEN 1 ELSE 0
    END AS numeric_rate,
    CASE
      WHEN nullif(trim(data_notes), '') IS NULL
        OR lower(trim(data_notes)) IN ('nan', 'none', 'null')
      THEN 'blank'
      WHEN regexp_like(lower(trim(data_notes)), 'suppress')
      THEN 'suppressed'
      ELSE 'footnote'
    END AS note_kind
  FROM {RAW_TABLE}
),
flagged AS (
  SELECT
    cleaned.*,
    CASE
      WHEN blank_num = 0 AND numeric_num = 0 THEN 1 ELSE 0
    END AS non_numeric_num,
    CASE
      WHEN blank_rate = 0 AND suppressed_rate = 0 AND numeric_rate = 0 THEN 1 ELSE 0
    END AS non_numeric_rate,
    CASE
      WHEN numeric_num = 1 OR numeric_rate = 1 OR suppressed_rate = 1 THEN 1 ELSE 0
    END AS usable
  FROM cleaned
)
SELECT
  GROUPING(indicator_title) AS indicator_grouped,
  GROUPING(geographic_area) AS place_grouped,
  indicator_title,
  topic_area,
  geographic_area,
  geography_row_type,
  COUNT(*) AS row_count,
  COUNT(DISTINCT indicator_title) AS indicator_count,
  COUNT(DISTINCT geographic_area) AS place_count,
  COUNT(DISTINCT topic_area) AS topic_count,
  COUNT(DISTINCT year_label) AS year_labels,
  MIN(year_end) AS year_min,
  MAX(year_end) AS year_max,
  MAX(year_end) AS latest_year,
  MAX(CASE WHEN usable = 1 THEN year_end END) AS latest_usable_year,
  SUM(numeric_num) AS numeric_rate_percent_num,
  SUM(blank_num) AS blank_rate_percent_num,
  SUM(non_numeric_num) AS non_numeric_rate_percent_num,
  SUM(blank_rate) AS blank_rate_percent,
  SUM(non_numeric_rate) AS non_numeric_rate_percent,
  SUM(suppressed_rate) AS suppressed_rate_rows,
  SUM(CASE WHEN note_kind = 'suppressed' THEN 1 ELSE 0 END) AS suppressed_note_rows,
  SUM(CASE WHEN note_kind = 'footnote' THEN 1 ELSE 0 END) AS footnote_note_rows,
  SUM(usable) AS usable_rows
FROM flagged
GROUP BY GROUPING SETS (
  (indicator_title, topic_area, geographic_area, geography_row_type),
  (indicator_title),
  ()
)
""".strip()

NOTES_SQL = f"""
WITH noted AS (
  SELECT
    CASE
      WHEN nullif(trim(data_notes), '') IS NULL
        OR lower(trim(data_notes)) IN ('nan', 'none', 'null')
      THEN 'blank'
      WHEN regexp_like(lower(trim(data_notes)), 'suppress')
      THEN 'suppressed'
      ELSE 'footnote'
    END AS note_kind,
    substr(trim(data_notes), 1, {NOTE_TEXT_LIMIT}) AS note
  FROM {RAW_TABLE}
),
counted AS (
  SELECT note_kind, note, COUNT(*) AS n
  FROM noted
  WHERE note_kind <> 'blank'
  GROUP BY note_kind, note
),
ranked AS (
  SELECT
    note_kind,
    note,
    n,
    row_number() OVER (PARTITION BY note_kind ORDER BY n DESC, note) AS rn
  FROM counted
)
SELECT 'count' AS grain, note_kind, CAST(NULL AS varchar) AS note,
       SUM(n) AS n, COUNT(*) AS distinct_notes
FROM counted
GROUP BY note_kind
UNION ALL
SELECT 'text' AS grain, note_kind, note, n, CAST(NULL AS bigint) AS distinct_notes
FROM ranked
WHERE rn <= {NOTE_LIMIT}
""".strip()


def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def fmt_int(value):
    if value is None:
        return "Not available"
    return f"{int(value):,}"


def fmt_pct(value):
    if value is None:
        return "Not available"
    number = float(value)
    if number.is_integer():
        return f"{int(number)}%"
    return f"{number:.1f}%"


def fmt_year_range(year_min, year_max):
    if year_min is None and year_max is None:
        return "Not available"
    if year_min is None:
        return str(year_max)
    if year_max is None or year_min == year_max:
        return str(year_min)
    return f"{year_min}\u2013{year_max}"


def chapter_title(slug):
    return CHAPTER_TITLES.get(slug, slug or "Unmapped")


def _text(value):
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    return str(value).strip()


def _blank(text):
    return _text(text).lower() in BLANK_TOKENS


def _none(value):
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, str) and _blank(value):
        return None
    return value


def _int(value):
    value = _none(value)
    if value is None:
        return None
    return int(float(value))


def _count(value):
    number = _int(value)
    return 0 if number is None else number


def _number(text, strip_star):
    cleaned = _text(text).replace(",", "").replace("$", "").strip()
    if strip_star:
        cleaned = re.sub(r"\*$", "", cleaned)
    if cleaned.lower() in BLANK_TOKENS or cleaned.lower() in SUPPRESSED_RATE_TOKENS:
        return None
    try:
        value = float(cleaned)
    except ValueError:
        return None
    if math.isnan(value) or math.isinf(value):
        return None
    return value


def classify_rate_percent_num(value):
    """blank, numeric, or non_numeric. A blank token is not a number."""
    text = _text(value)
    if _blank(text):
        return "blank"
    if _number(text, strip_star=False) is not None:
        return "numeric"
    return "non_numeric"


def classify_rate_percent(value):
    """blank, suppressed, numeric, or non_numeric.

    s, *, and the word suppressed are the CHIRS suppression tokens. A trailing
    * on a number is still a number, matching the statewide view.
    """
    text = _text(value)
    if _blank(text):
        return "blank"
    if text.lower() in SUPPRESSED_RATE_TOKENS:
        return "suppressed"
    if _number(text, strip_star=True) is not None:
        return "numeric"
    return "non_numeric"


def classify_note(value):
    """blank, suppressed, or footnote. Any other non-blank note is a footnote."""
    text = _text(value)
    if _blank(text):
        return "blank", ""
    clipped = text[:NOTE_TEXT_LIMIT]
    if "suppress" in text.lower():
        return "suppressed", clipped
    return "footnote", clipped


def parse_year_end(data_year_num, data_year_title):
    """Newest year named on the row. data_year_num wins over the year label."""
    num = _text(data_year_num)
    if not _blank(num):
        try:
            value = float(num.replace(",", ""))
        except ValueError:
            value = None
        if value is not None and not math.isnan(value) and not math.isinf(value):
            return int(value)
    label = _text(data_year_title)
    if _blank(label):
        return None
    match = re.search(r"(\d{4})$", label)
    if not match:
        return None
    return int(match.group(1))


def year_label(value):
    text = _text(value)
    if _blank(text):
        return None
    return text


def loose_key(title):
    return _LOOSE.sub("", chapter_map.normalize_title(title).casefold())


def combined_parts(place):
    """Sorted name parts for a combined geography, or None when it is one place."""
    text = _COUNTY_SUFFIX.sub("", _text(place))
    if "/" in text:
        parts = _SLASH.split(text)
    elif _AND.search(text):
        parts = _AND.split(text)
    else:
        return None
    cleaned = []
    for part in parts:
        item = _COUNTY_SUFFIX.sub("", part.strip())
        if item:
            cleaned.append(item)
    if len({part.casefold() for part in cleaned}) < 2:
        return None
    return tuple(sorted(part.casefold() for part in cleaned))


def is_permission_error(exc):
    return bool(_PERMISSION.search(f"{type(exc).__name__}: {exc}"))


def safe_error(exc):
    text = " ".join(f"{type(exc).__name__}: {exc}".split())
    text = _SECRET.sub(lambda match: f"{match.group(1)}=[redacted]", text)
    text = _ACCESS_KEY.sub("[redacted]", text)
    return text[:500]


def default_geography():
    """county.name from county-config.yml. This site's value is Orange County."""
    path = pipeline_config.CONFIG
    if not path.exists():
        return "Orange County"
    import yaml
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    county = data.get("county") or {}
    name = " ".join(str(county.get("name") or "").split())
    return name or "Orange County"


def _min_year(current, year):
    if year is None:
        return current
    if current is None or year < current:
        return year
    return current


def _max_year(current, year):
    if year is None:
        return current
    if current is None or year > current:
        return year
    return current


def rows_to_grain(records):
    """The same grains the Athena query returns, from fixture or CSV rows."""
    totals = {
        "rows": 0,
        "indicators": set(),
        "places": set(),
        "years": set(),
        "topics": set(),
        "year_min": None,
        "year_max": None,
        "numeric_rate_percent_num": 0,
        "blank_rate_percent_num": 0,
        "non_numeric_rate_percent_num": 0,
        "blank_rate_percent": 0,
        "non_numeric_rate_percent": 0,
        "suppressed_rate_rows": 0,
        "suppressed_note_rows": 0,
        "footnote_note_rows": 0,
        "usable_rows": 0,
    }
    indicators = {}
    place_rows = {}
    notes = defaultdict(int)

    for raw in records:
        title = chapter_map.normalize_title(raw.get("indicator_title") or raw.get("indicator_name"))
        topic = chapter_map.normalize_title(raw.get("topic_area"))
        place = " ".join(_text(raw.get("geographic_area") or raw.get("geography")).split())
        row_type = " ".join(_text(raw.get("geography_row_type")).split())
        label = year_label(raw.get("data_year_title") if "data_year_title" in raw else raw.get("year"))
        # A typed statewide row already has year_end. A raw CSV row does not.
        if "data_year_num" in raw or "data_year_title" in raw:
            year = parse_year_end(raw.get("data_year_num"), raw.get("data_year_title"))
        else:
            year = _int(raw.get("year_end"))
            if year is None:
                year = parse_year_end(None, raw.get("year") or raw.get("data_year_title"))
        num_kind = classify_rate_percent_num(
            raw.get("rate_percent_num") if "rate_percent_num" in raw else raw.get("value")
        )
        rate_kind = classify_rate_percent(raw.get("rate_percent") if "rate_percent" in raw else "")
        # Fixture rows that only carry a parsed value still count as numeric.
        if "rate_percent_num" not in raw and "rate_percent" not in raw and _number(raw.get("value"), False) is not None:
            num_kind = "numeric"
            rate_kind = "numeric"
        note_kind, note_text = classify_note(raw.get("data_notes") if "data_notes" in raw else raw.get("notes"))
        usable = num_kind == "numeric" or rate_kind in {"numeric", "suppressed"}

        totals["rows"] += 1
        if title:
            totals["indicators"].add(title.casefold())
        if place:
            totals["places"].add(place.casefold())
        if label:
            totals["years"].add(label)
        if topic:
            totals["topics"].add(topic.casefold())
        totals["year_min"] = _min_year(totals["year_min"], year)
        totals["year_max"] = _max_year(totals["year_max"], year)
        totals["numeric_rate_percent_num"] += int(num_kind == "numeric")
        totals["blank_rate_percent_num"] += int(num_kind == "blank")
        totals["non_numeric_rate_percent_num"] += int(num_kind == "non_numeric")
        totals["blank_rate_percent"] += int(rate_kind == "blank")
        totals["non_numeric_rate_percent"] += int(rate_kind == "non_numeric")
        totals["suppressed_rate_rows"] += int(rate_kind == "suppressed")
        totals["suppressed_note_rows"] += int(note_kind == "suppressed")
        totals["footnote_note_rows"] += int(note_kind == "footnote")
        totals["usable_rows"] += int(usable)
        if note_kind in {"suppressed", "footnote"} and note_text:
            notes[(note_kind, note_text)] += 1

        if title:
            bucket = indicators.setdefault(title.casefold(), {
                "indicator": title,
                "rows": 0,
                "places": set(),
                "labels": set(),
                "year_min": None,
                "year_max": None,
                "topics": defaultdict(int),
            })
            bucket["rows"] += 1
            if place:
                bucket["places"].add(place.casefold())
            if label:
                bucket["labels"].add(label)
            bucket["year_min"] = _min_year(bucket["year_min"], year)
            bucket["year_max"] = _max_year(bucket["year_max"], year)
            if topic:
                bucket["topics"][topic] += 1

        if title or place:
            key = (title.casefold(), place.casefold(), topic.casefold(), row_type.casefold())
            group = place_rows.setdefault(key, {
                "indicator": title,
                "topic": topic,
                "place": place,
                "row_type": row_type,
                "rows": 0,
                "numeric_rate_percent_num": 0,
                "blank_rate_percent_num": 0,
                "non_numeric_rate_percent_num": 0,
                "blank_rate_percent": 0,
                "non_numeric_rate_percent": 0,
                "suppressed_rate_rows": 0,
                "suppressed_note_rows": 0,
                "footnote_note_rows": 0,
                "usable_rows": 0,
                "year_min": None,
                "latest_year": None,
                "latest_usable_year": None,
            })
            group["rows"] += 1
            group["numeric_rate_percent_num"] += int(num_kind == "numeric")
            group["blank_rate_percent_num"] += int(num_kind == "blank")
            group["non_numeric_rate_percent_num"] += int(num_kind == "non_numeric")
            group["blank_rate_percent"] += int(rate_kind == "blank")
            group["non_numeric_rate_percent"] += int(rate_kind == "non_numeric")
            group["suppressed_rate_rows"] += int(rate_kind == "suppressed")
            group["suppressed_note_rows"] += int(note_kind == "suppressed")
            group["footnote_note_rows"] += int(note_kind == "footnote")
            group["usable_rows"] += int(usable)
            group["year_min"] = _min_year(group["year_min"], year)
            group["latest_year"] = _max_year(group["latest_year"], year)
            if usable:
                group["latest_usable_year"] = _max_year(group["latest_usable_year"], year)

    indicator_rows = []
    for bucket in indicators.values():
        topic = ""
        if bucket["topics"]:
            topic = sorted(bucket["topics"], key=lambda name: (-bucket["topics"][name], name.casefold()))[0]
        indicator_rows.append({
            "indicator": bucket["indicator"],
            "topic": topic,
            "rows": bucket["rows"],
            "places": len(bucket["places"]),
            "years": len(bucket["labels"]),
            "year_min": bucket["year_min"],
            "year_max": bucket["year_max"],
        })

    note_rows, note_counts = _top_notes(notes)
    return {
        "totals": {
            "rows": totals["rows"],
            "indicators": len(totals["indicators"]),
            "places": len(totals["places"]),
            "years": len(totals["years"]),
            "topics": len(totals["topics"]),
            "year_min": totals["year_min"],
            "year_max": totals["year_max"],
            "numeric_rate_percent_num": totals["numeric_rate_percent_num"],
            "blank_rate_percent_num": totals["blank_rate_percent_num"],
            "non_numeric_rate_percent_num": totals["non_numeric_rate_percent_num"],
            "blank_rate_percent": totals["blank_rate_percent"],
            "non_numeric_rate_percent": totals["non_numeric_rate_percent"],
            "suppressed_rate_rows": totals["suppressed_rate_rows"],
            "suppressed_note_rows": totals["suppressed_note_rows"],
            "footnote_note_rows": totals["footnote_note_rows"],
            "usable_rows": totals["usable_rows"],
        },
        "indicators": indicator_rows,
        "place_indicators": list(place_rows.values()),
        "notes": note_rows,
        "note_counts": note_counts,
        "notes_error": "",
    }


def _top_notes(counter):
    by_kind = {"suppressed": [], "footnote": []}
    for (kind, text), count in counter.items():
        if kind in by_kind:
            by_kind[kind].append({"kind": kind, "note": text, "rows": count})
    notes = []
    counts = {}
    for kind, items in by_kind.items():
        items.sort(key=lambda item: (-item["rows"], item["note"].casefold()))
        counts[kind] = {
            "rows": sum(item["rows"] for item in items),
            "distinct": len(items),
        }
        notes.extend(items[:NOTE_LIMIT])
    return notes, counts


def _records(frame):
    renamed = frame.copy()
    renamed.columns = [str(name).strip().lower() for name in renamed.columns]
    return renamed.to_dict("records")


def grain_from_frames(frame, notes_frame):
    """Turn the Athena result into the grain rows_to_grain returns."""
    totals = None
    indicators = []
    place_rows = []
    for record in _records(frame):
        grouped_indicator = _count(record.get("indicator_grouped"))
        grouped_place = _count(record.get("place_grouped"))
        if grouped_indicator:
            totals = record
            continue
        if grouped_place:
            title = chapter_map.normalize_title(record.get("indicator_title"))
            if not title:
                continue
            indicators.append({
                "indicator": title,
                "topic": "",
                "rows": _count(record.get("row_count")),
                "places": _count(record.get("place_count")),
                "years": _count(record.get("year_labels")),
                "year_min": _int(record.get("year_min")),
                "year_max": _int(record.get("year_max")),
            })
            continue
        place_rows.append({
            "indicator": chapter_map.normalize_title(record.get("indicator_title")),
            "topic": chapter_map.normalize_title(record.get("topic_area")),
            "place": " ".join(_text(record.get("geographic_area")).split()),
            "row_type": " ".join(_text(record.get("geography_row_type")).split()),
            "rows": _count(record.get("row_count")),
            "numeric_rate_percent_num": _count(record.get("numeric_rate_percent_num")),
            "blank_rate_percent_num": _count(record.get("blank_rate_percent_num")),
            "non_numeric_rate_percent_num": _count(record.get("non_numeric_rate_percent_num")),
            "blank_rate_percent": _count(record.get("blank_rate_percent")),
            "non_numeric_rate_percent": _count(record.get("non_numeric_rate_percent")),
            "suppressed_rate_rows": _count(record.get("suppressed_rate_rows")),
            "suppressed_note_rows": _count(record.get("suppressed_note_rows")),
            "footnote_note_rows": _count(record.get("footnote_note_rows")),
            "usable_rows": _count(record.get("usable_rows")),
            "year_min": _int(record.get("year_min")),
            "latest_year": _int(record.get("latest_year")),
            "latest_usable_year": _int(record.get("latest_usable_year")),
        })

    if totals is None:
        totals = {}
    note_rows = []
    note_counts = {
        "suppressed": {"rows": _count(totals.get("suppressed_note_rows")), "distinct": 0},
        "footnote": {"rows": _count(totals.get("footnote_note_rows")), "distinct": 0},
    }
    if notes_frame is not None:
        for record in _records(notes_frame):
            kind = _text(record.get("note_kind")).lower()
            if kind not in note_counts:
                continue
            if _text(record.get("grain")) == "count":
                note_counts[kind] = {
                    "rows": _count(record.get("n")),
                    "distinct": _count(record.get("distinct_notes")),
                }
                continue
            note = _text(record.get("note"))
            if note:
                note_rows.append({"kind": kind, "note": note, "rows": _count(record.get("n"))})

    return {
        "totals": {
            "rows": _count(totals.get("row_count")),
            "indicators": _count(totals.get("indicator_count")),
            "places": _count(totals.get("place_count")),
            "years": _count(totals.get("year_labels")),
            "topics": _count(totals.get("topic_count")),
            "year_min": _int(totals.get("year_min")),
            "year_max": _int(totals.get("year_max")),
            "numeric_rate_percent_num": _count(totals.get("numeric_rate_percent_num")),
            "blank_rate_percent_num": _count(totals.get("blank_rate_percent_num")),
            "non_numeric_rate_percent_num": _count(totals.get("non_numeric_rate_percent_num")),
            "blank_rate_percent": _count(totals.get("blank_rate_percent")),
            "non_numeric_rate_percent": _count(totals.get("non_numeric_rate_percent")),
            "suppressed_rate_rows": _count(totals.get("suppressed_rate_rows")),
            "suppressed_note_rows": _count(totals.get("suppressed_note_rows")),
            "footnote_note_rows": _count(totals.get("footnote_note_rows")),
            "usable_rows": _count(totals.get("usable_rows")),
        },
        "indicators": indicators,
        "place_indicators": place_rows,
        "notes": note_rows,
        "note_counts": note_counts,
        "notes_error": "",
    }


def _percent(part, whole):
    if not whole:
        return None
    return round(100.0 * part / whole, 1)


def _median(values):
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return round((ordered[mid - 1] + ordered[mid]) / 2, 1)


def _merge_place_indicators(groups):
    """One row per indicator and place. Topic and type are the ones with the most rows."""
    merged = {}
    for group in groups:
        title = chapter_map.normalize_title(group.get("indicator"))
        place = " ".join(_text(group.get("place")).split())
        if not title and not place:
            continue
        key = (title.casefold(), place.casefold())
        slot = merged.get(key)
        if slot is None:
            slot = {
                "indicator": title,
                "place": place,
                "rows": 0,
                "numeric_rate_percent_num": 0,
                "blank_rate_percent_num": 0,
                "non_numeric_rate_percent_num": 0,
                "blank_rate_percent": 0,
                "non_numeric_rate_percent": 0,
                "suppressed_rate_rows": 0,
                "suppressed_note_rows": 0,
                "footnote_note_rows": 0,
                "usable_rows": 0,
                "year_min": None,
                "latest_year": None,
                "latest_usable_year": None,
                "topics": defaultdict(int),
                "types": defaultdict(int),
            }
            merged[key] = slot
        slot["rows"] += _count(group.get("rows"))
        for name in (
            "numeric_rate_percent_num", "blank_rate_percent_num", "non_numeric_rate_percent_num",
            "blank_rate_percent", "non_numeric_rate_percent", "suppressed_rate_rows",
            "suppressed_note_rows", "footnote_note_rows", "usable_rows",
        ):
            slot[name] += _count(group.get(name))
        slot["year_min"] = _min_year(slot["year_min"], _int(group.get("year_min")))
        slot["latest_year"] = _max_year(slot["latest_year"], _int(group.get("latest_year")))
        slot["latest_usable_year"] = _max_year(
            slot["latest_usable_year"], _int(group.get("latest_usable_year"))
        )
        topic = chapter_map.normalize_title(group.get("topic"))
        row_type = " ".join(_text(group.get("row_type")).split())
        weight = _count(group.get("rows")) or 1
        if topic:
            slot["topics"][topic] += weight
        slot["types"][row_type] += weight
    output = []
    for slot in merged.values():
        slot["topic"] = _dominant(slot["topics"])
        slot["row_type"] = _dominant(slot["types"])
        output.append(slot)
    return output


def _dominant(weights):
    if not weights:
        return ""
    return sorted(weights, key=lambda name: (-weights[name], name.casefold()))[0]


def _lookup(exact, folded, title):
    found = exact.get(title)
    if found:
        return found
    return folded.get(title.casefold())


def _lhi_tree(titles_topics, map_path):
    """Sub-chapter counts for Leading Health Issues titles in the CSV."""
    exact, folded = chapter_map.load_lookup(map_path or chapter_map.MAP_PATH)
    placed = []
    for title, _topic in titles_topics:
        found = _lookup(exact, folded, title)
        if not found or found["chapter"] != lhi_structure.CHAPTER_ID:
            continue
        placed.append({
            "indicator_title": title,
            "subchapter": found.get("subchapter") or "",
            "subsection": found.get("subsection") or "",
        })
    return lhi_structure.tree_from_placements(placed)


def _chapter_rows(titles_topics, map_path):
    exact, folded = chapter_map.load_lookup(map_path or chapter_map.MAP_PATH)
    primary = defaultdict(int)
    also = defaultdict(int)
    unmapped = []
    for title, topic in titles_topics:
        found = _lookup(exact, folded, title)
        if found:
            primary[found["chapter"]] += 1
            if found.get("secondary"):
                also[found["secondary"]] += 1
            continue
        hint = chapter_map.keyword_chapter(title, topic, "")
        unmapped.append({
            "indicator": title,
            "topic_area": topic or "(no topic area)",
            "keyword_chapter": hint,
            "keyword_title": chapter_title(hint),
        })
    unmapped.sort(key=lambda item: (item["topic_area"].casefold(), item["indicator"].casefold()))
    seen = []
    for slug, title in CHAPTERS:
        seen.append(slug)
    for slug in sorted(set(primary) | set(also)):
        if slug not in seen:
            seen.append(slug)
    rows = []
    for slug in seen:
        rows.append({
            "chapter": slug,
            "title": chapter_title(slug),
            "indicators": primary.get(slug, 0),
            "also_cited": also.get(slug, 0),
        })
    return rows, unmapped


def _title_check(published_rows, csv_titles, default):
    if published_rows is None:
        return {
            "available": False,
            "geography": default,
            "published_titles": 0,
            "csv_titles": len(csv_titles),
            "mismatches": [],
            "published_not_in_csv": [],
            "csv_not_published": [],
        }
    published = []
    seen = set()
    default_fold = default.casefold()
    labeled = []
    unlabeled = []
    for row in published_rows:
        title = chapter_map.normalize_title(row.get("indicator_name") or row.get("indicator_title"))
        if not title:
            continue
        geo = " ".join(_text(row.get("geography")).split())
        unlabeled.append(title)
        if geo.casefold() == default_fold:
            labeled.append(title)
    chosen = labeled or unlabeled
    scope = "default county" if labeled else "all published rows"
    for title in chosen:
        key = title.casefold()
        if key in seen:
            continue
        seen.add(key)
        published.append(title)

    csv_by_key = {}
    csv_by_loose = defaultdict(list)
    for title in csv_titles:
        csv_by_key.setdefault(title.casefold(), title)
        csv_by_loose[loose_key(title)].append(title)

    mismatches = []
    published_missing = []
    matched_csv = set()
    for title in published:
        key = title.casefold()
        if key in csv_by_key:
            matched_csv.add(key)
            continue
        hits = csv_by_loose.get(loose_key(title), [])
        if hits:
            mismatches.append({"published": title, "csv": hits[0]})
            for hit in hits:
                matched_csv.add(hit.casefold())
            continue
        published_missing.append(title)
    csv_missing = [title for title in csv_titles if title.casefold() not in matched_csv]
    mismatches.sort(key=lambda item: item["published"].casefold())
    published_missing.sort(key=str.casefold)
    csv_missing.sort(key=str.casefold)
    return {
        "available": True,
        "geography": default,
        "scope": scope,
        "published_titles": len(published),
        "csv_titles": len(csv_titles),
        "mismatches": mismatches,
        "published_not_in_csv": published_missing,
        "csv_not_published": csv_missing,
    }


def _picker_names(places):
    """Place names on Pick a place: counties and regions, combined names once."""
    chosen = {}
    for place in places:
        name = " ".join(str(place.get("name") or "").split())
        if not name:
            continue
        if place_payloads.menu_kind(name, "") not in {"county", "region"}:
            continue
        key = place_payloads.place_identity(name)
        display = place_payloads.canonical_geography(name)
        current = chosen.get(key)
        if current is None or display.casefold() < current.casefold():
            chosen[key] = display
    return sorted(chosen.values(), key=str.casefold)


def _on_pick_a_place(name):
    text = " ".join(str(name or "").split())
    if place_payloads.menu_kind(text, "") not in {"county", "region"}:
        return False
    return True


def _omit_reason(kind, usable, other_count):
    if kind == "comparison":
        return "State comparison. Pick a place does not list it."
    if kind == "state":
        return "State total. Pick a place does not list it."
    if not usable:
        return "No numeric or suppressed rate, so Pick a place has nothing to show."
    if kind == "other":
        return "Pick a place lists counties and regions. Other geography types are not listed."
    return "Not listed on Pick a place."


def _type_note(in_menu, kinds, other_overflow):
    if in_menu:
        return "Listed on Pick a place."
    if kinds and kinds <= {"comparison", "state"}:
        return (
            "Pick a place does not list state totals or the excluding-New York City comparison."
        )
    if kinds <= {"other"}:
        return "Pick a place lists counties and regions. Other geography types are not listed."
    if kinds == {"county"} or kinds == {"region"}:
        return "No place of this type has a numeric or suppressed rate."
    return "No place of this type is on Pick a place."


def build_report(grain, published_rows, default_geography, map_path=None):
    """Coverage numbers from an aggregate grain. published_rows may be None."""
    default = " ".join(str(default_geography or "").split()) or "Orange County"
    totals = dict(grain.get("totals") or {})
    merged = _merge_place_indicators(grain.get("place_indicators") or [])

    topic_weights = defaultdict(lambda: defaultdict(int))
    for group in merged:
        if group["indicator"] and group["topic"]:
            topic_weights[group["indicator"].casefold()][group["topic"]] += group["rows"]

    indicator_by_key = {}
    for item in grain.get("indicators") or []:
        title = chapter_map.normalize_title(item.get("indicator"))
        if not title:
            continue
        key = title.casefold()
        current = indicator_by_key.get(key)
        if current is None:
            indicator_by_key[key] = {
                "indicator": title,
                "rows": _count(item.get("rows")),
                "places": _count(item.get("places")),
                "years": _count(item.get("years")),
                "year_min": _int(item.get("year_min")),
                "year_max": _int(item.get("year_max")),
            }
            continue
        # Same title with different spacing already collapsed. Keep the wider span.
        current["rows"] += _count(item.get("rows"))
        current["places"] = max(current["places"], _count(item.get("places")))
        current["years"] = max(current["years"], _count(item.get("years")))
        current["year_min"] = _min_year(current["year_min"], _int(item.get("year_min")))
        current["year_max"] = _max_year(current["year_max"], _int(item.get("year_max")))

    if not indicator_by_key:
        for group in merged:
            if not group["indicator"]:
                continue
            key = group["indicator"].casefold()
            slot = indicator_by_key.setdefault(key, {
                "indicator": group["indicator"],
                "rows": 0,
                "places": 0,
                "years": 0,
                "year_min": None,
                "year_max": None,
                "labels": set(),
            })
            slot["rows"] += group["rows"]
            slot["year_min"] = _min_year(slot["year_min"], group["latest_year"])
            slot["year_max"] = _max_year(slot["year_max"], group["latest_year"])

    places = {}
    for group in merged:
        if not group["place"]:
            continue
        key = group["place"].casefold()
        slot = places.setdefault(key, {
            "place": default if key == default.casefold() else group["place"],
            "rows": 0,
            "numeric_rate_percent_num": 0,
            "indicators": set(),
            "recent": set(),
            "usable_indicators": set(),
            "year_min": None,
            "year_max": None,
            "types": defaultdict(int),
            "usable": False,
        })
        slot["rows"] += group["rows"]
        slot["numeric_rate_percent_num"] += group["numeric_rate_percent_num"]
        slot["year_min"] = _min_year(slot["year_min"], group.get("year_min"))
        slot["year_max"] = _max_year(slot["year_max"], group["latest_year"])
        slot["types"][group["row_type"]] += group["rows"]
        if group["indicator"]:
            slot["indicators"].add(group["indicator"].casefold())
            if group["latest_year"] is not None and group["latest_year"] >= RECENT_YEAR:
                slot["recent"].add(group["indicator"].casefold())
            if group["usable_rows"] > 0:
                slot["usable_indicators"].add(group["indicator"].casefold())
                slot["usable"] = True
    for slot in places.values():
        slot["row_type"] = _dominant(slot["types"])
        slot["kind"] = geographies.place_kind(slot["place"], slot["row_type"], default)

    synthetic = []
    for group in merged:
        if group["usable_rows"] <= 0 or not group["indicator"] or not group["place"]:
            continue
        suppressed_only = (
            group["suppressed_rate_rows"] > 0
            and group["usable_rows"] <= group["suppressed_rate_rows"]
            and group["numeric_rate_percent_num"] <= 0
        )
        year = group["latest_usable_year"] if group["latest_usable_year"] is not None else group["latest_year"]
        place = default if group["place"].casefold() == default.casefold() else group["place"]
        synthetic.append({
            "indicator_name": group["indicator"],
            "geography": place,
            "geography_row_type": group["row_type"],
            "year": "" if year is None else str(year),
            "year_end": year,
            "value": None if suppressed_only else 1,
            "suppressed": suppressed_only,
            "topic_area": group["topic"],
        })
    payload = geographies.build_payload(synthetic, default)
    menu_names = _picker_names(payload.get("places") or [])
    menu_keys = {place_payloads.place_identity(name) for name in menu_names}
    shown_keys = set((payload.get("indicators") or {}))
    csv_place_keys = set(places)
    default_only = (
        default.casefold() in menu_keys
        and default.casefold() not in csv_place_keys
        and len(menu_keys) == 1
    )

    other_usable = [
        slot["place"] for slot in places.values()
        if slot["usable"] and slot["kind"] == "other"
    ]
    other_count = len({name.casefold() for name in other_usable})

    omitted = []
    for slot in places.values():
        if place_payloads.place_identity(slot["place"]) in menu_keys and _on_pick_a_place(slot["place"]):
            continue
        omitted.append({
            "place": slot["place"],
            "geography_row_type": slot["row_type"] or "(blank)",
            "kind": slot["kind"],
            "reason": _omit_reason(slot["kind"], slot["usable"], other_count),
        })
    omitted.sort(key=lambda item: item["place"].casefold())

    type_slots = {}
    for slot in places.values():
        label = slot["row_type"] or "(blank)"
        bucket = type_slots.setdefault(label, {
            "geography_row_type": label,
            "places": set(),
            "rows": 0,
            "menu_places": 0,
            "kinds": set(),
        })
        bucket["places"].add(slot["place"].casefold())
        bucket["rows"] += slot["rows"]
        bucket["kinds"].add(slot["kind"])
        if (
            place_payloads.place_identity(slot["place"]) in menu_keys
            and _on_pick_a_place(slot["place"])
        ):
            bucket["menu_places"] += 1
    geography_types = []
    overflow = other_count > geographies.MAX_OTHER_PLACES
    for bucket in type_slots.values():
        in_menu = bucket["menu_places"] > 0
        geography_types.append({
            "geography_row_type": bucket["geography_row_type"],
            "places": len(bucket["places"]),
            "rows": bucket["rows"],
            "in_site_menu": in_menu,
            "note": _type_note(in_menu, bucket["kinds"], overflow),
        })
    geography_types.sort(key=lambda item: (-item["places"], item["geography_row_type"].casefold()))

    used_total = len(shown_keys)
    counties = []
    for slot in places.values():
        if slot["kind"] not in {"county", "region"}:
            continue
        used = len(slot["usable_indicators"] & shown_keys)
        share = _percent(used, used_total)
        if used_total <= 0:
            thin = None
        else:
            thin = (used / used_total) < THIN_FRACTION
        counties.append({
            "place": slot["place"],
            "kind": slot["kind"],
            "indicators": len(slot["indicators"]),
            "indicators_latest_2019_or_later": len(slot["recent"]),
            "year_min": slot["year_min"],
            "year_max": slot["year_max"],
            "year_range": fmt_year_range(slot["year_min"], slot["year_max"]),
            "numeric_rate_percent": _percent(slot["numeric_rate_percent_num"], slot["rows"]),
            "numeric_rate_rows": slot["numeric_rate_percent_num"],
            "rows": slot["rows"],
            "used_indicators": used,
            "used_indicator_total": used_total,
            "used_percent": share,
            "thin": thin,
        })
    counties.sort(key=lambda item: (
        0 if item["kind"] == "county" else 1,
        0 if item["place"].casefold() == default.casefold() else 1,
        item["place"].casefold(),
    ))

    topics_for = {}
    for key, weights in topic_weights.items():
        topics_for[key] = _dominant(weights)
    for key, item in indicator_by_key.items():
        topics_for.setdefault(key, "")

    missing = []
    topic_summary = {}
    titles_topics = []
    csv_titles = []
    orange_titles = []
    orange_seen = set()
    for key, item in sorted(indicator_by_key.items(), key=lambda pair: pair[1]["indicator"].casefold()):
        title = item["indicator"]
        topic = topics_for.get(key) or "(no topic area)"
        if topic == "":
            topic = "(no topic area)"
        csv_titles.append(title)
        titles_topics.append((title, "" if topic == "(no topic area)" else topic))
        summary = topic_summary.setdefault(topic, {
            "topic_area": topic,
            "indicators": 0,
            "shown": 0,
            "missing": 0,
        })
        summary["indicators"] += 1
        if key in shown_keys:
            summary["shown"] += 1
        else:
            summary["missing"] += 1
            missing.append({"indicator": title, "topic_area": topic})
    missing.sort(key=lambda item: (item["topic_area"].casefold(), item["indicator"].casefold()))
    topic_rows = sorted(topic_summary.values(), key=lambda item: (-item["missing"], item["topic_area"].casefold()))

    for group in merged:
        if group["place"].casefold() == default.casefold() and group["indicator"]:
            if group["indicator"].casefold() not in orange_seen:
                orange_seen.add(group["indicator"].casefold())
                orange_titles.append(group["indicator"])

    try:
        chapter_rows, unmapped = _chapter_rows(titles_topics, map_path)
        lhi_tree = _lhi_tree(titles_topics, map_path)
        chapter_error = ""
    except (OSError, ValueError) as exc:
        chapter_rows, unmapped = [], []
        lhi_tree = []
        chapter_error = safe_error(exc)

    trend_items = []
    for item in indicator_by_key.values():
        topic = topics_for.get(item["indicator"].casefold()) or "(no topic area)"
        trend_items.append({
            "indicator": item["indicator"],
            "topic_area": topic or "(no topic area)",
            "years": item["years"],
            "year_min": item["year_min"],
            "year_max": item["year_max"],
            "year_range": fmt_year_range(item["year_min"], item["year_max"]),
        })
    trend_items.sort(key=lambda item: (-item["years"], item["indicator"].casefold()))
    year_counts = [item["years"] for item in trend_items]
    buckets = []
    assigned = 0
    for label, low, high in YEAR_BUCKETS:
        count = sum(1 for value in year_counts if value >= low and (high is None or value <= high))
        assigned += count
        buckets.append({"label": label, "indicators": count})
    unlabeled = len(year_counts) - assigned
    if unlabeled:
        buckets.append({"label": "No year label", "indicators": unlabeled})

    pairs = defaultdict(list)
    for slot in places.values():
        key = combined_parts(slot["place"])
        if key:
            pairs[key].append(slot["place"])
    reversed_places = []
    for key, names in pairs.items():
        unique = sorted(set(names), key=str.casefold)
        if len(unique) >= 2:
            reversed_places.append({"places": unique, "parts": list(key)})
    reversed_places.sort(key=lambda item: item["places"][0].casefold())

    quality = {
        "numeric_rate_percent_num": totals.get("numeric_rate_percent_num", 0),
        "blank_rate_percent_num": totals.get("blank_rate_percent_num", 0),
        "non_numeric_rate_percent_num": totals.get("non_numeric_rate_percent_num", 0),
        "blank_rate_percent": totals.get("blank_rate_percent", 0),
        "non_numeric_rate_percent": totals.get("non_numeric_rate_percent", 0),
        "suppressed_rate_rows": totals.get("suppressed_rate_rows", 0),
        "suppressed_note_rows": totals.get("suppressed_note_rows", 0),
        "footnote_note_rows": totals.get("footnote_note_rows", 0),
        "note_counts": grain.get("note_counts") or {},
        "notes": list(grain.get("notes") or []),
        "notes_error": grain.get("notes_error") or "",
        "reversed_geographies": reversed_places,
    }
    thin_places = [item["place"] for item in counties if item["thin"]]
    return {
        "generated": True,
        "permission_denied": False,
        "error": None,
        "detail": "",
        "source_table": RAW_TABLE,
        "default_geography": default,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "recent_year": RECENT_YEAR,
        "thin_fraction": THIN_FRACTION,
        "thin_percent": int(THIN_FRACTION * 100),
        "notes": {
            "totals": (
                "Counts include every row in the raw file: counties, regions, "
                "state totals, and every year, not only the latest year the site shows."
            ),
            "recent_year": (
                f"A recent indicator is one whose newest parsed year is {RECENT_YEAR} or later, "
                "including a row whose rate is blank."
            ),
            "thin": (
                "A county or region is thin when it has a numeric or suppressed rate for fewer "
                f"than {int(THIN_FRACTION * 100)}% of the indicators Pick a place can show."
            ),
            "numeric_rate": "The numeric-rate share is rows whose rate_percent_num can be read as a number.",
            "menu": (
                "Pick a place lists every county and region, and a combined county such as "
                "Essex/Hamilton once. State totals, the excluding-New York City comparison, "
                "and other geography types are not listed. The place report includes every year."
            ),
            "chapters": (
                "Chapter counts use data/indicator-chapter-map.csv. A title that file does not "
                "list is unmapped. The keyword rule is a hint, not a mapping. "
                "Leading health issues is split into sub-chapters and subsections so that "
                "chapter is not one long list."
            ),
        },
        "totals": {
            "rows": totals.get("rows", 0),
            "indicators": totals.get("indicators", len(indicator_by_key)),
            "places": totals.get("places", len(places)),
            "years": totals.get("years", 0),
            "topics": totals.get("topics", 0),
            "year_min": totals.get("year_min"),
            "year_max": totals.get("year_max"),
        },
        "geography_row_types": geography_types,
        "counties": counties,
        "thin_count": len(thin_places),
        "thin_places": thin_places,
        "site_vs_csv": {
            "menu_places": len(menu_names),
            "menu_place_names": menu_names,
            "all_places": len(places),
            "omitted_places": omitted,
            "default_listed_without_rows": default_only,
            "indicators_shown": len(shown_keys),
            "indicators_all": len(indicator_by_key),
            "missing_by_topic": topic_rows,
            "missing_indicators": missing,
            "trend": {
                "indicators": len(trend_items),
                "median_years": _median(year_counts),
                "min_years": min(year_counts) if year_counts else None,
                "max_years": max(year_counts) if year_counts else None,
                "buckets": buckets,
                "per_indicator": trend_items,
            },
        },
        "chapters": chapter_rows,
        "lhi_subchapters": lhi_tree,
        "chapter_error": chapter_error,
        "unmapped": unmapped,
        "title_check": _title_check(published_rows, orange_titles, default),
        "quality": quality,
    }


def failure_report(exc, default_geography="", notes_error=""):
    permission = is_permission_error(exc)
    if permission:
        error = (
            f"The build role could not read {RAW_TABLE}. "
            "This page has no counts. The rest of the site still publishes."
        )
    else:
        error = (
            "The coverage query did not finish, so this page has no counts. "
            "The rest of the site still publishes."
        )
    return {
        "generated": False,
        "permission_denied": permission,
        "error": error,
        "detail": safe_error(exc),
        "source_table": RAW_TABLE,
        "default_geography": " ".join(str(default_geography or "").split()),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "notes_error": notes_error,
    }


def html_table(caption, headers, rows, scroll=False):
    head = "".join(f'<th scope="col">{esc(header)}</th>' for header in headers)
    body = []
    for row in rows:
        cells = [f'<th scope="row">{esc(row[0])}</th>']
        for header, value in zip(headers[1:], row[1:]):
            cells.append(
                "<td>"
                f'<span class="cha-cell-label" aria-hidden="true">{esc(header)}</span>'
                f'<span class="cha-cell-value">{esc(value)}</span>'
                "</td>"
            )
        body.append("<tr>" + "".join(cells) + "</tr>")
    label = esc(caption)
    if scroll:
        wrap = f'<div class="cha-table-wrap cha-coverage-scroll" tabindex="0" role="region" aria-label="{label}">'
    else:
        wrap = '<div class="cha-table-wrap">'
    return (
        f"{wrap}"
        '<table class="cha-table">'
        f"<caption>{label}</caption>"
        f"<thead><tr>{head}</tr></thead>"
        f"<tbody>{''.join(body)}</tbody>"
        "</table></div>"
    )


def maybe_collapse(summary, table, count):
    if count <= COLLAPSE_AT:
        return table
    return (
        '<details class="cha-coverage-details">'
        f"<summary>{esc(summary)}</summary>"
        f"{table}"
        "</details>"
    )


def _p(text):
    return f'<p class="cha-coverage-note">{esc(text)}</p>'


def render_report(report):
    """Markdown and HTML for the Data coverage page."""
    if not report.get("generated"):
        parts = [
            "## Data coverage could not be counted",
            _p(report.get("error") or "The coverage query did not finish."),
        ]
        detail = _text(report.get("detail"))
        if detail:
            parts.append(_p(f"Athena returned: {detail}"))
        parts.append(_p(
            "The county chapters are unchanged. They still use the published rows."
        ))
        return "\n\n".join(parts)

    totals = report["totals"]
    site = report["site_vs_csv"]
    trend = site["trend"]
    quality = report["quality"]
    default = report.get("default_geography") or "Orange County"
    thin_percent = report.get("thin_percent", int(THIN_FRACTION * 100))
    parts = [
        _p(
            "This page counts what is in the statewide CHIRS file and what Pick a place uses. "
            "Pick a place is the search and list on the home page. Choosing a county or region "
            "opens that place's report. The written chapters stay the published rows for "
            f"{default}."
        ),
        _p(
            f"The counts come from {report.get('source_table') or RAW_TABLE}. "
            "The same numbers are in the coverage file linked below."
        ),
        '<p class="cha-coverage-note"><a href="../assets/coverage.json">coverage.json</a></p>',
        "## Raw totals",
        _p(report["notes"]["totals"]),
        html_table(
            "Raw CHIRS file totals",
            ["Measure", "Count"],
            [
                ["Rows", fmt_int(totals["rows"])],
                ["Indicators", fmt_int(totals["indicators"])],
                ["Places", fmt_int(totals["places"])],
                ["Year labels", fmt_int(totals["years"])],
                ["Topic areas", fmt_int(totals["topics"])],
            ],
        ),
        _p(
            "Year labels are the distinct values of data_year_title. Parsed years run from "
            f"{fmt_year_range(totals.get('year_min'), totals.get('year_max'))}."
        ),
        "### Geography types",
        _p(report["notes"]["menu"]),
    ]
    if report["geography_row_types"]:
        parts.append(html_table(
            "Places and rows by geography type, and whether that type is on Pick a place",
            ["Geography type", "Places", "Rows", "On Pick a place", "Note"],
            [
                [
                    item["geography_row_type"],
                    fmt_int(item["places"]),
                    fmt_int(item["rows"]),
                    "Yes" if item["in_site_menu"] else "No",
                    item["note"],
                ]
                for item in report["geography_row_types"]
            ],
            scroll=len(report["geography_row_types"]) > COLLAPSE_AT,
        ))
    else:
        parts.append(_p("The file has no geography types."))

    parts.extend([
        "## Per-county readiness",
        _p(
            "This is the section to use when deciding whether a county or region can support "
            "its own report. Pick a place can show "
            f"{fmt_int(site['indicators_shown'])} indicators. Each place is compared with that list."
        ),
        _p(report["notes"]["recent_year"]),
        _p(report["notes"]["thin"]),
        _p(report["notes"]["numeric_rate"]),
    ])
    if report["thin_count"]:
        parts.append(_p(
            f"{fmt_int(report['thin_count'])} "
            f"{'place is' if report['thin_count'] == 1 else 'places are'} thin."
        ))
    else:
        parts.append(_p("No county or region is thin."))
    if len(report["counties"]) > COLLAPSE_AT:
        parts.append(_p("This table scrolls so every county and region stays on the page."))
    if report["counties"]:
        parts.append(html_table(
            f"County and region readiness. Thin means fewer than {thin_percent} percent of the indicators Pick a place can show.",
            [
                "Place",
                "Type",
                "Indicators in the file",
                f"Latest year is {report.get('recent_year', RECENT_YEAR)} or later",
                "Year range",
                "Rows with a numeric rate",
                "Site indicators",
                "Thin",
            ],
            [
                [
                    item["place"],
                    "County" if item["kind"] == "county" else "Region",
                    fmt_int(item["indicators"]),
                    fmt_int(item["indicators_latest_2019_or_later"]),
                    item["year_range"],
                    fmt_pct(item["numeric_rate_percent"]),
                    f"{fmt_int(item['used_indicators'])} of {fmt_int(item['used_indicator_total'])}",
                    "Not rated" if item["thin"] is None else ("Yes" if item["thin"] else "No"),
                ]
                for item in report["counties"]
            ],
            scroll=len(report["counties"]) > COLLAPSE_AT,
        ))
    else:
        parts.append(_p("The file has no county or region rows."))

    parts.extend([
        "## What the site shows",
        "### Places",
        _p(
            f"Pick a place lists {fmt_int(site['menu_places'])} places. "
            f"The file has {fmt_int(site['all_places'])}."
        ),
    ])
    if site.get("default_listed_without_rows"):
        parts.append(_p(
            f"Pick a place lists {default} because it is this site's default county, "
            "and the file has no row for it."
        ))
    omitted = site["omitted_places"]
    if omitted:
        table = html_table(
            "Places in the file that are not on Pick a place",
            ["Place", "Geography type", "Why it is not on Pick a place"],
            [[item["place"], item["geography_row_type"], item["reason"]] for item in omitted],
            scroll=len(omitted) > COLLAPSE_AT,
        )
        parts.append(maybe_collapse(
            f"{len(omitted)} places are not on Pick a place",
            table,
            len(omitted),
        ))
    else:
        parts.append(_p("Every place in the file is on Pick a place."))

    parts.extend([
        "### Indicators",
        _p(
            f"The site shows {fmt_int(site['indicators_shown'])} indicators "
            f"(the latest year only). The file has {fmt_int(site['indicators_all'])}."
        ),
    ])
    if site["missing_by_topic"]:
        parts.append(html_table(
            "Indicators in the file and indicators the site shows, by topic area",
            ["Topic area", "In the file", "Shown on the site", "Not shown"],
            [
                [
                    item["topic_area"],
                    fmt_int(item["indicators"]),
                    fmt_int(item["shown"]),
                    fmt_int(item["missing"]),
                ]
                for item in site["missing_by_topic"]
            ],
            scroll=len(site["missing_by_topic"]) > COLLAPSE_AT,
        ))
    missing = site["missing_indicators"]
    if missing:
        table = html_table(
            "Indicator titles in the file that the site does not show",
            ["Indicator", "Topic area"],
            [[item["indicator"], item["topic_area"]] for item in missing],
            scroll=len(missing) > COLLAPSE_AT,
        )
        parts.append(maybe_collapse(
            f"{len(missing)} indicators are not shown",
            table,
            len(missing),
        ))
    else:
        parts.append(_p("Every indicator title in the file is available on Pick a place."))

    parts.extend([
        "### Years",
        _p(
            "Pick a place shows every year of an indicator for the county or region you choose. "
            "The file usually has more than one year. Year labels below are distinct "
            "values of data_year_title for that indicator, across every place."
        ),
    ])
    if trend["indicators"]:
        parts.append(_p(
            f"Across {fmt_int(trend['indicators'])} indicators, the median number of year labels is "
            f"{trend['median_years']}. The fewest is {fmt_int(trend['min_years'])} and the most is "
            f"{fmt_int(trend['max_years'])}."
        ))
        parts.append(html_table(
            "How many year labels each indicator has in the file",
            ["Year labels", "Indicators"],
            [[item["label"], fmt_int(item["indicators"])] for item in trend["buckets"]],
        ))
        table = html_table(
            "Year labels and parsed year range for each indicator",
            ["Indicator", "Topic area", "Year labels", "Year range"],
            [
                [item["indicator"], item["topic_area"], fmt_int(item["years"]), item["year_range"]]
                for item in trend["per_indicator"]
            ],
            scroll=len(trend["per_indicator"]) > COLLAPSE_AT,
        )
        parts.append(maybe_collapse(
            f"Year depth for {len(trend['per_indicator'])} indicators",
            table,
            len(trend["per_indicator"]),
        ))
    else:
        parts.append(_p("The file has no indicator titles."))

    parts.extend([
        "## Chapter map",
        _p(report["notes"]["chapters"]),
    ])
    if report.get("chapter_error"):
        parts.append(_p(f"The chapter map could not be read. {report['chapter_error']}"))
    elif report["chapters"]:
        parts.append(html_table(
            "CSV indicators mapped to each chapter by the chapter map",
            ["Chapter", "Indicators in the chapter map", "Also cited here"],
            [
                [item["title"], fmt_int(item["indicators"]), fmt_int(item["also_cited"])]
                for item in report["chapters"]
            ],
        ))
        tree = report.get("lhi_subchapters") or []
        if tree:
            rows = []
            for item in tree:
                rows.append([item["title"], "—", fmt_int(item["indicators"])])
                for subsection in item.get("subsections") or []:
                    rows.append([item["title"], subsection["title"], fmt_int(subsection["indicators"])])
            parts.append(html_table(
                "Leading health issues sub-chapters and subsections",
                ["Sub-chapter", "Subsection", "Indicators"],
                rows,
            ))
    unmapped = report["unmapped"]
    parts.append(_p(
        f"{fmt_int(len(unmapped))} indicator "
        f"{'title is' if len(unmapped) == 1 else 'titles are'} not in the chapter map."
    ))
    if unmapped:
        table = html_table(
            "CSV indicators the chapter map does not list. The keyword chapter is not a mapping.",
            ["Indicator", "Topic area", "Keyword chapter (not in the map)"],
            [
                [item["indicator"], item["topic_area"], item["keyword_title"]]
                for item in unmapped
            ],
            scroll=len(unmapped) > COLLAPSE_AT,
        )
        parts.append(maybe_collapse(
            f"{len(unmapped)} indicators are unmapped",
            table,
            len(unmapped),
        ))

    check = report["title_check"]
    parts.append(f"## Title check for {default}")
    if not check.get("available"):
        parts.append(_p(
            f"The published {default} indicator list was not available when this page was built, "
            "so title mismatches were not checked."
        ))
    else:
        scope = check.get("scope")
        if scope == "default county":
            parts.append(_p(
                f"Published titles are the {default} rows on the site. "
                f"CSV titles are the {default} rows in the file. "
                "Spacing and letter case are ignored. A punctuation difference is listed as a mismatch."
            ))
        else:
            parts.append(_p(
                "No published row was labeled with the default county, so this check uses every "
                "published title. CSV titles are still limited to that county."
            ))
        parts.append(_p(
            f"Published titles: {fmt_int(check['published_titles'])}. "
            f"CSV titles for {default}: {fmt_int(check['csv_titles'])}."
        ))
        parts.append(_list_or_sentence(
            "Titles that match after punctuation is removed but differ as text",
            "Different title text for the same indicator",
            ["Published title", "CSV title"],
            [[item["published"], item["csv"]] for item in check["mismatches"]],
            "No title differs only by punctuation.",
        ))
        parts.append(_list_or_sentence(
            "Published titles that are not in the CSV for this county",
            "Published titles missing from the CSV",
            ["Published title"],
            [[item] for item in check["published_not_in_csv"]],
            "Every published title is in the CSV for this county.",
        ))
        parts.append(_list_or_sentence(
            "CSV titles for this county that are not on the published pages",
            "CSV titles missing from the published pages",
            ["CSV title"],
            [[item] for item in check["csv_not_published"]],
            "Every CSV title for this county is on the published pages.",
        ))

    parts.extend([
        "## Data quality",
        _p(
            "Blank and non-numeric rates cannot be drawn as a number. "
            "A rate of s, *, or the word suppressed is counted as suppressed, not as a number. "
            "A note that mentions suppression is separate from a footnote."
        ),
        html_table(
            "Data-quality flags in the raw file",
            ["Flag", "Rows"],
            [
                ["rate_percent_num is a number", fmt_int(quality["numeric_rate_percent_num"])],
                ["rate_percent_num is blank", fmt_int(quality["blank_rate_percent_num"])],
                ["rate_percent_num is not a number", fmt_int(quality["non_numeric_rate_percent_num"])],
                ["rate_percent is blank", fmt_int(quality["blank_rate_percent"])],
                ["rate_percent is not a number", fmt_int(quality["non_numeric_rate_percent"])],
                ["rate_percent is suppressed (s, *, or the word suppressed)", fmt_int(quality["suppressed_rate_rows"])],
                ["data_notes names suppression", fmt_int(quality["suppressed_note_rows"])],
                ["data_notes is another footnote", fmt_int(quality["footnote_note_rows"])],
            ],
        ),
    ])
    reversed_rows = quality["reversed_geographies"]
    if reversed_rows:
        parts.append(html_table(
            "Combined place names that also appear with the names reversed",
            ["Places"],
            [[" and ".join(item["places"])] for item in reversed_rows],
            scroll=len(reversed_rows) > COLLAPSE_AT,
        ))
    else:
        parts.append(_p(
            "No reversed duplicate place names, such as Essex/Hamilton and Hamilton/Essex."
        ))
    if quality.get("notes_error"):
        parts.append(_p(
            "The note texts could not be listed. The row counts above still include every note. "
            f"{quality['notes_error']}"
        ))
    elif quality["notes"]:
        counts = quality.get("note_counts") or {}
        suppressed_distinct = (counts.get("suppressed") or {}).get("distinct", 0)
        footnote_distinct = (counts.get("footnote") or {}).get("distinct", 0)
        def _texts(count):
            return "text" if count == 1 else "texts"

        parts.append(_p(
            f"Suppression notes use {fmt_int(suppressed_distinct)} different {_texts(suppressed_distinct)}. "
            f"Other footnotes use {fmt_int(footnote_distinct)} different {_texts(footnote_distinct)}. "
            f"The list shows at most {NOTE_LIMIT} of each."
        ))
        table = html_table(
            "Most common suppression notes and footnotes",
            ["Kind", "Note", "Rows"],
            [
                [
                    "Suppressed" if item["kind"] == "suppressed" else "Footnote",
                    item["note"],
                    fmt_int(item["rows"]),
                ]
                for item in quality["notes"]
            ],
            scroll=len(quality["notes"]) > COLLAPSE_AT,
        )
        parts.append(maybe_collapse(
            f"{len(quality['notes'])} note texts",
            table,
            len(quality["notes"]),
        ))
    else:
        parts.append(_p("No suppression notes or footnotes were found."))
    return "\n\n".join(part for part in parts if part)


def _list_or_sentence(empty_sentence, caption, headers, rows, zero_sentence):
    if not rows:
        return _p(zero_sentence)
    table = html_table(caption, headers, rows, scroll=len(rows) > COLLAPSE_AT)
    return maybe_collapse(f"{len(rows)} {empty_sentence}", table, len(rows))


def render_page(path=PAYLOAD_PATH):
    path = Path(path)
    if not path.exists():
        return "\n\n".join([
            "## Data coverage has not been built",
            _p(
                "This page is filled when the site is published. "
                "The publish job writes assets/coverage.json from the raw CHIRS file. "
                "Until that file exists, there are no counts to show."
            ),
        ])
    report = json.loads(path.read_text(encoding="utf-8"))
    return render_report(report)


def write_report(report, path=PAYLOAD_PATH):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def load_published(path):
    if path is None:
        return None
    path = Path(path)
    if not path.exists():
        return None
    import pandas as pd
    frame = pd.read_csv(path, encoding="utf-8-sig")
    return frame.to_dict("records")


def query_athena(cfg):
    """Two aggregate queries. Raises the Athena error so the caller can warn."""
    import awswrangler as wr
    import boto3

    boto3.setup_default_session(region_name=cfg["aws_region"])
    # The SQL names cha_raw.chirs_curated_data_2026. The session database stays
    # cha, the same database the rest of the publish queries use.
    frame = wr.athena.read_sql_query(
        COVERAGE_SQL,
        database="cha",
        workgroup=cfg["athena_workgroup"],
        ctas_approach=False,
    )
    try:
        notes = wr.athena.read_sql_query(
            NOTES_SQL,
            database="cha",
            workgroup=cfg["athena_workgroup"],
            ctas_approach=False,
        )
    except Exception as exc:
        grain = grain_from_frames(frame, None)
        grain["notes_error"] = safe_error(exc)
        return grain
    return grain_from_frames(frame, notes)


def _warn(exc):
    if is_permission_error(exc):
        reason = f"The build role could not read {RAW_TABLE}."
    else:
        reason = "The coverage query did not finish."
    print(
        f"::warning::{reason} {safe_error(exc)} "
        "The Data coverage page will say so. Publish continues."
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from-csv", default=None, help="Aggregate this CSV instead of Athena")
    parser.add_argument("--published-csv", default=None, help="Published indicator rows for the title check")
    parser.add_argument("--map", default=None, help="Chapter map CSV (tests)")
    parser.add_argument("--out", default=str(PAYLOAD_PATH))
    args = parser.parse_args(argv)

    if args.from_csv and not Path(args.from_csv).exists():
        print(f"No coverage CSV at {args.from_csv}")
        return 1

    default = default_geography()
    published_path = args.published_csv if args.published_csv else (
        str(PUBLISHED_PATH) if PUBLISHED_PATH.exists() else None
    )
    try:
        if args.from_csv:
            import pandas as pd
            frame = pd.read_csv(args.from_csv, encoding="utf-8-sig")
            grain = rows_to_grain(frame.to_dict("records"))
        else:
            grain = query_athena(pipeline_config.load())
        published = load_published(published_path)
        report = build_report(grain, published, default, map_path=args.map)
    except Exception as exc:
        _warn(exc)
        report = failure_report(exc, default)
        write_report(report, args.out)
        return 0

    path = write_report(report, args.out)
    totals = report["totals"]
    print(
        f"Coverage: {totals['rows']} rows, {totals['indicators']} indicators, "
        f"{totals['places']} places, {report['thin_count']} thin counties or regions. "
        f"Wrote {path}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
