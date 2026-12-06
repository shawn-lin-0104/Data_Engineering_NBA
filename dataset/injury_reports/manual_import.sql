-- Run from dataset/injury_reports/: psql "$DATABASE_URL" -f manual_import.sql
-- Prefer injury_pipeline.py --load-only for automated schema inspection and compatibility checks.
\set ON_ERROR_STOP on
BEGIN;
SELECT table_schema, table_name, column_name, data_type
FROM information_schema.columns
WHERE table_schema NOT IN ('information_schema', 'pg_catalog')
ORDER BY table_schema, table_name, ordinal_position;
DO $$
DECLARE s text; actual text[];
BEGIN
  FOREACH s IN ARRAY ARRAY['raw','clean'] LOOP
    SELECT array_agg(column_name::text ORDER BY column_name) INTO actual
    FROM information_schema.columns WHERE table_schema=s AND table_name='injury_reports';
    IF actual IS NOT NULL AND actual <> ARRAY['current_status', 'game_date', 'game_id', 'game_id_source', 'game_time', 'matchup', 'page_number', 'player_id', 'player_name', 'reason', 'record_key', 'report_timestamp', 'row_number', 'schedule_game_id', 'source_url', 'submission_status', 'team', 'tipoff_et']::text[] THEN
      RAISE EXCEPTION 'Existing %.injury_reports has incompatible columns; import aborted', s;
    END IF;
  END LOOP;
END $$;
\ir injury_schema.sql
CREATE TEMP TABLE import_raw (LIKE raw.injury_reports) ON COMMIT DROP;
CREATE TEMP TABLE import_clean (LIKE clean.injury_reports) ON COMMIT DROP;
\copy import_raw (game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key) FROM 'data/processed/injury_reports_raw.csv' WITH (FORMAT csv, HEADER true)
\copy import_clean (game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key) FROM 'data/processed/injury_reports_clean.csv' WITH (FORMAT csv, HEADER true)
INSERT INTO raw.injury_reports (game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key) SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM import_raw ON CONFLICT (record_key) DO NOTHING;
INSERT INTO clean.injury_reports (game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key) SELECT game_date, game_time, matchup, team, player_name, current_status, reason, report_timestamp, source_url, page_number, row_number, submission_status, game_id, schedule_game_id, game_id_source, player_id, tipoff_et, record_key FROM import_clean ON CONFLICT (record_key) DO NOTHING;
COMMIT;
SELECT 'raw.injury_reports' AS table_name, count(*) FROM raw.injury_reports
UNION ALL SELECT 'clean.injury_reports', count(*) FROM clean.injury_reports;
