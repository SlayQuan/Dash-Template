"""CDC PLACES county estimates, with a New York (or other state) comparison from BRFSS.

PLACES is model-based and publishes a 95% confidence interval. It does not
publish a numerator. The state comparison is the BRFSS direct estimate for the
same year when the question lines up. Dataset id is discovered from data.cdc.gov
so a newer county release is picked up without editing this file.
"""

from __future__ import annotations

import json
import re
import urllib.parse

from pipeline.loaders.http_get import get_bytes
from pipeline.loaders.schema import indicator, number_or_none

COUNTY_SEARCH = "PLACES: Local Data for Better Health, County Data"
FALLBACK_DATASET = "swc5-untb"
BRFSS_AGE_ADJUSTED = "d2rk-yvas"
SOURCE_NAME = "CDC PLACES"
PLACES_HOME = "https://www.cdc.gov/places/"

# question substring, response prefix. Age-adjusted BRFSS, overall.
STATE_MATCH = {
    "ACCESS2": ("18-64 who have any kind of health care coverage", "Do not have"),
    "ARTHRITIS": ("told they have arthritis", "Yes"),
    "BINGE": ("Binge drinkers", "Yes"),
    "BPHIGH": ("high blood pressure", "Yes"),
    "CASTHMA": ("currently have asthma", "Yes"),
    "CHD": ("angina or coronary heart disease", "Yes"),
    "CHECKUP": ("routine checkup", "Within the past year"),
    "CHOLSCREEN": ("cholesterol checked within the last five years", "Checked in past 5 years"),
    "COGNITION": ("concentrating, remembering", "Yes"),
    "COPD": ("COPD", "Yes"),
    "CSMOKING": ("current smokers", "Yes"),
    "DENTAL": ("dentist or dental clinic", "Yes"),
    "DEPRESSION": ("form of depression", "Yes"),
    "DIABETES": ("you have diabetes", "Yes"),
    "GHLTH": ("Health Status", "Fair or Poor"),
    "HEARING": ("being deaf", "Yes"),
    "HIGHCHOL": ("told it was high", "Yes"),
    "INDEPLIVE": ("errands alone", "Yes"),
    "KIDNEY": ("kidney disease", "Yes"),
    "LPA": ("physical activities", "No"),
    "MAMMOUSE": ("Women aged 50-74 who have had a mammogram", "Received"),
    "MHLTH": ("mental health status not good", "14+"),
    "MOBILITY": ("walking or climbing stairs", "Yes"),
    "OBESITY": ("Body Mass Index", "Obese"),
    "PHLTH": ("physical health status not good", "14+"),
    "SELFCARE": ("dressing or bathing", "Yes"),
    "STROKE": ("had a stroke", "Yes"),
    "TEETHLOST": ("all their natural teeth extracted", "Yes"),
    "VISION": ("serious difficulty seeing", "Yes"),
}

CHAPTERS = {
    "Health Outcomes": ("08-leading-health-issues", "Health outcomes", "", "higher_is_worse"),
    "Health Risk Behaviors": ("09-health-behaviors", "Health risk behaviors", "", "higher_is_worse"),
    "Prevention": ("09-health-behaviors", "Prevention", "", "higher_is_better"),
    "Disability": ("05-demographics", "Disability", "alt: 07-sdoh", "context_no_judgement"),
    "Health-Related Social Needs": ("07-sdoh", "Health-related social needs", "", "higher_is_worse"),
    "Health Status": ("08-leading-health-issues", "Health status", "", "higher_is_worse"),
}

NOTES = (
    "Model-based estimate from CDC PLACES. The 95% confidence interval is the one "
    "PLACES publishes. This is not a count of people surveyed in the county. "
    "When a state figure is shown, it is the BRFSS direct estimate for that same year."
)


def _soda(dataset: str, params: dict) -> list:
    query = urllib.parse.urlencode(params, safe=",():'")
    url = f"https://data.cdc.gov/resource/{dataset}.json?{query}"
    payload = json.loads(get_bytes(url, timeout=120))
    if isinstance(payload, dict) and payload.get("error"):
        raise RuntimeError(payload.get("message") or "CDC PLACES query failed")
    return payload


def _dataset_id(value: str) -> str:
    if re.fullmatch(r"[a-z0-9]{4}-[a-z0-9]{4}", value or ""):
        return value
    return FALLBACK_DATASET


def latest_county_dataset() -> str:
    """Newest PLACES county release on data.cdc.gov. Falls back to the 2025 id."""
    url = (
        "https://api.us.socrata.com/api/catalog/v1?domains=data.cdc.gov"
        "&only=datasets&limit=20&q=" + urllib.parse.quote("PLACES County Data")
    )
    try:
        catalog = json.loads(get_bytes(url, timeout=60))
    except Exception:
        return FALLBACK_DATASET
    best = None
    for item in catalog.get("results") or []:
        resource = item.get("resource") or {}
        name = resource.get("name") or ""
        if "County Data" not in name or "GIS" in name or "PLACES" not in name:
            continue
        year = 0
        for token in name.replace(",", " ").split():
            if token.isdigit() and len(token) == 4:
                year = max(year, int(token))
        if best is None or year > best[0]:
            best = (year, _dataset_id(resource.get("id") or ""))
    return best[1] if best else FALLBACK_DATASET


