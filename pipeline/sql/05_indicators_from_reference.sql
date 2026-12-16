-- 05_indicators_from_reference.sql
-- Build cha.indicators rows for ONE county from cha_raw.reference.
--
-- cha_raw.reference is the NYS Community Health Indicator Reports (CHIRS) trend
-- file for every county, plus the state trend file. County rows have
-- version = 'county_trend'. State rows have version = 'state_trend' and
-- geographic_area = 'New York State'. The CSV loader stores the CHIRS columns
-- under these names:
--
--   CHIRS header          Athena column
--   Topic Area            topic_area
--   Indicator Title       indicator_title
--   Geographic area       geographic_area
--   Year type             year_type
--   Year                  year
--   Measurement           measurement
--   Rate/Percent          rate_percent
--   Data Source           data_source
--   Data Notes            data_notes
--   (added when stacked)  version          county_trend | state_trend
--
-- Parameters are the two literals in `params` below. Everything else reads
-- those names. Orange County is the example filled in today:
--   county_name = Orange County          (the geographic_area value, with "County")
--   client_id   = orange-county-ny
--
-- What it keeps
--   * The latest non-null rate for each indicator. A blank, "s", or "*" is null.
--     A trailing "*" on a number (CHIRS unstable rate) is still a rate.
--   * "Latest" is the period whose last year is greatest. A single year
--     (2022) wins over a range that ends in the same year (2020-2022).
--   * The New York State rate for that same period, when the state file has one.
--   * Chapter stored on the row, in this order:
--       overall death measure: all-cause or total
--         mortality, total deaths, life expectancy, YPLL,
--         or a death/mortality title that also says
--         "premature" or "leading cause"              -> 06-mortality
--       topic is Health Status and Social Determinants  -> 07-sdoh
--       topic is Tobacco and Alcohol, Obesity, or Oral Health -> 09-health-behaviors
--       anything else                                   -> 08-leading-health-issues
--     A cause-specific death rate (lung cancer mortality, suicide mortality,
--     infant mortality) follows its topic like any other indicator, so it
--     sits beside that condition's incidence and hospitalization rates. This
--     is the chapter-gen standard (mortality_mode with_condition, see
--     chapter-gen/REQUIREMENTS.md) and how the published Orange County and
--     Mid-Hudson CHAs are laid out. Until 2026-12 every title containing
--     "mortality" or "death" went to 06-mortality.
--     When the client has a chapter plan, apply_plan.py places each row and
--     the site uses that placement. When it does not, fetch_from_athena.py
--     overrides this chapter with data/indicator-chapter-map.csv. These
--     rules then apply only to a title that file does not list.
--   * One table row and one figure row, numbered from 1 inside each chapter.
--     Order is the CHIRS topic order, then the indicator name. Cancer
--     mortality rates now number inside 08-leading-health-issues with the
--     cancer incidence rates. If the CHIRS file has no overall death measure
--     for the county, 06-mortality gets no rows and its page says
--     "No data loaded for this chapter yet." Check with the preview query below.
--
-- The public view keeps the newest row for each chapter + type + number.
-- Running this again without clearing the old load leaves retired numbers on
-- the site. Before a re-run, delete this client's reference partition:
--   s3://<bucket>/curated/indicators/client=<client_id>/dataset=reference/
--
-- Preview without writing: select from the final SELECT (drop the INSERT line)
-- and add, for example:
--   SELECT chapter, type, count(*) n, min(number) min_n, max(number) max_n
--   GROUP BY chapter, type ORDER BY chapter, type;
--
-- Run it in the client's Athena workgroup, database cha. The workgroup's IAM
-- user needs to read cha_raw.reference and write cha.indicators. The GitHub
-- build does not run this file: it is an INSERT, not an idempotent CREATE.

