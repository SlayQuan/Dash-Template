"""
site_plan.py: connects a county's chapter plan to the website.

The chapter generator (scripts/chapter_gen.py) makes a plan: which chapter and
section each indicator belongs in. This module turns that plan into the site:

  input_from_rows()  published rows -> the generator's indicator list
  write_pages()      plan -> one page per chapter, the home-page chapter list,
                     and the "The Assessment" menus in _quarto.yml
  apply_plan()       every build: put each published row in its plan chapter
                     and section, and number the tables and figures again

An indicator's id is made from its name, so the same indicator gets the same id
in the generator's input, in the plan, and in every later build. A row whose
name the plan does not know goes to the "Not yet sorted" page.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
PLANS_DIR = ROOT / "chapter-gen" / "plans"
PAGES_REL = "chapters/assessment"          # plan chapter pages, relative to the site root
CHAPTER_LIST_NAME = "_chapters.json"       # in PAGES_REL; render_helpers.py reads it
NOT_SORTED = "not-yet-sorted"
NOT_SORTED_TITLE = "Not yet sorted"

# The fixed chapter pages that plan pages replace.
LEGACY_PAGES = [
    "chapters/05-demographics.qmd",
    "chapters/06-mortality.qmd",
    "chapters/07-sdoh.qmd",
    "chapters/08-leading-health-issues.qmd",
    "chapters/09-health-behaviors.qmd",
]

# _quarto.yml: the lines between these two comments list the assessment pages.
MENU_START = "# chapter-gen pages: start"
MENU_END = "# chapter-gen pages: end"

# A page made by write_pages() has this line in its code cell. It marks the
# page as safe to delete when its chapter leaves the plan.
PAGE_MARK = "# Made by `python scripts/chapter_gen.py pages`."

# Home-page spotlight cards: the first few chapters with data, in plan order.
SPOTLIGHT_COUNT = 4
NO_SPOTLIGHT = {"community-profile"}

# Plain wording for chapters whose taxonomy description is written for the model.
PUBLIC_DESCRIPTIONS = {
    "health-equity": "Differences in health between groups of residents.",
}

US_STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "district of columbia": "DC",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID", "illinois": "IL",
    "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR",
    "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC", "south dakota": "SD",
    "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT", "virginia": "VA",
    "washington": "WA", "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
    "puerto rico": "PR",
}


# ── ids ──────────────────────────────────────────────────────────────

def normalize_name(name) -> str:
    """Name used for the id: case, spacing, and dash style don't matter."""
    text = unicodedata.normalize("NFKC", str(name or ""))
    text = text.replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", text).strip().casefold()


def indicator_id(name) -> str:
    return "i" + hashlib.sha1(normalize_name(name).encode("utf-8")).hexdigest()[:10]


def plan_path(client_id: str, plans_dir: Path = PLANS_DIR) -> Path:
    return Path(plans_dir) / f"{client_id}.plan.json"


def input_path(client_id: str, plans_dir: Path = PLANS_DIR) -> Path:
    return Path(plans_dir) / f"{client_id}.input.json"


def state_code(state) -> str:
    text = str(state or "").strip()
    if len(text) == 2:
        return text.upper()
    return US_STATES.get(text.lower(), text)


# ── rows -> generator input ──────────────────────────────────────────

def _blank(value) -> bool:
    return value is None or str(value).strip() in ("", "nan", "None")


def input_from_rows(rows, county: str, state: str, population=None) -> dict:
    """The generator's indicator list from published rows (one entry per name)."""
    indicators, seen = [], {}
    for row in rows:
        name = str(row.get("indicator_name") or "").strip()
        if not name:
            continue
        iid = indicator_id(name)
        if iid in seen:
            continue
        seen[iid] = name
        ind = {"id": iid, "name": name}
        if not _blank(row.get("source")):
            ind["source"] = str(row["source"]).strip()
        indicators.append(ind)
    out = {"county": county, "state": state_code(state)}
    if population:
        out["population"] = int(population)
    out["indicators"] = indicators
    return out


