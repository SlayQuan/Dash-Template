"""Public-source loaders. Run: python -m unittest tests.test_public_loaders"""

import csv
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

import sys
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import reliability  # noqa: E402
import render_helpers  # noqa: E402
from pipeline.loaders.acs import CensusKeyRequired  # noqa: E402
from pipeline.loaders.acs import build_indicators as build_acs  # noqa: E402
from pipeline.loaders.chapter_map_io import append_mappings, choose_title  # noqa: E402
from pipeline.loaders.chr import _scale, build_indicators as build_chr, event_count  # noqa: E402
from pipeline.loaders.geography import Place, load_place  # noqa: E402
from pipeline.loaders.places import _prefer_age_adjusted  # noqa: E402
from pipeline.loaders.publish import columns_in_add_sql, partition_statements, sql_statements, view_statement  # noqa: E402
from pipeline.loaders.schema import ci_from_se, se_from_ci, se_from_moe, to_frame  # noqa: E402


def _place():
    return Place(
        client_id="orange-county-ny",
        county_name="Orange County",
        state_name="New York",
        comparison_label="New York State",
        state_fips="36",
        county_fips="071",
        fips="36071",
        state_abbr="NY",
        bucket="dq-cha-data-2026",
        region="from-config",
        workgroup="cha-orange-county-ny",
    )


class RegionTests(unittest.TestCase):
    def test_workflows_fall_back_to_us_east_1(self):
        for name in ("publish.yml", "load-public-sources.yml"):
            text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            self.assertIn("vars.AWS_REGION || 'us-east-1'", text, name)
            self.assertNotIn("us-east-2", text, name)
        for path in (ROOT / "pipeline" / "loaders").glob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("us-east-1", text, path.name)
            self.assertNotIn("us-east-2", text, path.name)

    def test_place_reads_fips_and_region_from_config(self):
        import yaml
        data = yaml.safe_load((ROOT / "county-config.yml").read_text(encoding="utf-8"))
        place = load_place()
        self.assertEqual(place.fips, "36071")
        self.assertEqual(place.state_abbr, "NY")
        self.assertEqual(place.comparison_label, "New York State")
        self.assertEqual(data["pipeline"]["aws_region"], "us-east-1")
        self.assertEqual(place.region, "us-east-1")

    def test_missing_census_key_skips_acs_without_failing(self):
        import pipeline.loaders.run as run_mod

        def missing(_place):
            raise CensusKeyRequired("need a key")

        original = run_mod.load_acs
        run_mod.load_acs = missing
        try:
            code = run_mod.main(["--dry-run", "--sources", "acs"])
        finally:
            run_mod.load_acs = original
        self.assertEqual(code, 0)


class SchemaTests(unittest.TestCase):
    def test_interval_math(self):
        self.assertAlmostEqual(se_from_ci(15.3, 20.7), (20.7 - 15.3) / 3.92)
        se = se_from_moe(0.2)
        self.assertAlmostEqual(se, 0.2 / 1.645)
        low, high = ci_from_se(0.1, se)
        self.assertAlmostEqual(high - low, 2 * 1.96 * se)

    def test_wide_acs_margin_is_suppress_and_a_tight_one_is_reportable(self):
        wide = reliability.rate_estimate({
            "indicator_name": "Percentage of the population in poverty, American Community Survey 5-year",
            "unit": "percent",
            "value": 0.1,
            "standard_error": se_from_moe(0.2),
            "numerator": 50,
        })
        self.assertEqual(wide.label, "Suppress")
        tight_se = se_from_moe(1.0)
        low, high = ci_from_se(12.0, tight_se)
        tight = reliability.rate_estimate({
            "indicator_name": "Percentage of the population in poverty, American Community Survey 5-year",
            "unit": "percent",
            "value": 12.0,
            "standard_error": tight_se,
            "ci_lower": low,
            "ci_upper": high,
            "numerator": 12000,
        })
        self.assertEqual(tight.label, "Reportable")

    def test_population_with_a_small_margin_is_reportable(self):
        rating = reliability.rate_estimate({
            "indicator_name": "Total population, American Community Survey 5-year",
            "unit": "people",
            "value": 407470,
            "numerator": 407470,
            "standard_error": se_from_moe(100),
        })
        self.assertEqual(rating.label, "Reportable")

    def test_frame_has_table_and_figure_and_the_new_columns(self):
        frame = to_frame([{
            "indicator_name": "Example",
            "chapter": "05-demographics",
            "subsection": "Population, age, growth",
            "source": "Example",
            "source_url": "https://example.test/source",
            "year": "2023",
            "geography": "Orange County",
            "value": 1.0,
            "comparison_value": 2.0,
            "comparison_label": "New York State",
            "unit": "percent",
            "notes": "note",
            "caption": "Example, Orange County.",
            "alt_text": "Example, Orange County.",
            "numerator": None,
            "standard_error": 0.1,
            "ci_lower": 0.8,
            "ci_upper": 1.2,
        }], 11000)
        self.assertEqual(list(frame["type"]), ["figure", "table"])
        self.assertEqual(set(frame["number"]), {11001})
        self.assertNotIn("client", frame.columns)
        self.assertIn("source_url", frame.columns)
        self.assertAlmostEqual(frame["ci_lower"].iloc[0], 0.8)


