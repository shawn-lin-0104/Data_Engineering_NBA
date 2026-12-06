# NBA Injury Report Pipeline — Milestone 2

Executed for **2026-11-16 through 2026-11-22**, inclusive. Objective: supply pregame injury features for fantasy score prediction. No prediction model is included.

## Actual numerical results

| Measure | Actual result |
|---|---:|
| Games scheduled | 51 |
| Games with selected report URLs | 51 |
| Games with matching extracted records | 51 |
| Game coverage | 100.0% |
| Unique selected PDFs | 28 |
| All PDFs downloaded, including parser example | 29 |
| Dataset size, decimal MB | 5.941469 |
| Original PDF size, decimal MB | 3.051687 |
| Raw rows | 3894 |
| Continuation rows merged | 31 |
| Rows excluded outside selected game/report pairs | 3316 |
| Exact duplicates removed | 0 |
| Clean rows, including submission markers | 547 |
| Clean player rows | 547 |
| Incomplete team submissions | 0 |
| Missing required field cells | 0 |
| Invalid statuses | 0 |
| Unmatched player IDs | 16 |
| Clean rows without NBA game IDs | 547 |
| Games without NBA game IDs | 51 |
| Post-tipoff violations | 0 |

Dataset bytes: **5941469**. Size includes original source/reference snapshots and output CSVs, excludes code, virtual environment, metrics and logs. The JSON lists every counted file. Raw rows include all rows in unique selected PDFs, including other games and continuation fragments; clean rows include only selected game/report pairs. The November 23 example is excluded from weekly raw/clean CSVs.

## Six data quality observations

1. Schedule coverage is 51/51 (100.0%); matching rows can include an incomplete submission, so coverage does not imply every team submitted.
2. Strict report timestamp checks found 0 violations. Quarter-hour candidates are checked backward, strictly before scheduled tipoff, with a configurable seven-day bound. Network/server failures abort selection rather than silently selecting an older snapshot.
3. There are 0 incomplete team markers. They remain explicit and are exported separately; they are not player injuries.
4. Required-field checks found 0 missing cells and 0 invalid statuses. A dash indicates no specified reason and is not counted as an error (41 raw dash cells).
5. Exact normalized-name matching left 16 player rows unresolved. NBA schedule access limitations left 51 games without NBA IDs. ESPN IDs remain in schedule_game_id, labeled ESPN; game_id is NULL until a team NBA schedule is supplied. No IDs are invented or fuzzy matched.
6. The real November 23 parser regression passed: Shaedon Sharpe's pages 1–2 description is “Injury/Illness - Right Meniscus Surgery”. Original PDF bytes are unchanged and manifest SHA-256 hashes support verification.

## Six initial cleaning steps

1. Extract cells using column coordinates and table row rules, retaining source URL, header timestamp, page and row provenance in the raw CSV.
2. Forward-fill game dates, printed game times, matchups and team names across grouped rows and pages, resetting at each PDF.
3. Combine multiline reason cells and merge continuation-only fragments across page boundaries; normalize whitespace without overwriting raw cells.
4. Canonicalize statuses, preserve proper-name and clinical acronym capitalization, standardize comma spacing, convert dash-only reasons to null, and isolate NOT YET SUBMITTED markers.
5. Convert game dates to ISO dates, resolve scheduled game times to 24-hour Eastern Time with UTC offsets, validate PDF header timestamps, and attach exact NBA player IDs and explicitly sourced schedule IDs.
6. Retain only each game's selected snapshot, reject timestamps at or after tipoff, and remove exact duplicate logical records while retaining distinct player/game/report observations.

Cleaning arithmetic: 3894 raw rows − 31 continuation fragments − 3316 other game/report rows − 0 duplicates = **547 clean rows**.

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

Database result: **not_loaded_no_credentials**. No teammate tables were modified. A live schema cannot be inspected without a reachable configured database; the loader always inventories information_schema before any writes and saves database_schema_inspection.json. It refuses existing injury tables with incompatible columns. It creates only raw.injury_reports and clean.injury_reports, inserts idempotently, and never alters, drops or truncates tables.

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

The SQL schema is in injury_schema.sql; manual_import.sql is a psql alternative using \copy. Empty CSV fields load as SQL NULL. Clean dates/times are typed DATE/TIME/TIMESTAMPTZ; raw fields retain extracted strings.

## 30-second video script

“I built and ran our NBA injury-report pipeline for November 16 through 22. It selects the latest accessible report strictly before each scheduled tipoff, saves original PDFs, and records source URLs. My cleaning code fills grouped fields, joins multiline injuries across pages, and matches player references. We processed 51 games with 100.0 percent coverage and produced 547 clean records, with 0 post-tipoff violations. The CSVs and PostgreSQL loader are ready for our fantasy-score project.”

## Sources and execution limitations

- NBA injury reports: https://www.nba.com/players/injury-report
- Original PDFs: https://ak-static.cms.nba.com/referee/injury/
- NBA schedule attempted first: https://cdn.nba.com/static/json/staticData/scheduleLeagueV2_1.json
- ESPN fallback schedule: https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard (per-date URLs and raw snapshots saved).
- NBA person-ID reference: https://github.com/swar/nba_api/blob/master/src/nba_api/stats/library/data.py (literal data only, never executed; snapshot preserved).
- Execution issues: [{"stage": "nba_schedule", "error": "403 Client Error: Forbidden for url: https://cdn.nba.com/static/json/staticData/scheduleLeagueV2_1.json", "fallback": "ESPN"}]
