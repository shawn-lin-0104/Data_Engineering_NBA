"""Import a teammate's delivered odds CSV exports into nba_project_zipu.

These are received exports, not the original API JSON. Both the unchanged CSV
values and typed tables are retained. Original API storage is a separate source.
Existing Kaggle/injury tables are not changed. Different existing odds contents
cause rollback; identical contents are retained without adding duplicate rows.
Requires: psycopg2-binary (already used by 01_load_raw.py).
"""
import argparse
import csv
import getpass
import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import psycopg2
from psycopg2 import sql

GAMES = [
    ('event_id','TEXT'), ('game_date','DATE'), ('commence_time','TIMESTAMPTZ'),
    ('home_team','TEXT'), ('away_team','TEXT'), ('was_rescheduled','BOOLEAN'),
    ('n_bookmakers','INTEGER'), ('n_players','INTEGER'), ('n_prop_lines','INTEGER'),
]
PROPS = [
    ('event_id','TEXT'), ('game_date','DATE'), ('commence_time','TIMESTAMPTZ'),
    ('home_team','TEXT'), ('away_team','TEXT'), ('player_key','TEXT'),
    ('player_name','TEXT'), ('player_id','BIGINT'), ('bookmaker','TEXT'),
    ('market','TEXT'), ('line','NUMERIC'), ('over_odds','NUMERIC'),
    ('under_odds','NUMERIC'), ('implied_over_prob','NUMERIC'),
    ('implied_under_prob','NUMERIC'), ('overround','NUMERIC'),
    ('no_vig_over_prob','NUMERIC'), ('n_lines_offered','INTEGER'),
    ('is_one_sided','BOOLEAN'), ('is_stale','BOOLEAN'), ('is_odd_vig','BOOLEAN'),
    ('snapshot_time','TIMESTAMPTZ'), ('market_last_update','TIMESTAMPTZ'),
    ('source_doc_id','TEXT'),
]
QUALITY = [
    ('run_id','TEXT'), ('run_at','TIMESTAMPTZ'), ('dataset','TEXT'),
    ('check_id','TEXT'), ('check_class','TEXT'), ('issue','TEXT'),
    ('rows_affected','BIGINT'), ('rows_checked','BIGINT'), ('pct','NUMERIC'),
    ('tolerance_pct','NUMERIC'), ('status','TEXT'), ('action','TEXT'), ('example','TEXT'),
]
SPECS = [
    ('games_2025-26_2026-27.csv', 'odds_games_csv', 'odds_games', GAMES),
    ('prop_lines_2025-26_2026-27.csv', 'odds_prop_lines_csv', 'odds_prop_lines', PROPS),
    ('quality_log.csv', 'odds_quality_log_csv', 'odds_quality_log', QUALITY),
]


def columns(names):
    return sql.SQL(', ').join(map(sql.Identifier, names))


def definitions(fields):
    return sql.SQL(', ').join(sql.SQL('{} {}').format(sql.Identifier(n), sql.SQL(t)) for n,t in fields)


def file_info(path, expected=None):
    with path.open(encoding='utf-8-sig', newline='') as source:
        reader=csv.reader(source)
        header=next(reader, None)
        if not header or len(set(header)) != len(header):
            raise ValueError(path.name + ': missing or duplicate CSV column names')
        if expected is not None and header != expected:
            raise ValueError(path.name + ': unexpected CSV header. Actual: ' + repr(header))
        count=0
        for row in reader:
            if len(row) != len(header):
                raise ValueError(path.name + ': wrong field count in data record ' + str(count+1))
            count+=1
    digest=hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1024*1024), b''):
            digest.update(chunk)
    return {'filename':path.name, 'rows':count, 'columns':header,
            'size_bytes':path.stat().st_size, 'sha256':digest.hexdigest()}


def sync_exact(cur, schema, name, stage, names):
    """Insert an empty target, retain identical contents, or fail without replacing."""
    target=sql.Identifier(schema,name)
    source=sql.Identifier(stage)
    cols=columns(names)
    cur.execute(sql.SQL('SELECT COUNT(*) FROM {}').format(target))
    old_count=cur.fetchone()[0]
    if not old_count:
        cur.execute(sql.SQL('INSERT INTO {} ({}) SELECT {} FROM {}').format(target,cols,cols,source))
        action='inserted'
    else:
        action='already_identical'
    cur.execute(sql.SQL('''SELECT EXISTS(SELECT 1 FROM (
      (SELECT {cols} FROM {target} EXCEPT ALL SELECT {cols} FROM {source})
      UNION ALL
      (SELECT {cols} FROM {source} EXCEPT ALL SELECT {cols} FROM {target})
    ) differences)''').format(cols=cols,target=target,source=source))
    if cur.fetchone()[0]:
        raise ValueError(schema+'.'+name+': existing/imported contents differ from this CSV; transaction rolled back')
    cur.execute(sql.SQL('SELECT COUNT(*) FROM {}').format(target))
    return {'table':schema+'.'+name, 'rows':cur.fetchone()[0], 'action':action}


