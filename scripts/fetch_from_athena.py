#!/usr/bin/env python3
"""
fetch_from_athena.py — build data/json/ from Athena instead of the Excel file.

    python scripts/fetch_from_athena.py                              # in GitHub Actions
    python scripts/fetch_from_athena.py --from-csv data/athena/preview.csv   # local test, no AWS

Reads only the view cha.indicators_public, only for this site's client_id, runs
convert.py's checks and writes the same data/json/<chapter>.json files that
convert.py writes. Chapters and render_helpers.py don't change.

Rows whose value the view hid (small counts) arrive with value null and
"suppressed": true; render_helpers.py shows them as suppressed.
The build stops if Athena returns no rows or the rows fail the checks, so a
broken query never publishes an empty or half-built site. Any chapter JSON
already on disk is deleted before the query, so a failed fetch cannot leave
sample rows for quarto render to pick up.
"""

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import convert  # noqa: E402
import pipeline_config  # noqa: E402

QUERY = """
SELECT indicator_name, chapter, type, number, source, year, geography, value,
       comparison_value, comparison_label, unit, notes, caption, alt_text,
       suppressed, dataset, loaded_at
FROM cha.indicators_public
WHERE client = ?
ORDER BY chapter, type, number
"""


def read_athena(cfg):
    import awswrangler as wr
    import boto3

    boto3.setup_default_session(region_name=cfg["aws_region"])
    return wr.athena.read_sql_query(
        QUERY,
        database="cha",
        workgroup=cfg["athena_workgroup"],
        params=[cfg["client_id"]],
        paramstyle="qmark",
        ctas_approach=False,
    )


def tidy(rows):
    rows = rows.reset_index(drop=True)
    if "suppressed" not in rows.columns:
        rows["suppressed"] = False
    rows["suppressed"] = rows["suppressed"].fillna(False).astype(str).str.lower().isin(["true", "1"])
    rows["number"] = pd.to_numeric(rows["number"]).astype(int)
    # Years like "2023" come back as text; give the JSON a whole number like convert.py does.
    rows["year"] = rows["year"].map(lambda y: int(y) if isinstance(y, str) and y.isdigit() else y)
    return rows


def clear_chapter_json(out_dir):
    """Drop previously written chapter files before a fetch, including sample JSON."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.json"):
        old.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from-csv", default=None, help="Read rows from this CSV instead of Athena (for testing)")
    parser.add_argument("--out-dir", default=str(convert.OUT_DIR))
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    clear_chapter_json(out_dir)

    cfg = pipeline_config.load()
    if args.from_csv:
        rows = pd.read_csv(args.from_csv)
        if "client" in rows.columns:
            rows = rows[rows["client"] == cfg["client_id"]]
    else:
        rows = read_athena(cfg)

    if rows.empty:
        convert.fail(f"Athena returned no rows for client={cfg['client_id']}. Nothing was built. "
                     "Check pipeline.client_id and that the data was loaded.")
    rows = tidy(rows)

    copy = Path("data/athena/indicators_public.csv")
    copy.parent.mkdir(parents=True, exist_ok=True)
    rows.to_csv(copy, index=False)
    print(f"Got {len(rows)} rows for client={cfg['client_id']} ({int(rows['suppressed'].sum())} suppressed). "
          f"Saved a copy to {copy}")

    problems = convert.validate(rows, allow_blank_value=rows["suppressed"])
    if problems:
        for p in problems[:30]:
            print("  •", p.replace("Row ", "Result row "))
        convert.fail(f"{len(problems)} issue(s) in the published rows. Nothing was built.")

    written = convert.write_chapter_json(rows, out_dir, extra_cols=["suppressed"])
    print(f"\n✅  Done. Wrote {written} chapter file(s) to {out_dir}")


if __name__ == "__main__":
    main()
