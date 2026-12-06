-- Integration diagnostics. Creates session-local temporary objects only.
-- Existing raw/clean project tables are never changed. ROLLBACK removes the
-- temporary work at the end. Run with psql, not pgAdmin Query Tool.
\set ON_ERROR_STOP on
\pset border 2
\pset pager off
\encoding UTF8
BEGIN;
SET LOCAL TIME ZONE 'America/New_York';

\echo '=== 1. Imported odds field differences, separately by field ==='
SELECT COUNT(*) AS joined_rows,
 COUNT(*) FILTER (WHERE p.game_date IS DISTINCT FROM g.game_date) AS date_mismatch,
 COUNT(*) FILTER (WHERE p.commence_time IS DISTINCT FROM g.commence_time) AS tipoff_mismatch,
 COUNT(*) FILTER (WHERE p.home_team IS DISTINCT FROM g.home_team) AS home_team_mismatch,
 COUNT(*) FILTER (WHERE p.away_team IS DISTINCT FROM g.away_team) AS away_team_mismatch,
 COUNT(*) FILTER (WHERE p.game_date IS DISTINCT FROM (p.commence_time AT TIME ZONE 'America/New_York')::DATE) AS prop_date_differs_from_et_tipoff,
 COUNT(*) FILTER (WHERE g.game_date IS DISTINCT FROM (g.commence_time AT TIME ZONE 'America/New_York')::DATE) AS game_date_differs_from_et_tipoff
FROM clean.odds_prop_lines p JOIN clean.odds_games g USING (event_id);

\echo '=== 2. Examples of differing odds game fields (grouped; not corrected) ==='
SELECT p.event_id, p.game_date AS prop_date, g.game_date AS listed_date,
 p.commence_time AS prop_tipoff, g.commence_time AS listed_tipoff,
 p.home_team AS prop_home, g.home_team AS listed_home,
 p.away_team AS prop_away, g.away_team AS listed_away, COUNT(*) AS rows
FROM clean.odds_prop_lines p JOIN clean.odds_games g USING (event_id)
WHERE p.game_date IS DISTINCT FROM g.game_date OR p.commence_time IS DISTINCT FROM g.commence_time
 OR p.home_team IS DISTINCT FROM g.home_team OR p.away_team IS DISTINCT FROM g.away_team
GROUP BY p.event_id,p.game_date,g.game_date,p.commence_time,g.commence_time,p.home_team,g.home_team,p.away_team,g.away_team
ORDER BY rows DESC, p.event_id LIMIT 20;

-- Names/abbreviations are reference labels. Numeric NBA IDs are learned from
-- the project's observed Kaggle game records, never invented or fuzzy-matched.
CREATE TEMP TABLE _nba_labels (abbr TEXT, label TEXT) ON COMMIT DROP;
INSERT INTO _nba_labels VALUES
('ATL','Atlanta Hawks'),('BOS','Boston Celtics'),('BKN','Brooklyn Nets'),
('CHA','Charlotte Hornets'),('CHI','Chicago Bulls'),('CLE','Cleveland Cavaliers'),
('DAL','Dallas Mavericks'),('DEN','Denver Nuggets'),('DET','Detroit Pistons'),
('GSW','Golden State Warriors'),('HOU','Houston Rockets'),('IND','Indiana Pacers'),
('LAC','LA Clippers'),('LAC','Los Angeles Clippers'),('LAL','Los Angeles Lakers'),
('MEM','Memphis Grizzlies'),('MIA','Miami Heat'),('MIL','Milwaukee Bucks'),
('MIN','Minnesota Timberwolves'),('NOP','New Orleans Pelicans'),('NYK','New York Knicks'),
('OKC','Oklahoma City Thunder'),('ORL','Orlando Magic'),('PHI','Philadelphia 76ers'),
('PHX','Phoenix Suns'),('POR','Portland Trail Blazers'),('SAC','Sacramento Kings'),
('SAS','San Antonio Spurs'),('TOR','Toronto Raptors'),('UTA','Utah Jazz'),('WAS','Washington Wizards');

