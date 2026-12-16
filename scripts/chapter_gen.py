#!/usr/bin/env python3
"""Plan CHA chapters from a county's indicator list.

Plain-language guide: chapter-gen/README.md

Commands (run from the repo root):

  python scripts/chapter_gen.py prompt   --input chapter-gen/examples/ex01-nys-county/input.json
      Print the full prompt. Paste it into any chat model to try it by hand.

  python scripts/chapter_gen.py baseline --input FILE [--out PLAN]
      Make a plan with keyword rules only. No AI, no cost. A yardstick the
      model has to beat, and a fallback.

  python scripts/chapter_gen.py generate --input FILE [--out PLAN] [--provider anthropic|bedrock]
      Ask Claude for a plan. Needs `pip install anthropic` and credentials
      (`ant auth login` or ANTHROPIC_API_KEY; for Bedrock, your AWS sign-in).
      Prints input, output, cache-read, and cache-write tokens, and an
      estimated cost, from the API usage fields.

  python scripts/chapter_gen.py check    --input FILE --plan PLAN
      Check a plan against the house rules. Exit code 1 if it breaks one.

  python scripts/chapter_gen.py score    --plan PLAN --gold GOLD
      Compare a plan with a hand-checked answer key.

  python scripts/chapter_gen.py eval     [--engine baseline|llm]
      Run every case in chapter-gen/eval/cases and print a scorecard.

From plan to website (chapter-gen/README.md, "From plan to website"):

  python scripts/chapter_gen.py input-from-rows --rows data/athena/indicators_public.csv [--out FILE]
      Make the indicator list from the rows the site publishes (the
      publish workflow saves them as the "athena-rows" download).
      Default out: chapter-gen/plans/<client_id>.input.json

  python scripts/chapter_gen.py pages    --plan chapter-gen/plans/<client_id>.plan.json
      Make the site's chapter pages, menus, and home-page list from an
      approved plan. Commit what it writes.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import site_plan  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
GEN_DIR = ROOT / "chapter-gen"
TAXONOMY_PATH = GEN_DIR / "taxonomy.yml"
SPEC_PATH = GEN_DIR / "SPEC.md"
PLAN_SCHEMA_PATH = GEN_DIR / "schema" / "chapter_plan.schema.json"
EXAMPLES_DIR = GEN_DIR / "examples"
CASES_DIR = GEN_DIR / "eval" / "cases"
RUNS_DIR = GEN_DIR / "eval" / "runs"

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_BEDROCK_MODEL = "anthropic.claude-opus-5-5"

# Pass marks for `eval`, per engine. Claude has to clear a higher bar than the
# keyword rules, which are only a yardstick and a fallback (CI runs them on
# every pull request, so their bar stays where they can reach it).
PASS_MARKS = {
    "llm": {"chapter": 0.95, "category": 0.95},
    "baseline": {"chapter": 0.90, "category": 0.80},
}

# USD per million tokens for Claude Opus 5.5 (DEFAULT_MODEL, and
# DEFAULT_BEDROCK_MODEL). This script sends a 5-minute cache breakpoint
# (cache_control type "ephemeral"): cache writes are 1.25x input, cache reads
# are $0.20. cache_write_1h is only used when the response splits writes into
# the 1-hour bucket (2x input). Verify against
# https://platform.claude.com/docs/en/about-claude/pricing before trusting a
# dollar figure. A different --model, or Bedrock, can charge something else.
TOKEN_PRICES_USD_PER_MILLION = {
    "input": 4.0,
    "output": 20.0,
    "cache_read": 0.20,
    "cache_write_5m": 5.0,
    "cache_write_1h": 8.0,
}


# ── loading ───────────────────────────────────────────────────────────

def load_json(path: Path | str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_taxonomy(path: Path = TAXONOMY_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def effective_rules(taxonomy: dict, county_input: dict) -> dict:
    """taxonomy.yml rules, with the county file's `settings` on top."""
    rules = dict(taxonomy["rules"])
    rules.update(county_input.get("settings") or {})
    return rules


def chapter_index(taxonomy: dict) -> dict:
    return {c["id"]: c for c in taxonomy["chapters"]}


def category_index(taxonomy: dict) -> dict:
    """category id -> (chapter id, category dict)."""
    out = {}
    for ch in taxonomy["chapters"]:
        for cat in ch["categories"]:
            out[cat["id"]] = (ch["id"], cat)
    return out


# ── offline baseline ─────────────────────────────────────────────────

def _matches(patterns, text: str) -> bool:
    return any(re.search(p, text) for p in patterns)


_BREAKDOWN_PHRASES = (r"\b(by|and)\s+(age|sex|race|ethnicity|zip code|municipality|school district|grade|"
                      r"minor civil division|maternal age)\b(\s*(,|and)\s*(age|sex|race|ethnicity|zip code)\b)*")


