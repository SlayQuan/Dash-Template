#!/usr/bin/env python3
"""
load_to_athena.py — send the client's filled-in Excel template to Athena.

    python scripts/load_to_athena.py --dry-run     # check it, write a preview, touch nothing
    python scripts/load_to_athena.py               # load it (needs AWS sign-in)

Reads the same file and runs the same checks as convert.py, then writes the rows
to the Athena table cha.indicators, tagged with this site's pipeline.client_id.
Loading again replaces this client's template rows; other clients and other
datasets (census, CSV drops) are left alone.

Optional column: `numerator` (the count behind a rate). If you fill it in, the
view cha.indicators_public hides the value when the count is below the
small-count threshold. Leave it out and nothing is hidden.
"""

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import convert  # noqa: E402
import pipeline_config  # noqa: E402

DATABASE = "cha"
TABLE = "indicators"

# Partition this script writes from the Excel workbook convert.py reads.
# The public view also keeps dataset 'reference' and 'reference_sql'
# (the CHIRS loads). See pipeline/sql/02_create_indicators_public_view.sql.
EXCEL_DATASET = "template"

# The Athena table's columns, in order. Partition columns (client, dataset) come last.
COLUMNS = convert.REQUIRED + convert.OPTIONAL + [
    "numerator", "standard_error", "ci_lower", "ci_upper", "source_url", "loaded_at",
]
PARTITIONS = ["client", "dataset"]
ATHENA_TYPES = {
    "indicator_name": "string", "chapter": "string", "type": "string", "number": "int",
    "source": "string", "year": "string", "geography": "string", "value": "double",
    "comparison_value": "double", "comparison_label": "string", "unit": "string",
    "notes": "string", "caption": "string", "alt_text": "string",
    "numerator": "double", "standard_error": "double", "ci_lower": "double",
    "ci_upper": "double", "source_url": "string", "loaded_at": "timestamp",
}


def to_table(df, client, dataset):
    """Put a validated template DataFrame into the table's shape and types."""
    out = pd.DataFrame(index=df.index)
    for col in COLUMNS:
        out[col] = df[col] if col in df.columns else None
    out["type"] = out["type"].astype(str).str.strip().str.lower()
    out["chapter"] = out["chapter"].astype(str).str.strip()
    out["number"] = pd.to_numeric(out["number"], errors="raise").astype("Int32")
    out["year"] = out["year"].map(lambda y: None if pd.isna(y) else (str(int(y)) if isinstance(y, float) and y.is_integer() else str(y)))
    for col in ("value", "comparison_value", "numerator", "standard_error", "ci_lower", "ci_upper"):
        out[col] = pd.to_numeric(out[col], errors="coerce").astype("float64")
    for col, kind in ATHENA_TYPES.items():
        if kind == "string" and col not in ("type", "chapter", "year"):
            out[col] = out[col].map(lambda v: None if pd.isna(v) else str(v))
    out["loaded_at"] = pd.Timestamp(datetime.now(timezone.utc)).tz_localize(None)
    out["client"] = client
    out["dataset"] = dataset
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", default=str(convert.SOURCE), help="The filled-in template (default: data/source/...)")
    parser.add_argument("--dataset", default=EXCEL_DATASET, help="Name for this load (default: template)")
    parser.add_argument("--dry-run", action="store_true", help="Check and write data/athena/preview.csv only")
    args = parser.parse_args()

    cfg = pipeline_config.load()
    df = convert.read_template(args.file)
    problems = convert.validate(df)
    if problems:
        print("Found problems in the data template:\n")
        for p in problems:
            print("  •", p)
        convert.fail(f"{len(problems)} issue(s) above must be fixed before loading.")

    table = to_table(df, cfg["client_id"], args.dataset)
    print(f"Checked {len(table)} rows across {table['chapter'].nunique()} chapters for client={cfg['client_id']}.")

    if args.dry_run:
        out = Path("data/athena/preview.csv")
        out.parent.mkdir(parents=True, exist_ok=True)
        table.to_csv(out, index=False)
        print(f"Dry run: wrote {out}. Nothing was sent to AWS.")
        return

    bucket = pipeline_config.needs_real_value(cfg, "bucket")
    import awswrangler as wr  # only needed for the real load
    import boto3

    boto3.setup_default_session(region_name=cfg["aws_region"])
    wr.s3.to_parquet(
        df=table,
        path=f"s3://{bucket}/curated/indicators/",
        dataset=True,
        partition_cols=PARTITIONS,
        mode="overwrite_partitions",
        database=DATABASE,
        table=TABLE,
        dtype=ATHENA_TYPES,
    )
    print(f"Loaded into {DATABASE}.{TABLE} (client={cfg['client_id']}, dataset={args.dataset}).")


if __name__ == "__main__":
    main()
