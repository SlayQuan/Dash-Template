"""
acs_loader - pulls American Community Survey (ACS) 5-year numbers from the Census
API into cha.indicators for one client, as dataset=acs.

Each census variable becomes one row in the template's shape: the county's value,
with the state's value as the comparison. That's the same shape render_helpers.py
draws, so a chapter shows it with table(data, number=...) or figure(data, number=...).

Runtime: Python 3.12. Layer: AWS SDK for pandas (awswrangler).
Trigger: an EventBridge schedule. Once a month is plenty; ACS 5-year data comes
out once a year, in December. Make one schedule per client (each passes its own
settings in the schedule's input, see PIPELINE.md), or one Lambda per client.

Settings: from the schedule's input JSON first, then environment variables:
  BUCKET          your bucket name                      (environment only)
  client_id       e.g. example-client                   (CHA_CLIENT)
  county_fips     3 digits, e.g. 071                    (COUNTY_FIPS)
  state_fips      2 digits, e.g. 36                     (STATE_FIPS)
  acs_year        last year of the 5-year span, e.g. 2023 (ACS_YEAR)
  tables          which variables, and where each shows (ACS_TABLES, JSON).
                  Default: DEFAULT_TABLES below.
  CENSUS_API_KEY  optional (environment only). Census data queries currently
                  answer without a key with a Missing Key page. The GitHub
                  workflow "Load public sources" is the full ACS load (margins
                  of error, standard errors, and the demographic set). This
                  Lambda writes dataset=acs and would replace that file with
                  these two variables if its schedule is still enabled. Turn
                  that schedule off once the workflow is in use.
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import pandas as pd

BUCKET = os.environ.get("BUCKET", "YOUR-BUCKET-NAME")  # PLACEHOLDER: set in the Lambda's settings
API_KEY = os.environ.get("CENSUS_API_KEY", "")

# variable -> where it shows on the site. Numbers from 101 up so they don't clash with
# tables and figures numbered by hand in the Excel template.
DEFAULT_TABLES = {
    "B01003_001E": {"indicator_name": "Total population", "chapter": "05-demographics",
                    "type": "table", "number": 101, "unit": "people"},
    "B19013_001E": {"indicator_name": "Median household income", "chapter": "07-sdoh",
                    "type": "table", "number": 101, "unit": "dollars"},
}

COLUMNS = ["indicator_name", "chapter", "type", "number", "source", "year", "geography", "value",
           "comparison_value", "comparison_label", "unit", "notes", "caption", "alt_text",
           "numerator", "standard_error", "ci_lower", "ci_upper", "source_url", "loaded_at"]
ATHENA_TYPES = {c: "string" for c in COLUMNS}
ATHENA_TYPES.update({"number": "int", "value": "double", "comparison_value": "double",
                     "numerator": "double", "standard_error": "double", "ci_lower": "double",
                     "ci_upper": "double", "loaded_at": "timestamp"})


def setting(event: dict, key: str, env: str, default=None):
    value = (event or {}).get(key) or os.environ.get(env) or default
    if value is None:
        raise ValueError(f"Missing setting {key} (schedule input) or {env} (environment)")
    return value


def fetch(year: int, variables: list[str], geo_for: str, geo_in: str | None) -> dict[str, str]:
    params = {"get": ",".join(["NAME", *variables]), "for": geo_for}
    if geo_in:
        params["in"] = geo_in
    if API_KEY:
        params["key"] = API_KEY
    url = f"https://api.census.gov/data/{year}/acs/acs5?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=30) as resp:
        header, row = json.loads(resp.read())[:2]
    return dict(zip(header, row))


def number(raw) -> float | None:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None   # the Census API uses negative codes for "no estimate"


def build_rows(client: str, year: int, tables: dict, county: dict, state: dict) -> pd.DataFrame:
    period = f"{year - 4}-{year}"
    county_name = county["NAME"].split(",")[0].strip()
    state_name = state["NAME"].strip()
    now = pd.Timestamp(datetime.now(timezone.utc)).tz_localize(None)
    rows = []
    for var, spec in tables.items():
        name = spec["indicator_name"]
        if number(county.get(var)) is None:
            # No estimate for the county: skip it, so the site keeps any earlier number.
            print(json.dumps({"skipped": var, "reason": "no county estimate"}))
            continue
        rows.append({
            "indicator_name": name,
            "chapter": spec["chapter"],
            "type": spec.get("type", "table"),
            "number": int(spec["number"]),
            "source": f"U.S. Census Bureau, American Community Survey {period} 5-year estimates, table {var.split('_')[0]}",
            "year": period,
            "geography": county_name,
            "value": number(county.get(var)),
            "comparison_value": number(state.get(var)),
            "comparison_label": state_name,
            "unit": spec.get("unit"),
            "notes": None,
            "caption": spec.get("caption") or f"{name}, {county_name} vs. {state_name}, {period}.",
            "alt_text": spec.get("alt_text") or f"{name} for {county_name} compared with {state_name}.",
            "numerator": None,
            "standard_error": None,
            "ci_lower": None,
            "ci_upper": None,
            "source_url": None,
            "loaded_at": now,
        })
    df = pd.DataFrame(rows, columns=COLUMNS)
    df["number"] = df["number"].astype("Int32")
    for col in ("value", "comparison_value", "numerator", "standard_error", "ci_lower", "ci_upper"):
        df[col] = df[col].astype("float64")
    df["client"] = client
    df["dataset"] = "acs"
    return df


def lambda_handler(event, context):
    client = setting(event, "client_id", "CHA_CLIENT")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,39}", client):
        raise ValueError("client_id must be lowercase letters, numbers and dashes")
    county_fips = setting(event, "county_fips", "COUNTY_FIPS")
    state_fips = setting(event, "state_fips", "STATE_FIPS")
    year = int(setting(event, "acs_year", "ACS_YEAR", "2023"))
    tables = (event or {}).get("tables") or json.loads(os.environ.get("ACS_TABLES") or "null") or DEFAULT_TABLES

    variables = list(tables)
    county = fetch(year, variables, f"county:{county_fips}", f"state:{state_fips}")
    state = fetch(year, variables, f"state:{state_fips}", None)
    df = build_rows(client, year, tables, county, state)

    import awswrangler as wr

    wr.s3.to_parquet(
        df=df,
        path=f"s3://{BUCKET}/curated/indicators/",
        dataset=True,
        partition_cols=["client", "dataset"],
        mode="overwrite_partitions",
        database="cha",
        table="indicators",
        dtype=ATHENA_TYPES,
    )
    print(json.dumps({"loaded_rows": len(df), "client": client, "year": year}))
    return {"loaded_rows": len(df)}
