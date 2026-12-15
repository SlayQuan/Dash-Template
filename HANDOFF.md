# Handoff: chapter generator work, 2026-12-15

Read this before changing anything in `chapter-gen/` or `scripts/chapter_gen.py`.
It records what was built and decided on 2026-12-15 so another agent or person
can pick up without the original conversation.

## The project in one paragraph

Dash-Template is a Quarto site for a county Community Health Assessment (CHA).
`chapter-gen/` is a planner: given a county's list of health indicators, it
proposes the CHA's data chapters, their sections ("categories"), and which
indicator goes where. Claude (the Anthropic API, model `claude-opus-5-5`) makes
the plan; a keyword-rule baseline does the same with no AI as a yardstick. A
person reviews the plan before it becomes `chapters/*.qmd` pages. Start with
`chapter-gen/README.md`, then `chapter-gen/SPEC.md` (the rules the model
reads) and `chapter-gen/taxonomy.yml` (the allowed chapters and sections).

## Where things stand

- `main` has everything. Pull requests #13 and #14 are merged. No open branches
  from this work.
- Claude passes all four test counties at 100% right chapter and 100% right
  section (latest run: `chapter-gen/eval/runs/20261215-144942-llm/`). Between
  the last two runs, only the rows the owner deliberately moved changed (7 of
  288), so results are stable run to run.
- The keyword baseline passes all four at the lower bar CI uses.
- Run folders under `chapter-gen/eval/runs/` are gitignored. So is the review
  spreadsheet `chapter-gen/eval/runs/20261215-133906-llm/orange-county-review.xlsx`
  (Claude's 80 low/medium-confidence Orange County placements). The owner has
  already ruled on the rows that mattered (below).

## Decisions the owner made (do not undo without asking)

| Decision | Where it lives |
|---|---|
| Pass marks: Claude needs 95% chapter and 95% section per county; keyword rules need 90% and 80% (CI runs those, so their bar must stay reachable). | `PASS_MARKS` in `scripts/chapter_gen.py`; `REQUIREMENTS.md` D11 |
| Who paid for a birth (Medicaid or self-pay births, uninsured mothers) goes to Health care access > Health insurance, linked from Mothers, infants, and children. Prenatal care itself stays in Mothers, infants, and children. | `SPEC.md` rule 2.2 |
| Potentially preventable hospital stays go to Health care access > Preventable hospital stays, even for one disease (preventable asthma or pneumonia admissions). | `SPEC.md` rule 2.2 |
| The SDOH chapter is titled "Social determinants of health" (matches the site's `chapters/07-sdoh.qmd`, Healthy People 2030, and NYS data). Its id stays `social-drivers`. | `taxonomy.yml` |
| New section Injury and violence > Unintentional injury, listed first: measures of all unintentional injuries together. One cause (falls, traffic) keeps its own section; all-injury totals, poisoning, drowning stay in Other injuries. | `taxonomy.yml` |
| New section Social determinants of health > Student population: who is in the schools (English learners, economically disadvantaged students, students with disabilities, by district), linked from Community profile. A table that also has outcomes such as graduation stays in Education. | `taxonomy.yml`; `SPEC.md` rule 2.7 |
| Kept as they were after review: `oc019` (poverty threshold table) in Income, jobs, and food; `oc126` (general communicable disease table) in Tick-borne, foodborne, and other infections; `oc027` (district demographics plus graduation) in Education. | Orange County `gold.json` |

## How to run things (this Mac)

Run from the repo root. On this Mac the command is `python3`, not `python`.

```bash
python3 scripts/chapter_gen.py eval                    # keyword baseline, free, seconds
python3 scripts/chapter_gen.py eval --engine llm       # Claude: about 5-9 minutes, roughly $1-3 per run
uv run --no-project --with pytest --with pyyaml python -m pytest -q tests/test_chapter_gen.py   # 20 tests; pytest is not installed globally
python3 scripts/chapter_gen.py check --input chapter-gen/examples/ex01-nys-county/input.json \
        --plan chapter-gen/examples/ex01-nys-county/expected_plan.json      # worked examples must pass check
```

- The Claude run bills the owner's Anthropic Console organization. Ask before
  running it. It uses the `ant auth login` sign-in on this Mac (no API key).
  If it says "Not signed in", the owner runs `ant auth login` in their own
  terminal; never ask for a key or token in chat.
- The script does not print token usage or cost; the Console's Usage page does.

## Rules for changing the generator

1. A rule change goes in `SPEC.md` (and `taxonomy.yml` if it adds or renames a
   section), **and** in every answer key it affects
   (`chapter-gen/eval/cases/*/gold.json`), **and** in the worked examples
   (`chapter-gen/examples/*/expected_plan.json`), which the model copies.
2. Keep worked examples and test cases separate: a county used as an example
   cannot also be a test case.
3. The JSON files are written with `json.dumps(..., indent=2, ensure_ascii=False) + "\n"`;
   editing them that way leaves no formatting noise.
4. After a change: run the tests, `check` both worked examples, run the keyword
   eval, and diff its placements against the previous baseline run, so you
   know exactly which rows moved. Then one Claude run to confirm.
5. Work on a branch and open a pull request; do not commit to `main`. CI
   (`.github/workflows/chapter-gen-check.yml`) runs the tests and the keyword
   eval on every pull request that touches the generator.

## GitHub on this Mac

The owner has two GitHub accounts: **SlayQuan** (personal, owns this repo) and
**Dcrandell-OCDOH** (work). `~/.gitconfig` picks the account by who owns the
repo: repos owned by OCDOH-Epidemiology or Dcrandell-OCDOH push only as the
work account (`~/.gitconfig-work-ocdoh`); everything else, including this
repo, pushes as SlayQuan through `gh`. Do not change that setup. The work
account is not yet signed in to `gh`, so work repos cannot push until the
owner adds it. Backup of the old git settings: `~/.gitconfig.backup-2026-12-15`.

## What's next (owner has not picked yet)

1. **A second real test county.** Claude is at 100% on all four test counties,
   so the tests can no longer show improvement. A county from the owner's
   Mid-Hudson regional CHA would be a real test, since the owner already
   decided where each indicator goes there. That CHA is the owner's work
   project; ask before copying its content into this repo.
2. **Connect the generator to the site.** Build the indicator list straight
   from Athena (`cha_raw.reference`; see `PIPELINE.md` and the "Input format"
   section of `chapter-gen/README.md`), and turn an approved plan into
   `chapters/*.qmd` pages.
3. **Small fixes.** Cache the shared prompt between counties: top-level
   `cache_control` in `generate_plan` caches the end of each county's message,
   so the roughly 19K-token shared instructions are never reused (about $0.20
   per run). Have `eval --engine llm` print token usage and cost per run.
