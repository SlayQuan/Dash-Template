# Narrative rules for CHA indicator paragraphs

Status: draft, 2026-12-16. This file tells a chapter generator how to turn
indicator rows into textbook-style Community Health Assessment paragraphs.
It does not place indicators. Placement stays in [`SPEC.md`](SPEC.md) and
[`taxonomy.yml`](taxonomy.yml).

A paragraph fails review when it breaks a **MUST**. A **SHOULD** is the
house default; break it only when the row cannot support it, and do not
break it to sound more like an exemplar.

## Sources these rules were taken from

Quotes below are copied from the digital books' source files (the public
HTML renders those files). Section numbers are the published book sections.
The Mid-Hudson print PDFs are the same 2025 assessment; their sentences are
close to the digital book and are not always the same words, so no quote
below is attributed to a PDF page.

Reached and used:

| Source | URL | What was used |
|---|---|---|
| Orange County CHA 2025–2030 (digital book) | https://ocdoh-epidemiology.github.io/Orange-County-CHA-2025-2030/ | Chapter order, mortality, SDOH, leading health issues, health behaviors, data-source list |
| Orange County book source | https://github.com/OCDOH-Epidemiology/Orange-County-CHA-2025-2030 | `_quarto.yml` and the `.qmd` sentences quoted below |
| Mid-Hudson Regional CHA 2025 (digital book) | https://ocdoh-epidemiology.github.io/Mid-Hudson-Regional-Digital-CHA-2025-2030/ | Chapter order, data notes, health indicators, SDOH, health behaviors, environmental indicators |
| Mid-Hudson book source | https://github.com/OCDOH-Epidemiology/Mid-Hudson-Regional-Digital-CHA-2025-2030 | `_quarto.yml` and the `.qmd` sentences quoted below |
| Mid-Hudson Region CHA 2025 PDF (Dutchess host) | https://www.dutchessny.gov/Departments/DBCH/Docs/MHRCHA2025.pdf | Table of contents and the print edition of the same regional assessment |
| Same PDF (Putnam host) | https://www.putnamcountyny.gov/images/Departments/Department_of_Health/PDF_Documents/2025-Regional-CHA-FINAL-12052025.pdf | Same document, second host |
| This template, published | https://slayquan.github.io/Dash-Template/ | At-a-glance cards and the reliability legend. Indicator chapters there are stubs, not textbook paragraphs |

Also read in this repo, and not used as prose exemplars: `README.md`,
`PIPELINE.md`, `chapter-gen/SPEC.md`, `chapter-gen/REQUIREMENTS.md`,
`chapter-gen/README.md`, `chapter-gen/taxonomy.yml`,
`_templates/chapter-templates/CHAPTER-TEXT-TEMPLATE.md`, `chapters/*.qmd`,
`client-materials/CLIENT-CHECKLIST.md`, and the JSON plans under
`chapter-gen/examples/` and `chapter-gen/eval/cases/`. Those files decide
placement, reliability thresholds, and page shape. They do not contain
indicator narrative to copy.

The 2025 books name the Hudson Valley Public Health Collaborative and the
seven Mid-Hudson local health departments. A HealthlinkNY page for this
cycle was not used. "Changed for Healthlink" in the Dutchess PDF is a
survey form field in an appendix, not the assessment's publisher.

This repo's published chapters (`chapters/06-mortality.qmd`,
`chapters/07-sdoh.qmd`, and the rest of `chapters/*.qmd`) are one-sentence
stubs plus a call to `render_chapter`. The narrative the generator writes
has to follow those stubs' reading rules, especially
`chapters/02-data-sources.qmd`: **higher** and **lower** describe the size
of the number, and the reliability word on the row is Reportable, Caution,
Suppress, or Not assessed.

## How the exemplars build a paragraph

Both books use the same skeleton. A section opens by defining the measure
in plain language. The next sentences give the place, the year, the number,
and the unit, then set that number beside a comparator (another county, the
region, New York State, New York State excluding New York City, or a
stated target). A further sentence, when the table has the rows, gives the
trend or the gap between groups. The table note, not the main sentence,
holds the survey question, the ICD codes, the age standard, and the
suppression mark.

