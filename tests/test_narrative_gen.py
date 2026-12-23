"""Offline tests for scripts/narrative_gen.py.

Run:
  pytest tests/test_narrative_gen.py
  python -m unittest tests.test_narrative_gen
"""
from __future__ import annotations

import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import narrative_gen as ng  # noqa: E402
import place_payloads  # noqa: E402
import render_helpers  # noqa: E402
import site_plan  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "orange_county_demographics_payload.json"
PLACE_FLOW = ROOT / "assets" / "js" / "place-flow.js"


def _payload():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _rows():
    return ng.indicator_rows(_payload(), "demographics")


def _good_narrative(rows=None, **overrides):
    rows = rows if rows is not None else _rows()
    indicators = []
    for row in rows:
        value = row["value"]
        unit = row["unit"] or ""
        year = row["year"]
        place = row["place"] or "Orange County"
        badge = row["reliability"]
        if badge == "Suppress" or row.get("suppressed"):
            paragraph = (
                f"The {year} {row['title']} for {place} is withheld "
                f"(Suppress: {row['reliability_reason']}). A suppressed value is not zero."
            )
        elif badge == "Caution":
            paragraph = (
                f"In {year}, {place}'s {row['title']} was {value} {unit}. "
                f"This estimate is Caution: {row['reliability_reason']} "
                "It is unstable and should be read with caution."
            )
        else:
            comparison = ""
            if row.get("comparison_value") is not None:
                comparison = (
                    f", compared with {row['comparison_label']} ({row['comparison_value']} {unit})"
                )
            assessed = ""
            if badge == "Not assessed":
                assessed = (
                    " Reliability was Not assessed: no event count, standard error, "
                    "or confidence interval was available."
                )
            paragraph = (
                f"In {year}, {place}'s {row['title']} was {value} {unit}{comparison}.{assessed}"
            )
        indicators.append({
            "indicator_id": row["indicator_id"],
            "title": row["title"],
            "paragraph": paragraph,
        })
    narrative = {
        "chapter_opening": (
            "Demographics describes who lives in Orange County. "
            "The chapter reports population, age, disability, births, and recent moves."
        ),
        "indicators": indicators,
        "closing_takeaway": "Orange County's total population is reported beside the state comparison.",
        "metadata": {
            "place": "Orange County",
            "chapter": "demographics",
            "model": "claude-sonnet-4-5",
            "generated_at": "2026-12-23T00:00:00Z",
        },
    }
    narrative.update(overrides)
    return narrative


def _badge_rows():
    return [
        {
            "indicator_id": "smoke-all",
            "title": "Percentage of adults who currently smoke",
            "unit": "percent",
            "source": "Example",
            "place": "Example County",
            "year": "2022",
            "value": 16.4,
            "comparison_value": 12.1,
            "comparison_label": "New York State",
            "notes": "",
            "reliability": "Reportable",
            "reliability_reason": "Cleared the checks on this example row",
            "suppressed": False,
            "years": [],
        },
        {
            "indicator_id": "smoke-hispanic",
            "title": "Percentage of adults who currently smoke, Hispanic",
            "unit": "percent",
            "source": "Example",
            "place": "Example County",
            "year": "2022",
            "value": 21.0,
            "comparison_value": 14.2,
            "comparison_label": "non-Hispanic White adults",
            "notes": "",
            "reliability": "Caution",
            "reliability_reason": "Relative standard error is 34%, above 30%.",
            "suppressed": False,
            "years": [],
        },
        {
            "indicator_id": "smoke-young",
            "title": "Percentage of adults who currently smoke, ages 18-24",
            "unit": "percent",
            "source": "Example",
            "place": "Example County",
            "year": "2022",
            "value": 9.7,
            "comparison_value": None,
            "comparison_label": "",
            "notes": "",
            "reliability": "Suppress",
            "reliability_reason": "Fewer than 10 events.",
            "suppressed": True,
            "years": [],
        },
        {
            "indicator_id": "smoke-unrated",
            "title": "Percentage of adults who currently smoke, unrated",
            "unit": "percent",
            "source": "Example",
            "place": "Example County",
            "year": "2022",
            "value": 15.0,
            "comparison_value": None,
            "comparison_label": "",
            "notes": "",
            "reliability": "Not assessed",
            "reliability_reason": "No event count, standard error, or confidence interval was available to rate this estimate.",
            "suppressed": False,
            "years": [],
        },
    ]


