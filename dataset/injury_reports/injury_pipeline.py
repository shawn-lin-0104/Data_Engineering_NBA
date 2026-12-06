#!/usr/bin/env python3
"""Collect immutable NBA PDFs, extract table cells, clean and optionally load PostgreSQL.
Times are timezone-aware. Only selected snapshots strictly earlier than scheduled tipoff
are admitted. ESPN IDs are never represented as NBA IDs. No fuzzy player matching.
"""
import argparse
import ast
import csv
import hashlib
import json
import os
import re
import unicodedata
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pdfplumber
import requests

ET = ZoneInfo('America/New_York')
BASE = 'https://ak-static.cms.nba.com/referee/injury/'
EXAMPLE = 'Injury-Report_2026-11-23_06_30PM.pdf'
STATUSES = {'Available', 'Probable', 'Questionable', 'Doubtful', 'Out'}
FIELDS = ['game_date', 'game_time', 'matchup', 'team', 'player_name', 'current_status',
          'reason', 'report_timestamp', 'source_url', 'page_number', 'row_number',
          'submission_status', 'game_id', 'schedule_game_id', 'game_id_source',
          'player_id', 'tipoff_et', 'record_key']
ALIASES = {'GS': 'GSW', 'NY': 'NYK', 'NO': 'NOP', 'SA': 'SAS', 'UTAH': 'UTA', 'WSH': 'WAS'}


def compact(s):
    return re.sub(r'\s+', ' ', str(s or '')).strip()


def name_key(s):
    if ',' in s:
        last, first = s.split(',', 1)
        s = first + ' ' + last
    return re.sub(r'[^a-z0-9]', '', unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower())


def write_csv(path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)


def read_csv(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def get(url):
    return requests.get(url, timeout=25, headers={'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15', 'Referer': 'https://www.nba.com/players/injury-report'})


def cached_json(url, path):
    if not path.exists():
        r = get(url)
        r.raise_for_status()
        obj = r.json()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(r.content)
        return obj
    return json.loads(path.read_text())


def schedule(args, root, errors):
    if args.schedule:
        games = read_csv(args.schedule)
        for g in games:
            t = datetime.fromisoformat(g['tipoff_et'])
            if t.tzinfo is None:
                raise ValueError('Schedule tipoff_et must include UTC offset')
            g['tipoff_et'] = t.astimezone(ET).isoformat()
            g['game_date'] = t.astimezone(ET).date().isoformat()
        return [g for g in games if args.start <= g['game_date'] <= args.end]
    # Prefer official NBA schedule; persist original response if available.
    url = 'https://cdn.nba.com/static/json/staticData/scheduleLeagueV2_1.json'
    try:
        obj = cached_json(url, root / 'raw/schedule_nba.json')
        games = []
        for day in obj['leagueSchedule']['gameDates']:
            for g in day['games']:
                t = datetime.fromisoformat(g['gameDateTimeUTC'].replace('Z', '+00:00')).astimezone(ET)
                if args.start <= t.date().isoformat() <= args.end:
                    games.append(dict(game_date=t.date().isoformat(), tipoff_et=t.isoformat(),
                        matchup=g['awayTeam']['teamTricode']+'@'+g['homeTeam']['teamTricode'],
                        game_id=g['gameId'], schedule_game_id=g['gameId'], game_id_source='NBA', schedule_url=url))
        if games:
            return games
        raise ValueError('NBA feed has no games in requested dates')
    except Exception as e:
        errors.append({'stage': 'nba_schedule', 'error': str(e), 'fallback': 'ESPN'})
    dates = []
    d = date.fromisoformat(args.start)
    while d <= date.fromisoformat(args.end):
        dates.append(d)
        d += timedelta(days=1)
    def fetch(d):
        u = 'https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates='+d.strftime('%Y%m%d')+'&limit=1000'
        obj = cached_json(u, root / 'raw/schedules' / (d.isoformat()+'.json'))
        out = []
        for e in obj['events']:
            c = e['competitions'][0]
            teams = {t['homeAway']: ALIASES.get(t['team']['abbreviation'], t['team']['abbreviation']) for t in c['competitors']}
            t = datetime.fromisoformat(c['date'].replace('Z', '+00:00')).astimezone(ET)
            if args.start <= t.date().isoformat() <= args.end:
                out.append(dict(game_date=t.date().isoformat(), tipoff_et=t.isoformat(),
                    matchup=teams['away']+'@'+teams['home'], game_id='', schedule_game_id=e['id'],
                    game_id_source='ESPN', schedule_url=u))
        return out
    games = [g for group in ThreadPoolExecutor(max_workers=7).map(fetch, dates) for g in group]
    return sorted({g['schedule_game_id']: g for g in games}.values(), key=lambda g: (g['tipoff_et'], g['matchup']))


def roster(args, root, errors):
    if args.players:
        rows = read_csv(args.players)
    else:
        # nba_api's static reference contains NBA person IDs; parse literals only.
        url = 'https://raw.githubusercontent.com/swar/nba_api/master/src/nba_api/stats/library/data.py'
        p = root / 'raw/player_reference.py'
        try:
            if not p.exists():
                r = get(url); r.raise_for_status(); p.write_bytes(r.content)
            tree = ast.parse(p.read_text())
            values = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                          and any(isinstance(t, ast.Name) and t.id == 'players' for t in n.targets))
            rows = [{'player_id': str(v[0]), 'player_name': v[3]} for v in values]
        except Exception as e:
            errors.append({'stage': 'players', 'error': str(e)}); rows = []
    write_csv(root / 'processed/player_reference.csv', rows, ['player_id', 'player_name'])
    index = {}
    for r in rows:
        index.setdefault(name_key(r['player_name']), set()).add(str(r['player_id']))
    return {k: next(iter(v)) for k, v in index.items() if len(v) == 1}