def _score_categories(taxonomy: dict, ind: dict, skip_chapters=()) -> list[tuple[float, str, str]]:
    """Rank (score, chapter id, category id) by keyword hits.

    A hit in the indicator name counts more than a hit in its topic or
    subgroup, and longer keywords count a little more (they are more
    specific)."""
    # "by Race and Ethnicity", "by ZIP Code" describe the breakdown, not the
    # topic (SPEC rule 5), so they must not pull a row into Community profile.
    name = re.sub(_BREAKDOWN_PHRASES, " ", ind.get("name", "").lower())
    context = " ".join([ind.get("topic", ""), ind.get("subgroup", "")]).lower()
    ranked = []
    for order, ch in enumerate(taxonomy["chapters"]):
        if ch["id"] in skip_chapters:
            continue
        for cat in ch["categories"]:
            score = 0.0
            for kw in cat.get("keywords", []):
                weight = 1 + len(kw) / 25
                if re.search(kw, name):
                    score += 2 * weight
                elif context and re.search(kw, context):
                    score += weight
            if score > 0:
                # Earlier chapters win ties.
                ranked.append((score - order / 1000, ch["id"], cat["id"]))
    ranked.sort(reverse=True)
    return ranked


_DEATH_CATEGORY = {
    "cancer": "cancer-deaths",
    "heart-disease-stroke": "heart-stroke-deaths",
    "diabetes-kidney": "chronic-disease-deaths",
    "respiratory": "chronic-disease-deaths",
    "liver-digestive": "chronic-disease-deaths",
    "other-chronic": "chronic-disease-deaths",
}
_DEATH_CHAPTER = {
    "injury-violence": "injury-overdose-deaths",
    "mental-health-substance-use": "injury-overdose-deaths",
}


def _strip_death_words(text: str, taxonomy: dict) -> str:
    """Drop the generic death words so the cause is what matches."""
    return re.sub(r"\b(mortality|deaths?|fatalit\w*|died)\b", " ", text)


def baseline_plan(county_input: dict, taxonomy: dict) -> dict:
    rules = effective_rules(taxonomy, county_input)
    mode = rules["mortality_mode"]
    chapters = chapter_index(taxonomy)
    assignments, unassigned = [], []

    for ind in county_input["indicators"]:
        name = ind.get("name", "").lower()
        is_death = _matches(taxonomy["death_keywords"], name)
        is_infant_death = is_death and _matches(taxonomy["infant_maternal_death_keywords"], name)
        ranked = _score_categories(taxonomy, ind, skip_chapters=("mortality",))
        overall = _score_categories(
            {"chapters": [chapters["mortality"]]}, {"name": name}
        )

        if is_infant_death:
            if re.search(r"infant|neonatal|perinatal|fetal|sids|sudden unexpected", name):
                cat = "infant-health"
            elif "maternal" in name:
                cat = "prenatal-care"
            else:
                cat = "child-adolescent-health"
            a = _assign(ind, "maternal-child", cat, ["mortality"], "high",
                        "infant, child, or maternal death stays with maternal and child health")
        elif is_death and overall:
            a = _assign(ind, "mortality", overall[0][2], [], "high", "overall death measure")
        elif is_death:
            cause = _score_categories(
                taxonomy, {**ind, "name": _strip_death_words(name, taxonomy)},
                skip_chapters=("mortality", "community-profile", "health-equity"),
            )
            cause_ch, cause_cat = (cause[0][1], cause[0][2]) if cause else (None, None)
            if mode == "separate" or cause_ch is None:
                death_cat = _DEATH_CATEGORY.get(cause_cat) or _DEATH_CHAPTER.get(cause_ch) or "other-deaths"
                also = [cause_ch] if cause_ch else []
                a = _assign(ind, "mortality", death_cat, also, "medium" if cause_ch else "low",
                            "death measure, mortality_mode separate")
            else:
                a = _assign(ind, cause_ch, cause_cat, ["mortality"], "medium",
                            "death measure kept with its condition")
        elif ranked:
            score, ch_id, cat_id = ranked[0]
            also = []
            for _, other_ch, _ in ranked[1:]:
                if other_ch != ch_id and other_ch not in also:
                    also.append(other_ch)
                if len(also) == 1:
                    break
            conf = "high" if score >= 4 else "medium" if score >= 2 else "low"
            a = _assign(ind, ch_id, cat_id, also, conf, "keyword match")
            a["_ranked"] = ranked
        else:
            unassigned.append({"indicator_id": ind["id"], "reason": "no keyword in the taxonomy matched"})
            continue
        assignments.append(a)

    notes = []
    # Health equity only when enough disparity measures.
    _fold_equity(assignments, rules, notes)
    required = [c for c in taxonomy["chapters"] if c.get("requirement") == "required"]
    used = {a["chapter_id"] for a in assignments}
    for ch in required:
        if ch["id"] not in used:
            notes.append(f"Data gap: no indicators for required chapter '{ch['title']}'. Find data before publishing.")
    if not _has_stratified(county_input):
        notes.append("No indicators are broken down by race, ethnicity, sex, age, or place. "
                     "PHAB 1.1.1 and NYS guidance require the CHA to show disparities.")

    for a in assignments:
        a.pop("_ranked", None)
        a["also_relevant_to"] = [c for c in a["also_relevant_to"] if c and c != a["chapter_id"]]

    plan = {
        "county": county_input["county"],
        "taxonomy_version": taxonomy["version"],
        "mortality_mode": mode,
        "chapters": _chapters_for(assignments, taxonomy),
        "assignments": assignments,
        "unassigned": unassigned,
        "notes": notes,
    }
    return plan