def _install_fake_anthropic(captured, narrative_text, usage=None):
    import types

    usage = usage or type("Usage", (), {
        "input_tokens": 1000,
        "output_tokens": 200,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    })()

    class _Block:
        def __init__(self, text):
            self.type = "text"
            self.text = text

    class _Message:
        def __init__(self):
            self.stop_reason = "end_turn"
            self.content = [_Block(narrative_text)]
            self.usage = usage

    class _Stream:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get_final_message(self):
            return _Message()

    class _Messages:
        def stream(self, **kwargs):
            captured.append(kwargs)
            return _Stream()

    class _Anthropic:
        def __init__(self, *args, **kwargs):
            self.messages = _Messages()

    class _Bedrock:
        def __init__(self, *args, **kwargs):
            self.messages = _Messages()

    mod = types.ModuleType("anthropic")
    mod.Anthropic = _Anthropic
    mod.AnthropicBedrockMantle = _Bedrock
    for name in ("AuthenticationError", "PermissionDeniedError", "BadRequestError",
                 "RateLimitError", "APIConnectionError"):
        setattr(mod, name, type(name, (Exception,), {}))
    sys.modules["anthropic"] = mod
    return mod


class PromptTests(unittest.TestCase):
    def test_prompt_includes_rules_schema_and_orange_county_rows(self):
        context = ng.chapter_context(_payload(), "demographics")
        prompt = ng.build_prompt(context)
        self.assertIn("Narrative rules for CHA indicator paragraphs", prompt)
        self.assertIn("MUST", prompt)
        self.assertIn("chapter_opening", prompt)
        self.assertIn("Orange County", prompt)
        self.assertEqual(len(context["indicators"]), 6)
        for row in context["indicators"]:
            self.assertIn(row["title"], prompt)
            self.assertIn(row["indicator_id"], prompt)
        self.assertIn("Total population", prompt)
        self.assertNotIn("ANTHROPIC_API_KEY", prompt)

    def test_prompt_command_reads_a_local_payload(self):
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            code = ng.main([
                "prompt", "--payload", str(FIXTURE),
                "--chapter", "demographics", "--place", "orange-county-ny",
            ])
        self.assertEqual(code, 0)
        text = buf.getvalue()
        self.assertIn("=== SYSTEM ===", text)
        self.assertIn("Percentage of population with disability", text)
        self.assertIn("Birth rate per 1,000 population", text)


class SchemaTests(unittest.TestCase):
    def test_schema_file_lists_the_required_keys(self):
        schema = ng.load_schema()
        self.assertEqual(
            schema["required"],
            ["chapter_opening", "indicators", "closing_takeaway", "metadata"],
        )
        self.assertEqual(
            schema["properties"]["metadata"]["required"],
            ["place", "chapter", "model", "generated_at"],
        )

    def test_good_narrative_matches_the_schema(self):
        self.assertEqual(ng.validate_schema(_good_narrative()), [])

    def test_schema_rejects_missing_and_extra_keys(self):
        bad = _good_narrative()
        del bad["closing_takeaway"]
        self.assertTrue(any("closing_takeaway" in e for e in ng.validate_schema(bad)))
        extra = _good_narrative()
        extra["notes"] = "no"
        self.assertTrue(any("unexpected keys" in e for e in ng.validate_schema(extra)))