class SourceTests(unittest.TestCase):
    def test_places_keeps_age_adjusted(self):
        rows = [
            {"measureid": "GHLTH", "datavaluetypeid": "CrdPrv", "data_value": "18.0"},
            {"measureid": "GHLTH", "datavaluetypeid": "AgeAdjPrv", "data_value": "17.8"},
        ]
        kept = _prefer_age_adjusted(rows)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["data_value"], "17.8")

    def test_chr_percent_and_provider_scaling(self):
        value, low, high = _scale(0.118, 0.104, 0.134, "percent")
        self.assertAlmostEqual(value, 11.8)
        self.assertAlmostEqual(low, 10.4)
        self.assertAlmostEqual(high, 13.4)
        providers, _, _ = _scale(0.0006674495, None, None, "providers")
        self.assertAlmostEqual(providers, 66.74495, places=4)
        self.assertEqual(event_count(0.059, 10, 0.8), None)
        self.assertEqual(event_count(4417.605, 4969, 0.889), 4417.605)

    def test_chr_does_not_treat_a_pay_ratio_as_an_event_count(self):
        labels = ["Gender Pay Gap raw value", "Gender Pay Gap numerator"]
        codes = ["v151_rawvalue", "v151_numerator", "v151_denominator"]
        county = {
            "v151_rawvalue": "0.828",
            "v151_numerator": "61464",
            "v151_denominator": "74218",
        }
        state = {"v151_rawvalue": "0.88"}
        indicators = build_chr(labels, codes, county, state, _place(), "2025")
        self.assertEqual(len(indicators), 1)
        self.assertAlmostEqual(indicators[0]["value"], 0.828)
        self.assertIsNone(indicators[0]["numerator"])
        smoking = build_chr(
            ["Adult Smoking raw value"],
            ["v009_rawvalue", "v009_numerator", "v009_denominator", "v009_cilow", "v009_cihigh"],
            {
                "v009_rawvalue": "0.118", "v009_numerator": "1180", "v009_denominator": "10000",
                "v009_cilow": "0.104", "v009_cihigh": "0.134", "v009_flag": "0",
            },
            {"v009_rawvalue": "0.12"},
            _place(),
            "2025",
        )[0]
        self.assertAlmostEqual(smoking["value"], 11.8)
        self.assertEqual(smoking["numerator"], 1180)
        rating = reliability.rate_estimate(smoking)
        self.assertEqual(rating.label, "Reportable")

    def test_acs_published_percent_uses_the_90_percent_margin(self):
        county = {
            "S1701_C03_001E": 12.0, "S1701_C03_001M": 1.0,
            "S1701_C02_001E": 12000, "S1701_C02_001M": 400,
        }
        state = {"S1701_C03_001E": 13.0, "S1701_C03_001M": 0.2}
        rows = build_acs(county, state, 2024, _place())
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertIn("American Community Survey 5-year", row["indicator_name"])
        self.assertAlmostEqual(row["standard_error"], 1.0 / 1.645)
        self.assertEqual(row["numerator"], 12000)
        self.assertEqual(row["year"], "2020-2024")
        self.assertIn("1.645", row["notes"])