def report_url(t):
    return BASE + 'Injury-Report_' + t.strftime('%Y-%m-%d_%I_%M%p') + '.pdf'


def download_pdf(url, folder, failures):
    path = folder / url.rsplit('/', 1)[-1]
    if path.exists():
        if path.read_bytes().startswith(b'%PDF-'):
            return path
        raise ValueError('Invalid cached PDF: '+str(path))
    last_error = None
    for attempt in range(4):
        try:
            r = get(url)
            if r.status_code in (403, 404):
                failures.append({'url': url, 'status': r.status_code})
                return None
            if r.status_code in (429, 500, 502, 503, 504):
                r.raise_for_status()
            r.raise_for_status()
            if not r.content.startswith(b'%PDF-'):
                raise ValueError('Response is not a PDF')
            path.write_bytes(r.content)  # exact original bytes, no PDF rewriting
            return path
        except requests.RequestException as e:
            last_error = e
            if attempt < 3:
                time.sleep(1.5 * (attempt + 1))
    # Transport/server failure cannot prove absence; do not claim latest.
    raise RuntimeError('Cannot verify report availability: '+url+' '+str(last_error)) from last_error


def select_reports(games, folder, lookback, failures):
    """Try one distinct quarter-hour timestamp at a time, sharing each fetched PDF.

    All games first check the latest quarter-hour strictly before tipoff. Only games
    whose report is missing fall back to earlier candidates. Concurrent downloads
    are deduplicated by URL so a shared PDF is fetched once.
    """
    from concurrent.futures import ThreadPoolExecutor
    checked, selected = {}, {}
    candidates = {}
    max_steps = lookback * 24 * 4
    for i, g in enumerate(games):
        tipoff = datetime.fromisoformat(g['tipoff_et'])
        t = tipoff.replace(second=0, microsecond=0)
        t -= timedelta(minutes=t.minute % 15)
        if t >= tipoff:
            t -= timedelta(minutes=15)
        candidates[i] = t
    with ThreadPoolExecutor(max_workers=2) as pool:
        for step in range(max_steps + 1):
            pending = {}
            for i, t0 in candidates.items():
                if i in selected:
                    continue
                t = t0 - timedelta(minutes=15 * step)
                url = report_url(t)
                if url not in checked:
                    pending[url] = None
            if pending:
                urls = list(pending)
                paths = list(pool.map(lambda u: download_pdf(u, folder, failures), urls))
                checked.update(zip(urls, paths))
            for i, t0 in candidates.items():
                if i in selected:
                    continue
                url = report_url(t0 - timedelta(minutes=15 * step))
                if checked.get(url):
                    selected[i] = (t0 - timedelta(minutes=15 * step), url, checked[url])
            if len(selected) == len(games):
                break
    manifest = []
    for i, g in enumerate(games):
        item = dict(g, report_timestamp='', source_url='', pdf_path='', selection_status='unavailable')
        if i in selected:
            t, url, path = selected[i]
            item.update(report_timestamp=t.isoformat(), source_url=url, pdf_path=str(path), selection_status='selected')
        manifest.append(item)
        print('Selected', g['game_date'], g['matchup'], item['report_timestamp'] or 'unavailable', flush=True)
    return manifest


