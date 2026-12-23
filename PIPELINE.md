# Data pipeline (Athena) and "Ask the data" chat

A client's numbers live in Athena. CSV drops and Census data flow in automatically, and the site can carry a chat box that answers questions from the published numbers.

**Published numbers come only from Athena.** `scripts/fetch_from_athena.py` runs on every build. If it fails, the job fails. It does not fall back to `scripts/convert.py` or to any JSON committed in the repo.

## This repository: Orange County, NY

Orange County is the first client. `county-config.yml` is already set:

| Setting | Value |
|---|---|
| County | Orange County, New York (`county.name` / `county.state`) |
| Title | Orange County, NY Community Health Assessment 2025–2030 |
| Department | Orange County Department of Health (`OCDOH`) |
| `pipeline.client_id` | `orange-county-ny` |
| `pipeline.bucket` | `dq-cha-data-2026` |
| `pipeline.athena_workgroup` | `cha-orange-county-ny` |
| `pipeline.aws_region` | `us-east-1` |
| AWS account | `013845942397` |

Athena (already created, do not recreate for this client):

- Workgroup `cha-orange-county-ny`, query results `s3://dq-cha-data-2026/athena-results/orange-county-ny/`
- Database `cha`, table `cha.indicators`, view `cha.indicators_public`
- Source table `cha_raw.reference` (all 62 NYS counties, plus state rows)
- GitHub OIDC role `arn:aws:iam::013845942397:role/cha-github-build-orange-county-ny`, trusted for this repo's `environment:github-pages` and `refs/heads/main`

Published rows for `orange-county-ny` as last loaded (each indicator is both a `table` and a `figure`, numbered from 1):

| Chapter | Indicators |
|---|---|
| `06-mortality` | 85 |
| `07-sdoh` | 32 |
| `08-leading-health-issues` | 164 |
| `09-health-behaviors` | 25 |

**These counts are from the old death rule.** `05_indicators_from_reference.sql` now keeps only overall death measures (all-cause, life expectancy, premature death, YPLL, leading causes) in `06-mortality`. Cause-specific death rates go with their topic, mostly to `08-leading-health-issues`. The site keeps the old numbers until the SQL is run again: delete `s3://dq-cha-data-2026/curated/indicators/client=orange-county-ny/dataset=reference/`, run the file in workgroup `cha-orange-county-ny`, then run the publish workflow. Expect `06-mortality` to shrink a lot, possibly to zero rows, and `08-leading-health-issues` to grow. Run the preview query in the file first to see the new counts.

Those counts are the rows already loaded in Athena. `pipeline/sql/05_indicators_from_reference.sql` rebuilds from whatever is in `cha_raw.reference`, so a later CHIRS vintage can land on different counts. A chapter with no rows shows "No data loaded for this chapter yet." The site does not keep a copy of the indicator values in the repo.

When the client has a chapter plan, `apply_plan.py` places every row and `data/indicator-chapter-map.csv` is not applied. A row the plan does not name goes to the "Not yet sorted" page. The lookup is used only when there is no plan: fetch then overrides the stored chapter, and the keyword rules remain the fallback for a title the lookup does not list. Rows flagged `needs_review` in that file were keyword-matched or guessed.

`cha.indicators_public` can pass `numerator` through (see `pipeline/sql/02_create_indicators_public_view.sql`). Each publish tries to run that file before the fetch, because it is `CREATE OR REPLACE VIEW`. If the role cannot replace the view, the job warns and still publishes with the view already in Athena. Other files in `pipeline/sql/` are not idempotent, so the build skips them. The site uses a numerator, standard error, or 95% confidence interval on the view to rate each county estimate. Thresholds live in `county-config.yml` under `reliability`. A row with none of those inputs is rated Not assessed. Sign-in uses the `AWS_REGION` repository variable when it is set, and `us-east-1` otherwise. The SQL script then reads that exported region, then `pipeline.aws_region` in `county-config.yml`.

The chat widget is not included. `includes/chat.html` stays in the repo. Uncomment `include-after-body` in `_quarto.yml` after the Bedrock chat Lambda is deployed (Phase 3).

