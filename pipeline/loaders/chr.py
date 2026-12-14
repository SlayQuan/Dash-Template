"""County Health Rankings & Roadmaps national analytic file.

The latest CSV is the first "CHR CSV Analytic Data" link on the rankings
documentation page (not the trends file and not the supplemental file).
Proportions stored between 0 and 1 are scaled to percents. Provider rates
stored as providers per person are scaled to per 100,000. Numerators and
95% intervals are kept when the file has them.
"""

from __future__ import annotations

import csv
import io
import re
from urllib.parse import urljoin

from pipeline.loaders.http_get import get_bytes, get_text
from pipeline.loaders.schema import indicator, number_or_none

DOC_PAGE = "https://www.countyhealthrankings.org/health-data/methodology-and-sources/data-documentation"
SOURCE_NAME = "County Health Rankings & Roadmaps"
SOURCE_URL = DOC_PAGE
FALLBACK_URL = "https://www.countyhealthrankings.org/sites/default/files/media/document/analytic_data2025_v3.csv"

NOTES = (
    "County Health Rankings & Roadmaps national analytic file. "
    "The numerator and the 95% confidence interval are included when the file has them. "
    "The release year is the file's year; the data year behind a measure can be earlier."
)

# scale: as_is | percent | providers (raw * 100,000)
# code -> chapter, subsection, unit, scale, polarity, also_cite
MEASURES = {
    "v001": ("06-mortality", "All-cause and premature mortality", "years of potential life lost per 100,000", "as_is", "higher_is_worse", ""),
    "v002": ("08-leading-health-issues", "Health status", "percent", "percent", "higher_is_worse", ""),
    "v003": ("07-sdoh", "Health Care Access and Quality", "percent", "percent", "higher_is_worse", ""),
    "v004": ("07-sdoh", "Health Care Access and Quality", "per 100,000", "providers", "higher_is_better", ""),
    "v005": ("07-sdoh", "Health Care Access and Quality", "per 100,000", "as_is", "higher_is_worse", ""),
    "v009": ("09-health-behaviors", "Health risk behaviors", "percent", "percent", "higher_is_worse", ""),
    "v011": ("09-health-behaviors", "Health risk behaviors", "percent", "percent", "higher_is_worse", ""),
    "v014": ("08-leading-health-issues", "Maternal and infant health", "per 1,000", "as_is", "higher_is_worse", ""),
    "v015": ("06-mortality", "Injury", "per 100,000", "as_is", "higher_is_worse", ""),
    "v021": ("07-sdoh", "Education Access and Quality", "percent", "percent", "higher_is_better", ""),
    "v023": ("07-sdoh", "Economic Stability", "percent", "percent", "higher_is_worse", ""),
    "v024": ("07-sdoh", "Economic Stability", "percent", "percent", "higher_is_worse", ""),
    "v036": ("08-leading-health-issues", "Health status", "days", "as_is", "higher_is_worse", ""),
    "v037": ("08-leading-health-issues", "Maternal and infant health", "percent", "percent", "higher_is_worse", ""),
    "v039": ("06-mortality", "Injury", "per 100,000", "as_is", "higher_is_worse", ""),
    "v042": ("08-leading-health-issues", "Health status", "days", "as_is", "higher_is_worse", ""),
    "v044": ("07-sdoh", "Economic Stability", "ratio", "as_is", "higher_is_worse", ""),
    "v045": ("08-leading-health-issues", "Communicable disease", "per 100,000", "as_is", "higher_is_worse", ""),
    "v049": ("09-health-behaviors", "Health risk behaviors", "percent", "percent", "higher_is_worse", ""),
    "v050": ("09-health-behaviors", "Prevention", "percent", "percent", "higher_is_better", ""),
    "v051": ("05-demographics", "Population, age, growth", "people", "as_is", "context_no_judgement", ""),
    "v052": ("05-demographics", "Population, age, growth", "percent", "percent", "context_no_judgement", ""),
    "v053": ("05-demographics", "Population, age, growth", "percent", "percent", "context_no_judgement", ""),
    "v054": ("05-demographics", "Race and ethnicity", "percent", "percent", "context_no_judgement", ""),
    "v055": ("05-demographics", "Race and ethnicity", "percent", "percent", "context_no_judgement", ""),
    "v056": ("05-demographics", "Race and ethnicity", "percent", "percent", "context_no_judgement", ""),
    "v057": ("05-demographics", "Sex", "percent", "percent", "context_no_judgement", ""),
    "v058": ("05-demographics", "Population, age, growth", "percent", "percent", "context_no_judgement", ""),
    "v059": ("05-demographics", "Language", "percent", "percent", "context_no_judgement", "alt: 07-sdoh"),
    "v060": ("08-leading-health-issues", "Health outcomes", "percent", "percent", "higher_is_worse", ""),
    "v061": ("08-leading-health-issues", "Communicable disease", "per 100,000", "as_is", "higher_is_worse", ""),
    "v062": ("07-sdoh", "Health Care Access and Quality", "per 100,000", "providers", "higher_is_better", ""),
    "v063": ("07-sdoh", "Economic Stability", "dollars", "as_is", "higher_is_better", ""),
    "v065": ("07-sdoh", "Education Access and Quality", "percent", "percent", "higher_is_worse", ""),
    "v067": ("07-sdoh", "Neighborhood and Built Environment", "percent", "percent", "context_no_judgement", ""),
    "v069": ("07-sdoh", "Education Access and Quality", "percent", "percent", "higher_is_better", ""),
    "v070": ("09-health-behaviors", "Health risk behaviors", "percent", "percent", "higher_is_worse", ""),
    "v080": ("05-demographics", "Race and ethnicity", "percent", "percent", "context_no_judgement", ""),
    "v081": ("05-demographics", "Race and ethnicity", "percent", "percent", "context_no_judgement", ""),
    "v082": ("07-sdoh", "Social and community context", "percent", "percent", "context_no_judgement", ""),
    "v083": ("07-sdoh", "Neighborhood and Built Environment", "percent", "percent", "higher_is_worse", ""),
    "v085": ("07-sdoh", "Health Care Access and Quality", "percent", "percent", "higher_is_worse", ""),
    "v088": ("07-sdoh", "Health Care Access and Quality", "per 100,000", "providers", "higher_is_better", ""),
    "v122": ("07-sdoh", "Health Care Access and Quality", "percent", "percent", "higher_is_worse", ""),
    "v124": ("07-sdoh", "Neighborhood and Built Environment", "indicator (1 = yes)", "as_is", "higher_is_worse", ""),
    "v125": ("07-sdoh", "Neighborhood and Built Environment", "micrograms per cubic meter", "as_is", "higher_is_worse", ""),
    "v126": ("05-demographics", "Race and ethnicity", "percent", "percent", "context_no_judgement", ""),
    "v127": ("06-mortality", "All-cause and premature mortality", "per 100,000", "as_is", "higher_is_worse", ""),
    "v128": ("06-mortality", "Child and infant mortality", "per 100,000", "as_is", "higher_is_worse", ""),
    "v129": ("06-mortality", "Child and infant mortality", "per 1,000", "as_is", "higher_is_worse", ""),
    "v131": ("07-sdoh", "Health Care Access and Quality", "per 100,000", "providers", "higher_is_better", ""),
    "v132": ("07-sdoh", "Neighborhood and Built Environment", "percent", "percent", "higher_is_better", ""),
    "v133": ("07-sdoh", "Neighborhood and Built Environment", "index", "as_is", "higher_is_better", ""),
    "v134": ("06-mortality", "Injury", "percent", "percent", "higher_is_worse", ""),
    "v135": ("06-mortality", "Injury", "per 100,000", "as_is", "higher_is_worse", ""),
    "v136": ("07-sdoh", "Neighborhood and Built Environment", "percent", "percent", "higher_is_worse", ""),
    "v137": ("07-sdoh", "Neighborhood and Built Environment", "percent", "percent", "higher_is_worse", ""),
    "v138": ("06-mortality", "Injury", "per 100,000", "as_is", "higher_is_worse", ""),
    "v139": ("07-sdoh", "Neighborhood and Built Environment", "percent", "percent", "higher_is_worse", ""),
    "v140": ("07-sdoh", "Social and community context", "per 10,000", "as_is", "higher_is_better", ""),
    "v141": ("07-sdoh", "Social and community context", "index", "as_is", "higher_is_worse", ""),
    "v143": ("09-health-behaviors", "Health risk behaviors", "percent", "percent", "higher_is_worse", ""),
    "v144": ("08-leading-health-issues", "Health status", "percent", "percent", "higher_is_worse", ""),
    "v145": ("08-leading-health-issues", "Health status", "percent", "percent", "higher_is_worse", ""),
    "v147": ("06-mortality", "All-cause and premature mortality", "years", "as_is", "higher_is_better", ""),
    "v148": ("06-mortality", "Injury", "per 100,000", "as_is", "higher_is_worse", ""),
    "v149": ("07-sdoh", "Education Access and Quality", "percent", "percent", "higher_is_worse", ""),
    "v151": ("07-sdoh", "Economic Stability", "ratio", "as_is", "higher_is_better", ""),
    "v153": ("07-sdoh", "Neighborhood and Built Environment", "percent", "percent", "context_no_judgement", ""),
    "v154": ("07-sdoh", "Neighborhood and Built Environment", "percent", "percent", "higher_is_worse", ""),
    "v155": ("09-health-behaviors", "Prevention", "percent", "percent", "higher_is_better", ""),
    "v156": ("07-sdoh", "Neighborhood and Built Environment", "vehicles per meter", "as_is", "higher_is_worse", ""),
    "v159": ("07-sdoh", "Education Access and Quality", "score", "as_is", "higher_is_better", ""),
    "v160": ("07-sdoh", "Education Access and Quality", "score", "as_is", "higher_is_better", ""),
    "v161": ("06-mortality", "Injury", "per 100,000", "as_is", "higher_is_worse", ""),
    "v166": ("07-sdoh", "Neighborhood and Built Environment", "percent", "percent", "higher_is_better", ""),
    "v167": ("07-sdoh", "Education Access and Quality", "index", "as_is", "higher_is_worse", ""),
    "v168": ("07-sdoh", "Education Access and Quality", "percent", "percent", "higher_is_better", ""),
    "v169": ("07-sdoh", "Education Access and Quality", "dollars", "as_is", "higher_is_better", ""),
    "v170": ("07-sdoh", "Economic Stability", "dollars", "as_is", "context_no_judgement", ""),
    "v171": ("07-sdoh", "Economic Stability", "percent", "percent", "higher_is_worse", ""),
    "v172": ("07-sdoh", "Economic Stability", "per 1,000", "as_is", "higher_is_better", ""),
    "v177": ("07-sdoh", "Social and community context", "percent", "percent", "higher_is_better", ""),
    "v178": ("07-sdoh", "Social and community context", "percent", "percent", "higher_is_better", ""),
    "v179": ("07-sdoh", "Neighborhood and Built Environment", "percent", "percent", "higher_is_better", ""),
    "v180": ("05-demographics", "Disability", "percent", "percent", "context_no_judgement", "alt: 07-sdoh"),
    "v181": ("07-sdoh", "Neighborhood and Built Environment", "per 100,000", "as_is", "higher_is_better", ""),
    "v182": ("07-sdoh", "Neighborhood and Built Environment", "indicator (1 = yes)", "as_is", "higher_is_worse", ""),
    "v183": ("07-sdoh", "Social and community context", "percent", "percent", "higher_is_worse", ""),
    "v184": ("07-sdoh", "Social and community context", "percent", "percent", "higher_is_worse", ""),
}


