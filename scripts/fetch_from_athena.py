#!/usr/bin/env python3
"""
fetch_from_athena.py — build data/json/ from Athena instead of the Excel file.

    python scripts/fetch_from_athena.py                              # in GitHub Actions
    python scripts/fetch_from_athena.py --from-csv data/athena/preview.csv   # local test, no AWS

Reads the view cha.indicators_public, only for this site's client_id, runs
convert.py's checks and writes the same data/json/<chapter>.json files that
convert.py writes. The query does not add its own dataset filter. Which
datasets the view keeps is the allow-list in
pipeline/sql/02_create_indicators_public_view.sql. If that view returns no
rows, the same allow-list is read from the file and applied to cha.indicators.

When cha.chirs_statewide can be queried, its latest year can fill this
county's pages if cha.indicators_public is empty. Place files for every
county and region are written by scripts/place_payloads.py, which is a
separate publish step. If that step fails, these county pages still
publish and the home page stays the current county report. The build
stops only when neither source has rows, so an empty site is not published.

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
import geographies  # noqa: E402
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
    """Public view only. Dataset filtering stays in the view SQL, not here."""
    chosen = ", ".join(columns)
    return (
        f"SELECT {chosen} FROM cha.indicators_public "
        "WHERE client = ? ORDER BY chapter, type, number"
    )


def table_fallback_query(columns, datasets):
    """cha.indicators limited to the public view's dataset allow-list."""
    chosen = ", ".join(columns)
    marks = ", ".join("?" for _ in datasets)
    return (
        f"SELECT {chosen} FROM cha.indicators "
        f"WHERE client = ? AND dataset IN ({marks}) "
        "ORDER BY chapter, type, number"
    )


def _one_line(exc):
    return " ".join(f"{type(exc).__name__}: {exc}".split())


def _listed_columns(cfg, wr, table):
    """Column names on a cha table or view, lowercased. Empty if the listing fails."""
    if table not in {"indicators", "indicators_public"}:
        raise ValueError(f"Unexpected table {table}")
    try:
        listed = wr.athena.read_sql_query(
            "SELECT column_name FROM information_schema.columns "
            f"WHERE table_schema = 'cha' AND table_name = '{table}'",
            database="cha",
            workgroup=cfg["athena_workgroup"],
            ctas_approach=False,
        )
    except Exception as exc:
        print(f"Could not list {table} columns ({_one_line(exc)}). Using the standard column list.")
        return set()
    return {str(name).strip().lower() for name in listed["column_name"].tolist()}


def _view_columns(cfg, wr):
    """Column names on cha.indicators_public, lowercased. Empty if the listing fails."""
    return _listed_columns(cfg, wr, "indicators_public")


def _select_columns(available, *, allow_suppressed):
    columns = [name for name in BASE_COLUMNS if allow_suppressed or name != "suppressed"]
    if available:
        columns = [name for name in BASE_COLUMNS if name in available]
        columns += [name for name in OPTIONAL_COLUMNS if name in available and name not in columns]
    return columns


def _athena(cfg):
    import awswrangler as wr
    import boto3

    boto3.setup_default_session(region_name=cfg["aws_region"])
    return wr


def read_athena(cfg, wr=None):
    wr = _athena(cfg) if wr is None else wr
    columns = _select_columns(_view_columns(cfg, wr), allow_suppressed=True)
    return wr.athena.read_sql_query(
        _query(columns),
        database="cha",
        workgroup=cfg["athena_workgroup"],
        params=[cfg["client_id"]],
        paramstyle="qmark",
        ctas_approach=False,
    )


def read_table_fallback(cfg, wr):
    """Rows from cha.indicators for the datasets the public view file names.

    Used only when cha.indicators_public returns nothing. The names come from
    pipeline/sql/02_create_indicators_public_view.sql at build time.
    """
    datasets = geographies.published_datasets()
    if not datasets:
        print(
            "::warning::The public view SQL has no dataset allow-list. "
            "The cha.indicators fallback was skipped."
        )
        return pd.DataFrame(columns=BASE_COLUMNS)
    names = ", ".join(datasets)
    print(
        "cha.indicators_public returned no rows. Reading cha.indicators for the "
        f"datasets named in the public view: {names}."
    )
    available = _listed_columns(cfg, wr, "indicators")
    columns = _select_columns(available, allow_suppressed=False)
    if not columns:
        columns = [name for name in BASE_COLUMNS if name != "suppressed"]
    return wr.athena.read_sql_query(
        table_fallback_query(columns, datasets),
        database="cha",
        workgroup=cfg["athena_workgroup"],
        params=[cfg["client_id"], *datasets],
        paramstyle="qmark",
        ctas_approach=False,
    )


