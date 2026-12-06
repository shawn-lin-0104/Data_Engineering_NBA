-- Build cross-source mappings and serving views for nba_project_zipu.
-- Existing raw.* and clean.* data remain unchanged.
-- Only this script's explicitly named integration tables are refreshed.
\set ON_ERROR_STOP on
\pset border 2
\pset pager off
\encoding UTF8
BEGIN;
SET LOCAL TIME ZONE 'America/New_York';
DO $$ BEGIN
 IF current_database()<>'nba_project_zipu' THEN
  RAISE EXCEPTION 'Expected nba_project_zipu, connected to %',current_database();
 END IF;
END $$;
CREATE SCHEMA IF NOT EXISTS integration;
CREATE SCHEMA IF NOT EXISTS serving;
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

CREATE OR REPLACE FUNCTION integration.normalize_name(x TEXT) RETURNS TEXT IMMUTABLE LANGUAGE sql AS $$
 SELECT regexp_replace(regexp_replace(translate(lower(x), 'ªºÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖÙÚÛÜÝàáâãäåçèéêëìíîïñòóôõöùúûüýÿĀāĂăĄąĆćĈĉĊċČčĎďĒēĔĕĖėĘęĚěĜĝĞğĠġĢģĤĥĨĩĪīĬĭĮįİĴĵĶķĹĺĻļĽľŃńŅņŇňŌōŎŏŐőŔŕŖŗŘřŚśŜŝŞşŠšŢţŤťŨũŪūŬŭŮůŰűŲųŴŵŶŷŸŹźŻżŽžſƠơƯưǍǎǏǐǑǒǓǔǕǖǗǘǙǚǛǜǞǟǠǡǦǧǨǩǪǫǬǭǰǴǵǸǹǺǻȀȁȂȃȄȅȆȇȈȉȊȋȌȍȎȏȐȑȒȓȔȕȖȗȘșȚțȞȟȦȧȨȩȪȫȬȭȮȯȰȱȲȳ', 'aoaaaaaaceeeeiiiinooooouuuuyaaaaaaceeeeiiiinooooouuuuyyaaaaaaccccccccddeeeeeeeeeegggggggghhiiiiiiiiijjkkllllllnnnnnnoooooorrrrrrssssssssttttuuuuuuuuuuuuwwyyyzzzzzzsoouuaaiioouuuuuuuuuuaaaaggkkoooojggnnaaaaaaeeeeiiiioooorrrruuuusstthhaaeeooooooooyy'),
  '(^|[[:space:]])(jr|sr|ii|iii|iv|v)[.]?[[:space:]]*$', ''), '[^a-z0-9]', '', 'g') $$;
-- Explicit nickname equivalences are only accepted with unique identity candidates.
CREATE OR REPLACE FUNCTION integration.player_name_key(x TEXT)
RETURNS TEXT IMMUTABLE LANGUAGE sql AS $$
 SELECT CASE integration.normalize_name(x)
  WHEN 'carltoncarrington' THEN 'bubcarrington'
  WHEN 'nicolasclaxton' THEN 'nicclaxton'
  WHEN 'herbjones' THEN 'herbertjones'
  WHEN 'ronholland' THEN 'ronaldholland'
  WHEN 'vincentwilliams' THEN 'vincewilliams'
  WHEN 'moewagner' THEN 'moritzwagner'
  ELSE integration.normalize_name(x) END $$;

