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
    assert warnings == []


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


def test_checker_catches_small_chapter(good):
    plan, inp = good
    plan = copy.deepcopy(plan)
    # Move all but one maternal-child indicator out: one left, below the minimum.
    mc = [a for a in plan["assignments"] if a["chapter_id"] == "maternal-child"]
    for a in mc[1:]:
        plan["unassigned"].append({"indicator_id": a["indicator_id"], "reason": "test"})
        plan["assignments"].remove(a)
    assert any("Fold it into other-health-topics" in e for e in errors_for(plan, inp))


def test_with_condition_keeps_deaths_with_condition():
    inp = {"county": "Test County", "state": "NY", "settings": {"mortality_mode": "with_condition"},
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


def test_score_counts_alternates_and_folds():
    gold = {"expect": {"x1": {"chapter": "chronic-disease", "category": "cancer", "alt_chapters": ["health-care-access"]},
                       "x2": {"chapter": "environmental-health", "category": "water", "alt_chapters": []},
                       "x3": {"unassigned": True}}}
    plan = {"assignments": [
        {"indicator_id": "x1", "chapter_id": "health-care-access", "category_id": "preventive-care-screening", "also_relevant_to": []},
        {"indicator_id": "x2", "chapter_id": "other-health-topics", "category_id": "environmental-health", "also_relevant_to": ["environmental-health"]}],
        "unassigned": [{"indicator_id": "x3", "reason": "junk"}]}
    s = cg.score_plan(plan, gold)
    assert s["chapter_accuracy"] == 1.0
    assert s["unassigned_recall"] == 1.0
