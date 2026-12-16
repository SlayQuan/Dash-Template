"""Tests for the plan-to-website step. Run: pytest tests/test_site_plan.py"""
import json
import shutil
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import chapter_gen as cg  # noqa: E402
import render_helpers as rh  # noqa: E402
import site_plan as sp  # noqa: E402

TAX = cg.load_taxonomy()


def row(name, chapter, kind="table", number=1, source="NYS CHIRS", **extra):
    return {"indicator_name": name, "chapter": chapter, "type": kind, "number": number,
            "source": source, "year": 2022, "geography": "Orange County", "value": 10.5,
            "comparison_value": 9.1, "comparison_label": "New York State", "unit": "per 100,000",
            "notes": None, "caption": None, "alt_text": None, "suppressed": False, **extra}


ROWS = [
    row("Total population", "05-demographics", number=101, value=401310),
    row("Median household income", "07-sdoh", number=101),
    row("Percent of population below poverty", "07-sdoh", "figure", 1),
    row("Age-adjusted heart disease mortality rate per 100,000", "08-leading-health-issues", number=1),
    row("Adults with diabetes", "08-leading-health-issues", "figure", 1),
    row("Adults with diabetes", "08-leading-health-issues", number=2),       # same name, second row
    row("Data notes", "08-leading-health-issues", number=3),                  # junk
    row("Brand new indicator", "09-health-behaviors", number=1),              # not in the plan
]
IDS = {r["indicator_name"]: sp.indicator_id(r["indicator_name"]) for r in ROWS}


def plan_for(chapters):
    """A small plan. chapters: [(chapter_id, title, [(category_id, title, [names])])]."""
    out = {"county": "Orange County", "taxonomy_version": TAX["version"], "mortality_mode": "with_condition",
           "chapters": [], "assignments": [], "unassigned": [{"indicator_id": IDS["Data notes"], "reason": "junk"}],
           "notes": []}
    for order, (cid, title, cats) in enumerate(chapters, start=1):
        out["chapters"].append({"chapter_id": cid, "title": title, "order": order, "from_taxonomy": True,
                                "data_gap": not cats, "rationale": "",
                                "categories": [{"category_id": c, "title": t} for c, t, _ in cats]})
        for c, _, names in cats:
            for n in names:
                out["assignments"].append({"indicator_id": IDS[n], "chapter_id": cid, "category_id": c,
                                           "also_relevant_to": [], "confidence": "high", "reason": ""})
    return out


PLAN = plan_for([
    ("community-profile", "Community profile", [("population", "Population size and growth", ["Total population"])]),
    ("social-drivers", "Social determinants of health", [
        ("economic-stability", "Income, jobs, and food",
         ["Percent of population below poverty", "Median household income"]),
    ]),
    ("chronic-disease", "Chronic disease", [
        ("diabetes-kidney", "Diabetes and kidney disease", ["Adults with diabetes"]),
        ("heart-disease-stroke", "Heart disease and stroke",
         ["Age-adjusted heart disease mortality rate per 100,000"]),
    ]),
    ("mortality", "Mortality", []),
])


# ── ids and input ────────────────────────────────────────────────────

def test_indicator_id_ignores_case_spacing_and_dash_style():
    a = sp.indicator_id("Population by Municipality, 1970–2020")
    assert a == sp.indicator_id("  population by municipality,  1970-2020 ")
    assert a != sp.indicator_id("Population by Municipality, 1970-2021")
    assert a.startswith("i") and len(a) == 11


def test_input_from_rows_has_one_entry_per_name_and_fits_the_schema():
    data = sp.input_from_rows(ROWS, "Orange County", "New York", sp.population_from_rows(ROWS))
    schema = cg.load_json(cg.GEN_DIR / "schema" / "indicator_list.schema.json")
    assert data["state"] == "NY" and data["population"] == 401310
    assert set(data) <= set(schema["properties"])
    allowed = set(schema["properties"]["indicators"]["items"]["properties"])
    assert all(set(i) <= allowed and i["id"] and i["name"] for i in data["indicators"])
    names = [i["name"] for i in data["indicators"]]
    assert names.count("Adults with diabetes") == 1
    assert len(names) == len(set(names)) == 7
    # The keyword planner can plan it, and the plan follows the house rules.
    errors, _ = cg.check_plan(cg.baseline_plan(data, TAX), data, TAX)
    assert errors == []


