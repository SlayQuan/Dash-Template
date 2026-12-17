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
        self.assertNotIn("rate_percent", json.dumps(orange))
        self.assertNotIn("data_notes", json.dumps(orange))
        self.assertNotIn("extract_month", json.dumps(orange))
        sizes = place_payloads.payload_sizes(_built()["payloads"])
        self.assertGreaterEqual(sizes["places"], 4)
        self.assertLess(sizes["bytes_max"], 20000)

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


class ShellTests(unittest.TestCase):
    def test_shell_is_absent_without_an_index_and_present_with_one(self):
        self.assertEqual(place_flow.markup(index_path=ROOT / "assets" / "places" / "missing-index.json"), "")
        path = FIXTURES / "chirs_series_sample.json"
        html = place_flow.markup(index_path=path)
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
