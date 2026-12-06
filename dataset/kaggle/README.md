# Kaggle NBA box scores: ingestion, quality checks, initial cleaning (95-815 Milestone 2)

| Step | File | Video item |
|---|---|---|
| 1. Load the 7 CSVs into PostgreSQL schema `raw` (all TEXT, no constraints, row counts verified) | `01_load_raw.py` | E3, E4 |
| 2. Quality checks on raw data (counts and examples as evidence) | `02_quality_checks.sql` | E5 |
| 3. Cleaning raw -> `clean` (types, NULLs, duplicates, DNP flags, keys) + quality log `clean.dq_log` | `03_clean.sql` | E5, E6 |
| 4. Show results: raw vs clean side by side, data types, re-run checks | `04_show_results.sql` | E6 |

> **Warning:** `03_clean.sql` drops and rebuilds the entire `clean` schema (`DROP SCHEMA IF EXISTS clean CASCADE`).
> Run steps 01–04 only in a fresh database, before the integration steps 05–09 in [`../../integration/`](../../integration/).
> Never run `03_clean.sql` on the combined database (`nba_project` / `nba_project_zipu`): it would delete
> the injury and odds tables in `clean` (and the integration views that depend on them).

> **Database name:** this README uses `nba` as the example database name, but the integration scripts
> (steps 05–09) expect `nba_project_zipu`. To run 01 → 10 end to end, use one database name for every step.

## Getting the data
Source: [NBA Dataset: Box Scores and Stats](https://www.kaggle.com/datasets/eoinamoore/historical-nba-data-and-player-box-scores)
by Eoin A. Moore on Kaggle (license: CC0, updated nightly). With the Kaggle CLI (`pip install kaggle`, API token in `~/.kaggle/kaggle.json`):
```
kaggle datasets download -d eoinamoore/historical-nba-data-and-player-box-scores -p ~/Downloads/kaggle_nba --unzip
```
Only these 7 files are used: PlayerStatistics.csv, PlayerStatisticsExtended.csv, TeamStatisticsExtended.csv,
Games.csv, LeagueSchedule25_26.csv, LeagueSchedule26_27.csv, Players.csv.

Our report uses a fixed snapshot of these 7 files (downloaded 2026-11-23), published as a GitHub release of this repository.
Because the Kaggle dataset is updated nightly, a fresh download contains newer games and gives different row counts.
To reproduce the report's numbers, use the snapshot release.

Snapshot release: [kaggle-snapshot-2026-11-23](https://github.com/shawn-lin-0104/Data_Engineering_NBA/releases/tag/kaggle-snapshot-2026-11-23)
(download `kaggle_nba_2026-11-23.zip`, 160 MB, and unzip it into one folder).

## Using the course AWS RDS + pgAdmin setup (recommended)
1. pgAdmin -> DE PostgreSQL (AWS) -> right-click **Databases** -> Create -> Database -> name `nba` -> Save.
2. In Terminal on your laptop (replace the endpoint with yours, from RDS -> de-postgres -> Connectivity & security):
   ```
   pip install psycopg2-binary
   export PGHOST=<your-endpoint>.rds.amazonaws.com PGPORT=5432 PGDATABASE=nba PGUSER=postgres PGPASSWORD=<your-password>
   python 01_load_raw.py ~/Downloads/kaggle_nba
   ```
   To keep the password out of your shell history, set it without typing it on the command line:
   `read -s PGPASSWORD; export PGPASSWORD`
   This uploads ~900 MB to AWS, so it takes a few minutes depending on your Wi-Fi.
3. pgAdmin -> click the `nba` database -> Tools -> **PSQL Tool** (not Query Tool; the scripts use psql commands), then run each file:
   ```
   \i '/Users/<you>/.../02_quality_checks.sql'
   \i '/Users/<you>/.../03_clean.sql'
   \i '/Users/<you>/.../04_show_results.sql'
   ```
   (Get the full path in Finder with Option+Command+C.)
4. Right-click `nba` -> Refresh, then expand Schemas to see `raw` and `clean` (good shot for video item E4).

## Setup with a local PostgreSQL instead
1. PostgreSQL running locally (e.g. Postgres.app on Mac), then create the database:
   `createdb nba`
2. Python driver: `pip install psycopg2-binary`
3. Download these files from Kaggle into one folder:
   PlayerStatistics.csv, PlayerStatisticsExtended.csv, TeamStatisticsExtended.csv,
   Games.csv, LeagueSchedule25_26.csv, LeagueSchedule26_27.csv, Players.csv
4. Connection settings (Postgres.app: user = your Mac username, no password):
   `export PGHOST=localhost PGDATABASE=nba PGUSER=$(whoami) PGPASSWORD=`

## Run
```
python 01_load_raw.py ~/Downloads/kaggle_nba      # 1-3 minutes
psql -f 02_quality_checks.sql
psql -f 03_clean.sql
psql -f 04_show_results.sql
```
Re-running is safe: step 1 recreates the raw tables, step 3 rebuilds the clean schema.
If a CRITICAL check fails, step 3 stops with an error and the previous clean tables are kept.

## Layers
- `raw.*`  : exact copy of each CSV (one table per file), never modified after loading.
- `clean.*`: games, player_games, team_games, schedule, players, dq_log
  (2025-26 and 2026-27 regular season, play-in and playoffs only).