def latest_file_url() -> str:
    html = get_text(DOC_PAGE, timeout=60)
    for href, text in re.findall(r'href="([^"]+)"[^>]*>([^<]+)', html):
        label = text.replace("&amp;", "&").strip().lower()
        if "chr csv analytic data" not in label:
            continue
        if "trend" in label or "supplement" in label or "sas" in label:
            continue
        return urljoin("https://www.countyhealthrankings.org", href)
    return FALLBACK_URL


def parse_file(text: str) -> tuple[list[str], list[str], list[dict]]:
    rows = list(csv.reader(io.StringIO(text)))
    if len(rows) < 3:
        raise RuntimeError("County Health Rankings file did not have a header and data rows.")
    labels, codes = rows[0], rows[1]
    if "fipscode" not in codes:
        raise RuntimeError("County Health Rankings file is missing fipscode.")
    index = {code: position for position, code in enumerate(codes)}
    parsed = []
    for raw in rows[2:]:
        if len(raw) < len(codes):
            raw = raw + [""] * (len(codes) - len(raw))
        parsed.append({code: raw[index[code]] for code in codes})
    return labels, codes, parsed


def fetch_table() -> tuple[str, list[str], list[str], list[dict]]:
    url = latest_file_url()
    text = get_bytes(url, timeout=180).decode("utf-8", "replace")
    labels, codes, rows = parse_file(text)
    return url, labels, codes, rows