CREATE TEMP TABLE _observed_teams ON COMMIT DROP AS
 SELECT DISTINCT g.home_team_id AS team_id,
  regexp_replace(lower(concat_ws(' ',r.hometeam_city,r.hometeam_name)),'[^a-z0-9]','','g') AS label_key
 FROM clean.games g JOIN raw.games r ON r.game_id=g.game_id::TEXT
 UNION
 SELECT DISTINCT g.away_team_id,
  regexp_replace(lower(concat_ws(' ',r.awayteam_city,r.awayteam_name)),'[^a-z0-9]','','g')
 FROM clean.games g JOIN raw.games r ON r.game_id=g.game_id::TEXT;

CREATE TEMP TABLE _team_map ON COMMIT DROP AS
 SELECT l.abbr, MIN(t.team_id) AS team_id
 FROM _nba_labels l JOIN _observed_teams t
 ON t.label_key=regexp_replace(lower(l.label),'[^a-z0-9]','','g')
 GROUP BY l.abbr HAVING COUNT(DISTINCT t.team_id)=1;

\echo '=== 3. Team reference mapping (expected: 30 unique NBA teams) ==='
SELECT COUNT(*) AS abbreviations_mapped,COUNT(DISTINCT team_id) AS nba_teams FROM _team_map;
SELECT DISTINCT x.team_code AS unmapped_team_code
FROM (SELECT home_team AS team_code FROM clean.odds_games UNION SELECT away_team FROM clean.odds_games) x
LEFT JOIN _team_map m ON m.abbr=x.team_code WHERE m.team_id IS NULL;

CREATE TEMP TABLE _nba_catalog ON COMMIT DROP AS
 SELECT DISTINCT ON (game_id) game_id, game_datetime_est,
  game_datetime_est::DATE AS game_date,home_team_id,away_team_id,has_actuals
 FROM (
  SELECT game_id,game_datetime_est,home_team_id,away_team_id,TRUE AS has_actuals FROM clean.games
  UNION ALL
  SELECT game_id,game_datetime_est,home_team_id,away_team_id,FALSE FROM clean.schedule
 ) s ORDER BY game_id,has_actuals DESC;
CREATE INDEX ON _nba_catalog (game_date,home_team_id,away_team_id);

CREATE TEMP TABLE _odds_game_candidates ON COMMIT DROP AS
 SELECT o.event_id,n.game_id,n.has_actuals,
  COUNT(*) OVER(PARTITION BY o.event_id) AS candidate_count
 FROM clean.odds_games o
 JOIN _team_map h ON h.abbr=o.home_team
 JOIN _team_map a ON a.abbr=o.away_team
 JOIN _nba_catalog n ON n.game_date=o.game_date
  AND n.home_team_id=h.team_id AND n.away_team_id=a.team_id;
CREATE TEMP TABLE _odds_game_match ON COMMIT DROP AS
 SELECT event_id,game_id,has_actuals FROM _odds_game_candidates WHERE candidate_count=1;
CREATE INDEX ON _odds_game_match (event_id);

\echo '=== 4. Unique game matches by date and BOTH home/away team IDs ==='
WITH c AS (SELECT event_id,COUNT(*) AS n,BOOL_OR(has_actuals) AS has_actuals FROM _odds_game_candidates GROUP BY event_id)
SELECT CASE WHEN c.n IS NULL THEN 'unmatched'
 WHEN c.n>1 THEN 'ambiguous'
 WHEN c.has_actuals THEN 'unique_match_with_box_scores'
 ELSE 'unique_schedule_match_no_box_scores_yet' END AS match_status,
 COUNT(*) AS games
FROM clean.odds_games o LEFT JOIN c USING(event_id) GROUP BY 1 ORDER BY 1;

