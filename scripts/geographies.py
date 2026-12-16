"""
geographies.py — statewide CHIRS rows, keyed by place.

cha.chirs_statewide is one typed row per source row (hundreds of thousands).
The site does not ship that file. STATEWIDE_LATEST_SQL keeps the latest year
for each indicator and geography, and attaches New York State excluding NYC
for that same year when the extract has it.

The published chapter pages stay the rows from cha.indicators_public. The
dataset allow-list is the one in pipeline/sql/02_create_indicators_public_view.sql.
This module reads that list. It does not keep its own copy.
"""

import json
import math
import re
from pathlib import Path

import chapter_map

ROOT = Path(__file__).resolve().parent.parent
VIEW_SQL = ROOT / "pipeline" / "sql" / "02_create_indicators_public_view.sql"
PAYLOAD_PATH = ROOT / "assets" / "geographies.json"

COMPARISON_LABEL = "New York State excluding NYC"
STATE_LABEL = "New York State"
# Other geographies (not county, not region) stay in the menu only while the
# list is short. A long "other" list is omitted so the browser file stays small.
MAX_OTHER_PLACES = 40

_DATASET_IN = re.compile(r"\bdataset\s+IN\s*\(([^)]*)\)", re.IGNORECASE)
_DATASET_EQ = re.compile(r"\bdataset\s*=\s*'([^']+)'", re.IGNORECASE)
_YEAR_END = re.compile(r"(\d{4})$")

# Latest year per indicator per geography, plus the excluding-NYC (or state)
# value for that same year. Aggregation stays in Athena.
STATEWIDE_LATEST_SQL = """
WITH base AS (
  SELECT
    indicator_name,
    topic_area,
    chapter,
    source,
    year,
    geography,
    value,
    unit,
    notes,
    suppressed,
    geography_row_type,
    dsrip_region,
    year_end,
    single_year
  FROM cha.chirs_statewide
  WHERE indicator_name IS NOT NULL
    AND geography IS NOT NULL
),
latest AS (
  SELECT
    indicator_name, topic_area, chapter, source, year, geography, value, unit,
    notes, suppressed, geography_row_type, dsrip_region, year_end, single_year
  FROM (
    SELECT
      base.*,
      row_number() OVER (
        PARTITION BY indicator_name, geography
        ORDER BY COALESCE(year_end, -1) DESC, single_year ASC, year DESC
      ) AS rn
    FROM base
    WHERE value IS NOT NULL OR suppressed
  )
  WHERE rn = 1
),
excluding_nyc AS (
  SELECT indicator_name, year_end, value, year
  FROM (
    SELECT
      indicator_name,
      year_end,
      value,
      year,
      row_number() OVER (
        PARTITION BY indicator_name, year_end
        ORDER BY single_year ASC, year DESC
      ) AS rn
    FROM base
    WHERE value IS NOT NULL
      AND (
        lower(coalesce(geography_row_type, '')) LIKE '%state_excluding_nyc%'
        OR lower(geography) LIKE '%excluding nyc%'
        OR lower(geography) LIKE '%excluding new york city%'
        OR (lower(geography) LIKE '%excl%' AND lower(geography) LIKE '%nyc%')
      )
  )
  WHERE rn = 1
),
state_total AS (
  SELECT indicator_name, year_end, value, year
  FROM (
    SELECT
      indicator_name,
      year_end,
      value,
      year,
      row_number() OVER (
        PARTITION BY indicator_name, year_end
        ORDER BY single_year ASC, year DESC
      ) AS rn
    FROM base
    WHERE value IS NOT NULL
      AND lower(coalesce(geography_row_type, '')) NOT LIKE '%state_excluding_nyc%'
      AND lower(geography) NOT LIKE '%excluding nyc%'
      AND lower(geography) NOT LIKE '%excluding new york city%'
      AND NOT (lower(geography) LIKE '%excl%' AND lower(geography) LIKE '%nyc%')
      AND (
        lower(coalesce(geography_row_type, '')) IN ('state', 'state_average', 'statewide')
        OR lower(geography) IN ('new york state', 'nys')
      )
  )
  WHERE rn = 1
)
SELECT
  l.indicator_name,
  l.topic_area,
  l.chapter,
  l.source,
  l.year,
  l.geography,
  l.value,
  l.unit,
  l.notes,
  l.suppressed,
  l.geography_row_type,
  l.dsrip_region,
  l.year_end,
  l.single_year,
  COALESCE(x.value, s.value) AS comparison_value,
  CASE
    WHEN x.value IS NOT NULL THEN 'New York State excluding NYC'
    WHEN s.value IS NOT NULL THEN 'New York State'
    ELSE CAST(NULL AS varchar)
  END AS comparison_label,
  COALESCE(x.year, s.year) AS comparison_year
FROM latest l
LEFT JOIN excluding_nyc x
  ON x.indicator_name = l.indicator_name
 AND x.year_end = l.year_end
LEFT JOIN state_total s
  ON s.indicator_name = l.indicator_name
 AND s.year_end = l.year_end
""".strip()