**Repository variables** (Settings → Secrets and variables → Actions → Variables) must be set or the Athena build never runs:

| Variable | Value |
|---|---|
| `AWS_ROLE_ARN` | `arn:aws:iam::013845942397:role/cha-github-build-orange-county-ny` |
| `AWS_REGION` | `us-east-1` (same as `pipeline.aws_region`; workflows use this if the variable is unset) |

Pages source must be GitHub Actions (Phase 2.4). The workflow always fetches from Athena. `DATA_SOURCE` is no longer a switch.

## Add a new county

The site stays county-agnostic. Titles, the department header, and the author come from `county-config.yml`. Captions and alt text come from the data rows. Chapter pages must not hard-code a county name. To point this repo at another NYS county:

1. **Config.** In `county-config.yml` set `title`, `author`, `county.name`, `county.state`, `department.name`, and `department.short`. Set `county.fips` (and `state_fips` / `county_fips` if you set them) and `county.comparison_label`. Set `pipeline.client_id` to a slug of lowercase letters, numbers, and dashes (for example `erie-county-ny`). Set `pipeline.athena_workgroup` to `cha-<client_id>`. Leave `pipeline.bucket` as `dq-cha-data-2026` and `pipeline.aws_region` as `us-east-1` while the data stays in this account.

2. **Athena workgroup.** In the region from `pipeline.aws_region`, create workgroup `cha-<client_id>`. Query result location `s3://dq-cha-data-2026/athena-results/<client_id>/`, with **Override client-side settings** on. Orange County's workgroup already exists; do not create it again.

