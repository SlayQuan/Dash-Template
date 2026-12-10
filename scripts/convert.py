#!/usr/bin/env python3
"""
convert.py — Turn the client's Excel data template into validated JSON.

Usage:
    python scripts/convert.py

Reads : data/source/cha-data-template.xlsx  (the file the county fills in)
Writes: data/json/<chapter>.json            (one file per chapter)

It VALIDATES as it goes and refuses to write bad data, so broken tables
never make it into the site. Run this every time the county sends updated data.

The same checks and the same JSON writer are used by fetch_from_athena.py, so a
site built from Athena gets exactly the files this script would have written.
"""

import json
import math
import sys
from pathlib import Path
from collections import defaultdict

import pandas as pd  # pip install pandas openpyxl

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "data" / "source" / "cha-data-template.xlsx"
OUT_DIR = ROOT / "data" / "json"
SHEET = "indicators"          # the tab clients fill in

# Columns we require in the Excel template. Keep in sync with the template.
REQUIRED = [
    "indicator_name", "chapter", "type", "number",
    "source", "year", "geography", "value",
]
OPTIONAL = ["comparison_value", "comparison_label", "unit", "notes", "caption", "alt_text"]


def fail(msg):
    print(f"\n❌  {msg}\n", file=sys.stderr)
    sys.exit(1)


def read_template(path=SOURCE, sheet=SHEET):
    """Read the indicators tab and tidy the column names. Drops fully blank rows."""
    if not Path(path).exists():
        fail(f"Can't find the data file at {path}\n"
             f"   Put the county's filled-in template there and re-run.")
    df = pd.read_excel(path, sheet_name=sheet)
    df.columns = [str(c).strip().lower() for c in df.columns]
    return df.dropna(how="all")


def validate(df, allow_blank_value=None):
    """Return a list of problems (empty list = good).

    allow_blank_value: optional boolean Series; rows where it is True may have a
    blank value (used for numbers hidden by the small-count rule).
    """
    missing_cols = [c for c in REQUIRED if c not in df.columns]
    if missing_cols:
        return [f"Template is missing required columns: {missing_cols}"]

    problems = []
    seen_numbers = defaultdict(set)   # (chapter, type) -> set of numbers

    for i, row in df.iterrows():
        line = i + 2  # +2 = header row + 1-indexing, matches Excel row numbers

        for col in REQUIRED:
            if col == "value" and allow_blank_value is not None and bool(allow_blank_value.get(i, False)):
                continue
            if pd.isna(row[col]) or str(row[col]).strip() == "":
                problems.append(f"Row {line}: missing '{col}'")

        t = str(row.get("type", "")).strip().lower()
        if t not in ("table", "figure"):
            problems.append(f"Row {line}: type must be 'table' or 'figure', got '{row.get('type')}'")

        # duplicate figure/table numbers within a chapter break cross-refs
        key = (str(row.get("chapter")).strip(), t)
        num = row.get("number")
        if num in seen_numbers[key]:
            problems.append(f"Row {line}: duplicate {t} number {num} in chapter '{row.get('chapter')}'")
        seen_numbers[key].add(num)

    return problems


def _clean(value):
    """JSON-safe value: blanks become null instead of NaN (NaN isn't valid JSON)."""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if hasattr(value, "item"):          # numpy scalar -> plain Python
        value = value.item()
    return value


def write_chapter_json(df, out_dir=OUT_DIR, extra_cols=()):
    """Write one JSON file per chapter. Returns the number of files written."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    all_cols = REQUIRED + [c for c in OPTIONAL if c in df.columns] + [c for c in extra_cols if c in df.columns]
    written = 0
    for chapter, group in df.groupby("chapter"):
        records = [{c: _clean(v) for c, v in rec.items()} for rec in group[all_cols].to_dict("records")]
        out = out_dir / f"{str(chapter).strip()}.json"
        out.write_text(json.dumps(records, indent=2, default=str))
        written += 1
        print(f"  ✓ {out.name}  ({len(records)} indicators)")
    return written


def main():
    df = read_template()

    problems = validate(df)
    if problems:
        print("Found problems in the data template:\n")
        for p in problems:
            print("  •", p)
        fail(f"{len(problems)} issue(s) above must be fixed before the site can build.")

    written = write_chapter_json(df)
    print(f"\n✅  Done. Wrote {written} chapter file(s) to {OUT_DIR}")


if __name__ == "__main__":
    main()
