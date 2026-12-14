"""County and state identifiers from county-config.yml.

The AWS region is pipeline.aws_region, or AWS_REGION when that environment
variable is set (GitHub Actions sets it from the repository variable).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import pipeline_config  # noqa: E402

# State and state-equivalent FIPS codes. Used to turn a county FIPS into the
# abbreviation the public APIs expect. Not a county's data.
STATE_ABBR = {
    "01": "AL", "02": "AK", "04": "AZ", "05": "AR", "06": "CA", "08": "CO",
    "09": "CT", "10": "DE", "11": "DC", "12": "FL", "13": "GA", "15": "HI",
    "16": "ID", "17": "IL", "18": "IN", "19": "IA", "20": "KS", "21": "KY",
    "22": "LA", "23": "ME", "24": "MD", "25": "MA", "26": "MI", "27": "MN",
    "28": "MS", "29": "MO", "30": "MT", "31": "NE", "32": "NV", "33": "NH",
    "34": "NJ", "35": "NM", "36": "NY", "37": "NC", "38": "ND", "39": "OH",
    "40": "OK", "41": "OR", "42": "PA", "44": "RI", "45": "SC", "46": "SD",
    "47": "TN", "48": "TX", "49": "UT", "50": "VT", "51": "VA", "53": "WA",
    "54": "WV", "55": "WI", "56": "WY", "72": "PR",
}


@dataclass(frozen=True)
class Place:
    client_id: str
    county_name: str
    state_name: str
    comparison_label: str
    state_fips: str
    county_fips: str
    fips: str
    state_abbr: str
    bucket: str
    region: str
    workgroup: str


def _digits(value: str, width: int, label: str) -> str:
    text = str(value or "").strip()
    if not text.isdigit() or len(text) != width:
        sys.exit(f"county-config.yml {label} must be {width} digits, got {value!r}.")
    return text


def load_place(path=None) -> Place:
    config_path = path or pipeline_config.CONFIG
    data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    county = data.get("county") or {}
    pipeline = pipeline_config.load(config_path)
    fips = str(county.get("fips") or "").strip()
    state_fips = str(county.get("state_fips") or "").strip()
    county_fips = str(county.get("county_fips") or "").strip()
    if fips:
        fips = _digits(fips, 5, "county.fips")
        derived_state, derived_county = fips[:2], fips[2:]
        if state_fips and _digits(state_fips, 2, "county.state_fips") != derived_state:
            sys.exit("county.state_fips does not match the first two digits of county.fips.")
        if county_fips and _digits(county_fips, 3, "county.county_fips") != derived_county:
            sys.exit("county.county_fips does not match the last three digits of county.fips.")
        state_fips, county_fips = derived_state, derived_county
    else:
        state_fips = _digits(state_fips, 2, "county.state_fips")
        county_fips = _digits(county_fips, 3, "county.county_fips")
        fips = state_fips + county_fips
    abbr = STATE_ABBR.get(state_fips)
    if not abbr:
        sys.exit(f"No state abbreviation for FIPS {state_fips}.")
    state_name = str(county.get("state") or "").strip()
    county_name = str(county.get("name") or "").strip()
    if not state_name or not county_name:
        sys.exit("county-config.yml needs county.name and county.state.")
    comparison = str(county.get("comparison_label") or "").strip() or state_name
    region = str(pipeline.get("aws_region") or "").strip()
    if not region:
        sys.exit("Set pipeline.aws_region in county-config.yml, or set the AWS_REGION environment variable.")
    return Place(
        client_id=pipeline["client_id"],
        county_name=county_name,
        state_name=state_name,
        comparison_label=comparison,
        state_fips=state_fips,
        county_fips=county_fips,
        fips=fips,
        state_abbr=abbr,
        bucket=str(pipeline.get("bucket") or ""),
        region=region,
        workgroup=pipeline["athena_workgroup"],
    )