def _assign(ind, chapter_id, category_id, also, confidence, reason):
    return {
        "indicator_id": ind["id"],
        "chapter_id": chapter_id,
        "category_id": category_id,
        "also_relevant_to": list(also),
        "confidence": confidence,
        "reason": reason,
    }


def _fold_equity(assignments, rules, notes):
    eq = [a for a in assignments if a["chapter_id"] == "health-equity"]
    if not eq or len(eq) >= rules["equity_chapter_min_indicators"]:
        return
    for a in eq:
        nxt = next((r for r in a.get("_ranked", []) if r[1] != "health-equity"), None)
        if nxt:
            a["chapter_id"], a["category_id"] = nxt[1], nxt[2]
            a["also_relevant_to"] = ["health-equity"]
            a["reason"] = "disparity measure; too few for a health equity chapter"
    notes.append(f"Only {len(eq)} disparity measure(s): no health equity chapter.")


# A name like "Infant mortality, Black non-Hispanic" or "... by race" counts as
# broken down by group. "Percent Hispanic" alone is a demographic, not a breakdown.
_STRATIFIED_WORDS = r"(, (black|white|hispanic|latino|asian|male|female|ages? \d)|\bby (race|ethnicity|sex|age|zip|census tract)|\bratio of\b|disparit)"


def _has_stratified(county_input: dict) -> bool:
    for ind in county_input["indicators"]:
        if ind.get("stratifier") or re.search(_STRATIFIED_WORDS, ind.get("name", "").lower()):
            return True
    return False


def _chapters_for(assignments, taxonomy) -> list[dict]:
    cats = category_index(taxonomy)
    used: dict[str, list[str]] = {}
    for a in assignments:
        lst = used.setdefault(a["chapter_id"], [])
        if a["category_id"] not in lst:
            lst.append(a["category_id"])
    out = []
    order = 0
    for ch in taxonomy["chapters"]:
        gap = ch["id"] not in used
        if gap and ch.get("requirement") != "required":
            continue
        order += 1
        # Keep the taxonomy's category order.
        categories = [{"category_id": c, "title": cats[c][1]["title"]}
                      for c in cats if c in used.get(ch["id"], [])]
        out.append({
            "chapter_id": ch["id"],
            "title": ch["title"],
            "order": order,
            "from_taxonomy": True,
            "data_gap": gap,
            "rationale": "Required chapter with no indicators yet." if gap else "",
            "categories": categories,
        })
    return out


# ── validation ───────────────────────────────────────────────────────

