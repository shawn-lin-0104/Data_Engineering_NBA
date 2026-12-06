-- STEP 3 (video E6): Initial cleaning, raw -> clean.
-- Run:  psql -d nba -f 03_clean.sql
-- * Reads only from schema raw (never modifies it); writes schema clean.
-- * CRITICAL issues stop the script with a clear error (ON_ERROR_STOP + RAISE EXCEPTION).
-- * RECOVERABLE issues are fixed and recorded in clean.dq_log with counts and the action taken.
-- * Scope: 2025-26 and 2026-27 regular season, play-in and playoff games
--   (NBA game IDs: 1st digit = game type, digits 2-3 = season start year).

\set ON_ERROR_STOP on
\pset border 2
\pset pager off
BEGIN;

DROP SCHEMA IF EXISTS clean CASCADE;
CREATE SCHEMA clean;

-- ---------- helper functions: safe type conversion (invalid -> NULL instead of crashing) ----------
CREATE FUNCTION clean.to_num(x TEXT) RETURNS NUMERIC IMMUTABLE LANGUAGE sql AS $$
  SELECT CASE WHEN x ~ '^\s*-?\d+(\.\d+)?([eE][-+]?\d+)?\s*$' THEN trim(x)::NUMERIC END $$;
CREATE FUNCTION clean.to_minutes(x TEXT) RETURNS NUMERIC IMMUTABLE LANGUAGE sql AS $$
  SELECT CASE WHEN x ~ '^\s*\d+:\d{1,2}(\.\d+)?\s*$'                        -- "36:05" -> 36.08
              THEN split_part(trim(x),':',1)::NUMERIC + split_part(trim(x),':',2)::NUMERIC / 60
              ELSE clean.to_num(x) END $$;
CREATE FUNCTION clean.to_int(x TEXT) RETURNS INTEGER IMMUTABLE LANGUAGE sql AS $$
  SELECT round(clean.to_num(x))::INTEGER $$;
CREATE FUNCTION clean.to_bool(x TEXT) RETURNS BOOLEAN IMMUTABLE LANGUAGE sql AS $$
  SELECT CASE WHEN lower(trim(x)) IN ('1','1.0','true','t','yes','y') THEN TRUE
              WHEN lower(trim(x)) IN ('0','0.0','false','f','no','n') THEN FALSE END $$;
CREATE FUNCTION clean.to_ts(x TEXT) RETURNS TIMESTAMP IMMUTABLE LANGUAGE sql AS $$
  SELECT CASE WHEN x ~ '^\d{4}-\d{2}-\d{2}' THEN x::TIMESTAMP END $$;
CREATE FUNCTION clean.in_scope(game_id TEXT) RETURNS BOOLEAN IMMUTABLE LANGUAGE sql AS $$
  SELECT game_id ~ '^[245](25|26)\d{5}$' $$;

-- ---------- data quality log ----------
CREATE TABLE clean.dq_log (
  id          SERIAL PRIMARY KEY,
  logged_at   TIMESTAMPTZ DEFAULT now(),
  dataset     TEXT,
  check_name  TEXT,
  severity    TEXT CHECK (severity IN ('CRITICAL','RECOVERABLE')),
  issue_count BIGINT,
  action      TEXT
);

-- =====================================================================
-- CRITICAL CHECKS: the pipeline must not continue if any of these fail
-- =====================================================================
DO $$
DECLARE n BIGINT;
BEGIN
  -- C1: in-scope rows with a missing key
  SELECT COUNT(*) INTO n FROM raw.player_statistics
  WHERE clean.in_scope(game_id) AND COALESCE(person_id,'') = '';
  IF n > 0 THEN RAISE EXCEPTION 'CRITICAL C1: % player rows have no person_id', n; END IF;

  -- C2: same key, different content (conflicting duplicates) - we cannot know which is right
  SELECT COUNT(*) INTO n FROM (
    SELECT person_id, game_id FROM raw.player_statistics WHERE clean.in_scope(game_id)
    GROUP BY person_id, game_id
    HAVING COUNT(DISTINCT md5(concat_ws('|', num_minutes, points, assists, rebounds_total, comment))) > 1) d;
  IF n > 0 THEN RAISE EXCEPTION 'CRITICAL C2: % player-games have conflicting duplicate rows', n; END IF;

  SELECT COUNT(*) INTO n FROM (
    SELECT game_id FROM raw.games WHERE clean.in_scope(game_id) GROUP BY game_id
    HAVING COUNT(DISTINCT md5(concat_ws('|', home_score, away_score, hometeam_id, awayteam_id))) > 1) d;
  IF n > 0 THEN RAISE EXCEPTION 'CRITICAL C2: % games have conflicting duplicate rows', n; END IF;

  -- C3: nothing in scope means the download or load is broken
  SELECT COUNT(*) INTO n FROM raw.games WHERE clean.in_scope(game_id);
  IF n = 0 THEN RAISE EXCEPTION 'CRITICAL C3: no 2025-26 / 2026-27 games found in raw.games'; END IF;

  INSERT INTO clean.dq_log (dataset, check_name, severity, issue_count, action) VALUES
   ('player_statistics','Missing person_id in scope','CRITICAL',0,'Passed (would stop pipeline)'),
   ('player_statistics / games','Conflicting duplicate keys','CRITICAL',0,'Passed (would stop pipeline)'),
   ('games','No in-scope games loaded','CRITICAL',0,'Passed (would stop pipeline)');
