"""Leading Health Issues sub-chapters, subsections, and payload structure.

Run: python -m unittest tests.test_lhi_structure
"""

import csv
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import chapter_map  # noqa: E402
import lhi_structure  # noqa: E402
import place_payloads  # noqa: E402

MAP_PATH = ROOT / "data" / "indicator-chapter-map.csv"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
SERIES = json.loads((FIXTURES / "chirs_series_sample.json").read_text(encoding="utf-8"))


def _map_rows():
    with MAP_PATH.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _chirs_rows():
    return [
        row for row in _map_rows()
        if not str(row.get("review_reason") or "").startswith("New public-source")
    ]


class MapPlacementTests(unittest.TestCase):
    def test_every_chirs_indicator_stays_in_one_chapter(self):
        rows = _chirs_rows()
        titles = [chapter_map.normalize_title(row["indicator_title"]) for row in rows]
        self.assertEqual(len(titles), 302)
        self.assertEqual(len(titles), len(set(title.casefold() for title in titles)))
        by_chapter = {}
        for row in rows:
            by_chapter.setdefault(row["chapter"], []).append(row["indicator_title"])
        self.assertEqual(len(by_chapter["05-demographics"]), 6)
        self.assertEqual(len(by_chapter["06-mortality"]), 4)
        self.assertEqual(len(by_chapter["07-sdoh"]), 33)
        self.assertEqual(len(by_chapter["08-leading-health-issues"]), 210)
        self.assertEqual(len(by_chapter["09-health-behaviors"]), 49)

    def test_every_leading_health_issue_has_a_valid_subchapter_and_subsection(self):
        rows = [
            row for row in _map_rows()
            if row["chapter"] == "08-leading-health-issues"
        ]
        self.assertGreaterEqual(len(rows), 210)
        seen = set()
        orphans = []
        invalid = []
        for row in rows:
            title = chapter_map.normalize_title(row["indicator_title"])
            key = title.casefold()
            self.assertNotIn(key, seen, title)
            seen.add(key)
            subchapter = (row.get("subchapter") or "").strip()
            subsection = (row.get("subsection") or "").strip()
            if not subchapter or not subsection:
                orphans.append(title)
                continue
            if (subchapter, subsection) not in lhi_structure.ALLOWED:
                invalid.append((title, subchapter, subsection))
            expected = lhi_structure.classify(title, row.get("topic_area"), row.get("subsection"))
            self.assertEqual((subchapter, subsection), expected, title)
        self.assertEqual(orphans, [])
        self.assertEqual(invalid, [])

    def test_chirs_leading_health_issues_tree_counts_to_210(self):
        rows = [
            row for row in _chirs_rows()
            if row["chapter"] == "08-leading-health-issues"
        ]
        tree = lhi_structure.tree_from_placements(rows)
        self.assertEqual(sum(item["indicators"] for item in tree), 210)
        titles = []
        for item in tree:
            self.assertEqual(
                item["indicators"],
                sum(child["indicators"] for child in item["subsections"]),
            )
            self.assertTrue(item["subsections"])
            for child in item["subsections"]:
                self.assertIn((item["title"], child["title"]), lhi_structure.ALLOWED)
        placed = {(row["subchapter"], row["subsection"], row["indicator_title"]) for row in rows}
        self.assertEqual(len(placed), 210)
        cancer = next(item for item in tree if item["id"] == "cancer")
        subsections = {child["title"]: child["indicators"] for child in cancer["subsections"]}
        self.assertEqual(subsections["Mortality"], 19)
        self.assertEqual(subsections["Incidence"], 16)
        self.assertEqual(subsections["Late-stage incidence"], 4)
        self.assertEqual(
            [item["title"] for item in tree],
            [
                "Cancer",
                "Cardiovascular disease",
                "Maternal, infant, and child health",
                "Respiratory disease",
                "Diabetes and metabolic disease",
                "Infectious diseases and STIs",
                "Occupational health",
            ],
        )

    def test_other_chapters_do_not_carry_a_subchapter(self):
        for row in _map_rows():
            if row["chapter"] == "08-leading-health-issues":
                continue
            self.assertEqual((row.get("subchapter") or "").strip(), "", row["indicator_title"])


class PayloadStructureTests(unittest.TestCase):
    def test_place_payload_keeps_lhi_subchapters_and_the_other_chapters(self):
        orange = place_payloads.build(SERIES, "Orange County")["payloads"]["orange-county"]
        ids = [chapter["id"] for chapter in orange["chapters"][:5]]
        self.assertEqual(ids, [item[0] for item in place_payloads.CHAPTERS])
        lhi = next(chapter for chapter in orange["chapters"] if chapter["id"] == "08-leading-health-issues")
        self.assertTrue(lhi["indicators"])
        self.assertTrue(lhi.get("subchapters"))
        names = [item["name"] for item in lhi["indicators"]]
        self.assertEqual(len(names), len(set(names)))
        for item in lhi["indicators"]:
            self.assertIn(item.get("subchapter"), lhi_structure.SUBCHAPTER_BY_TITLE)
            self.assertIn(
                (item["subchapter"], item["subsection"]),
                lhi_structure.ALLOWED,
            )
        tree_names = []
        for group in lhi["subchapters"]:
            matched = [item for item in lhi["indicators"] if item.get("subchapter") == group["title"]]
            self.assertEqual(len(matched), group["indicators"])
            tree_names.extend(item["name"] for item in matched)
        self.assertEqual(sorted(tree_names), sorted(names))
        cardio = next(
            item for item in lhi["indicators"]
            if item["name"] == "Age-adjusted cardiovascular disease hospitalization rate per 10,000"
        )
        self.assertEqual(cardio["subchapter"], "Cardiovascular disease")
        self.assertEqual(cardio["subsection"], "Overall cardiovascular disease")
        for chapter in orange["chapters"]:
            if chapter["id"] == "08-leading-health-issues":
                continue
            self.assertNotIn("subchapters", chapter)
            for item in chapter["indicators"]:
                self.assertFalse(item.get("subchapter"))

    def test_assign_rows_copies_subchapter_from_the_map(self):
        rows = chapter_map.assign_rows([{
            "indicator_name": "Age-adjusted all cancer mortality rate per 100,000",
            "chapter": "06-mortality",
            "type": "figure",
            "number": 1,
            "geography": "Orange County",
        }])
        chapters = {row["chapter"]: row for row in rows}
        self.assertEqual(chapters["08-leading-health-issues"]["subchapter"], "Cancer")
        self.assertEqual(chapters["08-leading-health-issues"]["subsection"], "Mortality")
        self.assertEqual(chapters["06-mortality"]["subsection"], "Leading causes of death")
        self.assertFalse(chapters["06-mortality"].get("subchapter"))


