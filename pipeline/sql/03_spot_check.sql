-- 03_spot_check.sql
-- Compare what the site will show with the Excel template by eye.
-- Done looks like: the values match the template's indicators tab.

SELECT chapter, type, number, indicator_name, geography, value,
       comparison_label, comparison_value, suppressed, dataset
FROM cha.indicators_public
WHERE client = '<CLIENT_ID>'      -- PLACEHOLDER: pipeline.client_id
ORDER BY chapter, type, number;

-- Rows per client and dataset (template, acs, or a CSV drop name):
-- SELECT client, dataset, COUNT(*) AS n FROM cha.indicators GROUP BY client, dataset ORDER BY 1, 2;
