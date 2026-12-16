"""Data coverage counts, the chapter map, and a denied Athena query.

Run: python -m unittest tests.test_coverage
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import coverage_report  # noqa: E402
import geographies  # noqa: E402


SDOH = "Health Status and Social Determinants of Health"
TOBACCO = "Tobacco and Alcohol Use Indicators"
HEART = "Cardiovascular Disease Indicators"


def raw(place, row_type, title, year, rate_num, rate=None, topic="", notes="", year_label=None):
    if rate is None:
        rate = rate_num
    return {
        "indicator_title": title,
        "geographic_area": place,
        "geography_row_type": row_type,
        "topic_area": topic,
        "data_year_title": str(year) if year_label is None else year_label,
        "data_year_num": "" if year is None else str(year),
        "rate_percent_num": rate_num,
        "rate_percent": rate,
        "data_notes": notes,
    }


def fixture_rows():
    return [
        raw("Orange County", "county", "Total population", 2010, "10", topic=SDOH),
        raw("Orange County", "county", "Total population", 2022, "12", topic=SDOH),
        raw("Orange County", "county", "Percentage of adults who smoke", 2022, "16", topic=TOBACCO),
        raw("Orange County", "county", "Age-adjusted heart disease mortality rate", 2021, "100", topic=HEART),
        raw("Albany County", "county", "Total population", 2018, "5", topic=SDOH),
        raw(
            "Albany County", "county", "Percentage of adults who smoke", 2022, "",
            rate="s", topic=TOBACCO, notes="Suppressed for small counts",
        ),
        raw(
            "Greene County", "county", "Mystery indicator", 2021, "nope",
            rate="", topic="Rare Topic", notes="See footnote A",
        ),
        raw("Mid-Hudson Region", "region", "Total population", 2022, "50", topic=SDOH),
        raw("Mid-Hudson Region", "region", "Percentage of adults who smoke", 2022, "10", topic=TOBACCO),
        raw("New York State", "state", "Total population", 2022, "100", topic=SDOH),
        raw("New York State", "state", "State only indicator", 2022, "8", topic="State Topics"),
        raw("New York State excluding NYC", "state_excluding_nyc_average", "Total population", 2022, "90", topic=SDOH),
        raw("Essex/Hamilton", "combined", "Total population", 2020, "3", topic=SDOH),
        raw("Hamilton/Essex", "combined", "Total population", 2020, "3", topic=SDOH),
    ]


def published_rows():
    return [
        {"indicator_name": "Percentage of adults who smoke.", "geography": "Orange County"},
        {"indicator_name": "Only on the published pages", "geography": "Orange County"},
        {"indicator_name": "Total population", "geography": "Orange County"},
        {"indicator_name": "Total population", "geography": "Orange County", "type": "table"},
    ]


def write_map(path):
    path.write_text(
        "chapter,needs_review,review_reason,subsection,also_cite_in,indicator_title\n"
        "05-demographics,no,,,,Total population\n"
        "09-health-behaviors,no,,,06-mortality,Percentage of adults who smoke\n",
        encoding="utf-8",
    )


class ParsingTests(unittest.TestCase):
    def test_year_end_prefers_the_numeric_year_then_the_label(self):
        self.assertEqual(coverage_report.parse_year_end("2022.0", "2019"), 2022)
        self.assertEqual(coverage_report.parse_year_end("", "2020-2022"), 2022)
        self.assertIsNone(coverage_report.parse_year_end("", "not a year"))

    def test_rate_buckets_do_not_overlap(self):
        self.assertEqual(coverage_report.classify_rate_percent_num("1,234.5"), "numeric")
        self.assertEqual(coverage_report.classify_rate_percent_num(""), "blank")
        self.assertEqual(coverage_report.classify_rate_percent_num("nope"), "non_numeric")
        self.assertEqual(coverage_report.classify_rate_percent("12*"), "numeric")
        self.assertEqual(coverage_report.classify_rate_percent("s"), "suppressed")
        self.assertEqual(coverage_report.classify_rate_percent("*"), "suppressed")
        self.assertEqual(coverage_report.classify_note("Suppressed for small counts")[0], "suppressed")
        self.assertEqual(coverage_report.classify_note("See footnote A")[0], "footnote")

    def test_reversed_names_share_a_key(self):
        self.assertEqual(
            coverage_report.combined_parts("Essex/Hamilton"),
            coverage_report.combined_parts("Hamilton/Essex Counties"),
        )
        self.assertIsNone(coverage_report.combined_parts("Orange County"))


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.map_path = Path(self.tmp.name) / "map.csv"
        write_map(self.map_path)
        grain = coverage_report.rows_to_grain(fixture_rows())
        self.report = coverage_report.build_report(
            grain, published_rows(), "Orange County", map_path=self.map_path,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_raw_totals_and_rate_flags(self):
        totals = self.report["totals"]
        self.assertEqual(totals["rows"], 14)
        self.assertEqual(totals["indicators"], 5)
        self.assertEqual(totals["places"], 8)
        self.assertEqual(totals["years"], 5)
        self.assertEqual(totals["topics"], 5)
        self.assertEqual(totals["year_min"], 2010)
        self.assertEqual(totals["year_max"], 2022)
        quality = self.report["quality"]
        self.assertEqual(
            quality["numeric_rate_percent_num"]
            + quality["blank_rate_percent_num"]
            + quality["non_numeric_rate_percent_num"],
            14,
        )
        self.assertEqual(quality["numeric_rate_percent_num"], 12)
        self.assertEqual(quality["blank_rate_percent_num"], 1)
        self.assertEqual(quality["non_numeric_rate_percent_num"], 1)
        self.assertEqual(quality["blank_rate_percent"], 1)
        self.assertEqual(quality["suppressed_rate_rows"], 1)
        self.assertEqual(quality["non_numeric_rate_percent"], 0)
        self.assertEqual(quality["suppressed_note_rows"], 1)
        self.assertEqual(quality["footnote_note_rows"], 1)
        pair = quality["reversed_geographies"]
        self.assertEqual(len(pair), 1)
        self.assertEqual(pair[0]["places"], ["Essex/Hamilton", "Hamilton/Essex"])

    def test_geography_types_match_the_menu_rules(self):
        types = {item["geography_row_type"]: item for item in self.report["geography_row_types"]}
        self.assertTrue(types["county"]["in_site_menu"])
        self.assertEqual(types["county"]["places"], 3)
        self.assertTrue(types["region"]["in_site_menu"])
        self.assertFalse(types["state"]["in_site_menu"])
        self.assertFalse(types["state_excluding_nyc_average"]["in_site_menu"])
        self.assertTrue(types["combined"]["in_site_menu"])
        omitted = {item["place"] for item in self.report["site_vs_csv"]["omitted_places"]}
        self.assertEqual(omitted, {
            "Greene County",
            "New York State",
            "New York State excluding NYC",
        })
        self.assertEqual(self.report["site_vs_csv"]["menu_places"], 4)
        self.assertEqual(self.report["site_vs_csv"]["all_places"], 8)

    def test_county_readiness_flags_thin_places(self):
        by_place = {item["place"]: item for item in self.report["counties"]}
        self.assertEqual(list(by_place), [
            "Orange County", "Albany County", "Greene County", "Mid-Hudson Region",
        ])
        orange = by_place["Orange County"]
        self.assertEqual(orange["indicators"], 3)
        self.assertEqual(orange["indicators_latest_2019_or_later"], 3)
        self.assertEqual(orange["year_range"], "2010\u20132022")
        self.assertEqual(orange["numeric_rate_percent"], 100.0)
        self.assertEqual(orange["used_indicators"], 3)
        self.assertEqual(orange["used_indicator_total"], 3)
        self.assertFalse(orange["thin"])

        albany = by_place["Albany County"]
        self.assertEqual(albany["indicators"], 2)
        self.assertEqual(albany["indicators_latest_2019_or_later"], 1)
        self.assertEqual(albany["year_range"], "2018\u20132022")
        self.assertEqual(albany["numeric_rate_percent"], 50.0)
        self.assertEqual(albany["used_indicators"], 2)
        self.assertTrue(albany["thin"])

        greene = by_place["Greene County"]
        self.assertEqual(greene["indicators"], 1)
        self.assertEqual(greene["indicators_latest_2019_or_later"], 1)
        self.assertEqual(greene["numeric_rate_percent"], 0.0)
        self.assertEqual(greene["used_indicators"], 0)
        self.assertTrue(greene["thin"])
        self.assertEqual(self.report["site_vs_csv"]["indicators_shown"], 3)
        self.assertEqual(self.report["site_vs_csv"]["indicators_all"], 5)

    def test_missing_indicators_trend_and_chapters(self):
        missing = {
            item["topic_area"]: item["indicator"]
            for item in self.report["site_vs_csv"]["missing_indicators"]
        }
        self.assertEqual(missing, {
            "Rare Topic": "Mystery indicator",
            "State Topics": "State only indicator",
        })
        trend = {item["indicator"]: item["years"] for item in self.report["site_vs_csv"]["trend"]["per_indicator"]}
        self.assertEqual(trend["Total population"], 4)
        self.assertEqual(self.report["site_vs_csv"]["trend"]["median_years"], 1)
        self.assertEqual(self.report["site_vs_csv"]["trend"]["max_years"], 4)
        chapters = {item["chapter"]: item for item in self.report["chapters"]}
        self.assertEqual(chapters["05-demographics"]["indicators"], 1)
        self.assertEqual(chapters["06-mortality"]["indicators"], 0)
        self.assertEqual(chapters["06-mortality"]["also_cited"], 1)
        self.assertEqual(chapters["07-sdoh"]["indicators"], 0)
        self.assertEqual(chapters["09-health-behaviors"]["indicators"], 1)
        unmapped = {item["indicator"]: item["keyword_chapter"] for item in self.report["unmapped"]}
        self.assertEqual(unmapped["Age-adjusted heart disease mortality rate"], "06-mortality")
        self.assertEqual(unmapped["Mystery indicator"], "08-leading-health-issues")
        self.assertNotIn("Total population", unmapped)

    def test_title_mismatches_for_the_default_county(self):
        check = self.report["title_check"]
        self.assertTrue(check["available"])
        self.assertEqual(check["mismatches"], [{
            "published": "Percentage of adults who smoke.",
            "csv": "Percentage of adults who smoke",
        }])
        self.assertEqual(check["published_not_in_csv"], ["Only on the published pages"])
        self.assertEqual(check["csv_not_published"], ["Age-adjusted heart disease mortality rate"])

    def test_page_uses_tables_and_collapses_only_long_lists(self):
        page = coverage_report.render_report(self.report)
        self.assertIn("<table", page)
        self.assertIn("<caption>", page)
        self.assertIn("<th scope=\"col\">", page)
        self.assertIn("<th scope=\"row\">", page)
        self.assertIn("Per-county readiness", page)
        self.assertIn("Essex/Hamilton and Hamilton/Essex", page)
        self.assertIn("1 different text", page)
        self.assertNotIn("1 different texts", page)
        self.assertNotIn("<details", page)
        self.assertNotIn("cha-coverage-scroll", page)

    def test_real_chapter_map_places_total_population_in_demographics(self):
        rows = [raw("Orange County", "county", "Total population", 2022, "10", topic=SDOH)]
        report = coverage_report.build_report(
            coverage_report.rows_to_grain(rows), None, "Orange County",
        )
        demo = next(item for item in report["chapters"] if item["chapter"] == "05-demographics")
        self.assertEqual(demo["indicators"], 1)
        self.assertEqual(report["unmapped"], [])
        self.assertFalse(report["title_check"]["available"])


class MenuCapTests(unittest.TestCase):
    def test_other_places_over_the_cap_are_left_out(self):
        rows = [raw("Orange County", "county", "Total population", 2022, "1", topic=SDOH)]
        for index in range(geographies.MAX_OTHER_PLACES + 1):
            rows.append(raw(f"Neighborhood {index}", "neighborhood", "Total population", 2022, "1", topic=SDOH))
        report = coverage_report.build_report(
            coverage_report.rows_to_grain(rows), None, "Orange County",
        )
        types = {item["geography_row_type"]: item for item in report["geography_row_types"]}
        self.assertFalse(types["neighborhood"]["in_site_menu"])
        self.assertEqual(types["neighborhood"]["places"], geographies.MAX_OTHER_PLACES + 1)
        omitted = [item["place"] for item in report["site_vs_csv"]["omitted_places"]]
        self.assertEqual(len(omitted), geographies.MAX_OTHER_PLACES + 1)
        self.assertNotIn("Orange County", omitted)
        self.assertIn("Other geography types are not listed", types["neighborhood"]["note"])
        self.assertIn("Pick a place", coverage_report.render_report(report))

    def test_long_lists_collapse_and_the_county_table_scrolls(self):
        rows = []
        for index in range(21):
            place = f"Sample {index:02d} County"
            rows.append(raw(place, "county", "Total population", 2022, "1", topic=SDOH))
            rows.append(raw(place, "county", f"Extra indicator {index}", 2022, "1", topic="Rare Topic"))
        report = coverage_report.build_report(
            coverage_report.rows_to_grain(rows), None, "Orange County",
        )
        page = coverage_report.render_report(report)
        self.assertIn("cha-coverage-scroll", page)
        self.assertIn("<details", page)
        self.assertIn("indicators are unmapped", page)
        self.assertGreater(len(report["counties"]), 20)


class QueryTests(unittest.TestCase):
    def test_sql_is_aggregate_only(self):
        sql = coverage_report.COVERAGE_SQL
        notes = coverage_report.NOTES_SQL
        self.assertIn("cha_raw.chirs_curated_data_2026", sql)
        self.assertIn("cha_raw.chirs_curated_data_2026", notes)
        self.assertIn("GROUPING SETS", sql)
        self.assertIn("GROUP BY", notes)
        self.assertIn("([0-9]{4})$", sql)
        self.assertIn("rate_percent_num", sql)
        self.assertIn("data_notes", sql)
        self.assertNotIn("SELECT *", sql.upper())
        self.assertNotIn("SELECT *", notes.upper())

    def test_permission_denial_writes_a_page_and_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "coverage.json"
            with patch(
                "coverage_report.query_athena",
                side_effect=RuntimeError("AccessDeniedException: not authorized to perform glue:GetTable"),
            ):
                code = coverage_report.main(["--out", str(out)])
            self.assertEqual(code, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertFalse(report["generated"])
            self.assertTrue(report["permission_denied"])
            page = coverage_report.render_report(report)
            self.assertIn("could not read", page)
            self.assertNotIn("<table", page)

    def test_other_query_errors_do_not_fail_the_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "coverage.json"
            with patch(
                "coverage_report.query_athena",
                side_effect=RuntimeError("COLUMN_NOT_FOUND: rate_percent_num"),
            ):
                code = coverage_report.main(["--out", str(out)])
            self.assertEqual(code, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertFalse(report["generated"])
            self.assertFalse(report["permission_denied"])
            self.assertIn("did not finish", report["error"])

    def test_from_csv_matches_the_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "raw.csv"
            published = folder / "published.csv"
            out = folder / "coverage.json"
            map_path = folder / "map.csv"
            write_map(map_path)
            pd.DataFrame(fixture_rows()).to_csv(source, index=False)
            pd.DataFrame(published_rows()).to_csv(published, index=False)
            code = coverage_report.main([
                "--from-csv", str(source),
                "--published-csv", str(published),
                "--map", str(map_path),
                "--out", str(out),
            ])
            self.assertEqual(code, 0)
            saved = json.loads(out.read_text(encoding="utf-8"))
            direct = coverage_report.build_report(
                coverage_report.rows_to_grain(fixture_rows()),
                published_rows(),
                "Orange County",
                map_path=map_path,
            )
            self.assertEqual(saved["totals"], direct["totals"])
            self.assertEqual(saved["thin_count"], direct["thin_count"])
            self.assertEqual(saved["quality"]["reversed_geographies"], direct["quality"]["reversed_geographies"])
            self.assertTrue(saved["generated"])


class SiteWireTests(unittest.TestCase):
    def test_nav_and_publish_include_the_page(self):
        quarto = (ROOT / "_quarto.yml").read_text(encoding="utf-8")
        self.assertEqual(quarto.count("chapters/data-coverage.qmd"), 2)
        start = quarto.index("# chapter-gen pages: start")
        end = quarto.index("# chapter-gen pages: end")
        self.assertNotIn("data-coverage", quarto[start:end])
        workflow = (ROOT / ".github/workflows/publish.yml").read_text(encoding="utf-8")
        self.assertIn("python scripts/coverage_report.py", workflow)
        page = (ROOT / "chapters/data-coverage.qmd").read_text(encoding="utf-8")
        self.assertIn("render_page()", page)


if __name__ == "__main__":
    unittest.main()