3. **IAM role.** `pipeline/iam/build-role-policy.json` allows one workgroup and one `client=<client_id>` prefix. Create `cha-github-build-<client_id>` with that policy and `pipeline/iam/github-oidc-trust-policy.json`. For a site that stays in this repo, the trust subjects are:
   - `repo:SlayQuan/Dash-Template:environment:github-pages`
   - `repo:SlayQuan/Dash-Template:ref:refs/heads/main`
   The OIDC provider is already in account `013845942397` (Orange County's role uses it). Reusing `cha-github-build-orange-county-ny` only works for `orange-county-ny` and workgroup `cha-orange-county-ny`. One role can serve a different county only if those two places in the policy are edited, and then it no longer covers Orange County. A second county published from this repo needs its own role. The trust can be copied as-is.

4. **Load the indicators.** Open `pipeline/sql/05_indicators_from_reference.sql`. Set `county_name` to the `geographic_area` value in `cha_raw.reference` (Orange County is `Orange County`, not `Orange`) and `client_id` to the slug from step 1. Run it in the new workgroup, database `cha`. It writes `dataset=reference` into `cha.indicators` (latest non-null year, New York State comparison for that same year, chapter mapping and table/figure numbers as in the file). The view `cha.indicators_public` is once per account and already exists. Before running it again for the same client, delete `s3://dq-cha-data-2026/curated/indicators/client=<client_id>/dataset=reference/` so old indicator numbers do not linger.

5. **Repository variables.** Set `AWS_ROLE_ARN` = `arn:aws:iam::013845942397:role/cha-github-build-<client_id>` and `AWS_REGION` to the same value as `pipeline.aws_region`. The build always reads Athena.

6. **Build.** Push to `main`, or Actions → Publish site → Run workflow. Chapters 07–09 can have rows while their `.qmd` files are still stubs; the render does not fail on unused JSON. Leave the chat include commented out until that county's chat Lambda exists.

## How the numbers flow

```
Excel template ──load_to_athena.py──┐
CSV drop in S3 ──csv_loader Lambda──┼──> cha.indicators ──> cha.indicators_public (view) ──┬──> fetch_from_athena.py ──> data/json/ ──> site
Public sources ─Load public sources─┘     (one table, every client)   (owner datasets,     └──> chat Lambda ──> chat box
                                                                        small counts hidden)
```

## Public sources (CDC PLACES, County Health Rankings, ACS)

`python -m pipeline.loaders.run` reads the county from `county-config.yml` (`county.fips`, `county.comparison_label`) and the region from `pipeline.aws_region` (or `AWS_REGION` when that variable is set). For this account that value is `us-east-1`.

- **CDC PLACES** county model-based estimates, age-adjusted when that type is published, with the 95% interval from PLACES. A state comparison is the BRFSS direct estimate for the same year when the question lines up. PLACES does not publish a numerator, so the badge uses the interval.
- **County Health Rankings** uses the latest national analytic CSV linked from the rankings documentation page (not the trends file and not the supplemental file). Proportions become percents. Provider ratios become a rate per 100,000. A numerator and an interval are kept when the file has them.
- **ACS 5-year** is the newest vintage whose metadata exists. Census margins of error are 90% margins. Stored standard error is that margin divided by 1.645, and the stored interval is the 95% interval. Data queries need a key. `CENSUS_API_KEY` is optional. If it is missing, the loader skips ACS with a warning and the workflow still succeeds. The loader does not print the key.

Each indicator is a table row and a figure row. Numbers start at 11000 (PLACES), 21000 (County Health Rankings), and 31000 (ACS) so they do not replace the reference load's numbers. New titles are appended to `data/indicator-chapter-map.csv` with `needs_review` set to yes. The workflow does not edit that file.

Partitions, under `s3://<bucket>/curated/indicators/client=<client_id>/`:

| Dataset | Source |
|---|---|
| `cdc-places` | CDC PLACES |
| `county-health-rankings` | County Health Rankings & Roadmaps |
| `acs` | American Community Survey 5-year |

The workflow **Load public sources** (`.github/workflows/load-public-sources.yml`) runs only when someone starts it (`workflow_dispatch`). The monthly schedule is off. It uses environment `github-pages`, assumes `vars.AWS_ROLE_ARN`, and sets the region from `vars.AWS_REGION`. When that variable is unset, the workflow uses `us-east-1`. After the Parquet upload it applies `pipeline/sql/06_add_reliability_columns.sql` (only columns that are missing), `pipeline/sql/02_create_indicators_public_view.sql`, and `pipeline/sql/07_register_public_source_partitions.sql`. Nobody has to paste those statements into the Athena console.

The build role's read policy does not allow those writes. Add `pipeline/iam/public-loader-policy.json` as a second inline policy on `cha-github-build-<client_id>` if the first run is denied. It writes only the three dataset prefixes, updates `cha.indicators` (add columns and partitions), and creates or replaces `cha.indicators_public`. It does not delete `cha.indicators`. Fill `<AWS_REGION>` from `pipeline.aws_region`, and the other placeholders the same way as `pipeline/iam/build-role-policy.json`.

**Purge public sources** (`.github/workflows/purge-public-sources.yml`) is manual, and dry run is the default. It prints `SELECT client, dataset, COUNT(*) FROM cha.indicators GROUP BY 1,2` and lists objects under the three public prefixes for `client=orange-county-ny`. Uncheck dry run to delete those objects, drop only those partitions, and re-apply `pipeline/sql/02_create_indicators_public_view.sql`. The script never deletes `template`, `reference`, or `reference_sql`, and it does not drop `cha.indicators`. It deletes only when at least one of those three has rows for this client. A keep dataset the count query does not return is logged as absent and counts as 0. After the delete, each of those three counts has to match the earlier count. `public-loader-policy.json` already allows `s3:DeleteObject` on those prefixes. It does not allow `glue:DeletePartition`; a denied drop warns and the job continues.

`pipeline/lambdas/acs_loader` still writes `dataset=acs`, two variables, and no margin of error. If that schedule is still enabled it replaces the full ACS file. Disable it once this workflow is in use. The Lambda code stays in the repo.

A local check writes Parquet under `data/athena/public/` and does not call AWS:

```bash
python -m pipeline.loaders.run --dry-run
python -m pipeline.loaders.run --dry-run --update-map
```

- Every row carries the template's columns plus `client` (from `pipeline.client_id`) and `dataset` (template, acs, or the CSV's name).
- `cha.indicators_public` allow-lists `dataset IN ('template','reference','reference_sql')` before it keeps the newest row for each **client + chapter + type + number**. `reference_sql` is the CHIRS load already in Athena for Orange County. `05_indicators_from_reference.sql` writes `reference`, and `load_to_athena.py` writes `template`. Public-source partitions (`cdc-places`, `county-health-rankings`, `acs`) and CSV drops stay in `cha.indicators` and do not appear on the site.
- `fetch_from_athena.py` writes the same `data/json/<chapter>.json` files that `convert.py` writes, with the same checks. It does not add a dataset filter of its own. If the view returns no rows, it reads `cha.indicators` for whatever `dataset IN (...)` list is in `pipeline/sql/02_create_indicators_public_view.sql`.
- `pipeline/sql/08_create_chirs_statewide_view.sql` is `CREATE OR REPLACE VIEW cha.chirs_statewide` over `cha_raw.chirs_curated_data_2026`. That raw table was created by hand. The build does not drop it. `scripts/place_payloads.py` reads every year for each county and region, attaches New York State excluding NYC for that same year, and writes `assets/places/index.json` plus one compact `assets/places/<slug>.json`. Those files are not committed. Each indicator keeps a compact year series, so one place file stays small enough to load on its own. The site root is a place search. Choosing a place loads that file and shows the five assessment chapters. Each chart starts on the latest year, with the comparison, reliability badge, and year table. When an indicator has more than one year, Trend over time draws this place and the comparison. Leading health issues opens on a chapter overview, then sub-chapters (Cancer, Cardiovascular disease, and the other topics in the chapter map) so that page is not one list of every indicator. The sidebar chevron beside Leading health issues jumps to a topic. After the place files are written, the same Orange County CHIRS list fills any Leading health issues titles the county extract omitted, so the published `chapters/08-leading-health-issues.html` page matches the 210 indicators on the place dashboard and uses the same overview and topic list. Reversed combined names such as Essex/Hamilton and Hamilton/Essex are one place. The script also compares Orange County with `cha.indicators_public` where `dataset` is `reference_sql` and prints the match rate. A mismatch is a warning, not a failed build. If the CHIRS query fails, the place files are left out and the home page stays this county's published report. The fetch still uses the statewide view only when `cha.indicators_public` is empty, so the county pages are not blank. The build fails only when neither source has rows, and the failure lists the datasets found on `cha.indicators`. The build role needs the read and view permissions in `pipeline/iam/chirs-statewide-read-policy.json`. Until those are on the role, apply warns and the county pages still publish. No new IAM policy is required.
- `scripts/coverage_report.py` runs on every publish after the fetch. It counts `cha_raw.chirs_curated_data_2026` with two aggregate queries (no raw-row download) and writes `assets/coverage.json`, which the Data coverage page renders. The same read policy is enough. It does not add a new policy and it does not build a chapter per county. If the query is denied, the log warns, the page says the counts could not be read, and the county pages still publish.
- If the county has a chapter plan (`chapter-gen/plans/<client_id>.plan.json`), fetch leaves the stored chapters alone and `apply_plan.py` moves each row into the plan's chapter and section. A row the plan does not name goes to "Not yet sorted". Without a plan, fetch applies `data/indicator-chapter-map.csv` and `apply_plan.py` changes nothing. See "Chapters from a plan" in Phase 2.