def extract_pdf(path, url):
    """Use row rules, not text baselines: reasons are vertically centered over 1+ lines.
    Continuation-only cells are kept as raw rows; clean_rows merges them across pages.
    """
    rows = []
    with pdfplumber.open(path) as pdf:
        m = re.search(r'Injury Report:\s*(\d{2}/\d{2}/\d{2,4})\s+(\d{2}:\d{2}\s*[AP]M)', pdf.pages[0].extract_text(x_tolerance=.6))
        if not m:
            raise ValueError('Report timestamp header missing: '+str(path))
        fmt = '%m/%d/%Y %I:%M %p' if len(m[1].split('/')[-1]) == 4 else '%m/%d/%y %I:%M %p'
        timestamp = datetime.strptime(m[1]+' '+m[2], fmt).replace(tzinfo=ET).isoformat()
        bounds = None
        for number, page in enumerate(pdf.pages, 1):
            words = page.extract_words(x_tolerance=.6, y_tolerance=2)
            # Read column positions from header on first page (layout may vary by season).
            if number == 1:
                header = [w for w in words if 90 < w['top'] < 125]
                starts = []
                for label in ['Game', 'Game', 'Matchup', 'Team', 'Player', 'Current', 'Reason']:
                    hits = [w['x0'] for w in header if w['text'].startswith(label) and (not starts or w['x0'] > starts[-1]+20)]
                    if not hits:
                        raise ValueError('Unknown PDF columns: '+str(path))
                    starts.append(min(hits))
                bounds = [x-4 for x in starts] + [page.width-15]
                body_top = max(w['bottom'] for w in header)+3
            else:
                body_top = 75.4
            # Horizontal rules in player column delimit logical rows, including wrapped reasons.
            cuts = sorted(set(round(l['top'], 3) for l in page.lines
                              if l['x0'] <= (bounds[4]+bounds[5])/2 <= l['x1']
                              and l['top'] > body_top+1 and l['top'] < page.height-25))
            if not cuts:
                raise ValueError('No table row rules: '+str(path))
            for rownum, bottom in enumerate(cuts, 1):
                cells = []
                for left, right in zip(bounds, bounds[1:]):
                    ws = [w for w in words if left <= w['x0'] < right and body_top <= w['top'] < bottom]
                    cells.append(' '.join(w['text'] for w in ws))
                body_top = bottom
                if not any(cells):
                    continue
                r = dict(zip(FIELDS[:7], cells))
                r.update(report_timestamp=timestamp, source_url=url, page_number=number, row_number=rownum)
                rows.append(r)
    return rows


