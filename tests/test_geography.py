"""Geography keys, the statewide menu, and the public-view fallback.

Run: python -m unittest tests.test_geography
"""

import json
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import convert  # noqa: E402
import fetch_from_athena  # noqa: E402
import geographies  # noqa: E402
import render_helpers  # noqa: E402
import site_plan  # noqa: E402


def _indicator(**kwargs):
    base = {
        "indicator_name": "Percentage of adults who smoke",
        "chapter": "09-health-behaviors",
        "type": "figure",
        "number": 1,
        "source": "NYS Community Health Indicator Reports",
        "year": "2022",
        "geography": "Orange County",
        "value": 16.4,
        "comparison_value": None,
        "comparison_label": None,
        "unit": "percent",
        "notes": "",
        "caption": "",
        "alt_text": "",
    }
    base.update(kwargs)
    return base


def _chirs(**kwargs):
    base = {
        "indicator_name": "Percentage of adults who smoke",
        "geography": "Orange County",
        "geography_row_type": "county",
        "dsrip_region": "Mid-Hudson",
        "year": "2022",
        "year_end": 2022,
        "value": 16.4,
        "unit": "percent",
        "suppressed": False,
        "source": "NYS Community Health Indicator Reports",
        "chapter": "09-health-behaviors",
        "topic_area": "Tobacco and Alcohol Use Indicators",
    }
    base.update(kwargs)
    return base


class UniquenessTests(unittest.TestCase):
    def test_same_number_in_two_counties_is_not_a_duplicate(self):
        frame = pd.DataFrame([
            _indicator(geography="Orange County", number=1),
            _indicator(geography="Albany County", number=1),
        ])
        self.assertEqual(convert.validate(frame), [])

    def test_same_number_twice_in_one_county_is_a_duplicate(self):
        frame = pd.DataFrame([
            _indicator(geography="Orange County", number=1),
            _indicator(geography="Orange County", number=1, indicator_name="A second rate"),
        ])
        problems = convert.validate(frame)
        self.assertTrue(any("duplicate" in item and "Orange County" in item for item in problems))

    def test_chapter_numbers_restart_for_each_geography(self):
        import chapter_map
        rows = chapter_map.assign_rows([
            _indicator(indicator_name="Total population", geography="Orange County", unit="Population", value=1),
            _indicator(indicator_name="Total population", geography="Albany County", unit="Population", value=2),
        ])
        numbers = {(row["geography"], row["number"]) for row in rows}
        self.assertIn(("Orange County", 1), numbers)
        self.assertIn(("Albany County", 1), numbers)

    def test_plan_numbers_restart_for_each_geography(self):
        name = "Percentage of adults who smoke"
        plan = {
            "chapters": [{
                "chapter_id": "health-behaviors",
                "order": 1,
                "title": "Health behaviors",
                "categories": [{"category_id": "tobacco", "title": "Tobacco"}],
            }],
            "assignments": [{
                "indicator_id": site_plan.indicator_id(name),
                "chapter_id": "health-behaviors",
                "category_id": "tobacco",
            }],
            "unassigned": [],
        }
        rows = [
            _indicator(indicator_name=name, geography="Orange County"),
            _indicator(indicator_name=name, geography="Albany County"),
        ]
        out, _report = site_plan.apply_plan(rows, plan)
        self.assertEqual(sorted(row["number"] for row in out), [1, 1])
        self.assertEqual({row["geography"] for row in out}, {"Orange County", "Albany County"})