def _find_row(rows: list[dict], fips: str) -> dict | None:
    target = fips.zfill(5)
    for row in rows:
        if str(row.get("fipscode") or "").zfill(5) == target:
            return row
    return None


def _cell(row: dict | None, key: str):
    if not row:
        return None
    return number_or_none(row.get(key))


def _has_event_count(unit: str) -> bool:
    """Rates and population counts. Concentrations are not event counts."""
    if unit == "people" or unit.startswith("per "):
        return True
    if " per " in unit and "microgram" not in unit and "vehicle" not in unit:
        return True
    return False


def event_count(numerator, denominator, raw):
    """A count behind the measure. Component indexes and blank cells are not counts."""
    if numerator is None or numerator < 1:
        return None
    if denominator and denominator > 0 and raw is not None and 0 <= raw <= 1:
        if abs((numerator / denominator) - raw) <= max(0.02, 0.08 * raw if raw else 0.02):
            return float(numerator)
    if abs(numerator - round(numerator)) < 0.05:
        return float(round(numerator))
    return None


def _scale(raw, low, high, scale: str):
    if raw is None:
        return None, None, None
    factor = 100.0 if scale == "percent" else 100000.0 if scale == "providers" else 1.0
    return (
        raw * factor,
        None if low is None else low * factor,
        None if high is None else high * factor,
    )