**Define, then count.** Orange County, section 7, Mortality:

> Mortality measures the frequency and distribution of deaths in a population and serves as a summary indicator of community health and health system performance.

Template: `{Measure} is {one plain definition of what is counted and who is included}.`

**Trend with both endpoints, and a group comparison.** Same section, 7.1 All-Cause Mortality:

> Across 2020–2023, Orange County recorded 12,712 deaths, with the age-adjusted all-cause mortality rate declining from 887.8 per 100,000 in 2020 to 708.2 in 2023.

> Mortality also differed by sex, with males consistently experiencing higher age-adjusted all-cause mortality than females from 2020–2023.

Template: `The {measure} {rose or fell} from {first value} {unit} in {first year} to {last value} in {last year}.`

**Higher than the state.** Orange County, section 9.1.6 Asthma:

> In 2024, Orange County’s value (58.1 per 10,000) was higher than Mid-Hudson (52.9 per 10,000) and higher than New York State excluding NYC (56.8 per 10,000), while New York State was 60.6 per 10,000.

Template: `In {year}, {place} ({value} {unit}) was higher than {comparator A} ({value A}) and higher than {comparator B} ({value B}).`

**Lower than the state.** Orange County, section 9.6 Chronic Kidney Disease:

> In 2021, Orange County’s CKD ED visit rate (139.1 per 10,000) was lower than New York State excluding NYC (170.0 per 10,000) and New York State (180.6 per 10,000).

Template: `In {year}, {place}’s {measure} ({value} {unit}) was lower than {comparator} ({comparator value}).`

**Disparity, group beside group.** Orange County, section 8, Social Determinants of Health:

> In 2023, the share living below the federal poverty level was 9.3% among non-Hispanic White residents, compared with 17.7% among non-Hispanic Black residents and 21.2% among Hispanic/Latino residents.

Template: `In {year}, {measure} was {value A} among {group A}, compared with {value B} among {group B}.`

**Trend that names the comparator’s path.** Same Orange County section:

> Orange County’s unemployment rate fell from 8.4% in 2020 to 3.4% in 2023, closely tracking NYS excluding NYC (8.3% to 3.5%).

Template: `{Place}’s {measure} {fell or rose} from {start} in {year 1} to {end} in {year 2}, compared with {comparator} ({start} to {end}).`

**Preferred direction only when the note says so.** Orange County, section 8.2, note under potentially preventable hospitalizations:

> Because this estimates the number of potentially avoidable hospital admissions, a lower rate is desirable.

Template: `A {lower or higher} {rate or percent} is the direction stated for this indicator.` Use this sentence only when the row note or a supplied target says that direction.

**State and rest-of-state in one sentence, plus a target that is actually in the source.** Mid-Hudson, section 10.2 Premature Death:

> In 2022, the percentage of deaths that were premature in the M-H Region (21%) was lower than in NYS (22%) and NYS excluding NYC (23.6%).

> Four counties in the region (Putnam, Rockland, Ulster, and Westchester) met the objective in the Prevention Agenda 2025–2030 of falling below 22.4% by 2030.

Template: `In {year}, {place} ({value}) was {higher or lower} than {State} ({value}) and {State excluding a named city} ({value}). {Place} was {above or below} the stated objective of {target}.`

**Disparity plus the target number.** Same section:

> Across the M-H Region, Black non-Hispanic residents experience premature death at a higher rate than White non-Hispanic residents. In 2022, the largest difference was in Ulster County (25.3%) and the smallest was in Sullivan County (8.0%). The Prevention Agenda 2025–2030 sets an objective of 18.4% for this measure.

Template: `{Group A} had a higher {measure} than {group B}. In {year}, the largest {gap} was in {place} ({value}) and the smallest was in {place} ({value}). The stated objective for this measure is {target}.`