def published_datasets(sql_text=None):
    """Dataset names the public view keeps, read from that view's SQL.

    The fetch does not hard-code the list. When the view file's allow-list
    changes, this follows it.
    """
    if sql_text is None:
        sql_text = VIEW_SQL.read_text(encoding="utf-8")
    # Comments are not the allow-list. A note that mentions a dataset name
    # must not add that dataset.
    without_blocks = re.sub(r"/\*.*?\*/", " ", sql_text, flags=re.DOTALL)
    code = re.sub(r"--[^\n]*", " ", without_blocks)
    match = _DATASET_IN.search(code)
    if match:
        names = tuple(re.findall(r"'([^']*)'", match.group(1)))
        if names:
            return names
    equals = _DATASET_EQ.search(code)
    if equals:
        return (equals.group(1),)
    return ()


def indicator_key(name):
    """Join key shared with the data-cha-indicator attribute on the page."""
    return chapter_map.normalize_title(name).casefold()


def _missing(value):
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    text = str(value).strip()
    return text == "" or text.lower() in {"nan", "none", "null"}


def _year_end(value):
    if _missing(value):
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and math.isnan(value):
            return None
        return int(value)
    match = _YEAR_END.search(str(value).strip())
    if not match:
        return None
    return int(match.group(1))


def _single_year(row, year_text):
    flag = row.get("single_year")
    if flag in (0, 1, 0.0, 1.0) or (isinstance(flag, str) and flag.strip() in {"0", "1"}):
        return int(flag) == 0
    if isinstance(flag, str) and flag.strip().lower() in {"true", "yes"}:
        return True
    if isinstance(flag, str) and flag.strip().lower() in {"false", "no"}:
        return False
    text = str(year_text or "").strip()
    if re.fullmatch(r"\d{4}", text):
        return True
    period = str(row.get("data_year_period_type") or "").strip().lower()
    if period in {"single", "single year", "single_year", "year"}:
        return True
    span = row.get("data_year_span")
    try:
        return int(span) == 1
    except (TypeError, ValueError):
        return False


def _suppressed(row):
    flag = row.get("suppressed")
    if isinstance(flag, str):
        if flag.strip().lower() in {"true", "1", "yes", "y"}:
            return True
        if flag.strip().lower() in {"false", "0", "no", "n", ""}:
            pass
        else:
            return False
    elif flag is True or flag == 1:
        return True
    rate = str(row.get("rate_percent") or row.get("rate_text") or "").strip().lower()
    return rate in {"s", "suppressed", "*"}