END $$;

-- =====================================================================
-- RECOVERABLE ISSUES: log evidence (counts) BEFORE fixing
-- =====================================================================
INSERT INTO clean.dq_log (dataset, check_name, severity, issue_count, action)
SELECT 'games', 'Out-of-scope games (other seasons, preseason, All-Star)', 'RECOVERABLE',
       COUNT(*) FILTER (WHERE NOT clean.in_scope(game_id)), 'Excluded from clean layer (kept in raw)'
FROM raw.games
UNION ALL
SELECT 'games', 'attendance = 0 (placeholder for unknown)', 'RECOVERABLE',
       COUNT(*), 'Set to NULL'
FROM raw.games WHERE clean.in_scope(game_id) AND attendance = '0'
UNION ALL
SELECT 'games', 'Empty strings in label/subtype columns', 'RECOVERABLE',
       COUNT(*), 'Converted to NULL'
FROM raw.games WHERE clean.in_scope(game_id) AND (game_label = '' OR game_sub_label = '' OR game_subtype = '')
UNION ALL
SELECT 'games', 'Duplicate date column (game_date = game_date_time_est)', 'RECOVERABLE',
       COUNT(*) FILTER (WHERE game_date IS DISTINCT FROM game_date_time_est), 'Dropped game_date; kept one TIMESTAMP column (count = rows where they disagree)'
FROM raw.games WHERE clean.in_scope(game_id)
UNION ALL
SELECT 'games', 'Exact duplicate rows', 'RECOVERABLE',
       COUNT(*) - COUNT(DISTINCT game_id), 'Kept one copy'
FROM raw.games WHERE clean.in_scope(game_id)
UNION ALL
SELECT 'player_statistics', 'Exact duplicate rows', 'RECOVERABLE',
       COUNT(*) - COUNT(DISTINCT (person_id, game_id)), 'Kept one copy'
FROM raw.player_statistics WHERE clean.in_scope(game_id)
UNION ALL
SELECT 'player_statistics', 'Did not play (DNP / DND / Inactive) - stats empty', 'RECOVERABLE',
       COUNT(*), 'Kept and flagged played = FALSE (not counted as 0-point games)'
FROM raw.player_statistics WHERE clean.in_scope(game_id) AND COALESCE(comment,'') <> ''
UNION ALL
SELECT 'player_statistics', 'Non-numeric values in stat columns', 'RECOVERABLE',
       COUNT(*), 'Set to NULL'
FROM raw.player_statistics
WHERE clean.in_scope(game_id)
  AND ((num_minutes <> '' AND clean.to_minutes(num_minutes) IS NULL) OR (points <> '' AND clean.to_num(points) IS NULL)
    OR (assists <> '' AND clean.to_num(assists) IS NULL) OR (rebounds_total <> '' AND clean.to_num(rebounds_total) IS NULL))
UNION ALL
SELECT 'player_statistics_extended', 'Played but no advanced-stats row', 'RECOVERABLE',
       COUNT(*), 'Kept; advanced columns NULL'
FROM raw.player_statistics b
WHERE clean.in_scope(b.game_id) AND COALESCE(b.comment,'') = ''
  AND NOT EXISTS (SELECT 1 FROM raw.player_statistics_extended e WHERE e.person_id = b.person_id AND e.game_id = b.game_id)