**Unstable rate, number still shown.** Mid-Hudson, section 10.3.5 Cerebrovascular Disease:

> It must be noted that the rate for non-Hispanic Blacks during this period is statistically unstable.

Template: `The {group} {measure} ({value}) is unstable and should be read with caution.`

**Suppressed cell, letter instead of a number.** Mid-Hudson, section 4.7 Data Notes:

> Some rates/percentages based on small numbers are suppressed because they do not meet the criteria for confidentiality (notated by “s”). Other rates/percentages based on small numbers are presented but are not considered reliable since they can fluctuate greatly over time. These measures are indicated as unstable due to a small numerator (notated by “*”).

Orange County, section 9.1.4, says the same thing in a results paragraph:

> As with other mortality measures in this subsection, suppression (“s”) was used in some stratified rows where small counts limited stable rate estimation.

Template: `The {group or place} value is withheld. It is not shown because the count is too small, and it is not zero.`

**Why rest-of-state is the fairer comparator, when both exist.** Mid-Hudson, section 4.7:

> The population of NYC is not similar to that of the Mid-Hudson Region. Therefore, comparing rates/percentages of counties to NYS excluding NYC, rather than to the whole of NYS, provides a more accurate comparison. When possible, measures for both NYS and NYS excluding NYC are provided.

Template: `Compared with {State excluding the named city} ({value}) and with {State} ({value}).` Include a comparator only when that comparator is on the row.

**Age-adjusted, and three-year averages, live in the method note.** Mid-Hudson, section 4.7:

> The age-adjusted rates are rates that would have existed if the population under study had the same age distribution as the "standard" population. [...] Age-adjusted rates are used when available and are calculated using the US 2000 standard population.

> When possible, rates are based on a three-year average rather than a single-year estimate to provide a more reliable comparison.

Template: say `age-adjusted` or `three-year` only when the row’s name, year, or note says so.

**Injury opens on unintentional injury.** Mid-Hudson, section 13.1.1 Injury, defines both kinds and then leads with unintentional injury. Orange County, section 10.2, orders the section Unintentional Injury, then Falls, then Self-harm.

> Injuries fall into two distinct categories: intentional acts (such as assaults or suicides) and unintentional incidents (such as falls, car accidents, or poisoning).

> The unintentional injury mortality rate is trending up in all seven counties, alongside NYS excluding NYC and NYS overall.

Template: `Unintentional injury is {the overall measure}. In {years}, {place}’s {measure} was {value} {unit}, {higher or lower} than {comparator}.`

**A target that belongs to a named objective.** Mid-Hudson, section 13.3 Motor Vehicle Accidents:

> Between 2020 and 2022, Sullivan County had the highest three-year average motor vehicle-related mortality rate in the Mid-Hudson (M-H) Region at 14.9 per 100,000 population, and alongside Ulster County it was above the Healthy People 2030 target of 10.1 per 100,000 population.

Template: `{Place} ({value} {unit}, {years}) was {above or below} the {named program} target of {target} {unit}.`

**No state figure in the opening clause.** Orange County, section 8, leads with the county number before any state comparison:

> Social determinants of health (SDOH) describe the conditions in the environments where people are born, live, learn, work, play, worship, and age.

The income sentence in that section states the county median first (`$96,497` in 2023) and only later compares a related poverty measure with the state. When the row has no comparator, stop after the county number.

Template: `In {year}, {place}’s {measure} was {value} {unit}. No comparison was reported for this indicator.`

## Rules

### 1. What this writing covers

1. **MUST** write only the indicator narrative for one assessment chapter: a short chapter opening, one paragraph for each indicator or for a cluster of rows that are the same measure, and one closing takeaway for the chapter.
2. **MUST** leave placement alone. The chapter and category are already chosen. Do not argue that a row belongs in a different chapter.
3. **MUST NOT** write the director’s letter, methods essay, Hanlon scoring, community-input findings, or the improvement plan. Those pages already exist.
4. **SHOULD** keep a chapter opening to 2–4 sentences, matching `_templates/chapter-templates/CHAPTER-TEXT-TEMPLATE.md`. Say what the chapter covers. Do not preview every number.

