#!/usr/bin/env python3
"""
place_payloads.py — one compact JSON file per county and region.

    python scripts/place_payloads.py
    python scripts/place_payloads.py --from-csv tests/fixtures/chirs_series_sample.json \\
        --public-json tests/fixtures/orange_reference_sql_sample.json

Reads cha.chirs_statewide (every year, not the raw extract) and writes
assets/places/index.json plus assets/places/<slug>.json. Each place file has
the assessment chapters, all years for trend charts, and the New York State
excluding NYC comparison for that same year. After the place files are
written, the Orange County Leading health issues chapter JSON is aligned
to the same CHIRS indicator list. Chapter placement comes from
data/indicator-chapter-map.csv. A title the map does not list uses the
keyword fallback, which includes demographics.

Reversed combined names such as Essex/Hamilton and Hamilton/Essex become one
place, Essex/Hamilton County, under the member counties' region. The Orange
County lineup compares those values with
cha.indicators_public where dataset is reference_sql. A mismatch is a
warning. It does not stop the publish.

If Athena cannot be read, this script warns, deletes a partial place
directory, and exits 0. The county pages from fetch_from_athena.py still
publish. Publish marks this step continue-on-error so a hung query cannot
block those pages either.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_map  # noqa: E402
import geographies  # noqa: E402
import lhi_structure  # noqa: E402
import narrative_gen  # noqa: E402
import pipeline_config  # noqa: E402
import reliability  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PLACES_DIR = ROOT / "assets" / "places"
CHAPTER_JSON_DIR = ROOT / "data" / "json"
LHI_CHAPTER_JSON = "08-leading-health-issues.json"
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_COUNTY_SUFFIX = re.compile(r"\s+county$", re.IGNORECASE)
_YEAR = re.compile(r"^\d{4}$")

# The five assessment chapters, in the same order as the Orange County site.
# Intro sentences are the chapter pages' existing text, not a new narrative.
CHAPTERS = (
    (
        "05-demographics",
        "Demographics",
        "Population counts explain every rate in the later chapters. "
        "A county that is younger, or that speaks more languages at home, "
        "needs a different plan than the state average.",
    ),
    (
        "06-mortality",
        "Mortality",
        "Deaths are counted as rates so a larger county is not automatically "
        "\"worse\" than a smaller one. Each figure starts with the latest year. "
        "When the file has earlier years, a trend line shows this place and "
        "the comparison over time.",
    ),
    (
        "07-sdoh",
        "Social determinants of health",
        "Income, insurance, housing, and internet access shape health before a "
        "person ever sees a doctor. The tables and charts below are the rows "
        "loaded for this chapter.",
    ),
    (
        "08-leading-health-issues",
        "Leading health issues",
        "This chapter covers the major chronic, infectious, maternal and child, "
        "and occupational health conditions for this place. Open a topic to see "
        "its subsections. Each figure starts with the latest year and, when the "
        "file has earlier years, a trend for this place and the comparison.",
    ),
    (
        "09-health-behaviors",
        "Health behaviors",
        "Behaviors are often self-reported. Read the source line under each "
        "figure before comparing geographies. The figures below are the rows "
        "loaded for this chapter.",
    ),
)
CHAPTER_IDS = {item[0] for item in CHAPTERS}
# Same spotlight chapters and kickers as render_helpers.SPOTLIGHTS.
SPOTLIGHTS = (
    ("06-mortality", "Mortality"),
    ("07-sdoh", "Social determinants"),
    ("08-leading-health-issues", "Health issues"),
    ("09-health-behaviors", "Health behaviors"),
)
GLANCE_PROSE = (
    "Each number is the latest year in the data file. The line under it "
    "compares this county with the other geography in that row. Higher and "
    "lower describe the size of the number, not whether the result is good or bad."
)
EMPTY_NOTE = "No data loaded for this chapter yet."

# One row per indicator, place, and ending year. Counties, regions, combined
# geographies, and the state comparison rows only. Python collapses reversed
# names and attaches the comparison.
SERIES_SQL = """
SELECT
  indicator_name,
  topic_area,
  source,
  year,
  geography,
  value,
  unit,
  suppressed,
  geography_row_type,
  dsrip_region,
  year_end,
  single_year
FROM (
  SELECT
    indicator_name,
    topic_area,
    source,
    year,
    geography,
    value,
    unit,
    suppressed,
    geography_row_type,
    dsrip_region,
    year_end,
    single_year,
    row_number() OVER (
      PARTITION BY indicator_name, geography, year_end
      ORDER BY single_year ASC, year DESC
    ) AS rn
  FROM cha.chirs_statewide
  WHERE indicator_name IS NOT NULL
    AND geography IS NOT NULL
    AND (value IS NOT NULL OR suppressed)
    AND (
      lower(geography) LIKE '% county'
      OR lower(geography) LIKE '% region'
      OR strpos(geography, '/') > 0
      OR lower(coalesce(geography_row_type, '')) LIKE '%region%'
      OR lower(coalesce(geography_row_type, '')) LIKE '%county%'
      OR lower(coalesce(geography_row_type, '')) LIKE '%combin%'
      OR lower(coalesce(geography_row_type, '')) LIKE '%state_excluding_nyc%'
      OR lower(geography) LIKE '%excluding nyc%'
      OR lower(geography) LIKE '%excluding new york city%'
      OR (lower(geography) LIKE '%excl%' AND lower(geography) LIKE '%nyc%')
      OR lower(coalesce(geography_row_type, '')) IN ('state', 'state_average', 'statewide')
      OR lower(geography) IN ('new york state', 'nys')
    )
)
WHERE rn = 1
""".strip()

LINEUP_SQL = """
SELECT indicator_name, year, value, suppressed, geography, dataset, type
FROM cha.indicators_public
WHERE client = ?
  AND lower(coalesce(dataset, '')) = 'reference_sql'