## Decisions still open

Each is marked `PLACEHOLDER` (or `YOUR-...`) wherever it shows up.

1. **Whose AWS account holds each client's data: yours or the client's?** Both work with these files.
   - **A separate AWS account per client** (theirs, or one you create for them under AWS Organizations) keeps each client's data and bill apart. Handing over a client means handing over an account. I'd suggest this for real client data.
   - **One account (yours) for every client** is simpler to run. Each site and chat can only read its own client's rows (the IAM files are scoped to one client), but you hold every client's data and pay every bill.
   Either way, check each client's data use agreement before loading anything that isn't already public.
2. **This repo is public.** Anyone can read and copy the template right now. If it's the product you sell, you may want it private. GitHub Pages from a private repo needs a paid GitHub plan, or each client site can live in its own repo.
3. **Suppression threshold.** `cha.indicators_public` hides a value when its `numerator` is under **10**. That's a placeholder, not a decision. Set it from the data use agreement in `pipeline/sql/02_create_indicators_public_view.sql` (every `numerator < 10` test, including the standard error and the interval, and the "fewer than 10" note). Rows with no numerator are never hidden. One threshold applies to every client in an AWS account.
4. **AI use of the data.** Confirm each client allows their published numbers to be sent to an AI model. Claude runs inside AWS (Amazon Bedrock), and the chat only ever reads `cha.indicators_public` for that one client.
5. **Chat question logs.** The chat writes each question to CloudWatch Logs (`LOG_QUESTIONS=true`). Decide how long to keep them (step 3.4 sets 30 days) or turn them off.
6. **Region.** Data resources for account `013845942397` are in `us-east-1`. `pipeline.aws_region` is `us-east-1`. Workflows read `vars.AWS_REGION` and fall back to `us-east-1` when that variable is unset. The chat Lambda uses the region it is deployed in (`AWS_REGION` on the function). Bedrock model access is separate from the data region.

