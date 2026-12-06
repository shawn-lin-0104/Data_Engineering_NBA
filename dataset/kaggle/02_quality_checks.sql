-- STEP 2 (video E5): Data quality checks on the RAW layer (read-only).
-- Run:  psql -d nba -f 02_quality_checks.sql
-- Every query returns evidence (counts / examples) for the Milestone 2 report.

\pset border 2
\pset pager off
\echo '=== Q1. Row counts per raw table ==='
SELECT 'player_statistics' AS raw_table, COUNT(*) AS rows FROM raw.player_statistics
UNION ALL SELECT 'player_statistics_extended', COUNT(*) FROM raw.player_statistics_extended
UNION ALL SELECT 'team_statistics_extended', COUNT(*) FROM raw.team_statistics_extended
UNION ALL SELECT 'games', COUNT(*) FROM raw.games
UNION ALL SELECT 'league_schedule_25_26', COUNT(*) FROM raw.league_schedule_25_26
UNION ALL SELECT 'league_schedule_26_27', COUNT(*) FROM raw.league_schedule_26_27
UNION ALL SELECT 'players', COUNT(*) FROM raw.players;

\echo '=== Q2. Missing keys (NULL or empty) -> CRITICAL if any ==='
SELECT 'games.game_id' AS key_column, COUNT(*) AS missing FROM raw.games WHERE COALESCE(game_id,'') = ''
UNION ALL SELECT 'player_statistics.person_id/game_id', COUNT(*) FROM raw.player_statistics
          WHERE COALESCE(person_id,'') = '' OR COALESCE(game_id,'') = ''
UNION ALL SELECT 'team_statistics_extended.team_id/game_id', COUNT(*) FROM raw.team_statistics_extended
          WHERE COALESCE(team_id,'') = '' OR COALESCE(game_id,'') = ''
UNION ALL SELECT 'players.person_id', COUNT(*) FROM raw.players WHERE COALESCE(person_id,'') = '';

\echo '=== Q3. Duplicate keys: exact copies (recoverable) vs conflicting copies (critical) ==='
WITH d AS (
  SELECT person_id, game_id, COUNT(*) AS n,
         COUNT(DISTINCT md5(concat_ws('|', num_minutes, points, assists, rebounds_total, comment))) AS versions
  FROM raw.player_statistics GROUP BY person_id, game_id HAVING COUNT(*) > 1)
SELECT 'player_statistics (person_id, game_id)' AS key, COUNT(*) AS duplicated_keys,
       COUNT(*) FILTER (WHERE versions = 1) AS exact_copies, COUNT(*) FILTER (WHERE versions > 1) AS conflicting
FROM d
UNION ALL
SELECT 'games (game_id)', COUNT(*), COUNT(*) FILTER (WHERE versions = 1), COUNT(*) FILTER (WHERE versions > 1)
FROM (SELECT game_id, COUNT(DISTINCT md5(concat_ws('|', home_score, away_score, hometeam_id, awayteam_id))) AS versions
      FROM raw.games GROUP BY game_id HAVING COUNT(*) > 1) g
UNION ALL
SELECT 'players (person_id)', COUNT(*), COUNT(*) FILTER (WHERE versions = 1), COUNT(*) FILTER (WHERE versions > 1)
FROM (SELECT person_id, COUNT(DISTINCT md5(concat_ws('|', first_name, last_name, birth_date))) AS versions
      FROM raw.players GROUP BY person_id HAVING COUNT(*) > 1) p;

\echo '=== Q4. Data types: everything is TEXT; dates and minutes need converting ==='
SELECT game_id, game_date_time_est AS date_as_text, first_name || ' ' || last_name AS player,
       num_minutes AS minutes_as_text, points
FROM raw.player_statistics_extended
WHERE num_minutes LIKE '%.%' LIMIT 5;

\echo '=== Q5. Values that are not valid numbers in stat columns -> set to NULL ==='
SELECT 'player_statistics' AS tbl,
       COUNT(*) FILTER (WHERE num_minutes <> '' AND num_minutes !~ '^-?\d+(\.\d+)?([eE][-+]?\d+)?$') AS bad_minutes,
       COUNT(*) FILTER (WHERE points      <> '' AND points      !~ '^-?\d+(\.\d+)?([eE][-+]?\d+)?$') AS bad_points,
       COUNT(*) FILTER (WHERE rebounds_total <> '' AND rebounds_total !~ '^-?\d+(\.\d+)?([eE][-+]?\d+)?$') AS bad_rebounds
