# Chapter generator: requirements

Status: updated 2026-12-15 with DQ's answers. One plan per county.

## Goal

Given one county's indicator list, produce a reviewable plan of data
chapters: chapter names, categories inside each chapter, and the chapter and
category for every indicator. The plan is a draft for an epidemiologist to
approve, not a finished site.

## The standard, and where it comes from

### Which chapters a CHA has

The chapter list comes from what a CHA is required to contain, not from how
many indicators a county happens to have.

| What the CHA must show | PHAB Measure 1.1.1 | NYS DOH 2025–2030 guidance | Chapter(s) |
|---|---|---|---|
| Who lives here | (d) demographics: race, ethnicity, languages | Community Description: Demographics | Community profile (**required**) |
| Health status | (e) health challenges: health status | Relevant Health Indicators, with trends and comparisons | Mortality (**required**), plus the health challenge topics |
| Behaviors | (e) "health status and health behaviors" | Health Challenges and Associated Risk Factors | Health behaviors (**required**) |
| Why: contributing factors | (f) inequities in SDOH or the built environment | Risk factors: behavioral, environmental, socioeconomic; Prevention Agenda SDOH domains | Social determinants of health (**required**) |
| Access to care | | Demographics list includes health insurance and access to regular care; Prevention Agenda "Health Care Access and Quality" domain | Health care access and quality (**required**) |
| Disparities | (e) and (f): differences between subpopulations or areas | Compare by race/ethnicity, age, gender; high-risk populations | Inside every chapter (stratified rows); Health equity chapter only with 3+ disparity measures |
| Health challenge topics | (e) | Leading health problems | Mothers, infants, and children; Chronic disease; Infectious disease; Mental health and substance use; Injury and violence; Environmental health (**expected**: shown whenever the county has data) |
| Partners, methods, community input, assets | (a), (b), (c), (g) | Data Sources, Methods, Community Engagement, Assets and Resources | Narrative chapters, already in the template; not planned by the generator |

So a plan always has the 5 required chapters, plus each expected chapter the
county has any data for (up to 11), plus Health equity when rule 5 allows. A
required chapter with no data stays in the plan, marked `data_gap: true`, so
the gap is visible before publishing.