def test_input_from_rows_command(tmp_path):
    csv_path = tmp_path / "rows.csv"
    import csv
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(ROWS[0]))
        writer.writeheader()
        writer.writerows(ROWS)
    out = tmp_path / "x.input.json"
    assert cg.main(["input-from-rows", "--rows", str(csv_path), "--out", str(out)]) == 0
    data = json.loads(out.read_text())
    assert data["county"] == "Orange County" and len(data["indicators"]) == 7


# ── every build ──────────────────────────────────────────────────────

def test_apply_plan_sorts_sections_and_numbers_again():
    out, report = sp.apply_plan(ROWS, PLAN)
    got = [(r["chapter"], r["section_id"], r["type"], r["number"], r["indicator_name"]) for r in out]
    assert got == [
        ("community-profile", "population", "table", 1, "Total population"),
        # Same section: published order (the figure came first in the data).
        ("social-drivers", "economic-stability", "table", 1, "Median household income"),
        ("social-drivers", "economic-stability", "figure", 1, "Percent of population below poverty"),
        # Sections in the plan's order, not the data's.
        ("chronic-disease", "diabetes-kidney", "figure", 1, "Adults with diabetes"),
        ("chronic-disease", "diabetes-kidney", "table", 1, "Adults with diabetes"),
        ("chronic-disease", "heart-disease-stroke", "table", 2,
         "Age-adjusted heart disease mortality rate per 100,000"),
        ("not-yet-sorted", None, "table", 1, "Brand new indicator"),
    ]
    assert out[1]["section"] == "Income, jobs, and food"
    assert report == {"left_out": ["Data notes"], "not_in_plan": ["Brand new indicator"]}
    assert ROWS[0]["chapter"] == "05-demographics"   # input rows are not changed


def test_apply_plan_twice_gives_the_same_rows():
    once, _ = sp.apply_plan(ROWS, PLAN)
    twice, _ = sp.apply_plan(once, PLAN)
    assert once == twice


# ── pages ────────────────────────────────────────────────────────────

@pytest.fixture
def site(tmp_path):
    """A copy of the site files that `pages` touches."""
    shutil.copy(REPO / "_quarto.yml", tmp_path / "_quarto.yml")
    for legacy in sp.LEGACY_PAGES:
        (tmp_path / legacy).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / legacy, tmp_path / legacy)
    return tmp_path


def _assessment(quarto_text):
    d = yaml.safe_load(quarto_text)
    menu = next(m for m in d["website"]["navbar"]["left"] if m.get("text") == "The Assessment")["menu"]
    side = next(s for s in d["website"]["sidebar"]["contents"]
                if isinstance(s, dict) and s.get("section") == "The Assessment")["contents"]
    return menu, side


def test_repo_quarto_has_the_markers():
    assert sp.update_quarto_menus((REPO / "_quarto.yml").read_text(), ["a.qmd"]).count("- a.qmd") == 2


def test_write_pages(site):
    log = sp.write_pages(PLAN, TAX, "chapter-gen/plans/x.plan.json", site)
    assert any("removed chapters/06-mortality.qmd" in line for line in log)
    pages = [f"chapters/assessment/{c}.qmd" for c in
             ("community-profile", "social-drivers", "chronic-disease", "mortality")]
    text = (site / "_quarto.yml").read_text()
    menu, side = _assessment(text)
    assert menu == side == pages
    assert sp.MENU_START in text and "Edit the plan, not these lines." in text   # comments survive
    for legacy in sp.LEGACY_PAGES:
        assert not (site / legacy).exists()

    listing = json.loads((site / "chapters/assessment/_chapters.json").read_text())
    assert [c["chapter_id"] for c in listing["chapters"] if c["spotlight"]] == ["social-drivers", "chronic-disease"]
    assert listing["chapters"][1]["description"] == "Conditions where people live, learn, work, and play."

    page = (site / "chapters/assessment/chronic-disease.qmd").read_text()
    front = yaml.safe_load(page.split("---")[1])
    assert front == {"title": "Chronic disease",
                     "description": "Long-term conditions such as cancer, heart disease, diabetes, and asthma."}
    assert 'This chapter has 2 sections, listed under "On this page".' in page
    assert 'render_chapter("chronic-disease")' in page and '"../../scripts"' in page
    assert "still being gathered" in (site / "chapters/assessment/mortality.qmd").read_text()
    sorted_front = yaml.safe_load((site / "chapters/assessment/not-yet-sorted.qmd").read_text().split("---")[1])
    assert sorted_front["search"] is False
    assert sp.pages_problems(PLAN, site) == []
    assert sp.pages_problems(PLAN, site, TAX) == []
    retitled = json.loads(json.dumps(PLAN))
    retitled["chapters"][2]["title"] = "Long-term illness"
    assert sp.pages_problems(retitled, site) == []          # a build only needs the same chapters
    assert len(sp.pages_problems(retitled, site, TAX)) == 2  # the pull request check wants pages run again

    # Running it again changes nothing.
    assert sp.write_pages(PLAN, TAX, "chapter-gen/plans/x.plan.json", site) == []