def clean_rows(raw):
    """Forward fill grouping, merge reason continuations, type dates, normalize status.
    Raw input is never mutated. A dash becomes NULL reason and is counted separately.
    """
    result, context = [], {}
    last_url = None
    for source in raw:
        r = {k: compact(v) for k, v in source.items()}
        if r['source_url'] != last_url:
            context = {}; last_url = r['source_url']
        for k in ['game_date', 'game_time', 'matchup', 'team']:
            if r.get(k):
                context[k] = r[k]
        submitted = 'NOT YET SUBMITTED' in (r.get('player_name', '')+' '+r.get('current_status', '')+' '+r.get('reason', '')).upper()
        if not r.get('player_name') and not r.get('current_status') and not submitted:
            if r.get('reason'):
                if not result or result[-1]['source_url'] != r['source_url']:
                    raise ValueError('Orphaned reason continuation')
                result[-1]['reason'] = compact((result[-1].get('reason') or '')+' '+r['reason'])
            continue
        r.update(context)
        r['game_date'] = datetime.strptime(r['game_date'], '%m/%d/%Y').date().isoformat()
        r['submission_status'] = 'not_yet_submitted' if submitted else 'submitted'
        if submitted:
            r.update(player_name='', current_status='', reason='')
        else:
            r['current_status'] = r['current_status'].title()
            r['player_name'] = re.sub(r',\s*', ', ', r['player_name'])
            r['reason'] = '' if r['reason'] in ('-', '–', '—') else r['reason']
        result.append(r)
    return result


def attach_selected(rows, manifest, players):
    by_key = {(m['game_date'], m['matchup'], m['source_url']): m for m in manifest if m['source_url']}
    kept = []
    for r in rows:
        m = by_key.get((r['game_date'], r['matchup'], r['source_url']))
        if not m:
            continue
        if datetime.fromisoformat(r['report_timestamp']) >= datetime.fromisoformat(m['tipoff_et']):
            raise ValueError('POST-TIPOFF REPORT REJECTED')
        r = dict(r)
        for k in ['game_id', 'schedule_game_id', 'game_id_source', 'tipoff_et']:
            r[k] = m.get(k, '')
        r['game_time'] = datetime.fromisoformat(m['tipoff_et']).strftime('%H:%M:%S')
        r['player_id'] = players.get(name_key(r['player_name']), '') if r['player_name'] else ''
        kept.append(r)
    return kept


def deduplicate(rows):
    seen, output = set(), []
    # Exclude extraction location; identical data on different pages remains a duplicate.
    for r in rows:
        fields = [k for k in FIELDS if k not in ('page_number', 'row_number', 'record_key')]
        key = hashlib.sha256(json.dumps([r.get(k, '') for k in fields], ensure_ascii=False).encode()).hexdigest()
        if key not in seen:
            seen.add(key); output.append(dict(r, record_key=key))
    return output