def population_from_rows(rows):
    """The county's total population, if a 'Total population' row has it."""
    for row in rows:
        if normalize_name(row.get("indicator_name")) == "total population" and not _blank(row.get("value")):
            try:
                return int(float(row["value"]))
            except (TypeError, ValueError):
                return None
    return None


# ── plan -> pages ────────────────────────────────────────────────────

def _first_sentence(text: str) -> str:
    text = re.sub(r"\s*\([^)]*\)", "", str(text or "")).strip()
    match = re.match(r"(.+?[.!?])(\s|$)", text)
    return match.group(1) if match else text


def _join(items) -> str:
    items = list(items)
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + ", and " + items[-1]


def chapter_description(ch: dict, taxonomy: dict) -> str:
    cid = ch["chapter_id"]
    if cid in PUBLIC_DESCRIPTIONS:
        return PUBLIC_DESCRIPTIONS[cid]
    tax = next((c for c in taxonomy["chapters"] if c["id"] == cid), None)
    if tax and tax.get("description"):
        return _first_sentence(tax["description"])
    titles = [c["title"] for c in ch.get("categories", [])]
    return (_join(titles) + ".") if titles else ""


GAP_INTRO = ("Every community health assessment needs this chapter. "
             "Its numbers are still being gathered.")
NOT_SORTED_INTRO = ("These numbers arrived after the chapter plan was made, so they have no chapter yet. "
                    "They move to their chapter when the plan is updated.")
_MADE_INTRO = re.compile(r"(This chapter has \d+ sections, listed under \"On this page\"\. )?"
                         r"Each table and chart below shows the latest year in the data\.", re.S)


def _intro(ch: dict) -> str:
    if ch.get("data_gap"):
        return GAP_INTRO
    n = len(ch.get("categories", []))
    lead = f"This chapter has {n} sections, listed under \"On this page\". " if n > 1 else ""
    return lead + "Each table and chart below shows the latest year in the data."


_CELL = """```{{python}}
#| echo: false
#| output: asis
{mark}
# Write freely above this cell; `pages` keeps that text and redoes the title.
import sys; sys.path.append("../../scripts")
from render_helpers import render_chapter
print(render_chapter("{chapter_id}"))
```
"""


def page_text(title: str, description: str, intro: str, chapter_id: str, search: bool = True) -> str:
    front = {"title": title, "description": description}
    if not search:
        front["search"] = False
    head = yaml.safe_dump(front, sort_keys=False, allow_unicode=True, width=1000)
    return f"---\n{head}---\n\n{intro.strip()}\n\n" + _CELL.format(mark=PAGE_MARK, chapter_id=chapter_id)


def _kept_intro(path: Path):
    """Text a person wrote between the front matter and the code cell, if any.

    None when the page is new or still has the intro `pages` wrote, so that
    intro follows the plan (its section list changes with the plan).
    """
    if not path.exists():
        return None
    match = re.match(r"---\n.*?\n---\n(.*?)```\{python\}", path.read_text(encoding="utf-8"), re.S)
    if not match:
        return None
    text = match.group(1).strip()
    if not text or text in (GAP_INTRO, NOT_SORTED_INTRO) or _MADE_INTRO.fullmatch(text):
        return None
    return match.group(1)


def _menu_lines(indent: str, pages) -> list[str]:
    return [f"{indent}- {p}" for p in pages]


def update_quarto_menus(text: str, pages) -> str:
    """Replace the page list between the chapter-gen comments (navbar and sidebar)."""
    pattern = re.compile(
        rf"^([ \t]*){re.escape(MENU_START)}[^\n]*\n.*?^[ \t]*{re.escape(MENU_END)}[^\n]*$",
        re.M | re.S,
    )

    def repl(match):
        indent = match.group(1)
        lines = match.group(0).splitlines()
        head = []                       # the start comment and the comment lines under it
        for line in lines[:-1]:
            if not line.strip().startswith("#"):
                break
            head.append(line)
        return "\n".join([*head, *_menu_lines(indent, pages), f"{indent}{MENU_END}"])

    new, count = pattern.subn(repl, text)
    if count == 0:
        raise ValueError(f"_quarto.yml has no '{MENU_START}' ... '{MENU_END}' comments around The Assessment pages.")
    return new


