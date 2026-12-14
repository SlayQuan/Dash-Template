"""
csv_loader - loads a CSV dropped into s3://<BUCKET>/raw/<client_id>/<name>.csv

Two kinds of CSV, decided by its columns (after the optional mapping file):

  1. Indicator rows: the file has the same columns as the Excel template's
     indicators tab (indicator_name, chapter, type, number, source, year,
     geography, value, ...). It goes into cha.indicators as dataset=<name>, and
     the site picks it up on the next build. A row with the same chapter + type +
     number as the Excel template replaces it on the site (newest wins).

  2. Anything else (for example a big file of individual records): it's stored
     as its own Athena table, cha_raw.<name>, every column as text. Then you turn
     it into indicator rows with one SQL query (pipeline/sql/04_...).

Built for big files: it reads in chunks of CHUNK_ROWS rows, so a 100+ MB CSV
loads without running out of memory. Uploading a file with the same name again
replaces that file's rows.

Runtime: Python 3.12. Layer: AWS SDK for pandas (awswrangler).
Memory: 2048 MB. Timeout: 15 minutes.
Trigger: S3 "All object create events", prefix raw/, suffix .csv.
Environment: BUCKET (your bucket name), CHUNK_ROWS (optional, default 200000).

Column names that differ from the template: upload a mapping file FIRST, next to
the CSV, with the same name (raw/<client_id>/my_data.mapping.json, then
raw/<client_id>/my_data.csv). pipeline/csv-template/mapping_example.json shows
every option.

TRY IT ON YOUR COMPUTER FIRST (no AWS needed, only pandas):
  python lambda_function.py --local my_data.csv --columns         # what's in it
  python lambda_function.py --local my_data.csv [--mapping m.json]  # which kind, and a preview

Failures show up in CloudWatch Logs for this function, with the reason.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.parse
from datetime import datetime, timezone

import pandas as pd

BUCKET = os.environ.get("BUCKET", "YOUR-BUCKET-NAME")  # PLACEHOLDER: set in the Lambda's settings
CHUNK_ROWS = int(os.environ.get("CHUNK_ROWS", "200000"))

# Same columns as scripts/load_to_athena.py (keep the two in step).
REQUIRED = ["indicator_name", "chapter", "type", "number", "source", "year", "geography", "value"]
OPTIONAL = [
    "comparison_value", "comparison_label", "unit", "notes", "caption", "alt_text",
    "numerator", "standard_error", "ci_lower", "ci_upper", "source_url",
]
COLUMNS = REQUIRED + OPTIONAL + ["loaded_at"]
ATHENA_TYPES = {c: "string" for c in COLUMNS}
ATHENA_TYPES.update({"number": "int", "value": "double", "comparison_value": "double",
                     "numerator": "double", "standard_error": "double", "ci_lower": "double",
                     "ci_upper": "double", "loaded_at": "timestamp"})

KEY_RE = re.compile(r"^raw/([a-z0-9][a-z0-9-]{1,39})/([A-Za-z0-9_-]{1,80})\.csv$")
RESERVED = {"template", "acs"}
COMMON_SUPPRESSED = {"s", "*", "n/a", "na", "-", "--", "suppressed"}


# ---------------------------------------------------------------------------------
# Mapping: turns a CSV's own column names into the template's.
# ---------------------------------------------------------------------------------

def apply_mapping(chunk: pd.DataFrame, mapping: dict) -> pd.DataFrame:
    """
    mapping keys (all optional):
      "rename":     {"Their Column": "template_column", ...}
      "constants":  {"template_column": "same value for every row"}
      "filter":     {"Their Column": ["keep this", "and this"]}   other rows are dropped
      "wide_years": {"value_regex": "^(19|20)\\d{2}$"}
                    for files with one column per year: those columns become rows,
                    with the year in year and the number in value.
      "suppressed_values": ["s", "*", "<10"]  text in value that means the source hid it
    """
    df = chunk.copy()
    df.columns = [str(c).strip() for c in df.columns]

    for col, keep in mapping.get("filter", {}).items():
        df = df[df[col].astype(str).str.strip().isin([str(k) for k in keep])]

    wide = mapping.get("wide_years")
    if wide:
        pattern = re.compile(wide.get("value_regex", r"^(19|20)\d{2}$"))
        year_cols = [c for c in df.columns if pattern.match(c)]
        df = df.melt(id_vars=[c for c in df.columns if c not in year_cols],
                     value_vars=year_cols, var_name="year", value_name="value")

    df = df.rename(columns={k: v for k, v in mapping.get("rename", {}).items() if k in df.columns})
    for target, value in mapping.get("constants", {}).items():
        df[target] = value
    df.columns = [c.strip().lower() for c in df.columns]
    return df


def is_indicator_file(df: pd.DataFrame) -> bool:
    return all(c in df.columns for c in REQUIRED)


def standardize(df: pd.DataFrame, mapping: dict, where: str) -> pd.DataFrame:
    """Indicator rows -> the table's columns and types. Raises with a plain reason."""
    for col in COLUMNS:
        if col not in df.columns:
            df[col] = ""
    df = df[COLUMNS].copy()
    for col in COLUMNS:
        df[col] = df[col].astype(str).str.strip().replace({"nan": "", "None": "", "NaN": ""})

    bad_type = ~df["type"].str.lower().isin(["table", "figure"])
    if bad_type.any():
        raise ValueError(f"{where}: type must be 'table' or 'figure'; found {df.loc[bad_type, 'type'].unique()[:5].tolist()}")
    number = pd.to_numeric(df["number"], errors="coerce")
    if number.isna().any():
        raise ValueError(f"{where}: number must be a whole number; found {df.loc[number.isna(), 'number'].unique()[:5].tolist()}")

    suppressed_text = {str(s).strip().lower() for s in mapping.get("suppressed_values", [])} | COMMON_SUPPRESSED
    out = df.copy()
    out["type"] = df["type"].str.lower()
    out["number"] = number.astype("Int32")
    for col in ("value", "comparison_value", "numerator", "standard_error", "ci_lower", "ci_upper"):
        cleaned = df[col].str.replace(",", "", regex=False).str.replace("$", "", regex=False).str.rstrip("%")
        out[col] = pd.to_numeric(cleaned, errors="coerce").astype("float64")

    text_value = df["value"].ne("") & out["value"].isna()
    source_hidden = text_value & df["value"].str.lower().isin(suppressed_text)
    # A value the source hid ("s", "*"...): numerator 0 makes the view mark it suppressed.
    out.loc[source_hidden, "numerator"] = 0.0
    unknown = text_value & ~source_hidden
    if unknown.any():
        raise ValueError(f"{where}: value must be a number or a suppressed mark; found "
                         f"{df.loc[unknown, 'value'].drop_duplicates().head(5).tolist()}. "
                         "Add the mark to suppressed_values in the mapping file if it means suppressed.")
    missing = df[["indicator_name", "chapter", "source", "year", "geography"]].eq("").any(axis=1)
    if missing.any():
        raise ValueError(f"{where}: {int(missing.sum())} rows are missing a required column "
                         "(indicator_name, chapter, source, year or geography).")
    return out.replace({"": None})


