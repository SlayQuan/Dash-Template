"""Append new indicator titles to data/indicator-chapter-map.csv.

Existing rows are left as they are. A title already in the file is not added
again. New rows are flagged needs_review.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from pipeline.loaders.schema import MAP_FIELDS, REVIEW_REASON, map_row

ROOT = Path(__file__).resolve().parents[2]
MAP_PATH = ROOT / "data" / "indicator-chapter-map.csv"


def _read(path: Path):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        fields = reader.fieldnames or MAP_FIELDS
    return fields, rows


def choose_title(base: str, other_titles: set[str], used: set[str], suffix: str) -> str:
    """Qualify a title that already belongs to another source. One suffix, not a second one."""
    title = " ".join(base.split())
    if title.casefold() in other_titles:
        title = f"{title} ({suffix})"
    key = title.casefold()
    if key in used:
        raise ValueError(f"Two public-source indicators share the title {title!r}.")
    used.add(key)
    return title


def titles_by_owner(path: Path = MAP_PATH):
    """Titles this loader added, and titles that were already in the assessment map."""
    _fields, rows = _read(path)
    ours = set()
    others = set()
    for row in rows:
        key = " ".join((row.get("indicator_title") or "").split()).casefold()
        if not key:
            continue
        reason = row.get("review_reason") or ""
        if reason.startswith("New public-source"):
            ours.add(key)
        else:
            others.add(key)
    return ours, others


def apply_titles(indicators: list, others: set[str], used: set[str], suffix: str) -> list:
    renamed = []
    for item in indicators:
        item = dict(item)
        previous = item["indicator_name"]
        item["indicator_name"] = choose_title(previous, others, used, suffix)
        caption = item.get("caption") or ""
        if caption.startswith(previous):
            item["caption"] = item["indicator_name"] + caption[len(previous):]
            item["alt_text"] = item["caption"]
        renamed.append(item)
    return renamed


def append_mappings(indicators: list, source_label: str, period: str, path: Path = MAP_PATH) -> int:
    """Append indicators that are not already in the lookup. Returns how many were added."""
    fields, rows = _read(path)
    existing = {" ".join((row.get("indicator_title") or "").split()).casefold() for row in rows}
    new_rows = []
    for item in indicators:
        title = " ".join(item["indicator_name"].split())
        if title.casefold() in existing:
            continue
        proposal = map_row(item, source_label, period)
        proposal["indicator_title"] = title
        proposal["review_reason"] = REVIEW_REASON
        proposal["needs_review"] = "yes"
        new_rows.append({field: proposal.get(field, "") or "" for field in fields})
        existing.add(title.casefold())
    if not new_rows:
        return 0
    original = path.read_text(encoding="utf-8")
    if original and not original.endswith("\n"):
        original += "\n"
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
    for row in new_rows:
        writer.writerow(row)
    path.write_text(original + buffer.getvalue(), encoding="utf-8")
    return len(new_rows)