""".strip()


def place_slug(name):
    """orange-county, essex-hamilton-county, mid-hudson-region."""
    text = str(name or "").casefold().replace("&", " and ").replace("/", " ")
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or "place"


def _part_key(part):
    return _COUNTY_SUFFIX.sub("", part.strip()).casefold()


def _part_label(part):
    text = " ".join(str(part or "").split())
    stripped = _COUNTY_SUFFIX.sub("", text).strip()
    return stripped or text


def canonical_geography(name):
    """One display name for every combined-county spelling.

    Reversed order and a trailing 'County' on either part collapse.
    Essex/Hamilton, Essex County/Hamilton, and Hamilton/Essex County
    all become Essex/Hamilton County. A single place is unchanged.
    """
    text = " ".join(str(name or "").split())
    if "/" not in text:
        return text
    parts = [part.strip() for part in text.split("/") if part.strip()]
    if len(parts) < 2:
        return text
    labels = [_part_label(part) for part in parts]
    keys = [label.casefold() for label in labels]
    if len(set(keys)) < 2:
        return text
    ordered = [label for _key, label in sorted(zip(keys, labels), key=lambda item: item[0])]
    return "/".join(ordered) + " County"


def _legacy_combined_slug(name):
    """Slug the previous sort-only canonical name would have used."""
    text = " ".join(str(name or "").split())
    if "/" not in text:
        return place_slug(text)
    parts = [part.strip() for part in text.split("/") if part.strip()]
    keys = [_part_key(part) for part in parts]
    if len(parts) < 2 or len(set(keys)) < 2:
        return place_slug(text)
    ordered = [part for _key, part in sorted(zip(keys, parts), key=lambda item: item[0])]
    return place_slug("/".join(ordered))


def place_identity(name):
    """Key shared by reversed combined names, ignoring a trailing 'County'."""
    text = " ".join(str(name or "").split())
    if "/" not in text:
        return text.casefold()
    parts = [part.strip() for part in text.split("/") if part.strip()]
    keys = tuple(sorted(_part_key(part) for part in parts))
    if len(keys) < 2 or len(set(keys)) < 2:
        return text.casefold()
    return "pair:" + "|".join(keys)


def menu_kind(name, row_type=""):
    """county or region for the search list. comparison and state are not places."""
    kind = geographies.place_kind(name, row_type)
    if kind in {"comparison", "state"}:
        return kind
    folded = str(name or "").casefold()
    if "/" in str(name or ""):
        return "county"
    if kind == "region" or folded.endswith(" region"):
        return "region"
    if "/" in str(name or "") or kind == "county" or folded.endswith(" county"):
        return "county"
    return "other"


def _records(rows):
    if rows is None:
        return []
    if hasattr(rows, "to_dict"):
        return rows.to_dict("records")
    return list(rows)


def _clean(raw):
    row = geographies._clean_row(raw)
    row["_raw"] = row["geography"]
    return row


def _dedupe_key(row):
    return (
        geographies.indicator_key(row["indicator_name"]),
        place_identity(row.get("_raw") or row["geography"]),
        row["year_end"],
    )


def _prefer(current, new, display):
    """Prefer the canonical spelling, then a single year, then a real value."""
    def score(row):
        raw = row.get("_raw") or row["geography"]
        exact = 1 if raw.casefold() == display.casefold() else 0
        valued = 0 if row["value"] is None else 1
        return (exact, geographies._latest_key(row), valued)

    if score(new) > score(current):
        return new, current
    return current, new


def prepare_series(rows):
    """Place rows for every year, with a same-year comparison attached.

    Returns (place_rows, conflicts). Comparison and state geographies are
    not in place_rows. conflicts lists indicator-years whose reversed names
    disagreed; the canonical spelling's value is the one that is kept.
    """
    places = []
    comparisons = []
    states = []
    for raw in _records(rows):
        row = _clean(raw)
        if not row["indicator_name"] or not row["geography"]:
            continue
        if row["value"] is None and not row["suppressed"]:
            continue
        kind = geographies.place_kind(row["geography"], row.get("geography_row_type") or "")
        if kind == "comparison":
            comparisons.append(row)
            continue
        if kind == "state":
            states.append(row)
            continue
        places.append(row)

    grouped = {}
    order = []
    for row in places:
        key = _dedupe_key(row)
        display = canonical_geography(row.get("_raw") or row["geography"])
        if key not in grouped:
            row["geography"] = display
            row["_names"] = {row["_raw"]}
            grouped[key] = row
            order.append(key)
            continue
        previous = grouped[key]
        winner, loser = _prefer(previous, row, display)
        names = set(previous.get("_names") or ())
        names.update(winner.get("_names") or ())
        names.add(previous.get("_raw") or "")
        names.add(row.get("_raw") or "")
        names.discard("")
        winner["_names"] = names
        winner["geography"] = display
        grouped[key] = winner
    conflicts = []
    seen_conflict = set()
    for row in places:
        key = _dedupe_key(row)
        winner = grouped[key]
        kept = geographies._json_number(None if winner["suppressed"] else winner["value"])
        other = geographies._json_number(None if row["suppressed"] else row["value"])
        if kept == other and bool(winner["suppressed"]) == bool(row["suppressed"]):
            continue
        stamp = (key, other, bool(row["suppressed"]))
        if stamp in seen_conflict:
            continue
        seen_conflict.add(stamp)
        conflicts.append({
            "place": winner["geography"],
            "indicator": row["indicator_name"],
            "year": row["year"] or "",
            "kept": kept,
            "dropped": other,
        })

    def _pool(items):
        found = {}
        for row in items:
            key = (geographies.indicator_key(row["indicator_name"]), row["year_end"])
            current = found.get(key)
            if current is None or geographies._latest_key(row) > geographies._latest_key(current):
                found[key] = row
        return found

    excluding = _pool(comparisons)
    state = _pool(states)
    output = []
    for key in order:
        row = dict(grouped[key])
        match_key = (geographies.indicator_key(row["indicator_name"]), row["year_end"])
        match = excluding.get(match_key)
        label = geographies.COMPARISON_LABEL
        fallback = False
        if match is None:
            match = state.get(match_key)
            label = geographies.STATE_LABEL
            fallback = match is not None
        if match is not None:
            row["comparison_value"] = match["value"]
            row["comparison_label"] = label
            row["comparison_state_fallback"] = fallback
        output.append(row)
    return output, conflicts


def _chapter_for(rows):
    """Map order for one place. One input row per indicator."""
    seeded = []
    for row in rows:
        item = dict(row)
        item["type"] = "figure"
        item["number"] = 1
        seeded.append(item)
    placed = chapter_map.assign_rows(seeded)
    return placed


def _latest(points):
    return points[-1] if points else None


def _point(row):
    """[year_end, year, value, comparison, suppressed, state_fallback]."""
    end = row["year_end"]
    if end is not None:
        end = int(end)
    return [
        end,
        row["year"] or "",
        None if row["suppressed"] else geographies._json_number(row["value"]),
        geographies._json_number(row.get("comparison_value")),
        1 if row["suppressed"] else 0,
        1 if row.get("comparison_state_fallback") else 0,
    ]


def _source(row):
    text = row.get("source") or ""
    text = " ".join(str(text).split())
    if text.lower() in {"", "nan", "none"}:
        return ""
    return text[:180]


def glance_items(chapters):
    """First reportable indicator in each spotlight chapter, in map order.

    A suppressed latest year is skipped when the chapter has another
    indicator. This matches the cards on the Orange County home page.
    """
    by_id = {chapter["id"]: chapter for chapter in chapters}
    cards = []
    for chapter_id, kicker in SPOTLIGHTS:
        chapter = by_id.get(chapter_id)
        if not chapter or not chapter["indicators"]:
            continue
        chosen = None
        for indicator in chapter["indicators"]:
            point = _latest(indicator["points"])
            if point is None:
                continue
            if point[4] or point[2] is None:
                continue
            chosen = indicator
            break
        if chosen is None:
            chosen = chapter["indicators"][0]
        point = _latest(chosen["points"]) or [None, "", None, None, 1, 0]
        cards.append({
            "chapter": chapter_id,
            "kicker": kicker,
            "name": chosen["name"],
            "year": point[1],
            "value": point[2],
            "comparison": point[3],
            "comparison_label": "New York State" if point[5] else geographies.COMPARISON_LABEL,
            "unit": chosen.get("unit") or "",
            "suppressed": bool(point[4]),
        })
    return cards


def _reliability_for(points):
    """Latest-year rating. CHIRS rows have no numerator, so most are Not assessed."""
    latest = _latest(points)
    suppressed = bool(latest and latest[4])
    rating = reliability.rate_estimate({
        "indicator_name": "",
        "value": None if suppressed or latest is None else latest[2],
        "suppressed": suppressed,
        "unit": "",
        "notes": "Suppressed (small count)." if suppressed else "",
    })
    return rating.label, rating.reason


def _indicator_shell(row, points):
    item = {
        "name": row["indicator_name"],
        "points": points,
    }
    unit = row.get("unit") or ""
    source = _source(row)
    subsection = row.get("subsection") or ""
    subchapter = row.get("subchapter") or ""
    label, reason = _reliability_for(points)
    item["reliability"] = label
    if reason:
        item["reliability_reason"] = reason
    if unit:
        item["unit"] = unit
    if source:
        item["source"] = source
    if subsection:
        item["subsection"] = subsection
    if subchapter:
        item["subchapter"] = subchapter
    years = [point[1] for point in points if point[1]]
    if len(points) > 1:
        item["trend"] = {
            "years": len(points),
            "first": years[0] if years else "",
            "last": years[-1] if years else "",
        }
    return item


def build_place(name, rows, kind, region):
    """One place payload. rows are already limited to this place and carry comparisons."""
    by_name = {}
    order = []
    for row in rows:
        key = geographies.indicator_key(row["indicator_name"])
        if key not in by_name:
            by_name[key] = []
            order.append(key)
        by_name[key].append(row)
    representatives = []
    for key in order:
        series = sorted(by_name[key], key=lambda row: geographies._latest_key(row))
        latest = series[-1]
        representatives.append(latest)
    placed = _chapter_for(representatives)
    series_by_name = {}
    for key in order:
        sample = by_name[key][0]
        points = [
            _point(row)
            for row in sorted(by_name[key], key=lambda item: (
                item["year_end"] if item["year_end"] is not None else -1,
                item["year"] or "",
            ))
        ]
        series_by_name[geographies.indicator_key(sample["indicator_name"])] = (sample, points)

    buckets = {chapter_id: [] for chapter_id, _title, _intro in CHAPTERS}
    extras = []
    for row in placed:
        key = geographies.indicator_key(row["indicator_name"])
        sample, points = series_by_name.get(key, (None, None))
        if sample is None:
            continue
        item = _indicator_shell(sample, points)
        if row.get("subsection"):
            item["subsection"] = row["subsection"]
        if row.get("subchapter"):
            item["subchapter"] = row["subchapter"]
        chapter_id = row.get("chapter") or "08-leading-health-issues"
        if chapter_id in buckets:
            buckets[chapter_id].append(item)
        else:
            extras.append((chapter_id, item))

    chapters = []
    for chapter_id, title, intro in CHAPTERS:
        chapter = {
            "id": chapter_id,
            "title": title,
            "intro": intro,
            "indicators": buckets[chapter_id],
        }
        if chapter_id == lhi_structure.CHAPTER_ID:
            chapter["subchapters"] = lhi_structure.tree_from_placements(buckets[chapter_id])
        chapters.append(chapter)
    if extras:
        extra_buckets = defaultdict(list)
        for chapter_id, item in extras:
            extra_buckets[chapter_id].append(item)
        for chapter_id in sorted(extra_buckets):
            chapters.append({
                "id": chapter_id,
                "title": chapter_id,
                "intro": "",
                "indicators": extra_buckets[chapter_id],
            })
    payload = {
        "place": name,
        "slug": place_slug(name),
        "kind": kind,
        "region": region or "",
        "comparison": geographies.COMPARISON_LABEL,
        "glance_note": GLANCE_PROSE,
        "glance": glance_items(chapters),
        "chapters": chapters,
    }
    return narrative_gen.attach_narratives(payload)


def region_group_key(text):
    """Join a county's region field to a region place without a fixed list.

    'Mid-Hudson' and 'Mid-Hudson Region' share a key. The CHIRS region
    string is the source. This only ignores a trailing word 'Region'.
    """
    folded = " ".join(str(text or "").split()).casefold()
    if folded.endswith(" region"):
        folded = folded[: -len(" region")].strip()
    return folded


def _alias_slugs(name, raw_names):
    """Old ?place= slugs for this one place. The canonical slug is omitted."""
    canonical = place_slug(name)
    found = []
    seen = {canonical}
    candidates = []
    for raw in raw_names:
        text = " ".join(str(raw or "").split())
        if text:
            candidates.append(text)
    if "/" in name and name.casefold().endswith(" county"):
        short = name[: -len(" County")].strip()
        if short:
            candidates.append(short)
    for raw in candidates:
        for slug in (place_slug(raw), _legacy_combined_slug(raw)):
            if slug and slug not in seen and _SLUG.match(slug):
                seen.add(slug)
                found.append(slug)
    found.sort()
    return found


def _spellings(name, raw_names):
    """Name variants the search should still find. The display name is omitted."""
    found = []
    seen = {name.casefold()}
    for raw in raw_names:
        text = " ".join(str(raw or "").split())
        if not text or text.casefold() in seen:
            continue
        seen.add(text.casefold())
        found.append(text)
    found.sort(key=str.casefold)
    return found


def _single_county_regions(rows):
    """Member county name -> region, from counties that are not themselves combined."""
    found = {}
    for row in rows:
        raw = " ".join(str(row.get("_raw") or row.get("geography") or "").split())
        if not raw or "/" in raw:
            continue
        key = _part_key(raw)
        region = " ".join(str(row.get("dsrip_region") or "").split())
        if key and region and key not in found:
            found[key] = region
    return found


def _member_region(name, region_map):
    """Region for a combined county, from its members in canonical order.

    The combined row's own region is ignored. When members disagree, the
    first member that has a region is used and the caller records a note.
    """
    body = name[: -len(" County")].strip() if name.casefold().endswith(" county") else name
    parts = [part.strip() for part in body.split("/") if part.strip()]
    members = [
        {"county": part, "region": region_map.get(part.casefold(), "")}
        for part in parts
    ]
    chosen = next((member for member in members if member["region"]), None)
    distinct = []
    for member in members:
        region = member["region"]
        if region and region not in distinct:
            distinct.append(region)
    return {
        "region": chosen["region"] if chosen else "",
        "from": chosen["county"] if chosen else "",
        "members": members,
        "split": len(distinct) > 1,
    }


def dropdown_lists(places):
    """Options for the place <select>, from index rows.

    Counties and regions are flat A–Z lists. All is one group per region
    place: the region option first, then that region's counties A–Z. Only a
    region place opens a group, so a combined county cannot become one.
    A place whose region matches no region place is in Other, last.
    """
    counties = sorted(
        (place for place in places if place.get("kind") == "county"),
        key=lambda place: place["name"].casefold(),
    )
    regions = sorted(
        (place for place in places if place.get("kind") == "region"),
        key=lambda place: place["name"].casefold(),
    )
    groups = []
    by_key = {}

    for region in regions:
        keys = []
        for text in (region.get("region"), region.get("name")):
            key = region_group_key(text)
            if key and key not in keys:
                keys.append(key)
        group = None
        for key in keys:
            group = by_key.get(key)
            if group is not None:
                break
        if group is None:
            group = {"label": region["name"], "regions": [], "counties": []}
            groups.append(group)
        group["regions"].append(region)
        for key in keys:
            by_key[key] = group

    other = []
    for county in counties:
        key = region_group_key(county.get("region") or "")
        group = by_key.get(key) if key else None
        if group is None:
            other.append(county)
            continue
        group["counties"].append(county)

    grouped = []
    for group in sorted(groups, key=lambda item: item["label"].casefold()):
        options = [
            {"slug": place["slug"], "name": place["name"]}
            for place in sorted(group["regions"], key=lambda place: place["name"].casefold())
        ]
        options.extend(
            {"slug": place["slug"], "name": place["name"]}
            for place in sorted(group["counties"], key=lambda place: place["name"].casefold())
        )
        if options:
            grouped.append({"label": group["label"], "options": options})
    if other:
        grouped.append({
            "label": "Other",
            "options": [
                {"slug": place["slug"], "name": place["name"]}
                for place in other
            ],
        })

    def flat(rows):
        return [{"slug": place["slug"], "name": place["name"]} for place in rows]

    return {"all": grouped, "county": flat(counties), "region": flat(regions)}


def build(rows, default_geography="Orange County"):
    """Payloads, the search index, and notes about collapsed geographies."""
    prepared, conflicts = prepare_series(rows)
    default = " ".join(str(default_geography or "").split()) or "Orange County"
    grouped = {}
    meta = {}
    raw_names = {}
    omitted = []
    for row in prepared:
        name = row["geography"]
        if name.casefold() == default.casefold():
            name = default
            row = dict(row)
            row["geography"] = default
        kind = menu_kind(name, row.get("geography_row_type") or "")
        if kind not in {"county", "region"}:
            omitted.append(name)
            continue
        grouped.setdefault(name, []).append(row)
        bucket = raw_names.setdefault(name, set())
        for raw in row.get("_names") or ():
            text = " ".join(str(raw or "").split())
            if text:
                bucket.add(text)
        current = meta.get(name)
        region = row.get("dsrip_region") or ""
        if current is None:
            meta[name] = {"kind": kind, "region": region, "row_type": row.get("geography_row_type") or ""}
        elif not current["region"] and region:
            current["region"] = region

    region_map = _single_county_regions(prepared)
    region_notes = []
    for name, info in meta.items():
        if "/" not in name:
            continue
        combined = _member_region(name, region_map)
        info["region"] = combined["region"]
        info["kind"] = "county"
        if combined["split"]:
            region_notes.append({
                "place": name,
                "region": combined["region"],
                "from": combined["from"],
                "members": combined["members"],
            })

    payloads = {}
    index_rows = []
    used_slugs = set()
    for name in grouped:
        info = meta[name]
        payload = build_place(name, grouped[name], info["kind"], info["region"])
        slug = payload["slug"]
        base = slug
        number = 2
        while slug in used_slugs:
            slug = f"{base}-{number}"
            number += 1
        if not _SLUG.match(slug):
            continue
        payload["slug"] = slug
        used_slugs.add(slug)
        payloads[slug] = payload
        entry = {
            "slug": slug,
            "name": name,
            "kind": info["kind"],
            "region": " ".join(str(info["region"] or "").split()),
        }
        aliases = _alias_slugs(name, raw_names.get(name) or set())
        spellings = _spellings(name, raw_names.get(name) or set())
        if aliases:
            entry["aliases"] = aliases
        if spellings:
            entry["spellings"] = spellings
        index_rows.append(entry)

    def sort_key(item):
        rank = 0 if item["kind"] == "county" else 1
        return (rank, item["name"].casefold())

    index_rows.sort(key=sort_key)
    mapped, keyword, keyword_titles = _assignment_counts(prepared)
    return {
        "payloads": payloads,
        "index": {"places": index_rows, "dropdown": dropdown_lists(index_rows)},
        "conflicts": conflicts,
        "region_notes": region_notes,
        "omitted_places": sorted(set(omitted), key=str.casefold),
        "assignment": {
            "mapped": mapped,
            "keyword": keyword,
            "keyword_titles": keyword_titles,
        },
    }


def _assignment_counts(rows):
    exact, folded = chapter_map.load_lookup()
    mapped = 0
    keyword = 0
    titles = []
    seen = set()
    for row in rows:
        title = chapter_map.normalize_title(row["indicator_name"])
        if not title or title.casefold() in seen:
            continue
        seen.add(title.casefold())
        if title in exact or title.casefold() in folded:
            mapped += 1
        else:
            keyword += 1
            titles.append(title)
    titles.sort(key=str.casefold)
    return mapped, keyword, titles


def _year_label(value):
    if geographies._missing(value):
        return ""
    text = str(value).strip()
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    return text


def _public_suppressed(row):
    flag = row.get("suppressed")
    if isinstance(flag, str):
        return flag.strip().lower() in {"true", "1", "yes", "y"}
    return flag is True or flag == 1


def _public_pairs(rows, geography):
    """indicator key + year label -> value, preferring a figure over a table."""
    wanted = " ".join(str(geography or "").split()).casefold()
    chosen = {}
    raw_count = 0
    for row in _records(rows):
        dataset = str(row.get("dataset") or "").strip().casefold()
        if dataset and dataset != "reference_sql":
            continue
        geo = " ".join(str(row.get("geography") or "").split())
        if geo and wanted and geo.casefold() != wanted:
            continue
        title = chapter_map.normalize_title(row.get("indicator_name") or row.get("indicator_title"))
        if not title:
            continue
        raw_count += 1
        label = _year_label(row.get("year"))
        key = (geographies.indicator_key(title), label)
        item = {
            "name": title,
            "year": label,
            "year_end": geographies._year_end(row.get("year")),
            "value": None if _public_suppressed(row) else geographies._number(row.get("value")),
            "suppressed": _public_suppressed(row),
            "type": str(row.get("type") or "").strip().lower(),
        }
        current = chosen.get(key)
        if current is None or (current["type"] != "figure" and item["type"] == "figure"):
            chosen[key] = item
    return chosen, raw_count


def _chirs_index(rows, geography):
    """(indicator key, year label) and (indicator key, year_end) -> point."""
    wanted = " ".join(str(geography or "").split()).casefold()
    by_label = {}
    by_end = {}
    for row in rows:
        if row["geography"].casefold() != wanted:
            continue
        key = geographies.indicator_key(row["indicator_name"])
        label = row["year"] or ""
        point = {
            "name": row["indicator_name"],
            "year": label,
            "year_end": row["year_end"],
            "value": None if row["suppressed"] else geographies._json_number(row["value"]),
            "suppressed": bool(row["suppressed"]),
        }
        by_label[(key, label)] = point
        if row["year_end"] is not None:
            current = by_end.get((key, row["year_end"]))
            if current is None or (current["year"] != str(row["year_end"]) and label == str(row["year_end"])):
                by_end[(key, row["year_end"])] = point
    return by_label, by_end


def _same_value(left, right, left_suppressed, right_suppressed):
    if left_suppressed or right_suppressed:
        return bool(left_suppressed) and bool(right_suppressed)
    return geographies._json_number(left) == geographies._json_number(right)


def lineup(chirs_rows, public_rows, geography="Orange County"):
    """Compare Orange County CHIRS values with reference_sql rows.

    A pair is compared when the indicator and year exist on both sides.
    Values match when they round the same way as the place payload, or when
    both sides withheld the number. A published year that is a single four
    digit year can match a CHIRS row with that ending year when the labels
    differ. Missing CHIRS rows are counted apart from mismatches.
    """
    prepared, _conflicts = prepare_series(chirs_rows)
    public, public_rows_kept = _public_pairs(public_rows, geography)
    by_label, by_end = _chirs_index(prepared, geography)
    matched = 0
    mismatches = []
    missing = 0
    for key, published in public.items():
        found = by_label.get(key)
        if found is None and published["year_end"] is not None and _YEAR.match(published["year"]):
            found = by_end.get((key[0], published["year_end"]))
        if found is None:
            missing += 1
            continue
        if _same_value(published["value"], found["value"], published["suppressed"], found["suppressed"]):
            matched += 1
            continue
        mismatches.append({
            "indicator": published["name"],
            "year": published["year"],
            "published": None if published["suppressed"] else published["value"],
            "chirs": None if found["suppressed"] else found["value"],
            "published_suppressed": published["suppressed"],
            "chirs_suppressed": found["suppressed"],
        })
    compared = matched + len(mismatches)
    rate = (matched / compared) if compared else None
    return {
        "geography": geography,
        "public_rows": public_rows_kept,
        "unique_pairs": len(public),
        "compared": compared,
        "matched": matched,
        "match_rate": rate,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
        "missing_in_chirs": missing,
    }


def lineup_message(result):
    """One line for the build log."""
    if not result or result["compared"] == 0:
        missing = 0 if not result else result["missing_in_chirs"]
        rows = 0 if not result else result["public_rows"]
        return (
            f"Orange County lineup: compared 0 of {rows} reference_sql rows. "
            f"{missing} published indicator-years were not in the CHIRS extract."
        )
    rate = result["match_rate"] * 100
    return (
        f"Orange County lineup: {result['matched']}/{result['compared']} values match "
        f"({rate:.1f}%) across {result['public_rows']} reference_sql rows "
        f"({result['unique_pairs']} indicator-years). "
        f"Mismatches: {result['mismatch_count']}. "
        f"Not in CHIRS: {result['missing_in_chirs']}."
    )


def _year_for_chapter(label):
    text = str(label or "").strip()
    if text.isdigit() and len(text) == 4:
        return int(text)
    return text


def _comparison_label_for(point, payload):
    if not point or point[3] is None:
        return ""
    if point[5]:
        return geographies.STATE_LABEL
    return payload.get("comparison") or geographies.COMPARISON_LABEL


def _chapter_pair_from_indicator(indicator, payload, number):
    """Table and figure rows for one CHIRS indicator's latest year."""
    point = _latest(indicator.get("points") or []) or [None, "", None, None, 1, 0]
    suppressed = bool(point[4])
    value = None if suppressed else point[2]
    comparison = point[3]
    label = _comparison_label_for(point, payload)
    year = _year_for_chapter(point[1])
    name = indicator["name"]
    place = payload.get("place") or ""
    unit = indicator.get("unit") or ""
    source = indicator.get("source") or "NYS Community Health Indicator Reports"
    rating = indicator.get("reliability") or ("Suppress" if suppressed else "Not assessed")
    reason = indicator.get("reliability_reason") or ""
    base = {
        "indicator_name": name,
        "chapter": lhi_structure.CHAPTER_ID,
        "source": source,
        "year": year,
        "geography": place,
        "value": value,
        "comparison_value": comparison,
        "comparison_label": label,
        "unit": unit,
        "notes": "Suppressed (small count)." if suppressed else "",
        "caption": name,
        "alt_text": f"{name} for {place}, {point[1] or ''}.".strip(),
        "suppressed": suppressed,
        "subchapter": indicator.get("subchapter") or "",
        "subsection": indicator.get("subsection") or "",
        "reliability": rating,
        "reliability_reason": reason,
        "dataset": "chirs",
    }
    rows = []
    for kind in ("table", "figure"):
        item = dict(base)
        item["type"] = kind
        item["number"] = number
        rows.append(item)
    return rows