def check_plan(plan: dict, county_input: dict, taxonomy: dict) -> tuple[list[str], list[str]]:
    """Return (errors, warnings). Errors break a house rule."""
    errors, warnings = [], []
    rules = effective_rules(taxonomy, county_input)
    tax_chapters = chapter_index(taxonomy)
    tax_cats = category_index(taxonomy)

    for key in ["county", "taxonomy_version", "mortality_mode", "chapters", "assignments", "unassigned", "notes"]:
        if key not in plan:
            errors.append(f"Plan is missing '{key}'.")
    if errors:
        return errors, warnings

    if plan["mortality_mode"] != rules["mortality_mode"]:
        errors.append(f"mortality_mode is '{plan['mortality_mode']}' but the rules say '{rules['mortality_mode']}'.")

    # Every indicator exactly once.
    input_ids = [i["id"] for i in county_input["indicators"]]
    dup_inputs = {i for i in input_ids if input_ids.count(i) > 1}
    if dup_inputs:
        errors.append(f"Input file repeats indicator ids: {sorted(dup_inputs)}")
    seen: dict[str, int] = {}
    for a in plan["assignments"]:
        seen[a["indicator_id"]] = seen.get(a["indicator_id"], 0) + 1
    for u in plan["unassigned"]:
        seen[u["indicator_id"]] = seen.get(u["indicator_id"], 0) + 1
    missing = [i for i in input_ids if i not in seen]
    extra = [i for i in seen if i not in set(input_ids)]
    twice = [i for i, n in seen.items() if n > 1]
    if missing:
        errors.append(f"{len(missing)} indicator(s) not placed anywhere: {missing[:10]}")
    if extra:
        errors.append(f"Plan lists indicator ids that are not in the input: {extra[:10]}")
    if twice:
        errors.append(f"Indicator(s) placed more than once: {twice[:10]}")

    # Chapters.
    plan_chapters = {}
    for ch in plan["chapters"]:
        cid = ch["chapter_id"]
        if cid in plan_chapters:
            errors.append(f"Chapter '{cid}' is listed twice.")
        plan_chapters[cid] = ch
        if ch["from_taxonomy"] and cid not in tax_chapters:
            errors.append(f"Chapter '{cid}' says from_taxonomy but is not in taxonomy.yml.")
        if not ch["from_taxonomy"] and not ch["rationale"].strip():
            errors.append(f"New chapter '{cid}' needs a rationale.")
        cat_ids = [c["category_id"] for c in ch["categories"]]
        if len(cat_ids) != len(set(cat_ids)):
            errors.append(f"Chapter '{cid}' repeats a category.")
        if len(cat_ids) > rules["max_categories_per_chapter"]:
            errors.append(f"Chapter '{cid}' has {len(cat_ids)} categories (max {rules['max_categories_per_chapter']}).")
        _check_title(ch["title"], f"Chapter '{cid}'", plan["county"], rules, errors, warnings)
        for c in ch["categories"]:
            _check_title(c["title"], f"Category '{c['category_id']}'", plan["county"], rules, errors, warnings)
    if len(plan_chapters) > rules["max_chapters"]:
        errors.append(f"{len(plan_chapters)} chapters (max {rules['max_chapters']}).")
    orders = [ch["order"] for ch in plan["chapters"]]
    if sorted(orders) != list(range(1, len(orders) + 1)):
        warnings.append("Chapter order numbers are not 1, 2, 3, ... with no gaps.")

    # Assignments.
    counts: dict[str, int] = {}
    for a in plan["assignments"]:
        cid = a["chapter_id"]
        counts[cid] = counts.get(cid, 0) + 1
        if cid not in plan_chapters:
            errors.append(f"{a['indicator_id']}: chapter '{cid}' is not in the plan's chapter list.")
            continue
        if a["category_id"] not in {c["category_id"] for c in plan_chapters[cid]["categories"]}:
            errors.append(f"{a['indicator_id']}: category '{a['category_id']}' is not listed under chapter '{cid}'.")
        if cid in a["also_relevant_to"]:
            errors.append(f"{a['indicator_id']}: also_relevant_to repeats its own chapter.")
        for other in a["also_relevant_to"]:
            if other not in tax_chapters and other not in plan_chapters:
                errors.append(f"{a['indicator_id']}: also_relevant_to names unknown chapter '{other}'.")
        if a["confidence"] not in ("high", "medium", "low"):
            errors.append(f"{a['indicator_id']}: confidence must be high, medium, or low.")
        if a["confidence"] == "low":
            warnings.append(f"{a['indicator_id']}: low confidence, have a person look at it.")

    for tax_ch in taxonomy["chapters"]:
        if tax_ch.get("requirement") == "required" and tax_ch["id"] not in plan_chapters:
            errors.append(f"Required chapter '{tax_ch['id']}' is missing. List it with data_gap true if there is no data.")
    for cid, ch in plan_chapters.items():
        n = counts.get(cid, 0)
        tax = tax_chapters.get(cid, {})
        gap = ch.get("data_gap", False)
        if n == 0 and not gap:
            errors.append(f"Chapter '{cid}' has no indicators. Drop it, or mark data_gap if it is required.")
        if n == 0 and gap and tax.get("requirement") != "required":
            errors.append(f"Chapter '{cid}' is not required, so leave it out instead of marking a data gap.")
        if n > 0 and gap:
            errors.append(f"Chapter '{cid}' has indicators but is marked data_gap.")
        if gap and not any(ch["title"].lower() in note.lower() or cid in note for note in plan["notes"]):
            warnings.append(f"Chapter '{cid}' is a data gap; say so in notes.")
        if not ch["from_taxonomy"] and n < rules["allow_new_chapter_min_indicators"]:
            errors.append(
                f"New chapter '{cid}' has {n} indicator(s); a new chapter needs at least "
                f"{rules['allow_new_chapter_min_indicators']}."
            )
        used_cats = {a["category_id"] for a in plan["assignments"] if a["chapter_id"] == cid}
        for c in ch["categories"]:
            if c["category_id"] not in used_cats:
                warnings.append(f"Category '{c['category_id']}' in '{cid}' has no indicators.")
    if "health-equity" in plan_chapters and counts.get("health-equity", 0) < rules["equity_chapter_min_indicators"]:
        errors.append("Health equity chapter has too few disparity measures; put them with their topics.")
    if not _has_stratified(county_input):
        warnings.append("No indicator is broken down by group. A CHA must show disparities (PHAB 1.1.1, NYS guidance).")

    # Mortality rule (a warning: the keyword test can be wrong).
    by_id = {i["id"]: i for i in county_input["indicators"]}
    for a in plan["assignments"]:
        name = by_id.get(a["indicator_id"], {}).get("name", "").lower()
        if not _matches(taxonomy["death_keywords"], name):
            continue
        infant = _matches(taxonomy["infant_maternal_death_keywords"], name)
        if infant and a["chapter_id"] != "maternal-child":
            warnings.append(f"{a['indicator_id']}: infant or maternal death measure is not in maternal-child.")
        elif not infant and rules["mortality_mode"] == "separate" and a["chapter_id"] != "mortality":
            warnings.append(f"{a['indicator_id']}: looks like a death measure but is not in mortality (mode separate).")
        elif (not infant and rules["mortality_mode"] == "with_condition" and a["chapter_id"] != "mortality"
              and "mortality" not in a["also_relevant_to"]):
            warnings.append(f"{a['indicator_id']}: death measure should list mortality in also_relevant_to.")
        elif (not infant and rules["mortality_mode"] == "with_condition" and a["chapter_id"] == "mortality"
              and a["category_id"] not in ("overall-mortality", "leading-causes", "premature-death")):
            warnings.append(f"{a['indicator_id']}: cause-specific death belongs with its condition (mode with_condition).")

    return errors, warnings


