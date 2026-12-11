-- Owner-coordinated, additive setup before deploying calendar planning.
CREATE TABLE IF NOT EXISTS nba.rep_activity (hcp_id STRING, scoring_week STRING, done BOOL, done_at TIMESTAMP, by_user STRING);
ALTER TABLE nba.rep_activity ADD COLUMN IF NOT EXISTS call_date DATE;
CREATE TABLE IF NOT EXISTS nba.rep_call_plan (hcp_id STRING, scoring_week STRING, planned DATE, recorded TIMESTAMP);

-- Retain the last published recommendations for each previous scoring week.
CREATE TABLE IF NOT EXISTS nba.recommendations_history LIKE nba.recommendations_final;
