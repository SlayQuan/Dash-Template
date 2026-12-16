"""Chapter lookup and reliability ratings. Run: python -m unittest tests.test_chapter_and_reliability"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import chapter_map  # noqa: E402
import reliability  # noqa: E402
import render_helpers  # noqa: E402


def _row(**kwargs):
    base = {
        "indicator_name": "Example rate per 100,000",
        "chapter": "08-leading-health-issues",
        "type": "figure",
        "number": 1,
        "source": "Example source",
        "year": 2023,
        "geography": "Orange County",
        "value": 12.0,
        "comparison_value": 10.0,
        "comparison_label": "New York State",
        "unit": "per 100,000",
        "notes": "",
        "caption": "",
        "alt_text": "",
        "suppressed": False,
    }
    base.update(kwargs)
    return base


class ChapterMapTests(unittest.TestCase):
    def test_lookup_moves_demographics_off_the_keyword_chapter(self):
        rows = chapter_map.assign_rows([
            _row(
                indicator_name="Total population",
                chapter="07-sdoh",
                unit="Population",
                value=400000,
            ),
            _row(
                indicator_name="Age-adjusted all cancer mortality rate per 100,000",
                chapter="06-mortality",
                type="figure",
                number=1,
            ),
            _row(
                indicator_name="Age-adjusted all cancer mortality rate per 100,000",
                chapter="06-mortality",
                type="table",
                number=1,
            ),
            _row(
                indicator_name="Percentage of population in poverty",
                chapter="07-sdoh",
                unit="percent",
            ),
        ])
        by_name = {}
        for row in rows:
            by_name.setdefault(row["indicator_name"], []).append(row["chapter"])
        self.assertEqual(by_name["Total population"], ["05-demographics"])
        self.assertIn("08-leading-health-issues", by_name["Age-adjusted all cancer mortality rate per 100,000"])
        self.assertIn("06-mortality", by_name["Age-adjusted all cancer mortality rate per 100,000"])
        self.assertEqual(by_name["Percentage of population in poverty"], ["07-sdoh"])

    def test_unmapped_death_uses_keyword_fallback_and_other_titles_keep_their_chapter(self):
        rows = chapter_map.assign_rows([
            _row(indicator_name="Mystery death rate per 100,000", chapter="08-leading-health-issues"),
            _row(indicator_name="Mystery clinic visits", chapter="07-sdoh", unit="count"),
        ])
        chapters = {row["indicator_name"]: row["chapter"] for row in rows}
        self.assertEqual(chapters["Mystery death rate per 100,000"], "06-mortality")
        self.assertEqual(chapters["Mystery clinic visits"], "07-sdoh")

    def test_numbers_are_unique_after_indicators_move(self):
        rows = chapter_map.assign_rows([
            _row(indicator_name="Total population", chapter="07-sdoh", number=1, type="figure", unit="Population"),
            _row(indicator_name="Percentage of population aged 65 years and older", chapter="07-sdoh", number=1, type="figure"),
            _row(indicator_name="Birth rate per 1,000 population", chapter="07-sdoh", number=4, type="figure"),
        ])
        numbers = [row["number"] for row in rows if row["chapter"] == "05-demographics"]
        self.assertEqual(sorted(numbers), [1, 2, 3])
        self.assertEqual(len(numbers), len(set(numbers)))

    def test_real_lookup_flags_guesses_and_fills_demographics(self):
        exact, _folded = chapter_map.load_lookup()
        self.assertIn("Total population", exact)
        self.assertEqual(exact["Total population"]["chapter"], "05-demographics")
        self.assertFalse(exact["Total population"]["needs_review"])
        disability = exact["Percentage of population with disability"]
        self.assertTrue(disability["needs_review"])
        self.assertIn("too generic", disability["review_reason"].lower())
        legacy = [
            item for item in exact.values()
            if not str(item.get("review_reason") or "").startswith("New public-source")
        ]
        flagged = [item for item in legacy if item["needs_review"]]
        self.assertGreater(len(flagged), 0)
        self.assertLess(len(flagged), len(legacy) / 2)
        public = [
            item for item in exact.values()
            if str(item.get("review_reason") or "").startswith("New public-source")
        ]
        self.assertTrue(all(item["needs_review"] for item in public))
        chapters = {item["chapter"] for item in exact.values()}
        self.assertIn("05-demographics", chapters)
        self.assertIn("06-mortality", chapters)
        self.assertIn("07-sdoh", chapters)
        self.assertIn("08-leading-health-issues", chapters)
        self.assertIn("09-health-behaviors", chapters)

    def test_full_lookup_overrides_keyword_chapters(self):
        exact, _folded = chapter_map.load_lookup()
        source = []
        for title, item in exact.items():
            source.append(_row(indicator_name=title, chapter="06-mortality", type="figure", number=1))
        placed = chapter_map.assign_rows(source)
        got = {}
        for row in placed:
            got.setdefault(row["indicator_name"], set()).add(row["chapter"])
        for title, item in exact.items():
            self.assertIn(item["chapter"], got[title], title)
        demo = [row for row in placed if row["chapter"] == "05-demographics"]
        self.assertGreaterEqual(len(demo), 6)


class ReliabilityTests(unittest.TestCase):
    def test_count_under_10_is_suppress_and_20_events_is_caution(self):
        small = reliability.rate_estimate(_row(
            indicator_name="Total population", unit="Population", value=9,
        ))
        self.assertEqual(small.label, "Suppress")
        unstable = reliability.rate_estimate(_row(value=40, numerator=15))
        self.assertEqual(unstable.label, "Caution")
        hidden = reliability.rate_estimate(_row(value=40, numerator=4))
        self.assertEqual(hidden.label, "Suppress")
        stable = reliability.rate_estimate(_row(value=40, numerator=25))
        self.assertEqual(stable.label, "Reportable")

    def test_missing_inputs_are_not_assessed(self):
        rating = reliability.rate_estimate(_row(value=135.8))
        self.assertEqual(rating.label, "Not assessed")

    def test_rse_from_standard_error_and_from_confidence_interval(self):
        caution = reliability.rate_estimate(_row(value=10, se=4))
        self.assertEqual(caution.label, "Caution")
        suppress = reliability.rate_estimate(_row(value=10, se=6))
        self.assertEqual(suppress.label, "Suppress")
        # Width 20 on an estimate of 10 -> SE 20/3.92 -> RSE about 51%.
        from_ci = reliability.rate_estimate(_row(value=10, ci_low=0, ci_high=20))
        self.assertEqual(from_ci.label, "Suppress")
        tight = reliability.rate_estimate(_row(value=100, ci_low=90, ci_high=110))
        self.assertEqual(tight.label, "Reportable")

    def test_source_unstable_note_is_caution_only_without_a_count(self):
        noted = reliability.rate_estimate(_row(notes="Unstable rate (small count)."))
        self.assertEqual(noted.label, "Caution")
        counted = reliability.rate_estimate(_row(
            notes="Unstable rate (small count).", numerator=40,
        ))
        self.assertEqual(counted.label, "Reportable")

    def test_thresholds_come_from_config(self):
        rating = reliability.rate_estimate(
            _row(indicator_name="Total population", unit="Population", value=12),
            {"reliability": {"suppress_count": 20}},
        )
        self.assertEqual(rating.label, "Suppress")

    def test_apply_blanks_a_suppressed_value_and_drops_the_count(self):
        row = _row(value=3, numerator=3, indicator_name="Clinic visits", unit="count")
        reliability.apply_to_row(row)
        self.assertEqual(row["reliability"], "Suppress")
        self.assertIsNone(row["value"])
        self.assertTrue(row["suppressed"])
        self.assertNotIn("numerator", row)

    def test_table_shows_a_text_badge_and_does_not_plot_a_suppressed_value(self):
        shown = _row(reliability="Not assessed", reliability_reason="No event count, standard error, or confidence interval was available to rate this estimate.")
        html = render_helpers._table_html(shown, standalone=True)
        self.assertIn("Not assessed", html)
        self.assertIn("cha-badge-unknown", html)
        self.assertIn("Reliability", html)

        hidden = _row(
            reliability="Suppress",
            reliability_reason="Fewer than 10 events.",
            value=None,
            suppressed=True,
        )
        figure = render_helpers._figure_html(hidden, standalone=True)
        self.assertIn("Suppress", figure)
        self.assertNotIn("data-cha-plotly", figure)
        self.assertNotIn(">3<", figure)
        self.assertIn("Suppressed", figure)

        caution = _row(reliability="Caution", reliability_reason="Fewer than 20 events, so the rate is unstable.", value=40)
        chart = render_helpers._figure_html(caution, standalone=True)
        self.assertIn("data-cha-plotly", chart)
        self.assertIn("Caution", chart)
        self.assertIn("cha-badge-caution", chart)

    def test_plan_section_heading_keeps_one_figure_and_the_badge(self):
        rows = [
            _row(indicator_name="Birth rate", type="table", number=1, section="Population", section_id="population", reliability="Reportable"),
            _row(indicator_name="Birth rate", type="figure", number=1, section="Population", section_id="population", reliability="Reportable"),
        ]
        from unittest.mock import patch
        with patch.object(render_helpers, "load", return_value=rows):
            html = render_helpers.render_chapter("05-demographics")
        self.assertIn("## Population {#population}", html)
        self.assertIn("<h3>Birth rate</h3>", html)
        self.assertEqual(html.count('class="cha-indicator"'), 1)
        self.assertIn("cha-badge-reportable", html)


class PlanWinsOverLookupTests(unittest.TestCase):
    def test_lookup_runs_only_when_no_plan_exists(self):
        import tempfile
        import pandas as pd
        import fetch_from_athena

        frame = pd.DataFrame([_row(
            indicator_name="Birth rate per 1,000 population",
            chapter="08-leading-health-issues",
            type="table",
            unit="per 1,000",
        )])
        with tempfile.TemporaryDirectory() as tmp:
            plans = Path(tmp)
            without = fetch_from_athena.place_and_rate(frame, "orange-county-ny", plans)
            self.assertEqual(without.iloc[0]["chapter"], "05-demographics")
            self.assertTrue(str(without.iloc[0]["reliability"]))
            (plans / "orange-county-ny.plan.json").write_text("{}", encoding="utf-8")
            with_plan = fetch_from_athena.place_and_rate(frame, "orange-county-ny", plans)
        self.assertEqual(with_plan.iloc[0]["chapter"], "08-leading-health-issues")
        self.assertEqual(len(with_plan), 1)
        self.assertTrue(str(with_plan.iloc[0]["reliability"]))


class NoRowsMessageTests(unittest.TestCase):
    def test_empty_fetch_names_the_datasets_athena_has(self):
        import pandas as pd
        import fetch_from_athena

        found = fetch_from_athena.format_dataset_counts([
            ("cdc-places", 80),
            ("reference_sql", 612),
            ("county-health-rankings", "168"),
        ])
        self.assertEqual(found, "cdc-places=80, county-health-rankings=168, reference_sql=612")
        message = fetch_from_athena.no_rows_message("orange-county-ny", found)
        self.assertIn("Athena returned no rows for client=orange-county-ny", message)
        self.assertIn("reference_sql=612", message)
        self.assertIn("cdc-places=80", message)
        frame = pd.DataFrame({"dataset": ["reference_sql", "reference_sql", "template"]})
        self.assertEqual(
            fetch_from_athena.format_dataset_counts(fetch_from_athena.dataset_counts_from_frame(frame)),
            "reference_sql=2, template=1",
        )
        self.assertEqual(fetch_from_athena.format_dataset_counts([]), "none")


if __name__ == "__main__":
    unittest.main()