Sources: [PHAB Measure 1.1.1 via the NACCHO MAPP–PHAB crosswalk](https://www.naccho.org/uploads/downloadable-resources/Programs/Public-Health-Infrastructure/MAPP-and-PHAB-Crosswalk-2024-V2-Final.pdf),
[NYS DOH 2025–2030 letter and community health planning guidance](https://healthweb-back.health.ny.gov/prevention/prevention_agenda/2025-2030/docs/letter_and_guidance.pdf),
[Florida DOH CHA minimum criteria](https://www.floridahealth.gov/about/administrative-functions/purchasing/grant-funding-opportunities/RFA23-001_Exhibit_C_CHA_Minimum_Criteria.docx) (same PHAB elements, a second state's reading).

### Where deaths go

**Standard: `with_condition`.** Mortality shows the overall picture (life
expectancy, all deaths, leading causes, premature death). Each cause-specific
death rate sits with its condition and is linked from Mortality.

| CHA | What it does |
|---|---|
| Orange County 2025–2030 (published) | Mortality chapter = All-Cause Mortality, Leading Causes of Death, Premature Death. Overdose fatalities sit in Health Behaviors > Substance Use. |
| Mid-Hudson Regional 2025–2030 (published) | Health Indicators opens with Mortality and Premature Death, then each disease section (CLRD, cardiovascular, stroke, coronary heart disease) shows its own hospitalization and mortality rates. Suicide sits in Behavioral Health. |
| Cook County, IL 2026 | No mortality chapter; all-cause, life expectancy, and YPLL open General Health, and each topic chapter has its own mortality subsection. |
| Tompkins County, NY 2025–2030 | Organized by the five Prevention Agenda domains; no standalone death chapter. |

The old rule in `pipeline/sql/05_indicators_from_reference.sql` (any title
with "mortality" or "death" goes to `06-mortality`) does not match your own
published CHAs. It should switch when an approved plan replaces that mapping.
A county that wants one death chapter can still set `mortality_mode: separate`.

## Decisions built in

| # | Question | Decision | Where |
|---|---|---|---|
| D1 | Train or fine-tune a model? | No. Spec + taxonomy + worked examples + JSON schema + test set. | README |
| D2 | Fixed chapter list or free-form? | Fixed menu, required/expected/optional per chapter (above). New chapters only when 5+ indicators share a theme nothing covers. | `taxonomy.yml` |
| D3 | Indicator fits two chapters | One primary home, others in `also_relevant_to`. Tie-break order in SPEC rule 2. | SPEC.md |
| D4 | Deaths | `with_condition` (above). Infant, child, and maternal deaths always in Mothers, infants, and children. | `rules.mortality_mode` |
| D5 | Small counties with thin data | No merging. Expected chapters show with even one indicator; required chapters show as data gaps. | SPEC rule 4 |
| D6 | Equity and race/sex/age rows | Stratified rows sit with their topic. Plan notes say which chapters have them, and warn when none do. Health equity chapter only with 3+ disparity measures. | SPEC rule 5 |
| D7 | Naming | Sentence case, 6 words max, plain words, no county name, no "Indicators", common acronyms only. | `rules.title_*` |
| D8 | Junk rows | `unassigned` with a reason; real but hard rows placed with `low` confidence. | SPEC rule 8 |
| D9 | Scope | One plan per county. Regional plans later. Narrative chapters not planned. | |
| D10 | Model | Claude Opus 5.5, direct API or Amazon Bedrock. Output forced to the JSON schema. | `scripts/chapter_gen.py` |
| D11 | Good enough? | Per test county: Claude needs 95% right chapter and 95% right category; the keyword rules (the yardstick CI runs) need 90% and 80%. Both: every junk row unassigned, zero rule errors. | `PASS_MARKS` in the script |

## Still open

1. **Chapter titles.** HP2030-style names ("Social determinants of health") or
   your published ones ("SDOH", "Leading health issues")? The taxonomy can
   hold either.
2. **NYS Prevention Agenda tags.** Tag each category with its Prevention
   Agenda 2025–2030 domain and priority so NY plans cross-walk to the state
   plan.
3. **More real test cases.** Orange County is in
   (`eval/cases/orange-county-ny-published`). Mid-Hudson's counties can follow
   one at a time.

## Known gaps

- The keyword baseline was tuned on the three made-up test cases, so its
  scores there look better than they would on a new county. The Orange County
  case is real and was not tuned against, except one general fix (ignore "by
  Race and Ethnicity"-style phrases when choosing a topic, per SPEC rule 5).
  It scores 92% chapter / 93% category there.

## Orange County test case

`eval/cases/orange-county-ny-published` is every table and figure in the
published Orange County CHA 2025–2030 data chapters (05–09), 195 rows after
merging each table with its matching figure. 109 rows are broken down by
race and ethnicity, age or sex, or place. The answer key is where OC
published each one, translated to `taxonomy.yml`:

| OC published section | Taxonomy chapter |
|---|---|
| 05 Demographics | Community profile (employment tables: Social determinants of health) |
| 06 Mortality: all-cause, leading causes, premature death | Mortality, same three categories |
| 07 SDOH: income, poverty, education, housing, transport | Social determinants of health |
| 07 SDOH 8.2 Health Care Access and Quality | Health care access and quality |
| 07 SDOH 8.3 child blood lead | Environmental health (OC's SDOH chapter accepted as alternate) |
| 08 Leading Health Issues: circulatory, respiratory, diabetes, cirrhosis, kidney, cancer | Chronic disease, deaths included (matches the with_condition standard) |
| 08 Pneumonia and influenza; communicable disease; hepatitis; STIs and HIV | Infectious disease |
| 08 Obesity | Health behaviors (Chronic disease accepted as alternate) |
| 08 Maternal and Child Health | Mothers, infants, and children |
| 09 Health Behaviors: substance use, overdose fatalities | Mental health and substance use (Health behaviors accepted as alternate) |
| 09 Alcohol, smoking | Health behaviors |
| 09 Injury, falls | Injury and violence; self-harm and suicide go to Mental health and substance use |
| 09 Preventative screenings | Health care access and quality (current asthma and diabetes rows: Chronic disease) |

Each answer records `oc_published_section` and `oc_object` so any
disagreement can be traced to the published page. The source workbook has a
typo the generator has to cope with: "Colon and Rectum Cance Incidence".
- Repeated model runs can differ slightly. The rule checker catches broken
  plans; run `eval --engine llm` two or three times before trusting a change.
- Suppression of small numbers is handled by the Athena public view, not
  here.

## Next phases

1. Build the input JSON from `cha_raw.reference` or a county's S3 folders
   (source > topic > subgroup).
2. Turn an approved plan into `chapters/NN-<chapter_id>.qmd` stubs and the
   `_quarto.yml` "The Assessment" menu, and use it in place of the chapter
   `CASE` in `05_indicators_from_reference.sql`.
