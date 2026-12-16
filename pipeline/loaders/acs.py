"""American Community Survey 5-year estimates from the Census API.

A key is optional. Census has begun answering data queries with a Missing Key
page; set CENSUS_API_KEY (GitHub secret of the same name) when that happens.
Margins of error are 90% intervals. Stored standard error is MOE / 1.645, and
the stored interval is the 95% interval around that standard error.

The newest 5-year vintage is the newest year whose variable metadata exists.
"""

from __future__ import annotations

import json
import os
import urllib.parse
from datetime import date

from pipeline.loaders.http_get import HttpError, get_bytes
from pipeline.loaders.schema import indicator, number_or_none, se_from_moe

SOURCE_NAME = "U.S. Census Bureau, American Community Survey 5-year estimates"
SOURCE_URL = "https://www.census.gov/programs-surveys/acs"
NOTES = (
    "American Community Survey 5-year estimates. The published margin of error "
    "is a 90% margin. Standard error is that margin divided by 1.645. "
    "The interval stored here is the 95% interval."
)

# Male and female age cells in B01001. Female codes are the male codes plus 24.
UNDER_18 = ("003", "004", "005", "006")
AGE_65 = ("020", "021", "022", "023", "024", "025")


class CensusKeyRequired(RuntimeError):
    pass


def _endpoint(year: int, subject: bool) -> str:
    suffix = "/subject" if subject else ""
    return f"https://api.census.gov/data/{year}/acs/acs5{suffix}"


def latest_year(today: date | None = None) -> int:
    today = today or date.today()
    for year in range(today.year, today.year - 6, -1):
        url = f"https://api.census.gov/data/{year}/acs/acs5/variables/B01003_001E.json"
        try:
            body = get_bytes(url, timeout=40, attempts=2)
        except HttpError as exc:
            if exc.status == 404:
                continue
            raise
        if body.lstrip().startswith(b"{"):
            return year
    raise RuntimeError("Could not find an ACS 5-year vintage on the Census API.")


def _parse_census(raw):
    number = number_or_none(raw)
    if number is None:
        return None
    # Census uses large negative codes for "no estimate".
    if number < 0:
        return None
    return number


def _is_missing_key(body: bytes) -> bool:
    head = body.lstrip()[:400].lower()
    return head.startswith(b"<") or b"missing key" in head or b"invalid key" in head


def fetch_variables(year: int, variables: list[str], geo_for: str, geo_in: str | None, subject: bool) -> dict:
    """One geography, estimate and margin columns. Returns {variable: number}."""
    key = os.environ.get("CENSUS_API_KEY", "").strip()
    # The API allows about 50 variables per call.
    merged = {}
    for start in range(0, len(variables), 45):
        batch = variables[start:start + 45]
        params = {"get": ",".join(["NAME", *batch]), "for": geo_for}
        if geo_in:
            params["in"] = geo_in
        if key:
            params["key"] = key
        url = _endpoint(year, subject) + "?" + urllib.parse.urlencode(params)
        try:
            body = get_bytes(url, timeout=60)
        except HttpError as exc:
            if _is_missing_key(exc.body.encode("utf-8")):
                raise CensusKeyRequired(_key_message()) from exc
            raise
        if _is_missing_key(body):
            raise CensusKeyRequired(_key_message())
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Census API did not return JSON.") from exc
        if not isinstance(payload, list) or len(payload) < 2:
            raise RuntimeError("Census API did not return a data row.")
        header, row = payload[0], payload[1]
        for name, raw in zip(header, row):
            if name in {"NAME", "state", "county"}:
                merged[name] = raw
            else:
                merged[name] = _parse_census(raw)
    return merged


def _key_message() -> str:
    return (
        "The Census API asked for a key. "
        "Add a repository secret named CENSUS_API_KEY "
        "(a free key from https://api.census.gov/data/key_signup.html) to load ACS. "
        "The other sources still load."
    )


def _pair(data: dict, code: str):
    return data.get(code + "E"), data.get(code + "M")


def _sum(data: dict, codes: list[str]):
    total = 0.0
    moe_sq = 0.0
    for code in codes:
        estimate, moe = _pair(data, code)
        if estimate is None or moe is None:
            return None, None
        total += estimate
        moe_sq += moe ** 2
    return total, moe_sq ** 0.5


def _moe_ratio(count, moe_count, total, moe_total):
    """MOE of a proportion, Census approximation. Returns the MOE of the proportion, not the percent."""
    if None in (count, moe_count, total, moe_total) or total == 0:
        return None
    proportion = count / total
    inside = moe_count ** 2 - (proportion ** 2) * (moe_total ** 2)
    if inside < 0:
        inside = moe_count ** 2 + (proportion ** 2) * (moe_total ** 2)
    return (inside ** 0.5) / abs(total)