def _check_title(title, label, county, rules, errors, warnings):
    words = title.split()
    if not words:
        errors.append(f"{label} has an empty title.")
        return
    if len(words) > rules["title_max_words"]:
        errors.append(f"{label} title '{title}' is over {rules['title_max_words']} words.")
    lowered = " ".join(title.lower().split())
    full = " ".join(county.lower().split())
    core = " ".join(county.lower().replace("county", " ").split())
    if (full and full in lowered) or (core and re.search(rf"\b{re.escape(core)}\b", lowered)):
        errors.append(f"{label} title '{title}' names the county.")
    if title.lower().rstrip().endswith("indicators"):
        errors.append(f"{label} title '{title}' ends in 'Indicators'.")
    allowed = set(rules.get("allowed_acronyms", []))
    capitalized = [w for w in words[1:] if w[:1].isupper() and w.strip(",") not in allowed]
    if len(words) > 2 and len(capitalized) >= (len(words) - 1) / 2:
        warnings.append(f"{label} title '{title}' looks like Title Case; house style is sentence case.")


# ── scoring against an answer key ────────────────────────────────────

def score_plan(plan: dict, gold: dict) -> dict:
    """gold = {"expect": {indicator_id: {"chapter", "category", "alt_chapters"} | {"unassigned": true}}}"""
    placed = {a["indicator_id"]: a for a in plan.get("assignments", [])}
    left_out = {u["indicator_id"] for u in plan.get("unassigned", [])}
    ch_total = ch_ok = cat_total = cat_ok = un_total = un_ok = false_unassigned = 0
    misses = []
    for ind_id, exp in gold["expect"].items():
        if exp.get("unassigned"):
            un_total += 1
            if ind_id in left_out:
                un_ok += 1
            else:
                got = placed.get(ind_id, {}).get("chapter_id", "missing")
                misses.append(f"{ind_id}: expected unassigned, got {got}")
            continue
        ch_total += 1
        got = placed.get(ind_id)
        if got is None:
            if ind_id in left_out:
                false_unassigned += 1
            misses.append(f"{ind_id}: expected {exp['chapter']}/{exp['category']}, got "
                          f"{'unassigned' if ind_id in left_out else 'missing'}")
            continue
        got_ch = got["chapter_id"]
        ok_chapters = [exp["chapter"]] + exp.get("alt_chapters", [])
        if got_ch in ok_chapters:
            ch_ok += 1
        else:
            misses.append(f"{ind_id}: expected {exp['chapter']}/{exp['category']}, got {got['chapter_id']}/{got['category_id']}")
        if got_ch == exp["chapter"]:
            cat_total += 1
            if got["category_id"] == exp["category"]:
                cat_ok += 1
            else:
                misses.append(f"{ind_id}: right chapter, expected category {exp['category']}, got {got['category_id']}")
    return {
        "chapter_accuracy": ch_ok / ch_total if ch_total else 1.0,
        "category_accuracy": cat_ok / cat_total if cat_total else 1.0,
        "unassigned_recall": un_ok / un_total if un_total else 1.0,
        "wrongly_unassigned": false_unassigned,
        "misses": misses,
    }


# ── prompt + model call ──────────────────────────────────────────────