def import_file(cur, path, raw_name, clean_name, fields, number, expected_rows):
    names=[n for n,t in fields]
    raw_fields=[(n,'TEXT') for n in names]
    raw_stage='odds_import_raw_'+str(number)
    cur.execute(sql.SQL('CREATE TABLE IF NOT EXISTS {} ({})').format(
        sql.Identifier('raw',raw_name), definitions(raw_fields)))
    cur.execute(sql.SQL('CREATE TEMP TABLE {} ({}) ON COMMIT DROP').format(
        sql.Identifier(raw_stage), definitions(raw_fields)))
    copy=sql.SQL('COPY {} ({}) FROM STDIN WITH (FORMAT csv, HEADER true)').format(
        sql.Identifier(raw_stage), columns(names))
    with path.open(encoding='utf-8-sig', newline='') as source:
        cur.copy_expert(copy.as_string(cur),source)
    cur.execute(sql.SQL('SELECT COUNT(*) FROM {}').format(sql.Identifier(raw_stage)))
    copied=cur.fetchone()[0]
    if copied != expected_rows:
        raise ValueError(path.name+': database count differs from the CSV count')
    cur.execute(sql.SQL('LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE').format(sql.Identifier('raw',raw_name)))
    results=[sync_exact(cur,'raw',raw_name,raw_stage,names)]
    if clean_name:
        clean_stage='odds_import_clean_'+str(number)
        conversions=sql.SQL(', ').join(
            sql.SQL("NULLIF(btrim({}), '')::{} AS {}").format(sql.Identifier(n),sql.SQL(t),sql.Identifier(n))
            for n,t in fields)
        cur.execute(sql.SQL('CREATE TEMP TABLE {} ON COMMIT DROP AS SELECT {} FROM {}').format(
            sql.Identifier(clean_stage),conversions,sql.Identifier(raw_stage)))
        suffix=sql.SQL(', PRIMARY KEY (event_id)') if clean_name=='odds_games' else sql.SQL('')
        cur.execute(sql.SQL('CREATE TABLE IF NOT EXISTS {} ({}{})').format(
            sql.Identifier('clean',clean_name),definitions(fields),suffix))
        cur.execute(sql.SQL('LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE').format(sql.Identifier('clean',clean_name)))
        results.append(sync_exact(cur,'clean',clean_name,clean_stage,names))
    print(path.name+': '+str(copied)+' rows verified',flush=True)
    return results