class AggregateTests(unittest.TestCase):
    def test_latest_year_keeps_each_county(self):
        latest = geographies.aggregate_latest([
            _chirs(year="2020", year_end=2020, value=20),
            _chirs(year="2022", year_end=2022, value=16.4),
            _chirs(geography="Albany County", year="2021", year_end=2021, value=15),
        ])
        by_place = {row["geography"]: row["value"] for row in latest}
        self.assertEqual(set(by_place), {"Orange County", "Albany County"})
        self.assertEqual(by_place["Orange County"], 16.4)
        self.assertEqual(by_place["Albany County"], 15)

    def test_single_year_beats_a_span_ending_the_same_year(self):
        latest = geographies.aggregate_latest([
            _chirs(year="2020-2022", year_end=2022, value=18, single_year=False),
            _chirs(year="2022", year_end=2022, value=16.4, single_year=True),
        ])
        self.assertEqual(len(latest), 1)
        self.assertEqual(latest[0]["year"], "2022")
        self.assertEqual(latest[0]["value"], 16.4)

    def test_comparison_uses_the_same_year_not_the_state_latest(self):
        prepared = geographies.prepare_statewide([
            _chirs(year="2022", year_end=2022, value=16.4),
            _chirs(
                geography="New York State excluding NYC",
                geography_row_type="state_excluding_nyc_average",
                year="2023",
                year_end=2023,
                value=99,
            ),
            _chirs(
                geography="New York State excluding NYC",
                geography_row_type="state_excluding_nyc_average",
                year="2022",
                year_end=2022,
                value=12.1,
            ),
            _chirs(
                geography="New York State",
                geography_row_type="state",
                year="2022",
                year_end=2022,
                value=11,
            ),
        ])
        self.assertEqual(len(prepared), 1)
        self.assertEqual(prepared[0]["geography"], "Orange County")
        self.assertEqual(prepared[0]["comparison_value"], 12.1)
        self.assertEqual(prepared[0]["comparison_label"], "New York State excluding NYC")

    def test_state_total_is_used_only_when_excluding_nyc_is_missing(self):
        prepared = geographies.prepare_statewide([
            _chirs(year="2022", year_end=2022, value=16.4),
            _chirs(
                geography="New York State",
                geography_row_type="state",
                year="2022",
                year_end=2022,
                value=11,
            ),
        ])
        self.assertEqual(prepared[0]["comparison_value"], 11)
        self.assertEqual(prepared[0]["comparison_label"], "New York State")


class MenuTests(unittest.TestCase):
    def _sample(self):
        return [
            _chirs(),
            _chirs(geography="Albany County", dsrip_region="Capital Region", value=15),
            _chirs(
                geography="Mid-Hudson Region",
                geography_row_type="region",
                dsrip_region="Mid-Hudson",
                value=14,
            ),
            _chirs(
                geography="New York State excluding NYC",
                geography_row_type="state_excluding_nyc_average",
                value=12.1,
            ),
        ]

    def test_picker_defaults_to_orange_county_and_hides_the_comparison_row(self):
        payload = geographies.build_payload(self._sample(), "Orange County")
        self.assertEqual(payload["default_geography"], "Orange County")
        names = [place["name"] for place in payload["places"]]
        self.assertEqual(names[0], "Orange County")
        self.assertIn("Albany County", names)
        self.assertIn("Mid-Hudson Region", names)
        self.assertNotIn("New York State excluding NYC", names)
        key = geographies.indicator_key("Percentage of adults who smoke")
        orange = payload["indicators"][key]["rows"]["Orange County"]
        self.assertEqual(orange["v"], 16.4)
        self.assertEqual(orange["c"], 12.1)

        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "geographies.json"
            geographies.write_payload(payload, path)
            with patch.object(geographies, "PAYLOAD_PATH", path):
                html = render_helpers.geography_picker()
        self.assertIn('value="Orange County" selected', html)
        self.assertIn("Albany County", html)
        self.assertNotIn('value="Albany County" selected', html)
        self.assertNotIn("<h2>", html)
        self.assertIn("New York State excluding NYC", html)

    def test_page_shows_the_default_county_when_the_file_has_several(self):
        rows = [
            _indicator(geography="Albany County", value=15),
            _indicator(geography="Orange County", value=16.4),
        ]
        chosen = render_helpers.select_published_geography(rows, "Orange County")
        self.assertEqual([row["geography"] for row in chosen], ["Orange County"])
        fallback = render_helpers.select_published_geography(
            [_indicator(geography="Albany County", value=15)],
            "Orange County",
        )
        self.assertEqual(len(fallback), 1)
        self.assertEqual(fallback[0]["geography"], "Albany County")

    def test_default_option_is_present_even_when_that_county_is_missing(self):
        payload = geographies.build_payload([
            _chirs(geography="Albany County", value=15),
        ], "Orange County")
        names = [place["name"] for place in payload["places"]]
        self.assertEqual(names[0], "Orange County")


