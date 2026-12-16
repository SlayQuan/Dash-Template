#!/usr/bin/env python3
"""
fetch_from_athena.py — build data/json/ from Athena instead of the Excel file.

    python scripts/fetch_from_athena.py                              # in GitHub Actions
    python scripts/fetch_from_athena.py --from-csv data/athena/preview.csv   # local test, no AWS

Reads only the view cha.indicators_public, only for this site's client_id, runs
convert.py's checks and writes the same data/json/<chapter>.json files that
convert.py writes.

Each row gets a reliability rating (Reportable, Caution, Suppress, or Not
assessed) from county-config.yml. data/indicator-chapter-map.csv overrides
the stored chapter only when this client has no file at
chapter-gen/plans/<client_id>.plan.json. A plan wins: chapters stay as stored
so apply_plan.py can place each row, including on "Not yet sorted". An
indicator that is not in the lookup keeps the keyword chapter.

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
import chapter_map  # noqa: E402
import convert  # noqa: E402
import pipeline_config  # noqa: E402
import reliability  # noqa: E402

BASE_COLUMNS = [
    "indicator_name", "chapter", "type", "number", "source", "year", "geography",
    "value", "comparison_value", "comparison_label", "unit", "notes", "caption",
    "alt_text", "suppressed", "dataset", "loaded_at",
]
# Present only after the public view is rebuilt to pass them through.
# Names are an allow-list: they are never taken from the query result.
OPTIONAL_COLUMNS = [
    "numerator", "events", "topic_area",
    "se", "standard_error", "std_error", "standard_error_value",
    "ci_lower", "ci_upper", "ci_low", "ci_high",
    "lower_ci", "upper_ci", "lower_95", "upper_95",
    "ci_95_lower", "ci_95_upper", "lci", "uci",
    "source_url",
]


def _query(columns):
    chosen = ", ".join(columns)
    return (
        f"SELECT {chosen} FROM cha.indicators_public "
        "WHERE client = ? ORDER BY chapter, type, number"
    )


def _view_columns(cfg, wr):
    """Column names on cha.indicators_public, lowercased. Empty if the listing fails."""
    try:
        listed = wr.athena.read_sql_query(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'cha' AND table_name = 'indicators_public'",
            database="cha",
            workgroup=cfg["athena_workgroup"],
            ctas_approach=False,
        )
    except Exception as exc:
        print(f"Could not list view columns ({exc}). Using the standard column list.")
        return set()
    return {str(name).strip().lower() for name in listed["column_name"].tolist()}


def read_athena(cfg):
    import awswrangler as wr
    import boto3

    boto3.setup_default_session(region_name=cfg["aws_region"])
    available = _view_columns(cfg, wr)
    columns = list(BASE_COLUMNS)
    if available:
        columns += [name for name in OPTIONAL_COLUMNS if name in available and name not in columns]
    return wr.athena.read_sql_query(
        _query(columns),
        database="cha",
        workgroup=cfg["athena_workgroup"],
        params=[cfg["client_id"]],
        paramstyle="qmark",
        ctas_approach=False,
    )


def _county_config():
    import yaml
    path = pipeline_config.CONFIG
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def chapter_plan_exists(client_id, plans_dir=None):
    """True when chapter-gen/plans/<client_id>.plan.json is on disk."""
    import site_plan
    directory = site_plan.PLANS_DIR if plans_dir is None else plans_dir
    return site_plan.plan_path(client_id, directory).exists()


def place_and_rate(rows, client_id=None, plans_dir=None):
    """Rate every estimate. Apply the CSV chapter map only when no plan exists.

    A plan at chapter-gen/plans/<client_id>.plan.json wins. Chapters stay as
    stored so apply_plan.py can place each row. Applying the lookup first
    would copy indicators into a second chapter the plan never named.
    """
    config = _county_config()
    if client_id is None:
        client_id = pipeline_config.load()["client_id"]
    if chapter_plan_exists(client_id, plans_dir):
        records = rows.to_dict("records")
        print(
            f"Chapter plan exists for client={client_id}. "
            "Leaving stored chapters for apply_plan.py. "
            "data/indicator-chapter-map.csv is not applied."
        )
    else:
        records = chapter_map.assign_rows(rows.to_dict("records"))
    for record in records:
        reliability.apply_to_row(record, config)
    return pd.DataFrame(records)


def tidy(rows):
    rows = rows.reset_index(drop=True)
    if "suppressed" not in rows.columns:
        rows["suppressed"] = False
    rows["suppressed"] = rows["suppressed"].fillna(False).astype(str).str.lower().isin(["true", "1"])
    rows["number"] = pd.to_numeric(rows["number"]).astype(int)
    # Years like "2023" come back as text; give the JSON a whole number like convert.py does.
    rows["year"] = rows["year"].map(lambda y: int(y) if isinstance(y, str) and y.isdigit() else y)
    return rows


def format_dataset_counts(pairs):
    """Turn (dataset, count) pairs into 'name=count, name=count', or 'none'."""
    items = []
    for name, count in pairs:
        text = str(name).strip()
        if not text or text.lower() in {"nan", "none"}:
            continue
        items.append((text, int(count)))
    if not items:
        return "none"
    return ", ".join(f"{name}={count}" for name, count in sorted(items))


def dataset_counts_from_frame(frame):
    """Counts by dataset column. Empty when the frame has no dataset column."""
    if frame is None or "dataset" not in getattr(frame, "columns", []):
        return []
    series = frame["dataset"].map(lambda value: "" if pd.isna(value) else str(value))
    counts = series[series.str.strip() != ""].value_counts()
    return [(name, int(count)) for name, count in counts.items()]


def no_rows_message(client_id, datasets_found):
    """The publish failure, including the datasets cha.indicators actually has."""
    found = datasets_found if str(datasets_found).strip() else "none"
    return (
        f"Athena returned no rows for client={client_id}. Nothing was built. "
        f"Datasets found: {found}. "
        "Check pipeline.client_id and that the data was loaded."
    )


def list_indicator_datasets(cfg, wr):
    """dataset=count on cha.indicators for this client. The public view is empty here."""
    frame = wr.athena.read_sql_query(
        "SELECT dataset, COUNT(*) AS n FROM cha.indicators "
        "WHERE client = ? GROUP BY dataset",
        database="cha",
        workgroup=cfg["athena_workgroup"],
        params=[cfg["client_id"]],
        paramstyle="qmark",
        ctas_approach=False,
    )
    pairs = [(record[0], record[1]) for record in frame.itertuples(index=False)]
    return format_dataset_counts(pairs)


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
    found = "none"
    if args.from_csv:
        source = pd.read_csv(args.from_csv)
        found = format_dataset_counts(dataset_counts_from_frame(source))
        rows = source
        if "client" in rows.columns:
            rows = rows[rows["client"] == cfg["client_id"]]
    else:
        rows = read_athena(cfg)
        if rows.empty:
            try:
                import awswrangler as wr
                found = list_indicator_datasets(cfg, wr)
            except Exception as exc:
                found = f"could not list cha.indicators datasets ({type(exc).__name__}: {exc})"

    if rows.empty:
        convert.fail(no_rows_message(cfg["client_id"], found))
    rows = tidy(rows)
    try:
        rows = place_and_rate(rows, cfg["client_id"])
    except (FileNotFoundError, ValueError) as exc:
        convert.fail(str(exc))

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

    written = convert.write_chapter_json(
        rows,
        out_dir,
        extra_cols=["suppressed", "subsection", "reliability", "reliability_reason", "source_url"],
    )
    print(f"\n✅  Done. Wrote {written} chapter file(s) to {out_dir}")


if __name__ == "__main__":
    main()