def load_postgres(root, dsn, inspection_path):
    """Inspect first; create only the two requested tables, never alter other tables."""
    import psycopg
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT table_schema,table_name,column_name,data_type FROM information_schema.columns WHERE table_schema NOT IN ('pg_catalog','information_schema') ORDER BY 1,2,ordinal_position")
            inventory = cur.fetchall()
            inspection_path.write_text(json.dumps(inventory, indent=2))
            for schema in ['raw', 'clean']:
                existing = {r[2] for r in inventory if r[0] == schema and r[1] == 'injury_reports'}
                if existing and existing != set(FIELDS):
                    raise RuntimeError(f'{schema}.injury_reports already exists with incompatible columns; left unchanged')
            cur.execute((Path(__file__).resolve().parent / 'injury_schema.sql').read_text())
            counts = {}
            for schema, filename in [('raw', 'injury_reports_raw.csv'), ('clean', 'injury_reports_clean.csv')]:
                rows = read_csv(root / 'processed' / filename)
                # Exact raw row provenance is a stable idempotency key.
                for row in rows:
                    if not row['record_key']:
                        row['record_key'] = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
                from psycopg import sql
                query = sql.SQL('INSERT INTO {}.injury_reports ({}) VALUES ({}) ON CONFLICT (record_key) DO NOTHING').format(
                    sql.Identifier(schema), sql.SQL(',').join(map(sql.Identifier, FIELDS)), sql.SQL(',').join(sql.Placeholder() for _ in FIELDS))
                for row in rows:
                    cur.execute(query, [row.get(k) or None for k in FIELDS])
                cur.execute(sql.SQL('SELECT count(*) FROM {}.injury_reports').format(sql.Identifier(schema)))
                counts[schema] = cur.fetchone()[0]
    return counts


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--start', default='2026-11-16'); p.add_argument('--end', default='2026-11-22')
    p.add_argument('--data-dir', type=Path, default=Path('data'))
    p.add_argument('--schedule', help='CSV: game_date,tipoff_et,matchup,game_id,schedule_game_id,game_id_source,schedule_url')
    p.add_argument('--players', help='CSV: player_id,player_name')
    p.add_argument('--lookback-days', type=int, default=7)
    p.add_argument('--load-db', action='store_true', help='Use DATABASE_URL or libpq PG* variables')
    p.add_argument('--load-only', action='store_true')
    args = p.parse_args()
    if date.fromisoformat(args.start) > date.fromisoformat(args.end):
        p.error('--start must be <= --end')
    root = args.data_dir; rawdir = root / 'raw/injury_reports'; processed = root / 'processed'
    rawdir.mkdir(parents=True, exist_ok=True); processed.mkdir(parents=True, exist_ok=True)
    dsn = os.environ.get('DATABASE_URL', '')
    if args.load_only:
        print(json.dumps(load_postgres(root, dsn, processed / 'database_schema_inspection.json'), indent=2)); return
    errors, failures = [], []
    games = schedule(args, root, errors)
    if not games:
        raise RuntimeError('No schedule games: cannot compute meaningful coverage')
    write_csv(processed / 'game_schedule.csv', games, ['game_date','tipoff_et','matchup','game_id','schedule_game_id','game_id_source','schedule_url'])
    players = roster(args, root, errors)
    manifest = select_reports(games, rawdir, args.lookback_days, failures)
    raw = []
    for u in sorted({m['source_url'] for m in manifest if m['source_url']}):
        path = rawdir / u.rsplit('/',1)[-1]
        extracted = extract_pdf(path, u)
        expected = next(m['report_timestamp'] for m in manifest if m['source_url'] == u)
        if not extracted or extracted[0]['report_timestamp'] != expected:
            raise ValueError('Filename/header timestamp mismatch: '+u)
        raw.extend(extracted)
    # Example is parser validation only: never included in the target week's data.
    example_path = download_pdf(BASE+EXAMPLE, rawdir, failures)
    example_result = {'passed': False, 'error': 'Example unavailable'}
    if example_path:
        eraw = extract_pdf(example_path, BASE+EXAMPLE)
        example_clean = clean_rows(eraw)
        sharpe = [r for r in example_clean if name_key(r['player_name']) == name_key('Shaedon Sharpe')]
        expected_reason = 'Injury/Illness - Right Meniscus Surgery'
        example_result = {'passed': len(sharpe) == 1 and sharpe[0]['reason'] == expected_reason,
            'player': 'Shaedon Sharpe', 'expected_reason': expected_reason,
            'actual_reason': sharpe[0]['reason'] if sharpe else None, 'raw_rows': len(eraw),
            'clean_rows': len(example_clean), 'source_url': BASE+EXAMPLE}
        if not example_result['passed']:
            raise AssertionError(example_result)
    cleaned_all = clean_rows(raw)
    selected = attach_selected(cleaned_all, manifest, players)
    clean = deduplicate(selected)
    for r in raw:
        r['record_key'] = hashlib.sha256(json.dumps(r, sort_keys=True).encode()).hexdigest()
    write_csv(processed / 'injury_reports_raw.csv', raw, FIELDS)
    write_csv(processed / 'injury_reports_clean.csv', clean, FIELDS)
    # Incomplete submissions get a separate file and remain explicit in clean records.
    incomplete = [r for r in clean if r['submission_status'] == 'not_yet_submitted']
    write_csv(processed / 'incomplete_team_submissions.csv', incomplete, FIELDS)
    patients = [r for r in clean if r['submission_status'] == 'submitted']
    covered = {r['schedule_game_id'] for r in clean}
    for m in manifest:
        m['matched_rows'] = sum(r['schedule_game_id'] == m['schedule_game_id'] for r in clean)
        m['sha256'] = hashlib.sha256(Path(m['pdf_path']).read_bytes()).hexdigest() if m['pdf_path'] else ''
        m['bytes'] = Path(m['pdf_path']).stat().st_size if m['pdf_path'] else 0
    write_csv(processed / 'report_manifest.csv', manifest, ['game_date','tipoff_et','matchup','game_id','schedule_game_id','game_id_source','schedule_url','report_timestamp','source_url','pdf_path','selection_status','matched_rows','sha256','bytes'])
    pdfs = list(rawdir.glob('*.pdf'))
    required = ['game_date','game_time','matchup','team','report_timestamp','source_url','schedule_game_id','tipoff_et']
    missing = {k: sum(not r.get(k) for r in clean) for k in required}
    missing.update({k: sum(not r.get(k) for r in patients) for k in ['player_name','current_status']})
    q = dict(date_start=args.start, date_end=args.end, timezone='America/New_York',
        total_games=len(games), games_with_selected_reports=sum(bool(m['source_url']) for m in manifest),
        games_with_matched_injury_reports=len(covered), unique_selected_pdfs=len({m['source_url'] for m in manifest if m['source_url']}),
        unique_pdfs_downloaded=len(pdfs), parser_validation_pdfs=int(bool(example_path)),
        pdf_size_bytes=sum(f.stat().st_size for f in pdfs), raw_record_count=len(raw), cleaned_record_count=len(clean),
        cleaned_player_record_count=len(patients), duplicates_removed=len(selected)-len(clean),
        rows_excluded_not_selected=len(cleaned_all)-len(selected), continuation_rows_merged=len(raw)-len(cleaned_all),
        incomplete_team_submissions=len(incomplete), missing_required_fields=missing,
        invalid_injury_statuses=sum(r['current_status'] not in STATUSES for r in patients),
        unmatched_player_ids=sum(not r['player_id'] for r in patients), unmatched_game_ids=sum(not r['game_id'] for r in clean),
        games_without_nba_game_id=sum(not g.get('game_id') for g in games),
        post_tipoff_timestamp_violations=sum(datetime.fromisoformat(r['report_timestamp']) >= datetime.fromisoformat(r['tipoff_et']) for r in clean),
        game_coverage_percentage=round(100*len(covered)/len(games),2),
        dash_reasons_no_error=sum(r.get('reason') == '-' for r in raw),
        unavailable_report_requests=len(failures), example_parser_test=example_result,
        database_status='not_loaded_no_credentials' if not (dsn or os.environ.get('PGHOST')) else 'not_requested',
        errors=errors, generated_at=datetime.now(timezone.utc).isoformat())
    (processed / 'availability_log.json').write_text(json.dumps(failures, indent=2))
    if args.load_db or dsn or os.environ.get('PGHOST'):
        try:
            q['database_row_counts'] = load_postgres(root, dsn, processed / 'database_schema_inspection.json')
            q['database_status'] = 'loaded'
        except Exception as e:
            q['database_status'] = 'load_failed'; q['errors'].append({'stage':'database','error': str(e)})
    # Dataset size includes source/reference snapshots and output CSVs; excludes metrics/logs and code.
    dataset_files = [f for f in (root/'raw').rglob('*') if f.is_file()] + list(processed.glob('*.csv'))
    q['dataset_size_bytes'] = sum(f.stat().st_size for f in dataset_files)
    q['total_dataset_size_mb'] = round(q['dataset_size_bytes']/1_000_000, 6)
    q['pdf_size_mb'] = round(q['pdf_size_bytes']/1_000_000,6)
    q['dataset_size_definition'] = 'Decimal MB (1,000,000 bytes); files enumerated in dataset_files; excludes code, metrics, logs, venv.'
    q['dataset_files'] = [{'path':str(f),'bytes':f.stat().st_size} for f in sorted(dataset_files)]
    (processed / 'data_quality_results.json').write_text(json.dumps(q, indent=2))
    Path('data_quality_results.json').write_text(json.dumps(q, indent=2))
    write_report(q)
    print(json.dumps({k:v for k,v in q.items() if k not in ('dataset_files','errors')}, indent=2))