def _existing_chapter_groups(rows):
    grouped = {}
    order = []
    for row in rows:
        name = chapter_map.normalize_title(row.get("indicator_name"))
        key = name.casefold()
        if not key:
            continue
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(row)
    return grouped, order


def align_lhi_chapter(payload, json_dir=CHAPTER_JSON_DIR):
    """Make the static Leading health issues chapter match the place payload.

    The published county page is built from cha.indicators_public. That Orange
    County extract currently has 200 CHIRS titles. The place dashboard reads
    cha.chirs_statewide and has 210. Existing public rows stay, so the latest
    year, New York State comparison, and reliability badge do not change.
    A CHIRS title the public extract omitted is appended from the same place
    payload the dashboard uses.
    """
    if not payload:
        return {"wrote": False, "indicators": 0, "kept": 0, "added": 0, "missing": []}
    chapter = next(
        (item for item in payload.get("chapters") or [] if item.get("id") == lhi_structure.CHAPTER_ID),
        None,
    )
    indicators = list((chapter or {}).get("indicators") or [])
    if not indicators:
        return {"wrote": False, "indicators": 0, "kept": 0, "added": 0, "missing": []}

    json_dir = Path(json_dir)
    path = json_dir / LHI_CHAPTER_JSON
    existing = []
    if path.exists():
        loaded = json.loads(path.read_text(encoding="utf-8")) or []
        if isinstance(loaded, list):
            existing = loaded
    grouped, _order = _existing_chapter_groups(existing)

    ordered = sorted(
        indicators,
        key=lambda item: lhi_structure.sort_key(
            item.get("subchapter") or "",
            item.get("subsection") or "",
            0,
            item.get("name") or "",
        ),
    )
    rows = []
    kept = 0
    added = 0
    missing = []
    for number, indicator in enumerate(ordered, start=1):
        key = chapter_map.normalize_title(indicator.get("name")).casefold()
        current = grouped.get(key)
        if current:
            kept += 1
            for row in current:
                item = dict(row)
                item["number"] = number
                item["chapter"] = lhi_structure.CHAPTER_ID
                if indicator.get("subchapter"):
                    item["subchapter"] = indicator["subchapter"]
                if indicator.get("subsection"):
                    item["subsection"] = indicator["subsection"]
                rows.append(item)
            continue
        added += 1
        missing.append(indicator.get("name") or "")
        rows.extend(_chapter_pair_from_indicator(indicator, payload, number))

    json_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
    names = []
    seen = set()
    for row in rows:
        name = chapter_map.normalize_title(row.get("indicator_name"))
        key = name.casefold()
        if name and key not in seen:
            seen.add(key)
            names.append(name)
    return {
        "wrote": True,
        "path": str(path),
        "indicators": len(names),
        "kept": kept,
        "added": added,
        "missing": missing,
        "rows": len(rows),
    }