class FallbackTests(unittest.TestCase):
    def test_public_rows_win_when_they_exist(self):
        public = pd.DataFrame([_indicator(indicator_name="Keep the published row")])
        chosen, how = geographies.choose_published(public, [_chirs()], "Orange County")
        self.assertEqual(how, "public")
        self.assertEqual(chosen.iloc[0]["indicator_name"], "Keep the published row")

    def test_empty_public_view_uses_orange_county_from_statewide(self):
        chosen, how = geographies.choose_published(
            pd.DataFrame(),
            [
                _chirs(value=16.4),
                _chirs(geography="Albany County", value=15),
                _chirs(
                    geography="New York State excluding NYC",
                    geography_row_type="state_excluding_nyc_average",
                    value=12.1,
                ),
            ],
            "Orange County",
        )
        self.assertEqual(how, "statewide")
        self.assertTrue(chosen)
        self.assertTrue(all(row["geography"] == "Orange County" for row in chosen))
        self.assertEqual(sorted({row["type"] for row in chosen}), ["figure", "table"])
        self.assertEqual(chosen[0]["comparison_value"], 12.1)

    def test_both_sources_empty_does_not_invent_rows(self):
        chosen, how = geographies.choose_published(pd.DataFrame(), None, "Orange County")
        self.assertEqual(how, "empty")
        self.assertTrue(getattr(chosen, "empty", False) or chosen is None or chosen == [])

    def test_allow_list_is_read_from_the_view_file(self):
        text = (ROOT / "pipeline" / "sql" / "02_create_indicators_public_view.sql").read_text(encoding="utf-8")
        names = geographies.published_datasets(text)
        self.assertTrue(names)
        match = re.search(r"dataset\s+IN\s*\(([^)]*)\)", text, re.IGNORECASE)
        self.assertIsNotNone(match)
        listed = re.findall(r"'([^']*)'", match.group(1))
        self.assertEqual(list(names), listed)
        for blocked in ("cdc-places", "county-health-rankings", "acs"):
            self.assertNotIn(blocked, names)

    def test_a_new_allow_list_name_is_picked_up_without_a_code_change(self):
        sql = (
            "CREATE OR REPLACE VIEW cha.indicators_public AS "
            "SELECT * FROM cha.indicators "
            "WHERE dataset IN ('template', 'reference_sql')"
        )
        self.assertEqual(
            geographies.published_datasets(sql),
            ("template", "reference_sql"),
        )

    def test_fetch_does_not_hardcode_dataset_names(self):
        source = (ROOT / "scripts" / "fetch_from_athena.py").read_text(encoding="utf-8")
        for literal in (
            "dataset = 'template'",
            'dataset = "template"',
            "dataset = 'reference'",
            'dataset = "reference"',
            "reference_sql",
            "dataset IN ('template'",
            "dataset IN ('reference'",
        ):
            self.assertNotIn(literal, source)
        query = fetch_from_athena.table_fallback_query(
            ["indicator_name"],
            geographies.published_datasets(),
        )
        self.assertIn("dataset IN (?", query)
        self.assertNotIn("template", query)
        self.assertNotIn("reference", query)


class StatewideSqlTests(unittest.TestCase):
    def test_view_is_idempotent_and_does_not_touch_the_raw_table(self):
        import apply_athena_sql
        path = ROOT / "pipeline" / "sql" / "08_create_chirs_statewide_view.sql"
        text = path.read_text(encoding="utf-8")
        lowered = text.lower()
        run, parsed = apply_athena_sql.classify(text)
        self.assertTrue(run)
        self.assertEqual(len(parsed), 1)
        self.assertIn("create or replace view cha.chirs_statewide", lowered)
        self.assertIn("cha_raw.chirs_curated_data_2026", lowered)
        self.assertIn("try_cast", lowered)
        self.assertIn("geography_row_type", lowered)
        self.assertIn("dsrip_region", lowered)
        self.assertNotIn("drop table", lowered)
        self.assertNotIn("drop view", lowered)
        self.assertNotIn("create table", lowered)
        self.assertNotIn("delete from", lowered)

    def test_fetch_query_dedupes_by_indicator_and_geography(self):
        sql = geographies.STATEWIDE_LATEST_SQL.lower()
        self.assertIn("partition by indicator_name, geography", sql)
        self.assertIn("state_excluding_nyc", sql)
        self.assertIn("from cha.chirs_statewide", sql)
        self.assertNotIn("drop ", sql)

    def test_build_role_needs_read_on_the_new_table_and_prefix(self):
        policy = json.loads(
            (ROOT / "pipeline" / "iam" / "chirs-statewide-read-policy.json").read_text(encoding="utf-8")
        )
        blob = json.dumps(policy)
        self.assertIn("table/cha_raw/chirs_curated_data_2026", blob)
        self.assertIn("table/cha/chirs_statewide", blob)
        self.assertIn("tables/chirs_curated_data_2026", blob)
        self.assertIn("glue:CreateTable", blob)
        self.assertIn("glue:GetTable", blob)
        self.assertIn("s3:GetObject", blob)
        self.assertNotIn("glue:DeleteTable", blob)
        self.assertNotIn("s3:DeleteObject", blob)
        self.assertNotIn("s3:PutObject", blob)
        joined = " ".join(
            action
            for statement in policy["Statement"]
            for action in statement["Action"]
        )
        self.assertNotIn("Delete", joined)


if __name__ == "__main__":
    unittest.main()