class CheckRuleTests(unittest.TestCase):
    def test_good_orange_county_narrative_passes(self):
        errors, warnings = ng.check_narrative(_good_narrative(), _rows())
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_voice_rejects_first_person(self):
        narrative = _good_narrative()
        narrative["chapter_opening"] = "We describe our county for this department."
        errors, _ = ng.check_narrative(narrative, _rows())
        self.assertTrue(any("third person" in e for e in errors))

    def test_banned_phrases_are_rejected(self):
        samples = [
            "The change is alarming.",
            "This is a crisis.",
            "The rate skyrocketed.",
            "The rate plummeted.",
            "The gap is statistically significant.",
            "The result is clearly higher.",
            "The result is obviously higher.",
            "The county can leverage this.",
            "The estimate is robust.",
            "The chapter will delve into births.",
            "Residents should read the table.",
            "The county must act.",
            "The rate is worse than the state.",
            "The rate is better than the state.",
            "The value is about 16.4 percent.",
            "The value is approximately 16.4 percent.",
            "The value is roughly 16.4 percent.",
            "The county rate is 2 times higher.",
        ]
        for sentence in samples:
            narrative = _good_narrative()
            narrative["indicators"][0]["paragraph"] = sentence
            errors, _ = ng.check_narrative(narrative, _rows())
            self.assertTrue(errors, f"expected a ban for: {sentence}")

    def test_suppress_caution_and_not_assessed_rules(self):
        rows = _badge_rows()
        good = _good_narrative(rows)
        errors, _ = ng.check_narrative(good, rows)
        self.assertEqual(errors, [])

        leaked = copy.deepcopy(good)
        leaked["indicators"][2]["paragraph"] = (
            "The 2022 percentage for ages 18-24 is 9.7. The value is withheld and is not zero."
        )
        errors, _ = ng.check_narrative(leaked, rows)
        self.assertTrue(any("printed its numeric value" in e for e in errors))

        silent = copy.deepcopy(good)
        silent["indicators"][2]["paragraph"] = "The young-adult estimate is omitted."
        errors, _ = ng.check_narrative(silent, rows)
        self.assertTrue(any("withheld" in e for e in errors))
        self.assertTrue(any("not zero" in e for e in errors))

        no_caveat = copy.deepcopy(good)
        no_caveat["indicators"][1]["paragraph"] = (
            "In 2022, Example County's Hispanic smoking percentage was 21.0 percent."
        )
        errors, _ = ng.check_narrative(no_caveat, rows)
        self.assertTrue(any("Caution" in e for e in errors))

        mislabeled = copy.deepcopy(good)
        mislabeled["indicators"][3]["paragraph"] = (
            "In 2022, Example County's unrated smoking percentage was 15.0 percent. "
            "This estimate is unreliable and unstable."
        )
        errors, _ = ng.check_narrative(mislabeled, rows)
        self.assertTrue(any("Not assessed" in e for e in errors))

    def test_takeaway_must_be_one_sentence_without_recommendations(self):
        two = _good_narrative()
        two["closing_takeaway"] = "Population is counted. Births are counted too."
        errors, _ = ng.check_narrative(two, _rows())
        self.assertTrue(any("single sentence" in e for e in errors))

        rec = _good_narrative()
        rec["closing_takeaway"] = "The county must expand disability services."
        errors, _ = ng.check_narrative(rec, _rows())
        self.assertTrue(any("recommendation" in e or "Banned phrase" in e for e in errors))

    def test_every_indicator_must_be_covered(self):
        narrative = _good_narrative()
        dropped = narrative["indicators"].pop()
        errors, _ = ng.check_narrative(narrative, _rows())
        self.assertTrue(any("not covered" in e and dropped["indicator_id"] in e for e in errors))

    def test_check_command_reads_default_shape(self):
        narrative = _good_narrative()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "demographics.json"
            path.write_text(json.dumps(narrative), encoding="utf-8")
            buf = io.StringIO()
            with patch("sys.stdout", buf):
                code = ng.main([
                    "check", "--payload", str(FIXTURE), "--chapter", "demographics",
                    "--place", "orange-county", "--narrative", str(path),
                ])
        self.assertEqual(code, 0)
        self.assertIn("0 error(s)", buf.getvalue())


