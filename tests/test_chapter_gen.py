"""Tests for scripts/chapter_gen.py. Run: pytest tests/test_chapter_gen.py"""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import chapter_gen as cg  # noqa: E402

TAX = cg.load_taxonomy()
EXAMPLES = sorted(p for p in cg.EXAMPLES_DIR.glob("*/") if (p / "input.json").exists())
CASES = sorted(p for p in cg.CASES_DIR.glob("*/") if (p / "input.json").exists())


def errors_for(plan, county_input):
    return cg.check_plan(plan, county_input, TAX)[0]


@pytest.mark.parametrize("ex", EXAMPLES, ids=lambda p: p.name)
def test_worked_examples_follow_every_rule(ex):
    # The model copies these, so they must be perfect.
    errors, warnings = cg.check_plan(cg.load_json(ex / "expected_plan.json"), cg.load_json(ex / "input.json"), TAX)
    assert errors == []
    # The small rural example has no group breakdowns on purpose; that is its only warning.
    assert [w for w in warnings if "broken down by group" not in w] == []


@pytest.mark.parametrize("case", CASES, ids=lambda p: p.name)
def test_gold_covers_every_indicator(case):
    ids = {i["id"] for i in cg.load_json(case / "input.json")["indicators"]}
    assert set(cg.load_json(case / "gold.json")["expect"]) == ids


@pytest.mark.parametrize("case", CASES, ids=lambda p: p.name)
def test_baseline_plans_are_valid(case):
    county_input = cg.load_json(case / "input.json")
    assert errors_for(cg.baseline_plan(county_input, TAX), county_input) == []


def test_examples_and_cases_do_not_overlap():
    names = lambda d: {i["name"].lower() for i in cg.load_json(d / "input.json")["indicators"]}
    example_names = set().union(*(names(e) for e in EXAMPLES))
    for case in CASES:
        overlap = (names(case) & example_names) - {"total population", "depression among adults", "infant mortality"}
        assert not overlap, f"{case.name} reuses example indicators: {overlap}"


@pytest.fixture
def good():
    ex = EXAMPLES[0]
    return cg.load_json(ex / "expected_plan.json"), cg.load_json(ex / "input.json")


def test_checker_catches_missing_indicator(good):
    plan, inp = good
    plan = copy.deepcopy(plan)
    plan["assignments"].pop()
    assert any("not placed anywhere" in e for e in errors_for(plan, inp))


def test_checker_catches_duplicate_placement(good):
    plan, inp = good
    plan = copy.deepcopy(plan)
    plan["unassigned"].append({"indicator_id": plan["assignments"][0]["indicator_id"], "reason": "x"})
    assert any("more than once" in e for e in errors_for(plan, inp))


def test_checker_catches_unknown_category(good):
    plan, inp = good
    plan = copy.deepcopy(plan)
    plan["assignments"][0]["category_id"] = "not-a-category"
    assert any("not listed under chapter" in e for e in errors_for(plan, inp))


def test_checker_catches_bad_title(good):
    plan, inp = good
    plan = copy.deepcopy(plan)
    plan["chapters"][0]["title"] = "Example County A Community Profile Indicators For Everyone"
    errs = errors_for(plan, inp)
    assert any("names the county" in e for e in errs)
    assert any("over" in e and "words" in e for e in errs)


def test_checker_requires_required_chapters(good):
    plan, inp = good
    plan = copy.deepcopy(plan)
    plan["chapters"] = [c for c in plan["chapters"] if c["chapter_id"] != "social-drivers"]
    assert any("Required chapter 'social-drivers' is missing" in e for e in errors_for(plan, inp))


def test_thin_county_keeps_required_chapters_as_data_gaps():
    inp = {"county": "Tiny County", "state": "MT",
           "indicators": [{"id": "t1", "name": "Total population"},
                          {"id": "t2", "name": "Life expectancy"},
                          {"id": "t3", "name": "Chlamydia rate"}]}
    plan = cg.baseline_plan(inp, TAX)
    assert errors_for(plan, inp) == []
    by_id = {c["chapter_id"]: c for c in plan["chapters"]}
    required = [c["id"] for c in TAX["chapters"] if c["requirement"] == "required"]
    assert all(r in by_id for r in required)
    assert by_id["social-drivers"]["data_gap"] is True
    assert by_id["infectious-disease"]["data_gap"] is False  # one indicator is enough
    assert "maternal-child" not in by_id  # expected chapters appear only with data
    assert any("Data gap" in n and "Social determinants" in n for n in plan["notes"])


def test_separate_mode_moves_deaths_to_mortality():
    inp = {"county": "Test County", "state": "NY", "settings": {"mortality_mode": "separate"},
           "indicators": [{"id": "t1", "name": "Age-adjusted lung cancer mortality rate per 100,000"},
                          {"id": "t2", "name": "Infant mortality rate"}]}
    plan = cg.baseline_plan(inp, TAX)
    got = {a["indicator_id"]: (a["chapter_id"], a["category_id"]) for a in plan["assignments"]}
    assert got["t1"] == ("mortality", "cancer-deaths")
    assert got["t2"] == ("maternal-child", "infant-health")


def test_default_keeps_deaths_with_condition():
    inp = {"county": "Test County", "state": "NY",
           "indicators": [{"id": "t1", "name": "Age-adjusted lung cancer mortality rate per 100,000"},
                          {"id": "t2", "name": "Lung cancer incidence rate"},
                          {"id": "t3", "name": "Breast cancer incidence rate"},
                          {"id": "t4", "name": "Life expectancy at birth"}]}
    plan = cg.baseline_plan(inp, TAX)
    t1 = next(a for a in plan["assignments"] if a["indicator_id"] == "t1")
    assert (t1["chapter_id"], t1["category_id"]) == ("chronic-disease", "cancer")
    assert "mortality" in t1["also_relevant_to"]
    t4 = next(a for a in plan["assignments"] if a["indicator_id"] == "t4")
    assert t4["chapter_id"] == "mortality"
    assert plan["mortality_mode"] == "with_condition"


def test_score_counts_alternates():
    gold = {"expect": {"x1": {"chapter": "chronic-disease", "category": "cancer", "alt_chapters": ["health-care-access"]},
                       "x2": {"chapter": "environmental-health", "category": "water", "alt_chapters": []},
                       "x3": {"unassigned": True}}}
    plan = {"assignments": [
        {"indicator_id": "x1", "chapter_id": "health-care-access", "category_id": "preventive-care-screening", "also_relevant_to": []},
        {"indicator_id": "x2", "chapter_id": "environmental-health", "category_id": "lead-toxics", "also_relevant_to": []}],
        "unassigned": [{"indicator_id": "x3", "reason": "junk"}]}
    s = cg.score_plan(plan, gold)
    assert s["chapter_accuracy"] == 1.0
    assert s["category_accuracy"] == 0.0
    assert s["unassigned_recall"] == 1.0
