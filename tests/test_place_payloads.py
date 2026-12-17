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
        self.assertEqual(place_payloads.canonical_geography("Hamilton/Essex"), "Essex/Hamilton")
        self.assertEqual(place_payloads.canonical_geography("Essex/Hamilton"), "Essex/Hamilton")
        self.assertEqual(
            place_payloads.place_identity("Hamilton County/Essex County"),
            place_payloads.place_identity("Essex/Hamilton"),
        )
        result = _built()
        names = [place["name"] for place in result["index"]["places"]]
        self.assertIn("Essex/Hamilton", names)
        self.assertNotIn("Hamilton/Essex", names)
        self.assertEqual(names.count("Essex/Hamilton"), 1)
        payload = result["payloads"]["essex-hamilton"]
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
        self.assertEqual(by_name["Essex/Hamilton"]["region"], "")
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
            {"slug": "essex-hamilton", "name": "Essex/Hamilton", "kind": "county", "region": ""},
            {"slug": "western-region", "name": "Western Region", "kind": "region", "region": "Western"},
        ]
        lists = place_payloads.dropdown_lists(places)
        self.assertEqual(
            [place["name"] for place in lists["county"]],
            ["Albany County", "Essex/Hamilton", "Orange County", "Ulster County"],
        )
        self.assertEqual(
            [place["name"] for place in lists["region"]],
            ["Mid-Hudson Region", "Western Region"],
        )
        self.assertEqual(
            [group["label"] for group in lists["all"]],
            ["Capital Region", "Mid-Hudson Region", "Western Region", "Other"],
        )
        mid = lists["all"][1]["options"]
        self.assertEqual(
            [place["name"] for place in mid],
            ["Mid-Hudson Region", "Orange County", "Ulster County"],
        )
        self.assertEqual(lists["all"][0]["options"][0]["name"], "Albany County")
        self.assertEqual(lists["all"][-1]["options"][0]["name"], "Essex/Hamilton")

    def test_built_index_dropdown_uses_chirs_regions(self):
        lists = _built()["index"]["dropdown"]
        labels = [group["label"] for group in lists["all"]]
        self.assertEqual(labels, ["Capital Region", "Mid-Hudson Region", "Other"])
        mid = next(group for group in lists["all"] if group["label"] == "Mid-Hudson Region")
        self.assertEqual(
            [place["name"] for place in mid["options"]],
            ["Mid-Hudson Region", "Orange County"],
        )
        self.assertEqual(
            [place["name"] for place in lists["county"]],
            ["Albany County", "Essex/Hamilton", "Orange County"],
        )
        self.assertEqual([place["name"] for place in lists["region"]], ["Mid-Hudson Region"])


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
