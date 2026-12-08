# Start or Sit? Data-Driven Fantasy Basketball Decisions

CMU 95-815 Data Engineering, Fall 2026 Mini 2: Team 1 "Jedi", Section A2.
Jack Edwards (project manager), Moustafa Ghanem, Shawn Lin, Zipu Wang.

We built a data pipeline that combines three sources (Kaggle NBA box scores, official NBA
injury reports, and sportsbook player prop lines from The Odds API) into one PostgreSQL
database, and used it to answer three questions:

| | Question | Analysis |
|---|---|---|
| Q1 | How does a player's fantasy output change with the opponent's defense, pace of play and rest (e.g., back-to-backs)? | [`analysis/q1_matchup_rest/`](analysis/q1_matchup_rest/) |
| Q2 | How closely do players' actual points match sportsbook points lines, and in which situations do the lines miss most often? | [`analysis/q2_prop_line_accuracy/`](analysis/q2_prop_line_accuracy/) |
| Q3 | Can a data-driven start/sit strategy (recent form, matchup, injury news) consistently outscore starting players by season average? | [`analysis/q3_start_sit_backtest/`](analysis/q3_start_sit_backtest/) |

## Repository layout

```
dataset/                     collecting and cleaning each source
  kaggle/                    Kaggle box scores: load raw, quality checks, clean (steps 01–04)
  injury_reports/            official NBA injury reports: download PDFs, extract, clean
    data/                    the injury pipeline's PDFs, schedules, CSVs and player reference
  odds_api/                  The Odds API player props: API -> MongoDB -> PostgreSQL raw -> clean
integration/                 cross-source matching and serving views (steps 05–10)
serving/                     analysis feature layer (serving_features.sql, data dictionary)
analysis/                    answering the research questions
  q1_matchup_rest/           Q1: opponent defense, pace and rest
  q2_prop_line_accuracy/     Q2: points line accuracy, and an over/under model against the line
  q3_start_sit_backtest/     Q3: data-driven start/sit vs. season-average backtest
```

## Pipeline and run order

```
Kaggle CSVs ──► dataset/kaggle (01–04) ──────────┐
NBA injury PDFs ─► dataset/injury_reports ───────┤
The Odds API ─► MongoDB ─► dataset/odds_api ─────┤
                                                 ▼
          PostgreSQL:  raw ─► clean ─► integration (05–09) ─► serving ─► analysis (Q1–Q3)
```

**Quick path (recommended, reproduces our results):** restore the finished database, then run the analysis.