class MapAndSqlTests(unittest.TestCase):
    def test_title_is_qualified_once(self):
        others = {"adult smoking"}
        first = choose_title("Adult smoking", others, set(), "County Health Rankings")
        second = choose_title("Adult smoking", others, set(), "County Health Rankings")
        self.assertEqual(first, "Adult smoking (County Health Rankings)")
        self.assertEqual(second, first)
        used = set()
        choose_title("Adult smoking", others, used, "County Health Rankings")
        with self.assertRaises(ValueError):
            choose_title("Adult smoking", others, used, "County Health Rankings")

    def test_append_keeps_existing_lines(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "map.csv"
            original = "chapter,needs_review,review_reason,indicator_title\n05-demographics,no,,Total population\n"
            path.write_text(original, encoding="utf-8")
            added = append_mappings(
                [{
                    "indicator_name": "Total population, American Community Survey 5-year",
                    "chapter": "05-demographics",
                    "subsection": "Population, age, growth",
                    "comparison_value": 1,
                    "unit": "people",
                    "year": "2020-2024",
                    "why": "Population size is part of the demographic profile.",
                }],
                "U.S. Census Bureau, American Community Survey 5-year estimates",
                "2020-2024",
                path,
            )
            text = path.read_text(encoding="utf-8")
            self.assertTrue(text.startswith(original))
            self.assertEqual(added, 1)
            again = append_mappings(
                [{
                    "indicator_name": "Total population, American Community Survey 5-year",
                    "chapter": "05-demographics",
                    "subsection": "",
                    "comparison_value": None,
                    "unit": "people",
                    "year": "2020-2024",
                }],
                "U.S. Census Bureau, American Community Survey 5-year estimates",
                "2020-2024",
                path,
            )
            self.assertEqual(again, 0)
            self.assertEqual(path.read_text(encoding="utf-8"), text)
            with path.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(rows[1]["needs_review"], "yes")
            self.assertTrue(rows[1]["review_reason"].startswith("New public-source"))

    def test_public_source_load_is_manual_only(self):
        text = (ROOT / ".github" / "workflows" / "load-public-sources.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", text)
        self.assertNotIn("schedule:", text)
        self.assertNotIn("cron:", text)
        self.assertIn("- acs", text)

    def test_view_statement_allow_lists_the_excel_dataset(self):
        import load_to_athena

        excel = load_to_athena.EXCEL_DATASET
        statement = " ".join(view_statement().split())
        self.assertIn(f"FROM cha.indicators WHERE dataset = '{excel}'", statement)
        self.assertLess(
            statement.index(f"dataset = '{excel}'"),
            statement.index("WHERE rn = 1"),
        )
        for blocked in ("cdc-places", "county-health-rankings", "dataset = 'acs'", "not in"):
            self.assertNotIn(blocked, statement.lower())

    def test_view_and_column_sql_expose_reliability_fields(self):
        view = (ROOT / "pipeline" / "sql" / "02_create_indicators_public_view.sql").read_text(encoding="utf-8")
        for name in ("standard_error", "ci_lower", "ci_upper", "source_url"):
            self.assertIn(name, view)
        columns = columns_in_add_sql((ROOT / "pipeline" / "sql" / "06_add_reliability_columns.sql").read_text(encoding="utf-8"))
        self.assertEqual([name for name, _kind in columns], ["standard_error", "ci_lower", "ci_upper", "source_url"])
        statements = partition_statements(_place(), ["cdc-places", "acs"])
        self.assertEqual(len(statements), 2)
        self.assertIn("dataset = 'cdc-places'", statements[0])
        self.assertIn("s3://dq-cha-data-2026/curated/indicators/client=orange-county-ny/dataset=acs/", statements[1])
        self.assertNotIn("{{", "".join(statements))

    def test_extracted_sql_starts_at_the_keyword_and_drops_comments(self):
        view = view_statement()
        self.assertTrue(view.upper().startswith("CREATE OR REPLACE VIEW"))
        self.assertNotIn("--", view)
        self.assertNotIn("it is CREATE OR REPLACE VIEW", view)
        self.assertNotIn("PLACEHOLDER", view)
        self.assertIn("standard_error", view)
        self.assertIn("AS numerator", view)

        comment_first = (
            "-- The publish workflow tries to apply this file (it is CREATE OR REPLACE VIEW).\n"
            "CREATE OR REPLACE VIEW cha.example AS SELECT 1 AS value;\n"
        )
        extracted = view_statement(comment_first)
        self.assertEqual(extracted, "CREATE OR REPLACE VIEW cha.example AS SELECT 1 AS value")

        columns_text = (ROOT / "pipeline" / "sql" / "06_add_reliability_columns.sql").read_text(encoding="utf-8")
        column_statements = sql_statements(
            "-- ADD COLUMNS (sneaky double)\n" + columns_text
        )
        self.assertEqual(len(column_statements), 1)
        self.assertTrue(column_statements[0].upper().startswith("ALTER TABLE"))
        self.assertNotIn("--", column_statements[0])
        self.assertNotIn("reliability badge", column_statements[0])
        self.assertNotIn("sneaky", column_statements[0])
        names = [name for name, _kind in columns_in_add_sql("-- ADD COLUMNS (sneaky double)\n" + columns_text)]
        self.assertEqual(names, ["standard_error", "ci_lower", "ci_upper", "source_url"])

        partition_text = (ROOT / "pipeline" / "sql" / "07_register_public_source_partitions.sql").read_text(encoding="utf-8")
        partition_sql = sql_statements(partition_text)
        self.assertEqual(len(partition_sql), 3)
        for statement in partition_sql:
            self.assertTrue(statement.upper().startswith("ALTER TABLE"))
            self.assertNotIn("--", statement)
            self.assertNotIn("One Parquet", statement)
            self.assertNotIn("filled from county-config", statement)

    def test_upload_and_athena_failures_name_the_step(self):
        import io
        from contextlib import redirect_stderr

        import pipeline.loaders.run as run_mod

        def fake_loader(_place):
            return {
                "indicators": [{"indicator_name": "Example rate"}],
                "detail": "ok",
                "indicators_n": 1,
                "county_rows": 1,
                "state_rows": 0,
            }

        places = run_mod.LOADERS["places"]
        originals = (
            run_mod.LOADERS["places"],
            run_mod.to_frame,
            run_mod.write_parquet,
            run_mod.upload_parquet,
            run_mod.apply_ddl,
        )
        run_mod.LOADERS["places"] = (places[0], fake_loader, places[2], places[3])
        run_mod.to_frame = lambda indicators, base: indicators
        run_mod.write_parquet = lambda frame, path: None

        def fail_upload(*_args, **_kwargs):
            raise RuntimeError("put failed")

        def fail_ddl(*_args, **_kwargs):
            raise RuntimeError("mismatched input ')'")

        def ddl_should_not_run(*_args, **_kwargs):
            raise AssertionError("ddl should not run")

        try:
            run_mod.upload_parquet = fail_upload
            run_mod.apply_ddl = ddl_should_not_run
            upload_buf = io.StringIO()
            with redirect_stderr(upload_buf):
                upload_code = run_mod.main(["--upload", "--sources", "places"])
            upload_text = upload_buf.getvalue()
            self.assertEqual(upload_code, 1)
            self.assertIn("::error::upload failed for cdc-places: put failed", upload_text)

            run_mod.upload_parquet = lambda *_args, **_kwargs: "s3://dq-cha-data-2026/key"
            run_mod.apply_ddl = fail_ddl
            athena_buf = io.StringIO()
            with redirect_stderr(athena_buf):
                athena_code = run_mod.main(["--upload", "--sources", "places"])
            athena_text = athena_buf.getvalue()
            self.assertEqual(athena_code, 1)
            self.assertIn("::error::Athena DDL failed: mismatched input ')'", athena_text)
        finally:
            (
                run_mod.LOADERS["places"],
                run_mod.to_frame,
                run_mod.write_parquet,
                run_mod.upload_parquet,
                run_mod.apply_ddl,
            ) = originals

    def test_loader_policy_cannot_delete_the_indicators_table(self):
        policy = json.loads((ROOT / "pipeline" / "iam" / "public-loader-policy.json").read_text(encoding="utf-8"))
        self.assertIn("<AWS_REGION>", json.dumps(policy))
        self.assertNotIn("us-east-1", json.dumps(policy))
        self.assertNotIn("us-east-2", json.dumps(policy))
        for statement in policy["Statement"]:
            actions = statement["Action"]
            resources = statement["Resource"]
            if isinstance(resources, str):
                resources = [resources]
            if "glue:DeleteTable" in actions:
                self.assertTrue(any(item.endswith("table/cha/indicators_public") for item in resources))
                self.assertFalse(any(item.endswith("table/cha/indicators") for item in resources))


class PlanPlacementTests(unittest.TestCase):
    def test_public_source_names_use_indicator_id_and_the_plan_wins(self):
        import site_plan

        known = "Current cigarette smoking among adults"
        unknown = "Feelings of loneliness among adults"
        known_id = site_plan.indicator_id(known)
        self.assertEqual(known_id, site_plan.indicator_id(known))
        self.assertNotEqual(known_id, site_plan.indicator_id(unknown))
        plan = {
            "chapters": [{
                "chapter_id": "health-behaviors",
                "title": "Health behaviors",
                "order": 1,
                "categories": [{"category_id": "tobacco", "title": "Tobacco"}],
            }],
            "assignments": [{
                "indicator_id": known_id,
                "chapter_id": "health-behaviors",
                "category_id": "tobacco",
            }],
            "unassigned": [],
        }
        rows = [
            {
                "indicator_name": known,
                "chapter": "09-health-behaviors",
                "type": "table",
                "number": 11001,
                "source": "CDC PLACES",
                "source_url": "https://data.cdc.gov/d/swc5-untb",
            },
            {
                "indicator_name": unknown,
                "chapter": "07-sdoh",
                "type": "figure",
                "number": 11002,
                "source": "CDC PLACES",
                "source_url": "https://data.cdc.gov/d/swc5-untb",
            },
        ]
        placed, report = site_plan.apply_plan(rows, plan)
        by_name = {row["indicator_name"]: row for row in placed}
        self.assertEqual(by_name[known]["chapter"], "health-behaviors")
        self.assertEqual(by_name[known]["section"], "Tobacco")
        self.assertEqual(by_name[known]["source_url"], "https://data.cdc.gov/d/swc5-untb")
        self.assertEqual(by_name[unknown]["chapter"], "not-yet-sorted")
        self.assertEqual(report["not_in_plan"], [unknown])
        self.assertEqual(report["left_out"], [])
        text = (ROOT / "scripts" / "apply_plan.py").read_text(encoding="utf-8")
        self.assertIn('"source_url"', text)


class SourceLinkTests(unittest.TestCase):
    def test_source_name_is_the_link_text(self):
        html = render_helpers._meta_html({
            "source": "CDC PLACES",
            "source_url": "https://data.cdc.gov/d/swc5-untb",
            "year": "2023",
            "geography": "Orange County",
        })
        self.assertIn('href="https://data.cdc.gov/d/swc5-untb"', html)
        self.assertIn(">CDC PLACES</a>", html)
        blocked = render_helpers._meta_html({
            "source": "CDC PLACES",
            "source_url": "javascript:alert(1)",
        })
        self.assertNotIn("href", blocked)
        self.assertIn("CDC PLACES", blocked)


if __name__ == "__main__":
    unittest.main()
