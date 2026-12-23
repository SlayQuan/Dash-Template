# Chapter generator

Give it a county's list of health indicators. It suggests the CHA's data
chapters, their sub-sections (categories), and which indicator goes where.
A person reviews the plan before it becomes the site's chapter pages
(see [From plan to website](#from-plan-to-website)).

## Do I need to "train" a model?

No. Training (fine-tuning) means paying to change a model's weights with
thousands of labeled examples. You don't need that here, and you don't have
thousands of labeled CHAs yet. What works today, and what this folder is:

| Piece | File | What it does |
|---|---|---|
| Instructions | [`SPEC.md`](SPEC.md) | The rules, in plain English, that the model reads every time. |
| Chapter menu | [`taxonomy.yml`](taxonomy.yml) | The allowed chapters and categories, based on Healthy People 2030, MAPP 2.0, NYS CHIRS topics, and the Orange County and Mid-Hudson CHAs. Each chapter is marked required, expected, or optional, based on what PHAB and NYS say a CHA must contain. Also the house rules (how deaths are handled, naming). |
| Worked examples | [`examples/`](examples/) | Two counties with the right answer filled in. The model copies their style. This is "teaching by example" and it replaces training. |
| Output shape | [`schema/`](schema/) | The exact JSON the model must return, so code can use it. The API is told to follow it. |
| Answer key + tests | [`eval/cases/`](eval/cases/) | Counties the model has **not** seen, with hand-checked answers. Run them after every change to see if the change helped or hurt. |
| Script | [`../scripts/chapter_gen.py`](../scripts/chapter_gen.py) | Builds the prompt, calls Claude, checks the result against the rules, and scores it. |

When the output is wrong, you fix it by editing `SPEC.md`, `taxonomy.yml`,
or adding an example, then re-running the tests. That loop is the "training".
Fine-tuning is only worth a look much later, if you have hundreds of reviewed
plans and the loop above stops improving.

## Try it

From the repo root, in Cursor's terminal:

```bash
pip install -r requirements.txt     # pyyaml is all the checks need

# 1. No AI, no cost: keyword rules only. Good for a first look.
python scripts/chapter_gen.py baseline --input chapter-gen/examples/ex01-nys-county/input.json

# 2. See the exact prompt. Paste it into Claude (or any chat model) by hand.
python scripts/chapter_gen.py prompt --input chapter-gen/eval/cases/edge-cases/input.json > prompt.txt

# 3. Ask Claude through the API (needs `pip install anthropic` and a sign-in:
#    `ant auth login`, or set ANTHROPIC_API_KEY).
python scripts/chapter_gen.py generate --input chapter-gen/eval/cases/edge-cases/input.json --out plan.json

#    Same thing through your AWS account (Amazon Bedrock), where the CHA data lives.
#    Needs `pip install "anthropic[bedrock]"` and an AWS sign-in:
python scripts/chapter_gen.py generate --provider bedrock --input ... --out plan.json

# 4. Check any plan against the house rules (also works on a plan you pasted back from a chat).
python scripts/chapter_gen.py check --input chapter-gen/eval/cases/edge-cases/input.json --plan plan.json

# 5. Run the whole test set and get a scorecard.
python scripts/chapter_gen.py eval                 # keyword baseline
python scripts/chapter_gen.py eval --engine llm    # Claude (costs a little per run)
pytest tests/test_chapter_gen.py tests/test_site_plan.py   # the tools' own tests
```

`generate` uses Claude Opus 5.5 by default (`--model` to change it). On the
direct API it turns on Anthropic's server-side fallback, so if the model ever
declines a request another model finishes it in the same call. Bedrock has no
server-side fallback; the script stops with a message instead.

## What the plan looks like

```json
{
  "chapters": [
    {"chapter_id": "chronic-disease", "title": "Chronic disease", "order": 7, "data_gap": false,
     "categories": [{"category_id": "cancer", "title": "Cancer"}, ...]}
  ],
  "assignments": [
    {"indicator_id": "a005", "chapter_id": "chronic-disease", "category_id": "cancer",
     "also_relevant_to": ["mortality"], "confidence": "high",
     "reason": "death measure stays with cancer (mortality_mode with_condition)"}
  ],
  "unassigned": [{"indicator_id": "a046", "reason": "row count, not a health measure"}],
  "notes": ["Data gap: no indicators for required chapter 'Health care access and quality'."]
}
```

`assignments` is the source of truth. `also_relevant_to` lists other chapters
that should link to the indicator (prostate cancer deaths live in Chronic
disease > Cancer, and the Mortality chapter links to them).

## Input format

One JSON file per county, matching [`schema/indicator_list.schema.json`](schema/indicator_list.schema.json).
`source`, `topic`, and `subgroup` match the planned Athena layout
(source > topic > subgroup, for example `NYS CHIRS > Cancer Indicators > Prostate`).
For a real county, make it from the rows the site publishes with
`input-from-rows` (see the next section). The public rows have no `topic` or
`subgroup`, so those stay blank, and each id is made from the indicator's name.

A county can override house rules, for example to put every death in one Mortality chapter:

```json
"settings": {"mortality_mode": "separate"}
```

## From plan to website

A county's plan decides its site's assessment chapters. Until a county has a
plan, its site keeps the five fixed chapters (05 to 09) the data comes with.

**1. Get the rows.** Every run of the publish workflow saves the rows it
published as a download called `athena-rows` (kept 30 days). In GitHub:
Actions > Publish site > the latest run > Artifacts. Or in the terminal:

```bash
gh run download --name athena-rows --dir data/athena    # newest run
```

**2. Make the input and the plan.** `<client_id>` is `pipeline.client_id` in
`county-config.yml`, for example `orange-county-ny`.

```bash
python scripts/chapter_gen.py input-from-rows --rows data/athena/indicators_public.csv
python scripts/chapter_gen.py generate --input chapter-gen/plans/<client_id>.input.json \
    --out chapter-gen/plans/<client_id>.plan.json
```

**3. Review the plan.** Fix anything you'd place differently in the plan
file, then `check` it again.

**4. Make the pages.**

```bash
python scripts/chapter_gen.py pages --plan chapter-gen/plans/<client_id>.plan.json
quarto preview      # after fetching data, or with apply_plan.py on sample rows
```

`pages` writes one page per plan chapter in `chapters/assessment/`, a chapter
list the home page reads (`chapters/assessment/_chapters.json`), and the
"The Assessment" menu and sidebar in `_quarto.yml`. It removes the fixed
05 to 09 pages. Commit the plan, its input, and everything `pages` wrote in
one pull request. Its checks fail if the pages don't match the plan.

You can rewrite the paragraph at the top of any chapter page. `pages` keeps
it when it runs again, and updates only the title, description, and menus.

**Every build after that.** The publish workflow runs
`scripts/apply_plan.py` after fetching the rows. It puts each row in its plan
chapter, under a heading for its section, in the plan's order, and numbers
the tables and figures again. Rows the plan left out on purpose (its
`unassigned` list) are dropped.

### Updating a plan

When new indicators arrive (a new data source, or a renamed indicator), the
plan doesn't know them. The build still publishes them, on a page called
"Not yet sorted" that the home page links to, and the build log and run
summary list them as warnings. To give them a chapter:

1. Download the newest `athena-rows` and run `input-from-rows` again. The
   ids of indicators already in the plan don't change.
2. Either run `generate` again and review the whole plan, or add the new ids
   to `assignments` in the plan by hand.
3. Run `pages` again and commit. If nothing is left unsorted, the "Not yet
   sorted" card disappears from the home page.

## Making it better

1. Run `eval --engine llm`. Read the `miss` lines.
2. If the model broke a rule, make the rule clearer in `SPEC.md`.
3. If a chapter or category is missing or badly named, edit `taxonomy.yml`.
4. If a whole kind of county goes wrong, add a worked example to `examples/`
   (an `input.json` and an `expected_plan.json` that passes `check`).
5. When you finish a real county's review, save its input and your final
   answers as a new folder in `eval/cases/`. Keep examples and test cases
   separate: a county used as an example can't also test the model.

See [`REQUIREMENTS.md`](REQUIREMENTS.md) for the decisions behind these rules
and the questions still open.

## Chapter narrative (one-chapter proof of concept)

After a chapter's indicators are on the site, [`NARRATIVE-RULES.md`](NARRATIVE-RULES.md)
tells a writer how to turn those rows into textbook paragraphs.
[`../scripts/narrative_gen.py`](../scripts/narrative_gen.py) builds that prompt,
optionally asks Claude, and checks the result offline. The first test is one
county and the smallest chapter: Orange County, Demographics (6 indicators).

This path is for the owner. It is not a public "pick a county and generate"
button.

### One-chapter test in Cursor

From the repo root. `--from-live` reads the published place JSON, so this
needs no Athena sign-in.

```bash
# 1. Zero cost: print the prompt. Paste it into Claude by hand if you want.
python scripts/narrative_gen.py prompt --place orange-county-ny --chapter demographics --from-live

# 2. Ask Claude Sonnet (needs `pip install anthropic` and ANTHROPIC_API_KEY).
#    Writes data/narratives/orange-county-ny/demographics.json and runs check.
python scripts/narrative_gen.py generate --place orange-county-ny --chapter demographics --from-live

#    Same call through AWS Bedrock:
python scripts/narrative_gen.py generate --provider bedrock --place orange-county-ny --chapter demographics --from-live

# 3. Recheck a file you already have.
python scripts/narrative_gen.py check --place orange-county-ny --chapter demographics --from-live
```

`--place orange-county` also works. `--payload FILE` skips the download and
reads a local place JSON. `--model` changes the Claude model (default
`claude-sonnet-4-5`). `--out` changes the write path.

`check` enforces the MUST rules: third-person voice, the banned-phrase list,
Suppress / Caution / Not assessed wording, a one-sentence takeaway with no
recommendation, and a paragraph for every indicator in the chapter.

When `data/narratives/<place>/<chapter>.json` exists, the chapter page shows
the opening at the top, each indicator paragraph above its chart, and the
takeaway at the bottom. With no narrative file, the page is unchanged.

Output shape: [`schema/chapter_narrative.schema.json`](schema/chapter_narrative.schema.json).