FROM raw.player_statistics;

\echo '=== Q5b. What the non-numeric minutes look like, and how many are in our seasons ==='
SELECT num_minutes AS example_value, COUNT(*) AS rows,
       COUNT(*) FILTER (WHERE game_id ~ '^[245](25|26)\d{5}$') AS rows_in_scope
FROM raw.player_statistics
WHERE num_minutes <> '' AND num_minutes !~ '^-?\d+(\.\d+)?([eE][-+]?\d+)?$'
GROUP BY 1 ORDER BY 2 DESC LIMIT 8;

\echo '=== Q6. Missing / placeholder values in games ==='
SELECT COUNT(*) FILTER (WHERE attendance = '0')                 AS attendance_zero,
       COUNT(*) FILTER (WHERE attendance IS NULL OR attendance = '') AS attendance_missing,
       COUNT(*) FILTER (WHERE game_label = '')                   AS game_label_empty_string,
       COUNT(*) FILTER (WHERE game_label IS NULL)                AS game_label_null,
       COUNT(*) FILTER (WHERE game_date_time_est <> game_date)   AS date_columns_disagree
FROM raw.games;

\echo '=== Q7. Players who did not play (rows with no stats) ==='
SELECT COALESCE(NULLIF(comment,''), '(played)') AS comment, COUNT(*) AS rows
FROM raw.player_statistics
WHERE game_id ~ '^[245](25|26)\d{5}$'          -- 2025-26 and 2026-27, regular season / playoffs / play-in
GROUP BY 1 ORDER BY 2 DESC LIMIT 12;

\echo '=== Q8. Coverage gap: extended file is missing non-playing players ==='
WITH b AS (SELECT DISTINCT person_id, game_id, COALESCE(comment,'') AS comment
           FROM raw.player_statistics WHERE game_id ~ '^[245](25|26)\d{5}$'),
     e AS (SELECT DISTINCT person_id, game_id
           FROM raw.player_statistics_extended WHERE game_id ~ '^[245](25|26)\d{5}$')
SELECT COUNT(*) AS player_games_in_player_statistics,
       COUNT(e.person_id) AS also_in_extended,
       COUNT(*) FILTER (WHERE e.person_id IS NULL AND b.comment <> '') AS did_not_play_missing_from_extended,
       COUNT(*) FILTER (WHERE e.person_id IS NULL AND b.comment = '') AS played_but_missing_advanced
FROM b LEFT JOIN e USING (person_id, game_id);

\echo '=== Q9. Out-of-scope rows (preseason, All-Star, other seasons) by game type ==='
SELECT CASE left(game_id,1) WHEN '1' THEN 'Preseason' WHEN '2' THEN 'Regular season' WHEN '3' THEN 'All-Star'
            WHEN '4' THEN 'Playoffs' WHEN '5' THEN 'Play-in' ELSE 'Other (' || left(game_id,1) || ')' END AS game_type,
       COUNT(*) FILTER (WHERE substr(game_id,2,2) IN ('25','26')) AS rows_2025_26_and_2026_27,
       COUNT(*) AS rows_all_seasons
FROM raw.games WHERE length(game_id) = 8 GROUP BY 1 ORDER BY 1;

\echo '=== Q10. Percentage scales: usage is a fraction (0-1), not 0-100 ==='
SELECT MIN(usage_percentage::numeric) AS min_usage, MAX(usage_percentage::numeric) AS max_usage
FROM raw.player_statistics_extended
WHERE usage_percentage ~ '^-?\d+(\.\d+)?$' AND game_id ~ '^[245](25|26)\d{5}$';

\echo '=== Q11. Inconsistent column naming across files (same concept, different names) ==='
SELECT table_name, column_name FROM information_schema.columns
WHERE table_schema = 'raw' AND column_name IN ('hometeam_id','home_team_id','playerteam_id','team_id')
ORDER BY 1;