def _age_codes(prefixes: tuple[str, ...]) -> list[str]:
    codes = []
    for prefix in prefixes:
        codes.append("B01001_" + prefix)
        female = int(prefix) + 24
        codes.append(f"B01001_{female:03d}")
    return codes


def detailed_variables() -> list[str]:
    codes = ["B01003_001", "B01002_001", "B19013_001", "B01001_001", "B01001_002", "B01001_026"]
    codes.extend(_age_codes(UNDER_18))
    codes.extend(_age_codes(AGE_65))
    for suffix in ("001", "003", "004", "005", "006", "007", "008", "009", "012"):
        codes.append(f"B03002_{suffix}")
    variables = []
    for code in codes:
        variables.append(code + "E")
        variables.append(code + "M")
    return variables


def subject_variables() -> list[str]:
    codes = [
        "S1701_C01_001", "S1701_C02_001", "S1701_C03_001",
        "S1701_C01_002", "S1701_C02_002", "S1701_C03_002",
        "S1810_C01_001", "S1810_C02_001", "S1810_C03_001",
        "S2701_C01_001", "S2701_C04_001", "S2701_C05_001",
        "S2701_C01_011", "S2701_C02_011", "S2701_C03_011",
        "S2701_C01_012", "S2701_C02_012", "S2701_C03_012",
        "S1501_C01_006", "S1501_C01_007", "S1501_C01_008",
        "S1501_C01_015", "S1501_C02_015",
        "S1601_C01_001", "S1601_C01_003", "S1601_C05_001",
    ]
    variables = []
    for code in codes:
        variables.append(code + "E")
        variables.append(code + "M")
    return variables


def _add(rows, **kwargs):
    if kwargs.get("value") is None:
        return
    rows.append(indicator(**kwargs))


def _published_percent(county, state, code, numerator_code):
    """A percent Census already publishes, plus the count as the numerator."""
    estimate, moe = _pair(county, code)
    if estimate is None or moe is None:
        return None
    state_estimate, _state_moe = _pair(state, code)
    numerator, _num_moe = _pair(county, numerator_code) if numerator_code else (None, None)
    return estimate, state_estimate, numerator, se_from_moe(moe)


def _derived_percent(county, state, count_codes, total_code):
    count, moe_count = _sum(county, count_codes) if isinstance(count_codes, list) else _pair(county, count_codes)
    total, moe_total = _pair(county, total_code)
    moe_prop = _moe_ratio(count, moe_count, total, moe_total)
    if count is None or total in (None, 0) or moe_prop is None:
        return None
    state_count, _ = _sum(state, count_codes) if isinstance(count_codes, list) else _pair(state, count_codes)
    state_total, _ = _pair(state, total_code)
    state_value = None
    if state_count is not None and state_total not in (None, 0):
        state_value = 100.0 * state_count / state_total
    percent = 100.0 * count / total
    return percent, state_value, count, se_from_moe(100.0 * moe_prop)