def write_report(q):
    text = f'''# NBA Injury Report Pipeline — Milestone 2

Executed for **{q['date_start']} through {q['date_end']}**, inclusive. Objective: supply pregame injury features for fantasy score prediction. No prediction model is included.

## Actual numerical results

| Measure | Actual result |
|---|---:|
| Games scheduled | {q['total_games']} |
| Games with selected report URLs | {q['games_with_selected_reports']} |
| Games with matching extracted records | {q['games_with_matched_injury_reports']} |
| Game coverage | {q['game_coverage_percentage']}% |
| Unique selected PDFs | {q['unique_selected_pdfs']} |
| All PDFs downloaded, including parser example | {q['unique_pdfs_downloaded']} |
| Dataset size, decimal MB | {q['total_dataset_size_mb']} |
| Original PDF size, decimal MB | {q['pdf_size_mb']} |
| Raw rows | {q['raw_record_count']} |
| Continuation rows merged | {q['continuation_rows_merged']} |
| Rows excluded outside selected game/report pairs | {q['rows_excluded_not_selected']} |
| Exact duplicates removed | {q['duplicates_removed']} |
| Clean rows, including submission markers | {q['cleaned_record_count']} |
| Clean player rows | {q['cleaned_player_record_count']} |
| Incomplete team submissions | {q['incomplete_team_submissions']} |
| Missing required field cells | {sum(q['missing_required_fields'].values())} |
| Invalid statuses | {q['invalid_injury_statuses']} |
| Unmatched player IDs | {q['unmatched_player_ids']} |
| Clean rows without NBA game IDs | {q['unmatched_game_ids']} |
| Games without NBA game IDs | {q['games_without_nba_game_id']} |
| Post-tipoff violations | {q['post_tipoff_timestamp_violations']} |

Dataset bytes: **{q['dataset_size_bytes']}**. Size includes original source/reference snapshots and output CSVs, excludes code, virtual environment, metrics and logs. The JSON lists every counted file. Raw rows include all rows in unique selected PDFs, including other games and continuation fragments; clean rows include only selected game/report pairs. The November 23 example is excluded from weekly raw/clean CSVs.

## Six data quality observations

1. Schedule coverage is {q['games_with_matched_injury_reports']}/{q['total_games']} ({q['game_coverage_percentage']}%); matching rows can include an incomplete submission, so coverage does not imply every team submitted.
2. Strict report timestamp checks found {q['post_tipoff_timestamp_violations']} violations. Quarter-hour candidates are checked backward, strictly before scheduled tipoff, with a configurable seven-day bound. Network/server failures abort selection rather than silently selecting an older snapshot.
3. There are {q['incomplete_team_submissions']} incomplete team markers. They remain explicit and are exported separately; they are not player injuries.
4. Required-field checks found {sum(q['missing_required_fields'].values())} missing cells and {q['invalid_injury_statuses']} invalid statuses. A dash indicates no specified reason and is not counted as an error ({q['dash_reasons_no_error']} raw dash cells).
5. Exact normalized-name matching left {q['unmatched_player_ids']} player rows unresolved. NBA schedule access limitations left {q['games_without_nba_game_id']} games without NBA IDs. ESPN IDs remain in schedule_game_id, labeled ESPN; game_id is NULL until a team NBA schedule is supplied. No IDs are invented or fuzzy matched.
6. The real November 23 parser regression {'passed' if q['example_parser_test']['passed'] else 'did not pass'}: Shaedon Sharpe's pages 1–2 description is “{q['example_parser_test'].get('actual_reason')}”. Original PDF bytes are unchanged and manifest SHA-256 hashes support verification.

## Six initial cleaning steps

1. Extract cells using column coordinates and table row rules, retaining source URL, header timestamp, page and row provenance in the raw CSV.
2. Forward-fill game dates, printed game times, matchups and team names across grouped rows and pages, resetting at each PDF.
3. Combine multiline reason cells and merge continuation-only fragments across page boundaries; normalize whitespace without overwriting raw cells.
4. Canonicalize statuses, preserve proper-name and clinical acronym capitalization, standardize comma spacing, convert dash-only reasons to null, and isolate NOT YET SUBMITTED markers.
5. Convert game dates to ISO dates, resolve scheduled game times to 24-hour Eastern Time with UTC offsets, validate PDF header timestamps, and attach exact NBA player IDs and explicitly sourced schedule IDs.
6. Retain only each game's selected snapshot, reject timestamps at or after tipoff, and remove exact duplicate logical records while retaining distinct player/game/report observations.

Cleaning arithmetic: {q['raw_record_count']} raw rows − {q['continuation_rows_merged']} continuation fragments − {q['rows_excluded_not_selected']} other game/report rows − {q['duplicates_removed']} duplicates = **{q['cleaned_record_count']} clean rows**.

## Reproduce

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python injury_pipeline.py --start 2026-11-16 --end 2026-11-22
.venv/bin/python -m unittest discover -s tests -v
```

Use --start/--end for larger date ranges; immutable PDFs and source snapshots are cached. Every unique selected PDF is downloaded once, even when several games select it. Default lookback is seven days; increase --lookback-days to expand backward search. Selection assumes the source's quarter-hour publication cadence; HTTP 403/404 responses are logged as inaccessible candidates, so completeness is subject to source accessibility. Scheduled tipoffs come from the downloaded schedule snapshot; historical schedule revisions cannot be reconstructed from a current feed.

Optional team reference inputs: --schedule PATH.csv (game_date, tipoff_et with UTC offset, matchup such as POR@PHI, game_id, schedule_game_id, game_id_source, schedule_url) and --players PATH.csv (player_id, player_name). Supply NBA IDs in game_id when available; ESPN fallback IDs are never placed there. Unmatched-player details can be queried from clean CSV rows with blank player_id; no reference was available in the initial empty workspace.

## Open in PostgreSQL / pgAdmin

Database result: **{q['database_status']}**. No teammate tables were modified. A live schema cannot be inspected without a reachable configured database; the loader always inventories information_schema before any writes and saves database_schema_inspection.json. It refuses existing injury tables with incompatible columns. It creates only raw.injury_reports and clean.injury_reports, inserts idempotently, and never alters, drops or truncates tables.

```bash
# Set a connection string for YOUR project database, then import existing CSVs:
export DATABASE_URL='postgresql://USER:PASSWORD@HOST:5432/DATABASE'
.venv/bin/python injury_pipeline.py --load-only
```

In pgAdmin, connect to that database and run:

```sql
SELECT * FROM raw.injury_reports LIMIT 100;
SELECT * FROM clean.injury_reports ORDER BY game_date, matchup, team, player_name;
SELECT * FROM clean.injury_reports WHERE submission_status = 'not_yet_submitted';
SELECT * FROM clean.injury_reports WHERE player_name IS NOT NULL AND player_id IS NULL;
```

The SQL schema is in injury_schema.sql; manual_import.sql is a psql alternative using \\copy. Empty CSV fields load as SQL NULL. Clean dates/times are typed DATE/TIME/TIMESTAMPTZ; raw fields retain extracted strings.

## 30-second video script

“I built and ran our NBA injury-report pipeline for November 16 through 22. It selects the latest accessible report strictly before each scheduled tipoff, saves original PDFs, and records source URLs. My cleaning code fills grouped fields, joins multiline injuries across pages, and matches player references. We processed {q['total_games']} games with {q['game_coverage_percentage']} percent coverage and produced {q['cleaned_record_count']} clean records, with {q['post_tipoff_timestamp_violations']} post-tipoff violations. The CSVs and PostgreSQL loader are ready for our fantasy-score project.”

## Sources and execution limitations

- NBA injury reports: https://www.nba.com/players/injury-report
- Original PDFs: https://ak-static.cms.nba.com/referee/injury/
- NBA schedule attempted first: https://cdn.nba.com/static/json/staticData/scheduleLeagueV2_1.json
- ESPN fallback schedule: https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard (per-date URLs and raw snapshots saved).
- NBA person-ID reference: https://github.com/swar/nba_api/blob/master/src/nba_api/stats/library/data.py (literal data only, never executed; snapshot preserved).
- Execution issues: {json.dumps(q['errors'], ensure_ascii=False)}
'''
    Path('MILESTONE_2_INJURY_REPORT.md').write_text(text)


if __name__ == '__main__':
    main()