UNION ALL
SELECT 'player_statistics', 'Player not found in Players.csv', 'RECOVERABLE',
       COUNT(DISTINCT person_id), 'Kept; flagged for name matching'
FROM raw.player_statistics b
WHERE clean.in_scope(game_id) AND NOT EXISTS (SELECT 1 FROM raw.players p WHERE p.person_id = b.person_id)
UNION ALL
SELECT 'players', 'Exact duplicate rows', 'RECOVERABLE',
       COUNT(*) - COUNT(DISTINCT person_id), 'Kept one copy'
FROM raw.players;

-- =====================================================================
-- CLEAN TABLES (typed, deduplicated, keyed)
-- =====================================================================
CREATE TABLE clean.games AS
SELECT DISTINCT ON (game_id)
  game_id::BIGINT                                  AS game_id,
  clean.to_ts(game_date_time_est)                  AS game_datetime_est,
  (2000 + substr(game_id,2,2)::INT) || '-' || (substr(game_id,2,2)::INT + 1) AS season,
  CASE left(game_id,1) WHEN '2' THEN 'Regular Season' WHEN '4' THEN 'Playoffs' WHEN '5' THEN 'Play-In' END AS game_type,
  clean.to_int(hometeam_id)  AS home_team_id,
  clean.to_int(awayteam_id)  AS away_team_id,
  clean.to_int(home_score)   AS home_score,
  clean.to_int(away_score)   AS away_score,
  clean.to_int(winner)       AS winner_team_id,
  NULLIF(clean.to_int(attendance), 0) AS attendance,
  NULLIF(arena_name,'')      AS arena_name,
  NULLIF(game_label,'')      AS game_label
FROM raw.games
WHERE clean.in_scope(game_id)
ORDER BY game_id, _loaded_at;
ALTER TABLE clean.games ADD PRIMARY KEY (game_id);

CREATE TABLE clean.players AS
SELECT DISTINCT ON (person_id)
  person_id::BIGINT              AS person_id,
  NULLIF(trim(first_name),'')    AS first_name,
  NULLIF(trim(last_name),'')     AS last_name,
  trim(concat_ws(' ', NULLIF(trim(first_name),''), NULLIF(trim(last_name),''))) AS full_name,
  clean.to_ts(birth_date)::DATE  AS birth_date,
  clean.to_int(height_inches)    AS height_inches,
  clean.to_int(body_weight_lbs)  AS weight_lbs,
  clean.to_bool(guard)           AS is_guard,
  clean.to_bool(forward)         AS is_forward,
  clean.to_bool(center)          AS is_center,
  clean.to_int(draft_year)       AS draft_year
FROM raw.players
WHERE COALESCE(person_id,'') ~ '^\d+$'
ORDER BY person_id, _loaded_at;
ALTER TABLE clean.players ADD PRIMARY KEY (person_id);

CREATE TABLE clean.player_games AS
WITH base AS (
  SELECT DISTINCT ON (person_id, game_id) *
  FROM raw.player_statistics WHERE clean.in_scope(game_id)
  ORDER BY person_id, game_id, _loaded_at),
ext AS (
  SELECT DISTINCT ON (person_id, game_id) person_id, game_id, usage_percentage, pace, offensive_rating, defensive_rating
  FROM raw.player_statistics_extended WHERE clean.in_scope(game_id)
  ORDER BY person_id, game_id, _loaded_at)
