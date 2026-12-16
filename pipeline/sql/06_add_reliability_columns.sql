-- 06_add_reliability_columns.sql
-- Columns the reliability badge reads, plus the citation URL.
-- The Load public sources workflow checks information_schema and adds only
-- the columns that are not already on cha.indicators. Running this whole
-- statement by hand fails once a column exists. The workflow applies it.

ALTER TABLE cha.indicators ADD COLUMNS (
  standard_error double,
  ci_lower double,
  ci_upper double,
  source_url string
);