class FrontendStructureTests(unittest.TestCase):
    def test_dashboard_script_navigates_lhi_subchapters(self):
        script = (ROOT / "assets" / "js" / "place-flow.js").read_text(encoding="utf-8")
        self.assertIn('chapter.id === "08-leading-health-issues"', script)
        self.assertIn("renderLeadingHealthIssues", script)
        self.assertIn('role", "tablist"', script)
        self.assertIn('role", "tab"', script)
        self.assertIn('role", "tabpanel"', script)
        self.assertIn("cha-lhi-select", script)
        self.assertIn("fillSubchapter", script)
        self.assertIn("groupedSubchapters", script)
        self.assertIn("fillOverview", script)
        self.assertIn("What this chapter covers", script)
        self.assertIn("cha-lhi-request", script)
        css = (ROOT / "theme" / "extras.css").read_text(encoding="utf-8")
        self.assertIn(".cha-lhi-tabs", css)
        self.assertIn(".cha-lhi-select", css)
        self.assertIn(".cha-lhi-nav-toggle", css)
        self.assertIn(".cha-lhi-cards", css)
        self.assertIn("@media (max-width: 720px)", css)
        nav = (ROOT / "assets" / "js" / "lhi-nav.js").read_text(encoding="utf-8")
        self.assertIn("cha-lhi-nav-toggle", nav)
        self.assertIn('aria-expanded', nav)
        self.assertIn("Overview", nav)
        self.assertIn("maternal-infant-child-health", nav)
        self.assertIn("cha-lhi-request", nav)
        site = (ROOT / "assets" / "js" / "site.js").read_text(encoding="utf-8")
        self.assertIn("initLhiNav", site)
        self.assertIn("initStaticLhiPage", site)

    def test_sidebar_chevron_and_overview_hooks_are_present(self):
        nav = (ROOT / "assets" / "js" / "lhi-nav.js").read_text(encoding="utf-8")
        self.assertIn("Show Leading health issues topics", nav)
        self.assertIn("aria-controls", nav)
        self.assertIn("overview", nav)
        self.assertIn("occupational-health", nav)
        script = (ROOT / "assets" / "js" / "place-flow.js").read_text(encoding="utf-8")
        self.assertIn('id: "overview"', script)
        self.assertIn("fillOverview", script)
        self.assertIn("tracked for ${payload.place}", script)
        css = (ROOT / "theme" / "extras.css").read_text(encoding="utf-8")
        self.assertIn(".cha-lhi-nav-item.is-open .cha-lhi-nav-chevron", css)
        self.assertIn(".cha-lhi-nav-menu a.is-selected", css)
        self.assertIn("max-width: 100vw", css)
        nav_js = (ROOT / "assets" / "js" / "lhi-nav.js").read_text(encoding="utf-8")
        self.assertIn("quarto-sidebar", nav_js)
        self.assertIn("max-width: 991.98px", nav_js)

    def test_county_chapter_renderer_prints_subchapter_headings(self):
        import render_helpers
        from unittest.mock import patch

        rows = [
            {
                "indicator_name": "Age-adjusted all cancer mortality rate per 100,000",
                "chapter": "08-leading-health-issues",
                "type": "figure",
                "number": 1,
                "source": "Cancer Registry",
                "year": 2022,
                "geography": "Orange County",
                "value": 140.0,
                "comparison_value": 145.0,
                "comparison_label": "New York State",
                "unit": "per 100,000",
                "notes": "",
                "caption": "",
                "alt_text": "",
                "subchapter": "Cancer",
                "subsection": "Mortality",
                "suppressed": False,
            }
        ]
        with patch.object(render_helpers, "load", return_value=rows):
            html = render_helpers.render_chapter("08-leading-health-issues")
        self.assertIn('data-lhi-home', html)
        self.assertIn("What this chapter covers", html)
        self.assertIn("major chronic, infectious", html)
        self.assertIn('class="cha-lhi-card"', html)
        self.assertIn("Mortality", html)
        self.assertIn('data-lhi-topic="cancer"', html)
        self.assertIn('<h2 class="cha-subchapter">Cancer</h2>', html)
        self.assertIn('<h3 class="cha-subsection">Mortality</h3>', html)
        self.assertIn("<h4>Age-adjusted all cancer mortality rate per 100,000</h4>", html)


if __name__ == "__main__":
    unittest.main()
