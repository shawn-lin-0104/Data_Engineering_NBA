-- =====================================================================================
-- serving_features.sql
-- Adds the analysis columns needed for Q1, Q2 and Q3 to the serving layer.
--
-- Creates (does not change any existing table or view):
--   1. serving.player_game_features  (materialized view, one row per player per game)
--        -> Q1 (matchup and rest effects) and Q3 (start/sit backtest)
--   2. serving.prop_line_features    (view, one row per sportsbook points prop line)
--        -> Q2 (where prop lines miss), with the same situational columns
--
-- Built on: clean.player_games, clean.games, clean.team_games, clean.players,
--           serving.player_game_context, serving.odds_points_evaluation
-- Run:      psql -v ON_ERROR_STOP=1 -f serving_features.sql
-- Refresh after new data is loaded:
--           REFRESH MATERIALIZED VIEW serving.player_game_features;
--
-- "_to_date" columns use only games BEFORE the current game (safe for prediction, Q3).
-- "_game" and "_final" columns use the current game or the whole season (descriptive, Q1).
-- Fantasy scoring: ESPN standard points league. To change it, edit the fpts expression in
-- the "base" CTE below, then refresh.
-- =====================================================================================
\set ON_ERROR_STOP on
BEGIN;

DROP VIEW IF EXISTS serving.prop_line_features;
DROP MATERIALIZED VIEW IF EXISTS serving.player_game_features;

