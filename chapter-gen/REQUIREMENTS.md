# Chapter generator: requirements

Status: draft, 2026-12-15. Defaults below are already built in. Items marked
**Open** need a decision from DQ; each one is a one-line change in
`taxonomy.yml` or `SPEC.md`.

## Goal

Given one county's indicator list, produce a reviewable plan of data
chapters: chapter names, categories inside each chapter, and the chapter and
category for every indicator. The plan is a draft for an epidemiologist to
approve, not a finished site.

## In scope now

- Input: one JSON file per county (`schema/indicator_list.schema.json`),
  with `source > topic > subgroup` per indicator to match the Athena layout.
- Output: one JSON plan (`schema/chapter_plan.schema.json`).
- A rule checker, an offline keyword baseline, a Claude call (direct API or
  Bedrock), and a scored test set.

## Not in scope yet

- Reading the county's folders from Athena or S3 and building the input file
  (next phase).
- Writing `chapters/*.qmd` files and `_quarto.yml` navigation from an
  approved plan (phase after that).
- Chapter narrative text.
- Changing `pipeline/sql/05_indicators_from_reference.sql`. It still uses its
  own four-chapter mapping until an approved plan replaces it.

## Decisions built in (change any of them)

| # | Question | Default | Where |
|---|---|---|---|
| D1 | Train or fine-tune a model? | No. Spec + taxonomy + worked examples + JSON schema + test set. Revisit only with hundreds of reviewed plans. | README |
| D2 | Fixed chapter list or free-form? | Fixed menu (`taxonomy.yml`, 12 chapters plus a fallback). New chapters only when 5+ indicators share a theme nothing covers. Keeps counties comparable and sites consistent. | `rules.allow_new_chapter_min_indicators` |
| D3 | Indicator fits two chapters | One primary home, others in `also_relevant_to` (the site can link to it from there). Tie-break order is in SPEC rule 2. | SPEC.md |
| D4 | Deaths | `separate`: all death measures in a Mortality chapter, by cause (what the Orange County site does). Per county you can switch to `with_condition`. Infant and maternal deaths always stay in Mothers, infants, and children. | `rules.mortality_mode` |
| D5 | Small counties with thin data | A non-core chapter with fewer than 3 indicators folds into "Other health topics". Community profile and Mortality never fold. | `rules.min_indicators_per_chapter` |
| D6 | Equity and race/sex/age rows | Stratified rows sit with their topic, never a chapter per group. A Health equity chapter only with 3+ explicit disparity measures (ratios, gaps). | `rules.equity_chapter_min_indicators` |
| D7 | Social drivers (SDOH) | One chapter, categories follow the Healthy People 2030 domains. Health care access is its own chapter because most CHAs, and NYS Prevention Agenda work, report it separately. | taxonomy.yml |
| D8 | Naming | Sentence case, 6 words max, plain words, no county name, no "Indicators", only common acronyms (HIV, STI, COVID-19, WIC, ED). | `rules.title_*`, SPEC rule 6 |
| D9 | Junk rows | Metadata and test rows go to `unassigned` with a reason; real but hard rows are placed with `low` confidence. Nothing is silently dropped. | SPEC rule 8 |
| D10 | Narrative chapters | Not planned by the generator (letter, methods, Hanlon, community input, next steps stay as template chapters). | SPEC.md |
| D11 | Which model | Claude Opus 5.5, direct API or Amazon Bedrock (same AWS account as Athena). Output is forced to the JSON schema. | `scripts/chapter_gen.py` |
| D12 | When is it good enough? | Per test county: 90% of indicators in an acceptable chapter, 80% in the right category, every junk row unassigned, zero rule errors. | `PASS_*` in the script |

## Open questions for DQ

1. **Mortality style.** Keep one Mortality chapter for every county (D4), or
   make `with_condition` the default? Orange County uses a separate chapter
   today.
2. **Fold threshold.** Is 3 indicators the right minimum for a chapter? Small
   rural counties will fold a lot at 3.
3. **Chapter titles.** Do counties expect HP2030-style names ("Social
   drivers of health") or their own ("Leading health issues", the current
   Orange County title)? The taxonomy can carry county-specific titles.
4. **Mid-Hudson.** A regional CHA covers several counties. Should a plan be
   per county, or one plan for the region with county breakdowns as
   stratifiers?
5. **Test set from real work.** The three test counties are realistic but
   made up. The strongest next step is to add Orange County's and
   Mid-Hudson's real indicator lists, with your published chapters as the
   answer key.
6. **NYS Prevention Agenda 2025–2030.** Should each chapter also carry the
   Prevention Agenda priority it maps to, so NY CHAs can cross-walk to the
   state plan? (Easy to add as a tag in `taxonomy.yml`.)
7. **Who reviews.** Will a county epidemiologist approve each plan, or only
   you? That decides whether the plan needs a printable review sheet.

## Known gaps

- The keyword baseline was tuned on these same test cases, so its scores
  look better than they would on a new county. Judge the model on new cases.
- The model may give slightly different plans on repeated runs. The rule
  checker catches broken plans; the eval shows how often answers drift. Run
  `eval --engine llm` two or three times before trusting a change.
- Data suppression (small numbers) is handled by the Athena public view, not
  here. A chapter can be planned for data that later shows as "Suppressed".

## Next phases

1. Export `cha_raw.reference` (or a county's S3 folders) to the input JSON.
2. Add real counties to `eval/cases/`.
3. Turn an approved plan into `chapters/NN-<chapter_id>.qmd` stubs and the
   `_quarto.yml` "The Assessment" menu, and use it in place of the chapter
   `CASE` in `05_indicators_from_reference.sql`.
