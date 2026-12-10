-- 01_check_table.sql
-- Run in the Athena query editor (your client's workgroup) after the first load.
-- Done looks like: one row per chapter, with how many tables and figures each has.

SELECT chapter, type, COUNT(*) AS n_rows
FROM cha.indicators
WHERE client = '<CLIENT_ID>'      -- PLACEHOLDER: pipeline.client_id from county-config.yml
GROUP BY chapter, type
ORDER BY chapter, type;
