#!/usr/bin/env python3
"""
apply_plan.py: sort the published numbers into the county's chapter plan.

    python scripts/apply_plan.py        # after fetch_from_athena.py, before quarto render

Reads the chapter JSON that fetch_from_athena.py (or convert.py) wrote to
data/json/ and the plan at chapter-gen/plans/<client_id>.plan.json. Writes
data/json/ again with one file per plan chapter: each row goes to its plan
chapter, under its section heading, in the plan's order, and the tables and
figures of each chapter are numbered 1, 2, 3, ... again.

- No plan for this client: nothing changes, and the site keeps the chapters
  the data came with.
- A row the plan leaves out on purpose (its "unassigned" list) is dropped.
- A row the plan doesn't know (new since the plan was made, or renamed) goes
  to the "Not yet sorted" page, and the build log warns about it.

The build stops if the chapter pages don't match the plan (run
`python scripts/chapter_gen.py pages` after changing a plan) or if the
regrouped rows fail convert.py's checks.
"""

import argparse
import json
import os
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import convert  # noqa: E402
import pipeline_config  # noqa: E402
import site_plan  # noqa: E402

SHOW = 25   # names listed in the log before "... and N more"


def read_rows(json_dir: Path) -> list[dict]:
    rows = []
    for path in sorted(Path(json_dir).glob("*.json")):
        rows.extend(json.loads(path.read_text(encoding="utf-8")) or [])
    return rows


def _gh(text: str) -> str:
    """Escape text for a GitHub Actions log command."""
    return str(text).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def report(rows, result, plan_file):
    in_actions = os.environ.get("GITHUB_ACTIONS") == "true"
    counts = {}
    for row in rows:
        counts[row["chapter"]] = counts.get(row["chapter"], 0) + 1
    print(f"Sorted {len(rows)} rows into {len(counts)} chapter file(s) using {plan_file}:")
    for chapter, n in counts.items():
        print(f"  {chapter:34} {n:4} rows")

    left_out, unknown = result["left_out"], result["not_in_plan"]
    if left_out:
        print(f"\nLeft out, as the plan says ({len(left_out)}):")
        for name in left_out[:SHOW]:
            print(f"  - {name}")
        if len(left_out) > SHOW:
            print(f"  ... and {len(left_out) - SHOW} more")
    if unknown:
        print(f"\nNot in the plan, so on the '{site_plan.NOT_SORTED_TITLE}' page ({len(unknown)}):")
        for name in unknown[:SHOW]:
            print(f"  - {name}")
            if in_actions:
                print(f"::warning title=Not in the chapter plan::{_gh(name)}")
        if len(unknown) > SHOW:
            print(f"  ... and {len(unknown) - SHOW} more")
        print("Update the plan to give them a chapter (chapter-gen/README.md, 'Updating a plan').")
        if in_actions:
            print(f"::warning title=Chapter plan::{len(unknown)} indicator(s) are not in the chapter plan "
                  f"and were published on the '{site_plan.NOT_SORTED_TITLE}' page.")

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        lines = ["## Chapter plan", "", f"{len(rows)} rows in {len(counts)} chapters, from `{plan_file}`.", "",
                 "| Chapter | Rows |", "|---|---:|"]
        lines += [f"| {c} | {n} |" for c, n in counts.items()]
        if unknown:
            lines += ["", f"**Not in the plan** ({len(unknown)}), published on *{site_plan.NOT_SORTED_TITLE}*:", ""]
            lines += [f"- {name}" for name in unknown]
        if left_out:
            lines += ["", f"Left out, as the plan says: {len(left_out)}."]
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--plan", default=None, help="Plan file (default: chapter-gen/plans/<client_id>.plan.json)")
    parser.add_argument("--json-dir", default=str(convert.OUT_DIR))
    parser.add_argument("--root", default=str(site_plan.ROOT), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    root = Path(args.root)

    cfg = pipeline_config.load()
    plan_file = Path(args.plan) if args.plan else site_plan.plan_path(cfg["client_id"], root / "chapter-gen" / "plans")
    label = os.path.relpath(plan_file, root)
    has_pages = (root / site_plan.PAGES_REL / site_plan.CHAPTER_LIST_NAME).exists()
    if not plan_file.exists():
        if has_pages:
            convert.fail(f"The site has chapter pages from a plan, but there is no plan at {label}. "
                         "Nothing was built.")
        print(f"No chapter plan for client={cfg['client_id']} ({label}). "
              "Keeping the chapters the data came with.")
        return 0

    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    problems = site_plan.pages_problems(plan, root)
    if problems:
        for p in problems:
            print("  •", p)
        convert.fail(f"The chapter pages don't match {label}. Run:\n"
                     f"   python scripts/chapter_gen.py pages --plan {label}\n"
                     "   and commit the result. Nothing was built.")

    json_dir = Path(args.json_dir)
    rows = read_rows(json_dir)
    if not rows:
        convert.fail(f"No chapter data in {json_dir}. Run fetch_from_athena.py first. Nothing was built.")

    new_rows, result = site_plan.apply_plan(rows, plan)
    if not new_rows:
        convert.fail("The plan left out every row. Nothing was built.")
    frame = pd.DataFrame(new_rows)
    blank_ok = frame["suppressed"].fillna(False).astype(bool) if "suppressed" in frame.columns else None
    problems = convert.validate(frame, allow_blank_value=blank_ok)
    if problems:
        for p in problems[:30]:
            print("  •", p.replace("Row ", "Sorted row "))
        convert.fail(f"{len(problems)} issue(s) after sorting into the plan. Nothing was built.")

    for old in json_dir.glob("*.json"):
        old.unlink()
    # reliability columns are written by fetch_from_athena.py and must survive
    # this rewrite, or the badges disappear after the plan sorts the rows.
    # source_url is the public-loader citation link and has to survive too.
    convert.write_chapter_json(
        frame,
        json_dir,
        extra_cols=["suppressed", "section", "section_id", "reliability", "reliability_reason", "source_url"],
    )
    print()
    report(new_rows, result, label)
    return 0


if __name__ == "__main__":
    sys.exit(main())
