# Odds API pipeline: NBA player props

API → **MongoDB** (raw JSON, unchanged) → **PostgreSQL `raw_odds`** (flattened, all text, no constraints) → **PostgreSQL `clean`** (typed, deduplicated, analysis-ready) + **`dq.quality_log`**

## Setup

```bash
pip install -r requirements.txt
export ODDS_API_KEY=...                                   # paid plan needed for historical
export MONGO_URI="mongodb+srv://user:pw@cluster.xxxx.mongodb.net"   # Atlas
export MONGO_DB=nba_project
export PG_DSN="postgresql://user:pw@your-rds-endpoint:5432/nba_project"  # RDS
```

## Run

```bash
# 0. See what it will cost first (event calls are 1 credit each; each game is 30)
python ingest_odds.py --start 2024-10-22 --end 2024-10-31 --dry-run

# 1. Ingest. Safe to stop and re-run: games already pulled are skipped, and failed calls retried
python ingest_odds.py --start 2024-10-22 --end 2025-04-13 --max-credits 40000 \
       --backup-dir ./raw_backup          # optional JSON copy for a shared drive or S3

# 2. Flatten MongoDB into raw_odds.* tables in PostgreSQL
python load_raw.py

# 3. Clean, run quality checks, write dq.quality_log and dq_report.md
python clean_odds.py                     # exits with code 1 if a critical check fails

# 4. Size numbers for the report
python dataset_stats.py
```

Start with a 3–4 day window to confirm the key and plan work, then run the season.

Notes:
- **Credits:** one regular-season game costs 30 credits (3 markets × 1 region × 10). A full season is about 1,230 games, roughly 37k credits.
- **Snapshot time:** the default snapshot is 60 minutes before tip-off. Change it with `--minutes-before`.

## What lives where

| Layer | Location | Contents |
|---|---|---|
| Raw | MongoDB `odds_events_raw` | One doc per day: the historical-events response as received + request metadata |
| Raw | MongoDB `odds_props_raw` | One doc per game (`_id` = `event_id_snapshot`): the full event-odds response + HTTP status, credits used, pull time |
| Raw | MongoDB `odds_ingest_errors` | Every failed request (status, body, params) |
| Raw | PG `raw_odds.events`, `raw_odds.prop_snapshots`, `raw_odds.prop_outcomes` | The same data flattened, one row per outcome. **All TEXT, no PK/NOT NULL/CHECK**, full outcome JSON kept in `outcome_json` |
| Clean | PG `clean.prop_line` | One row per game × player × market × book. Typed, with Over and Under on one row, implied and no-vig probabilities, and quality flags. PK enforced |
| Clean | PG `clean.odds_game` | One row per NBA game: teams as abbreviations, a rescheduled flag, books and props counts |
| Clean | PG `clean.prop_outcome_excluded` | Every raw row not used, with its `reject_reason`, so nothing disappears silently |
| Quality | PG `dq.quality_log` + `dq_report.md` | Every check, every run: rows affected, %, tolerance, PASS/HANDLED/FAIL, action, example |

Once the NBA.com step builds `clean.player_name_map(player_key, player_id)`, re-running `clean_odds.py` fills `prop_line.player_id` and logs any unmatched names (check R34). Build the NBA.com side's `player_key` with the same `clean.player_key()` SQL function so the two sides match.

## Quality rules

**Critical: stop the run.** The clean tables are left unchanged and the script exits with code 1.

| Check | Fails when | Why it's critical |
|---|---|---|
| K0 | Raw table is empty | Nothing was ingested |
| K1 | HTTP 200 response with no `data` | The API format changed, so every parse is suspect |
| K2 | Missing event/book/market key > 0.5% | Lineage is broken |
| K3 | Response is for a different event > 0.5% | Ingest bug |
| K4 | Price is not a number > 1% | Format change |
| K5 | Price ≤ 1.0 > 1% | American odds arrived instead of decimal (tested: fails at 67%) |
| K6 | Bad timestamps > 1% | Times can't be trusted |
| K7 | Snapshot taken after tip-off > 2% | In-game lines would leak results into the analysis |
| K10 | Prop line has no matching game | Join integrity is broken |
| K99 | Database error during the build, e.g. a PK violation | A deduplication bug |

Below its tolerance, a critical check quarantines the bad rows and continues.

**Recoverable: expected messiness.** Each is handled by a stated rule and logged:
- Failed API calls are retried on the next run.
- Games with no props stay in the games table.
- Rows with a missing or unparseable price or line are excluded.
- Implausible lines (e.g. 85.5 points) are excluded.
- All-Star and exhibition teams are excluded.
- Exact duplicates are collapsed to one row. For conflicting duplicates, the first row is kept and the others are excluded.
- If a game was pulled at more than one snapshot, the latest pre-tip-off snapshot is kept.
- Unexpected JSON fields are kept in raw only.
- Whitespace in player names is trimmed.
- Spelling variants (accents, Jr., apostrophes) are unified on `player_key`.
- Rescheduled games keep their latest time and are flagged.
- When a book posts alternate lines, the main line is kept (the one with odds closest to even).
- One-sided props, stale markets and odd vig are kept but flagged, so the analysis can filter them out.

**Data types:** raw is all text. Clean uses safe casts, so a bad value is counted rather than crashing the load.
**Missing values:** profiled per column (M_* rows), and each column is handled by its matching rule.
**Duplicates:** R11 and R12 within a snapshot, R13 across snapshots, and the primary key on `clean.prop_line` as the final guard.

## Report text you can adapt

**Dataset (B3):** The Odds API v4 historical endpoints, from https://the-odds-api.com/liveapi/guides/v4/. Each game response is nested JSON four levels deep (game → bookmaker → market → outcome). In each outcome, `description` is the player, `name` is Over or Under, `point` is the line and `price` is the decimal odds. *Fill in from `dataset_stats.py`:* N games, N MB in MongoDB, N raw outcome rows, N clean prop lines, B books, date range.

**Storage (C3/C4):** Raw responses go to MongoDB because they are nested and vary from game to game: books post different markets and different players. A document store keeps each paid response exactly as received, so a parsing bug never costs re-purchased data. The natural `_id` (`event_id_snapshot`) makes re-runs idempotent. The flattened copy in `raw_odds` lets us profile quality with SQL, but it is all text with no constraints, so no record is dropped at ingest. Cleaned data goes to PostgreSQL because every research question joins prop lines to box scores and game context on `game` + `player`, and typed columns plus primary keys enforce that structure.

**Separation (C5):** The layers are named by schema or collection: MongoDB and `raw_odds.*` hold raw data, `clean.*` holds cleaned data and `dq.*` holds quality data. The clean step only reads raw. It rebuilds `clean.*` in a single transaction, so a failed run leaves the previous clean tables intact.

## Tests

`tests/run_test.py` runs the whole pipeline against a fake API that injects these problems, using in-memory MongoDB and a scratch PostgreSQL database:
- accented names
- alternate lines
- duplicates
- a postponed game
- an All-Star game
- a 422 error
- an empty game
- schema drift
- an American-odds failure case

`tests/dq_report_sample.md` is the report from that fake data, so its numbers are not real. Run on your own data to get the numbers for the report.

```bash
PG_ADMIN_DSN=postgresql://postgres@localhost/postgres python tests/run_test.py
```