INSERT INTO cha.indicators (
  indicator_name, chapter, type, number, source, year, geography, value,
  comparison_value, comparison_label, unit, notes, caption, alt_text,
  numerator, loaded_at, client, dataset
)
WITH
params AS (
  SELECT
    'Orange County'     AS county_name,   -- geographic_area, e.g. Orange County
    'orange-county-ny'  AS client_id      -- pipeline.client_id
),
raw AS (
  SELECT
    trim(version) AS version,
    trim(geographic_area) AS geographic_area,
    trim(topic_area) AS topic_area,
    trim(indicator_title) AS indicator_title,
    regexp_replace(trim(CAST(year AS varchar)), '[.]0$', '') AS year_text,
    nullif(trim(CAST(measurement AS varchar)), '') AS measurement,
    nullif(trim(CAST(rate_percent AS varchar)), '') AS rate_text,
    nullif(trim(CAST(data_source AS varchar)), '') AS data_source,
    nullif(trim(CAST(data_notes AS varchar)), '') AS data_notes
  FROM cha_raw.reference
  WHERE indicator_title IS NOT NULL
    AND trim(indicator_title) <> ''
    AND lower(trim(indicator_title)) <> 'nan'
),
rated AS (
  SELECT
    raw.*,
    TRY_CAST(
      regexp_replace(regexp_replace(rate_text, '[$,]', ''), '[*]$', '')
      AS double
    ) AS rate_value,
    TRY_CAST(regexp_extract(year_text, '([0-9]{4})$') AS integer) AS year_end,
    regexp_like(year_text, '^[0-9]{4}$') AS is_single_year
  FROM raw
),
county_latest AS (
  SELECT indicator_title, topic_area, geographic_area, year_text, measurement,
         rate_text, rate_value, data_source, data_notes
  FROM (
    SELECT
      r.*,
      row_number() OVER (
        PARTITION BY r.indicator_title
        ORDER BY r.year_end DESC,
                 CASE WHEN r.is_single_year THEN 0 ELSE 1 END,
                 r.year_text DESC
      ) AS rn
    FROM rated r
    CROSS JOIN params p
    WHERE r.version = 'county_trend'
      AND r.geographic_area = p.county_name
      AND r.rate_value IS NOT NULL
      AND r.year_end IS NOT NULL
  )
  WHERE rn = 1
),
state_rows AS (
  SELECT indicator_title, year_text, geographic_area, rate_value
  FROM (
    SELECT
      r.*,
      row_number() OVER (
        PARTITION BY r.indicator_title, r.year_text
        ORDER BY r.rate_value
      ) AS rn
    FROM rated r
    WHERE r.version = 'state_trend'
      AND r.geographic_area = 'New York State'
      AND r.rate_value IS NOT NULL
      AND r.year_end IS NOT NULL
  )
  WHERE rn = 1
),
joined AS (
  SELECT
    c.indicator_title,
    c.topic_area,
    c.geographic_area,
    c.year_text,
    c.measurement,
    c.rate_text,
    c.rate_value,
    c.data_source,
    c.data_notes,
    s.rate_value AS state_value,
    s.geographic_area AS state_area
  FROM county_latest c
  LEFT JOIN state_rows s
    ON s.indicator_title = c.indicator_title
   AND s.year_text = c.year_text
),
classified AS (
  SELECT
    j.*,
    CASE
      -- Overall death measures only. Cause-specific deaths fall through to
      -- their topic below.
      WHEN regexp_like(
             lower(j.indicator_title),
             'all[- ]cause|total mortality|total deaths|life expectancy|years of potential life|ypll'
           )
        OR (regexp_like(lower(j.indicator_title), 'death|mortality')
            AND regexp_like(lower(j.indicator_title), 'premature|leading cause'))
        THEN '06-mortality'
      WHEN j.topic_area = 'Health Status and Social Determinants of Health'
        THEN '07-sdoh'
      WHEN regexp_like(j.topic_area, 'Tobacco and Alcohol|Obesity|Oral Health')
        THEN '09-health-behaviors'
      ELSE '08-leading-health-issues'
    END AS chapter,
    CASE j.topic_area
      WHEN 'Cancer Indicators' THEN 1
      WHEN 'Cardiovascular Disease Indicators' THEN 2
      WHEN 'Child and Adolescent Health Indicators' THEN 3
      WHEN 'Cirrhosis, Diabetes, and Kidney Indicators' THEN 4
      WHEN 'Communicable Disease Indicators' THEN 5
      WHEN 'Family Planning/Natality Indicators' THEN 6
      WHEN 'HIV/AIDS and STI Indicators' THEN 7
      WHEN 'Injury Indicators' THEN 8
      WHEN 'Maternal and Infant Health Indicators' THEN 9
      WHEN 'Obesity and Related Indicators' THEN 10
      WHEN 'Occupational Health Indicators' THEN 11
      WHEN 'Oral Health Indicators' THEN 12
      WHEN 'Respiratory Disease Indicators' THEN 13
      WHEN 'Health Status and Social Determinants of Health' THEN 14
      WHEN 'Tobacco and Alcohol Use Indicators' THEN 15
      ELSE 99
    END AS topic_rank
  FROM joined j
),
numbered AS (
  SELECT
    c.*,
    row_number() OVER (
      PARTITION BY c.chapter
      ORDER BY c.topic_rank, lower(c.indicator_title)
    ) AS indicator_number
  FROM classified c
),
shaped AS (
  SELECT
    n.indicator_title AS indicator_name,
    n.chapter,
    n.indicator_number,
    COALESCE(
      CASE WHEN lower(n.data_source) IN ('nan', 'none') THEN NULL ELSE n.data_source END,
      'NYS Community Health Indicator Reports'
    ) AS source,
    n.year_text AS year,
    n.geographic_area AS geography,
    n.rate_value AS value,
    n.state_value AS comparison_value,
    COALESCE(n.state_area, 'New York State') AS comparison_label,
    CASE
      WHEN regexp_like(n.indicator_title, 'per 100,000') THEN 'per 100,000'
      WHEN regexp_like(n.indicator_title, 'per 10,000') THEN 'per 10,000'
      WHEN regexp_like(lower(n.indicator_title), 'per 1,000') THEN 'per 1,000'
      WHEN lower(n.indicator_title) LIKE 'percentage%'
        OR lower(coalesce(n.measurement, '')) LIKE 'percentage%' THEN 'percent'
      ELSE n.measurement
    END AS unit,
    CASE
      WHEN n.data_notes IS NOT NULL AND lower(n.data_notes) NOT IN ('nan', 'none')
        THEN n.data_notes
      WHEN n.rate_text LIKE '%*' THEN 'Unstable rate (small count).'
      ELSE CAST(NULL AS varchar)
    END AS notes,
    n.indicator_title AS caption,
    n.indicator_title || ' for ' || n.geographic_area
      || ' compared with ' || COALESCE(n.state_area, 'New York State')
      || ', ' || n.year_text || '.' AS alt_text
  FROM numbered n
)
SELECT
  s.indicator_name,
  s.chapter,
  kinds.kind AS type,
  CAST(s.indicator_number AS integer) AS number,
  s.source,
  s.year,
  s.geography,
  s.value,
  s.comparison_value,
  s.comparison_label,
  s.unit,
  s.notes,
  s.caption,
  s.alt_text,
  CAST(NULL AS double) AS numerator,
  CAST(current_timestamp AS timestamp) AS loaded_at,
  p.client_id AS client,
  -- This file writes dataset=reference. Orange County's loaded CHIRS rows
  -- are dataset=reference_sql. The public view allow-lists both names.
  'reference' AS dataset
FROM shaped s
CROSS JOIN params p
CROSS JOIN (
  SELECT 'table' AS kind
  UNION ALL
  SELECT 'figure' AS kind
) AS kinds
;
