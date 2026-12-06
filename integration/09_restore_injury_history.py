"""Restore official-report history so injury joins can respect odds snapshot times.

Uses the supplied injury_reports_raw.csv. Fills repeated PDF context only within
one source report; keeps all original raw/clean tables unchanged. Records without
a named player remain in the original raw table and are counted separately.
Requires psycopg2-binary. Run after 08_build_integration.sql.
"""
import argparse
import csv
import getpass
import hashlib
import io
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import psycopg2

TEAM_CODES={
 'Atlanta Hawks':'ATL','Boston Celtics':'BOS','Brooklyn Nets':'BKN',
 'Charlotte Hornets':'CHA','Chicago Bulls':'CHI','Cleveland Cavaliers':'CLE',
 'Dallas Mavericks':'DAL','Denver Nuggets':'DEN','Detroit Pistons':'DET',
 'Golden State Warriors':'GSW','Houston Rockets':'HOU','Indiana Pacers':'IND',
 'LA Clippers':'LAC','Los Angeles Clippers':'LAC','Los Angeles Lakers':'LAL',
 'Memphis Grizzlies':'MEM','Miami Heat':'MIA','Milwaukee Bucks':'MIL',
 'Minnesota Timberwolves':'MIN','New Orleans Pelicans':'NOP','New York Knicks':'NYK',
 'Oklahoma City Thunder':'OKC','Orlando Magic':'ORL','Philadelphia 76ers':'PHI',
 'Phoenix Suns':'PHX','Portland Trail Blazers':'POR','Sacramento Kings':'SAC',
 'San Antonio Spurs':'SAS','Toronto Raptors':'TOR','Utah Jazz':'UTA','Washington Wizards':'WAS',
}
HISTORY_COLUMNS=[
 'record_key','game_date','game_time_source','matchup','team','player_name',
 'current_status','reason','report_timestamp','source_url','page_number','row_number',
 'context_filled','continuation_record_keys',
]


def reconstruct(path):
    with path.open(encoding='utf-8-sig',newline='') as source:
        raw=list(csv.DictReader(source))
    groups=defaultdict(list)
    for row in raw:
        groups[(row['source_url'],row['report_timestamp'])].append(row)
    history=[]
    counts=Counter()
    for (url,timestamp), rows in groups.items():
        report_time=datetime.fromisoformat(timestamp)
        if report_time.utcoffset() is None:
            raise ValueError('Report timestamp has no timezone: '+timestamp)
        date=matchup=team=game_time=None
        previous=None
        for row in sorted(rows,key=lambda r:(int(r['page_number']),int(r['row_number']))):
            if row['game_date'].strip():
                date_text=row['game_date'].strip()
                new_date=datetime.strptime(date_text,'%m/%d/%Y').date().isoformat()
                if new_date!=date:
                    date=new_date;matchup=team=game_time=None;previous=None
            if row['matchup'].strip() and row['matchup'].strip()!=matchup:
                matchup=row['matchup'].strip();team=game_time=None;previous=None
            if row['game_time'].strip():game_time=row['game_time'].strip()
            if row['team'].strip():
                if team!=row['team'].strip():previous=None
                team=row['team'].strip()
            if not row['player_name'].strip():
                counts['source_rows_without_named_player']+=1
                reason=row['reason'].strip()
                if 'NOT YET SUBMITTED' in reason.upper():
                    counts['not_yet_submitted_rows']+=1;previous=None
                elif previous is not None and reason and not any(row[k].strip() for k in ['game_date','game_time','matchup','team','current_status']):
                    previous['reason']=(previous['reason']+' '+reason).strip()
                    previous['continuation_record_keys'].append(row['record_key'])
                    counts['reason_continuation_rows']+=1
                else:
                    counts['other_source_only_rows']+=1;previous=None
                continue
            if not all([date,matchup,team]):
                raise ValueError('Unresolved PDF context at '+url+' row '+row['row_number'])
            codes=matchup.split('@')
            if len(codes)!=2 or TEAM_CODES.get(team) not in codes:
                raise ValueError('Team/matchup context disagrees: '+str((date,matchup,team)))
            if row['current_status'] not in {'Out','Available','Questionable','Probable','Doubtful'}:
                raise ValueError('Unexpected player status: '+row['current_status'])
            filled=any(not row[k].strip() for k in ['game_date','game_time','matchup','team'])
            previous={
                'record_key':row['record_key'],'game_date':date,'game_time_source':game_time,
                'matchup':matchup,'team':team,'player_name':row['player_name'].strip(),
                'current_status':row['current_status'],'reason':row['reason'].strip(),
                'report_timestamp':timestamp,'source_url':url,
                'page_number':int(row['page_number']),'row_number':int(row['row_number']),
                'context_filled':filled,'continuation_record_keys':[],
            }
            history.append(previous)
    if len({r['record_key'] for r in history})!=len(history):
        raise ValueError('Duplicate source record keys in reconstructed history')
    stats={'raw_rows':len(raw),'report_documents':len(groups),'history_player_rows':len(history),
           'game_date_min':min(r['game_date'] for r in history),
           'game_date_max':max(r['game_date'] for r in history),
           'context_filled_player_rows':sum(r['context_filled'] for r in history),
           **dict(counts)}
    return history,stats


