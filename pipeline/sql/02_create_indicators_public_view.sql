-- 02_create_indicators_public_view.sql
-- The publish workflow tries to apply this file on every build (it is CREATE OR REPLACE VIEW).
-- If the role cannot replace the view, the job warns and keeps the view already in Athena.
-- The website build and the chat assistant only ever read this view, never cha.indicators.
-- One view serves every client in this AWS account; each site and chat reads its own client.
-- It does two things:
--   1. Keeps only the newest row for each table or figure (chapter + type + number).
--      So a later CSV or census load can replace a number from the Excel template.
--   2. Hides small counts.
--
-- ===================================================================================
-- PLACEHOLDER: SUPPRESSION THRESHOLD = 10.
-- Not decided. Replace 10 in all four places below with the number your data use
-- agreement or the data owner sets, then re-run this whole statement.
-- It only applies to rows that have a numerator (the count behind a rate). Rows with
-- no numerator pass through unchanged. If clients in this account need different
-- thresholds, ask before changing this: it would need a per-client setting.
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
  loaded_at,
  client,
  dataset
FROM ranked
WHERE rn = 1;