def build_indicators(county: dict, state: dict, year: int, place) -> list:
    period = f"{year - 4}-{year}"
    common = {
        "source": SOURCE_NAME,
        "source_url": SOURCE_URL,
        "year": period,
        "geography": place.county_name,
        "comparison_label": place.comparison_label,
        "notes": NOTES,
    }
    rows = []

    def percent_row(name, chapter, subsection, polarity, why, pack, unit="percent"):
        if pack is None:
            return
        value, comparison, numerator, se = pack
        _add(
            rows,
            name=name,
            chapter=chapter,
            unit=unit,
            value=value,
            comparison_value=comparison,
            numerator=numerator,
            se=se,
            subsection=subsection,
            polarity=polarity,
            why=why,
            topic="American Community Survey",
            **common,
        )

    def level_row(name, chapter, subsection, polarity, why, code, unit):
        estimate, moe = _pair(county, code)
        if estimate is None or moe is None:
            return
        state_estimate, _ = _pair(state, code)
        _add(
            rows,
            name=name,
            chapter=chapter,
            unit=unit,
            value=estimate,
            comparison_value=state_estimate,
            numerator=estimate if unit == "people" else None,
            se=se_from_moe(moe),
            subsection=subsection,
            polarity=polarity,
            why=why,
            topic="American Community Survey",
            **common,
        )

    level_row(
        "Total population, American Community Survey 5-year",
        "05-demographics", "Population, age, growth", "context_no_judgement",
        "Population size is part of the demographic profile.",
        "B01003_001", "people",
    )
    level_row(
        "Median age, American Community Survey 5-year",
        "05-demographics", "Population, age, growth", "context_no_judgement",
        "Age structure is part of the demographic profile.",
        "B01002_001", "years",
    )
    percent_row(
        "Percentage of the population that is female, American Community Survey 5-year",
        "05-demographics", "Sex", "context_no_judgement",
        "Sex is part of the demographic profile.",
        _derived_percent(county, state, "B01001_026", "B01001_001"),
    )
    percent_row(
        "Percentage of the population that is male, American Community Survey 5-year",
        "05-demographics", "Sex", "context_no_judgement",
        "Sex is part of the demographic profile.",
        _derived_percent(county, state, "B01001_002", "B01001_001"),
    )
    percent_row(
        "Percentage of the population under 18 years, American Community Survey 5-year",
        "05-demographics", "Population, age, growth", "context_no_judgement",
        "Age structure is part of the demographic profile.",
        _derived_percent(county, state, _age_codes(UNDER_18), "B01001_001"),
    )
    percent_row(
        "Percentage of the population aged 65 years and older, American Community Survey 5-year",
        "05-demographics", "Population, age, growth", "context_no_judgement",
        "Age structure is part of the demographic profile.",
        _derived_percent(county, state, _age_codes(AGE_65), "B01001_001"),
    )
    # 18 to 64 is the remainder. MOE of a difference of sums.
    adult = _adults_18_to_64(county, state)
    percent_row(
        "Percentage of the population aged 18 to 64 years, American Community Survey 5-year",
        "05-demographics", "Population, age, growth", "context_no_judgement",
        "Age structure is part of the demographic profile.",
        adult,
    )

    race_rows = [
        ("B03002_012", "Hispanic or Latino"),
        ("B03002_003", "White alone, not Hispanic or Latino"),
        ("B03002_004", "Black or African American alone, not Hispanic or Latino"),
        ("B03002_005", "American Indian or Alaska Native alone, not Hispanic or Latino"),
        ("B03002_006", "Asian alone, not Hispanic or Latino"),
        ("B03002_007", "Native Hawaiian or Other Pacific Islander alone, not Hispanic or Latino"),
        ("B03002_008", "Some other race alone, not Hispanic or Latino"),
        ("B03002_009", "Two or more races, not Hispanic or Latino"),
    ]
    for code, label in race_rows:
        percent_row(
            f"Percentage of the population that is {label}, American Community Survey 5-year",
            "05-demographics", "Race and ethnicity", "context_no_judgement",
            "Race and ethnicity are part of the demographic profile.",
            _derived_percent(county, state, code, "B03002_001"),
        )

    percent_row(
        "Percentage of the population in poverty, American Community Survey 5-year",
        "07-sdoh", "Economic Stability", "higher_is_worse",
        "Poverty is an economic-stability measure.",
        _published_percent(county, state, "S1701_C03_001", "S1701_C02_001"),
    )
    percent_row(
        "Percentage of children under 18 years in poverty, American Community Survey 5-year",
        "07-sdoh", "Economic Stability", "higher_is_worse",
        "Child poverty is an economic-stability measure.",
        _published_percent(county, state, "S1701_C03_002", "S1701_C02_002"),
    )
    level_row(
        "Median household income in the past 12 months, American Community Survey 5-year",
        "07-sdoh", "Economic Stability", "higher_is_better",
        "Income is an economic-stability measure.",
        "B19013_001", "dollars",
    )
    percent_row(
        "Percentage of people under 19 years with health insurance, American Community Survey 5-year",
        "07-sdoh", "Health Care Access and Quality", "higher_is_better",
        "Health insurance is an access measure. The Census age band is under 19 years.",
        _published_percent(county, state, "S2701_C03_011", "S2701_C02_011"),
    )
    percent_row(
        "Percentage of adults aged 19 to 64 years with health insurance, American Community Survey 5-year",
        "07-sdoh", "Health Care Access and Quality", "higher_is_better",
        "Health insurance is an access measure. The Census age band is 19 to 64 years.",
        _published_percent(county, state, "S2701_C03_012", "S2701_C02_012"),
    )
    percent_row(
        "Percentage of the civilian population without health insurance, American Community Survey 5-year",
        "07-sdoh", "Health Care Access and Quality", "higher_is_worse",
        "Health insurance is an access measure.",
        _published_percent(county, state, "S2701_C05_001", "S2701_C04_001"),
    )
    percent_row(
        "Percentage of the civilian population with a disability, American Community Survey 5-year",
        "05-demographics", "Disability", "context_no_judgement",
        "Disability is part of the demographic profile.",
        _published_percent(county, state, "S1810_C03_001", "S1810_C02_001"),
    )
    # The disability row should also point reviewers at social determinants, matching the existing map.
    if rows and rows[-1]["indicator_name"].startswith("Percentage of the civilian population with a disability"):
        rows[-1]["also_cite_in"] = "alt: 07-sdoh"

    percent_row(
        "Percentage of people aged 25 years and older with less than a high school diploma, American Community Survey 5-year",
        "07-sdoh", "Education Access and Quality", "higher_is_worse",
        "Education is part of the social-determinants profile. Less than high school is less than 9th grade plus 9th to 12th grade with no diploma.",
        _less_than_high_school(county, state),
    )
    percent_row(
        "Percentage of people aged 25 years and older with a bachelor's degree or higher, American Community Survey 5-year",
        "07-sdoh", "Education Access and Quality", "higher_is_better",
        "Education is part of the social-determinants profile.",
        _published_percent(county, state, "S1501_C02_015", "S1501_C01_015"),
    )
    percent_row(
        "Percentage of people aged 5 years and older who speak a language other than English at home, American Community Survey 5-year",
        "05-demographics", "Language", "context_no_judgement",
        "Language spoken at home is part of the demographic profile.",
        _derived_percent(county, state, "S1601_C01_003", "S1601_C01_001"),
    )
    percent_row(
        "Percentage of people aged 5 years and older who speak English less than very well, American Community Survey 5-year",
        "05-demographics", "Language", "context_no_judgement",
        "English proficiency is part of the demographic profile.",
        _published_percent(county, state, "S1601_C05_001", None),
    )
    return rows