def build_system_prompt(taxonomy_text: str | None = None) -> str:
    spec = SPEC_PATH.read_text(encoding="utf-8")
    taxonomy_text = taxonomy_text or TAXONOMY_PATH.read_text(encoding="utf-8")
    parts = [spec, "\n\n# Taxonomy (taxonomy.yml)\n\n```yaml\n", taxonomy_text, "\n```\n"]
    examples = sorted(p for p in EXAMPLES_DIR.glob("*/") if (p / "input.json").exists())
    if examples:
        parts.append("\n# Worked examples\n\nThese show the rules applied. Follow their style, not their exact chapters.\n")
    for i, ex in enumerate(examples, 1):
        ex_in = (ex / "input.json").read_text(encoding="utf-8")
        ex_out = (ex / "expected_plan.json").read_text(encoding="utf-8")
        parts.append(f"\n<example number=\"{i}\" name=\"{ex.name}\">\n<input>\n{ex_in}\n</input>\n"
                     f"<plan>\n{ex_out}\n</plan>\n</example>\n")
    return "".join(parts)


def build_user_message(county_input: dict, taxonomy: dict) -> str:
    rules = effective_rules(taxonomy, county_input)
    return (
        "Plan the data chapters for this county.\n\n"
        f"Rules in force for this county (taxonomy.yml rules plus this county's settings):\n"
        f"```json\n{json.dumps(rules, indent=2)}\n```\n\n"
        f"County indicator list:\n```json\n{json.dumps(county_input, indent=2)}\n```\n\n"
        "Return only the chapter plan JSON."
    )


def _api_schema() -> dict:
    schema = load_json(PLAN_SCHEMA_PATH)
    schema.pop("$schema", None)
    schema.pop("title", None)
    return schema


def _usage_int(usage, name: str) -> int:
    if usage is None:
        return 0
    value = usage.get(name, 0) if isinstance(usage, dict) else getattr(usage, name, 0)
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _usage_part(usage, name: str):
    if usage is None:
        return None
    return usage.get(name) if isinstance(usage, dict) else getattr(usage, name, None)


def token_usage(usage) -> dict:
    """Token counts and an estimated USD cost from a Messages API usage object.

    input_tokens on the response does not include tokens served from cache.
    Cache writes are cache_creation_input_tokens, or the 5-minute and 1-hour
    buckets under cache_creation when those are set.
    """
    creation = _usage_part(usage, "cache_creation")
    write_5m = _usage_int(creation, "ephemeral_5m_input_tokens")
    write_1h = _usage_int(creation, "ephemeral_1h_input_tokens")
    if write_5m or write_1h:
        cache_write = write_5m + write_1h
    else:
        cache_write = _usage_int(usage, "cache_creation_input_tokens")
        write_5m = cache_write
    prices = TOKEN_PRICES_USD_PER_MILLION
    counts = {
        "input": _usage_int(usage, "input_tokens"),
        "output": _usage_int(usage, "output_tokens"),
        "cache_read": _usage_int(usage, "cache_read_input_tokens"),
        "cache_write": cache_write,
    }
    counts["cost_usd"] = (
        counts["input"] * prices["input"]
        + counts["output"] * prices["output"]
        + counts["cache_read"] * prices["cache_read"]
        + write_5m * prices["cache_write_5m"]
        + write_1h * prices["cache_write_1h"]
    ) / 1_000_000
    return counts


def format_token_usage(info: dict, label: str = "Tokens") -> str:
    return (
        f"{label}: input {info['input']:,}  output {info['output']:,}  "
        f"cache-read {info['cache_read']:,}  cache-write {info['cache_write']:,}  "
        f"est. cost ${info['cost_usd']:.4f}"
    )


def _cached_system(system_text: str) -> list[dict]:
    """Shared instructions, with the cache breakpoint at the end of this block.

    The county-specific user message is sent after this block, so the next
    county reads the spec, taxonomy, and examples from cache. A top-level
    cache_control would mark the end of the county message instead, and that
    prefix is different for every county, so the shared instructions would
    never be reused.
    """
    return [{
        "type": "text",
        "text": system_text,
        "cache_control": {"type": "ephemeral"},
    }]


def generate_plan(county_input: dict, taxonomy: dict, provider: str = "anthropic",
                  model: str | None = None, region: str = "us-east-1", effort: str = "high") -> dict:
    try:
        import anthropic
    except ImportError:
        sys.exit("generate needs the Anthropic SDK: pip install anthropic")

    system = build_system_prompt()
    user = build_user_message(county_input, taxonomy)
    # Cache the shared prefix only. The county list is the user message after it.
    params = dict(
        max_tokens=64000,
        system=_cached_system(system),
        messages=[{"role": "user", "content": user}],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": _api_schema()}},
    )
    try:
        if provider == "bedrock":
            client = anthropic.AnthropicBedrockMantle(aws_region=region)
            with client.messages.stream(model=model or DEFAULT_BEDROCK_MODEL, **params) as stream:
                message = stream.get_final_message()
        else:
            client = anthropic.Anthropic()
            # If the model declines, the API retries on a fallback model in the same call.
            with client.beta.messages.stream(
                model=model or DEFAULT_MODEL,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                **params,
            ) as stream:
                message = stream.get_final_message()
    except ImportError:
        sys.exit('Bedrock needs the AWS extras: pip install "anthropic[bedrock]"')
    except anthropic.AuthenticationError:
        sys.exit("Not signed in. Run `ant auth login`, or set ANTHROPIC_API_KEY. "
                 "For Bedrock, sign in to AWS (aws sso login --profile cha).")
    except anthropic.PermissionDeniedError as e:
        sys.exit(f"Signed in, but this account cannot use that model: {e.message}")
    except anthropic.BadRequestError as e:
        sys.exit(f"The API rejected the request: {e.message}")
    except anthropic.RateLimitError:
        sys.exit("Rate limited after retries. Wait a minute and run it again.")
    except anthropic.APIConnectionError:
        sys.exit("Could not reach the API. Check your internet connection.")

    info = token_usage(getattr(message, "usage", None))
    print(format_token_usage(info), file=sys.stderr)
    generate_plan.last_usage = info

    if message.stop_reason == "refusal":
        sys.exit("The model declined this request. Check the input file for anything unusual.")
    if message.stop_reason == "max_tokens":
        sys.exit("The plan was cut off (too long). Split the indicator list or raise max_tokens.")
    text = next(b.text for b in message.content if b.type == "text")
    return json.loads(text)


