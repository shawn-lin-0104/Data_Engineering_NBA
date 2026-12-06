-- Import Moustafa's two supplied CSVs into the existing project database.
-- Run with psql, not pgAdmin Query Tool. Existing Kaggle tables are unchanged.
-- Matching existing injury contents are retained; different contents stop the import.
-- CSVs are read on the Windows client using the supplied project paths.
\set ON_ERROR_STOP on
\pset border 2
\pset pager off
\encoding UTF8
BEGIN;
SET LOCAL TIME ZONE 'America/New_York';
DO $$ BEGIN
  IF current_database() <> 'nba_project_zipu' THEN
    RAISE EXCEPTION 'Wrong target database: %. Expected nba_project_zipu.', current_database();
  END IF;
END $$;

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS clean;
CREATE TABLE IF NOT EXISTS raw.injury_reports (
    game_date TEXT,
    game_time TEXT,
    matchup TEXT,
    team TEXT,
    player_name TEXT,
    current_status TEXT,
    reason TEXT,
    report_timestamp TEXT,
    source_url TEXT,
    page_number TEXT,
    row_number TEXT,
    submission_status TEXT,
    game_id TEXT,
    schedule_game_id TEXT,
    game_id_source TEXT,
    player_id TEXT,
    tipoff_et TEXT,
    record_key TEXT
);
CREATE TABLE IF NOT EXISTS clean.injury_reports (
    game_date DATE,
    game_time TIME,
    matchup TEXT,
    team TEXT,
    player_name TEXT,
    current_status TEXT,
    reason TEXT,
    report_timestamp TIMESTAMPTZ,
    source_url TEXT,
    page_number INTEGER,
    row_number INTEGER,
    submission_status TEXT,
    game_id TEXT,
    schedule_game_id TEXT,
    game_id_source TEXT,
    player_id BIGINT,
    tipoff_et TIMESTAMPTZ,
    record_key TEXT PRIMARY KEY,
    CHECK (report_timestamp < tipoff_et),
    CHECK (submission_status IN ('submitted', 'not_yet_submitted')),
    CHECK (current_status IS NULL OR current_status IN ('Available','Probable','Questionable','Doubtful','Out'))
);

-- Temporary staging permits validation before inserting into the persistent tables.
CREATE TEMP TABLE injury_raw_import (LIKE raw.injury_reports) ON COMMIT DROP;
CREATE TEMP TABLE injury_clean_import (LIKE clean.injury_reports INCLUDING CONSTRAINTS) ON COMMIT DROP;

\copy injury_raw_import (game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key) FROM 'C:/Users/18703/OneDrive/Desktop/data project/injury_data/injury_reports_raw.csv' WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')
\copy injury_clean_import (game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key) FROM 'C:/Users/18703/OneDrive/Desktop/data project/injury_data/injury_reports_clean.csv' WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM injury_raw_import)
     OR NOT EXISTS (SELECT 1 FROM injury_clean_import) THEN
    RAISE EXCEPTION 'One or both injury CSVs contain no data records.';
  END IF;
  IF EXISTS (SELECT record_key FROM injury_clean_import
             GROUP BY record_key HAVING record_key IS NULL OR COUNT(*) > 1) THEN
    RAISE EXCEPTION 'Clean injury record_key is missing or duplicated.';
  END IF;
  IF EXISTS (SELECT 1 FROM injury_clean_import
             WHERE report_timestamp IS NULL OR tipoff_et IS NULL
                OR report_timestamp >= tipoff_et) THEN
    RAISE EXCEPTION 'Clean injury record has missing timestamps or is not strictly pregame.';
  END IF;
END $$;