def chapter_list(plan: dict, taxonomy: dict, plan_rel: str) -> dict:
    chapters = sorted(plan["chapters"], key=lambda c: c["order"])
    spotlights = [c["chapter_id"] for c in chapters
                  if not c.get("data_gap") and c["chapter_id"] not in NO_SPOTLIGHT][:SPOTLIGHT_COUNT]
    return {
        "made_by": "python scripts/chapter_gen.py pages",
        "plan": plan_rel,
        "chapters": [
            {
                "chapter_id": c["chapter_id"],
                "title": c["title"],
                "description": chapter_description(c, taxonomy),
                "href": f"{PAGES_REL}/{c['chapter_id']}.html",
                "page": f"{PAGES_REL}/{c['chapter_id']}.qmd",
                "data_gap": bool(c.get("data_gap")),
                "spotlight": c["chapter_id"] in spotlights,
            }
            for c in chapters
        ],
    }


def write_pages(plan: dict, taxonomy: dict, plan_rel: str, root: Path = ROOT) -> list[str]:
    """Write the site files for a plan. Returns one line per file touched."""
    root = Path(root)
    pages_dir = root / PAGES_REL
    pages_dir.mkdir(parents=True, exist_ok=True)
    log = []
    listing = chapter_list(plan, taxonomy, plan_rel)

    for entry, ch in zip(listing["chapters"], sorted(plan["chapters"], key=lambda c: c["order"])):
        path = root / entry["page"]
        kept = _kept_intro(path)
        text = page_text(entry["title"], entry["description"], kept if kept is not None else _intro(ch),
                         ch["chapter_id"])
        old = path.read_text(encoding="utf-8") if path.exists() else None
        if old != text:
            path.write_text(text, encoding="utf-8")
            log.append(f"{'updated' if old is not None else 'wrote  '} {entry['page']}"
                       + ("  (kept your intro text)" if kept is not None and old is not None else ""))

    sorted_page = pages_dir / f"{NOT_SORTED}.qmd"
    kept = _kept_intro(sorted_page)
    text = page_text(
        NOT_SORTED_TITLE,
        "Numbers in the data that the chapter plan does not cover yet.",
        kept if kept is not None else NOT_SORTED_INTRO,
        NOT_SORTED,
        search=False,
    )
    if not sorted_page.exists() or sorted_page.read_text(encoding="utf-8") != text:
        sorted_page.write_text(text, encoding="utf-8")
        log.append(f"wrote   {PAGES_REL}/{NOT_SORTED}.qmd")

    keep = {Path(e["page"]).name for e in listing["chapters"]} | {f"{NOT_SORTED}.qmd"}
    for old_page in sorted(pages_dir.glob("*.qmd")):
        if old_page.name not in keep and PAGE_MARK in old_page.read_text(encoding="utf-8"):
            old_page.unlink()
            log.append(f"removed {PAGES_REL}/{old_page.name}  (chapter is no longer in the plan)")

    list_path = pages_dir / CHAPTER_LIST_NAME
    list_text = json.dumps(listing, indent=2, ensure_ascii=False) + "\n"
    if not list_path.exists() or list_path.read_text(encoding="utf-8") != list_text:
        list_path.write_text(list_text, encoding="utf-8")
        log.append(f"wrote   {PAGES_REL}/{CHAPTER_LIST_NAME}")

    quarto = root / "_quarto.yml"
    old = quarto.read_text(encoding="utf-8")
    new = update_quarto_menus(old, [e["page"] for e in listing["chapters"]])
    if new != old:
        quarto.write_text(new, encoding="utf-8")
        log.append("updated _quarto.yml  (The Assessment menu and sidebar)")

    for legacy in LEGACY_PAGES:
        path = root / legacy
        if path.exists():
            path.unlink()
            log.append(f"removed {legacy}  (replaced by the plan's chapters)")
    return log


