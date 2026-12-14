-- 07_register_public_source_partitions.sql
-- One Parquet file per dataset, under this client's prefix.
-- {{client_id}} and {{bucket}} are filled from county-config.yml.
-- The Load public sources workflow runs the statements for the datasets it wrote.

ALTER TABLE cha.indicators ADD IF NOT EXISTS
PARTITION (client = '{{client_id}}', dataset = 'cdc-places')
LOCATION 's3://{{bucket}}/curated/indicators/client={{client_id}}/dataset=cdc-places/';

ALTER TABLE cha.indicators ADD IF NOT EXISTS
PARTITION (client = '{{client_id}}', dataset = 'county-health-rankings')
LOCATION 's3://{{bucket}}/curated/indicators/client={{client_id}}/dataset=county-health-rankings/';

ALTER TABLE cha.indicators ADD IF NOT EXISTS
PARTITION (client = '{{client_id}}', dataset = 'acs')
LOCATION 's3://{{bucket}}/curated/indicators/client={{client_id}}/dataset=acs/';