### 2. Voice

5. **MUST** write in the third person, about the county named on the rows. Use that county’s name. Do not write "we", "our county", or "this department".
6. **MUST** use plain sentences a resident can read aloud. Define a technical term once, in the chapter or category opening, then use the indicator’s own name.
7. **SHOULD** stay within 2–6 sentences for one indicator cluster. One cluster is the same measure split by year, group, or place.
8. **MUST NOT** give advice ("residents should", "the county must"). The paragraph reports the published numbers.

### 3. Numbers, years, and units

9. **MUST** include the place, the year or year span printed on the row, the value, and the unit, for every Reportable, Caution, or Not assessed row whose value is present.
10. **MUST** copy the published value. Do not round 58.1 to 58, and do not put "about" or "approximately" in front of a value the row already gives.
11. **MUST** say "age-adjusted" only when the row name or note says the rate is age-adjusted. **MUST** say "three-year" only when the row’s year span is a multi-year period.
12. **MUST** repeat a definition, ICD list, or survey question only when that text is on the row or its note. Do not add a clinical definition from outside the row.
13. **SHOULD** mention a limitation that the note already states (events recorded in New York City are excluded, the denominator is an ACS 5-year estimate, the rate is a three-year average) once in the cluster, not in every sentence.

### 4. Comparisons

14. **MUST** use **higher** and **lower** for the size of the number. Those words are not a grade. A higher death rate and a higher graduation rate are both "higher".
15. **MUST** compare the county only with comparators that are on the rows. If the row has New York State and New York State excluding New York City, report both, each with its value. If it has one, report that one. Do not add the United States, the nation, a region, or "excluding New York City" when that figure is absent.
16. **MUST NOT** call the county better, worse, improved, or burdened unless the row note or a supplied target states the preferred direction. When the note says a lower rate is desirable, or names a target, say whether the county is above or below that target and repeat the target value.
17. **MUST NOT** say "highest" or "lowest" unless the rows include the set being ranked (the counties, the ZIP codes, the groups). A single state total does not make the county the highest in the state.
18. **MUST NOT** compute a ratio, a percent difference, or a "times as high" figure. If a gap indicator is already on a row, report that row’s value. Otherwise report the two group values side by side.

### 5. Trends

19. **MUST**, when two or more years are on the rows, state the first and last supplied values and whether the last is higher or lower than the first.
20. **SHOULD** stop at those endpoints. Words such as "steadily", "sharply", or "plateaued" are allowed only when at least three years are present and every step moves the same way.
21. **MUST NOT** write "statistically significant", "significant increase", or "significant decrease". The rows do not carry a hypothesis test.

### 6. Disparities

22. **MUST**, when the cluster has group rows (race, ethnicity, age, sex, or geography), give at least the overall value and the group values that the input includes, using "compared with".
23. **MUST** keep every group row in the same paragraph as its overall measure. Do not open a separate chapter voice for one race, sex, or age.
24. **MUST NOT** explain the gap by a cause (poverty caused the deaths, racism caused the gap, behavior caused the disease) unless that causal sentence is already a note on the row. The paragraph may say the gap exists.

### 7. Reliability badges

Thresholds are the ones in `county-config.yml` and `scripts/reliability.py`.
The badge is already on the row. The paragraph repeats it in words. It does
not recompute it.

| Badge | When the row has it | What the paragraph does with the value |
|---|---|---|
| Reportable | The estimate cleared the checks its inputs support | State the value. No reliability caveat is required. |
| Caution | A rate based on at least 10 and fewer than 20 events, or a relative standard error above 30% and at most 50%, or a source note that the rate is unstable when no count or error was supplied | State the value, then say it is unstable and should be read with caution. Give the row’s reason in plain words. |
| Suppress | A count under 10, a rate based on fewer than 10 events, or a relative standard error above 50% | Do not print the value. Say it is withheld. Say it is not zero. |
| Not assessed | No event count, no standard error, and no confidence interval | State the value if the row still has one. Say the estimate was not assessed because those inputs were missing. |