PREPARE_SQL=r'''
CREATE TABLE IF NOT EXISTS integration.injury_history(
 record_key TEXT PRIMARY KEY,game_date DATE,game_time_source TEXT,matchup TEXT,
 team TEXT,player_name TEXT,current_status TEXT,reason TEXT,report_timestamp TIMESTAMPTZ,
 source_url TEXT,page_number INTEGER,row_number INTEGER,context_filled BOOLEAN,
 continuation_record_keys JSONB,nba_game_id BIGINT,nba_person_id BIGINT,
 tipoff_et TIMESTAMPTZ,game_match_status TEXT,player_match_method TEXT
);
LOCK TABLE integration.injury_history IN SHARE ROW EXCLUSIVE MODE;
TRUNCATE integration.injury_history;
'''

MAP_SQL=r'''
CREATE TEMP TABLE _history_candidates ON COMMIT DROP AS
SELECT i.record_key,g.candidate_count,g.game_id,
 known.ids AS known_ids,known.person_id AS known_id,
 roster.ids AS roster_ids,roster.person_id AS roster_id,
 names.active_ids,names.active_id,names.all_ids,names.all_id,
 tip.times AS tipoff_count,tip.tipoff_et
FROM integration.injury_history i
LEFT JOIN LATERAL(
 SELECT COUNT(*) AS candidate_count,MIN(n.game_id) AS game_id
 FROM integration.nba_game_catalog n
 JOIN integration.nba_team_map h ON h.team_id=n.home_team_id
 JOIN integration.nba_team_map a ON a.team_id=n.away_team_id
 WHERE n.game_date=i.game_date AND a.abbr=split_part(i.matchup,'@',1)
  AND h.abbr=split_part(i.matchup,'@',2)
) g ON TRUE
LEFT JOIN LATERAL(
 SELECT COUNT(DISTINCT m.nba_person_id) AS ids,MIN(m.nba_person_id) AS person_id
 FROM integration.injury_map m JOIN clean.injury_reports c USING(record_key)
 WHERE m.nba_game_id=g.game_id AND c.team=i.team
  AND integration.player_name_key(c.player_name)=integration.player_name_key(i.player_name)
) known ON TRUE
LEFT JOIN LATERAL(
 SELECT COUNT(DISTINCT pg.person_id) AS ids,MIN(pg.person_id) AS person_id
 FROM clean.player_games pg WHERE pg.game_id=g.game_id
 AND integration.player_name_key(pg.player_name)=integration.player_name_key(
  CASE WHEN position(',' IN i.player_name)>0
  THEN btrim(split_part(i.player_name,',',2))||' '||btrim(split_part(i.player_name,',',1)) ELSE i.player_name END)
) roster ON TRUE
LEFT JOIN LATERAL(
 SELECT COUNT(DISTINCT person_id) FILTER(WHERE is_active) AS active_ids,
 MIN(person_id) FILTER(WHERE is_active) AS active_id,
 COUNT(DISTINCT person_id) AS all_ids,MIN(person_id) AS all_id
 FROM _history_player_lookup p WHERE p.name_key=integration.player_name_key(
  CASE WHEN position(',' IN i.player_name)>0
  THEN btrim(split_part(i.player_name,',',2))||' '||btrim(split_part(i.player_name,',',1)) ELSE i.player_name END)
) names ON TRUE
LEFT JOIN LATERAL(
 SELECT COUNT(DISTINCT tipoff_et) AS times,MIN(tipoff_et) AS tipoff_et
 FROM clean.injury_reports c WHERE c.game_date=i.game_date AND c.matchup=i.matchup
) tip ON TRUE;

UPDATE integration.injury_history i SET
 nba_game_id=CASE WHEN c.candidate_count=1 THEN c.game_id END,
 nba_person_id=CASE
  WHEN c.known_ids=1 THEN c.known_id WHEN c.known_ids>1 THEN NULL
  WHEN c.roster_ids=1 THEN c.roster_id WHEN c.roster_ids>1 THEN NULL
  WHEN c.active_ids=1 THEN c.active_id WHEN c.active_ids>1 THEN NULL
  WHEN c.all_ids=1 THEN c.all_id END,
 tipoff_et=CASE WHEN c.tipoff_count=1 THEN c.tipoff_et END,
 game_match_status=CASE WHEN c.candidate_count=1 THEN 'matched' WHEN c.candidate_count>1 THEN 'ambiguous' ELSE 'unmatched' END,
 player_match_method=CASE
  WHEN c.known_ids=1 THEN 'existing_injury_identity' WHEN c.known_ids>1 THEN 'ambiguous_existing_identity'
  WHEN c.roster_ids=1 THEN 'game_roster_name' WHEN c.roster_ids>1 THEN 'ambiguous_roster_name'
  WHEN c.active_ids=1 THEN 'unique_active_name' WHEN c.active_ids>1 THEN 'ambiguous_active_name'
  WHEN c.all_ids=1 THEN 'unique_global_name' WHEN c.all_ids>1 THEN 'ambiguous_global_name' ELSE 'unmatched_name' END
FROM _history_candidates c WHERE c.record_key=i.record_key;
CREATE INDEX IF NOT EXISTS injury_history_asof_idx
 ON integration.injury_history(nba_game_id,nba_person_id,report_timestamp DESC);
CREATE OR REPLACE VIEW serving.injury_history AS SELECT * FROM integration.injury_history;
'''