def _label_for(code: str, labels: list[str], codes: list[str]) -> str:
    key = f"{code}_rawvalue"
    if key in codes:
        text = labels[codes.index(key)]
        text = re.sub(r"\s+raw value$", "", text, flags=re.IGNORECASE).strip()
        if text:
            return text
    return code


def build_indicators(labels, codes, county_row, state_row, place, release_year: str) -> list:
    code_set = set(codes)
    indicators = []
    seen = set()
    for code in codes:
        if not code.endswith("_rawvalue") or "_race_" in code:
            continue
        base = code[: -len("_rawvalue")]
        if base in seen:
            continue
        seen.add(base)
        raw = _cell(county_row, code)
        if raw is None:
            continue
        meta = MEASURES.get(base)
        name = _label_for(base, labels, codes)
        if meta:
            chapter, subsection, unit, scale, polarity, also = meta
        else:
            lowered = name.casefold()
            chapter = "06-mortality" if ("death" in lowered or "mortality" in lowered) else "08-leading-health-issues"
            chapter, subsection, unit, scale, polarity, also = (
                chapter, "Other measures", "value",
                "percent" if 0 <= raw <= 1 else "as_is", "", "",
            )
        low = _cell(county_row, f"{base}_cilow") if f"{base}_cilow" in code_set else None
        high = _cell(county_row, f"{base}_cihigh") if f"{base}_cihigh" in code_set else None
        flag = str((county_row or {}).get(f"{base}_flag") or "").strip()
        if flag == "2":
            continue
        value, ci_low, ci_high = _scale(raw, low, high, scale)
        state_raw = _cell(state_row, code)
        state_value, _, _ = _scale(state_raw, None, None, scale)
        raw_numerator = _cell(county_row, f"{base}_numerator")
        raw_denominator = _cell(county_row, f"{base}_denominator")
        if scale == "percent":
            numerator = event_count(raw_numerator, raw_denominator, raw)
        elif _has_event_count(unit):
            numerator = event_count(raw_numerator, raw_denominator, None)
        else:
            numerator = None
        notes = NOTES
        if flag == "1":
            notes = notes + " The source marked this value unreliable."
        why = f"County Health Rankings measure {name}. Confirm the chapter against the assessment text."
        indicators.append(indicator(
            name=name,
            chapter=chapter,
            source=SOURCE_NAME,
            source_url=SOURCE_URL,
            year=release_year,
            geography=place.county_name,
            value=value,
            comparison_value=state_value,
            comparison_label=place.comparison_label,
            unit=unit,
            notes=notes,
            numerator=numerator,
            ci_low=ci_low,
            ci_high=ci_high,
            subsection=subsection,
            also_cite_in=also,
            polarity=polarity,
            why=why,
            topic="County Health Rankings",
        ))
    return indicators


def load(place) -> dict:
    url, labels, codes, rows = fetch_table()
    county_row = _find_row(rows, place.fips)
    state_row = _find_row(rows, place.state_fips + "000")
    if county_row is None:
        raise RuntimeError(f"County Health Rankings file has no row for FIPS {place.fips}.")
    if state_row is None:
        raise RuntimeError(f"County Health Rankings file has no state row for FIPS {place.state_fips}.")
    release_year = str(county_row.get("year") or "").replace(".0", "")
    indicators = build_indicators(labels, codes, county_row, state_row, place, release_year)
    state_measures = 0
    for item in indicators:
        if item["comparison_value"] is not None:
            state_measures += 1
    return {
        "source": "county-health-rankings",
        "file_url": url,
        "source_url": SOURCE_URL,
        "indicators": indicators,
        "county_rows": 1,
        "state_rows": 1,
        "indicators_n": len(indicators),
        "with_state_comparison": state_measures,
        "release_year": release_year,
        "detail": (
            f"County Health Rankings {release_year}: 1 row for FIPS {place.fips}, "
            f"1 row for {place.comparison_label} (FIPS {place.state_fips}000), "
            f"{len(indicators)} indicators ({state_measures} with a state comparison). "
            f"File {url}."
        ),
    }