def test_write_pages_keeps_your_intro_and_drops_old_chapters(site):
    sp.write_pages(PLAN, TAX, "p", site)
    page = site / "chapters/assessment/social-drivers.qmd"
    page.write_text(page.read_text().replace("Each table and chart below shows the latest year in the data.",
                                             "Our own words about this chapter."))
    smaller = json.loads(json.dumps(PLAN))
    smaller["chapters"] = [c for c in smaller["chapters"] if c["chapter_id"] != "chronic-disease"]
    smaller["chapters"][1]["title"] = "Social determinants"
    assert sp.pages_problems(smaller, site)            # the pages are from the old plan
    log = sp.write_pages(smaller, TAX, "p", site)
    assert "Our own words about this chapter." in page.read_text()
    assert "title: Social determinants\n" in page.read_text()
    assert any("kept your intro text" in line for line in log)
    assert not (site / "chapters/assessment/chronic-disease.qmd").exists()
    assert sp.pages_problems(smaller, site) == []


# ── rendering ────────────────────────────────────────────────────────

def test_render_chapter_adds_section_headings(tmp_path, monkeypatch):
    monkeypatch.setattr(rh, "JSON_DIR", tmp_path)
    rows = [r for r in sp.apply_plan(ROWS, PLAN)[0] if r["chapter"] == "chronic-disease" and r["type"] == "table"]
    (tmp_path / "chronic-disease.json").write_text(json.dumps(rows))
    html = rh.render_chapter("chronic-disease")
    assert "\n## Diabetes and kidney disease {#diabetes-kidney}\n" in html
    assert "\n## Heart disease and stroke {#heart-disease-stroke}\n" in html
    assert html.index("## Diabetes") < html.index("## Heart disease")
    assert "<h3>Adults with diabetes</h3>" in html and "<h2>" not in html

    # Rows without sections render as before.
    plain = [dict(r, section=None, section_id=None) for r in rows]
    (tmp_path / "chronic-disease.json").write_text(json.dumps(plain))
    html = rh.render_chapter("chronic-disease")
    assert "## " not in html and "<h2>Adults with diabetes</h2>" in html


def test_missing_indicators_leave_no_empty_section_heading(tmp_path, monkeypatch):
    """A section that has no rows, including CHR 'Other measures', is not rendered."""
    monkeypatch.setattr(rh, "JSON_DIR", tmp_path)
    excel = row(
        "Age-adjusted heart disease mortality rate per 100,000",
        "08-leading-health-issues",
        section="Heart disease and stroke",
        section_id="heart-disease-stroke",
    )
    other = row(
        "Some unlisted ranking measure",
        "08-leading-health-issues",
        number=2,
        source="County Health Rankings & Roadmaps",
        section="Other measures",
        section_id="other-measures",
        subsection="Other measures",
    )
    (tmp_path / "08-leading-health-issues.json").write_text(json.dumps([excel, other]))
    both = rh.render_chapter("08-leading-health-issues")
    assert "\n## Other measures {#other-measures}\n" in both

    (tmp_path / "08-leading-health-issues.json").write_text(json.dumps([excel]))
    kept = rh.render_chapter("08-leading-health-issues")
    assert "Other measures" not in kept
    assert "\n## Heart disease and stroke {#heart-disease-stroke}\n" in kept
    assert "<h3>Age-adjusted heart disease mortality rate per 100,000</h3>" in kept

    plain_excel = dict(excel, section=None, section_id=None, subsection="")
    plain_other = dict(other, section=None, section_id=None)
    (tmp_path / "08-leading-health-issues.json").write_text(json.dumps([plain_excel, plain_other]))
    assert '<h2 class="cha-subsection">Other measures</h2>' in rh.render_chapter("08-leading-health-issues")
    (tmp_path / "08-leading-health-issues.json").write_text(json.dumps([plain_excel]))
    plain = rh.render_chapter("08-leading-health-issues")
    assert "Other measures" not in plain
    assert "<h2>Age-adjusted heart disease mortality rate per 100,000</h2>" in plain
    assert '<h2 class="cha-subsection">' not in plain

    (tmp_path / "08-leading-health-issues.json").write_text("[]")
    empty = rh.render_chapter("08-leading-health-issues")
    assert "No data loaded for this chapter yet." in empty
    assert "## " not in empty and "<h2" not in empty
    assert "Other measures" not in rh.render_chapter("no-such-chapter")


