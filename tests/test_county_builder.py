"""Offline tests for the internal county CHA builder.

Run:
  pytest tests/test_county_builder.py
  python -m unittest tests.test_county_builder

These tests use only pyyaml, pytest, and pandas. They do not import plotly
and they do not make live network calls.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import county_builder as cb  # noqa: E402
import site_plan  # noqa: E402

PLACE_FLOW = ROOT / "assets" / "js" / "place-flow.js"
QUARTO = ROOT / "_quarto.yml"
GITIGNORE = ROOT / ".gitignore"


def _point(value=10):
    return [[2023, "2023", value, value - 1, 0, 0]]


def sample_payload():
    return {
        "place": "Orange County",
        "slug": "orange-county",
        "kind": "county",
        "region": "Mid-Hudson",
        "comparison": "New York State excluding NYC",
        "glance_note": "Each number is the latest year in the data file.",
        "glance": [],
        "chapters": [
            {
                "id": "05-demographics",
                "title": "Demographics",
                "intro": "Population counts explain every rate.",
                "indicators": [
                    {"name": "Total population", "points": _point(400000), "unit": "Population"},
                    {"name": "Percentage of population that is Hispanic", "points": _point(22.5), "unit": "percent"},
                ],
            },
            {
                "id": "06-mortality",
                "title": "Mortality",
                "intro": "Deaths are counted as rates.",
                "indicators": [
                    {"name": "Age-adjusted total mortality rate per 100,000", "points": _point(680), "unit": "per 100,000"},
                ],
            },
            {
                "id": "07-sdoh",
                "title": "Social determinants of health",
                "intro": "Income and housing.",
                "indicators": [
                    {"name": "Percentage of population in poverty", "points": _point(12.0), "unit": "percent"},
                ],
            },
            {
                "id": "08-leading-health-issues",
                "title": "Leading health issues",
                "intro": "Chronic conditions.",
                "indicators": [
                    {
                        "name": "Age-adjusted all cancer incidence rate per 100,000",
                        "points": _point(450),
                        "subchapter": "Cancer",
                        "subsection": "Incidence",
                    },
                    {
                        "name": "Age-adjusted asthma hospitalization rate per 10,000",
                        "points": _point(12),
                        "subchapter": "Respiratory disease",
                        "subsection": "Asthma",
                    },
                ],
                "subchapters": [
                    {"id": "cancer", "title": "Cancer", "indicators": 1, "subsections": [{"title": "Incidence", "indicators": 1}]},
                    {"id": "respiratory-disease", "title": "Respiratory disease", "indicators": 1, "subsections": [{"title": "Asthma", "indicators": 1}]},
                ],
            },
            {
                "id": "09-health-behaviors",
                "title": "Health behaviors",
                "intro": "Self-reported behaviors.",
                "indicators": [
                    {"name": "Percentage of adults who smoke", "points": _point(16.4), "unit": "percent"},
                ],
            },
        ],
    }


def sample_index():
    return {
        "places": [
            {"slug": "orange-county", "name": "Orange County", "kind": "county", "region": "Mid-Hudson"},
            {"slug": "albany-county", "name": "Albany County", "kind": "county", "region": "Capital Region"},
        ],
        "dropdown": {
            "all": [
                {"label": "Mid-Hudson", "options": [{"slug": "orange-county", "name": "Orange County"}]},
                {"label": "Capital Region", "options": [{"slug": "albany-county", "name": "Albany County"}]},
            ],
            "county": [
                {"slug": "albany-county", "name": "Albany County"},
                {"slug": "orange-county", "name": "Orange County"},
            ],
            "region": [],
        },
    }


def sample_narrative():
    cancer_id = site_plan.indicator_id("Age-adjusted all cancer incidence rate per 100,000")
    asthma_id = site_plan.indicator_id("Age-adjusted asthma hospitalization rate per 10,000")
    return {
        "chapter_opening": "This chapter covers leading health issues in Orange County.",
        "indicators": [
            {
                "indicator_id": cancer_id,
                "title": "Age-adjusted all cancer incidence rate per 100,000",
                "paragraph": "The 2023 cancer incidence rate is reported for Orange County.",
            },
            {
                "indicator_id": asthma_id,
                "title": "Age-adjusted asthma hospitalization rate per 10,000",
                "paragraph": "The 2023 asthma hospitalization rate is reported for Orange County.",
            },
        ],
        "closing_takeaway": "These rates describe the latest year in the file.",
        "metadata": {
            "place": "orange-county",
            "chapter": "leading-health-issues",
            "model": "fixture",
            "generated_at": "2026-01-01T00:00:00Z",
        },
    }


class BuilderHarness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "assets" / "places").mkdir(parents=True)
        (self.root / "assets" / "logos").mkdir(parents=True)
        (self.root / "client-builds").mkdir()
        (self.root / "builder").mkdir()
        (self.root / "data" / "narratives" / "orange-county-ny").mkdir(parents=True)
        (self.root / "county-config.yml").write_text((ROOT / "county-config.yml").read_text(encoding="utf-8"), encoding="utf-8")
        (self.root / "assets" / "logos" / "county-logo.svg").write_text("<svg></svg>", encoding="utf-8")
        (self.root / "builder" / "index.html").write_text("<html>builder</html>", encoding="utf-8")
        payload = sample_payload()
        (self.root / "assets" / "places" / "orange-county.json").write_text(json.dumps(payload), encoding="utf-8")
        (self.root / "assets" / "places" / "index.json").write_text(json.dumps(sample_index()), encoding="utf-8")
        (self.root / "data" / "narratives" / "orange-county-ny" / "leading-health-issues.json").write_text(
            json.dumps(sample_narrative()), encoding="utf-8"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def write_manifest(self, **overrides):
        manifest = cb.default_manifest("orange-county", sample_payload())
        manifest.update(overrides)
        path = self.root / "client-builds" / "orange-county.yml"
        cb.dump_yaml(path, manifest)
        return path, manifest


class InitAndValidationTests(BuilderHarness):
    def test_init_enables_every_chapter_subchapter_and_indicator(self):
        out = self.root / "client-builds" / "orange-county.yml"
        manifest = cb.init_manifest(self.root, "orange-county", out)
        self.assertTrue(out.exists())
        self.assertEqual(manifest["place_slug"], "orange-county")
        self.assertEqual(manifest["county_name"], "Orange County")
        self.assertEqual(
            manifest["include_chapters"],
            ["demographics", "mortality", "social-determinants", "leading-health-issues", "health-behaviors"],
        )
        self.assertIn("cancer", manifest["include_lhi_subchapters"])
        self.assertIn("respiratory-disease", manifest["include_lhi_subchapters"])
        self.assertEqual(manifest["exclude_indicators"], [])
        self.assertTrue(manifest["include_narratives"])

    def test_init_cli_writes_the_requested_file(self):
        out = self.root / "client-builds" / "orange-county.yml"
        with patch.object(cb, "ROOT", self.root):
            code = cb.main(["init", "--place", "orange-county", "--out", str(out)])
        self.assertEqual(code, 0)
        loaded = yaml.safe_load(out.read_text(encoding="utf-8"))
        self.assertEqual(loaded["place_slug"], "orange-county")

    def test_validate_rejects_bad_slug_and_color(self):
        with self.assertRaises(cb.BuilderError):
            cb.validate_manifest({"place_slug": "../etc", "county_name": "Orange County", "include_chapters": ["demographics"]})
        bad = cb.default_manifest("orange-county", sample_payload())
        bad["theme"]["primary_color"] = "navy"
        with self.assertRaises(cb.BuilderError):
            cb.validate_manifest(bad)

    def test_example_manifest_validates(self):
        raw = yaml.safe_load((ROOT / "client-builds" / "orange-county.example.yml").read_text(encoding="utf-8"))
        manifest = cb.validate_manifest(raw)
        self.assertEqual(manifest["hosted_url"], "https://orange-county.thruline.io")
        self.assertEqual(len(manifest["include_lhi_subchapters"]), 7)


class FilterAndBuildTests(BuilderHarness):
    def test_filter_chapters_lhi_and_indicators_updates_counts(self):
        manifest = cb.validate_manifest({
            **cb.default_manifest("orange-county", sample_payload()),
            "include_chapters": ["demographics", "leading-health-issues"],
            "include_lhi_subchapters": ["cancer"],
            "exclude_indicators": ["Total population"],
        })
        filtered, counts = cb.filter_payload(sample_payload(), manifest)
        ids = [chapter["id"] for chapter in filtered["chapters"]]
        self.assertEqual(ids, ["05-demographics", "08-leading-health-issues"])
        demo_names = [item["name"] for item in filtered["chapters"][0]["indicators"]]
        self.assertEqual(demo_names, ["Percentage of population that is Hispanic"])
        lhi = filtered["chapters"][1]
        self.assertEqual([item["name"] for item in lhi["indicators"]], ["Age-adjusted all cancer incidence rate per 100,000"])
        self.assertEqual([item["id"] for item in lhi["subchapters"]], ["cancer"])
        self.assertEqual(lhi["subchapters"][0]["indicators"], 1)
        self.assertEqual(counts["indicators"]["included"], 2)
        self.assertEqual(counts["indicators"]["excluded"], 5)
        self.assertEqual(counts["indicators"]["total"], 7)
        self.assertEqual(counts["chapters"]["included"], 2)
        self.assertGreaterEqual(counts["chapters"]["excluded"], 3)
        self.assertEqual(counts["lhi_subchapters"]["included_slugs"], ["cancer"])
        self.assertIn("respiratory-disease", counts["lhi_subchapters"]["excluded_slugs"])

    def test_exclude_matches_indicator_id(self):
        iid = site_plan.indicator_id("Percentage of adults who smoke")
        manifest = cb.validate_manifest({
            **cb.default_manifest("orange-county", sample_payload()),
            "exclude_indicators": [iid],
        })
        filtered, counts = cb.filter_payload(sample_payload(), manifest)
        names = [item["name"] for chapter in filtered["chapters"] for item in chapter["indicators"]]
        self.assertNotIn("Percentage of adults who smoke", names)
        self.assertEqual(counts["indicators"]["excluded"], 1)

    def test_narrative_filter_keeps_only_included_indicators(self):
        manifest = cb.validate_manifest({
            **cb.default_manifest("orange-county", sample_payload()),
            "include_lhi_subchapters": ["cancer"],
        })
        filtered, _counts = cb.filter_payload(sample_payload(), manifest)
        narrative = cb.filter_narrative(sample_narrative(), filtered)
        titles = [item["title"] for item in narrative["indicators"]]
        self.assertEqual(titles, ["Age-adjusted all cancer incidence rate per 100,000"])

    def test_build_writes_single_county_bundle(self):
        path, _manifest = self.write_manifest(
            include_chapters=["demographics", "leading-health-issues", "health-behaviors"],
            include_lhi_subchapters=["cancer"],
            exclude_indicators=["Percentage of adults who smoke"],
        )
        out = self.root / "builds" / "orange-county"
        summary = cb.build_bundle(self.root, path, out)
        config = yaml.safe_load((out / "county-config.yml").read_text(encoding="utf-8"))
        self.assertFalse(config["site"]["public_place_picker"])
        self.assertEqual(config["site"]["single_county_slug"], "orange-county")
        self.assertEqual(config["department"]["name"], "Orange County Department of Health")
        index = json.loads((out / "assets" / "places" / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(len(index["places"]), 1)
        self.assertEqual(index["places"][0]["slug"], "orange-county")
        payload = json.loads((out / "assets" / "places" / "orange-county.json").read_text(encoding="utf-8"))
        self.assertEqual([chapter["id"] for chapter in payload["chapters"]], [
            "05-demographics", "08-leading-health-issues", "09-health-behaviors",
        ])
        narrative_path = out / "data" / "narratives" / "orange-county" / "leading-health-issues.json"
        self.assertTrue(narrative_path.exists())
        narrative = json.loads(narrative_path.read_text(encoding="utf-8"))
        self.assertEqual(len(narrative["indicators"]), 1)
        written = json.loads((out / "build-summary.json").read_text(encoding="utf-8"))
        self.assertEqual(written["place_slug"], "orange-county")
        self.assertEqual(written["narratives"]["included"], 1)
        self.assertIn("generated_at", written)
        self.assertEqual(summary["indicators"]["included"], 3)

    def test_include_narratives_false_skips_narrative_files(self):
        path, _manifest = self.write_manifest(include_narratives=False)
        out = self.root / "builds" / "orange-county"
        summary = cb.build_bundle(self.root, path, out)
        self.assertEqual(summary["narratives"]["included"], 0)
        self.assertFalse((out / "data" / "narratives").exists())


class ApiHandlerTests(BuilderHarness):
    def decode(self, result):
        status, content_type, body = result
        payload = json.loads(body.decode("utf-8")) if body and "json" in content_type else body
        return status, payload

    def test_get_places_and_place_from_local_files(self):
        status, payload = self.decode(cb.handle_request(self.root, "GET", "/api/places"))
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["places"]), 2)
        status, payload = self.decode(cb.handle_request(self.root, "GET", "/api/place/orange-county"))
        self.assertEqual(status, 200)
        self.assertEqual(payload["slug"], "orange-county")

    def test_save_list_and_load_manifest(self):
        manifest = cb.default_manifest("orange-county", sample_payload())
        status, payload = self.decode(cb.handle_request(
            self.root, "POST", "/api/manifest/save", json.dumps(manifest).encode("utf-8")
        ))
        self.assertEqual(status, 200)
        self.assertEqual(payload["saved"], "client-builds/orange-county.yml")
        status, listed = self.decode(cb.handle_request(self.root, "GET", "/api/manifests"))
        self.assertEqual(status, 200)
        slugs = [item["slug"] for item in listed["manifests"]]
        self.assertIn("orange-county", slugs)
        status, loaded = self.decode(cb.handle_request(self.root, "GET", "/api/manifest/orange-county"))
        self.assertEqual(status, 200)
        self.assertEqual(loaded["county_name"], "Orange County")

    def test_build_endpoint_returns_summary(self):
        manifest = cb.default_manifest("orange-county", sample_payload())
        cb.save_manifest(self.root, manifest)
        status, payload = self.decode(cb.handle_request(
            self.root, "POST", "/api/build", json.dumps({"place_slug": "orange-county"}).encode("utf-8")
        ))
        self.assertEqual(status, 200)
        self.assertEqual(payload["place_slug"], "orange-county")
        self.assertTrue((self.root / "builds" / "orange-county" / "build-summary.json").exists())

    def test_path_traversal_is_rejected(self):
        for route in (
            "/api/place/../orange-county",
            "/api/place/..%2forange-county",
            "/api/manifest/../../county-config",
            "/api/manifest/orange-county/../../county-config.yml",
        ):
            status, payload = self.decode(cb.handle_request(self.root, "GET", route))
            self.assertEqual(status, 400, route)
            self.assertIn("error", payload)
        status, payload = self.decode(cb.handle_request(
            self.root,
            "POST",
            "/api/manifest/save",
            json.dumps({
                "place_slug": "../escape",
                "county_name": "Nope",
                "include_chapters": ["demographics"],
            }).encode("utf-8"),
        ))
        self.assertEqual(status, 400)
        self.assertFalse((self.root / "escape.yml").exists())
        status, payload = self.decode(cb.handle_request(
            self.root,
            "POST",
            "/api/build",
            json.dumps({"config": "../county-config.yml"}).encode("utf-8"),
        ))
        self.assertEqual(status, 400)

    def test_static_builder_index_is_served_and_parent_paths_are_blocked(self):
        status, content_type, body = cb.handle_request(self.root, "GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", content_type)
        self.assertIn(b"builder", body)
        status, _content_type, _body = cb.handle_request(self.root, "GET", "/../county-config.yml")
        self.assertEqual(status, 404)

    def test_from_live_uses_http_helper_without_real_network(self):
        live_root = self.root / "empty-live"
        live_root.mkdir()
        (live_root / "assets" / "places").mkdir(parents=True)

        def fake_get(url):
            if url.endswith("/index.json"):
                return sample_index()
            if url.endswith("/orange-county.json"):
                return sample_payload()
            raise FileNotFoundError(url)

        with patch.object(cb, "_http_get_json", side_effect=fake_get):
            status, payload = self.decode(cb.handle_request(live_root, "GET", "/api/places", from_live=True))
            self.assertEqual(status, 200)
            self.assertEqual(payload["places"][0]["slug"], "orange-county")
            status, payload = self.decode(cb.handle_request(live_root, "GET", "/api/place/orange-county", from_live=True))
            self.assertEqual(status, 200)
            self.assertEqual(payload["place"], "Orange County")


class RepoGuardTests(unittest.TestCase):
    def test_builder_is_not_a_quarto_input_and_builds_are_gitignored(self):
        quarto = QUARTO.read_text(encoding="utf-8")
        resources = quarto.split("resources:")[1].split("metadata-files:")[0]
        resource_lines = [line.strip() for line in resources.splitlines() if line.strip().startswith("-")]
        self.assertEqual(resource_lines, ["- assets", "- data/narratives"])
        self.assertNotIn("builder/", "\n".join(resource_lines))
        self.assertNotIn("builds/", "\n".join(resource_lines))
        self.assertIn("builds/", GITIGNORE.read_text(encoding="utf-8"))
        quartoignore = (ROOT / ".quartoignore").read_text(encoding="utf-8")
        self.assertIn("builder/", quartoignore)
        self.assertIn("builds/", quartoignore)
        self.assertTrue((ROOT / "builder" / "index.html").exists())
        self.assertTrue((ROOT / "builder" / "builder.js").exists())
        self.assertTrue((ROOT / "builder" / "builder.css").exists())

    def test_place_flow_auto_opens_a_single_county_index(self):
        script = PLACE_FLOW.read_text(encoding="utf-8")
        self.assertIn("places.length === 1", script)
        self.assertIn("openPlace(singlePlace.slug)", script)
        self.assertIn("show(\"pick\")", script)


if __name__ == "__main__":
    unittest.main()