def pages_problems(plan: dict, root: Path = ROOT, taxonomy: dict | None = None) -> list[str]:
    """Reasons the committed pages don't match the plan (empty list = they match).

    Every build checks the chapters and pages. With the taxonomy (the pull
    request check), titles, descriptions, and the _quarto.yml menus must match too.
    """
    root = Path(root)
    list_path = root / PAGES_REL / CHAPTER_LIST_NAME
    if not list_path.exists():
        return [f"There are no chapter pages for this plan yet ({PAGES_REL}/{CHAPTER_LIST_NAME} is missing)."]
    listing = json.loads(list_path.read_text(encoding="utf-8"))
    listed = [c["chapter_id"] for c in listing["chapters"]]
    planned = [c["chapter_id"] for c in sorted(plan["chapters"], key=lambda c: c["order"])]
    problems = []
    if listed != planned:
        problems.append(f"The chapter pages were made from a different plan: pages {listed}, plan {planned}.")
    for cid in planned + [NOT_SORTED]:
        if not (root / PAGES_REL / f"{cid}.qmd").exists():
            problems.append(f"{PAGES_REL}/{cid}.qmd is missing.")
    if taxonomy is not None and not problems:
        expected = chapter_list(plan, taxonomy, listing.get("plan", ""))
        if listing["chapters"] != expected["chapters"]:
            problems.append(f"Chapter titles or descriptions in {PAGES_REL}/{CHAPTER_LIST_NAME} differ from the plan.")
        quarto = (root / "_quarto.yml").read_text(encoding="utf-8")
        if update_quarto_menus(quarto, [c["page"] for c in expected["chapters"]]) != quarto:
            problems.append("The Assessment menu or sidebar in _quarto.yml differs from the plan.")
        for c in expected["chapters"]:
            page = (root / c["page"]).read_text(encoding="utf-8")
            match = re.match(r"---\n(.*?)\n---\n", page, re.S)
            front = yaml.safe_load(match.group(1)) if match else {}
            if (front or {}).get("title") != c["title"]:
                problems.append(f"{c['page']} has a different title from the plan.")
    return problems


# ── every build: rows -> plan chapters ───────────────────────────────

def apply_plan(rows, plan: dict):
    """Put each row in its plan chapter and section, in the plan's order.

    rows: published rows (dicts with indicator_name and type), in published order.
    Returns (rows for the site, report). The report lists names the plan left
    out on purpose ("left_out") and names it doesn't know ("not_in_plan").
    Rows of the same chapter, type, and geography are numbered 1, 2, 3, ... again.
    The same number may be used in another geography.
    """
    chapters = sorted(plan["chapters"], key=lambda c: c["order"])
    chapter_rank = {c["chapter_id"]: i for i, c in enumerate(chapters)}
    category_rank, category_title = {}, {}
    for ch in chapters:
        for i, cat in enumerate(ch["categories"]):
            category_rank[(ch["chapter_id"], cat["category_id"])] = i
            category_title[(ch["chapter_id"], cat["category_id"])] = cat["title"]
    placed = {a["indicator_id"]: a for a in plan["assignments"]}
    left_out = {u["indicator_id"] for u in plan["unassigned"]}

    keyed, report = [], {"left_out": [], "not_in_plan": []}
    for position, row in enumerate(rows):
        name = row.get("indicator_name")
        iid = indicator_id(name)
        new = dict(row)
        if iid in placed:
            a = placed[iid]
            cid, cat = a["chapter_id"], a["category_id"]
            new["chapter"] = cid
            new["section"] = category_title.get((cid, cat), cat)
            new["section_id"] = cat
            key = (chapter_rank.get(cid, len(chapters)), category_rank.get((cid, cat), 999), position)
        elif iid in left_out:
            if name not in report["left_out"]:
                report["left_out"].append(name)
            continue
        else:
            new["chapter"] = NOT_SORTED
            new["section"] = None
            new["section_id"] = None
            key = (len(chapters) + 1, 0, position)
            if name not in report["not_in_plan"]:
                report["not_in_plan"].append(name)
        keyed.append((key, new))

    out, counters = [], {}
    for _, new in sorted(keyed, key=lambda pair: pair[0]):
        kind = str(new.get("type") or "").strip().lower()
        geography = str(new.get("geography") or "").strip().casefold()
        key = (new["chapter"], kind, geography)
        counters[key] = counters.get(key, 0) + 1
        new["number"] = counters[key]
        out.append(new)
    return out, report