## What's where

```
county-config.yml                 pipeline: block, the per-client settings (client_id, bucket, ...)
scripts/pipeline_config.py        reads that block
scripts/load_to_athena.py         Excel template -> Athena
scripts/fetch_from_athena.py      Athena -> data/json/ (replaces convert.py in the build)
scripts/coverage_report.py        raw CHIRS aggregates -> assets/coverage.json and the Data coverage page
scripts/apply_plan.py             data/json/ -> the county's plan chapters (no plan: no change)
scripts/site_plan.py              plan -> chapter pages and menus; used by chapter_gen.py and apply_plan.py
chapter-gen/plans/                each county's approved chapter plan and the input it was made from
chapters/assessment/              chapter pages made from the plan (by `chapter_gen.py pages`)
scripts/convert.py                unchanged behaviour; its checks are now shared with the two above
scripts/render_helpers.py         now shows "Suppressed" for a hidden value instead of failing
includes/chat.html                the chat box (left in the repo; include it from _quarto.yml after Phase 3)
.github/workflows/publish.yml     builds and publishes the site, from Excel or Athena
requirements.txt
pipeline/sql/                     table check, the public view, spot check, raw-CSV example,
                                  reference file → cha.indicators (any NYS county)
pipeline/iam/                     policies: GitHub build role, loader Lambdas, chat Lambda
pipeline/loaders/                 CDC PLACES, County Health Rankings, and ACS
.github/workflows/load-public-sources.yml
                                  writes those partitions and applies the Athena DDL
scripts/purge_public_sources.py   deletes the three public partitions for orange-county-ny
                                  (dry run unless --execute)
.github/workflows/purge-public-sources.yml
                                  manual workflow for that script; dry run unless unchecked
pipeline/lambdas/csv_loader/      CSV drops in S3
pipeline/lambdas/acs_loader/      older two-variable Census load; do not leave it scheduled
                                  once Load public sources writes dataset=acs
pipeline/lambdas/chat/            the chat assistant
pipeline/csv-template/            example CSV and mapping file
```

## Placeholders

In this repo the Orange County values above already replace `example-client`, the bucket name, and the build role. The table is the legend for the next county and for the IAM files, which stay templates.

| Placeholder | Where | Replace with |
|---|---|---|
| `example-client` | `county-config.yml` → `pipeline.client_id` | A short id for the client: lowercase letters, numbers, dashes |
| `YOUR-BUCKET-NAME` / `<BUCKET>` | `county-config.yml`, `pipeline/iam/*.json`, Lambda settings | Your bucket name (S3 names are global, so pick a unique one) |
| `<AWS_ACCOUNT_ID>` | `pipeline/iam/*.json` | The 12-digit account ID |
| `<AWS_REGION>` | `pipeline/iam/*.json` | The value of `pipeline.aws_region` |
| `<CLIENT_ID>` | `pipeline/iam/*.json`, `pipeline/sql/*.sql` | Same as `pipeline.client_id` |
| `<ATHENA_WORKGROUP>` | `pipeline/iam/*.json` | `cha-<client_id>` |
| `<GITHUB_ORG>/<REPO>` | `pipeline/iam/github-oidc-trust-policy.json` | The client site's repo, e.g. `SlayQuan/example-county-cha` |
| `10` | `pipeline/sql/02_...sql` | Your suppression threshold |
| `https://YOUR-FUNCTION-URL...` | `includes/chat.html`, `county-config.yml` | The chat Lambda's Function URL (step 3.6) |
| `https://YOUR-ORG.github.io` | `county-config.yml`, step 3.6 | The site's address |