def query(cur, statement):
    cur.execute(statement)
    names=[col.name for col in cur.description]
    return [dict(zip(names,row)) for row in cur.fetchall()]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',help='Folder containing the received odds CSV exports')
    parser.add_argument('--host',required=True,help='Your AWS PostgreSQL host')
    parser.add_argument('--database',default='nba_project_zipu')
    parser.add_argument('--user',default='postgres')
    parser.add_argument('--port',type=int,default=5432)
    args=parser.parse_args()
    if args.database != 'nba_project_zipu':
        parser.error('This project importer targets nba_project_zipu.')
    folder=Path(args.folder).expanduser().resolve()
    output=folder/'06_odds_import_results.json'
    report={'status':'not_started','generated_at':datetime.now().astimezone().isoformat(),
            'database':args.database,'files':[], 'tables':[],
            'notes':[
                'raw.odds_*_csv preserves the received CSV exports; these are not original API responses.',
                'quality_log.csv describes the teammate pipeline run, potentially a broader scope than these exports.',
                'No existing Kaggle or injury table is changed; no source records are dropped.',
                'Cross-provider game/player mapping and analysis-ready joins are a subsequent step.',
            ]}
    try:
        for fname, raw_name, clean_name, fields in SPECS:
            report['files'].append(file_info(folder/fname,[n for n,t in fields]))
        optional=folder/'excluded_rows.csv'
        if optional.exists():
            report['files'].append(file_info(optional))
        password=os.environ.get('PGPASSWORD') or getpass.getpass('PostgreSQL password (input hidden): ')
        with psycopg2.connect(host=args.host,port=args.port,dbname=args.database,
                              user=args.user,password=password,connect_timeout=20) as conn:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL TIME ZONE 'America/New_York'")
                cur.execute('CREATE SCHEMA IF NOT EXISTS raw')
                cur.execute('CREATE SCHEMA IF NOT EXISTS clean')
                for i, (fname, raw_name, clean_name, fields) in enumerate(SPECS):
                    report['tables'].extend(import_file(cur,folder/fname,raw_name,clean_name,fields,i,report['files'][i]['rows']))
                if optional.exists():
                    fields=[(n,'TEXT') for n in report['files'][-1]['columns']]
                    report['tables'].extend(import_file(cur,optional,'odds_excluded_csv',None,fields,3,report['files'][-1]['rows']))
                report['coverage']=query(cur,'''SELECT COUNT(*) AS games, MIN(game_date) AS first_game_date,
                    MAX(game_date) AS last_game_date, SUM(n_prop_lines) AS game_file_expected_prop_rows,
                    COUNT(*) FILTER(WHERE n_prop_lines=0) AS games_with_zero_props FROM clean.odds_games''')
                report['prop_checks']=query(cur,'''SELECT COUNT(*) AS prop_rows,
                    COUNT(*) FILTER(WHERE player_id IS NULL) AS missing_player_id,
                    COUNT(*) FILTER(WHERE event_id IS NULL OR player_key IS NULL OR bookmaker IS NULL OR market IS NULL OR line IS NULL) AS missing_key_fields,
                    COUNT(*) FILTER(WHERE snapshot_time IS NULL OR commence_time IS NULL) AS missing_required_times,
                    COUNT(*) FILTER(WHERE snapshot_time >= commence_time) AS snapshot_at_or_after_tipoff,
                    COUNT(*) FILTER(WHERE market_last_update >= commence_time) AS market_update_at_or_after_tipoff,
                    COUNT(*) FILTER(WHERE is_one_sided) AS one_sided_rows,
                    COUNT(*) FILTER(WHERE is_stale) AS stale_rows,
                    COUNT(*) FILTER(WHERE is_odd_vig) AS odd_vig_rows FROM clean.odds_prop_lines''')
                report['orphan_prop_rows']=query(cur,'''SELECT COUNT(*) AS rows FROM clean.odds_prop_lines p
                    WHERE NOT EXISTS(SELECT 1 FROM clean.odds_games g WHERE g.event_id=p.event_id)''')
                report['duplicate_prop_keys']=query(cur,'''SELECT COUNT(*) AS duplicated_keys,
                    COALESCE(SUM(n-1),0) AS extra_rows FROM
                    (SELECT COUNT(*) n FROM clean.odds_prop_lines GROUP BY event_id,player_key,bookmaker,market HAVING COUNT(*)>1) d''')
                report['game_prop_count_mismatches']=query(cur,'''SELECT COUNT(*) AS games FROM clean.odds_games g
                    LEFT JOIN (SELECT event_id,COUNT(*) n FROM clean.odds_prop_lines GROUP BY event_id) p USING(event_id)
                    WHERE COALESCE(p.n,0) IS DISTINCT FROM g.n_prop_lines''')
                report['prop_game_field_mismatches']=query(cur,'''SELECT COUNT(*) AS rows FROM clean.odds_prop_lines p
                    JOIN clean.odds_games g USING(event_id)
                    WHERE p.game_date IS DISTINCT FROM g.game_date OR p.home_team IS DISTINCT FROM g.home_team
                       OR p.away_team IS DISTINCT FROM g.away_team OR p.commence_time IS DISTINCT FROM g.commence_time''')
                report['markets']=query(cur,'SELECT market,COUNT(*) AS rows FROM clean.odds_prop_lines GROUP BY market ORDER BY rows DESC')
                report['source_quality_statuses']=query(cur,'SELECT check_class,status,COUNT(*) AS checks FROM clean.odds_quality_log GROUP BY check_class,status ORDER BY 1,2')
                report['upstream_quality_scope']=query(cur,"SELECT check_id,issue,rows_checked,rows_affected,status FROM clean.odds_quality_log WHERE check_id IN ('K10','R30','R31','K7') ORDER BY check_id")
                report['existing_data_counts']=query(cur,'''SELECT 'clean.games' AS table_name,COUNT(*) AS rows FROM clean.games
                    UNION ALL SELECT 'clean.player_games',COUNT(*) FROM clean.player_games
                    UNION ALL SELECT 'clean.injury_reports',COUNT(*) FROM clean.injury_reports''')
        report['status']='committed'
    except Exception as error:
        report['status']='failed'
        report['error']=str(error)
        output.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
        print('Import failed: '+str(error),file=sys.stderr)
        print('Report saved: '+str(output),file=sys.stderr)
        return 1
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
    print('COMMIT: odds CSV import completed.',flush=True)
    print(json.dumps({'coverage':report['coverage'],'prop_checks':report['prop_checks'],
                      'orphan_prop_rows':report['orphan_prop_rows'],
                      'game_prop_count_mismatches':report['game_prop_count_mismatches']},indent=2,default=str))
    print('Report saved: '+str(output))
    print('Share 06_odds_import_results.json. Source data and previous project tables are retained.')
    return 0


if __name__=='__main__':
    sys.exit(main())