\echo '=== 5. Unmatched game examples and nearby same-team NBA dates ==='
SELECT o.event_id,o.game_date,o.home_team,o.away_team,o.commence_time,
 (o.commence_time AT TIME ZONE 'UTC')::DATE AS utc_tipoff_date,
 (o.commence_time AT TIME ZONE 'America/New_York')::DATE AS et_tipoff_date,
 (SELECT string_agg(n.game_id::TEXT||':'||n.game_date::TEXT,', ' ORDER BY n.game_date)
  FROM _nba_catalog n JOIN _team_map h ON h.team_id=n.home_team_id AND h.abbr=o.home_team
  JOIN _team_map a ON a.team_id=n.away_team_id AND a.abbr=o.away_team
  WHERE n.game_date BETWEEN o.game_date-2 AND o.game_date+2) AS nearby_nba_games
FROM clean.odds_games o
WHERE NOT EXISTS(SELECT 1 FROM _odds_game_candidates c WHERE c.event_id=o.event_id)
ORDER BY o.game_date,o.event_id LIMIT 20;

-- Accent/punctuation normalization only; ambiguous names are never assigned.
CREATE FUNCTION pg_temp.nba_name_key(x TEXT) RETURNS TEXT IMMUTABLE LANGUAGE sql AS $$
 SELECT regexp_replace(regexp_replace(translate(lower(x), 'ªºÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖÙÚÛÜÝàáâãäåçèéêëìíîïñòóôõöùúûüýÿĀāĂăĄąĆćĈĉĊċČčĎďĒēĔĕĖėĘęĚěĜĝĞğĠġĢģĤĥĨĩĪīĬĭĮįİĴĵĶķĹĺĻļĽľŃńŅņŇňŌōŎŏŐőŔŕŖŗŘřŚśŜŝŞşŠšŢţŤťŨũŪūŬŭŮůŰűŲųŴŵŶŷŸŹźŻżŽžſƠơƯưǍǎǏǐǑǒǓǔǕǖǗǘǙǚǛǜǞǟǠǡǦǧǨǩǪǫǬǭǰǴǵǸǹǺǻȀȁȂȃȄȅȆȇȈȉȊȋȌȍȎȏȐȑȒȓȔȕȖȗȘșȚțȞȟȦȧȨȩȪȫȬȭȮȯȰȱȲȳ', 'aoaaaaaaceeeeiiiinooooouuuuyaaaaaaceeeeiiiinooooouuuuyyaaaaaaccccccccddeeeeeeeeeegggggggghhiiiiiiiiijjkkllllllnnnnnnoooooorrrrrrssssssssttttuuuuuuuuuuuuwwyyyzzzzzzsoouuaaiioouuuuuuuuuuaaaaggkkoooojggnnaaaaaaeeeeiiiioooorrrruuuusstthhaaeeooooooooyy'),
  '(^|[[:space:]])(jr|sr|ii|iii|iv|v)[.]?[[:space:]]*$', ''), '[^a-z0-9]', '', 'g') $$;

CREATE TEMP TABLE _nba_roster_keys ON COMMIT DROP AS
 SELECT person_id,game_id,player_name,pg_temp.nba_name_key(player_name) AS name_key FROM clean.player_games;
CREATE INDEX ON _nba_roster_keys(game_id,name_key);
CREATE TEMP TABLE _odds_player_names ON COMMIT DROP AS
 SELECT event_id,player_key,player_name,pg_temp.nba_name_key(player_name) AS name_key,COUNT(*) AS prop_rows
 FROM clean.odds_prop_lines GROUP BY event_id,player_key,player_name;
CREATE TEMP TABLE _odds_player_check ON COMMIT DROP AS
 SELECT o.event_id,o.player_key,o.player_name,o.prop_rows,m.game_id,m.has_actuals,
 COUNT(DISTINCT r.person_id) AS candidates,MIN(r.person_id) AS candidate_person_id
 FROM _odds_player_names o LEFT JOIN _odds_game_match m USING(event_id)
 LEFT JOIN _nba_roster_keys r ON r.game_id=m.game_id AND r.name_key=o.name_key
 GROUP BY o.event_id,o.player_key,o.player_name,o.prop_rows,m.game_id,m.has_actuals;

