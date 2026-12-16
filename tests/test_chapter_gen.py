"""Tests for scripts/chapter_gen.py. Run: pytest tests/test_chapter_gen.py"""
import copy
import json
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


def _install_fake_anthropic(monkeypatch, captured, usage, plan_text):
    """A stand-in for the Anthropic SDK. Records the request and never calls the network."""
    import types

    class _Block:
        def __init__(self, text):
            self.type = "text"
            self.text = text

    class _Message:
        def __init__(self):
            self.stop_reason = "end_turn"
            self.content = [_Block(plan_text)]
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
            self.beta = type("Beta", (), {"messages": _Messages()})()

    class _Bedrock:
        def __init__(self, *args, **kwargs):
            self.messages = _Messages()

    mod = types.ModuleType("anthropic")
    mod.Anthropic = _Anthropic
    mod.AnthropicBedrockMantle = _Bedrock
    for name in ("AuthenticationError", "PermissionDeniedError", "BadRequestError",
                 "RateLimitError", "APIConnectionError"):
        setattr(mod, name, type(name, (Exception,), {}))
    monkeypatch.setitem(sys.modules, "anthropic", mod)


def test_token_usage_prices_cache_reads_and_both_write_buckets():
    info = cg.token_usage({
        "input_tokens": 1000,
        "output_tokens": 200,
        "cache_read_input_tokens": 19000,
        "cache_creation_input_tokens": 500,
    })
    # 1000*4 + 200*20 + 19000*0.20 + 500*5, per million tokens.
    assert info == {"input": 1000, "output": 200, "cache_read": 19000, "cache_write": 500, "cost_usd": 0.0143}
    split = cg.token_usage({
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_input_tokens": 0,
        "cache_creation": {"ephemeral_5m_input_tokens": 400, "ephemeral_1h_input_tokens": 100},
    })
    # 400 * $5 + 100 * $8 per million.
    assert split["cache_write"] == 500
    assert split["cost_usd"] == 0.0028
    assert cg.token_usage(None)["cost_usd"] == 0


@pytest.mark.parametrize("provider", ["anthropic", "bedrock"])
def test_generate_caches_the_shared_prefix_and_prints_usage(provider, monkeypatch, capsys):
    captured = []
    usage = type("Usage", (), {
        "input_tokens": 1000,
        "output_tokens": 200,
        "cache_read_input_tokens": 19000,
        "cache_creation_input_tokens": 500,
    })()
    _install_fake_anthropic(monkeypatch, captured, usage, '{"county": "Zed"}')
    county = {"county": "Zed County", "state": "NY",
              "indicators": [{"id": "z1", "name": "Zed only indicator zzqq"}]}
    assert cg.generate_plan(county, TAX, provider=provider) == {"county": "Zed"}
    assert len(captured) == 1
    params = captured[0]
    # The breakpoint sits on the shared instructions, not on the whole request.
    assert "cache_control" not in params
    system = params["system"]
    assert system == [{
        "type": "text",
        "text": cg.build_system_prompt(),
        "cache_control": {"type": "ephemeral"},
    }]
    assert "Zed only indicator zzqq" not in system[0]["text"]
    user = params["messages"]
    assert user == [{"role": "user", "content": cg.build_user_message(county, TAX)}]
    assert "Zed only indicator zzqq" in user[0]["content"]
    assert "cache_control" not in user[0]["content"]
    err = capsys.readouterr().err
    assert err.strip() == "Tokens: input 1,000  output 200  cache-read 19,000  cache-write 500  est. cost $0.0143"


def test_eval_llm_prints_a_run_total_without_calling_the_api(tmp_path, monkeypatch, capsys):
    case = tmp_path / "tiny"
    case.mkdir()
    (case / "input.json").write_text(
        '{"county": "Tiny", "state": "NY", "indicators": [{"id": "t1", "name": "Total population"}]}\n',
        encoding="utf-8")
    (case / "gold.json").write_text(
        '{"expect": {"t1": {"chapter": "community-profile", "category": "population"}}}\n',
        encoding="utf-8")
    plan = {
        "county": "Tiny", "taxonomy_version": "x", "mortality_mode": "with_condition",
        "chapters": [], "assignments": [], "unassigned": [], "notes": [],
    }
    _install_fake_anthropic(monkeypatch, [], type("Usage", (), {
        "input_tokens": 10, "output_tokens": 4,
        "cache_read_input_tokens": 0, "cache_creation_input_tokens": 20,
    })(), json.dumps(plan))
    monkeypatch.setattr(cg, "CASES_DIR", tmp_path)
    monkeypatch.setattr(cg, "RUNS_DIR", cg.ROOT / "chapter-gen" / "eval" / "runs")
    assert cg.cmd_eval("llm", "anthropic", None, "us-east-1") == 1
    captured = capsys.readouterr()
    # 10*$4 + 4*$20 + 20*$5 per million tokens = $0.00022, shown to 4 places.
    line = "Tokens: input 10  output 4  cache-read 0  cache-write 20  est. cost $0.0002"
    assert line in captured.err
    assert line.replace("Tokens:", "Run total:", 1) in captured.out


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