class PayloadLoadTests(unittest.TestCase):
    def test_place_and_chapter_aliases(self):
        self.assertEqual(ng.canonical_chapter("demographics"), "05-demographics")
        self.assertEqual(ng.chapter_file_slug("05-demographics"), "demographics")
        self.assertIn("orange-county", ng.place_candidates("orange-county-ny"))
        rows = ng.indicator_rows(_payload(), "05-demographics")
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["indicator_id"], site_plan.indicator_id(rows[0]["title"]))
        self.assertEqual(rows[-1]["title"], "Total population")
        self.assertEqual(rows[-1]["reliability"], "Not assessed")

    def test_from_live_uses_published_json_when_asked(self):
        payload = _payload()

        def fake_get(url):
            if url.endswith("/assets/places/orange-county.json"):
                return payload
            raise OSError(url)

        with patch.object(ng, "local_payload_paths", return_value=[]), \
             patch.object(ng, "_http_get_json", side_effect=fake_get):
            loaded = ng.load_place_payload("orange-county-ny", from_live=True)
        self.assertEqual(loaded["slug"], "orange-county")
        self.assertEqual(len(ng.indicator_rows(loaded, "demographics")), 6)

    def test_missing_payload_without_from_live_fails(self):
        with patch.object(ng, "local_payload_paths", return_value=[]):
            with self.assertRaises(FileNotFoundError):
                ng.load_place_payload("orange-county-ny", from_live=False)