CREATE MATERIALIZED VIEW serving.player_game_features AS
WITH
-- Each team's schedule (all game types) -> rest days before every game
team_sched AS (
  SELECT t.team_id, t.game_id, g.season, g.game_datetime_est::date AS game_date,
         t.pace, t.def_rating, t.off_rating,
         LAG(g.game_datetime_est::date) OVER (PARTITION BY t.team_id, g.season
                                              ORDER BY g.game_datetime_est) AS prev_game_date,
         AVG(t.def_rating) OVER w_prior AS def_rating_to_date,
         AVG(t.pace)       OVER w_prior AS pace_to_date,
         COUNT(*)          OVER w_prior AS games_to_date
  FROM clean.team_games t JOIN clean.games g USING (game_id)
  WINDOW w_prior AS (PARTITION BY t.team_id, g.season ORDER BY g.game_datetime_est
                     ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)
),
-- League-average defensive rating and pace from all games before each date
league_daily AS (
  SELECT season, game_date, SUM(def_rating) AS sum_def, SUM(pace) AS sum_pace, COUNT(*) AS n
  FROM team_sched GROUP BY season, game_date
),
league_to_date AS (
  SELECT season, game_date,
         SUM(sum_def)  OVER w / NULLIF(SUM(n) OVER w, 0) AS league_def_rating_to_date,
         SUM(sum_pace) OVER w / NULLIF(SUM(n) OVER w, 0) AS league_pace_to_date
  FROM league_daily
  WINDOW w AS (PARTITION BY season ORDER BY game_date ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)
),
-- Fantasy points per player-game (did not play = 0)
base AS (
  SELECT c.*,
         c.game_datetime_est::date AS game_date,
         CASE WHEN c.played THEN
              COALESCE(c.points,0) + COALESCE(c.threes_made,0)
            + 2*COALESCE(c.fg_made,0) - COALESCE(c.fg_attempted,0)
            + COALESCE(c.ft_made,0)   - COALESCE(c.ft_attempted,0)
            + COALESCE(c.rebounds,0)  + 2*COALESCE(c.assists,0)
            + 4*COALESCE(c.steals,0)  + 4*COALESCE(c.blocks,0) - 2*COALESCE(c.turnovers,0)
         ELSE 0 END AS fantasy_points,
         COUNT(*) FILTER (WHERE c.played) OVER (PARTITION BY c.person_id, c.season ORDER BY c.game_datetime_est
                    ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS games_played_to_date,
         BOOL_OR(c.played) OVER (PARTITION BY c.person_id, c.season ORDER BY c.game_datetime_est
                    ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING) AS played_in_last_3
  FROM serving.player_game_context c
),
-- Running averages over games actually played (including the current one)
played AS (
  SELECT person_id, season,
         ROW_NUMBER() OVER w_all AS played_seq,
         AVG(fantasy_points) OVER w_all AS fpts_avg_incl,
         AVG(fantasy_points) OVER (w_all ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS fpts_last5_incl,
         AVG(points)         OVER w_all AS pts_avg_incl,
         AVG(points)         OVER (w_all ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS pts_last5_incl,
         AVG(minutes)        OVER (w_all ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS min_last5_incl
  FROM base WHERE played
  WINDOW w_all AS (PARTITION BY person_id, season ORDER BY game_datetime_est)
),
season_final AS (   -- whole-season figures (descriptive use only)
  SELECT person_id, season, AVG(fantasy_points) AS fpts_season_avg_final, COUNT(*) AS games_played_final
  FROM base WHERE played GROUP BY person_id, season
)
SELECT
  -- identity
  b.person_id, b.player_name, b.game_id, b.game_date, b.game_datetime_est, b.season, b.game_type,
  b.team_id, b.opponent_team_id, b.is_home, b.is_win, b.is_starter,
  p.is_guard, p.is_forward, p.is_center,
  -- outcome
  b.played, b.dnp_status, b.dnp_reason, b.minutes,
  b.points, b.rebounds, b.assists, b.steals, b.blocks, b.turnovers, b.threes_made,
  b.fg_made, b.fg_attempted, b.ft_made, b.ft_attempted,
  b.fantasy_points,
  -- player history before this game (Q3)
  b.games_played_to_date,
  COALESCE(b.played_in_last_3, FALSE)                  AS played_in_last_3,
  pr.fpts_avg_incl                                     AS fpts_season_avg_to_date,
  pr.fpts_last5_incl                                   AS fpts_last5_avg_to_date,
  pr.pts_avg_incl                                      AS pts_season_avg_to_date,
  pr.pts_last5_incl                                    AS pts_last5_avg_to_date,
  pr.min_last5_incl                                    AS minutes_last5_avg_to_date,
  -- whole season (descriptive, Q1)
  sf.fpts_season_avg_final,
  sf.games_played_final,
  CASE WHEN b.played THEN b.fantasy_points - sf.fpts_season_avg_final END AS fpts_vs_season_avg,
  -- rest (Q1, Q2, Q3)
  ts.game_date - ts.prev_game_date - 1                 AS rest_days,
  (ts.game_date - ts.prev_game_date = 1)               AS back_to_back,
  os.game_date - os.prev_game_date - 1                 AS opp_rest_days,
  (os.game_date - os.prev_game_date = 1)               AS opp_back_to_back,
  -- opponent strength in this game (descriptive, Q1)
  os.def_rating                                        AS opp_def_rating_game,
  os.pace                                              AS game_pace,
  -- opponent strength before this game (predictive, Q3)
  os.def_rating_to_date                                AS opp_def_rating_to_date,
  os.pace_to_date                                      AS opp_pace_to_date,
  os.games_to_date                                     AS opp_games_to_date,
  lg.league_def_rating_to_date,
  lg.league_pace_to_date,
  COALESCE(os.def_rating_to_date / NULLIF(lg.league_def_rating_to_date, 0), 1.0) AS matchup_factor,  -- >1 = weaker defense
  -- injury report (latest report before tip-off; only where reports were collected)
  b.injury_status, b.injury_reason, b.injury_report_timestamp, b.has_injury_report
FROM base b
LEFT JOIN played       pr ON pr.person_id = b.person_id AND pr.season = b.season
                          AND pr.played_seq = b.games_played_to_date        -- last played game before this one
LEFT JOIN season_final sf ON sf.person_id = b.person_id AND sf.season = b.season
LEFT JOIN team_sched   ts ON ts.team_id = b.team_id          AND ts.game_id = b.game_id
LEFT JOIN team_sched   os ON os.team_id = b.opponent_team_id AND os.game_id = b.game_id
LEFT JOIN league_to_date lg ON lg.season = b.season AND lg.game_date = b.game_date
LEFT JOIN clean.players p ON p.person_id = b.person_id;

CREATE UNIQUE INDEX ON serving.player_game_features (person_id, game_id);
CREATE INDEX ON serving.player_game_features (game_date);
CREATE INDEX ON serving.player_game_features (season, game_type);

-- Q2: every points prop line with the player's situation for that game
CREATE VIEW serving.prop_line_features AS
SELECT e.*,
       e.actual_points - e.line                       AS miss,           -- positive = finished over
       ABS(e.actual_points - e.line)                  AS abs_miss,
       CASE WHEN e.line < 10 THEN '<10' WHEN e.line < 15 THEN '10-14.5' WHEN e.line < 20 THEN '15-19.5'
            WHEN e.line < 25 THEN '20-24.5' ELSE '25+' END AS line_bucket,
       f.is_home, f.is_starter, f.is_guard, f.is_forward, f.is_center,
       f.minutes, f.rest_days, f.back_to_back, f.opp_rest_days, f.opp_back_to_back,
       f.opp_def_rating_to_date, f.opp_pace_to_date, f.matchup_factor,
       f.pts_season_avg_to_date, f.pts_last5_avg_to_date, f.minutes_last5_avg_to_date,
       e.line - f.pts_season_avg_to_date              AS line_vs_season_avg,
       e.line - f.pts_last5_avg_to_date               AS line_vs_last5_avg
FROM serving.odds_points_evaluation e
LEFT JOIN serving.player_game_features f
       ON f.game_id = e.nba_game_id AND f.person_id = e.nba_person_id;

COMMIT;

-- Quick check
\pset pager off
SELECT 'player_game_features' AS view, COUNT(*) AS rows,
       COUNT(fpts_season_avg_to_date) AS with_history, COUNT(rest_days) AS with_rest,
       COUNT(opp_def_rating_to_date) AS with_opp_strength, COUNT(injury_status) AS with_injury_status
FROM serving.player_game_features
UNION ALL
SELECT 'prop_line_features', COUNT(*), COUNT(pts_season_avg_to_date), COUNT(rest_days),
       COUNT(opp_def_rating_to_date), COUNT(injury_status_at_snapshot)
FROM serving.prop_line_features;