CREATE TABLE IF NOT EXISTS integration.nba_team_map(
 abbr TEXT PRIMARY KEY,team_id BIGINT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS integration.nba_game_catalog(
 game_id BIGINT PRIMARY KEY,game_datetime_est TIMESTAMP,game_date DATE,
 home_team_id BIGINT,away_team_id BIGINT,has_actuals BOOLEAN);
CREATE TABLE IF NOT EXISTS integration.odds_game_map(
 event_id TEXT PRIMARY KEY,nba_game_id BIGINT,candidate_count BIGINT,
 match_status TEXT NOT NULL,has_actuals BOOLEAN NOT NULL);
CREATE TABLE IF NOT EXISTS integration.odds_player_map(
 event_id TEXT,player_key TEXT,source_player_name TEXT,nba_game_id BIGINT,nba_person_id BIGINT,
 game_match_status TEXT,player_match_method TEXT,has_game_record BOOLEAN,
 roster_candidates BIGINT,active_name_candidates BIGINT,all_name_candidates BIGINT,
 prop_rows BIGINT,PRIMARY KEY(event_id,player_key));
CREATE TABLE IF NOT EXISTS integration.injury_map(
 record_key TEXT PRIMARY KEY,nba_game_id BIGINT,nba_person_id BIGINT,
 source_player_id BIGINT,game_candidate_count BIGINT,game_match_status TEXT,
 player_match_method TEXT,active_name_candidates BIGINT,all_name_candidates BIGINT);
CREATE TABLE IF NOT EXISTS integration.quality_log(
 checked_at TIMESTAMPTZ DEFAULT now(),check_name TEXT,issue_count BIGINT,detail TEXT);

TRUNCATE integration.odds_player_map,integration.injury_map,integration.odds_game_map,
 integration.nba_game_catalog,integration.nba_team_map,integration.quality_log;
INSERT INTO integration.nba_team_map SELECT * FROM _team_map;
INSERT INTO integration.nba_game_catalog SELECT * FROM _nba_catalog;
INSERT INTO integration.odds_game_map
SELECT o.event_id,CASE WHEN COUNT(c.game_id)=1 THEN MIN(c.game_id) END,COUNT(c.game_id),
 CASE WHEN COUNT(c.game_id)=0 THEN 'unmatched'
      WHEN COUNT(c.game_id)>1 THEN 'ambiguous'
      WHEN BOOL_OR(c.has_actuals) THEN 'matched_with_actuals'
      ELSE 'matched_schedule_only' END,
 COALESCE(BOOL_OR(c.has_actuals) AND COUNT(c.game_id)=1,FALSE)
FROM clean.odds_games o LEFT JOIN _odds_game_candidates c USING(event_id)
GROUP BY o.event_id;

CREATE TEMP TABLE _roster_names ON COMMIT DROP AS
 SELECT person_id,game_id,integration.player_name_key(player_name) AS name_key
 FROM clean.player_games;
CREATE INDEX ON _roster_names(game_id,name_key);
CREATE TEMP TABLE _active_ids ON COMMIT DROP AS
 SELECT DISTINCT person_id FROM clean.player_games;
CREATE UNIQUE INDEX ON _active_ids(person_id);
CREATE TEMP TABLE _all_player_names ON COMMIT DROP AS
 SELECT DISTINCT p.person_id,integration.player_name_key(p.full_name) AS name_key,
 EXISTS(SELECT 1 FROM _active_ids a WHERE a.person_id=p.person_id) AS is_active
 FROM clean.players p WHERE NULLIF(btrim(p.full_name),'') IS NOT NULL
 UNION
 SELECT DISTINCT pg.person_id,integration.player_name_key(pg.player_name),TRUE
 FROM clean.player_games pg WHERE NULLIF(btrim(pg.player_name),'') IS NOT NULL;
CREATE INDEX ON _all_player_names(name_key);

CREATE TEMP TABLE _source_players ON COMMIT DROP AS
 SELECT event_id,player_key,MIN(player_name) AS source_player_name,
 ARRAY_AGG(DISTINCT integration.player_name_key(player_name))
  || ARRAY[integration.player_name_key(player_key)] AS name_keys,
 COUNT(DISTINCT player_id) AS source_id_count,MIN(player_id) AS source_id,
 COUNT(*) AS prop_rows
 FROM clean.odds_prop_lines GROUP BY event_id,player_key;

CREATE TEMP TABLE _player_candidates ON COMMIT DROP AS
 SELECT s.*,g.nba_game_id,g.match_status AS game_match_status,
 r.roster_count,r.roster_id,n.active_count,n.active_id,n.all_count,n.all_id,
 supplied.person_id AS valid_supplied_id
 FROM _source_players s JOIN integration.odds_game_map g USING(event_id)
 LEFT JOIN LATERAL (
  SELECT COUNT(DISTINCT person_id) AS roster_count,MIN(person_id) AS roster_id
  FROM _roster_names r WHERE r.game_id=g.nba_game_id AND r.name_key=ANY(s.name_keys)
 ) r ON TRUE
 LEFT JOIN LATERAL (
  SELECT COUNT(DISTINCT person_id) FILTER(WHERE is_active) AS active_count,
   MIN(person_id) FILTER(WHERE is_active) AS active_id,
   COUNT(DISTINCT person_id) AS all_count,MIN(person_id) AS all_id
  FROM _all_player_names n WHERE n.name_key=ANY(s.name_keys)
 ) n ON TRUE
 LEFT JOIN clean.players supplied ON supplied.person_id=s.source_id;

INSERT INTO integration.odds_player_map
SELECT c.event_id,c.player_key,c.source_player_name,c.nba_game_id,chosen.person_id,
 c.game_match_status,chosen.method,
 EXISTS(SELECT 1 FROM clean.player_games pg WHERE pg.game_id=c.nba_game_id AND pg.person_id=chosen.person_id),
 c.roster_count,c.active_count,c.all_count,c.prop_rows
FROM _player_candidates c
CROSS JOIN LATERAL (
 SELECT
 CASE WHEN c.source_id_count>1 THEN NULL
      WHEN c.valid_supplied_id IS NOT NULL AND c.roster_count=1 AND c.valid_supplied_id<>c.roster_id THEN NULL
      WHEN c.source_id_count=1 AND c.valid_supplied_id IS NOT NULL THEN c.valid_supplied_id
      WHEN c.roster_count=1 THEN c.roster_id
      WHEN c.roster_count>1 THEN NULL
      WHEN c.active_count=1 THEN c.active_id
      WHEN c.active_count>1 THEN NULL
      WHEN c.all_count=1 THEN c.all_id END AS person_id,
 CASE WHEN c.source_id_count>1 THEN 'conflicting_supplied_ids'
      WHEN c.valid_supplied_id IS NOT NULL AND c.roster_count=1 AND c.valid_supplied_id<>c.roster_id THEN 'supplied_id_name_conflict'
      WHEN c.source_id_count=1 AND c.valid_supplied_id IS NOT NULL THEN 'supplied_id'
      WHEN c.roster_count=1 THEN 'game_roster_name_or_listed_alias'
      WHEN c.roster_count>1 THEN 'ambiguous_game_roster_name'
      WHEN c.active_count=1 THEN 'unique_active_name'
      WHEN c.active_count>1 THEN 'ambiguous_active_name'
      WHEN c.all_count=1 THEN 'unique_global_name'
      WHEN c.all_count>1 THEN 'ambiguous_global_name'
      ELSE 'unmatched_name' END AS method
) chosen;

CREATE TEMP TABLE _injury_game_candidates ON COMMIT DROP AS
 SELECT i.record_key,n.game_id,n.has_actuals,
 COUNT(*) OVER(PARTITION BY i.record_key) AS candidate_count
 FROM clean.injury_reports i
 JOIN _team_map a ON a.abbr=split_part(i.matchup,'@',1)
 JOIN _team_map h ON h.abbr=split_part(i.matchup,'@',2)
 JOIN _nba_catalog n ON n.game_date=i.game_date AND n.home_team_id=h.team_id AND n.away_team_id=a.team_id;

CREATE TEMP TABLE _injury_candidates ON COMMIT DROP AS
 SELECT i.*,g.game_count,g.game_id AS nba_game_id,g.has_actuals,
 supplied.person_id AS valid_supplied_id,n.active_count,n.active_id,n.all_count,n.all_id
 FROM clean.injury_reports i
 LEFT JOIN LATERAL(
  SELECT COUNT(*) AS game_count,MIN(game_id) AS game_id,BOOL_OR(has_actuals) AS has_actuals
  FROM _injury_game_candidates g WHERE g.record_key=i.record_key
 ) g ON TRUE
 LEFT JOIN clean.players supplied ON supplied.person_id=i.player_id
 LEFT JOIN LATERAL(
  SELECT COUNT(DISTINCT person_id) FILTER(WHERE is_active) AS active_count,
   MIN(person_id) FILTER(WHERE is_active) AS active_id,
   COUNT(DISTINCT person_id) AS all_count,MIN(person_id) AS all_id
  FROM _all_player_names p
  WHERE p.name_key=integration.player_name_key(
   CASE WHEN position(',' IN i.player_name)>0
    THEN btrim(split_part(i.player_name,',',2))||' '||btrim(split_part(i.player_name,',',1))
    ELSE i.player_name END)
 ) n ON TRUE;

INSERT INTO integration.injury_map
SELECT record_key,CASE WHEN game_count=1 THEN nba_game_id END,
 CASE WHEN valid_supplied_id IS NOT NULL THEN valid_supplied_id
      WHEN active_count=1 THEN active_id WHEN active_count>1 THEN NULL
      WHEN all_count=1 THEN all_id END,
 player_id,game_count,
 CASE WHEN game_count=0 THEN 'unmatched' WHEN game_count>1 THEN 'ambiguous'
      WHEN has_actuals THEN 'matched_with_actuals' ELSE 'matched_schedule_only' END,
 CASE WHEN valid_supplied_id IS NOT NULL THEN 'supplied_id'
      WHEN active_count=1 THEN 'unique_active_name'
      WHEN active_count>1 THEN 'ambiguous_active_name'
      WHEN all_count=1 THEN 'unique_global_name'
      WHEN all_count>1 THEN 'ambiguous_global_name' ELSE 'unmatched_name' END,
 active_count,all_count
FROM _injury_candidates;

CREATE INDEX IF NOT EXISTS injury_map_nba_game_player_idx ON integration.injury_map(nba_game_id,nba_person_id);
CREATE INDEX IF NOT EXISTS odds_player_map_nba_game_player_idx ON integration.odds_player_map(nba_game_id,nba_person_id);

CREATE OR REPLACE VIEW serving.injury_context AS
 SELECT i.*,m.nba_game_id,m.nba_person_id,m.game_match_status,m.player_match_method
 FROM clean.injury_reports i LEFT JOIN integration.injury_map m USING(record_key);

-- Descriptive player-game facts: absent injury reports remain NULL.
CREATE OR REPLACE VIEW serving.player_game_context AS
 SELECT pg.*,g.game_datetime_est,g.season,g.game_type,
 inj.current_status AS injury_status,inj.reason AS injury_reason,
 inj.report_timestamp AS injury_report_timestamp,inj.source_url AS injury_source_url,
 (inj.record_key IS NOT NULL) AS has_injury_report
 FROM clean.player_games pg JOIN clean.games g USING(game_id)
 LEFT JOIN LATERAL(
  SELECT i.current_status,i.reason,i.report_timestamp,i.source_url,i.record_key
  FROM integration.injury_map m JOIN clean.injury_reports i USING(record_key)
  WHERE m.nba_game_id=pg.game_id AND m.nba_person_id=pg.person_id
   AND i.report_timestamp<i.tipoff_et
  ORDER BY i.report_timestamp DESC,i.record_key LIMIT 1
 ) inj ON TRUE;

-- Every original prop remains. A snapshot only receives injury information
-- that was already available at that snapshot, before both listed start times.
CREATE OR REPLACE VIEW serving.odds_points_outcomes AS
 WITH joined AS(
  SELECT p.*,g.commence_time AS listed_commence_time,
   m.nba_game_id,m.nba_person_id,m.game_match_status,m.player_match_method,
   m.has_game_record,g2.season AS nba_season,g2.game_type AS nba_game_type,
   pg.played AS player_played,
   CASE WHEN pg.played THEN pg.points END AS actual_points,
   (p.commence_time IS DISTINCT FROM g.commence_time) AS source_tipoff_conflict,
   (p.game_date=g.game_date AND p.home_team=g.home_team AND p.away_team=g.away_team) AS source_game_fields_agree,
   (p.snapshot_time<LEAST(p.commence_time,g.commence_time)
    AND p.market_last_update<LEAST(p.commence_time,g.commence_time)) AS pregame_under_both_listed_times,
   inj.current_status AS injury_status_at_snapshot,
   inj.reason AS injury_reason_at_snapshot,
   inj.report_timestamp AS injury_report_timestamp,
   inj.source_url AS injury_source_url,
   (inj.record_key IS NOT NULL) AS has_injury_report_at_snapshot
  FROM clean.odds_prop_lines p
  LEFT JOIN clean.odds_games g USING(event_id)
  LEFT JOIN integration.odds_player_map m USING(event_id,player_key)
  LEFT JOIN clean.games g2 ON g2.game_id=m.nba_game_id
  LEFT JOIN clean.player_games pg ON pg.game_id=m.nba_game_id AND pg.person_id=m.nba_person_id
  LEFT JOIN LATERAL(
   SELECT i.current_status,i.reason,i.report_timestamp,i.source_url,i.record_key
   FROM integration.injury_map im JOIN clean.injury_reports i USING(record_key)
   WHERE im.nba_game_id=m.nba_game_id AND im.nba_person_id=m.nba_person_id
    AND i.report_timestamp<=p.snapshot_time
    AND i.report_timestamp<LEAST(p.commence_time,g.commence_time,i.tipoff_et)
   ORDER BY i.report_timestamp DESC,i.record_key LIMIT 1
  ) inj ON TRUE
 )
 SELECT joined.*,
  CASE WHEN actual_points IS NOT NULL THEN actual_points-line END AS points_minus_line,
  CASE WHEN nba_game_id IS NULL THEN 'unmatched_game'
       WHEN nba_person_id IS NULL THEN 'unmatched_player'
       WHEN NOT COALESCE(has_game_record,FALSE) THEN 'no_player_game_record'
       WHEN player_played IS FALSE THEN 'did_not_play'
       WHEN actual_points IS NULL OR line IS NULL THEN 'missing_points_or_line'
       WHEN actual_points>line THEN 'above_line'
       WHEN actual_points<line THEN 'below_line' ELSE 'equal_to_line' END AS points_outcome,
  COALESCE(market='points' AND actual_points IS NOT NULL AND line IS NOT NULL
   AND source_game_fields_agree AND NOT source_tipoff_conflict
   AND pregame_under_both_listed_times
   AND NOT COALESCE(is_stale,TRUE) AND NOT COALESCE(is_odd_vig,TRUE)
   AND NOT COALESCE(is_one_sided,TRUE),FALSE) AS eligible_for_conservative_evaluation
 FROM joined;

CREATE OR REPLACE VIEW serving.odds_points_evaluation AS
 SELECT * FROM serving.odds_points_outcomes WHERE eligible_for_conservative_evaluation;
CREATE OR REPLACE VIEW serving.odds_unresolved AS
 SELECT * FROM serving.odds_points_outcomes
 WHERE nba_game_id IS NULL OR nba_person_id IS NULL OR NOT COALESCE(has_game_record,FALSE);

INSERT INTO integration.quality_log(check_name,issue_count,detail)
SELECT 'unmatched_or_ambiguous_odds_games',COUNT(*),'Retained with NULL NBA game ID; not forced to a candidate.'
 FROM integration.odds_game_map WHERE nba_game_id IS NULL
UNION ALL
SELECT 'odds_players_without_unique_identity',COUNT(*),'Retained; no fuzzy match or arbitrary minimum ID.'
 FROM integration.odds_player_map WHERE nba_person_id IS NULL
UNION ALL
SELECT 'injuries_without_unique_identity',COUNT(*),'Retained as missing/ambiguous; not labelled healthy.'
 FROM integration.injury_map WHERE nba_person_id IS NULL
UNION ALL
SELECT 'source_tipoff_conflict_prop_rows',COUNT(*),'Both times retained; excluded from conservative evaluation.'
 FROM serving.odds_points_outcomes WHERE source_tipoff_conflict
UNION ALL
SELECT 'props_without_snapshot_time_injury',COUNT(*),'NULL means no matched report available by this snapshot.'
 FROM serving.odds_points_outcomes WHERE NOT has_injury_report_at_snapshot;

DO $$
BEGIN
 IF (SELECT COUNT(*) FROM integration.nba_team_map)<>30 THEN
  RAISE EXCEPTION 'Expected mappings for all 30 NBA teams.';
 END IF;
 IF (SELECT COUNT(*) FROM integration.odds_game_map)<>(SELECT COUNT(*) FROM clean.odds_games)
  OR (SELECT COALESCE(SUM(prop_rows),0) FROM integration.odds_player_map)<>(SELECT COUNT(*) FROM clean.odds_prop_lines)
  OR (SELECT COUNT(*) FROM integration.injury_map)<>(SELECT COUNT(*) FROM clean.injury_reports) THEN
  RAISE EXCEPTION 'A source record/group was lost or duplicated during mapping.';
 END IF;
 IF (SELECT COUNT(*) FROM serving.odds_points_outcomes)<>(SELECT COUNT(*) FROM clean.odds_prop_lines)
  OR (SELECT COUNT(*) FROM serving.player_game_context)<>(SELECT COUNT(*) FROM clean.player_games)
  OR (SELECT COUNT(*) FROM serving.injury_context)<>(SELECT COUNT(*) FROM clean.injury_reports) THEN
  RAISE EXCEPTION 'Serving views changed source row counts.';
 END IF;
 IF EXISTS(SELECT 1 FROM serving.odds_points_evaluation
  WHERE injury_report_timestamp>snapshot_time OR injury_report_timestamp>=commence_time
     OR injury_report_timestamp>=listed_commence_time) THEN
  RAISE EXCEPTION 'An evaluation row includes future injury information.';
 END IF;
END $$;
COMMIT;

\echo '=== Integration committed: full serving row counts ==='
SELECT 'serving.player_game_context' AS dataset,COUNT(*) AS rows FROM serving.player_game_context
UNION ALL SELECT 'serving.injury_context',COUNT(*) FROM serving.injury_context
UNION ALL SELECT 'serving.odds_points_outcomes',COUNT(*) FROM serving.odds_points_outcomes
UNION ALL SELECT 'serving.odds_points_evaluation',COUNT(*) FROM serving.odds_points_evaluation;
\echo '=== Odds game mapping ==='
SELECT match_status,COUNT(*) AS games FROM integration.odds_game_map GROUP BY match_status ORDER BY 1;
\echo '=== Odds player identity mapping and actual-record availability ==='
SELECT player_match_method,has_game_record,COUNT(*) AS player_game_names,SUM(prop_rows) AS prop_rows
FROM integration.odds_player_map GROUP BY 1,2 ORDER BY prop_rows DESC;
\echo '=== Outcome availability: DNP is not treated as zero-point performance ==='
SELECT points_outcome,COUNT(*) AS prop_rows FROM serving.odds_points_outcomes GROUP BY 1 ORDER BY 2 DESC;
\echo '=== Injury identities and games ==='
SELECT game_match_status,player_match_method,COUNT(*) AS injury_rows
FROM integration.injury_map GROUP BY 1,2 ORDER BY 1,2;
\echo '=== Injury rows whose player identity remains unresolved ==='
SELECT i.player_name,COUNT(*) AS rows,m.player_match_method
FROM clean.injury_reports i JOIN integration.injury_map m USING(record_key)
WHERE m.nba_person_id IS NULL GROUP BY 1,3 ORDER BY 1;
\echo '=== Timing/quality flags (categories may overlap) ==='
SELECT COUNT(*) FILTER(WHERE source_tipoff_conflict) AS tipoff_conflict,
 COUNT(*) FILTER(WHERE NOT COALESCE(pregame_under_both_listed_times,FALSE)) AS fails_conservative_pregame_check,
 COUNT(*) FILTER(WHERE is_one_sided) AS one_sided,
 COUNT(*) FILTER(WHERE has_injury_report_at_snapshot) AS with_asof_injury,
 COUNT(*) FILTER(WHERE eligible_for_conservative_evaluation) AS eligible_props
FROM serving.odds_points_outcomes;
\echo '=== Integration quality log ==='
SELECT check_name,issue_count,detail FROM integration.quality_log ORDER BY check_name;
\echo '=== Remaining unmatched odds names in games with box scores ==='
SELECT m.source_player_name,m.player_match_method,COUNT(*) AS player_games,SUM(m.prop_rows) AS prop_rows
FROM integration.odds_player_map m JOIN integration.odds_game_map g USING(event_id)
WHERE g.has_actuals AND NOT m.has_game_record
GROUP BY 1,2 ORDER BY prop_rows DESC LIMIT 25;
\echo '=== Example rows combining all three sources, if as-of reports overlap ==='
SELECT player_name,nba_game_id,nba_person_id,game_date,bookmaker,line,actual_points,
 injury_status_at_snapshot,snapshot_time,injury_report_timestamp,points_outcome
FROM serving.odds_points_evaluation WHERE has_injury_report_at_snapshot
ORDER BY game_date DESC,player_name LIMIT 8;
\echo '=== Source tables remain unchanged ==='
SELECT 'clean.games' AS table_name,COUNT(*) AS rows FROM clean.games
UNION ALL SELECT 'clean.player_games',COUNT(*) FROM clean.player_games
UNION ALL SELECT 'clean.injury_reports',COUNT(*) FROM clean.injury_reports
UNION ALL SELECT 'clean.odds_prop_lines',COUNT(*) FROM clean.odds_prop_lines;