LOCK TABLE raw.injury_reports, clean.injury_reports IN SHARE ROW EXCLUSIVE MODE;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM raw.injury_reports) THEN
    INSERT INTO raw.injury_reports (game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key)
      SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM injury_raw_import;
  ELSIF EXISTS (
    SELECT 1 FROM (
      (SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM raw.injury_reports
       EXCEPT ALL SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM injury_raw_import)
      UNION ALL
      (SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM injury_raw_import
       EXCEPT ALL SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM raw.injury_reports)
    ) differences
  ) THEN
    RAISE EXCEPTION 'raw.injury_reports already has different contents. Existing data left unchanged.';
  ELSE
    RAISE NOTICE 'raw.injury_reports already contains this CSV; skipped duplicate insertion.';
  END IF;
END $$;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM clean.injury_reports) THEN
    INSERT INTO clean.injury_reports (game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key)
      SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM injury_clean_import;
  ELSIF EXISTS (
    SELECT 1 FROM (
      (SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM clean.injury_reports
       EXCEPT ALL SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM injury_clean_import)
      UNION ALL
      (SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM injury_clean_import
       EXCEPT ALL SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM clean.injury_reports)
    ) differences
  ) THEN
    RAISE EXCEPTION 'clean.injury_reports already has different contents. Existing data left unchanged.';
  ELSE
    RAISE NOTICE 'clean.injury_reports already contains this CSV; skipped duplicate insertion.';
  END IF;
END $$;

-- Verify both full CSV contents, not only row counts, before committing.
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM (
      (SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM raw.injury_reports
       EXCEPT ALL SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM injury_raw_import)
      UNION ALL
      (SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM injury_raw_import
       EXCEPT ALL SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM raw.injury_reports)
    ) differences
  ) THEN
    RAISE EXCEPTION 'raw.injury_reports: imported contents do not match the CSV.';
  END IF;
  IF EXISTS (
    SELECT 1 FROM (
      (SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM clean.injury_reports
       EXCEPT ALL SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM injury_clean_import)
      UNION ALL
      (SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM injury_clean_import
       EXCEPT ALL SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM clean.injury_reports)
    ) differences
  ) THEN
    RAISE EXCEPTION 'clean.injury_reports: imported contents do not match the CSV.';
  END IF;
END $$;
COMMIT;

\echo '=== Injury import committed ==='
SELECT 'raw.injury_reports' AS table_name, COUNT(*) AS rows FROM raw.injury_reports
UNION ALL SELECT 'clean.injury_reports', COUNT(*) FROM clean.injury_reports;

\echo '=== Clean injury coverage and key availability ==='
SELECT MIN(game_date) AS first_game_date, MAX(game_date) AS last_game_date,
       COUNT(DISTINCT schedule_game_id) AS source_schedule_games,
       COUNT(*) FILTER (WHERE player_id IS NULL) AS missing_player_id,
       COUNT(*) FILTER (WHERE NULLIF(game_id, '') IS NULL) AS missing_nba_game_id,
       COUNT(*) FILTER (WHERE report_timestamp IS NULL OR tipoff_et IS NULL
                         OR report_timestamp >= tipoff_et) AS invalid_pregame_timestamp
FROM clean.injury_reports;

\echo '=== Injury ID namespace (do not join ESPN IDs directly to NBA game IDs) ==='
SELECT game_id_source, COUNT(*) AS rows FROM clean.injury_reports GROUP BY game_id_source;

\echo '=== Injury statuses ==='
SELECT current_status, COUNT(*) AS rows FROM clean.injury_reports GROUP BY current_status ORDER BY rows DESC;

\echo '=== Player IDs found in Kaggle player lookup ==='
SELECT COUNT(*) AS injury_rows,
       COUNT(p.person_id) AS rows_with_matching_player_id,
       COUNT(*) FILTER (WHERE i.player_id IS NOT NULL AND p.person_id IS NULL) AS nonnull_unmatched_player_id,
       COUNT(*) FILTER (WHERE i.player_id IS NULL) AS missing_player_id
FROM clean.injury_reports i LEFT JOIN clean.players p ON p.person_id = i.player_id;

\echo '=== Existing Kaggle tables remain present ==='
SELECT 'clean.games' AS table_name, COUNT(*) AS rows FROM clean.games
UNION ALL SELECT 'clean.player_games', COUNT(*) FROM clean.player_games;
