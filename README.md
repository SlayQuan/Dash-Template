# Digital CHA Template (Quarto Website)

A reusable template for building a Community Health Assessment website for **any
US county**. The *engine* (this code) stays the same; only the *fuel* (one
county's config, data, text, images) changes.

## Spin up a new county
1. Copy this whole folder to a new repo named for the county.
2. Edit **`county-config.yml`** — name, cycle, director, the three brand colors, and the two font names. `sample_data` stays `false`. The published site does not include sample numbers.
3. Replace **`assets/logos/county-logo.svg`** (and `favicon.svg` if you want a matching tab icon). The logo sits on a dark navigation bar, so a light mark works best.
4. Load the county's indicators into Athena (`cha.indicators_public`). The publish workflow reads that view and fails if the fetch fails. It does not fall back to the Excel file.
5. To preview locally, fetch first, then render:

```bash
pip install -r requirements.txt
python scripts/fetch_from_athena.py          # or --from-csv for a local file
quarto preview
```

6. Add chapter text into each `chapters/*.qmd`.
7. Publish with the GitHub Actions workflow (see [PIPELINE.md](PIPELINE.md)), or `quarto publish gh-pages`.

### Rebranding a client

You should not have to touch the SCSS. `county-config.yml` is the theme:

| What you change | Where |
|---|---|
| County name, cycle, director, email | `county` and `department` |
| Navy, teal, and copper (or the county's three colors) | `colors.primary`, `colors.secondary`, `colors.accent` |
| Headlines and body type | `look.font_display`, `look.font_body` |
| Logo | Replace `assets/logos/county-logo.svg` |
| Sample-data banner | Leave `sample_data: false`. The site does not publish preview numbers. |

`scripts/build_theme.py` runs before every `quarto render`. It writes the light and dark tokens and refuses to emit a palette whose text or chart bars miss WCAG 2.1 AA contrast. Shipped fonts are Fraunces and Source Sans 3 (SIL Open Font License, `assets/fonts/OFL.txt`). Any other family name falls back to Georgia or Segoe UI unless you add the font files.

Charts and tables are drawn by `scripts/render_helpers.py`. A new chapter calls `table()` and `figure()` and inherits the theme, the comparison wording, and the data table under every chart. Figures are interactive Plotly charts (hover shows the value, the comparison, and the year). Bar colors come from `colors.primary` and `colors.accent`. Captions and alt text come from the data row.

## What lives where
```
_quarto.yml         Site config: navbar + sidebar. Same for every county.
county-config.yml   The only file that changes per county (+ content).
theme/              Generated tokens plus the shared CSS. Reskin from county-config.yml.
chapters/           One .qmd per chapter. Text + calls to render helpers.
data/source/        The county's filled-in Excel template goes here.
data/json/          Written by fetch_from_athena.py at build time. Not committed.
scripts/            fetch_from_athena.py, render_helpers.py, and the Excel checker.
assets/             images/, logos/, files/.
client-materials/   The Excel template + checklist you send to counties.
_templates/         Chapter text templates counties fill in.
chapter-gen/        Plans a county's data chapters from its indicator list (see below).
```

## How data flows
Athena `cha.indicators_public` → `fetch_from_athena.py` (validates, replaces
`data/json/*.json`) → `apply_plan.py` when the client has a chapter plan →
`render_helpers.py` draws tables and Plotly charts → chapters render them.
`place_payloads.py` also writes one JSON file per county and region from
`cha.chirs_statewide`. The home page searches those places. If that query
fails, the home page stays this county's published report. Each place file
keeps every year in a compact series. The dashboard shows the latest year
first, then a trend for this place and the comparison when earlier years
exist. Leading health issues in those place reports opens on a chapter
overview, then sub-chapters and subsections. The sidebar chevron beside
Leading health issues lists those topics. The published Leading health
issues chapter uses that same 210-indicator CHIRS list.
`coverage_report.py` separately counts the raw statewide CHIRS file and writes
the Data coverage page. A denied count warns and that page says so. The county
chapters still publish.
Every row gets a reliability rating. When a plan exists, the plan places each
row and `data/indicator-chapter-map.csv` is not used. With no plan, fetch
overrides the stored chapter with that lookup (keyword rules remain the
fallback for a title it does not list). A chapter with no rows says "No data
loaded for this chapter yet." A failed fetch stops the GitHub Actions job
before `quarto render`, and it deletes any chapter JSON already on disk so an
older file cannot be published.

`convert.py` still checks an Excel file for local validation. The publish workflow
does not run it.

## Planning chapters from a county's indicators
`chapter-gen/` holds the rules, chapter menu, examples, and tests that let
Claude suggest a county's data chapters, their categories, and where each
indicator goes. No model training is involved. Start with
**[chapter-gen/README.md](chapter-gen/README.md)**.

## Optional: "Ask the data" chat
The site can carry a chat box that answers questions from the published numbers.
Set-up is in **[PIPELINE.md](PIPELINE.md)**. The chat include stays commented out
until that Lambda exists.

This copy is the Orange County, NY site (`pipeline.client_id` `orange-county-ny`,
bucket `dq-cha-data-2026`, workgroup `cha-orange-county-ny`). For this account
`pipeline.aws_region` is `us-east-1`.
The GitHub Actions variables have to be set on the repo (a commit cannot set them):

- `AWS_ROLE_ARN` = `arn:aws:iam::013845942397:role/cha-github-build-orange-county-ny`
- `AWS_REGION` = `us-east-1` (the workflows use this when the variable is unset)

Another NYS county is a config change plus the SQL in
`pipeline/sql/05_indicators_from_reference.sql`. Steps are in
**[PIPELINE.md](PIPELINE.md)** under "Add a new county". County names in the
site come from `county-config.yml` or from the data rows, not from the chapter
files. The chat include stays commented out until that county's chat Lambda exists.

## Notes
- `convert.py` **refuses to write bad data** (missing fields, duplicate
  figure numbers, wrong types) so broken tables never reach the site.
- Captions and alt text come from the indicator row (`caption`, `alt_text`).
- Keep alt text in the data template — gov sites must meet Section 508.
