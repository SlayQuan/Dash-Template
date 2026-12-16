-- 08_create_chirs_statewide_view.sql
-- Typed view over the CHIRS extract DQ created by hand.
--
-- cha_raw.chirs_curated_data_2026 is an EXTERNAL table (OpenCSVSerde, every
-- column a string) on s3://dq-cha-data-2026/tables/chirs_curated_data_2026/.
-- Do not drop, replace, or recreate that table. This file is only
-- CREATE OR REPLACE VIEW, so scripts/apply_athena_sql.py may run it.
--
-- The view keeps one row per source row, including every year.
-- scripts/place_payloads.py writes one compact file per county and region.
-- It does not ship these raw rows. geography_row_type and dsrip_region
-- stay on the view.
--
-- Chapter is a keyword fallback, including demographics for population,
-- age, language, and disability titles. scripts/place_payloads.py assigns
-- the published chapter from data/indicator-chapter-map.csv and uses this
-- keyword only when a title is not in that file. Keep the demographic
-- pattern aligned with chapter_map.is_demographic_title.
--
-- Check after the view exists (workgroup cha-orange-county-ny, database cha):
--   SELECT count(*) AS n FROM cha.chirs_statewide
--   SELECT geography_row_type, count(*) AS n
--   FROM cha.chirs_statewide GROUP BY 1 ORDER BY n DESC
--   SELECT count(*) AS orange_rows FROM cha.chirs_statewide
--   WHERE lower(geography) = 'orange county'

CREATE OR REPLACE VIEW cha.chirs_statewide AS
WITH cleaned AS (
  SELECT
    nullif(trim(indicator_title), '') AS indicator_name,
    nullif(trim(topic_area), '') AS topic_area,
    nullif(trim(geographic_area), '') AS geography,
    nullif(trim(dsrip_region), '') AS dsrip_region,
    nullif(trim(geography_row_type), '') AS geography_row_type,
    nullif(trim(year_type), '') AS year_type,
    nullif(trim(data_year_title), '') AS year,
    nullif(trim(measurement), '') AS measurement,
    nullif(trim(rate_percent), '') AS rate_text,
    nullif(trim(rate_percent_num), '') AS rate_num_text,
    nullif(trim(data_year_num), '') AS data_year_num_text,
    nullif(trim(data_year_span), '') AS data_year_span_text,
    nullif(trim(data_year_period_type), '') AS data_year_period_type,
    nullif(trim(data_source), '') AS data_source,
    nullif(trim(data_notes), '') AS data_notes,
    nullif(trim(extract_year), '') AS extract_year_text,
    nullif(trim(extract_month), '') AS extract_month_text
  FROM cha_raw.chirs_curated_data_2026
),
typed AS (
  SELECT
    c.*,
    COALESCE(
      TRY_CAST(c.data_year_num_text AS integer),
      TRY_CAST(regexp_extract(coalesce(c.year, ''), '([0-9]{4})$') AS integer)
    ) AS year_end,
    CASE
      WHEN regexp_like(coalesce(c.year, ''), '^[0-9]{4}$') THEN 0
      WHEN lower(coalesce(c.data_year_period_type, '')) IN ('single', 'single year', 'single_year', 'year') THEN 0
      WHEN TRY_CAST(c.data_year_span_text AS integer) = 1 THEN 0
      ELSE 1
    END AS single_year,
    lower(coalesce(c.rate_text, '')) IN ('s', 'suppressed', '*') AS suppressed,
    CASE
      WHEN lower(coalesce(c.rate_text, '')) IN ('s', 'suppressed', '*') THEN CAST(NULL AS double)
      ELSE COALESCE(
        TRY_CAST(regexp_replace(c.rate_num_text, '[$,]', '') AS double),
        TRY_CAST(regexp_replace(regexp_replace(c.rate_text, '[$,]', ''), '[*]$', '') AS double)
      )
    END AS value
  FROM cleaned c
)
SELECT
  t.indicator_name,
  t.topic_area,
  CASE
    WHEN regexp_like(
           lower(t.indicator_name),
           'all[- ]cause|total mortality|total deaths|life expectancy|years of potential life|ypll'
         )
      OR (
        regexp_like(lower(t.indicator_name), 'death|mortality')
        AND regexp_like(lower(t.indicator_name), 'premature|leading cause')
      )
      THEN '06-mortality'
    WHEN regexp_like(
           lower(t.indicator_name),
           'total population|median age|birth rate|fertility rate|percentage of the population aged|percentage of population aged|percentage of the population that is|percentage of population that is|percentage of the population who is|percentage of population who is|percentage of the population who are|percentage of population who are|foreign[- ]born|language other than english|different residence|with disability|disability among'
         )
      AND NOT regexp_like(
           lower(t.indicator_name),
           'poverty|income|unemploy|school|college|degree|insurance|homeless|food stamp|snap|prenatal|birthweight|speak english'
         )
      THEN '05-demographics'
    WHEN t.topic_area = 'Health Status and Social Determinants of Health'
      THEN '07-sdoh'
    WHEN regexp_like(coalesce(t.topic_area, ''), 'Tobacco and Alcohol|Obesity|Oral Health')
      THEN '09-health-behaviors'
    ELSE '08-leading-health-issues'
  END AS chapter,
  COALESCE(
    CASE WHEN lower(t.data_source) IN ('nan', 'none') THEN NULL ELSE t.data_source END,
    'NYS Community Health Indicator Reports'
  ) AS source,
  t.year,
  t.geography,
  t.value,
  CAST(NULL AS double) AS comparison_value,
  CAST(NULL AS varchar) AS comparison_label,
  CASE
    WHEN regexp_like(t.indicator_name, 'per 100,000') THEN 'per 100,000'
    WHEN regexp_like(t.indicator_name, 'per 10,000') THEN 'per 10,000'
    WHEN regexp_like(lower(t.indicator_name), 'per 1,000') THEN 'per 1,000'
    WHEN lower(t.indicator_name) LIKE 'percentage%'
      OR lower(coalesce(t.measurement, '')) LIKE 'percentage%' THEN 'percent'
    ELSE t.measurement
  END AS unit,
  CASE
    WHEN t.suppressed THEN 'Suppressed (small count).'
    WHEN t.rate_text LIKE '%*' THEN COALESCE(t.data_notes, 'Unstable rate (small count).')
    ELSE t.data_notes
  END AS notes,
  t.indicator_name AS caption,
  t.indicator_name || ' for ' || t.geography || ', ' || COALESCE(t.year, '') || '.' AS alt_text,
  t.suppressed,
  t.geography_row_type,
  t.dsrip_region,
  t.year_end,
  t.single_year,
  TRY_CAST(t.data_year_span_text AS integer) AS data_year_span,
  t.data_year_period_type,
  t.year_type,
  t.measurement,
  TRY_CAST(t.extract_year_text AS integer) AS extract_year,
  TRY_CAST(t.extract_month_text AS integer) AS extract_month,
  'chirs' AS dataset
FROM typed t
WHERE t.indicator_name IS NOT NULL
  AND lower(t.indicator_name) <> 'nan'
  AND t.geography IS NOT NULL
;