def test_home_page_uses_the_plan_chapters(site, monkeypatch):
    # No plan: the fixed chapters, numbered 00-15 as before.
    monkeypatch.setattr(rh, "PLAN_CHAPTERS_PATH", site / "missing.json")
    groups = rh._chapter_groups()
    assert groups == [(s, [(h, n, t, d) for h, n, t, d in items]) for s, items in rh.CHAPTERS]

    sp.write_pages(PLAN, TAX, "p", site)
    json_dir = site / "json"
    json_dir.mkdir()
    monkeypatch.setattr(rh, "PLAN_CHAPTERS_PATH", site / "chapters/assessment/_chapters.json")
    monkeypatch.setattr(rh, "JSON_DIR", json_dir)
    assessment = dict(rh._chapter_groups())["The assessment"]
    assert [(n, t) for _, n, t, _ in assessment] == [
        ("05", "Community profile"), ("06", "Social determinants of health"),
        ("07", "Chronic disease"), ("08", "Mortality")]
    assert dict(rh._chapter_groups())["Prioritization"][0][1] == "09"
    assert [s[0] for s in rh._spotlights()] == ["social-drivers", "chronic-disease"]

    (json_dir / "not-yet-sorted.json").write_text("[]")
    last = dict(rh._chapter_groups())["The assessment"][-1]
    assert last[0] == "chapters/assessment/not-yet-sorted.html" and last[1] == ""


# ── apply_plan.py ────────────────────────────────────────────────────

def _write_json(json_dir, rows):
    json_dir.mkdir(parents=True, exist_ok=True)
    by = {}
    for r in rows:
        by.setdefault(r["chapter"], []).append(r)
    for chapter, items in by.items():
        (json_dir / f"{chapter}.json").write_text(json.dumps(items))


def test_apply_plan_script(site, capsys):
    pd = pytest.importorskip("pandas")  # noqa: F841
    import apply_plan
    plan_file = site / "x.plan.json"
    plan_file.write_text(json.dumps(PLAN))
    json_dir = site / "data/json"
    _write_json(json_dir, ROWS)
    args = ["--plan", str(plan_file), "--json-dir", str(json_dir), "--root", str(site)]

    with pytest.raises(SystemExit):          # pages not made yet
        apply_plan.main(args)
    assert "Nothing was built" in capsys.readouterr().err

    sp.write_pages(PLAN, TAX, "x.plan.json", site)
    assert apply_plan.main(args) == 0
    files = sorted(p.name for p in json_dir.glob("*.json"))
    assert files == ["chronic-disease.json", "community-profile.json", "not-yet-sorted.json", "social-drivers.json"]
    chronic = json.loads((json_dir / "chronic-disease.json").read_text())
    assert [(r["section"], r["type"], r["number"]) for r in chronic] == [
        ("Diabetes and kidney disease", "figure", 1), ("Diabetes and kidney disease", "table", 1), ("Heart disease and stroke", "table", 2)]
    assert chronic[0]["suppressed"] is False and chronic[0]["year"] == 2022
    out = capsys.readouterr().out
    assert "Brand new indicator" in out and "Data notes" in out

    # Again on its own output: same files.
    before = {p.name: p.read_text() for p in json_dir.glob("*.json")}
    assert apply_plan.main(args) == 0
    assert before == {p.name: p.read_text() for p in json_dir.glob("*.json")}


def test_apply_plan_script_without_a_plan_changes_nothing(tmp_path, capsys):
    pytest.importorskip("pandas")
    import apply_plan
    json_dir = tmp_path / "data/json"
    _write_json(json_dir, ROWS)
    before = {p.name: p.read_text() for p in json_dir.glob("*.json")}
    args = ["--plan", str(tmp_path / "none.plan.json"), "--json-dir", str(json_dir), "--root", str(tmp_path)]
    assert apply_plan.main(args) == 0
    assert before == {p.name: p.read_text() for p in json_dir.glob("*.json")}
    assert "Keeping the chapters" in capsys.readouterr().out
