-- STEP 4 (video E6): Show the data AFTER initial cleaning, next to the raw version.
-- Run:  psql -d nba -f 04_show_results.sql

\pset border 2
\pset pager off
\echo '=== Same player, same game: RAW (all text) vs CLEAN (typed) ==='
SELECT 'raw' AS layer, game_id, game_date_time_est AS game_time, num_minutes AS minutes, points,
       rebounds_total AS rebounds, assists, COALESCE(NULLIF(comment,''),'-') AS comment
FROM raw.player_statistics
WHERE (person_id, game_id) IN (SELECT person_id::TEXT, game_id::TEXT FROM clean.player_games
                               WHERE played ORDER BY game_id DESC, points DESC LIMIT 1)
UNION ALL
SELECT 'clean', pg.game_id::TEXT, g.game_datetime_est::TEXT, pg.minutes::TEXT, pg.points::TEXT,
       pg.rebounds::TEXT, pg.assists::TEXT, CASE WHEN pg.played THEN 'played' ELSE pg.dnp_status END
FROM clean.player_games pg JOIN clean.games g USING (game_id)
WHERE (pg.person_id, pg.game_id) IN (SELECT person_id, game_id FROM clean.player_games
                                     WHERE played ORDER BY game_id DESC, points DESC LIMIT 1);

\echo '=== Column data types: raw (TEXT) vs clean (proper types) ==='
SELECT table_schema || '.' || table_name AS tbl, column_name, data_type
FROM information_schema.columns
WHERE (table_schema, table_name) IN (('raw','player_statistics'), ('clean','player_games'))
  AND column_name IN ('game_id','game_date_time_est','num_minutes','minutes','points','played','usage_rate')
ORDER BY 1, column_name;

\echo '=== Did-not-play rows are flagged, not counted as zero-point games ==='
SELECT played, COALESCE(dnp_status,'-') AS dnp_status, COALESCE(dnp_reason,'-') AS dnp_reason, COUNT(*) AS rows
FROM clean.player_games GROUP BY 1,2,3 ORDER BY 4 DESC LIMIT 8;

\echo '=== Re-running the quality checks on CLEAN: no duplicates, no missing keys ==='
SELECT (SELECT COUNT(*) - COUNT(DISTINCT (person_id, game_id)) FROM clean.player_games) AS duplicate_player_games,
       (SELECT COUNT(*) FROM clean.player_games WHERE person_id IS NULL OR game_id IS NULL) AS missing_keys,
       (SELECT COUNT(*) FROM clean.games WHERE attendance = 0) AS attendance_zero;

\echo '=== Example analysis-ready rows (newest games) ==='
SELECT COALESCE(p.full_name, pg.player_name) AS player, g.game_datetime_est::DATE AS game_date, pg.minutes, pg.points, pg.rebounds, pg.assists,
       pg.usage_rate, t.pace AS opp_pace, t.def_rating AS opp_def_rating
FROM clean.player_games pg
JOIN clean.games g USING (game_id)
LEFT JOIN clean.players p USING (person_id)
LEFT JOIN clean.team_games t ON t.game_id = pg.game_id AND t.team_id = pg.opponent_team_id
WHERE pg.played
ORDER BY g.game_datetime_est DESC, pg.points DESC LIMIT 8;