def fetch_county(fips: str, dataset: str | None = None) -> tuple[str, list]:
    dataset = dataset or latest_county_dataset()
    rows = _soda(dataset, {
        "$where": f"locationid='{fips}'",
        "$limit": "500",
    })
    return dataset, rows


def fetch_state(state_abbr: str, years: set[str]) -> list:
    if not years:
        return []
    year_list = ",".join(f"'{year}'" for year in sorted(years))
    return _soda(BRFSS_AGE_ADJUSTED, {
        "$select": "year,question,response,data_value,confidence_limit_low,confidence_limit_high",
        "$where": f"locationabbr='{state_abbr}' AND break_out='Overall' AND year in ({year_list})",
        "$limit": "5000",
    })


def _prefer_age_adjusted(rows: list) -> list:
    by_measure = {}
    for row in rows:
        measure = row.get("measureid") or ""
        if not measure:
            continue
        current = by_measure.get(measure)
        kind = (row.get("datavaluetypeid") or "").lower()
        if current is None or kind == "ageadjprv":
            by_measure[measure] = row
    chosen = []
    for row in by_measure.values():
        if number_or_none(row.get("data_value")) is None:
            continue
        chosen.append(row)
    return chosen


def _state_value(measure_id: str, year: str, state_rows: list):
    match = STATE_MATCH.get(measure_id)
    if not match:
        return None
    question_bit, response_bit = match
    question_bit = question_bit.casefold()
    response_bit = response_bit.casefold()
    for row in state_rows:
        if str(row.get("year") or "") != str(year):
            continue
        question = str(row.get("question") or "").casefold()
        response = str(row.get("response") or "").casefold()
        if question_bit in question and response.startswith(response_bit):
            return number_or_none(row.get("data_value"))
    return None


def build_indicators(county_rows: list, state_rows: list, place, source_url: str) -> list:
    indicators = []
    unmatched = []
    for row in _prefer_age_adjusted(county_rows):
        category = row.get("category") or ""
        chapter, subsection, also, polarity = CHAPTERS.get(
            category, ("08-leading-health-issues", category or "Health outcomes", "", "")
        )
        value = number_or_none(row.get("data_value"))
        low = number_or_none(row.get("low_confidence_limit"))
        high = number_or_none(row.get("high_confidence_limit"))
        year = str(row.get("year") or "")
        name = (row.get("measure") or row.get("short_question_text") or row.get("measureid") or "").strip()
        if not name or value is None:
            continue
        measure_id = row.get("measureid") or ""
        comparison = _state_value(measure_id, year, state_rows)
        if comparison is None:
            unmatched.append(measure_id or name)
        why = f"CDC PLACES category {category or 'health'}. Confirm the chapter against the assessment text."
        indicators.append(indicator(
            name=name,
            chapter=chapter,
            source=SOURCE_NAME,
            source_url=source_url,
            year=year,
            geography=place.county_name,
            value=value,
            comparison_value=comparison,
            comparison_label=place.comparison_label,
            unit="percent",
            notes=NOTES,
            numerator=None,
            ci_low=low,
            ci_high=high,
            subsection=subsection,
            also_cite_in=also,
            polarity=polarity,
            why=why,
            topic=category,
        ))
    return indicators, unmatched


def load(place) -> dict:
    dataset, county_rows = fetch_county(place.fips)
    kept = _prefer_age_adjusted(county_rows)
    years = {str(row.get("year")) for row in kept if row.get("year")}
    state_rows = fetch_state(place.state_abbr, years)
    source_url = f"https://data.cdc.gov/d/{dataset}"
    indicators, unmatched = build_indicators(county_rows, state_rows, place, source_url)
    compared = sum(1 for item in indicators if item["comparison_value"] is not None)
    missing = ", ".join(unmatched) if unmatched else "none"
    return {
        "source": "cdc-places",
        "dataset": dataset,
        "source_url": source_url,
        "indicators": indicators,
        "county_rows": len(county_rows),
        "state_rows": len(state_rows),
        "indicators_n": len(indicators),
        "with_state_comparison": compared,
        "detail": (
            f"CDC PLACES dataset {dataset}: {len(county_rows)} county rows for FIPS {place.fips}, "
            f"{len(state_rows)} {place.state_abbr} BRFSS rows, {len(indicators)} indicators "
            f"({compared} with a state comparison). No state comparison for: {missing}."
        ),
    }