25. **MUST** treat Suppress as the strongest badge. If a row is Suppress, do not also describe it as Caution, and do not rank that place or group as highest or lowest.
26. **MUST** treat a Caution value as too unstable to carry a ranking word ("highest", "lowest", "leading") by itself. The overall Reportable rate may be ranked. The Caution subgroup is reported with its caveat.
27. **MUST NOT** describe Not assessed as unreliable, unstable, or suppressed. Missing inputs are not a failed check. The published site still shows the number.
28. **MUST NOT** describe Suppress as a measured zero, as "no cases", or as a small rate. The number was withheld.
29. **MUST NOT** print a numerator, a standard error, or an interval bound that the published row does not display. Use the badge and `reliability_reason`. The reason strings already in the rater are enough: "Count is under 10.", "Fewer than 10 events.", "Fewer than 20 events, so the rate is unstable.", "Relative standard error is {percent}, above 30%.", "Relative standard error is {percent}, above 50%.", "No event count, standard error, or confidence interval was available to rate this estimate."
30. **SHOULD** leave the word Reportable off the sentence. The table already shows it. Say it only when the paragraph would otherwise be read as a warning.

The exemplars mark confidentiality with "s" and an unstable rate with "*".
They still print the unstable number. This product does not. A row badged
Suppress is omitted from the sentence as a number, even when an exemplar
would have printed it with an asterisk. See Conflicts.

### 8. Targets and programs

31. **MUST NOT** invent a Prevention Agenda objective, a Healthy People target, or any other benchmark number. Name a target only when the row or its note includes the program name and the target value.
32. **MUST**, when a target is supplied, say the county value, the target value, and whether the county is above or below the target. Keep "higher" and "lower" for the state comparison, and "above" and "below" for the target.
33. **SHOULD** name the program exactly as the note names it ("Prevention Agenda 2025–2030", "Healthy People 2030"). Do not upgrade a state comparison into a Prevention Agenda result.

### 9. Closing takeaway

34. **MUST** make the chapter takeaway one sentence, and **MUST** use only a comparison already stated in the chapter.
35. **MUST NOT** put a new number, a new cause, or a recommendation in the takeaway.

## Paragraph templates by situation

Use the row’s own names. Braces are slots, not text to leave in the paragraph.
Reliability is the last clause.

**Reportable, higher than the state (or other supplied comparator).**

> In {year}, {county}’s {measure} was {value} {unit}, higher than {comparator} ({comparator value} {unit}).

**Reportable, lower than the state.**

> In {year}, {county}’s {measure} was {value} {unit}, lower than {comparator} ({comparator value} {unit}).

**Reportable, no comparator on the row.**

> In {year}, {county}’s {measure} was {value} {unit}. No comparison was reported.

**Trend, last value higher than the first.**

> {County}’s {measure} rose from {first value} {unit} in {first year} to {last value} {unit} in {last year}.

**Trend, last value lower than the first.**

> {County}’s {measure} fell from {first value} {unit} in {first year} to {last value} {unit} in {last year}.

**Disparity (two or more groups, values shown).**

> In {year}, {measure} was {value A} {unit} among {group A}, compared with {value B} {unit} among {group B}.

**Target supplied on the row.**

> {County}’s {year} value ({value} {unit}) was {above or below} the {program} target of {target} {unit}.

**Caution (value stays, with the reason).**

> In {year}, {county}’s {measure} was {value} {unit}, {higher or lower} than {comparator} ({comparator value}). This estimate is Caution: {reliability_reason}

**Suppress (value omitted).**

> The {year} {measure} for {group or place} is withheld (Suppress: {reliability_reason}). A suppressed value is not zero.

**Not assessed (value stays, inputs were missing).**

> In {year}, {county}’s {measure} was {value} {unit}, {higher or lower} than {comparator} ({comparator value}). Reliability was Not assessed: no event count, standard error, or confidence interval was available.

