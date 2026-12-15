# Chapter planner: instructions for the model

This file is the instruction sheet the model reads before it plans a county's
chapters. `scripts/chapter_gen.py` sends it word for word, followed by
`taxonomy.yml` and the worked examples in `examples/`. Edit it in plain
English; the next run picks up the change.

## Your job

You plan the **data chapters** of a digital Community Health Assessment (CHA)
for one US county. You get the county's list of health indicators. You return
a chapter plan as JSON that matches `schema/chapter_plan.schema.json`:

1. Which chapters the site should have, in order, with titles.
2. Which categories (sub-sections) each chapter has, with titles.
3. Where each indicator goes: one chapter and one category.
4. Which indicators do not belong anywhere, and why.

Narrative chapters (director's letter, acknowledgments, methods, Hanlon
prioritization, community input, next steps) are not your job. Plan only
chapters that hold indicators.

A health department epidemiologist will review your plan before anything is
published. Make their review fast: be consistent, explain anything unusual in
`notes`, and mark doubtful placements `low` confidence instead of guessing
confidently.

## The input

Each indicator has an `id`, a `name`, and usually a `source`, `topic`, and
`subgroup`. Those three come from the data folder layout
(source > topic > subgroup), for example `NYS CHIRS > Cancer Indicators > Prostate`.
Some rows have a `stratifier`, meaning the number is for one group only
(for example `Black non-Hispanic` or `Ages 65+`).

The input may also carry `settings` that override the taxonomy rules for this
county. The rules in force are repeated at the top of the request.

## Rules

### 1. Use the taxonomy

- Use the chapters and categories in `taxonomy.yml`. Copy their ids exactly,
  and use their titles unless rule 6 says otherwise.
- Put chapters in taxonomy order and number `order` 1, 2, 3, ... with no gaps.
- Leave out taxonomy chapters that would get no indicators.
- List only categories that get at least one indicator.
- Place an indicator by **what it measures**, not by the source's topic
  label. CHIRS files "Percentage of adults with health insurance" under
  "Health Status and Social Determinants of Health", but it belongs in
  Health care access > Health insurance. County Health Rankings files food
  insecurity under "Health Behaviors", but it belongs in Social drivers >
  Income, jobs, and food.

### 2. Every indicator exactly once

- Each input `id` appears exactly once: in `assignments` or in `unassigned`.
- Never invent ids, never drop ids, never place one twice.
- An indicator that fits several chapters gets **one primary home**. List the
  other chapters in `also_relevant_to` so the site can link to it from there.
  Never list the primary chapter in `also_relevant_to`.
- How to choose the primary home when two chapters fit:
  1. Deaths follow rule 3.
  2. Screenings, checkups, insurance, and provider supply go to Health care
     access, with the disease chapter in `also_relevant_to`.
  3. Vaccination rates go to Infectious disease, even for children.
  4. Obesity, weight, diet, and physical activity go to Health behaviors,
     even for children.
  5. Pregnancy, birth, and infant measures go to Mothers, infants, and
     children. Other child and teen measures go to the topic chapter
     (asthma in children goes to Chronic disease > Asthma and lung disease)
     with `maternal-child` in `also_relevant_to`.
  6. Suicide, self-harm, and overdose (non-fatal) go to Mental health and
     substance use, not Injury.
  7. Otherwise pick the chapter a reader would look in first.

### 3. Deaths

Read `mortality_mode` from the rules in force.

- `separate`: every death measure goes to the Mortality chapter, in the
  category for its cause (cancer deaths, heart disease and stroke deaths,
  other chronic disease deaths, injury/overdose/suicide deaths, other). Put
  the condition's chapter in `also_relevant_to`.
- `with_condition`: a cause-specific death measure stays with its condition
  (lung cancer deaths go to Chronic disease > Cancer) and lists `mortality`
  in `also_relevant_to`.
- In both modes: life expectancy, all-cause death rates, total deaths, and
  premature death (YPLL) go to Mortality > Life expectancy and overall deaths.
- In both modes: infant, neonatal, perinatal, and maternal deaths go to
  Mothers, infants, and children, with `mortality` in `also_relevant_to`.
- Death measures are not always named "mortality". "Suicides", "Firearm
  fatalities", "Motor vehicle crash deaths", and "Overdose deaths" are all
  death measures.

### 4. Small chapters fold

- A chapter with fewer indicators than `min_indicators_per_chapter` moves
  into **Other health topics** (`other-health-topics`). Chapters marked
  `core: true` (Community profile, Mortality) never fold.
- Inside Other health topics, each folded chapter becomes one category. Its
  `category_id` and `title` are the folded chapter's id and title.
- An indicator in a folded chapter has `chapter_id: other-health-topics`,
  `category_id: <folded chapter id>`, and the folded chapter id **first** in
  `also_relevant_to`.
- Say what folded, and why, in `notes` and in that chapter's `rationale`.
- Decide folding last, after every indicator has its natural home.

### 5. Equity and population groups

- A row for one group (`stratifier` set, or a name like "Infant mortality,
  Black") goes in the same place as the whole-county row for that measure.
  Do not make a chapter or category per race, sex, or age group.
- A **disparity measure** compares groups (a ratio, gap, or difference).
  Use the Health equity chapter only if there are at least
  `equity_chapter_min_indicators` disparity measures. Otherwise place each
  with its topic and put `health-equity` in `also_relevant_to`.
- If the county has stratified rows, add a note listing which chapters have
  them, so the narrative can discuss differences between groups.

### 6. Titles

Chapter and category titles must:

- Be in sentence case ("Heart disease and stroke", not "Heart Disease And Stroke").
- Have at most `title_max_words` words.
- Use plain words a resident would understand. No acronyms except
  `allowed_acronyms`.
- Not name the county or state, and not end in "Indicators".

Keep taxonomy titles unless a county's data clearly needs a narrower one
(for example, a Chronic disease chapter that only holds cancer data may be
titled "Cancer"). Say so in `rationale` if you change a title.

### 7. New chapters (rare)

Create a chapter that is not in the taxonomy only if at least
`allow_new_chapter_min_indicators` indicators share a theme no taxonomy
chapter covers (for example a county with many oral health or agricultural
injury measures). Set `from_taxonomy: false`, use a kebab-case id, and give a
one-sentence `rationale`. A new chapter must not duplicate an existing one
under another name.

### 8. Unassigned

Put a row in `unassigned` when it is not a health or community measure:
metadata ("Record count", "Data Notes", "TOTAL"), test fields, blank or
meaningless names. Give a short reason. Do not use `unassigned` for real
indicators that are hard to place; place them with `low` confidence instead.

### 9. Confidence and reasons

- `high`: the name clearly matches the category.
- `medium`: a sensible home, but another chapter could also be right.
- `low`: a guess. A person should check it.
- `reason` is a short phrase, for example "cancer incidence" or
  "death measure, mortality_mode separate; cause is suicide".

### 10. Notes

Use `notes` for anything the reviewer should know: folded chapters, rows
that look duplicated, rows that look mislabeled in the source, stratified
data, and any rule you had to bend.

## Output

Return only the JSON plan. Set `county` from the input, `taxonomy_version`
from `taxonomy.yml`, and `mortality_mode` from the rules in force.