VIEW_SQL = "CREATE OR REPLACE VIEW serving.player_game_context AS\n SELECT pg.*,g.game_datetime_est,g.season,g.game_type,\n inj.current_status AS injury_status,inj.reason AS injury_reason,\n inj.report_timestamp AS injury_report_timestamp,inj.source_url AS injury_source_url,\n (inj.record_key IS NOT NULL) AS has_injury_report\n FROM clean.player_games pg JOIN clean.games g USING(game_id)\n LEFT JOIN LATERAL(\n  SELECT i.current_status,i.reason,i.report_timestamp,i.source_url,i.record_key\n  FROM integration.injury_history i\n  WHERE i.nba_game_id=pg.game_id AND i.nba_person_id=pg.person_id\n   AND i.report_timestamp<COALESCE(i.tipoff_et,(g.game_datetime_est AT TIME ZONE 'America/New_York'))\n  ORDER BY i.report_timestamp DESC,i.record_key LIMIT 1\n ) inj ON TRUE;\n\n-- Every original prop remains. A snapshot only receives injury information\n-- that was already available at that snapshot, before both listed start times.\nCREATE OR REPLACE VIEW serving.odds_points_outcomes AS\n WITH joined AS(\n  SELECT p.*,g.commence_time AS listed_commence_time,\n   m.nba_game_id,m.nba_person_id,m.game_match_status,m.player_match_method,\n   m.has_game_record,g2.season AS nba_season,g2.game_type AS nba_game_type,\n   pg.played AS player_played,\n   CASE WHEN pg.played THEN pg.points END AS actual_points,\n   (p.commence_time IS DISTINCT FROM g.commence_time) AS source_tipoff_conflict,\n   (p.game_date=g.game_date AND p.home_team=g.home_team AND p.away_team=g.away_team) AS source_game_fields_agree,\n   (p.snapshot_time<LEAST(p.commence_time,g.commence_time)\n    AND p.market_last_update<LEAST(p.commence_time,g.commence_time)) AS pregame_under_both_listed_times,\n   inj.current_status AS injury_status_at_snapshot,\n   inj.reason AS injury_reason_at_snapshot,\n   inj.report_timestamp AS injury_report_timestamp,\n   inj.source_url AS injury_source_url,\n   (inj.record_key IS NOT NULL) AS has_injury_report_at_snapshot\n  FROM clean.odds_prop_lines p\n  LEFT JOIN clean.odds_games g USING(event_id)\n  LEFT JOIN integration.odds_player_map m USING(event_id,player_key)\n  LEFT JOIN clean.games g2 ON g2.game_id=m.nba_game_id\n  LEFT JOIN clean.player_games pg ON pg.game_id=m.nba_game_id AND pg.person_id=m.nba_person_id\n  LEFT JOIN LATERAL(\n   SELECT i.current_status,i.reason,i.report_timestamp,i.source_url,i.record_key\n   FROM integration.injury_history i\n   WHERE i.nba_game_id=m.nba_game_id AND i.nba_person_id=m.nba_person_id\n    AND i.report_timestamp<=p.snapshot_time\n    AND i.report_timestamp<LEAST(p.commence_time,g.commence_time,i.tipoff_et)\n   ORDER BY i.report_timestamp DESC,i.record_key LIMIT 1\n  ) inj ON TRUE\n )\n SELECT joined.*,\n  CASE WHEN actual_points IS NOT NULL THEN actual_points-line END AS points_minus_line,\n  CASE WHEN nba_game_id IS NULL THEN 'unmatched_game'\n       WHEN nba_person_id IS NULL THEN 'unmatched_player'\n       WHEN NOT COALESCE(has_game_record,FALSE) THEN 'no_player_game_record'\n       WHEN player_played IS FALSE THEN 'did_not_play'\n       WHEN actual_points IS NULL OR line IS NULL THEN 'missing_points_or_line'\n       WHEN actual_points>line THEN 'above_line'\n       WHEN actual_points<line THEN 'below_line' ELSE 'equal_to_line' END AS points_outcome,\n  COALESCE(market='points' AND actual_points IS NOT NULL AND line IS NOT NULL\n   AND source_game_fields_agree AND NOT source_tipoff_conflict\n   AND pregame_under_both_listed_times\n   AND NOT COALESCE(is_stale,TRUE) AND NOT COALESCE(is_odd_vig,TRUE)\n   AND NOT COALESCE(is_one_sided,TRUE),FALSE) AS eligible_for_conservative_evaluation\n FROM joined;\n\n"