**Not assessed, and no comparator.**

> In {year}, {county}’s {measure} was {value} {unit}. No comparison was reported. Reliability was Not assessed: no event count, standard error, or confidence interval was available.

## Do and don't

Do:

- Lead with the county, the year, and the number.
- Pair every comparator with its number.
- Put group values in the same paragraph as the total.
- Use the indicator name as published. A shorter phrase is fine only after the full name has appeared once in the cluster.
- Point to a table or figure number only when that number is in the input. Otherwise do not invent "Table 1" or "Figure 2".
- Keep the chapter title and category title that the plan already uses, in sentence case.

Don't:

- Don't retitle a chapter to match an exemplar heading.
- Don't move a fact into a different chapter because an exemplar did.
- Don't fill a blank comparator with a state or national figure from memory.
- Don't describe a Caution or Suppress subgroup as the county's highest or lowest rate.
- Don't turn a Not assessed row into a data-quality warning beyond the missing-inputs sentence.
- Don't add a cause, a program recommendation, or a forecast.
- Don't open with "This section will explore" or close with "In conclusion".
- Don't stack three synonyms for the same result ("elevated, higher, and worse").

## Banned phrases

Do not use these in indicator paragraphs. They are either stronger than the
rows, or they are filler the exemplars do not need.

- alarming, crisis, skyrocketed, plummeted, shocking, devastating
- statistically significant, significant increase, significant decrease
- clearly, obviously, undoubtedly, it is important to note, it is worth noting
- leverage, robust, landscape, delve, tapestry, underscore
- residents should, the county must, we recommend, stakeholders must
- worse than the state, better than the state, improved, deteriorated (unless the row note itself uses that judgment, in which case quote the direction as above or below a stated target)
- no cases, zero deaths, zero events, when the badge is Suppress
- unreliable, when the badge is Not assessed
- about, approximately, roughly, in front of a published value
- times higher, times as likely, percent higher, when that ratio is not itself a row
- SDOH as a chapter title (the title is "Social determinants of health"; the acronym may appear once, after the full phrase, inside a paragraph)

## Worked example

The three rows below are **example data**. They are not Orange County, not
the Mid-Hudson Region, and not a Prevention Agenda objective. They show the
shape of a cluster only.

| Row | Indicator | Year | Value | Comparator | Badge | Reason |
|---|---|---|---|---|---|---|
| E1 | Percentage of adults who currently smoke | 2022 | 16.4 percent | New York State, 12.1 percent | Reportable | Cleared the checks on this example row |
| E2 | Percentage of adults who currently smoke, Hispanic | 2022 | 21.0 percent | non-Hispanic White adults in Example County, 14.2 percent | Caution | Relative standard error is 34%, above 30%. |
| E3 | Percentage of adults who currently smoke, ages 18–24 | 2022 | withheld | none | Suppress | Fewer than 10 events. |

Example paragraph:

> In 2022, 16.4 percent of adults in Example County currently smoked, higher than New York State (12.1 percent). Among Hispanic adults the percentage was 21.0, compared with 14.2 percent among non-Hispanic White adults. The Hispanic estimate is Caution: its relative standard error is 34%, above 30%, so that gap should be read with caution. The percentage for ages 18–24 is withheld (Suppress: fewer than 10 events). A suppressed value is not zero.

Example takeaway, using only the comparison already written:

> Adult smoking in Example County was higher than in New York State in 2022.

## Conflicts with owner decisions

These are places where an exemplar does something this product has already
decided not to do. The decisions stay as they are. This file does not edit
`taxonomy.yml`, `SPEC.md`, `gold.json`, the examples, `_quarto.yml`, or
`scripts/site_plan.py`.

### Chapter title for social determinants

The locked title is **Social determinants of health**, id `social-drivers`.

Orange County’s published heading is "Social Determinants of Health"
(section 8). The words match. The exemplar uses title case, and the first
paragraph also uses the acronym SDOH. Taxonomy rule 6 requires sentence case
for the title. Do not rename the chapter "SDOH" to match the filename
`07-SDOH.qmd`.