def raw_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Athena-safe column names for a raw table: lowercase letters, numbers and _."""
    names, seen = [], set()
    for c in df.columns:
        name = re.sub(r"[^a-z0-9]+", "_", str(c).lower()).strip("_") or "col"
        if name[0].isdigit():
            name = "c_" + name
        base, n = name, 2
        while name in seen or name in {"client", "loaded_at"}:
            name, n = f"{base}_{n}", n + 1
        seen.add(name)
        names.append(name)
    out = df.copy()
    out.columns = names
    return out


# ---------------------------------------------------------------------------------
# S3 / Lambda
# ---------------------------------------------------------------------------------

def read_mapping_s3(bucket: str, key: str) -> dict:
    import boto3

    mapping_key = key[: -len(".csv")] + ".mapping.json"
    s3 = boto3.client("s3")
    try:
        body = s3.get_object(Bucket=bucket, Key=mapping_key)["Body"].read()
    except s3.exceptions.NoSuchKey:
        return {}
    return json.loads(body)


def load_one(bucket: str, key: str) -> dict:
    import awswrangler as wr

    match = KEY_RE.match(key)
    if not match:
        raise ValueError(
            f"Skipped {key}: files must be raw/<client_id>/<name>.csv. client_id uses lowercase "
            "letters, numbers and -. The name uses letters, numbers, - and _ (no spaces)."
        )
    client, name = match.groups()
    dataset = name.lower().replace("-", "_")
    if dataset in RESERVED:
        raise ValueError(f"Skipped {key}: '{dataset}' is a reserved name, rename the file")

    mapping = read_mapping_s3(bucket, key)
    loaded_at = pd.Timestamp(datetime.now(timezone.utc)).tz_localize(None)
    total, kind = 0, None
    chunks = wr.s3.read_csv(f"s3://{bucket}/{key}", dtype=str, keep_default_na=False,
                            chunksize=CHUNK_ROWS, encoding_errors="replace")
    for i, chunk in enumerate(chunks):
        df = apply_mapping(chunk, mapping)
        if kind is None:
            kind = "indicators" if is_indicator_file(df) else "raw"
        if kind == "indicators":
            df = standardize(df, mapping, key)
            df["loaded_at"] = loaded_at
            df["client"] = client
            df["dataset"] = dataset
            target = dict(path=f"s3://{bucket}/curated/indicators/", database="cha", table="indicators",
                          partition_cols=["client", "dataset"], dtype=ATHENA_TYPES)
        else:
            df = raw_columns(df)
            df["loaded_at"] = loaded_at
            df["client"] = client
            target = dict(path=f"s3://{bucket}/curated/raw/{dataset}/", database="cha_raw", table=dataset,
                          partition_cols=["client"],
                          dtype={**{c: "string" for c in df.columns if c not in ("loaded_at", "client")},
                                 "loaded_at": "timestamp"})
        wr.s3.to_parquet(
            df=df,
            dataset=True,
            # The first chunk replaces any earlier load of this file; the rest add to it.
            mode="overwrite_partitions" if i == 0 else "append",
            **target,
        )
        total += len(df)
        print(json.dumps({"chunk": i + 1, "rows": len(df), "total": total}))
    result = {"loaded": key, "rows": total, "client": client, "kind": kind,
              "table": "cha.indicators" if kind == "indicators" else f"cha_raw.{dataset}"}
    print(json.dumps(result))
    return result


def lambda_handler(event, context):
    results = []
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
        if bucket != BUCKET:
            raise ValueError(f"Unexpected bucket {bucket}")
        results.append(load_one(bucket, key))
    return {"loaded": results}


# ---------------------------------------------------------------------------------
# Local preview: python lambda_function.py --local file.csv [--mapping file.mapping.json]
# ---------------------------------------------------------------------------------

def _local_preview(argv: list[str]) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Check a CSV and its mapping before uploading.")
    parser.add_argument("--local", required=True, help="Path to your CSV")
    parser.add_argument("--mapping", default=None, help="Path to the mapping JSON")
    parser.add_argument("--columns", action="store_true", help="Only print the CSV's columns and 5 rows")
    args = parser.parse_args(argv)

    if args.columns:
        sample = pd.read_csv(args.local, dtype=str, keep_default_na=False, nrows=5, encoding_errors="replace")
        print("Columns:", list(sample.columns))
        print(sample.to_string())
        return

    mapping = json.load(open(args.mapping, encoding="utf-8")) if args.mapping else {}
    total, kind, preview = 0, None, []
    for chunk in pd.read_csv(args.local, dtype=str, keep_default_na=False,
                             chunksize=CHUNK_ROWS, encoding_errors="replace"):
        df = apply_mapping(chunk, mapping)
        kind = kind or ("indicators" if is_indicator_file(df) else "raw")
        df = standardize(df, mapping, args.local) if kind == "indicators" else raw_columns(df)
        total += len(df)
        if sum(len(p) for p in preview) < 2000:
            preview.append(df.head(2000))
    out = re.sub(r"\.csv$", "", args.local) + ".preview.csv"
    pd.concat(preview).head(2000).to_csv(out, index=False)
    if kind == "indicators":
        print(f"OK: {total:,} indicator rows. They'd go into cha.indicators. Preview: {out}")
    else:
        missing = [c for c in REQUIRED if c not in df.columns]
        print(f"OK: {total:,} rows. This isn't one row per table or figure (no {', '.join(missing)}), "
              f"so it would be stored as its own table, cha_raw.<name>. Preview: {out}")


if __name__ == "__main__":
    _local_preview(sys.argv[1:])
