"""Shared cha.indicators columns for the public-source loads.

Partition columns (client, dataset) are the S3 path, not fields in the file.
standard_error, ci_lower, and ci_upper are what the reliability badge reads.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

# 95% interval is estimate ± 1.96 standard errors. Width / 3.92 is the SE.
Z95 = 1.96

DATA_COLUMNS = [
    "indicator_name",
    "chapter",
    "type",
    "number",
    "source",
    "year",
    "geography",
    "value",
    "comparison_value",
    "comparison_label",
    "unit",
    "notes",
    "caption",
    "alt_text",
    "numerator",
    "standard_error",
    "ci_lower",
    "ci_upper",
    "source_url",
    "loaded_at",
]

ADDED_COLUMNS = (
    ("standard_error", "double"),
    ("ci_lower", "double"),
    ("ci_upper", "double"),
    ("source_url", "string"),
)

DATASETS = ("cdc-places", "county-health-rankings", "acs")

REVIEW_REASON = (
    "New public-source indicator. Placement was assigned from the source "
    "category and has not been checked against the CHA text."
)

MAP_FIELDS = [
    "chapter", "needs_review", "review_reason", "subchapter", "subsection", "also_cite_in",
    "current_athena_chapter", "indicator_title", "topic_area", "measurement",
    "polarity", "nys_comparator_in_csv", "nys_excl_nyc_comparator_in_csv",
    "latest_oc_value_flag", "years_available", "latest_period",
    "prevention_agenda_priority", "pa_objective", "source", "source_label_latest",
    "why_it_belongs", "used_in_oc_cha_2025_chapters", "used_in_oc_cha_2022_pages",
    "duplicate_title_other_topic",
]


def number_or_none(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text or text.lower() in {"nan", "none", "null", "na", "."}:
            return None
        value = text
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def se_from_ci(low, high):
    if low is None or high is None or high < low:
        return None
    return (high - low) / (2 * Z95)


def ci_from_se(estimate, se):
    """95% interval from a standard error, in the same units as the estimate."""
    if estimate is None or se is None or se < 0:
        return None, None
    return estimate - Z95 * se, estimate + Z95 * se


def se_from_moe(moe):
    """ACS margins of error are 90% intervals. SE = MOE / 1.645."""
    if moe is None or moe < 0:
        return None
    return moe / 1.645


def indicator(
    *,
    name,
    chapter,
    source,
    source_url,
    year,
    geography,
    value,
    comparison_value,
    comparison_label,
    unit,
    notes,
    numerator=None,
    se=None,
    ci_low=None,
    ci_high=None,
    subsection="",
    also_cite_in="",
    polarity="",
    why="",
    topic="",
):
    """One indicator, before it is split into a table row and a figure row."""
    if se is None:
        se = se_from_ci(ci_low, ci_high)
    elif ci_low is None or ci_high is None:
        ci_low, ci_high = ci_from_se(value, se)
    year_text = "" if year is None else str(year)
    place = geography or ""
    other = comparison_label or ""
    caption = f"{name}, {place}"
    if other and comparison_value is not None:
        caption += f" compared with {other}"
    if year_text:
        caption += f", {year_text}"
    caption += "."
    return {
        "indicator_name": name,
        "chapter": chapter,
        "source": source,
        "source_url": source_url,
        "year": year_text,
        "geography": place,
        "value": value,
        "comparison_value": comparison_value,
        "comparison_label": other if comparison_value is not None else None,
        "unit": unit,
        "notes": notes,
        "caption": caption,
        "alt_text": caption,
        "numerator": numerator,
        "standard_error": se,
        "ci_lower": ci_low,
        "ci_upper": ci_high,
        "subsection": subsection,
        "also_cite_in": also_cite_in,
        "polarity": polarity,
        "why": why,
        "topic": topic,
    }


def to_frame(indicators, number_base, loaded_at=None):
    """Table and figure rows. Numbers start at number_base and do not collide with the reference load."""
    if loaded_at is None:
        loaded_at = pd.Timestamp(datetime.now(timezone.utc)).tz_localize(None)
    ordered = sorted(
        indicators,
        key=lambda item: (
            item.get("chapter") or "",
            item.get("subsection") or "",
            (item.get("indicator_name") or "").casefold(),
        ),
    )
    rows = []
    for offset, item in enumerate(ordered, start=1):
        number = number_base + offset
        for kind in ("figure", "table"):
            rows.append({
                "indicator_name": item["indicator_name"],
                "chapter": item["chapter"],
                "type": kind,
                "number": number,
                "source": item["source"],
                "year": item["year"],
                "geography": item["geography"],
                "value": item["value"],
                "comparison_value": item["comparison_value"],
                "comparison_label": item["comparison_label"],
                "unit": item["unit"],
                "notes": item["notes"],
                "caption": item["caption"],
                "alt_text": item["alt_text"],
                "numerator": item["numerator"],
                "standard_error": item["standard_error"],
                "ci_lower": item["ci_lower"],
                "ci_upper": item["ci_upper"],
                "source_url": item["source_url"],
                "loaded_at": loaded_at,
            })
    frame = pd.DataFrame(rows, columns=DATA_COLUMNS)
    frame["number"] = frame["number"].astype("int32")
    for column in ("value", "comparison_value", "numerator", "standard_error", "ci_lower", "ci_upper"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame["loaded_at"] = pd.to_datetime(frame["loaded_at"]).astype("datetime64[ms]")
    return frame


def write_parquet(frame: pd.DataFrame, path: Path) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    schema = pa.schema([
        ("indicator_name", pa.string()),
        ("chapter", pa.string()),
        ("type", pa.string()),
        ("number", pa.int32()),
        ("source", pa.string()),
        ("year", pa.string()),
        ("geography", pa.string()),
        ("value", pa.float64()),
        ("comparison_value", pa.float64()),
        ("comparison_label", pa.string()),
        ("unit", pa.string()),
        ("notes", pa.string()),
        ("caption", pa.string()),
        ("alt_text", pa.string()),
        ("numerator", pa.float64()),
        ("standard_error", pa.float64()),
        ("ci_lower", pa.float64()),
        ("ci_upper", pa.float64()),
        ("source_url", pa.string()),
        ("loaded_at", pa.timestamp("ms")),
    ])
    table = pa.Table.from_pandas(frame, schema=schema, preserve_index=False)
    pq.write_table(table, path)


def map_row(item, source_label, period):
    """A chapter-map row for a new indicator. needs_review stays yes."""
    title = item["indicator_name"]
    subchapter = item.get("subchapter") or ""
    subsection = item.get("subsection") or ""
    if item.get("chapter") == "08-leading-health-issues" and not subchapter:
        try:
            import sys
            from pathlib import Path
            scripts = Path(__file__).resolve().parents[2] / "scripts"
            if str(scripts) not in sys.path:
                sys.path.insert(0, str(scripts))
            import lhi_structure
            subchapter, subsection = lhi_structure.placement_for(
                title, item.get("topic") or "", subsection, item["chapter"]
            )
        except Exception:
            subchapter = subchapter or ""
    return {
        "chapter": item["chapter"],
        "needs_review": "yes",
        "review_reason": REVIEW_REASON,
        "subchapter": subchapter,
        "subsection": subsection,
        "also_cite_in": item.get("also_cite_in") or "",
        "current_athena_chapter": item["chapter"],
        "indicator_title": title,
        "topic_area": item.get("topic") or "",
        "measurement": item.get("unit") or "",
        "polarity": item.get("polarity") or "",
        "nys_comparator_in_csv": "yes" if item.get("comparison_value") is not None else "",
        "nys_excl_nyc_comparator_in_csv": "",
        "latest_oc_value_flag": "",
        "years_available": "",
        "latest_period": period or item.get("year") or "",
        "prevention_agenda_priority": "",
        "pa_objective": "",
        "source": source_label,
        "source_label_latest": source_label,
        "why_it_belongs": item.get("why") or REVIEW_REASON,
        "used_in_oc_cha_2025_chapters": "",
        "used_in_oc_cha_2022_pages": "",
        "duplicate_title_other_topic": "",
    }