# ── commands ─────────────────────────────────────────────────────────

def _write(obj, out):
    text = json.dumps(obj, indent=2, ensure_ascii=False) + "\n"
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text, encoding="utf-8")
        print(f"Wrote {out}")
    else:
        sys.stdout.write(text)


def _print_check(errors, warnings) -> int:
    for e in errors:
        print(f"  ERROR    {e}")
    for w in warnings:
        print(f"  warning  {w}")
    print(f"  {len(errors)} error(s), {len(warnings)} warning(s)")
    return 1 if errors else 0


def cmd_eval(engine: str, provider: str, model: str | None, region: str) -> int:
    taxonomy = load_taxonomy()
    cases = sorted(p for p in CASES_DIR.glob("*/") if (p / "input.json").exists())
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = RUNS_DIR / f"{stamp}-{engine}"
    marks = PASS_MARKS[engine]
    failed = 0
    rows = []
    totals = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "cost_usd": 0.0}
    for case in cases:
        county_input = load_json(case / "input.json")
        gold = load_json(case / "gold.json")
        if engine == "llm":
            plan = generate_plan(county_input, taxonomy, provider, model, region)
            for key in totals:
                totals[key] += generate_plan.last_usage[key]
        else:
            plan = baseline_plan(county_input, taxonomy)
        _write(plan, run_dir / f"{case.name}.plan.json")
        errors, warnings = check_plan(plan, county_input, taxonomy)
        s = score_plan(plan, gold)
        passed = (not errors and s["chapter_accuracy"] >= marks["chapter"]
                  and s["category_accuracy"] >= marks["category"] and s["unassigned_recall"] == 1.0)
        failed += 0 if passed else 1
        rows.append((case.name, s, len(errors), len(warnings), passed))
        print(f"\n── {case.name} ──")
        for e in errors:
            print(f"  ERROR    {e}")
        for m in s["misses"]:
            print(f"  miss     {m}")
    print("\nCase                         Chapter  Category  Unassigned  Errors  Result")
    for name, s, ne, nw, ok in rows:
        print(f"{name:28} {s['chapter_accuracy']:7.0%} {s['category_accuracy']:9.0%} "
              f"{s['unassigned_recall']:11.0%} {ne:7}  {'PASS' if ok else 'FAIL'}")
    print(f"\nPass marks ({engine}): chapter {marks['chapter']:.0%}, category {marks['category']:.0%}, "
          "every junk row unassigned, no rule errors.")
    if engine == "llm":
        print(format_token_usage(totals, label="Run total"))
    print(f"Plans saved in {run_dir.relative_to(ROOT)}")
    return 1 if failed else 0