SELECT
  b.person_id::BIGINT                     AS person_id,
  b.game_id::BIGINT                       AS game_id,
  trim(concat_ws(' ', NULLIF(trim(b.first_name),''), NULLIF(trim(b.last_name),''))) AS player_name,
  clean.to_int(b.playerteam_id)           AS team_id,
  clean.to_int(b.opponentteam_id)         AS opponent_team_id,
  clean.to_bool(b.home)                   AS is_home,
  clean.to_bool(b.win)                    AS is_win,
  (COALESCE(b.starting_position,'') <> '') AS is_starter,
  (COALESCE(b.comment,'') = '')           AS played,
  NULLIF(split_part(b.comment, ' - ', 1), '')                                  AS dnp_status,   -- DNP / DND / Inactive
  NULLIF(substr(b.comment, length(split_part(b.comment,' - ',1)) + 4), '')     AS dnp_reason,   -- e.g. Injury/Illness
  round(clean.to_minutes(b.num_minutes), 2) AS minutes,          -- decimal minutes (37.12 = 37 min 7 s)
  clean.to_int(b.points)                  AS points,
  clean.to_int(b.rebounds_total)          AS rebounds,
  clean.to_int(b.assists)                 AS assists,
  clean.to_int(b.steals)                  AS steals,
  clean.to_int(b.blocks)                  AS blocks,
  clean.to_int(b.turnovers)               AS turnovers,
  clean.to_int(b.three_pointers_made)     AS threes_made,
  clean.to_int(b.field_goals_made)        AS fg_made,
  clean.to_int(b.field_goals_attempted)   AS fg_attempted,
  clean.to_int(b.free_throws_made)        AS ft_made,
  clean.to_int(b.free_throws_attempted)   AS ft_attempted,
  clean.to_int(b.plus_minus_points)       AS plus_minus,
  round(clean.to_num(e.usage_percentage), 4) AS usage_rate,     -- fraction 0-1
  round(clean.to_num(e.pace), 2)             AS pace,
  round(clean.to_num(e.offensive_rating), 1) AS off_rating,
  round(clean.to_num(e.defensive_rating), 1) AS def_rating
FROM base b
LEFT JOIN ext e USING (person_id, game_id)
WHERE b.person_id ~ '^\d+$'
  AND b.game_id::BIGINT IN (SELECT game_id FROM clean.games);
ALTER TABLE clean.player_games ADD PRIMARY KEY (person_id, game_id);
ALTER TABLE clean.player_games ADD FOREIGN KEY (game_id) REFERENCES clean.games (game_id);

CREATE TABLE clean.team_games AS
SELECT DISTINCT ON (team_id, game_id)
  team_id::BIGINT                       AS team_id,
  game_id::BIGINT                       AS game_id,
  clean.to_int(opponent_team_id)        AS opponent_team_id,
  clean.to_bool(home)                   AS is_home,
  clean.to_bool(win)                    AS is_win,
  clean.to_int(team_score)              AS team_score,
  clean.to_int(opponent_score)          AS opponent_score,
  round(clean.to_num(pace), 2)          AS pace,
  round(clean.to_num(possessions), 1)   AS possessions,
  round(clean.to_num(offensive_rating), 1) AS off_rating,
  round(clean.to_num(defensive_rating), 1) AS def_rating,
  round(clean.to_num(net_rating), 1)    AS net_rating
FROM raw.team_statistics_extended
WHERE clean.in_scope(game_id) AND team_id ~ '^\d+$'
  AND game_id::BIGINT IN (SELECT game_id FROM clean.games)
ORDER BY team_id, game_id, _loaded_at;
ALTER TABLE clean.team_games ADD PRIMARY KEY (team_id, game_id);
ALTER TABLE clean.team_games ADD FOREIGN KEY (game_id) REFERENCES clean.games (game_id);

CREATE TABLE clean.schedule AS
SELECT DISTINCT ON (game_id)
  game_id::BIGINT                      AS game_id,
  clean.to_ts(game_date_time_est)      AS game_datetime_est,
  (2000 + substr(game_id,2,2)::INT) || '-' || (substr(game_id,2,2)::INT + 1) AS season,
  NULLIF(game_day,'')                  AS game_day,
  clean.to_int(home_team_id)           AS home_team_id,     -- note: called hometeam_id in Games.csv
  clean.to_int(away_team_id)           AS away_team_id,
  clean.to_int(week_number)            AS week_number
FROM (SELECT * FROM raw.league_schedule_25_26 UNION ALL SELECT * FROM raw.league_schedule_26_27) s
WHERE clean.in_scope(game_id)
ORDER BY game_id;
ALTER TABLE clean.schedule ADD PRIMARY KEY (game_id);

COMMIT;

-- =====================================================================
-- Results
-- =====================================================================
\echo '=== Clean tables ==='
SELECT 'clean.games' AS clean_table, COUNT(*) AS rows FROM clean.games
UNION ALL SELECT 'clean.player_games', COUNT(*) FROM clean.player_games
UNION ALL SELECT 'clean.team_games', COUNT(*) FROM clean.team_games
UNION ALL SELECT 'clean.schedule', COUNT(*) FROM clean.schedule
UNION ALL SELECT 'clean.players', COUNT(*) FROM clean.players;

\echo '=== Data quality log ==='
SELECT severity, dataset, check_name, issue_count, action FROM clean.dq_log ORDER BY id;