---

## Phase 0: Make the AWS account safe to use (once per account, about 30 minutes)

If you're signed in as the account's root user (the email you signed up with), do this first. Root can do anything, including close the account.

**0.1 Turn on MFA for the root user.** Top-right menu > Security credentials > Assign MFA device.
*Done looks like:* the page lists one MFA device.

**0.2 Set a budget alert.** Search "Budgets" > Create budget > Use a template > Monthly cost budget. Pick an amount (for example $25) and your email.
*Done looks like:* Budgets shows it, and a confirmation email arrived.

**0.3 Create a day-to-day admin sign-in.** Search "IAM Identity Center" > Enable. Then:
- Users > Add user (your name and email). Accept the invite and set up MFA.
- Permission sets > Create > Predefined > AdministratorAccess.
- AWS accounts > tick the account > Assign users > your user > AdministratorAccess.
- Bookmark the **AWS access portal URL** from the dashboard. Sign in there from now on, not as root.
*Done looks like:* the portal shows the account with an AdministratorAccess link.

**0.4 Pick the region** in the console's top bar: **US East (N. Virginia) us-east-1**. Account `013845942397` is in that region. Keep it for every data step.

**0.5 AWS CLI on your computer** (Phase 1 runs a script locally):
```bash
# install: https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html
aws configure sso          # paste the portal URL, the region in pipeline.aws_region, AdministratorAccess, profile name cha
aws sts get-caller-identity --profile cha
```
*Done looks like:* the last command prints the account ID.

---

## Phase 1: Get a client's numbers into Athena

Steps marked **(once per account)** are skipped for the second client in the same account.

**1.1 Create the bucket (once per account).** S3 > Create bucket > your name, region `us-east-1`. Keep **Block all public access** on and default encryption on. Create folders `raw/`, `curated/`, `athena-results/`.