1. Restore `nba_combined_v1.backup` from the [`data-v1.0` release](https://github.com/shawn-lin-0104/Data_Engineering_NBA/releases/tag/data-v1.0) ([how](#combined-database)). It already contains the `raw`, `clean`, `integration` and `serving` layers.
2. Verify it: run `integration/10_demo_queries.sql` in pgAdmin.
3. Add the analysis features: `\i serving/serving_features.sql` in pgAdmin's PSQL Tool ([details](serving/README.md)).
4. Run the analysis folders: Q1, Q2 and Q3 (see [Analysis](#analysis)). Q1 needs only the Kaggle snapshot, not the database.

**Full rebuild from the sources:** only needed to reproduce the pipeline itself. Use a separate, empty database.

| Step | What | Where |
|---|---|---|
| 1 | Load and clean the Kaggle box scores (01–04) | [`dataset/kaggle/`](dataset/kaggle/) |
| 2 | Download, extract and clean the injury reports | [`dataset/injury_reports/`](dataset/injury_reports/) |
| 3 | Pull, store and clean the Odds API props | [`dataset/odds_api/`](dataset/odds_api/) |
| 4 | Import the cleaned injury and odds data, match all sources, build serving views (05–09) | [`integration/`](integration/) |
| 5 | Create the analysis features | [`serving/`](serving/) |
| 6 | Run Q1, Q2 and Q3 | [`analysis/`](analysis/) |

Notes:
- `dataset/kaggle/03_clean.sql` rebuilds the whole `clean` schema. Never run it on the combined database; run steps 01–04 only in a fresh database, before step 4.
- The Odds API pipeline writes to schemas `raw_odds` and `dq` in its own database. The combined database imports its exported CSVs, so the same data appears there as `raw.odds_*_csv`, `clean.odds_*` and `clean.odds_quality_log`.
- The integration scripts expect the database name `nba_project_zipu` (see [`integration/README.md`](integration/README.md)).
- Credentials and API keys are never stored in this repo. Every script reads them from environment variables or prompts for them.

# Datasets

## Kaggle box scores (steps 01–04)

The Kaggle box score pipeline lives in [`dataset/kaggle/`](dataset/kaggle/). It loads the seven Kaggle CSVs into PostgreSQL schema `raw` (all TEXT, row counts verified), runs data quality checks, and builds the typed, deduplicated `clean` tables (games, player_games, team_games, schedule, players) with the quality log `clean.dq_log`. Scope: 2025-26 and 2026-27 regular season, play-in and playoffs. The exact CSVs used for our report are in the [`kaggle-snapshot-2026-11-23` release](https://github.com/shawn-lin-0104/Data_Engineering_NBA/releases/tag/kaggle-snapshot-2026-11-23).

```bash
pip install -r dataset/kaggle/requirements.txt
python dataset/kaggle/01_load_raw.py ~/Downloads/kaggle_nba
psql -f dataset/kaggle/02_quality_checks.sql
psql -f dataset/kaggle/03_clean.sql
psql -f dataset/kaggle/04_show_results.sql
```

See [`dataset/kaggle/README.md`](dataset/kaggle/README.md) for getting the data, connection settings, and pgAdmin instructions.

## Injury reports

The NBA injury report pipeline lives in [`dataset/injury_reports/`](dataset/injury_reports/). It downloads and preserves the official PDF reports, extracts and cleans injury rows, checks data quality, and can load results into PostgreSQL. Source PDFs and generated CSVs are under [`dataset/injury_reports/data/`](dataset/injury_reports/data/).

Run from `dataset/injury_reports/` (the pipeline's paths, including its default `--data-dir data`, are relative to that folder):

```bash
cd dataset/injury_reports
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python injury_pipeline.py --start 2026-11-16 --end 2026-11-22
.venv/bin/python -m unittest discover -s tests -v      # tests
```

See [`dataset/injury_reports/MILESTONE_2_INJURY_REPORT.md`](dataset/injury_reports/MILESTONE_2_INJURY_REPORT.md) for results, methodology and PostgreSQL import instructions.

## Odds API

The Odds API player prop pipeline lives in [`dataset/odds_api/`](dataset/odds_api/). It pulls historical NBA player props (points market) from The Odds API into MongoDB unchanged, flattens them into PostgreSQL schema `raw_odds` (all TEXT, no constraints), then builds typed, deduplicated `clean` tables, with every quality check logged in `dq.quality_log` and `dq_report.md`.

Run from `dataset/odds_api/`, with `ODDS_API_KEY`, `MONGO_URI`, `MONGO_DB` and `PG_DSN` set (see [`.env.example`](dataset/odds_api/.env.example)):

```bash
cd dataset/odds_api
pip install -r requirements.txt
python ingest_odds.py --start <YYYY-MM-DD> --end <YYYY-MM-DD>   # add --dry-run to see the credit cost first
python load_raw.py
python clean_odds.py
python dataset_stats.py
```

See [`dataset/odds_api/README.md`](dataset/odds_api/README.md) for the layers, quality rules and tests.

# Combined database

The combined database integrates the three sources. Database integration: Zipu Wang.

### Download

Download `nba_combined_v1.backup` from the [Combined Database v1.0 release](https://github.com/shawn-lin-0104/Data_Engineering_NBA/releases/tag/data-v1.0). The backup contains the `raw`, `clean`, `integration` and `serving` layers. The analysis features (`serving/serving_features.sql`) and the analysis results are not included; create them with the steps below.

### Restore with pgAdmin

1. Use pg_restore 18 or newer (older versions cannot read this backup).
2. Create a new empty PostgreSQL database.
3. Right-click the database and select **Restore**.
4. Choose **Custom or tar** format.
5. Select `nba_combined_v1.backup`.
6. Under **Do not save**, enable **Owner** and **Privileges**.
7. Run Restore and check the process log for errors.

After restoring, refresh the database in pgAdmin to view the schemas, tables and views.

## Database integration

The integration scripts and verification queries are in [`integration/`](integration/). See the [integration README](integration/README.md) for dependencies, execution order (05 → 09) and environment-specific settings. After restoring the backup, run `integration/10_demo_queries.sql` to verify it. Rerunning the import and integration scripts is unnecessary for inspecting the restored database.

## Serving features

[`serving/serving_features.sql`](serving/serving_features.sql) extends the integration's serving views with the columns the analysis needs: fantasy points, season and last-5 averages before each game, opponent strength, rest and injury status (`serving.player_game_features`, one row per player per game), and line misses by situation (`serving.prop_line_features`, one row per prop line). Run it once on the restored database; see [`serving/README.md`](serving/README.md) and [`serving/DATA_DICTIONARY.md`](serving/DATA_DICTIONARY.md).

# Analysis

## Q1: opponent defense, pace and rest

The Q1 analysis lives in [`analysis/q1_matchup_rest/`](analysis/q1_matchup_rest/). It measures how a player's fantasy points (ESPN points scoring) change with the opponent's defensive rating and pace, and with rest days including back-to-backs, compared with that player's own prior average. Opponent and rest features use only games before the current one, and a player fixed-effects model gives adjusted associations (observational, not causal). DNP rates by rest are reported separately, so availability is not confused with on-court production.

Unlike Q2 and Q3, Q1 reads the Kaggle snapshot CSVs directly (`PlayerStatistics.csv`, `TeamStatisticsExtended.csv`) and needs no database. Scope: regular season, 2025-26 and 2026-27 through Nov 20, 2026.

Run from the repository root, after extracting `kaggle_nba_2026-11-23.zip` from the [`kaggle-snapshot-2026-11-23` release](https://github.com/shawn-lin-0104/Data_Engineering_NBA/releases/tag/kaggle-snapshot-2026-11-23):

```bash
pip install -r analysis/q1_matchup_rest/requirements.txt
python3 analysis/q1_matchup_rest/analyze_q1.py --data-dir /path/to/extracted/snapshot
python3 analysis/q1_matchup_rest/make_q1_figure.py
python3 analysis/q1_matchup_rest/write_report.py
```

Results (summary CSVs, adjusted associations and the evidence figure `q1_evidence.png`) are in [`outputs/`](analysis/q1_matchup_rest/outputs/), and the written answer is `Q1_matchup_pace_rest.docx`. See [`analysis/q1_matchup_rest/README.md`](analysis/q1_matchup_rest/README.md) for the method and each output.

## Q2: points line accuracy

The Q2 analysis lives in [`analysis/q2_prop_line_accuracy/`](analysis/q2_prop_line_accuracy/). It measures how closely actual points match the sportsbook points line and where the line misses most, and tests whether an over/under model built on public data beats the line. It reads `serving.odds_points_evaluation` and the `clean` box score tables from the restored combined database.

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

The Q3 analysis lives in [`analysis/q3_start_sit_backtest/`](analysis/q3_start_sit_backtest/). It tests whether a data-driven start/sit strategy (recent form, matchup, injury news) outscores starting players by season average, using `serving.player_game_features`.

Run from `analysis/q3_start_sit_backtest/` after `serving/serving_features.sql`, with `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER` and `PGPASSWORD` set:

```bash
cd analysis/q3_start_sit_backtest
pip install -r requirements.txt
python 02_backtest.py && python 03_player_tiers.py && python 04_tier_backtest.py && python 05_save_results.py
```

Results (CSVs and figures) are in [`results/`](analysis/q3_start_sit_backtest/results/), and `05_save_results.py` also writes them to the `results` schema in PostgreSQL. See [`analysis/q3_start_sit_backtest/README.md`](analysis/q3_start_sit_backtest/README.md) for the method and which file supports which report item.