def payload_sizes(payloads):
    sizes = []
    for payload in payloads.values():
        encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        sizes.append(len(encoded))
    if not sizes:
        return {"places": 0, "bytes_min": 0, "bytes_max": 0, "bytes_total": 0}
    return {
        "places": len(sizes),
        "bytes_min": min(sizes),
        "bytes_max": max(sizes),
        "bytes_total": sum(sizes),
    }


def clear_places(directory=PLACES_DIR):
    directory = Path(directory)
    if not directory.exists():
        return
    for path in directory.glob("*.json"):
        path.unlink()


def write_places(result, directory=PLACES_DIR):
    """Write the index last, so a partial run does not advertise missing files."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    clear_places(directory)
    for slug, payload in result["payloads"].items():
        if not _SLUG.match(slug):
            raise ValueError(f"Refusing place file name {slug}")
        path = directory / f"{slug}.json"
        narrative_gen.attach_narratives(payload)
        path.write_text(
            json.dumps(payload, separators=(",", ":"), ensure_ascii=False),
            encoding="utf-8",
        )
    index_path = directory / "index.json"
    index_path.write_text(
        json.dumps(result["index"], separators=(",", ":"), ensure_ascii=False),
        encoding="utf-8",
    )
    return index_path


def _load_json(path):
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "rows" in data:
        return data["rows"]
    return data


def _warn(text):
    print(f"::warning::{text}")


def _print_result(result, lineup_result):
    sizes = payload_sizes(result["payloads"])
    print(
        f"Place payloads: {sizes['places']} places, "
        f"{sizes['bytes_total']} bytes total, "
        f"smallest {sizes['bytes_min']}, largest {sizes['bytes_max']}."
    )
    assignment = result["assignment"]
    print(
        f"Chapter map: {assignment['mapped']} indicators were in the lookup, "
        f"{assignment['keyword']} used the keyword fallback."
    )
    if assignment["keyword_titles"]:
        sample = ", ".join(assignment["keyword_titles"][:12])
        extra = len(assignment["keyword_titles"]) - 12
        suffix = f" (+{extra} more)" if extra > 0 else ""
        print(f"Keyword titles: {sample}{suffix}")
    for note in result.get("region_notes") or []:
        members = ", ".join(
            f"{member['county']} in {member['region'] or 'no region'}"
            for member in note["members"]
        )
        print(
            f"Combined county {note['place']}: {members}. "
            f"Using {note['region']}, from {note['from']}."
        )
    if result["conflicts"]:
        _warn(
            f"{len(result['conflicts'])} reversed geographies disagreed on a value. "
            "The alphabetical place name was kept."
        )
        for item in result["conflicts"][:8]:
            print(
                f"  {item['place']} | {item['indicator']} | {item['year']} | "
                f"kept {item['kept']} | dropped {item['dropped']}"
            )
    if result["omitted_places"]:
        print(f"Omitted {len(result['omitted_places'])} places that are not a county or region.")
    if lineup_result is not None:
        message = lineup_message(lineup_result)
        print(message)
        if lineup_result["compared"] == 0 or lineup_result["mismatch_count"]:
            _warn(message)
        for item in lineup_result["mismatches"][:15]:
            print(
                f"  {item['indicator']} | {item['year']} | "
                f"published={item['published']} | chirs={item['chirs']}"
            )


def _query(cfg, sql, params=None):
    import awswrangler as wr
    import boto3

    boto3.setup_default_session(region_name=cfg["aws_region"])
    kwargs = {
        "sql": sql,
        "database": "cha",
        "workgroup": cfg["athena_workgroup"],
        "ctas_approach": False,
    }
    if params is not None:
        kwargs["params"] = params
        kwargs["paramstyle"] = "qmark"
    return wr.athena.read_sql_query(**kwargs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from-csv", default=None, help="CHIRS rows from JSON instead of Athena")
    parser.add_argument("--public-json", default=None, help="reference_sql rows for the Orange County lineup")
    parser.add_argument("--out-dir", default=str(PLACES_DIR))
    parser.add_argument("--json-dir", default=str(CHAPTER_JSON_DIR), help="Chapter JSON directory to align")
    parser.add_argument("--geography", default=None, help="County name for the lineup (default county.name)")
    parser.add_argument(
        "--skip-chapter-align",
        action="store_true",
        help="Write place files only. Do not rewrite the Leading health issues chapter JSON.",
    )
    args = parser.parse_args(argv)

    if args.from_csv and not Path(args.from_csv).exists():
        print(f"No CHIRS fixture at {args.from_csv}")
        return 1

    geography = args.geography
    if not geography:
        try:
            import yaml
            config = yaml.safe_load(pipeline_config.CONFIG.read_text(encoding="utf-8")) or {}
            geography = " ".join(str((config.get("county") or {}).get("name") or "").split())
        except Exception:
            geography = ""
    geography = geography or "Orange County"

    out_dir = Path(args.out_dir)
    try:
        if args.from_csv:
            series = _load_json(args.from_csv)
            public = _load_json(args.public_json) if args.public_json else None
        else:
            cfg = pipeline_config.load()
            series = _query(cfg, SERIES_SQL)
            public = None
            try:
                public = _query(cfg, LINEUP_SQL, params=[cfg["client_id"]])
            except Exception as exc:
                from coverage_report import safe_error
                _warn(
                    "Orange County lineup was not run. "
                    f"{safe_error(exc)} Place files will still be written."
                )
        result = build(series, geography)
        lineup_result = lineup(series, public, geography) if public is not None else None
        write_places(result, out_dir)
    except Exception as exc:
        from coverage_report import safe_error
        clear_places(out_dir)
        _warn(
            "CHIRS place files were not written. "
            f"{safe_error(exc)} The published county pages are unchanged."
        )
        return 0

    _print_result(result, lineup_result)
    if not args.skip_chapter_align:
        try:
            slug = place_slug(geography)
            align_result = align_lhi_chapter(result["payloads"].get(slug), args.json_dir)
        except Exception as exc:
            from coverage_report import safe_error
            _warn(
                "Leading health issues chapter was not aligned with the CHIRS place payload. "
                f"{safe_error(exc)}"
            )
            align_result = None
        if align_result and align_result.get("wrote"):
            print(
                f"Leading health issues chapter: {align_result['indicators']} indicators "
                f"({align_result['kept']} kept from the county extract, "
                f"{align_result['added']} added from CHIRS)."
            )
            if align_result["missing"]:
                print("Added from CHIRS: " + "; ".join(align_result["missing"]))
        else:
            _warn(
                "Leading health issues chapter was not aligned with the CHIRS place payload."
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
