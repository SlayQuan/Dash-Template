-- 02_create_indicators_public_view.sql
-- The publish workflow tries to apply this file on every build (it is CREATE OR REPLACE VIEW).
-- If the role cannot replace the view, the job warns and keeps the view already in Athena.
-- The website build and the chat assistant only ever read this view, never cha.indicators.
-- One view serves every client in this AWS account; each site and chat reads its own client.
-- It does three things:
--   1. Keeps the owner's indicator partitions:
--      dataset IN ('template','reference','reference_sql').
--      'reference_sql' is the CHIRS load already in Athena for Orange County.
--      'reference' is the name 05_indicators_from_reference.sql writes.
--      'template' is the partition scripts/load_to_athena.py writes from the
--      workbook scripts/convert.py reads. Public-source partitions stay in
--      cha.indicators. They are not in this view.
--   2. Within those datasets, keeps the newest row for each table or figure
--      (client + chapter + type + number). The dataset filter is applied
--      before that ranking.
--   3. Hides small counts.
--
-- ===================================================================================
-- PLACEHOLDER: SUPPRESSION THRESHOLD = 10.
-- Not decided. Every `numerator < 10` test below, and the "fewer than 10 events"
-- note, is that threshold. Change them together. The Load public sources workflow
-- runs this statement after it adds any missing columns. Rows with no numerator
-- pass through unchanged, including their standard error and confidence interval.
-- When a numerator is under the threshold, the value, the count, the standard
-- error, and the interval are all removed so a small count cannot be read back
-- from the interval. If clients in this account need different thresholds, ask
-- before changing this: it would need a per-client setting.
-- ===================================================================================

CREATE OR REPLACE VIEW cha.indicators_public AS
WITH ranked AS (
  SELECT
    *,
    ROW_NUMBER() OVER (
      PARTITION BY client, chapter, type, number
      ORDER BY loaded_at DESC
    ) AS rn
  FROM cha.indicators
  WHERE dataset IN ('template','reference','reference_sql')
)
SELECT
  indicator_name,
  chapter,
  type,
  number,
  source,
  year,
  geography,
  CASE WHEN numerator IS NOT NULL AND numerator < 10 THEN NULL ELSE value END AS value,   -- PLACEHOLDER 10
  comparison_value,
  comparison_label,
  unit,
  CASE WHEN numerator IS NOT NULL AND numerator < 10                                       -- PLACEHOLDER 10
       THEN 'Suppressed (fewer than 10 events)' ELSE notes END AS notes,                     -- PLACEHOLDER 10
  caption,
  alt_text,
  COALESCE(numerator IS NOT NULL AND numerator < 10, false) AS suppressed,              -- PLACEHOLDER 10
  -- Counts under 10 stay off this view. Larger numerators let the site flag
  -- unstable rates (county-config.yml reliability.unstable_events).
  CASE WHEN numerator IS NOT NULL AND numerator < 10 THEN NULL ELSE numerator END AS numerator,  -- PLACEHOLDER 10
  CASE WHEN numerator IS NOT NULL AND numerator < 10 THEN NULL ELSE standard_error END AS standard_error,  -- PLACEHOLDER 10
  CASE WHEN numerator IS NOT NULL AND numerator < 10 THEN NULL ELSE ci_lower END AS ci_lower,  -- PLACEHOLDER 10
  CASE WHEN numerator IS NOT NULL AND numerator < 10 THEN NULL ELSE ci_upper END AS ci_upper,  -- PLACEHOLDER 10
  source_url,
  loaded_at,
  client,
  dataset
FROM ranked
WHERE rn = 1;