The Mid-Hudson heading is "Social and Physical Determinants of Health"
(section 7). That title adds "Physical" and, inside the chapter, holds
health care access, crime, and environmental conditions. Do not adopt that
title or that scope.

### Who paid for a birth, and preventable hospital stays

SPEC rule 2.2 is unchanged: who paid for a birth (Medicaid, self-pay,
uninsured mothers) goes to Health care access > Health insurance. Prenatal
care stays in Mothers, infants, and children. Potentially preventable
hospital stays, including a stay for one disease, go to Health care access >
Preventable hospital stays.

Orange County publishes "All Births with Medicaid or Self-Pay" under
Leading Health Issues > Maternal and Child Health > Medicaid (section
9.11.3), not under health insurance. The same book publishes potentially
preventable hospitalizations under Social Determinants of Health > Health
Care Access and Quality (section 8.2), and it leaves disease-specific
preventable asthma and pneumonia admissions inside Leading Health Issues
(sections 9.1.6 and 9.2).

The Mid-Hudson book publishes potentially preventable hospitalizations
inside Social and Physical Determinants of Health > Health Care Access and
Usage (section 7.4), not as a separate Health care access chapter.

Do not move payer-at-birth rows back into the maternal chapter, and do not
leave preventable stays inside SDOH or inside the disease chapter, to match
those pages.

### Unintentional injury comes first

This one agrees with both exemplars, and it still conflicts with where they
house the section.

Orange County, section 10.2 Injury Prevention & Safety, orders Unintentional
Injury, then Falls, then Self-harm. The Mid-Hudson environmental chapter
opens Safety with Injury, defines unintentional injury first, and then goes
to Poisonings, Motor Vehicle Accidents, Falls, and Domestic Violence
(section 13).

The locked category order inside Injury and violence starts with
Unintentional injury. Keep that order.

Two exemplar habits still conflict with SPEC and are not adopted here.
Orange County places self-harm inside Injury (section 10.2.3). SPEC rule 2.6
sends suicide and self-harm to Mental health and substance use, which is
where the Mid-Hudson book puts suicide (Behavioral Health). The Mid-Hudson
book files unintentional injury under Environmental Indicators rather than
under an Injury and violence chapter. Do not follow either of those homes.

### Student population stays in Social determinants of health

Taxonomy category `student-population` ("Student population") is part of
Social determinants of health: English learners, economically disadvantaged
students, and students with disabilities. Graduation and other outcomes stay
in Education (SPEC rule 2.7).

Orange County’s table "English Language Learners, Economically
Disadvantaged, and Students with Disabilities by Public School District" sits
in Social Determinants of Health > Education Access and Quality (section 8.1,
published as Table 8.14). There is no heading "Student population". The
Mid-Hudson book puts "Economically Disadvantaged" students under Economic
Stability (section 7.1.5) and graduation under Education (section 7.2).

Do not fold Student population into Education, and do not drop the category
because the exemplars never named it.

### Indicators the plan does not place

`chapter-gen/README.md` publishes indicators the plan does not name on a
**Not yet sorted** page. The exemplars omit indicators the authors did not
select. They have no leftover page.

Do not drop an unplaced indicator from the site to imitate that editing.
Narrative for a Not yet sorted page still follows the rules above: report
the row, and do not invent a chapter for it in the prose.

### Where plan pages live, and what must not be edited

Plan pages are written to `chapters/assessment/`. Both exemplars, and this
repo’s current stubs, use numbered files directly under `chapters/`
(`05-demographics.qmd` through `09-health-behaviors.qmd` here; the same
pattern in both books). That is the pre-plan layout. A narrative draft is
not a reason to write back into those stubs or to edit `_quarto.yml`.

`taxonomy.yml` wording is locked. `site_plan.indicator_id` hashes the
normalized indicator name (`scripts/site_plan.py`) and must not change.
Exemplar table titles are display captions. Do not rewrite an indicator name
so it matches a shorter exemplar heading. A renamed indicator would be a
different id.

