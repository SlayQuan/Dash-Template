"""Place payloads, geography dedupe, chapter mapping, and the Orange County lineup.

Run: python -m unittest tests.test_place_payloads
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import chapter_map  # noqa: E402
import place_flow  # noqa: E402
import place_payloads  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SERIES = json.loads((FIXTURES / "chirs_series_sample.json").read_text(encoding="utf-8"))
PUBLIC = json.loads((FIXTURES / "orange_reference_sql_sample.json").read_text(encoding="utf-8"))


def _built():
    return place_payloads.build(SERIES, "Orange County")


class DedupeTests(unittest.TestCase):
    def test_reversed_names_collapse_and_keep_the_alphabetical_value(self):
        for raw in (
            "Hamilton/Essex",
            "Essex/Hamilton",
            "Essex County/Hamilton",
            "Hamilton County/Essex County",
            "Essex/Hamilton County",
        ):
            self.assertEqual(place_payloads.canonical_geography(raw), "Essex/Hamilton County")
        self.assertEqual(
            place_payloads.place_identity("Hamilton County/Essex County"),
            place_payloads.place_identity("Essex/Hamilton"),
        )
        result = _built()
        names = [place["name"] for place in result["index"]["places"]]
        self.assertIn("Essex/Hamilton County", names)
        self.assertNotIn("Hamilton/Essex", names)
        self.assertNotIn("Essex/Hamilton", names)
        self.assertEqual(names.count("Essex/Hamilton County"), 1)
        self.assertNotIn("essex-hamilton", result["payloads"])
        payload = result["payloads"]["essex-hamilton-county"]
        self.assertEqual(payload["kind"], "county")
        population = next(
            item for chapter in payload["chapters"] for item in chapter["indicators"]
            if item["name"] == "Total population"
        )
        by_year = {point[1]: point[2] for point in population["points"]}
        self.assertEqual(by_year["2022"], 100)
        self.assertEqual(by_year["2023"], 110)
        self.assertTrue(result["conflicts"])
        self.assertEqual(result["conflicts"][0]["kept"], 100)
        self.assertEqual(result["conflicts"][0]["dropped"], 999)

    def test_state_comparison_is_not_a_place(self):
        names = [place["name"] for place in _built()["index"]["places"]]
        self.assertNotIn("New York State excluding NYC", names)
        self.assertNotIn("New York State", names)


class PayloadTests(unittest.TestCase):
    def test_every_year_is_kept_and_the_comparison_uses_that_year(self):
        orange = _built()["payloads"]["orange-county"]
        smoke = next(
            item for chapter in orange["chapters"] for item in chapter["indicators"]
            if item["name"] == "Percentage of adults who smoke"
        )
        by_year = {point[0]: point for point in smoke["points"]}
        self.assertEqual(set(by_year), {2021, 2022})
        self.assertEqual(by_year[2021][2], 18)
        self.assertEqual(by_year[2021][3], 13)
        self.assertEqual(by_year[2022][2], 16.4)
        self.assertEqual(by_year[2022][3], 12.1)
        self.assertNotEqual(by_year[2021][3], 99)
        self.assertEqual(smoke["trend"]["years"], 2)
        self.assertEqual(smoke["trend"]["first"], "2021")
        self.assertEqual(smoke["trend"]["last"], "2022")
        self.assertEqual(smoke["reliability"], "Not assessed")
        self.assertNotIn("rate_percent", json.dumps(orange))
        self.assertNotIn("data_notes", json.dumps(orange))
        self.assertNotIn("extract_month", json.dumps(orange))
        sizes = place_payloads.payload_sizes(_built()["payloads"])
        self.assertGreaterEqual(sizes["places"], 4)
        self.assertLess(sizes["bytes_max"], 20000)
        self.assertIn("year_end", place_payloads.SERIES_SQL)
        self.assertNotIn("PARTITION BY indicator_name, geography\n", place_payloads.SERIES_SQL)

    def test_chapters_follow_the_map_and_demographics_keywords(self):
        orange = _built()["payloads"]["orange-county"]
        found = {}
        for chapter in orange["chapters"]:
            for item in chapter["indicators"]:
                found[item["name"]] = chapter["id"]
        self.assertEqual(found["Total population"], "05-demographics")
        self.assertEqual(found["Percentage of population that is Hispanic"], "05-demographics")
        self.assertEqual(found["Age-adjusted total mortality rate per 100,000"], "06-mortality")
        self.assertEqual(found["Percentage of population in poverty"], "07-sdoh")
        self.assertEqual(
            found["Age-adjusted cardiovascular disease hospitalization rate per 10,000"],
            "08-leading-health-issues",
        )
        self.assertEqual(found["Percentage of adults who smoke"], "09-health-behaviors")
        self.assertEqual(
            [chapter["id"] for chapter in orange["chapters"][:5]],
            [item[0] for item in place_payloads.CHAPTERS],
        )
        glance = {card["chapter"]: card["name"] for card in orange["glance"]}
        self.assertEqual(glance["06-mortality"], "Age-adjusted total mortality rate per 100,000")
        self.assertNotIn("05-demographics", glance)
        self.assertIn("latest year", orange["glance_note"])

    def test_index_lists_counties_and_regions(self):
        index = _built()["index"]["places"]
        by_name = {place["name"]: place for place in index}
        self.assertEqual(by_name["Orange County"]["slug"], "orange-county")
        self.assertEqual(by_name["Orange County"]["kind"], "county")
        self.assertEqual(by_name["Orange County"]["region"], "Mid-Hudson")
        self.assertEqual(by_name["Albany County"]["kind"], "county")
        self.assertEqual(by_name["Albany County"]["region"], "Capital Region")
        combined = by_name["Essex/Hamilton County"]
        self.assertEqual(combined["region"], "")
        self.assertEqual(combined["slug"], "essex-hamilton-county")
        self.assertIn("essex-hamilton", combined["aliases"])
        self.assertIn("hamilton-essex", combined["aliases"])
        self.assertNotIn("essex-hamilton-county", combined["aliases"])
        self.assertIn("Hamilton/Essex", combined["spellings"])
        self.assertEqual(by_name["Mid-Hudson Region"]["slug"], "mid-hudson-region")
        self.assertEqual(by_name["Mid-Hudson Region"]["kind"], "region")
        self.assertEqual(by_name["Mid-Hudson Region"]["region"], "Mid-Hudson")
        kinds = [place["kind"] for place in index]
        self.assertLess(kinds.index("county"), kinds.index("region"))


class DropdownTests(unittest.TestCase):
    def test_groups_follow_the_region_field_and_sort(self):
        places = [
            {"slug": "orange-county", "name": "Orange County", "kind": "county", "region": "Mid-Hudson"},
            {"slug": "ulster-county", "name": "Ulster County", "kind": "county", "region": "Mid-Hudson"},
            {"slug": "mid-hudson-region", "name": "Mid-Hudson Region", "kind": "region", "region": "Mid-Hudson"},
            {"slug": "albany-county", "name": "Albany County", "kind": "county", "region": "Capital Region"},
            {"slug": "capital-region", "name": "Capital Region", "kind": "region", "region": "Capital Region"},
            {"slug": "essex-hamilton-county", "name": "Essex/Hamilton County", "kind": "county", "region": ""},
            {"slug": "lewis-st-lawrence-county", "name": "Lewis/St. Lawrence County", "kind": "county", "region": "Lewis/St. Lawrence County"},
            {"slug": "western-region", "name": "Western Region", "kind": "region", "region": "Western"},
        ]
        lists = place_payloads.dropdown_lists(places)
        self.assertEqual(
            [place["name"] for place in lists["county"]],
            ["Albany County", "Essex/Hamilton County", "Lewis/St. Lawrence County", "Orange County", "Ulster County"],
        )
        self.assertEqual(
            [place["name"] for place in lists["region"]],
            ["Capital Region", "Mid-Hudson Region", "Western Region"],
        )
        self.assertEqual(
            [group["label"] for group in lists["all"]],
            ["Capital Region", "Mid-Hudson Region", "Western Region", "Other"],
        )
        self.assertTrue(all("/" not in group["label"] for group in lists["all"]))
        mid = next(group for group in lists["all"] if group["label"] == "Mid-Hudson Region")
        self.assertEqual(
            [place["name"] for place in mid["options"]],
            ["Mid-Hudson Region", "Orange County", "Ulster County"],
        )
        capital = next(group for group in lists["all"] if group["label"] == "Capital Region")
        self.assertEqual(
            [place["name"] for place in capital["options"]],
            ["Capital Region", "Albany County"],
        )
        self.assertEqual(
            [place["name"] for place in lists["all"][-1]["options"]],
            ["Essex/Hamilton County", "Lewis/St. Lawrence County"],
        )

    def test_built_index_dropdown_uses_chirs_regions(self):
        lists = _built()["index"]["dropdown"]
        labels = [group["label"] for group in lists["all"]]
        self.assertEqual(labels, ["Capital Region", "Mid-Hudson Region", "Other"])
        self.assertTrue(all("/" not in label for label in labels))
        mid = next(group for group in lists["all"] if group["label"] == "Mid-Hudson Region")
        self.assertEqual(
            [place["name"] for place in mid["options"]],
            ["Mid-Hudson Region", "Orange County"],
        )
        capital = next(group for group in lists["all"] if group["label"] == "Capital Region")
        self.assertEqual(
            [place["name"] for place in capital["options"]],
            ["Capital Region", "Albany County"],
        )
        other = next(group for group in lists["all"] if group["label"] == "Other")
        self.assertEqual([place["name"] for place in other["options"]], ["Essex/Hamilton County"])
        self.assertEqual(
            [place["name"] for place in lists["county"]],
            ["Albany County", "Essex/Hamilton County", "Orange County"],
        )
        self.assertEqual(
            [place["name"] for place in lists["region"]],
            ["Capital Region", "Mid-Hudson Region"],
        )


class CombinedCountyGroupTests(unittest.TestCase):
    """Eleven region places, and combined counties filed under member regions."""

    REGIONS = (
        "Capital Region",
        "Central New York",
        "Finger Lakes",
        "Long Island",
        "Mid-Hudson",
        "Mohawk Valley",
        "New York City",
        "North Country",
        "Southern Tier",
        "Tug Hill Seaway",
        "Western New York",
    )

    def _row(self, geography, row_type, region, value=1):
        return {
            "indicator_name": "Total population",
            "topic_area": "Health Status and Social Determinants of Health",
            "geography": geography,
            "geography_row_type": row_type,
            "dsrip_region": region,
            "year": "2022",
            "year_end": 2022,
            "single_year": 0,
            "value": value,
            "unit": "Population",
            "suppressed": False,
        }

    def _rows(self):
        rows = [
            self._row(name, "region", name)
            for name in self.REGIONS
        ]
        members = {
            "Essex County": "North Country",
            "Hamilton County": "North Country",
            "Lewis County": "North Country",
            "St. Lawrence County": "North Country",
            "Schuyler County": "Finger Lakes",
            "Yates County": "Southern Tier",
        }
        for name, region in members.items():
            rows.append(self._row(name, "county", region))
        variants = [
            "Essex/Hamilton",
            "Hamilton/Essex",
            "Essex County/Hamilton",
            "Essex/Hamilton County",
            "Lewis/St. Lawrence County",
            "St. Lawrence/Lewis",
            "Lewis County/St. Lawrence County",
            "Schuyler/Yates",
            "Yates County/Schuyler County",
            "Yates/Schuyler County",
        ]
        for name in variants:
            rows.append(self._row(name, "county", name, value=5))
        return rows

    def test_all_view_has_eleven_region_groups_and_one_combined_place(self):
        result = place_payloads.build(self._rows(), "Orange County")
        index = result["index"]["places"]
        by_name = {place["name"]: place for place in index}
        names = [place["name"] for place in index]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(index), len({place["slug"] for place in index}))
        self.assertEqual(len(index), 11 + 6 + 3)

        for label in (
            "Essex/Hamilton County",
            "Lewis/St. Lawrence County",
            "Schuyler/Yates County",
        ):
            self.assertEqual(names.count(label), 1)
            self.assertEqual(by_name[label]["kind"], "county")
            self.assertNotIn(label, result["payloads"])

        essex = by_name["Essex/Hamilton County"]
        self.assertEqual(essex["slug"], "essex-hamilton-county")
        self.assertEqual(essex["region"], "North Country")
        for alias in ("essex-hamilton", "hamilton-essex", "essex-county-hamilton"):
            self.assertIn(alias, essex["aliases"])
        self.assertNotIn("essex-hamilton-county", essex["aliases"])
        self.assertIn("Essex County/Hamilton", essex["spellings"])
        self.assertIn("Hamilton/Essex", essex["spellings"])
        self.assertEqual(result["payloads"]["essex-hamilton-county"]["place"], "Essex/Hamilton County")
        self.assertEqual(result["payloads"]["essex-hamilton-county"]["region"], "North Country")

        lewis = by_name["Lewis/St. Lawrence County"]
        self.assertEqual(lewis["region"], "North Country")
        self.assertIn("st-lawrence-lewis", lewis["aliases"])
        self.assertIn("lewis-st-lawrence", lewis["aliases"])

        split = by_name["Schuyler/Yates County"]
        self.assertEqual(split["region"], "Finger Lakes")
        self.assertEqual(len(result["region_notes"]), 1)
        note = result["region_notes"][0]
        self.assertEqual(note["place"], "Schuyler/Yates County")
        self.assertEqual(note["region"], "Finger Lakes")
        self.assertEqual(note["from"], "Schuyler")
        self.assertEqual(
            {member["county"]: member["region"] for member in note["members"]},
            {"Schuyler": "Finger Lakes", "Yates": "Southern Tier"},
        )

        lists = result["index"]["dropdown"]
        groups = lists["all"]
        labels = [group["label"] for group in groups]
        self.assertEqual(len(groups), 11)
        self.assertEqual(labels, sorted(self.REGIONS, key=str.casefold))
        self.assertNotIn("Other", labels)
        self.assertTrue(all("/" not in label for label in labels))
        option_names = [option["name"] for group in groups for option in group["options"]]
        self.assertEqual(len(option_names), len(set(option_names)))

        def group_named(label):
            return next(group for group in groups if group["label"] == label)

        north = [option["name"] for option in group_named("North Country")["options"]]
        self.assertEqual(north[0], "North Country")
        self.assertEqual(
            north[1:],
            [
                "Essex County",
                "Essex/Hamilton County",
                "Hamilton County",
                "Lewis County",
                "Lewis/St. Lawrence County",
                "St. Lawrence County",
            ],
        )
        finger = [option["name"] for option in group_named("Finger Lakes")["options"]]
        self.assertEqual(finger, ["Finger Lakes", "Schuyler County", "Schuyler/Yates County"])
        southern = [option["name"] for option in group_named("Southern Tier")["options"]]
        self.assertEqual(southern, ["Southern Tier", "Yates County"])
        for group in groups:
            self.assertEqual(group["options"][0]["name"], group["label"])


class LineupTests(unittest.TestCase):
    def test_orange_county_match_rate_warns_and_does_not_fail(self):
        result = place_payloads.lineup(SERIES, PUBLIC, "Orange County")
        self.assertEqual(result["public_rows"], 7)
        self.assertEqual(result["unique_pairs"], 5)
        self.assertEqual(result["compared"], 4)
        self.assertEqual(result["matched"], 3)
        self.assertEqual(result["mismatch_count"], 1)
        self.assertEqual(result["missing_in_chirs"], 1)
        self.assertAlmostEqual(result["match_rate"], 0.75)
        self.assertEqual(result["mismatches"][0]["indicator"], "Percentage of population in poverty")
        self.assertEqual(result["mismatches"][0]["published"], 13.5)
        self.assertEqual(result["mismatches"][0]["chirs"], 12)
        message = place_payloads.lineup_message(result)
        self.assertIn("3/4", message)
        self.assertIn("75.0%", message)
        self.assertIn("reference_sql", message)

    def test_keyword_puts_an_unmapped_demographic_title_in_demographics(self):
        topic = "Health Status and Social Determinants of Health"
        self.assertEqual(
            chapter_map.keyword_chapter("Percentage of population that is Hispanic", topic),
            "05-demographics",
        )
        self.assertEqual(
            chapter_map.keyword_chapter("Percentage of population in poverty", topic),
            "07-sdoh",
        )
        self.assertEqual(
            chapter_map.keyword_chapter(
                "Percentage of population aged 25 years and older with less than a high school degree",
                topic,
            ),
            "07-sdoh",
        )
        view = (ROOT / "pipeline" / "sql" / "08_create_chirs_statewide_view.sql").read_text(encoding="utf-8")
        self.assertIn("05-demographics", view)
        self.assertNotIn("drop table", view.lower())


class TrendUiTests(unittest.TestCase):
    def test_dashboard_script_draws_a_toggleable_comparison_trend(self):
        script = (ROOT / "assets" / "js" / "place-flow.js").read_text(encoding="utf-8")
        self.assertIn("Trend over time", script)
        self.assertIn("Latest year", script)
        self.assertIn("cha-chart-toggle", script)
        self.assertIn("trendSpec", script)
        self.assertIn("comparisonValues", script)
        self.assertIn('dash: "dash"', script)
        self.assertIn("reliabilityBadge", script)
        self.assertIn("cha-headline", script)
        self.assertIn("yearsTable(place, payload, indicator)", script)
        self.assertIn("paintCharts", script)
        self.assertIn("cha-place-v2:", script)
        charts = (ROOT / "assets" / "js" / "cha-charts.js").read_text(encoding="utf-8")
        self.assertIn('trace.type === "scatter"', charts)
        self.assertIn("export function loadPlotly", charts)
        self.assertIn("svg.cha-trend-fallback", charts)
        self.assertIn("cha-trend-fallback", script)
        css = (ROOT / "theme" / "extras.css").read_text(encoding="utf-8")
        self.assertIn(".cha-chart-toggle", css)
        self.assertIn(".cha-trend-plot", css)
        self.assertIn(".cha-headline", css)


class ChapterAlignTests(unittest.TestCase):
    MISSING = (
        "Teen fertility rate per 1,000 (births to mothers aged 10-14 years/female population aged 10-14 years)",
        "Maternal mortality rate per 100,000 live births",
        "Otitis media hospitalization rate per 10,000 - Aged 0-4 years",
        "Chlamydia case rate per 100,000 females - Aged 15-19 years",
        "Chlamydia case rate per 100,000 females - Aged 15-44 years",
        "Chlamydia case rate per 100,000 females - Aged 20-24 years",
        "Acute hepatitis B incidence per 100,000",
        "Meningococcal incidence per 100,000",
        "Mumps incidence per 100,000",
        "Incidence of malignant mesothelioma per 100,000 persons aged 15 years and older",
    )

    def _map_lhi_rows(self):
        import csv
        path = ROOT / "data" / "indicator-chapter-map.csv"
        with path.open(newline="", encoding="utf-8") as handle:
            return [
                row for row in csv.DictReader(handle)
                if row["chapter"] == "08-leading-health-issues"
                and not str(row.get("review_reason") or "").startswith("New public-source")
            ]

    def _payload_from_map(self):
        indicators = []
        for index, row in enumerate(self._map_lhi_rows()):
            title = row["indicator_title"]
            suppressed = title in {
                "Otitis media hospitalization rate per 10,000 - Aged 0-4 years",
                "Incidence of malignant mesothelioma per 100,000 persons aged 15 years and older",
            }
            indicators.append({
                "name": title,
                "unit": "per 100,000",
                "source": "NYS Community Health Indicator Reports",
                "subchapter": row["subchapter"],
                "subsection": row["subsection"],
                "reliability": "Suppress" if suppressed else "Not assessed",
                "points": [
                    [2021, "2021", None if suppressed else 10 + index, 9.5, 1 if suppressed else 0, 0],
                    [2022, "2022", None if suppressed else 11 + index, 9.8, 1 if suppressed else 0, 0],
                ],
            })
        return {
            "place": "Orange County",
            "slug": "orange-county",
            "comparison": "New York State excluding NYC",
            "chapters": [{
                "id": "08-leading-health-issues",
                "indicators": indicators,
            }],
        }

    def _public_row(self, title, number, kind):
        return {
            "indicator_name": title,
            "chapter": "08-leading-health-issues",
            "type": kind,
            "number": number,
            "source": "County extract",
            "year": 2022,
            "geography": "Orange County",
            "value": 12.0,
            "comparison_value": 10.0,
            "comparison_label": "New York State",
            "unit": "per 100,000",
            "notes": "",
            "caption": title,
            "alt_text": title,
            "suppressed": False,
            "reliability": "Not assessed",
            "reliability_reason": "No event count, standard error, or confidence interval was available to rate this estimate.",
            "subchapter": "Cancer",
            "subsection": "Incidence",
        }

    def test_static_chapter_gains_the_ten_missing_chirs_indicators(self):
        payload = self._payload_from_map()
        self.assertEqual(len(payload["chapters"][0]["indicators"]), 210)
        existing = []
        number = 1
        missing = {name.casefold() for name in self.MISSING}
        for indicator in payload["chapters"][0]["indicators"]:
            if indicator["name"].casefold() in missing:
                continue
            existing.append(self._public_row(indicator["name"], number, "table"))
            existing.append(self._public_row(indicator["name"], number, "figure"))
            number += 1
        self.assertEqual(number - 1, 200)

        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "08-leading-health-issues.json"
            path.write_text(json.dumps(existing), encoding="utf-8")
            result = place_payloads.align_lhi_chapter(payload, tmp)
            written = json.loads(path.read_text(encoding="utf-8"))

        names = []
        seen = set()
        for row in written:
            key = row["indicator_name"].casefold()
            if key not in seen:
                seen.add(key)
                names.append(row["indicator_name"])
        self.assertTrue(result["wrote"])
        self.assertEqual(result["kept"], 200)
        self.assertEqual(result["added"], 10)
        self.assertEqual(result["indicators"], 210)
        self.assertEqual(len(names), 210)
        self.assertEqual(sorted(result["missing"]), sorted(self.MISSING))
        kept = next(row for row in written if row["indicator_name"] == names[0] and row["type"] == "figure")
        self.assertEqual(kept["comparison_label"], "New York State")
        self.assertEqual(kept["reliability"], "Not assessed")
        added = next(
            row for row in written
            if row["indicator_name"] == "Maternal mortality rate per 100,000 live births"
            and row["type"] == "figure"
        )
        self.assertEqual(added["comparison_label"], "New York State excluding NYC")
        self.assertEqual(added["year"], 2022)
        self.assertEqual(added["dataset"], "chirs")
        figures = [row for row in written if row["type"] == "figure"]
        tables = [row for row in written if row["type"] == "table"]
        self.assertEqual(len(figures), 210)
        self.assertEqual(len(tables), 210)
        self.assertEqual([row["number"] for row in figures], list(range(1, 211)))

    def test_aligned_chapter_renderer_counts_210_indicators(self):
        import render_helpers
        from unittest.mock import patch

        payload = self._payload_from_map()
        existing = []
        number = 1
        missing = {name.casefold() for name in self.MISSING}
        for indicator in payload["chapters"][0]["indicators"]:
            if indicator["name"].casefold() in missing:
                continue
            row = self._public_row(indicator["name"], number, "figure")
            row["subchapter"] = indicator["subchapter"]
            row["subsection"] = indicator["subsection"]
            existing.append(row)
            table = dict(row)
            table["type"] = "table"
            existing.append(table)
            number += 1

        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "08-leading-health-issues.json").write_text(json.dumps(existing), encoding="utf-8")
            place_payloads.align_lhi_chapter(payload, tmp)
            aligned = json.loads(Path(tmp, "08-leading-health-issues.json").read_text(encoding="utf-8"))

        with patch.object(render_helpers, "load", return_value=aligned):
            html = render_helpers.render_chapter("08-leading-health-issues")
        self.assertIn("The chapter holds 210 indicators", html)
        self.assertIn("Maternal mortality rate per 100,000 live births", html)
        self.assertIn("55 indicators", html)
        self.assertIn("27 indicators", html)
        self.assertIn("4 indicators", html)
        self.assertEqual(html.count('class="cha-indicator"'), 210)
        self.assertIn("cha-badge", html)
        self.assertIn("cha-table", html)
        self.assertIn("Not assessed", html)


class ShellTests(unittest.TestCase):
    def test_shell_is_absent_without_an_index_and_present_with_one(self):
        self.assertEqual(place_flow.markup(index_path=ROOT / "assets" / "places" / "missing-index.json"), "")
        path = FIXTURES / "chirs_series_sample.json"
        html = place_flow.markup(index_path=path)
        self.assertIn("cha-place-v2:", html)
        self.assertIn("Trend over time", html)
        self.assertIn('role="combobox"', html)
        self.assertIn('aria-autocomplete="list"', html)
        self.assertIn('role="listbox"', html)
        self.assertIn('role="radiogroup"', html)
        self.assertIn('aria-live="polite"', html)
        self.assertIn("Pulling indicators", html)
        self.assertIn("Building charts", html)
        self.assertIn("Writing at-a-glance", html)
        self.assertIn(">Next<", html)
        self.assertIn('for="cha-place-select"', html)
        self.assertIn(">Choose from the list<", html)
        self.assertIn("<select", html)
        self.assertNotIn("    <", html)

    def test_publish_does_not_fail_the_site_when_payloads_fail(self):
        text = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
        before, _after = text.split("python scripts/place_payloads.py", 1)
        step = before.rsplit("- name:", 1)[-1]
        self.assertIn("continue-on-error: true", step)


if __name__ == "__main__":
    unittest.main()
