# Data_Engineering_NBA

Team project: data engineering pipeline for NBA fantasy basketball analysis.

## Repository layout

```
dataset/                     everything that collects or cleans one source
  kaggle/                    Kaggle box scores: load raw, quality checks, clean (steps 01–04)
  injury_reports/            official NBA injury reports: download PDFs, extract, clean, load
    data/                    the injury pipeline's PDFs, schedules, CSVs and player reference
  odds_api/                  The Odds API player props: API -> MongoDB -> PostgreSQL raw -> clean
integration/                 cross-source mapping and serving views (steps 05–10)
serving/                     serving feature layer for the analysis (serving_features.sql, data dictionary)
analysis/                    everything that answers a research question
  q2_prop_line_accuracy/     Q2: how accurate the points prop lines are, and a start/sit model
  q3_start_sit_backtest/     Q3: data-driven start/sit vs. season average backtest
```

Q1 analysis will be added under `analysis/` later.

# Datasets

## Kaggle box scores (steps 01–04)

The Kaggle box score pipeline lives in [`dataset/kaggle/`](dataset/kaggle/). It loads the seven Kaggle CSVs into PostgreSQL schema `raw` (all TEXT, row counts verified), runs data quality checks, and builds the typed, deduplicated `clean` tables (games, player_games, team_games, schedule, players) with the quality log `clean.dq_log`. Scope: 2025-26 and 2026-27 regular season, play-in and playoffs.

```bash
pip install -r dataset/kaggle/requirements.txt
python dataset/kaggle/01_load_raw.py ~/Downloads/kaggle_nba
psql -f dataset/kaggle/02_quality_checks.sql
psql -f dataset/kaggle/03_clean.sql
psql -f dataset/kaggle/04_show_results.sql
```

See [`dataset/kaggle/README.md`](dataset/kaggle/README.md) for getting the data, connection settings, and pgAdmin instructions. `03_clean.sql` rebuilds the whole `clean` schema, so run steps 01–04 only in a fresh database, before the integration steps 05–09.

## Injury report pipeline (Milestone 2)

The NBA injury report pipeline lives in [`dataset/injury_reports/`](dataset/injury_reports/). It downloads and preserves NBA PDF reports, extracts and cleans injury rows, checks data quality, and can load results into PostgreSQL. Source PDFs and generated CSVs are under [`dataset/injury_reports/data/`](dataset/injury_reports/data/).

Run from `dataset/injury_reports/` (the pipeline's paths, including its default `--data-dir data`, are relative to that folder):

```bash
cd dataset/injury_reports
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python injury_pipeline.py --start 2026-11-16 --end 2026-11-22
```

See [`dataset/injury_reports/MILESTONE_2_INJURY_REPORT.md`](dataset/injury_reports/MILESTONE_2_INJURY_REPORT.md) for results, methodology, PostgreSQL import instructions, and the video script. The script can run checks with `python -m unittest discover -s tests -v` (from the same folder).

## Odds API pipeline

The Odds API player prop pipeline lives in [`dataset/odds_api/`](dataset/odds_api/). It pulls historical NBA player props (points market) from The Odds API into MongoDB unchanged, flattens them into PostgreSQL schema `raw_odds` (all TEXT, no constraints), then builds typed, deduplicated `clean` tables with every quality check logged in `dq.quality_log` and `dq_report.md`.

Run from `dataset/odds_api/`, with `ODDS_API_KEY`, `MONGO_URI`, `MONGO_DB` and `PG_DSN` set (see [`dataset/odds_api/.env.example`](dataset/odds_api/.env.example)):

```bash
cd dataset/odds_api
pip install -r requirements.txt
python ingest_odds.py --start <YYYY-MM-DD> --end <YYYY-MM-DD>   # add --dry-run to see the credit cost first
python load_raw.py
python clean_odds.py
python dataset_stats.py
```

See [`dataset/odds_api/README.md`](dataset/odds_api/README.md) for the layers, quality rules, and tests.

# Combined database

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

# Analysis

## Q2: prop line accuracy and points start/sit model

The Q2 analysis lives in [`analysis/q2_prop_line_accuracy/`](analysis/q2_prop_line_accuracy/). It measures how closely actual points match the sportsbook points line and where the line misses most, and tests whether a points start/sit model built on public data beats the line. It reads `serving.odds_points_evaluation` and the `clean` box score tables from the restored combined database.

Run from `analysis/q2_prop_line_accuracy/`, with `PG_DSN` set:

```bash
cd analysis/q2_prop_line_accuracy
pip install -r requirements.txt
python q2_line_accuracy.py
python train_model.py
python odds_quality_summary.py
python make_figures.py
```

Results (CSVs, `metrics.json` and figures) are in [`outputs/`](analysis/q2_prop_line_accuracy/outputs/). See [`analysis/q2_prop_line_accuracy/README.md`](analysis/q2_prop_line_accuracy/README.md) for where each report number comes from.

## Q3: start/sit backtest

The Q3 analysis lives in [`analysis/q3_start_sit_backtest/`](analysis/q3_start_sit_backtest/). It tests whether a data-driven start/sit strategy (recent form, matchup, injury news) outscores starting players by season average, using `serving.player_game_features`. Run `serving/serving_features.sql` first, then the scripts 02–05 from that folder; results (CSVs and figures) are in [`results/`](analysis/q3_start_sit_backtest/results/).
