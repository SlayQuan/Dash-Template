#!/usr/bin/env python3
"""
convert.py — Turn the client's Excel data template into validated JSON.

Usage:
    python scripts/convert.py

Reads : data/source/cha-data-template.xlsx  (the file the county fills in)
Writes: data/json/<chapter>.json            (one file per chapter)

It VALIDATES as it goes and refuses to write bad data, so broken tables
never make it into the site. Run this every time the county sends updated data.
"""

import json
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


def main():
    if not SOURCE.exists():
        fail(f"Can't find the data file at {SOURCE}\n"
             f"   Put the county's filled-in template there and re-run.")

    df = pd.read_excel(SOURCE, sheet_name=SHEET)
    df.columns = [c.strip().lower() for c in df.columns]

    # 1. Structure check
    missing_cols = [c for c in REQUIRED if c not in df.columns]
    if missing_cols:
        fail(f"Template is missing required columns: {missing_cols}")

    # 2. Row-level validation — collect ALL problems, then report once
    problems = []
    seen_numbers = defaultdict(set)   # (chapter, type) -> set of numbers

    for i, row in df.iterrows():
        line = i + 2  # +2 = header row + 1-indexing, matches Excel row numbers

        for col in REQUIRED:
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

    if problems:
        print("Found problems in the data template:\n")
        for p in problems:
            print("  •", p)
        fail(f"{len(problems)} issue(s) above must be fixed before the site can build.")

    # 3. Group by chapter and write one JSON file each
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    all_cols = REQUIRED + [c for c in OPTIONAL if c in df.columns]
    written = 0
    for chapter, group in df.groupby("chapter"):
        records = group[all_cols].where(pd.notna(group[all_cols]), None).to_dict("records")
        out = OUT_DIR / f"{str(chapter).strip()}.json"
        out.write_text(json.dumps(records, indent=2, default=str))
        written += 1
        print(f"  ✓ {out.name}  ({len(records)} indicators)")

    print(f"\n✅  Done. Wrote {written} chapter file(s) to {OUT_DIR}")


if __name__ == "__main__":
    main()