\echo '=== 6. Player matching within the matched NBA game roster ==='
SELECT CASE WHEN game_id IS NULL THEN 'game_not_uniquely_matched'
 WHEN NOT has_actuals THEN 'scheduled_game_no_box_scores_yet'
 WHEN candidates=1 THEN 'unique_player_match'
 WHEN candidates>1 THEN 'ambiguous_player_name'
 ELSE 'player_name_unmatched' END AS match_status,
 COUNT(*) AS player_game_names,SUM(prop_rows) AS affected_prop_rows
FROM _odds_player_check GROUP BY 1 ORDER BY 1;

\echo '=== 7. Unmatched player names in games with box scores ==='
SELECT player_name,COUNT(*) AS player_games,SUM(prop_rows) AS prop_rows
FROM _odds_player_check WHERE has_actuals AND candidates=0
GROUP BY player_name ORDER BY prop_rows DESC,player_name LIMIT 30;

CREATE TEMP TABLE _injury_game_candidates ON COMMIT DROP AS
 SELECT i.record_key,n.game_id,n.has_actuals,
 COUNT(*) OVER(PARTITION BY i.record_key) AS candidate_count
 FROM clean.injury_reports i
 JOIN _team_map a ON a.abbr=split_part(i.matchup,'@',1)
 JOIN _team_map h ON h.abbr=split_part(i.matchup,'@',2)
 JOIN _nba_catalog n ON n.game_date=i.game_date AND n.home_team_id=h.team_id AND n.away_team_id=a.team_id;

\echo '=== 8. Injury game matches (date and BOTH teams, not ESPN event ID) ==='
WITH c AS(SELECT record_key,COUNT(*) AS n,BOOL_OR(has_actuals) AS has_actuals FROM _injury_game_candidates GROUP BY record_key)
SELECT CASE WHEN c.n IS NULL THEN 'unmatched' WHEN c.n>1 THEN 'ambiguous'
 WHEN c.has_actuals THEN 'unique_match_with_box_scores'
 ELSE 'unique_schedule_match_no_box_scores_yet' END AS match_status,COUNT(*) AS injury_rows
FROM clean.injury_reports i LEFT JOIN c USING(record_key) GROUP BY 1 ORDER BY 1;

\echo '=== 9. Unmatched injury game examples ==='
SELECT DISTINCT i.game_date,i.matchup,i.schedule_game_id,i.tipoff_et
FROM clean.injury_reports i
WHERE NOT EXISTS(SELECT 1 FROM _injury_game_candidates c WHERE c.record_key=i.record_key)
ORDER BY i.game_date,i.matchup LIMIT 20;

\echo '=== 10. Missing injury player IDs: exact normalized-name candidates only ==='
SELECT i.player_name,COUNT(DISTINCT p.person_id) AS name_candidates,
 MIN(p.person_id) AS candidate_person_id,MIN(p.full_name) AS candidate_full_name,
 COUNT(DISTINCT i.record_key) AS injury_rows
FROM clean.injury_reports i
LEFT JOIN clean.players p ON pg_temp.nba_name_key(p.full_name)=pg_temp.nba_name_key(
 CASE WHEN position(',' IN i.player_name)>0
 THEN trim(split_part(i.player_name,',',2))||' '||trim(split_part(i.player_name,',',1)) ELSE i.player_name END)
WHERE i.player_id IS NULL GROUP BY i.player_name ORDER BY i.player_name;

\echo '=== 11. Outcome coverage and source cutoff dates ==='
SELECT MIN(game_datetime_est)::DATE AS first_box_score_date,MAX(game_datetime_est)::DATE AS last_box_score_date FROM clean.games;
SELECT MIN(game_date) AS first_odds_date,MAX(game_date) AS last_odds_date FROM clean.odds_games;
SELECT MIN(game_date) AS first_injury_date,MAX(game_date) AS last_injury_date FROM clean.injury_reports;

\echo '=== Diagnostic work only: no mappings or project tables changed ==='
ROLLBACK;