**1.2 Create the databases (once per account).** Search "Glue" > Data Catalog > Databases > Add database: `cha`. Add a second one: `cha_raw` (for big CSVs that aren't one row per table or figure).

**1.3 Create the client's Athena workgroup.** Athena > Workgroups > Create:
- Name `cha-<client_id>`.
- Query result location `s3://<BUCKET>/athena-results/<client_id>/`, tick **Override client-side settings**.
- Data usage controls: a per-query limit, for example 1 GB.
*Done looks like:* the query editor lets you pick the workgroup (top right).

**1.4 Set the client's settings.** In the client's copy of this repo, fill in the `pipeline:` block at the bottom of `county-config.yml`.

**1.5 Dry run.** Put the client's filled-in template in `data/source/cha-data-template.xlsx` (the `.gitignore` keeps it out of git), then:
```bash
pip install -r requirements.txt awswrangler
python scripts/load_to_athena.py --dry-run
```
*Done looks like:* `Checked N rows across M chapters for client=<client_id>.` and `data/athena/preview.csv` matches the template. The same checks as `convert.py` run first, so any template problem shows up here.

Optional: add a `numerator` column to the template (the count behind a rate) for any row the small-count rule should apply to.

**1.6 Load it.**
```bash
aws sso login --profile cha
AWS_PROFILE=cha python scripts/load_to_athena.py
```
*Done looks like:* `Loaded into cha.indicators (client=<client_id>, dataset=template).` Run it again after any template change. It replaces that client's template rows, so nothing doubles.

**1.7 Check it and create the public view.** In the Athena query editor (the client's workgroup, database `cha`), run `pipeline/sql/01`, then `02` (set the threshold first; the view is **once per account**), then `03`.
*Done looks like:* `01` lists the chapters with their table and figure counts, and `03` matches the template.

**1.8 The loader role (once per account).** IAM > Roles > Create role > AWS service > Lambda > attach `AWSLambdaBasicExecutionRole` > name `cha-loader-role`. Then Add permissions > Create inline policy > JSON > `pipeline/iam/loader-lambda-policy.json`.

**1.9 The CSV drop loader (once per account; it serves every client).**
- Lambda > Create function > `cha-csv-loader`, Python 3.12, role `cha-loader-role`. Paste `pipeline/lambdas/csv_loader/lambda_function.py`, Deploy. Layers > Add a layer > AWS layers > **AWSSDKPandas-Python312**.
- Configuration > General: memory **2048 MB**, timeout **15 minutes**. Environment variable `BUCKET`.
- Add trigger > S3 > your bucket > All object create events > prefix `raw/` > suffix `.csv`.

A CSV goes in `raw/<client_id>/<name>.csv`. What happens depends on its columns:
- **Same columns as the template's indicators tab:** its rows go into `cha.indicators` as `dataset=<name>`, and the site picks them up on the next build.
- **Anything else** (for example a file of individual records): it becomes its own table, `cha_raw.<name>`. Turn it into indicator rows with one SQL query; `pipeline/sql/04_raw_csv_to_indicators_example.sql` shows the pattern, with a `numerator` so small counts get hidden.

Column names that differ from the template can be renamed with a mapping file uploaded first, next to the CSV (`<name>.mapping.json`; see `pipeline/csv-template/mapping_example.json`).

Check a file on your computer before uploading. Nothing goes to AWS:
```bash
python pipeline/lambdas/csv_loader/lambda_function.py --local my_file.csv --columns   # what's in it
python pipeline/lambdas/csv_loader/lambda_function.py --local my_file.csv             # which kind, plus a preview
```
*Done looks like:* after an upload, the function's CloudWatch log ends with `"loaded"` and the table it went to.

**1.10 Public sources (CDC PLACES, County Health Rankings, ACS).** Use Actions → Load public sources → Run workflow. It writes the three partitions and applies the DDL. See "Public sources" above. The older `cha-acs-loader` Lambda loads two Census variables into `dataset=acs` and would replace that file. Leave its schedule disabled once the workflow is in use.

---

## Phase 2: Build the client's site from Athena

**2.1 Let GitHub sign in to AWS (once per account).** IAM > Identity providers > Add provider > OpenID Connect: URL `https://token.actions.githubusercontent.com`, audience `sts.amazonaws.com`.

**2.2 Create the client's build role.** IAM > Roles > Create role > Custom trust policy > `pipeline/iam/github-oidc-trust-policy.json` (with the client's repo). Add an inline policy from `pipeline/iam/build-role-policy.json`. Name it `cha-github-build-<client_id>`. It can read only that client's rows.

**2.3 Try the fetch on your computer.**
```bash
AWS_PROFILE=cha python scripts/fetch_from_athena.py
quarto preview
```
*Done looks like:* `Got N rows for client=<client_id>` and the preview shows the client's numbers.

**2.4 Repo settings.** In the client site's GitHub repo:
- Settings > Pages > Build and deployment > Source: **GitHub Actions**. (This replaces `quarto publish gh-pages`.)
- Settings > Secrets and variables > Actions > Variables: `AWS_ROLE_ARN` = the build role's ARN, `AWS_REGION` = the value of `pipeline.aws_region`.

For this repo those variables are `AWS_ROLE_ARN` = `arn:aws:iam::013845942397:role/cha-github-build-orange-county-ny` and `AWS_REGION` = `us-east-1` (the same value as `pipeline.aws_region`). If `AWS_REGION` is unset, the workflows use `us-east-1`. See "This repository: Orange County, NY" above. They are not set by a commit; someone with repo admin has to save them under Actions variables.

**2.5 Run it.** Push to main, or Actions tab > Publish site > Run workflow.
*Done looks like:* a green run and the live site showing the client's numbers. It also runs every Monday, so new CSV and Census loads reach the site within a week.

If the build fails at "Get the numbers from Athena", the log says why (no rows for the client, or the same template problems `convert.py` reports). Nothing is published until it passes.

**2.6 Chapters from a plan (when you're ready).** Each run saves the rows it published as a download named `athena-rows`. Make the chapter generator's input from it, have Claude plan the chapters, review the plan, and run `chapter_gen.py pages`. Steps: [`chapter-gen/README.md`, "From plan to website"](chapter-gen/README.md#from-plan-to-website). After that, the step "Sort the numbers into the chapter plan" puts each build's rows into the plan's chapters. Indicators the plan doesn't know yet are published on a "Not yet sorted" page and listed as warnings in the run.

---

## Phase 3: The "Ask the data" chat (per client)

**3.1 Check model access (once per account).** Search "Bedrock" > Model access. The chat uses **Claude Opus 5.5** (`anthropic.claude-opus-5-5`). If it declines a question, it retries once on **Claude Opus 4.8** (`anthropic.claude-opus-4-8`). Opus 4.8 is open to every Bedrock customer; Opus 5.5 has its own access criteria, so request access if that page asks.

**3.2 Create the chat role.** IAM > Roles > Create role > AWS service > Lambda > attach `AWSLambdaBasicExecutionRole`, add an inline policy from `pipeline/iam/chat-lambda-policy.json`. Name it `cha-chat-<client_id>`. It can read that client's published rows and call Claude, nothing else.

**3.3 Build the code zip** on your computer: `cd pipeline/lambdas/chat && bash build_zip.sh`
*Done looks like:* `Built chat.zip (about 33M)`.

**3.4 Create the function.** Lambda > Create function > `cha-chat-<client_id>`, Python 3.12, role from 3.2.
- Code > Upload from > .zip file > `chat.zip`.
- Configuration > General: memory 512 MB, timeout 60 seconds.
- Environment variables: `CHA_CLIENT=<client_id>`, `SITE_NAME=<the site's title>`, `ATHENA_WORKGROUP=cha-<client_id>`, `MODEL_ID=anthropic.claude-opus-5-5`, `FALLBACK_MODEL_ID=anthropic.claude-opus-4-8`, `LOG_QUESTIONS=true`.
- Configuration > Concurrency > Reserved concurrency **3** (caps cost if someone floods the chat).
- CloudWatch > Log groups > `/aws/lambda/cha-chat-<client_id>` > retention, for example 30 days.

**3.5 Test it in the console** with:
```json
{"body": "{\"messages\": [{\"role\": \"user\", \"content\": \"What is the age-adjusted mortality rate?\"}]}"}
```
*Done looks like:* status 200 and a `reply` with a number, place, year, unit and source.

**3.6 Open it to the site.** Configuration > Function URL > Create: auth type **NONE**; CORS allow origin = the site's address (`pipeline.chat_allowed_origin`), methods `POST`, headers `content-type`. Copy the Function URL into `includes/chat.html` (`API_URL`) and `pipeline.chat_api_url`.

**3.7 Publish.** Put the Function URL in `includes/chat.html` (`API_URL`) and `pipeline.chat_api_url`, then uncomment `include-after-body: includes/chat.html` in `_quarto.yml` and push.
*Done looks like:* an "Ask the data" button on every page that answers with numbers matching the charts. Until that Lambda exists, leave the include commented out (that is how this repo is set now). The HTML file stays in the repo.

**3.8 Spot-check the answers.** Ask five or six questions you know the answers to, including one about a suppressed number and one the assessment doesn't cover.

---

## If something goes wrong

- **AccessDenied in a Lambda or the build:** the error names the missing action. Add it to that role's inline policy.
- **`Athena returned no rows for client=...`:** the message lists the `dataset` values on `cha.indicators` for that client. The view allow-list did not include them, `pipeline.client_id` does not match the load, or the view is missing.
- **A CSV didn't load:** the CSV loader's CloudWatch log gives the reason (for example text in `value` that isn't a suppressed mark).
- **The chat says "Couldn't reach the assistant":** check the Function URL in `chat.html` and the CORS origin.
