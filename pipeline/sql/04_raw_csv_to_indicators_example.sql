-- 04_raw_csv_to_indicators_example.sql
-- When a big CSV isn't already one row per table or figure (for example a file of
-- individual records), the CSV loader stores it as its own table: cha_raw.<file name>.
-- Then you write one query like this to turn it into indicator rows.
-- EXAMPLE ONLY: every column name below is made up. Replace them with your file's columns.

INSERT INTO cha.indicators
SELECT
  'Deaths from heart disease'            AS indicator_name,
  '06-mortality'                         AS chapter,
  'figure'                               AS type,
  2                                      AS number,
  'State vital records'                  AS source,
  CAST(year AS varchar)                  AS year,
  county_name                            AS geography,
  COUNT(*) * 100000.0 / MAX(population)  AS value,
  CAST(NULL AS double)                   AS comparison_value,
  CAST(NULL AS varchar)                  AS comparison_label,
  'per 100,000'                          AS unit,
  CAST(NULL AS varchar)                  AS notes,
  CAST(NULL AS varchar)                  AS caption,
  'Bar chart of heart disease deaths.'   AS alt_text,
  CAST(COUNT(*) AS double)               AS numerator,   -- lets the view hide small counts
  CAST(current_timestamp AS timestamp)   AS loaded_at,
  client                                 AS client,
  'deaths_sql'                           AS dataset
FROM cha_raw.deaths_extract              -- the table the CSV loader made from deaths_extract.csv
WHERE client = '<CLIENT_ID>'
  AND cause_group = 'Heart disease'
GROUP BY client, year, county_name;
-- Running it twice adds the rows twice (the view keeps only the newest per table/figure,
-- so the site is fine). To clear old ones, delete that dataset's folder in S3:
--   curated/indicators/client=<CLIENT_ID>/dataset=deaths_sql/