def _shown(path: Path) -> str:
    """A path as short as it can be from where the command runs."""
    try:
        return str(Path(path).resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def _client_id(config_path: Path) -> str:
    data = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
    return str((data.get("pipeline") or {}).get("client_id") or "")


def cmd_input_from_rows(rows_csv: str, out: str | None, population: int | None,
                        config_path: Path = ROOT / "county-config.yml") -> int:
    import csv

    config = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
    county = config.get("county") or {}
    if not county.get("name") or not county.get("state"):
        print("county.name and county.state must be set in county-config.yml.", file=sys.stderr)
        return 1
    with open(rows_csv, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    if not rows or "indicator_name" not in rows[0]:
        print(f"{rows_csv} has no rows with an indicator_name column.", file=sys.stderr)
        return 1
    client = _client_id(config_path)
    if "client" in rows[0] and client:
        rows = [r for r in rows if r.get("client") == client]
    county_input = site_plan.input_from_rows(
        rows, county["name"], county["state"], population or site_plan.population_from_rows(rows))
    if not out and not client:
        print("Set pipeline.client_id in county-config.yml, or pass --out.", file=sys.stderr)
        return 1
    out = out or _shown(site_plan.input_path(client))
    _write(county_input, out)
    print(f"{len(county_input['indicators'])} indicators from {len(rows)} rows. Next:\n"
          f"  python scripts/chapter_gen.py generate --input {out} --out {out.replace('.input.json', '.plan.json')}")
    return 0


def cmd_pages(plan_file: str, taxonomy: dict, force: bool, check_only: bool = False) -> int:
    plan = load_json(plan_file)
    input_file = Path(str(plan_file).replace(".plan.json", ".input.json"))
    if input_file.exists():
        errors, warnings = check_plan(plan, load_json(input_file), taxonomy)
        if errors:
            print(f"The plan breaks {len(errors)} house rule(s) (check against {input_file}):")
            _print_check(errors, warnings)
            if check_only or not force:
                print("Fix the plan first" + ("." if check_only else ", or pass --force to make pages anyway."))
                return 1
    elif check_only:
        print(f"ERROR    No {input_file.name} next to the plan. Commit the input the plan was made from.")
        return 1
    else:
        print(f"warning  No {input_file.name} next to the plan, so the plan was not checked.")
    if check_only:
        problems = site_plan.pages_problems(plan, taxonomy=taxonomy)
        for problem in problems:
            print(f"  ERROR    {problem}")
        if problems:
            print(f"Run: python scripts/chapter_gen.py pages --plan {plan_file}")
            return 1
        print(f"  {plan_file}: follows the house rules, and the site pages match it.")
        return 0
    try:
        plan_rel = str(Path(plan_file).resolve().relative_to(ROOT))
    except ValueError:
        plan_rel = str(plan_file)
    for line in site_plan.write_pages(plan, taxonomy, plan_rel):
        print(f"  {line}")
    print("Done. Preview with `quarto preview`, then commit the plan, its input, and these files.")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add_llm_args(p):
        p.add_argument("--provider", choices=["anthropic", "bedrock"], default="anthropic")
        p.add_argument("--model", default=None, help=f"default {DEFAULT_MODEL} ({DEFAULT_BEDROCK_MODEL} on Bedrock)")
        p.add_argument("--region", default="us-east-1", help="AWS region for Bedrock")

    p = sub.add_parser("prompt"); p.add_argument("--input", required=True)
    p = sub.add_parser("baseline"); p.add_argument("--input", required=True); p.add_argument("--out")
    p = sub.add_parser("generate"); p.add_argument("--input", required=True); p.add_argument("--out"); add_llm_args(p)
    p = sub.add_parser("check"); p.add_argument("--input", required=True); p.add_argument("--plan", required=True)
    p = sub.add_parser("score"); p.add_argument("--plan", required=True); p.add_argument("--gold", required=True)
    p = sub.add_parser("eval"); p.add_argument("--engine", choices=["baseline", "llm"], default="baseline"); add_llm_args(p)
    p = sub.add_parser("input-from-rows"); p.add_argument("--rows", required=True); p.add_argument("--out")
    p.add_argument("--population", type=int, default=None, help="default: the 'Total population' row, if any")
    p = sub.add_parser("pages"); p.add_argument("--plan", required=True)
    p.add_argument("--force", action="store_true", help="make pages even if the plan breaks a house rule")
    p.add_argument("--check", action="store_true", help="write nothing; exit 1 if the pages don't match the plan")
    args = ap.parse_args(argv)

    taxonomy = load_taxonomy()
    if args.cmd == "prompt":
        county_input = load_json(args.input)
        print("=== SYSTEM ===\n" + build_system_prompt() + "\n=== USER ===\n" + build_user_message(county_input, taxonomy))
        return 0
    if args.cmd == "baseline":
        _write(baseline_plan(load_json(args.input), taxonomy), args.out)
        return 0
    if args.cmd == "generate":
        plan = generate_plan(load_json(args.input), taxonomy, args.provider, args.model, args.region)
        _write(plan, args.out)
        errors, warnings = check_plan(plan, load_json(args.input), taxonomy)
        print("Rule check:", file=sys.stderr)
        return _print_check(errors, warnings)
    if args.cmd == "check":
        errors, warnings = check_plan(load_json(args.plan), load_json(args.input), taxonomy)
        return _print_check(errors, warnings)
    if args.cmd == "score":
        s = score_plan(load_json(args.plan), load_json(args.gold))
        for m in s.pop("misses"):
            print("  miss", m)
        print(json.dumps(s, indent=2))
        return 0
    if args.cmd == "eval":
        return cmd_eval(args.engine, args.provider, args.model, args.region)
    if args.cmd == "input-from-rows":
        return cmd_input_from_rows(args.rows, args.out, args.population)
    if args.cmd == "pages":
        return cmd_pages(args.plan, taxonomy, args.force, args.check)
    return 2


if __name__ == "__main__":
    sys.exit(main())