def _adults_18_to_64(county, state):
    total, moe_total = _pair(county, "B01001_001")
    under, moe_under = _sum(county, _age_codes(UNDER_18))
    older, moe_older = _sum(county, _age_codes(AGE_65))
    if None in (total, moe_total, under, moe_under, older, moe_older) or total == 0:
        return None
    count = total - under - older
    if count < 0:
        return None
    moe_count = (moe_total ** 2 + moe_under ** 2 + moe_older ** 2) ** 0.5
    moe_prop = _moe_ratio(count, moe_count, total, moe_total)
    if moe_prop is None:
        return None
    state_total, _ = _pair(state, "B01001_001")
    state_under, _ = _sum(state, _age_codes(UNDER_18))
    state_older, _ = _sum(state, _age_codes(AGE_65))
    state_value = None
    if None not in (state_total, state_under, state_older) and state_total not in (None, 0):
        state_value = 100.0 * (state_total - state_under - state_older) / state_total
    return 100.0 * count / total, state_value, count, se_from_moe(100.0 * moe_prop)


def _less_than_high_school(county, state):
    count, moe_count = _sum(county, ["S1501_C01_007", "S1501_C01_008"])
    total, moe_total = _pair(county, "S1501_C01_006")
    moe_prop = _moe_ratio(count, moe_count, total, moe_total)
    if count is None or total in (None, 0) or moe_prop is None:
        return None
    state_count, _ = _sum(state, ["S1501_C01_007", "S1501_C01_008"])
    state_total, _ = _pair(state, "S1501_C01_006")
    state_value = None
    if state_count is not None and state_total not in (None, 0):
        state_value = 100.0 * state_count / state_total
    return 100.0 * count / total, state_value, count, se_from_moe(100.0 * moe_prop)


def load(place, year: int | None = None) -> dict:
    year = year or latest_year()
    detailed = detailed_variables()
    subject = subject_variables()
    county_for = f"county:{place.county_fips}"
    state_in = f"state:{place.state_fips}"
    state_for = f"state:{place.state_fips}"
    county = fetch_variables(year, detailed, county_for, state_in, subject=False)
    state = fetch_variables(year, detailed, state_for, None, subject=False)
    county.update(fetch_variables(year, subject, county_for, state_in, subject=True))
    state.update(fetch_variables(year, subject, state_for, None, subject=True))
    indicators = build_indicators(county, state, year, place)
    compared = sum(1 for item in indicators if item["comparison_value"] is not None)
    return {
        "source": "acs",
        "year": year,
        "source_url": SOURCE_URL,
        "indicators": indicators,
        "county_rows": 1,
        "state_rows": 1,
        "indicators_n": len(indicators),
        "with_state_comparison": compared,
        "detail": (
            f"ACS {year - 4}-{year}: 1 county response for FIPS {place.fips}, "
            f"1 state response for FIPS {place.state_fips}, {len(indicators)} indicators "
            f"({compared} with a state comparison)."
        ),
    }
