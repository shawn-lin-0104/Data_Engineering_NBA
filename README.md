# Data_Engineering_NBA

Team project: data engineering pipeline for NBA fantasy basketball analysis.

## Kaggle box scores (steps 01–04)

The Kaggle box score pipeline lives in [`kaggle/`](kaggle/). It loads the seven Kaggle CSVs into PostgreSQL schema `raw` (all TEXT, row counts verified), runs data quality checks, and builds the typed, deduplicated `clean` tables (games, player_games, team_games, schedule, players) with the quality log `clean.dq_log`. Scope: 2025-26 and 2026-27 regular season, play-in and playoffs.

```bash
pip install -r kaggle/requirements.txt
python kaggle/01_load_raw.py ~/Downloads/kaggle_nba
psql -f kaggle/02_quality_checks.sql
psql -f kaggle/03_clean.sql
psql -f kaggle/04_show_results.sql
```

See [`kaggle/README.md`](kaggle/README.md) for getting the data, connection settings, and pgAdmin instructions. `03_clean.sql` rebuilds the whole `clean` schema, so run steps 01–04 only in a fresh database, before the integration steps 05–09.

## Injury report pipeline (Milestone 2)

The NBA injury report pipeline lives in [`injury_reports/`](injury_reports/). It downloads and preserves NBA PDF reports, extracts and cleans injury rows, checks data quality, and can load results into PostgreSQL. Source PDFs and generated CSVs are under [`data/`](data/).

Run from the repository root:

```bash
python3 -m venv .venv
.venv/bin/pip install -r injury_reports/requirements.txt
.venv/bin/python injury_reports/injury_pipeline.py --start 2026-11-16 --end 2026-11-22
```

See [`injury_reports/MILESTONE_2_INJURY_REPORT.md`](injury_reports/MILESTONE_2_INJURY_REPORT.md) for results, methodology, PostgreSQL import instructions, and the video script. The script can run checks with `python -m unittest discover -s injury_reports/tests -v`.

## Combined database

The combined database integrates three sources:

- Kaggle NBA statistics and box scores
- Official NBA injury reports
- The Odds API player prop data

Database integration: Zipu Wang.

### Download

Download `nba_combined_v1.backup` from:

[Combined Database v1.0](https://github.com/shawn-lin-0104/Data_Engineering_NBA/releases/tag/data-v1.0)

The backup contains the raw, clean, integration, and serving
layers of the combined database.

Additional serving features and backtest results developed
separately by teammates are not included in this backup.

### Restore with pgAdmin

1. Use pg_restore 18 or newer.
2. Create a new empty PostgreSQL database.
3. Right-click the database and select Restore.
4. Choose Custom or tar format.
5. Select nba_combined_v1.backup.
6. Under "Do not save", enable Owner and Privileges.
7. Run Restore and check the process log for errors.

After restoring, refresh the database in pgAdmin to view
the schemas, tables, and views.

Database credentials and API keys are supplied separately.

## Database integration

The integration scripts and verification queries are in
[`integration/`](integration/).

See the [integration README](integration/README.md) for
dependencies, execution order, and environment-specific settings.

The completed database is available in Releases. After restoring
the backup, run `integration/10_demo_queries.sql` to verify it.
Rerunning the import and integration scripts is unnecessary
for inspecting the restored database.

## Serving features

See [`serving/`](serving/) for feature definitions and setup.
After restoring the base database backup, follow
[`serving/README.md`](serving/README.md) to create the feature layer.

## Q3: start/sit backtest

The Q3 analysis lives in [`analysis/q3_start_sit_backtest/`](analysis/q3_start_sit_backtest/). It tests whether a data-driven start/sit strategy (recent form, matchup, injury news) outscores starting players by season average, using `serving.player_game_features`. Run `serving/serving_features.sql` first, then the scripts 02–05 from that folder; results (CSVs and figures) are in [`results/`](analysis/q3_start_sit_backtest/results/).