If a later review changes a placement rule, the change belongs in `SPEC.md`,
the matching `gold.json`, and an example. It does not belong in this file
alone, and it does not belong in `taxonomy.yml` as a wording tweak.

### Chapter order and names

`taxonomy.yml` order, which SPEC rule 1 tells the planner to keep:

1. Community profile
2. Mortality
3. Social determinants of health
4. Health care access and quality
5. Health behaviors
6. Mothers, infants, and children
7. Chronic disease
8. Infectious disease
9. Mental health and substance use
10. Injury and violence (Unintentional injury first)
11. Environmental health
12. Health equity, only when SPEC rule 5 allows it

Orange County’s data chapters, from that book’s `_quarto.yml` and the
published headings:

1. Demographics (file `05-demographics.qmd`, published as section 6)
2. Mortality (section 7)
3. Social Determinants of Health (section 8), which also holds education, health care access, neighborhood and built environment, and social and community context
4. Leading Health Issues (section 9): chronic disease, pneumonia and influenza, diabetes, obesity, cirrhosis, kidney disease, cancer, communicable disease, hepatitis, sexually transmitted infections, maternal and child health
5. Health Behaviors (section 10): substance use, then injury, then preventative screenings

The Mid-Hudson book’s data chapters:

1. Demographics
2. Social and Physical Determinants of Health, including health care access and much of the physical environment
3. Health Behaviors Indicators (physical activity and nutrition only)
4. Health Indicators, which opens with Mortality and Premature Death and then holds chronic disease, cancer, infectious disease, and maternal and infant health
5. Behavioral Health (mental health, substance use, suicide)
6. Child Health
7. Environmental Indicators, which is mostly injury and safety, then poisonings, motor vehicles, falls, and domestic violence

Differences to leave in place:

| This product | Orange County book | Mid-Hudson book |
|---|---|---|
| Community profile | Demographics | Demographics |
| Mortality is its own chapter, before social determinants | Mortality is its own chapter, before social determinants | Mortality opens Health Indicators, after social determinants and health behaviors |
| Social determinants of health, sentence case, without health care access inside it | Social Determinants of Health, and health care access is section 8.2 of that chapter | Social and Physical Determinants of Health, and health care access is section 7.4 of that chapter |
| Health care access and quality is its own required chapter | Folded into SDOH; screenings sit in Health Behaviors section 10.3 | Folded into SDOH |
| Health behaviors is tobacco, alcohol, nutrition, activity, weight, and other behaviors | Health Behaviors is mostly substance use, injury, and screenings; obesity sits in Leading Health Issues | Health Behaviors Indicators is physical activity and nutrition; substance use is Behavioral Health |
| Mothers, infants, and children | Maternal and Child Health inside Leading Health Issues | Maternal and Infant Health inside Health Indicators; Child Health is a later chapter |
| Chronic disease and Infectious disease are separate | Both sit inside Leading Health Issues | Both sit inside Health Indicators |
| Mental health and substance use | Substance use is in Health Behaviors; self-harm is in Injury | Behavioral Health, with suicide in that chapter |
| Injury and violence, unintentional injury first | Injury Prevention & Safety inside Health Behaviors; unintentional injury is first | Injury is inside Environmental Indicators; the narrative still leads with unintentional injury |
| Environmental health (air, water, lead, heat) | Child blood lead is in SDOH > Neighborhood and Built Environment | Air, water, and lead are inside Social and Physical Determinants; the Environmental Indicators chapter is mostly safety and injury |
| Health equity only for explicit gap measures | No equity chapter; disparities are inside each section, and the text points to a Health Equity Dashboard | No equity chapter; disparities are inside each section |
| Not yet sorted, for rows the plan does not name | Unselected indicators are left out | Unselected indicators are left out |

Narrative chapters (letter, data sources, executive summary, the health
department, Hanlon, summit, community input, appendices) exist in both
books and in this template. The generator does not plan or rewrite them.