def read_published(cfg):
    """County rows from the public view, then the view's allow-list on the table."""
    wr = _athena(cfg)
    try:
        rows = read_athena(cfg, wr)
    except Exception as exc:
        print(
            "::warning::Could not read cha.indicators_public "
            f"({_one_line(exc)}). Trying cha.indicators with the dataset "
            "allow-list from pipeline/sql/02_create_indicators_public_view.sql."
        )
        rows = pd.DataFrame()
    if rows is not None and not rows.empty:
        return rows
    try:
        return read_table_fallback(cfg, wr)
    except Exception as exc:
        print(f"::warning::Could not read cha.indicators ({_one_line(exc)}).")
        return pd.DataFrame()


def read_statewide(cfg, wr=None):
    """Latest year per indicator per geography. Raises if the view is missing."""
    wr = _athena(cfg) if wr is None else wr
    return wr.athena.read_sql_query(
        geographies.STATEWIDE_LATEST_SQL,
        database="cha",
        workgroup=cfg["athena_workgroup"],
        ctas_approach=False,
    )


def _county_config():
    import yaml
    path = pipeline_config.CONFIG
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def default_geography(config=None):
    """The menu starts on county.name. This site's value is Orange County."""
    config = _county_config() if config is None else config
    county = config.get("county") or {}
    name = " ".join(str(county.get("name") or "").split())
    return name or "Orange County"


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


def _statewide_records(frame):
    if frame is None or getattr(frame, "empty", True):
        return None
    if hasattr(frame, "to_dict"):
        return frame.to_dict("records")
    return list(frame)


def write_geography_menu(statewide, default):
    """Write the browser file, or remove a stale one when statewide data is absent."""
    records = _statewide_records(statewide)
    if not records:
        geographies.clear_payload()
        return None
    payload = geographies.build_payload(records, default)
    path = geographies.write_payload(payload)
    print(
        f"Geography menu: {len(payload['places'])} places, "
        f"{len(payload['indicators'])} indicators, {path.stat().st_size} bytes. "
        f"Default is {payload['default_geography']}."
    )
    if payload.get("omitted_other"):
        print(
            f"Left {payload['omitted_other']} other geographies out of the menu "
            "so the browser file stays small."
        )
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from-csv", default=None, help="Read rows from this CSV instead of Athena (for testing)")
    parser.add_argument(
        "--statewide-csv",
        default=None,
        help="Read statewide rows from this CSV instead of cha.chirs_statewide (for testing)",
    )
    parser.add_argument("--out-dir", default=str(convert.OUT_DIR))
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    clear_chapter_json(out_dir)
    geographies.clear_payload()

    cfg = pipeline_config.load()
    default = default_geography()
    found = "none"
    if args.from_csv:
        source = pd.read_csv(args.from_csv)
        found = format_dataset_counts(dataset_counts_from_frame(source))
        rows = source
        if "client" in rows.columns:
            rows = rows[rows["client"] == cfg["client_id"]]
    else:
        rows = read_published(cfg)
        if rows.empty:
            try:
                import awswrangler as wr
                found = list_indicator_datasets(cfg, wr)
            except Exception as exc:
                found = f"could not list cha.indicators datasets ({_one_line(exc)})"

    if args.statewide_csv:
        statewide = pd.read_csv(args.statewide_csv)
    elif args.from_csv:
        statewide = None
    else:
        try:
            statewide = read_statewide(cfg)
        except Exception as exc:
            print(
                "::warning::Statewide CHIRS view is not available "
                f"({_one_line(exc)}). The site will keep the published county rows."
            )
            statewide = None

    geographies.clear_payload()
    chosen, how = geographies.choose_published(rows, _statewide_records(statewide), default)
    if how == "empty":
        convert.fail(
            no_rows_message(cfg["client_id"], found)
            + f" cha.chirs_statewide had no rows for {default}."
        )
    if how == "statewide":
        print(
            f"Public rows were empty. Publishing {default} from cha.chirs_statewide "
            "so the site is not empty."
        )
        rows = pd.DataFrame(chosen)
    else:
        rows = chosen if isinstance(chosen, pd.DataFrame) else pd.DataFrame(chosen)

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
        extra_cols=["suppressed", "subchapter", "subsection", "reliability", "reliability_reason", "source_url"],
    )
    print(f"\n✅  Done. Wrote {written} chapter file(s) to {out_dir}")


if __name__ == "__main__":
    main()