def query(cur,statement):
    cur.execute(statement)
    return [dict(zip([c.name for c in cur.description],row)) for row in cur.fetchall()]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',help='Folder containing injury_reports_raw.csv')
    parser.add_argument('--host',required=True)
    args=parser.parse_args()
    folder=Path(args.folder).expanduser().resolve()
    report_path=folder/'09_injury_history_results.json'
    report={'status':'not_started','notes':[
      'Original raw.* and clean.* tables and the original 547-row injury CSV are unchanged.',
      'PDF grouping columns are filled only within each original source report.',
      'Multiple source-report snapshots are preserved; no future status is filled backwards.',
      'Unnamed rows remain in raw and are counted separately from player history.',
      '08_build_integration.sql resets the serving definitions; run this step after it.',
    ]}
    try:
        source=folder/'injury_reports_raw.csv'
        history,stats=reconstruct(source)
        report['reconstruction']=stats
        report['raw_csv_sha256']=hashlib.sha256(source.read_bytes()).hexdigest()
        print('Reconstructed '+str(len(history))+' player-report records from '+str(stats['report_documents'])+' reports.',flush=True)
        password=getpass.getpass('PostgreSQL password (input hidden): ')
        with psycopg2.connect(host=args.host,port=5432,dbname='nba_project_zipu',
                              user='postgres',password=password,connect_timeout=20) as conn:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL TIME ZONE 'America/New_York'")
                report['before']=query(cur,'''SELECT COUNT(*) AS prop_rows,
                  COUNT(*) FILTER(WHERE has_injury_report_at_snapshot) AS with_asof_injury
                  FROM serving.odds_points_outcomes''')
                cur.execute(PREPARE_SQL)
                buffer=io.StringIO(newline='')
                writer=csv.writer(buffer)
                for row in history:
                    writer.writerow([json.dumps(row[c]) if c=='continuation_record_keys' else row[c] for c in HISTORY_COLUMNS])
                buffer.seek(0)
                cur.copy_expert('COPY integration.injury_history ('+', '.join(HISTORY_COLUMNS)+') FROM STDIN WITH (FORMAT csv)',buffer)
                cur.execute('SELECT COUNT(*) FROM integration.injury_history')
                if cur.fetchone()[0]!=len(history):raise ValueError('History COPY row count mismatch')
                cur.execute('''CREATE TEMP TABLE _history_player_lookup ON COMMIT DROP AS
                  SELECT DISTINCT p.person_id,integration.player_name_key(p.full_name) AS name_key,
                    EXISTS(SELECT 1 FROM clean.player_games pg WHERE pg.person_id=p.person_id) AS is_active
                  FROM clean.players p WHERE NULLIF(btrim(p.full_name),'') IS NOT NULL
                  UNION SELECT DISTINCT person_id,integration.player_name_key(player_name),TRUE FROM clean.player_games;
                  CREATE INDEX ON _history_player_lookup(name_key);''')
                cur.execute(MAP_SQL)
                cur.execute(VIEW_SQL)
                report['history_mapping']=query(cur,'''SELECT game_match_status,player_match_method,COUNT(*) AS rows
                  FROM integration.injury_history GROUP BY 1,2 ORDER BY 1,2''')
                report['history_timing']=query(cur,'''SELECT COUNT(*) AS history_rows,
                  COUNT(*) FILTER(WHERE tipoff_et IS NOT NULL AND report_timestamp>=tipoff_et) AS at_or_after_known_tipoff,
                  COUNT(*) FILTER(WHERE tipoff_et IS NULL) AS rows_without_independent_tipoff,
                  COUNT(*) FILTER(WHERE nba_game_id IS NULL) AS missing_nba_game_id,
                  COUNT(*) FILTER(WHERE nba_person_id IS NULL) AS missing_nba_person_id
                  FROM integration.injury_history''')
                report['after']=query(cur,'''SELECT COUNT(*) AS prop_rows,
                  COUNT(*) FILTER(WHERE has_injury_report_at_snapshot) AS with_asof_injury,
                  COUNT(*) FILTER(WHERE eligible_for_conservative_evaluation) AS evaluation_rows,
                  COUNT(*) FILTER(WHERE eligible_for_conservative_evaluation AND has_injury_report_at_snapshot) AS evaluation_rows_with_all_three_sources,
                  COUNT(*) FILTER(WHERE has_injury_report_at_snapshot AND injury_report_timestamp>snapshot_time) AS future_injury_leaks
                  FROM serving.odds_points_outcomes''')
                report['source_and_serving_counts']=query(cur,'''SELECT 'clean.player_games' AS dataset,COUNT(*) AS rows FROM clean.player_games
                  UNION ALL SELECT 'clean.injury_reports',COUNT(*) FROM clean.injury_reports
                  UNION ALL SELECT 'clean.odds_prop_lines',COUNT(*) FROM clean.odds_prop_lines
                  UNION ALL SELECT 'serving.player_game_context',COUNT(*) FROM serving.player_game_context
                  UNION ALL SELECT 'serving.injury_context',COUNT(*) FROM serving.injury_context
                  UNION ALL SELECT 'serving.injury_history',COUNT(*) FROM serving.injury_history
                  UNION ALL SELECT 'serving.odds_points_outcomes',COUNT(*) FROM serving.odds_points_outcomes''')
                cur.execute('SELECT COUNT(*) FROM clean.odds_prop_lines')
                expected_props=cur.fetchone()[0]
                cur.execute('SELECT COUNT(*) FROM clean.player_games')
                expected_players=cur.fetchone()[0]
                cur.execute('SELECT COUNT(*) FROM serving.player_game_context')
                if report['after'][0]['prop_rows']!=expected_props or cur.fetchone()[0]!=expected_players:
                    raise ValueError('Serving row counts changed during the history update')
                if report['after'][0]['future_injury_leaks']:
                    raise ValueError('As-of cutoff failure: future injury information was attached')
                cur.execute("DELETE FROM integration.quality_log WHERE check_name IN ('props_without_snapshot_time_injury','restored_player_report_history_rows')")
                cur.execute('''INSERT INTO integration.quality_log(check_name,issue_count,detail)
                  SELECT 'props_without_snapshot_time_injury',COUNT(*),'No matching report known by this snapshot; retain NULL.'
                    FROM serving.odds_points_outcomes WHERE NOT has_injury_report_at_snapshot
                  UNION ALL SELECT 'restored_player_report_history_rows',COUNT(*),
                    'Earlier official-report snapshots reconstructed from preserved raw CSV; source lineage retained.'
                    FROM integration.injury_history''')
                report['examples']=query(cur,'''SELECT player_name,game_date,bookmaker,line,actual_points,
                  injury_status_at_snapshot,snapshot_time,injury_report_timestamp,points_outcome
                  FROM serving.odds_points_evaluation WHERE has_injury_report_at_snapshot
                  ORDER BY game_date DESC,player_name LIMIT 8''')
        report['status']='committed'
    except Exception as error:
        report['status']='failed';report['error']=str(error)
        report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
        print('History update failed: '+str(error),file=sys.stderr)
        print('Report: '+str(report_path),file=sys.stderr)
        return 1
    report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
    print('COMMIT: injury history and as-of views updated.')
    print(json.dumps(report['after'],indent=2,default=str))
    print('Report: '+str(report_path))
    return 0


if __name__=='__main__':
    sys.exit(main())