class GenerateMockTests(unittest.TestCase):
    def tearDown(self):
        sys.modules.pop("anthropic", None)

    def test_generate_uses_mock_and_never_needs_a_real_key(self):
        narrative = _good_narrative()
        captured = []
        _install_fake_anthropic(captured, json.dumps(narrative))
        context = ng.chapter_context(_payload(), "demographics")
        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-not-a-real-key"}, clear=False):
            got = ng.generate_narrative(context, provider="anthropic", model="claude-sonnet-4-5")
        self.assertEqual(got["closing_takeaway"], narrative["closing_takeaway"])
        self.assertEqual(len(captured), 1)
        params = captured[0]
        self.assertEqual(params["model"], "claude-sonnet-4-5")
        self.assertIn("Orange County", params["messages"][0]["content"])
        self.assertEqual(params["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertNotIn("test-not-a-real-key", json.dumps(params))

    def test_generate_command_writes_out_and_runs_check(self):
        narrative = _good_narrative()
        captured = []
        _install_fake_anthropic(captured, json.dumps(narrative))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "demographics.json"
            err = io.StringIO()
            out_buf = io.StringIO()
            with patch("sys.stdout", out_buf), patch("sys.stderr", err):
                code = ng.main([
                    "generate", "--payload", str(FIXTURE), "--chapter", "demographics",
                    "--place", "orange-county-ny", "--out", str(out),
                ])
            self.assertEqual(code, 0)
            written = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(written["metadata"]["model"], "claude-sonnet-4-5")
            self.assertEqual(len(written["indicators"]), 6)
            self.assertIn("0 error(s)", out_buf.getvalue())
            self.assertIn("Tokens:", err.getvalue())
            self.assertNotIn("ANTHROPIC_API_KEY", err.getvalue())

    def test_bedrock_provider_is_mocked(self):
        narrative = _good_narrative()
        captured = []
        _install_fake_anthropic(captured, json.dumps(narrative))
        context = ng.chapter_context(_payload(), "demographics")
        got = ng.generate_narrative(context, provider="bedrock")
        self.assertEqual(got["metadata"]["model"], ng.DEFAULT_BEDROCK_MODEL)
        self.assertEqual(len(captured), 1)


class RenderIntegrationTests(unittest.TestCase):
    def test_static_chapter_is_unchanged_without_a_narrative_file(self):
        rows = [
            {
                "indicator_name": "Total population",
                "chapter": "05-demographics",
                "type": "figure",
                "number": 1,
                "source": "NCHS",
                "year": 2024,
                "geography": "Orange County",
                "value": 411767,
                "comparison_value": 19867248,
                "comparison_label": "New York State",
                "unit": "Population",
                "notes": "",
                "caption": "",
                "alt_text": "",
                "reliability": "Not assessed",
                "reliability_reason": "No event count, standard error, or confidence interval was available to rate this estimate.",
                "suppressed": False,
            }
        ]
        with patch.object(render_helpers, "load", return_value=rows), \
             patch.object(ng, "load_default_narrative", return_value=None), \
             patch.object(render_helpers, "_plotly_spec", return_value={"data": [], "layout": {}}):
            html = render_helpers.render_chapter("05-demographics")
        self.assertNotIn("cha-narrative", html)
        self.assertIn("<h2>Total population</h2>", html)
        self.assertIn("cha-readout", html)
        self.assertIn("cha-figure", html)

    def test_static_chapter_shows_opening_paragraph_and_takeaway(self):
        rows = [
            {
                "indicator_name": "Total population",
                "chapter": "05-demographics",
                "type": "figure",
                "number": 1,
                "source": "NCHS",
                "year": 2024,
                "geography": "Orange County",
                "value": 411767,
                "comparison_value": 19867248,
                "comparison_label": "New York State",
                "unit": "Population",
                "notes": "",
                "caption": "",
                "alt_text": "",
                "reliability": "Not assessed",
                "reliability_reason": "No event count, standard error, or confidence interval was available to rate this estimate.",
                "suppressed": False,
            }
        ]
        narrative = {
            "chapter_opening": "Demographics describes who lives in Orange County.",
            "indicators": [{
                "indicator_id": site_plan.indicator_id("Total population"),
                "title": "Total population",
                "paragraph": "In 2024, Orange County Total population was 411767 Population.",
            }],
            "closing_takeaway": "Orange County's total population is reported beside the state comparison.",
            "metadata": {
                "place": "Orange County",
                "chapter": "demographics",
                "model": "claude-sonnet-4-5",
                "generated_at": "2026-12-23T00:00:00Z",
            },
        }
        with patch.object(render_helpers, "load", return_value=rows), \
             patch.object(ng, "load_default_narrative", return_value=narrative), \
             patch.object(render_helpers, "_plotly_spec", return_value={"data": [], "layout": {}}):
            html = render_helpers.render_chapter("05-demographics")
        opening_at = html.find("Demographics describes who lives in Orange County.")
        paragraph_at = html.find("In 2024, Orange County Total population was 411767 Population.")
        figure_at = html.find("cha-figure")
        takeaway_at = html.find("Orange County's total population is reported beside the state comparison.")
        # Apostrophes stay in element text; narrative_html does not entity-escape them.
        self.assertGreater(opening_at, -1)
        self.assertGreater(paragraph_at, opening_at)
        self.assertGreater(figure_at, paragraph_at)
        self.assertGreater(takeaway_at, figure_at)
        self.assertIn("cha-narrative-opening", html)
        self.assertIn("cha-narrative-takeaway", html)

    def test_place_payload_attaches_narrative_only_when_the_file_exists(self):
        payload = _payload()
        demo = next(ch for ch in payload["chapters"] if ch["id"] == "05-demographics")
        self.assertNotIn("narrative", demo)

        narrative = {
            "chapter_opening": "Demographics describes who lives in Orange County.",
            "indicators": [{
                "indicator_id": site_plan.indicator_id("Total population"),
                "title": "Total population",
                "paragraph": "In 2024, Orange County Total population was 411767 Population.",
            }],
            "closing_takeaway": "Orange County's total population is reported beside the state comparison.",
            "metadata": {
                "place": "Orange County",
                "chapter": "demographics",
                "model": "test",
                "generated_at": "2026-12-23T00:00:00Z",
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "orange-county"
            folder.mkdir()
            (folder / "demographics.json").write_text(json.dumps(narrative), encoding="utf-8")
            attached = ng.attach_narratives(copy.deepcopy(payload), narratives_dir=Path(tmp))
        demo = next(ch for ch in attached["chapters"] if ch["id"] == "05-demographics")
        self.assertEqual(demo["narrative"]["chapter_opening"], narrative["chapter_opening"])
        untouched = ng.attach_narratives(copy.deepcopy(payload), narratives_dir=Path(tmp) / "missing")
        self.assertNotIn("narrative", next(ch for ch in untouched["chapters"] if ch["id"] == "05-demographics"))

    def test_dashboard_script_renders_narrative_when_present(self):
        script = PLACE_FLOW.read_text(encoding="utf-8")
        self.assertIn("narrativeParagraph", script)
        self.assertIn("cha-narrative-opening", script)
        self.assertIn("cha-narrative-takeaway", script)
        self.assertIn("attachNarratives", script)
        self.assertIn("chapter.intro", script)


if __name__ == "__main__":
    unittest.main()