def _number(value):
    if _missing(value) or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            return None
        return float(value)
    text = str(value).strip().replace(",", "").replace("$", "")
    text = re.sub(r"\*$", "", text)
    if text.lower() in {"s", "suppressed", "*", "nan", "none"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def place_kind(geography, geography_row_type="", default_name=""):
    """county, region, comparison, state, or other.

    comparison is New York State excluding New York City (the bar next to a
    county). state is the whole-state total, used only when the excluding-NYC
    figure is missing. Neither is a menu entry.
    """
    geo = " ".join(str(geography or "").split())
    kind = " ".join(str(geography_row_type or "").replace("-", " ").split()).lower().replace(" ", "_")
    folded = geo.casefold()
    if (
        "state_excluding_nyc" in kind
        or "excluding nyc" in folded
        or "excluding new york city" in folded
        or ("excl" in folded and "nyc" in folded)
    ):
        return "comparison"
    if default_name and folded == str(default_name).strip().casefold():
        return "county"
    if kind in {"state", "state_average", "statewide"} or folded in {"new york state", "nys"}:
        return "state"
    if "county" in kind or folded.endswith(" county"):
        return "county"
    if "region" in kind or folded.endswith(" region"):
        return "region"
    return "other"


def _clean_row(row):
    """One dict with the fields the aggregate and the menu need."""
    name = chapter_map.normalize_title(row.get("indicator_name") or row.get("indicator_title"))
    geography = " ".join(str(row.get("geography") or row.get("geographic_area") or "").split())
    year = row.get("year")
    if _missing(year):
        year = row.get("data_year_title")
    year_text = "" if _missing(year) else str(year).strip()
    if year_text.endswith(".0") and year_text[:-2].isdigit():
        year_text = year_text[:-2]
    end = _year_end(row.get("year_end"))
    if end is None:
        end = _year_end(row.get("data_year_num"))
    if end is None:
        end = _year_end(year_text)
    suppressed = _suppressed(row)
    value = None if suppressed else _number(row.get("value"))
    if value is None and not suppressed:
        value = _number(row.get("rate_percent_num"))
    if value is None and not suppressed:
        value = _number(row.get("rate_percent") or row.get("rate_text"))
    return {
        "indicator_name": name,
        "geography": geography,
        "geography_row_type": "" if _missing(row.get("geography_row_type")) else str(row.get("geography_row_type")).strip(),
        "dsrip_region": "" if _missing(row.get("dsrip_region")) else str(row.get("dsrip_region")).strip(),
        "year": year_text,
        "year_end": end,
        "single_year": _single_year(row, year_text),
        "value": value,
        "comparison_value": _number(row.get("comparison_value")),
        "comparison_label": "" if _missing(row.get("comparison_label")) else str(row.get("comparison_label")).strip(),
        "comparison_year": "" if _missing(row.get("comparison_year")) else str(row.get("comparison_year")).strip(),
        "unit": "" if _missing(row.get("unit")) else str(row.get("unit")).strip(),
        "notes": "" if _missing(row.get("notes")) else str(row.get("notes")).strip(),
        "source": "" if _missing(row.get("source")) else str(row.get("source")).strip(),
        "chapter": "" if _missing(row.get("chapter")) else str(row.get("chapter")).strip(),
        "topic_area": "" if _missing(row.get("topic_area")) else str(row.get("topic_area")).strip(),
        "suppressed": suppressed,
    }


def _latest_key(row):
    end = row["year_end"] if row["year_end"] is not None else -1
    return (end, 1 if row["single_year"] else 0, row["year"] or "")


def aggregate_latest(rows):
    """One row per indicator and geography. The latest year wins.

    A different county is a different key, so it is not dropped. A single
    year beats a multi-year span that ends in the same year.
    """
    grouped = {}
    order = []
    for raw in rows:
        row = raw if "single_year" in raw and "indicator_name" in raw and "year_end" in raw else _clean_row(raw)
        if not row["indicator_name"] or not row["geography"]:
            continue
        if row["value"] is None and not row["suppressed"]:
            continue
        key = (indicator_key(row["indicator_name"]), row["geography"].casefold())
        if key not in grouped:
            grouped[key] = row
            order.append(key)
            continue
        if _latest_key(row) > _latest_key(grouped[key]):
            grouped[key] = row
    return [grouped[key] for key in order]


def _is_comparison_geo(row):
    return place_kind(row["geography"], row.get("geography_row_type") or "") == "comparison"


def _is_state_geo(row):
    return place_kind(row["geography"], row.get("geography_row_type") or "") == "state"


def _pool_index(rows):
    """(indicator key, year_end) -> row. Single-year wins on a tie."""
    found = {}
    for row in rows:
        if row["value"] is None or row["year_end"] is None:
            continue
        key = (indicator_key(row["indicator_name"]), row["year_end"])
        current = found.get(key)
        if current is None or _latest_key(row) > _latest_key(current):
            found[key] = row
    return found


def attach_comparisons(rows):
    """County (and region) rows gain the excluding-NYC value for the same year.

    Whole-state is used only when excluding-NYC has no value for that year.
    Comparison geographies themselves are not returned.
    """
    cleaned = [_clean_row(row) if "single_year" not in row else row for row in rows]
    excluding = _pool_index(row for row in cleaned if _is_comparison_geo(row))
    state = _pool_index(row for row in cleaned if _is_state_geo(row))
    attached = []
    for row in cleaned:
        if _is_comparison_geo(row) or _is_state_geo(row):
            continue
        if row["value"] is None and not row["suppressed"]:
            continue
        key = (indicator_key(row["indicator_name"]), row["year_end"])
        match = excluding.get(key) or state.get(key)
        out = dict(row)
        if match is not None and not out.get("comparison_label"):
            out["comparison_value"] = match["value"]
            out["comparison_year"] = match["year"]
            out["comparison_label"] = COMPARISON_LABEL if key in excluding else STATE_LABEL
        elif out.get("comparison_value") is not None and not out.get("comparison_label"):
            out["comparison_label"] = COMPARISON_LABEL
        attached.append(out)
    return attached


def prepare_statewide(rows):
    """Latest place rows with a same-year comparison, from typed or raw rows.

    The Athena query does this in the database. This is the same rule for a
    local file and for tests. A comparison already stored on a place row is
    kept when the excluding-NYC pool has no row for that year.
    """
    cleaned = [_clean_row(row) for row in _as_records(rows)]
    places = [row for row in cleaned if not _is_comparison_geo(row) and not _is_state_geo(row)]
    latest = aggregate_latest(places)
    # Comparison pools keep every year, not only the comparison's latest year.
    pools = [row for row in cleaned if _is_comparison_geo(row) or _is_state_geo(row)]
    # attach_comparisons cleans again and drops comparison geos. Feed it the
    # latest places plus every comparison year.
    return attach_comparisons(latest + pools)


def _json_number(value):
    number = _number(value)
    if number is None:
        return None
    if abs(number - round(number)) < 1e-9:
        return int(round(number))
    return round(number, 4)


def _as_records(rows):
    if rows is None:
        return []
    if hasattr(rows, "to_dict"):
        return rows.to_dict("records")
    return list(rows)


def build_payload(rows, default_geography):
    """Menu file: places, and the latest value of each indicator in each place.

    default_geography is county.name (Orange County for this site). It is
    always the selected place, including when the extract has no row for it,
    so the published page stays the default.
    """
    default = " ".join(str(default_geography or "").split()) or "Orange County"
    # prepare_statewide keeps a comparison that is already attached, and it
    # fills one from the excluding-NYC rows when the input is still raw.
    prepared = prepare_statewide(_as_records(rows))

    places = {}
    indicators = {}
    for row in prepared:
        if not row["indicator_name"] or not row["geography"]:
            continue
        kind = place_kind(row["geography"], row.get("geography_row_type") or "", default)
        if kind in {"comparison", "state"}:
            continue
        name = default if row["geography"].casefold() == default.casefold() else row["geography"]
        if name not in places:
            places[name] = {
                "name": name,
                "kind": kind,
                "region": row.get("dsrip_region") or "",
            }
        key = indicator_key(row["indicator_name"])
        bucket = indicators.setdefault(key, {"u": row.get("unit") or "", "rows": {}})
        if not bucket["u"] and row.get("unit"):
            bucket["u"] = row["unit"]
        bucket["rows"][name] = {
            "v": None if row["suppressed"] else _json_number(row["value"]),
            "y": row["year"] or "",
            "c": _json_number(row["comparison_value"]),
            "s": bool(row["suppressed"]),
        }

    others = [place for place in places.values() if place["kind"] == "other"]
    omitted = 0
    if len(others) > MAX_OTHER_PLACES:
        omitted = len(others)
        for place in others:
            places.pop(place["name"], None)
        for bucket in indicators.values():
            for place in others:
                bucket["rows"].pop(place["name"], None)

    def sort_key(place):
        rank = {"county": 0, "region": 1, "other": 2}.get(place["kind"], 3)
        first = 0 if place["name"].casefold() == default.casefold() else 1
        return (rank, first, place["name"].casefold())

    ordered = sorted(places.values(), key=sort_key)
    if not any(place["name"].casefold() == default.casefold() for place in ordered):
        ordered.insert(0, {"name": default, "kind": "county", "region": ""})

    payload = {
        "default_geography": default,
        "comparison_label": COMPARISON_LABEL,
        "places": ordered,
        "indicators": indicators,
    }
    if omitted:
        payload["omitted_other"] = omitted
    return payload


def write_payload(payload, path=PAYLOAD_PATH):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    return path


def clear_payload(path=PAYLOAD_PATH):
    path = Path(path)
    if path.exists():
        path.unlink()


def published_rows_from_statewide(rows, default_geography):
    """Table and figure rows for the default county, when the public view is empty.

    Other places stay in the menu file. They are not copied into every chapter.
    """
    default = " ".join(str(default_geography or "").split())
    prepared = prepare_statewide(rows)
    chosen = [
        row for row in prepared
        if row["geography"].casefold() == default.casefold()
        and place_kind(row["geography"], row.get("geography_row_type") or "", default) == "county"
    ]
    output = []
    for row in chosen:
        label = row["comparison_label"] or None
        comparison = row["comparison_value"]
        base = {
            "indicator_name": row["indicator_name"],
            "chapter": row["chapter"] or "08-leading-health-issues",
            "source": row["source"] or "NYS Community Health Indicator Reports",
            "year": row["year"],
            "geography": default or row["geography"],
            "value": None if row["suppressed"] else row["value"],
            "comparison_value": comparison,
            "comparison_label": label if comparison is not None else None,
            "unit": row["unit"] or None,
            "notes": row["notes"] or None,
            "caption": row["indicator_name"],
            "alt_text": (
                f"{row['indicator_name']} for {default or row['geography']}"
                + (f" compared with {label}" if label and comparison is not None else "")
                + (f", {row['year']}." if row["year"] else ".")
            ),
            "suppressed": bool(row["suppressed"]),
            "topic_area": row["topic_area"],
            "dataset": "chirs",
        }
        for kind in ("figure", "table"):
            item = dict(base)
            item["type"] = kind
            item["number"] = 0
            output.append(item)
    return output


def _is_empty(rows):
    if rows is None:
        return True
    if hasattr(rows, "empty"):
        return bool(rows.empty)
    return len(rows) == 0


def choose_published(public_rows, statewide_rows, default_geography):
    """Rows for chapter JSON.

    A non-empty public result is the existing county site. Statewide is the
    menu. When the public result is empty and the default county is in the
    statewide extract, those rows keep the site from publishing with no
    indicators. When both are empty, the caller stops the build.
    """
    if not _is_empty(public_rows):
        return public_rows, "public"
    if statewide_rows is None:
        return public_rows, "empty"
    fallback = published_rows_from_statewide(statewide_rows, default_geography)
    if not fallback:
        return public_rows, "empty"
    return fallback, "statewide"
